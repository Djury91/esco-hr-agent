"""Demo mock backend: fixed rules, no script, no model (DESIGN 8, 11.2; T-25).

It lets the product run end to end in the `demo` and `loadtest` modes without a model. Every
answer comes from a plain rule that reads only the labelled blocks of `request.user`
(`<message>`, `<query>`, `<cv>`, `<facts>`, `<skills>`); the system prompt and the text outside
the blocks are never read. A block is data: `tagged` turns `<` and `>` in it into angle quotes, so
it cannot close its block, and a rule never follows an instruction in it beyond its own keywords.

The answers are not model answers and are not shown as such: the digest names the rule set, so
the extraction cache never mixes them with the answers of a real model. Change a rule, raise the
version in `DIGEST`.

Every rule is linear in the size of the block and keeps no state. A prompt without a rule raises
`UnscriptedCall`; there is no fallback to the model and none from the model to this backend.
"""

import json
import re
import unicodedata
from collections.abc import Callable, Iterator
from typing import Any, Final

from esco_hr_agent.llm.base import LlmRequest, RawChat, estimate_tokens
from esco_hr_agent.llm.mock import UnscriptedCall

MODEL: Final = "demo-mock"
DIGEST: Final = "demo-mock-v1"

_MAX_SKILLS: Final = 15
_MAX_TERMS: Final = 5
_MAX_TERM_CHARS: Final = 100
_LOOKBACK: Final = 60


def _clean(text: str) -> str:
    """The text without lone surrogates, which no JSON parser accepts."""
    return text.encode("utf-8", "ignore").decode("utf-8")


def _block(user: str, tag: str) -> str:
    """The text of the first `<tag>` block; empty if there is none or it is not closed."""
    opening = f"<{tag}>"
    start = user.find(opening)
    if start < 0:
        return ""
    start += len(opening)
    end = user.find(f"</{tag}>", start)
    return "" if end < 0 else _clean(user[start:end])


def _fold(text: str) -> str:
    """Lowercase and without accents, so that `interjú` and `interju` are the same word."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


# --- plan.v2 -------------------------------------------------------------------------------------

_INTERVIEW: Final = re.compile(r"\b(?:interju|meghiv|idopont|kerdeseket)")
_CV_WORD: Final = re.compile(r"\b(?:oneletrajz|jelolt|palyazo|cv(?:k|ket|t|vel|nek|ben)?\b)")
_SKILL_WORD: Final = re.compile(r"\b(?:keszseg|kompetenci|mit tud)")
_MATCH_WORD: Final = re.compile(
    r"\b(?:illik|illeszked|megfelel|hasonlit|osszehasonlit|rangsor|legjobb|alkalmas|allas|pozici)"
)
_JOB_WORD: Final = re.compile(
    r"\b(?:keres(?:ek|unk|nek|nenk)|felvenn|felvesz|allas|munkakor|pozici|munkatars|dolgozo"
    r"|kollega|hirdet|kell egy\b|(?:lenne|van) szukseg|vennek fel\b|vennenk fel\b)"
)
_VERB: Final = re.compile(r"(?<!\w)keres(?:ek|[uü]nk|n[eé]k|n[eé]nk)(?!\w)")
#: `Keresek egy ügyes bolti eladót`: the words up to the first accusative after the verb
_AFTER_VERB: Final = re.compile(
    r"(?<!\w)keres(?:ek|[uü]nk) egy "
    r"((?:[^\W\d_]+(?:-[^\W\d_]+)* ){0,3}?[^\W\d_]+(?:-[^\W\d_]+)*t)(?!\w)"
)
_NOUN: Final = re.compile(r"(?<!\w)(?:[aá]ll[aá]sra|munkak[oö]rre|poz[ií]ci[oó]ra)(?!\w)")
_GENERIC: Final = frozenset(
    {"munkatárs", "kolléga", "dolgozó", "ember", "valaki", "személy", "munkaerő", "alkalmazott"}
)
_TITLE_WORD: Final = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
_ACCUSATIVE: Final = ("ot", "et", "öt", "at")
_VOWELS: Final = frozenset("aáeéiíoóöőuúüű")


def _intent(message: str) -> str:
    """The first rule that fits: interview, then CVs, then a job, else out of scope."""
    folded = _fold(message)
    if _INTERVIEW.search(folded):
        return "interview_prep"
    if _CV_WORD.search(folded):
        asks_skills = _SKILL_WORD.search(folded) and not _MATCH_WORD.search(folded)
        return "cv_skills" if asks_skills else "cv_match"
    return "job_profile" if _JOB_WORD.search(folded) else "out_of_scope"


def _base_form(word: str) -> str:
    """`szakácsot` -> `szakács`, `eladót` -> `eladó`: the accusative ending cut off."""
    if len(word) > 4 and word.endswith(_ACCUSATIVE) and word[-3] not in _VOWELS:
        return word[:-2]
    return word[:-1] if word.endswith("t") else word


def _title_before(text: str, end: int, accusative: bool) -> str | None:
    """The word right before `end`, with a relational adjective in front of it (`bolti eladó`)."""
    head = text[max(0, end - _LOOKBACK) : end]
    words = head.split()
    if not head.endswith(" ") or not words or not _TITLE_WORD.fullmatch(words[-1]):
        return None
    title = _base_form(words[-1]) if accusative else words[-1]
    if title in _GENERIC or len(title) < 3:
        return None
    if len(words) > 2 and words[-2] == "és" and words[-3].endswith("-"):
        return f"{words[-3]} és {title}"
    adjective = words[-2] if len(words) > 1 else ""
    if len(adjective) > 3 and adjective.endswith("i") and _TITLE_WORD.fullmatch(adjective):
        return f"{adjective} {title}"
    return title


def _job_title(message: str) -> str | None:
    """A title only where the text names one: `... állásra`, `...t keresünk`, `keresek egy ...t`."""
    lowered = unicodedata.normalize("NFC", message).casefold()
    for pattern, accusative in ((_NOUN, False), (_VERB, True)):
        for found in pattern.finditer(lowered):
            title = _title_before(lowered, found.start(), accusative)
            if title is not None:
                return title
    after = _AFTER_VERB.search(lowered)
    return None if after is None else _title_before(f"{after[1]} ", len(after[1]) + 1, True)


def _plan(user: str) -> str:
    message = _block(user, "message")
    intent = _intent(message)
    title = _job_title(message) if intent in ("job_profile", "cv_match") else None
    answer = {"intent": intent, "job_title": title, "target_candidate": None, "constraints": None}
    return json.dumps(answer, ensure_ascii=False)


# --- rewrite_query.v1 ----------------------------------------------------------------------------

_WORD: Final = re.compile(r"[^\W\d_]{3,40}")
_STOP_WORDS: Final = frozenset(
    {"egy", "vagy", "hogy", "van", "nem", "meg", "aki", "ami", "ezt", "azt", "mint", "még"}
    | {"már", "csak", "kell", "lesz", "the", "and"}
)


def _words(text: str) -> list[str]:
    """The first distinct words of the text that carry a meaning, at most `_MAX_TERMS`."""
    words: list[str] = []
    for found in _WORD.finditer(text.casefold()):
        word = found[0]
        if word not in _STOP_WORDS and word not in words:
            words.append(word)
            if len(words) == _MAX_TERMS:
                break
    return words


def _rewrite(user: str) -> str:
    terms = _words(_block(user, "query")) or [""]
    return json.dumps({"terms_hu": terms, "terms_en": terms}, ensure_ascii=False)


# --- extract_skills.v3 ---------------------------------------------------------------------------

_NUMBERED: Final = re.compile(r"(\d{1,9})\| (.*)")
# The masking placeholder of `guards/limits.py`; `llm` sits below `domain`, so it is repeated here.
_PLACEHOLDER: Final = re.compile(r"\[[A-ZÁÉÍÓÖŐÚÜŰ]+_\d+\]")
_BULLET: Final = re.compile(r"[-*•·–]\s+")
_TERM_END: Final = re.compile(r"[:;]| [–—-] ")
_MIN_WORDS: Final = 3
#: `2020 óta: ...`, `2017–2020: ...`, `2018. május – 2020. június ...`: where, not what
_YEARS_TITLE: Final = re.compile(
    r"(?:19|20)\d\d(?!\d)(?:(?: óta)?:|\.?[^\d:–—-]{0,16}[–—-] ?(?:19|20)\d\d(?!\d))"
)


def _experience_lines(block: str) -> Iterator[tuple[int, str]]:
    """`(number, text)` of the lines that tell something: a bullet, or a sentence of 3+ words.

    A `#` header, a line with a placeholder and the title of a job that starts with its years tell
    nothing; a section title in plain words has fewer than 3 words. A line that only looks
    numbered (a number of 0, or too long) is not a line of the CV.
    """
    for raw in block.split("\n"):
        found = _NUMBERED.fullmatch(raw)
        if found is None or int(found[1]) < 1:
            continue
        text = found[2].strip()
        if text.startswith("#") or _PLACEHOLDER.search(text):
            continue
        bullet = _BULLET.match(text)
        if bullet is None and _YEARS_TITLE.match(text):
            continue
        body = text[bullet.end() :] if bullet else text
        if bullet or len(body.split()) >= _MIN_WORDS:
            yield int(found[1]), body


def _term(body: str) -> str:
    """The words of the line up to a colon, a semicolon or a dash, at most `_MAX_TERM_CHARS`."""
    head = _TERM_END.split(body, maxsplit=1)[0]
    cut = head[:_MAX_TERM_CHARS]
    if len(head) > _MAX_TERM_CHARS and " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.strip(" .,;")


def _extract(user: str) -> str:
    skills: list[dict[str, Any]] = []
    for number, body in _experience_lines(_block(user, "cv")):
        term = _term(body)
        if term:
            skills.append({"line": number, "hu_term": term, "en_term": term})
        if len(skills) == _MAX_SKILLS:
            break
    return json.dumps({"skills": skills}, ensure_ascii=False)


# --- summary.v1 ----------------------------------------------------------------------------------

_FACT: Final = re.compile(r"\[(\d{1,9})\] (.*)")


def _summary(user: str) -> str:
    """Fact 1 as one sentence that cites it; empty (nothing invented) when there is no fact 1."""
    for raw in _block(user, "facts").split("\n"):
        found = _FACT.fullmatch(raw)
        if found is not None and found[1] == "1":
            text = found[2].strip().rstrip(".!?:; ")
            return f"{text} [1]." if text else ""
    return ""


# --- interview_questions.v1 ----------------------------------------------------------------------

_SKILL_LINE: Final = re.compile(r"(\d{1,9})\. (.+)")
_MAX_ASKED: Final = 5
_MAX_LABEL_CHARS: Final = 150


def _questions(user: str) -> str:
    """One simple question for each numbered skill of the `<skills>` block, in its order.

    The name of the skill is data: it is put into the question as it stands (the block has
    already turned its angle brackets into quotes) and is never read as an instruction.
    """
    questions: list[dict[str, Any]] = []
    for raw in _block(user, "skills").split("\n"):
        found = _SKILL_LINE.fullmatch(raw.strip())
        if found is not None and len(questions) < _MAX_ASKED:
            label = found[2][:_MAX_LABEL_CHARS].rstrip(" .")
            text = f"Mesélne egy példát arra, hogyan dolgozott már a következővel: {label}?"
            questions.append({"n": int(found[1]), "question": text})
    return json.dumps({"questions": questions}, ensure_ascii=False)


# --- the backend ---------------------------------------------------------------------------------

_RULES: Final[dict[str, Callable[[str], str]]] = {
    "plan.v2": _plan,
    "rewrite_query.v1": _rewrite,
    "extract_skills.v3": _extract,
    "summary.v1": _summary,
    "interview_questions.v1": _questions,
}


class DemoMockBackend:
    """A backend that answers by the rules above; see the module docstring."""

    model = MODEL
    digest = DIGEST

    async def chat(self, request: LlmRequest, json_schema: dict[str, Any] | None) -> RawChat:
        """Answer from the rule of the prompt; `json_schema` is accepted and ignored."""
        rule = _RULES.get(request.prompt_name)
        if rule is None:
            raise UnscriptedCall(f"the demo mock has no rule for prompt {request.prompt_name!r}")
        content = rule(request.user)
        return RawChat(
            content=content,
            done_reason="stop",
            prompt_tokens=estimate_tokens(request.characters()),
            output_tokens=estimate_tokens(len(content)),
            queue_ms=0,
            duration_ms=0,
        )
