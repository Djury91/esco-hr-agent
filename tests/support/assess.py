"""Helpers for the tests of `assess_candidate` and the `cv_match` route (T-19).

The world is the mini catalogue with the cook (essential skills `S1`..`S6`, optional `S7`..`S9`).
A `CvCase` is a synthetic CV that has no personal data (so masking leaves its lines alone and the
line numbers are the list positions) together with the answers a scripted model gives for it.
`CvAnswers` picks the answer from the *request* (which CV, how many calls so far), never from the
order of the calls of different CVs, so parallel branches may finish in any order.

What the searches return is fixed by `RETRIEVER_SCRIPT` and the labels of the catalogue:

* a line that names the Hungarian label of a skill gives an `exact` mention (the skill is
  `confirmed`, evidence is the line),
* a term in `RETRIEVER_SCRIPT` gives an `ambiguous` mention that offers the skill (`pending`),
* any other term finds nothing (`insufficient`, the mention is `unmatched`).
"""

import asyncio
import dataclasses
import re
from collections import Counter, deque
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from esco_hr_agent.domain import CandidateTask, Confirmation, MaskedCv
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.extraction.cache import ExtractionCache
from esco_hr_agent.extraction.schemas import ExtractionResult
from esco_hr_agent.llm.base import LlmRequest
from esco_hr_agent.llm.mock import MockBackend, UnscriptedCall
from support.esco import COOK, COOK_ESSENTIAL, COOK_OPTIONAL
from support.extraction import answer, cv_from_lines, items, skill
from support.graph import (
    CV_MATCH_FEATURES,
    DEFAULT_ORDER,
    PLAN,
    GraphRig,
    make_graph_rig,
    plan_json,
)
from support.matching import occupation_ref
from support.rag import found

EXTRACT = "extract_skills.v3"
#: the job title "szakács" is in the message, so the occupation is chosen without a question
MESSAGE = "Szakácsot keresek az éttermembe"
JOB_TITLE = "szakács"

S1, S2, S3, S4, S5, S6 = COOK_ESSENTIAL
S7, S8, S9 = COOK_OPTIONAL

#: the retriever of the skill searches, by the normalised Hungarian query
RETRIEVER_SCRIPT = {
    "áruátvétel": found(S5),
    "előkészítés": found(S6),
    "tárolás": found(S5, S6),
}

# --- the lines and the items of the synthetic CVs ------------------------------------------------

_SEASONS = ("tavasz", "nyár", "ősz", "tél", "reggel", "este", "hétvége")

# (line, hu_term, en_term)
Item = tuple[str, str, str]
EXACT_S1: Item = (
    "Ételek elkészítése az étlap szerint, napi háromszáz adag",
    "ételek elkészítése",
    "prepare dishes",
)
EXACT_S3: Item = (
    "Konyhai eszközök használata: sütő, tűzhely, kisgépek",
    "konyhai eszközök használata",
    "use cooking equipment",
)
PENDING_S5: Item = (
    "Az áruátvételt és a hűtőkamra rendjét is én vittem",
    "áruátvétel",
    "goods receipt",
)
PENDING_S6: Item = (
    "A hozzávalókat reggelente én készítem elő",
    "előkészítés",
    "preparation",
)
PENDING_S5_S6: Item = ("Az alapanyagok tárolását és rendjét vittem", "tárolás", "storage")


def hobby(tag: str) -> Item:
    """A mention that no search finds: it ends in `unmatched`."""
    return (f"Szabadidő: {tag}-túrázás és olvasás", f"{tag}-hobbi", "hobby")


def filler_lines(tag: str, count: int = 7) -> list[str]:
    """Plain lines without a skill, unique to the CV by `tag`."""
    return [f"{tag} étterem, {_SEASONS[number % len(_SEASONS)]} idény" for number in range(count)]


# --- a CV with the answers of the model -----------------------------------------------------------


@dataclass(frozen=True)
class CvCase:
    """A synthetic CV (raw text = masked text), its tag and the scripted answers per call.

    A page is a JSON answer, or an exception that the mock raises (for example `LlmUnavailable`).
    """

    cv_id: str
    tag: str
    lines: tuple[str, ...]
    pages: tuple[Any, ...]

    @property
    def raw(self) -> str:
        """The text the raw store holds."""
        return "\n".join(self.lines)

    @property
    def masked(self) -> MaskedCv:
        """The masked CV as the guard code builds it."""
        return cv_from_lines(list(self.lines), self.cv_id)

    def line(self, fragment: str) -> int:
        """The number of the first line that holds `fragment` (lines count from 1)."""
        for number, text in enumerate(self.lines, 1):
            if fragment in text:
                return number
        raise AssertionError(f"no line holds {fragment!r}")


def case_of(
    cv_id: str,
    tag: str,
    mentions: Sequence[Item],
    *,
    extra_lines: Sequence[str] = (),
    fillers: int = 7,
) -> CvCase:
    """A CV of one header, `fillers` plain lines, one line per mention and `extra_lines`.

    The model answers once, with one item per mention on the mention's line. `extra_lines` come
    last, so the numbers of the lines before them do not move.
    """
    lines = ["# Önéletrajz", *filler_lines(tag, fillers), *(text for text, _, _ in mentions)]
    lines += list(extra_lines)
    cited = [skill(lines.index(text) + 1, hu, en) for text, hu, en in mentions]
    return CvCase(cv_id, tag, tuple(lines), (answer(*cited),))


def again(case: CvCase, times: int = 2) -> CvCase:
    """The same CV with the model's answers repeated, for a test that runs the CV `times` times."""
    return dataclasses.replace(case, pages=case.pages * times)


def kitchen_cv(cv_id: str, tag: str, *, extra_lines: Sequence[str] = ()) -> CvCase:
    """The reference CV: `S1` and `S3` exact, `S5` offered, one mention that finds nothing."""
    return case_of(
        cv_id, tag, [EXACT_S1, EXACT_S3, PENDING_S5, hobby(tag)], extra_lines=extra_lines
    )


def headers_only_cv(cv_id: str, tag: str) -> CvCase:
    """A CV with no line the model may read: `extract` gives `unreadable` without a call."""
    return CvCase(cv_id, tag, ("# Önéletrajz", f"# {tag}-fejléc", "## Készségek"), ())


def detailed_cv(
    cv_id: str, tag: str, calls: int, *, last_full: bool = False, readable: int = 8
) -> CvCase:
    """A CV that needs `calls` calls to read (1 to 3): every answer but the last is full.

    The first answer has `S1` as an exact item and 14 items that find nothing, on line 2; the next
    full answers fill line 3, 4; the last answer is short, or full with `last_full` (then lines
    are left unread after the third call). Line 2 names the label of `S1`.
    """
    lines = [
        "# Önéletrajz",
        f"Ételek elkészítése az étlap szerint ({tag} konyha)",
        *(f"{tag} feladat: {_SEASONS[n % len(_SEASONS)]} műszak, {n}" for n in range(readable)),
    ]
    exact = skill(2, "ételek elkészítése", "prepare dishes")
    full_first = [exact, *items(2, 14, f"{tag}-első")]
    pages: list[Any] = [answer(*(full_first if calls > 1 else [exact]))]
    for number in range(2, calls + 1):
        line = number + 1
        count = 15 if number < calls or last_full else 2
        pages.append(answer(*items(line, count, f"{tag}-{number}")))
    return CvCase(cv_id, tag, tuple(lines), tuple(pages))


class CvAnswers:
    """The script of `extract_skills.v3` for several CVs: the answer is chosen by the request.

    The CV is the one whose tag is in the user message (the tag is in lines no answer cites, so
    every call of the CV carries it); its next page is the answer. Pages of different CVs do
    not depend on each other, so the order of the calls of different CVs does not matter.
    """

    def __init__(self, cases: Sequence[CvCase]) -> None:
        self._cases = {case.tag: case for case in cases}
        self._pages = {case.tag: deque(case.pages) for case in cases}

    def which(self, request: LlmRequest) -> CvCase:
        """The CV the request is about; the test fails when none or several tags are in it."""
        named = [tag for tag in self._cases if tag in request.user]
        assert len(named) == 1, f"the request names the CVs {named}"
        return self._cases[named[0]]

    def __call__(self, request: LlmRequest) -> str:
        pages = self._pages[self.which(request).tag]
        if not pages:
            raise UnscriptedCall("the script of this CV has run out")
        page = pages.popleft()
        if isinstance(page, BaseException):
            raise page
        assert isinstance(page, str)
        return page


class GatedBackend(MockBackend):
    """A mock whose first extraction call of a CV waits for a gate the test opens.

    `arrivals` lists the CVs in the order their first extraction call reached the model. A call
    that has no gate runs at once.
    """

    def __init__(
        self, responses: Mapping[str, Any], answers: CvAnswers, gates: Mapping[str, asyncio.Event]
    ) -> None:
        super().__init__(responses)
        self._answers = answers
        self._gates = dict(gates)
        self.arrivals: list[str] = []

    async def chat(self, request: LlmRequest, json_schema: dict[str, Any] | None) -> Any:
        if request.prompt_name == EXTRACT:
            case = self._answers.which(request)
            if case.cv_id not in self.arrivals:
                self.arrivals.append(case.cv_id)
                gate = self._gates.get(case.cv_id)
                if gate is not None:
                    await gate.wait()
        return await super().chat(request, json_schema)


# --- rigs ---------------------------------------------------------------------------------------


def match_rig(
    catalogue: Catalogue,
    cases: Sequence[CvCase],
    *,
    plans: Sequence[str] | None = None,
    extraction_cache: ExtractionCache | None = None,
    extra_llm: Mapping[str, Any] | None = None,
    backend: MockBackend | None = None,
    scripted: Mapping[str, Any] | None = None,
) -> GraphRig:
    """The main graph with `cv_match` on, the raw store holding the CVs and the model scripted."""
    answers = CvAnswers(cases)
    llm: dict[str, Any] = {
        PLAN: list(plans if plans is not None else [plan_json("cv_match", JOB_TITLE)]),
        EXTRACT: answers,
        **(extra_llm or {}),
    }
    rig = make_graph_rig(
        catalogue,
        llm=llm,
        backend=backend,
        scripted={"szakács": found(*DEFAULT_ORDER), **RETRIEVER_SCRIPT, **(scripted or {})},
        default=found(),
        features=CV_MATCH_FEATURES,
        extraction_cache=extraction_cache,
    )
    for case in cases:
        rig.raw.put(case.cv_id, case.raw)
    return rig


def task_of(
    catalogue: Catalogue,
    case: CvCase,
    *,
    alias: str = "A jelölt",
    confirmations: Sequence[Confirmation] = (),
    session_id: str | None = None,
) -> CandidateTask:
    """The input of one `assess_candidate` branch for the cook."""
    return CandidateTask(
        cv_id=case.cv_id,
        alias=alias,
        cv=case.masked,
        mode="match",
        occupation=occupation_ref(catalogue, COOK),
        confirmations=tuple(confirmations),
        session_id=session_id,
    )


# --- the cache ----------------------------------------------------------------------------------


class SpyCache:
    """Wraps a cache and records every call as `(operation, scope)`."""

    def __init__(self, inner: ExtractionCache) -> None:
        self.inner = inner
        self.events: list[tuple[str, str]] = []

    def scopes(self, operation: str) -> set[str]:
        """The scopes used by one operation (`get`, `put`, `flight`)."""
        return {scope for name, scope in self.events if name == operation}

    def get(self, key: str, *, scope: str) -> ExtractionResult | None:
        self.events.append(("get", scope))
        return self.inner.get(key, scope=scope)

    def put(self, key: str, result: ExtractionResult, *, scope: str) -> None:
        self.events.append(("put", scope))
        self.inner.put(key, result, scope=scope)

    def drop_session(self, session_id: str) -> None:
        self.events.append(("drop", session_id))
        self.inner.drop_session(session_id)

    def single_flight(self, key: str, *, scope: str) -> AbstractAsyncContextManager[None]:
        self.events.append(("flight", scope))
        return self._flight(key, scope)

    @asynccontextmanager
    async def _flight(self, key: str, scope: str) -> AsyncIterator[None]:
        async with self.inner.single_flight(key, scope=scope):
            yield


def files_under(folder: Path) -> list[Path]:
    """Every file under `folder` (none when the folder does not exist)."""
    return sorted(path for path in folder.rglob("*") if path.is_file())


# --- reading the results --------------------------------------------------------------------------


def calls_by_prompt(backend: MockBackend) -> Counter[str]:
    """How often the mock was asked, by prompt name (its own log; a cache hit is not in it)."""
    return Counter(request.prompt_name for request in backend.calls)


def everything_sent(backend: MockBackend) -> str:
    """All the text of all requests the mock saw: system, user and history."""
    parts: list[str] = []
    for request in backend.calls:
        parts += [request.system, request.user, *(turn.content for turn in request.history)]
    return "\n".join(parts)


def blocks(text: str, aliases: Sequence[str]) -> list[str]:
    """The part of an answer text that belongs to each candidate, in the order of `aliases`.

    A block starts at the first mention of its alias and ends where the next alias starts. The
    aliases must appear in this order (upload order); the test fails otherwise.
    """
    starts = [text.find(alias) for alias in aliases]
    assert all(start >= 0 for start in starts), f"an alias is missing from the answer: {starts}"
    assert starts == sorted(starts), f"the candidates are not in upload order: {starts}"
    ends = [*starts[1:], len(text)]
    return [text[start:end] for start, end in zip(starts, ends, strict=True)]


def has_number(text: str, number: int) -> bool:
    """Whether `number` stands in `text` as a number of its own (`3` is not in `13`, `0003`, `3,5`).

    A comma or a full stop after the number is fine (`3, 5, 7` and `11. sor`).
    """
    pattern = rf"(?<![\w-])(?<!\d[.,]){number}(?![\w%-])(?![.,]\d)"
    return re.search(pattern, text) is not None


def spread_cv(
    cv_id: str,
    tag: str,
    *,
    total: int,
    page_lines: Sequence[Sequence[int]],
    then: Any = None,
) -> CvCase:
    """A CV of `total` lines where every answer is full (15 items) and cites only some lines.

    Line 2 names the label of `S1` (the first item of the first answer is that exact mention).
    The lines that are not cited by any page carry the tag, so a continuation call that carries
    them is recognised. `then` is the answer after the full pages: an exception makes the
    continuation fail (status `partial`), a text ends the reading.
    """
    cited = {line for group in page_lines for line in group}
    lines = ["# Önéletrajz"]
    for number in range(2, total + 1):
        if number == 2:
            lines.append(EXACT_S1[0])
        elif number in cited:
            lines.append(f"Egyéb munkafeladat, kiszolgálás {number}")
        else:
            lines.append(f"{tag} megjegyzés {number}")
    pages: list[Any] = []
    for group in page_lines:
        entries = [skill(group[i % len(group)], f"{tag}-{group[0]}-{i}", "x") for i in range(15)]
        if group[0] == 2:
            entries[0] = skill(2, EXACT_S1[1], EXACT_S1[2])
        pages.append(answer(*entries))
    if then is not None:
        pages.append(then)
    return CvCase(cv_id, tag, tuple(lines), tuple(pages))
