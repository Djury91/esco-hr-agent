"""Helpers for the tests of `guard_input` (T-15): the node alone, a spying raw store, filler text.

`run_guard` builds the node from a `Deps` whose model, catalogue and search are *untouchable*: any
attribute access on them raises, so a guard that calls the model (it has 0 LLM calls, DESIGN 4.2)
fails loudly. The raw store records every reference it is asked for, so a test can say "the store
was not even read" (the cheap checks come first) or "only these CVs were read" (AC-12).

Decisions the card left open, made here and kept testable (the tests of T-15 hold the implementer
to them; the card log repeats them):

* **Numbering.** `MaskedCv.lines` holds only the non-blank lines of the final masked text,
  numbered 1, 2, 3 ... without gaps (the spike's `numbered`). A line that protected-attribute
  removal emptied is blank, so it is not numbered, and `MaskedCv.text` has no hole where it was.
  This is what makes two CVs that differ only in a protected line byte-identical even when one of
  them has no such line at all. The numbering is the code's: a line break of any kind
  (`str.splitlines`: CR LF, CR, VT, FF, FS, GS, RS, NEL, U+2028, U+2029)
  starts a new line, so a CV can neither hide a line break nor fake a number (`7| Python`).
* **What the limits measure.** The message limit (3 000) counts the message as typed: 3 000 raw
  characters are accepted even if masking makes them longer, 3 001 are rejected even if masking
  would make them shorter. The CV limit (6 000) counts the final masked text (`MaskedCv.text`,
  after masking and removal), because that is what the prompt holds: a raw CV above 6 000 whose
  protected lines go is accepted, a raw CV below 6 000 that masking lengthens past it is rejected.
* **Order of the checks** (the first that fails is the only reason given): 1. more than 5 distinct
  CV ids (decided from the ids alone, the store is not read), 2. the message is empty (or only
  whitespace and invisible characters), 3. the message is longer than 3 000, 4. the CVs in the
  order of `cv_ids`: unknown id, unreadable, longer than 6 000.
* **A rejection** puts only `input_status` (and the trace) in the update: no `masked_message`,
  no `masked_cvs`, no `pii_report`. The reason is a fixed Hungarian text: it names the limit and
  its number, and a CV problem names the `cv_id` (when it is a safe `[A-Za-z0-9_-]+` id); it
  never quotes the raw text.
* **Unreadable** = nothing but whitespace, invisible characters and placeholders is left after
  masking and removal.
* **The message** is only masked (T-14), exactly `mask_pii(message, source="message")`, and loses
  its invisible characters (text only the model would read; the package review). Protected
  attributes are not removed from it and injection marks are not applied to it: it is the user's
  own job description (DESIGN 4.2: `plan` reads the job from it; 14.2 item 3: routing comes from
  it), and the card's removal and marks are about CVs.
* **Counts of removed protected attributes stay out of the state** (not in `pii_counts`, not in
  `pii_report`): the checkpoint of two twin CVs must not tell which one was removed from.
  `pii_counts` has only masking kinds (`PiiKind`).
"""

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, NoReturn, cast, get_args

from langgraph.checkpoint.memory import InMemorySaver

from esco_hr_agent.config import Settings
from esco_hr_agent.domain import ChatRequest, MaskedCv, PiiKind
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.graph.nodes.guard import make_guard_input
from esco_hr_agent.graph.state import AgentState
from support.graph import build_deps, stored_bytes
from support.pii_cases import leaks

MESSAGE_REF = "msg-1"
DEFAULT_MESSAGE = "Szakácsot keresek az éttermembe"


class SpyRawStore:
    """A raw store that remembers every reference it was asked for, in order."""

    def __init__(self, texts: Mapping[str, str]) -> None:
        self._texts = dict(texts)
        self.reads: list[str] = []

    def get_text(self, ref: str) -> str:
        """The raw text of `ref`; an unknown reference raises `KeyError` (as the T-06 store)."""
        self.reads.append(ref)
        return self._texts[ref]


class _Untouchable:
    """Stands for the model, the catalogue and the search: the guard may not use any of them."""

    def __getattr__(self, name: str) -> NoReturn:
        raise AssertionError(f"guard_input must not use `{name}` of the model or the search")


@dataclass(frozen=True)
class GuardRun:
    """What one run of the node returned, and the store it read from."""

    update: dict[str, Any]
    store: SpyRawStore

    @property
    def rejected(self) -> bool:
        return bool(self.update["input_status"].status == "rejected")

    @property
    def reason(self) -> str:
        reason = self.update["input_status"].reason
        assert isinstance(reason, str)
        return reason

    def cv(self, cv_id: str = "cv-1") -> MaskedCv:
        """The masked CV; fails the test when the run was rejected or the CV is missing."""
        assert not self.rejected, self.update["input_status"]
        found = self.update["masked_cvs"][cv_id]
        assert isinstance(found, MaskedCv)
        return found


def guard_deps(store: SpyRawStore, settings: Settings | None = None) -> Deps:
    """The `Deps` of the guard: only the raw store and the settings are real."""
    nothing: Any = _Untouchable()
    return build_deps(
        llm=nothing,
        catalogue=nothing,
        search=nothing,
        raw_store=store,
        settings=settings or Settings(),
        features=frozenset(),
    )


async def run_guard(
    message: str = DEFAULT_MESSAGE,
    cvs: Mapping[str, str] | None = None,
    *,
    cv_ids: Sequence[str] | None = None,
    settings: Settings | None = None,
) -> GuardRun:
    """Run `guard_input` on a message and CVs; `cv_ids` defaults to the keys of `cvs`."""
    store = SpyRawStore({MESSAGE_REF: message, **(cvs or {})})
    ids = tuple(cv_ids) if cv_ids is not None else tuple(cvs or {})
    node = make_guard_input(guard_deps(store, settings))
    state = cast(AgentState, {"request": ChatRequest(message_ref=MESSAGE_REF, cv_ids=ids)})
    return GuardRun(await node(state), store)


async def guard_cv(text: str, cv_id: str = "cv-1") -> MaskedCv:
    """The masked CV of one accepted CV (the test fails when the guard rejects it)."""
    return (await run_guard(cvs={cv_id: text})).cv(cv_id)


# --- text of an exact length --------------------------------------------------------------------

_UNIT = "tésztakészítés, sütés és kelesztés szakszerű ismerete\n"


def filler(length: int) -> str:
    """Plain professional lines of exactly `length` characters: no PII, no protected words.

    No blank line, no leading or trailing whitespace, so masking and numbering leave its length
    and its bytes alone.
    """
    text = (_UNIT * (length // len(_UNIT) + 1))[:length]
    if text.endswith(("\n", " ", ",")):
        text = text[:-1] + "a"
    assert len(text) == length and text == text.strip()
    return text


# --- searching a whole run for raw values -------------------------------------------------------


def raw_leaks(
    raw_values: Iterable[str],
    *,
    result: Mapping[str, Any],
    stored: Mapping[str, Any],
    saver: InMemorySaver,
) -> list[str]:
    """Where each raw value is still readable: the returned state, the stored state, the checkpoint.

    The checkpoint is searched as bytes (all threads, blobs and pending writes) and, decoded, in the
    case, accent and spacing blind form of `leaks`. Values should be distinctive (6 letters or
    more): a short number would match the digits of an id or a timestamp.
    """
    surfaces = {
        "update": repr(result),
        "state": repr(stored),
        "checkpoint": stored_bytes(saver).decode("utf-8", errors="replace"),
    }
    found: list[str] = []
    for value in raw_values:
        for name, text in surfaces.items():
            if value in text or leaks(value, text):
                found.append(f"{value!r} is in the {name}")
    return found


# --- the report must agree with the text --------------------------------------------------------

_PLACEHOLDER = re.compile(rf"\[(?P<kind>{'|'.join(get_args(PiiKind))})_(?P<number>[0-9]+)\]")


def placeholder_problems(update: Mapping[str, Any]) -> list[str]:
    """Where `pii_report` and `pii_counts` disagree with the placeholders in the masked texts.

    After protected attributes are removed no placeholder may be reported (or counted) that is no
    longer in the text, and none in the text may be missing from the report. Which comes first,
    masking or removal, is the implementer's choice; this is what must hold either way. Only for
    texts that hold no literal look-alike of a placeholder.
    """
    texts = {"message": update.get("masked_message", "")}
    cvs: Mapping[str, MaskedCv] = update.get("masked_cvs", {})
    texts |= {f"cv:{cv_id}": cv.text for cv_id, cv in cvs.items()}
    findings = update.get("pii_report", [])
    problems = [
        f"report for an unknown source {f.source}" for f in findings if f.source not in texts
    ]
    for source, text in texts.items():
        in_text = {found.group(0): found["kind"] for found in _PLACEHOLDER.finditer(text)}
        reported = {f.placeholder: f.kind for f in findings if f.source == source}
        if in_text != reported:
            problems.append(f"{source}: text has {sorted(in_text)}, report has {sorted(reported)}")
        if source.startswith("cv:") and cvs[source[3:]].pii_counts != dict(
            Counter(in_text.values())
        ):
            problems.append(f"{source}: pii_counts {cvs[source[3:]].pii_counts} vs {in_text}")
    return problems
