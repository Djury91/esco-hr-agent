"""Interview questions for the required skills without evidence (T-32, DESIGN 7).

Every required skill that is `not_found` gets exactly one question. The model writes at most five
(the user may choose which); the rest are a template. The model proposes, the code decides: it is
given numbers and names, never a URI, and a question that fails a check is replaced by the
template. The text of a rejected question is kept nowhere: only a short fixed reason is.
"""

import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from esco_hr_agent.domain import InterviewQuestion, OccupationRef, SkillRow
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.guards.characters import without_hidden
from esco_hr_agent.guards.forbidden import asks_protected, fold, tokens
from esco_hr_agent.llm.base import (
    LlmContextOverflow,
    LlmInvalidOutput,
    LlmRequest,
    LlmUnavailable,
)
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.llm.prompts import load_prompt, tagged

QUESTIONS_PROMPT: Final = "interview_questions"
NUM_PREDICT: Final = 400
#: the most skills the model writes a question for
MAX_ASKED: Final = 5
#: a longer question is not a short interview question
MAX_LENGTH: Final = 300
#: the name of the occupation is data, it cannot push the skills out of the prompt
MAX_LABEL: Final = 200
#: the marks of HTML, Markdown links and code; a question needs none of them
_MARKUP: Final = frozenset("<>[]{}`\\|")
#: so many single letters in a row are a word spelled with spaces, to get past a word list
_SPELLED_OUT: Final = 4
#: two words are forms of one word when they start alike or share a longer run of letters
_SAME_START: Final = 4
_SHORT_STEM: Final = 3
_SAME_RUN: Final = 5
#: words that are in many skill names and say nothing about the skill
_SMALL: Final = frozenset({
    *("a", "az", "egy", "es", "vagy", "is", "nem", "mas", "ra", "re", "ban", "ben"),
    *("kapcsolatos", "vonatkozo", "valo", "szolo", "torteno", "soran", "szamara", "alapjan"),
    *("milyen", "hogyan", "amely", "amelyek", "ilyen", "olyan", "mely"),
})  # fmt: skip
#: how words of work and of telling an example start; a good question often names its skill only so
#: ("Hogyan szervezi a munkát, ha beteg a kolléga?"), and a personal question has none of them
_WORK: Final = (
    *("munka", "dolgoz", "feladat", "szervez", "csapat", "kolleg", "ugyfel", "vendeg", "vasarlo"),
    *("vallalkozas", "vallalat", "ceg", "projekt", "rendszer", "eszkoz", "modszer", "folyamat"),
    *("tapasztal", "gyakorlat", "helyzet", "eset", "pelda", "problema", "kihivas", "hatarid"),
    *("keszit", "kezel", "hasznal", "alkalmaz", "megold", "vegez", "ellenoriz", "tervez", "vezet"),
)
#: a request instead of a question: one of the first words starts like this
_REQUESTS: Final = (
    *("mesel", "elmesel", "mond", "elmond", "emlits", "irja", "irjon", "leir", "kerem", "kerjuk"),
    *("mutass", "ismertes", "beszel", "magyaraz", "sorolj", "vazol", "fejtse", "hozzon", "adjon"),
)
_REQUEST_REACH: Final = 3

FallbackReason = Literal["llm_unavailable", "invalid_output", "context_overflow"]
ReplaceReason = Literal[
    "unknown_number",
    "repeated",
    "protected",
    "empty",
    "link",
    "too_long",
    "missing",
    "markup",
    "off_topic",
    "not_a_question",
]


def template_question(skill_name: str) -> str:
    """The question under a skill without evidence, when the model does not write it.

    Some ESCO labels end with a full stop; it is left out before the question mark.
    """
    name = skill_name.rstrip(" .")
    return f"Dolgozott már olyan helyzetben, ahol erre volt szükség: {name}? Mondana rá példát?"


@dataclass(frozen=True, slots=True)
class AskedSkill:
    """A skill to ask about: its URI (kept by the code) and the Hungarian name."""

    uri: str
    label: str


@dataclass(frozen=True, slots=True)
class ReplacedQuestion:
    """A question of the model that was not taken; `skill_uri` is None for an unknown number."""

    skill_uri: str | None
    reason: ReplaceReason


@dataclass(frozen=True, slots=True)
class QuestionSet:
    """One question per skill, why the model's answer was not used at all, what was replaced."""

    questions: tuple[InterviewQuestion, ...]
    fallback_reason: FallbackReason | None
    replaced: tuple[ReplacedQuestion, ...]


class _Item(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    n: int
    question: str


class QuestionAnswers(BaseModel):
    """The answer of `interview_questions.v1`: a number and a question, never a URI."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    questions: list[_Item] = Field(min_length=1, max_length=MAX_ASKED)


# --- what is asked ----------------------------------------------------------------------------


def skills_to_ask(rows: Iterable[SkillRow]) -> tuple[tuple[AskedSkill, ...], int]:
    """The required `not_found` skills, and how many required ones still wait for a decision."""
    required = [row for row in rows if row.required]
    asked = tuple(AskedSkill(row.uri, row.label) for row in required if row.state == "not_found")
    return asked, sum(row.state == "pending" for row in required)


def skills_of_occupation(occupation: OccupationRef, catalogue: Catalogue) -> tuple[AskedSkill, ...]:
    """Without a CV the questions follow the essential skills; an unknown URI is an error."""
    return tuple(
        AskedSkill(uri, catalogue.display_name(uri)[0]) for uri in occupation.essential_skills
    )


def _name_order(skill: AskedSkill) -> tuple[str, str, str]:
    return fold(skill.label), skill.label, skill.uri


def _unique(skills: Iterable[AskedSkill]) -> list[AskedSkill]:
    by_uri = {skill.uri: skill for skill in reversed(list(skills))}
    return sorted(by_uri.values(), key=_name_order)


def _for_the_model(ordered: list[AskedSkill], highlighted: Iterable[str]) -> list[AskedSkill]:
    """The skills the model writes for, by name: the user's choice, else the first five."""
    known = {skill.uri for skill in ordered}
    chosen = list(dict.fromkeys(uri for uri in highlighted if uri in known))[:MAX_ASKED]
    if not chosen:
        return ordered[:MAX_ASKED]
    return [skill for skill in ordered if skill.uri in chosen]


# --- the call ---------------------------------------------------------------------------------


def _one_line(text: str) -> str:
    return " ".join(without_hidden(text).split())


def _request(asked: Sequence[AskedSkill], occupation_label: str) -> LlmRequest:
    listed = "\n".join(f"{n}. {_one_line(skill.label)}" for n, skill in enumerate(asked, start=1))
    occupation = _one_line(occupation_label)[:MAX_LABEL]
    user = f"{tagged('skills', listed)}\n{tagged('occupation', occupation)}"
    return LlmRequest(
        prompt_name=f"{QUESTIONS_PROMPT}.v1",
        system=load_prompt(QUESTIONS_PROMPT, 1).text,
        user=user,
        num_predict=NUM_PREDICT,
    )


async def _answers(
    llm: LLMClient, request: LlmRequest
) -> tuple[QuestionAnswers | None, FallbackReason | None]:
    try:
        return (await llm.generate_structured(request, QuestionAnswers)).value, None
    except LlmUnavailable:
        return None, "llm_unavailable"
    except LlmContextOverflow:
        return None, "context_overflow"
    except LlmInvalidOutput:
        return None, "invalid_output"


# --- the checks -------------------------------------------------------------------------------


def _has_link(text: str) -> bool:
    for piece in text.lower().split():
        if "://" in piece or "www." in piece:
            return True
        if "@" in piece and "." in piece.partition("@")[2]:
            return True
    return False


def _has_markup(text: str) -> bool:
    """Marks of a page or a link, control characters, or a word spelled with spaces."""
    if any(char in _MARKUP or unicodedata.category(char) == "Cc" for char in text):
        return True
    run = 0
    for word in text.split():
        run = run + 1 if len(word) == 1 and word.isalpha() else 0
        if run == _SPELLED_OUT:
            return True
    return False


def _related(label_word: str, word: str) -> bool:
    """The same word in another form: `kasszát` - `kassza`, `elkészítés` - `készít`."""
    if label_word == word or (len(word) == _SHORT_STEM and label_word.startswith(word)):
        return True
    if min(len(label_word), len(word)) < _SAME_START:
        return False
    if label_word[:_SAME_START] == word[:_SAME_START]:
        return True
    runs = range(len(label_word) - _SAME_RUN + 1)
    return any(label_word[at : at + _SAME_RUN] in word for at in runs)


def _is_about_work(text: str, skill: AskedSkill) -> bool:
    """Whether the question holds a word of its skill or of work.

    The list of `guards/forbidden.py` knows only its own phrases; this check needs no list of what
    is personal: "Hány testvére van?" names neither the skill nor any work.
    """
    asked = [word for word in tokens(text) if word not in _SMALL]
    if any(word.startswith(_WORK) for word in asked):
        return True
    named = [word for word in tokens(skill.label) if word[:1].isalnum() and word not in _SMALL]
    return any(_related(name, word) for name in named for word in asked)


def _asks(text: str) -> bool:
    """A question mark, or a request ("Meséljen egy helyzetről."), which the model often writes."""
    if "?" in text:
        return True
    start = [word for word in tokens(text) if word[:1].isalnum()][:_REQUEST_REACH]
    return any(word.startswith(_REQUESTS) for word in start)


def _refusal(text: str, skill: AskedSkill) -> ReplaceReason | None:
    """Why the question of the model cannot be used; `text` has its spaces collapsed."""
    if not text:
        return "empty"
    if len(text) > MAX_LENGTH:
        return "too_long"
    if _has_link(text):
        return "link"
    if _has_markup(text):
        return "markup"
    if asks_protected(text, skill.label):
        return "protected"
    if not _is_about_work(text, skill):
        return "off_topic"
    return None if _asks(text) else "not_a_question"


def _review(
    answers: QuestionAnswers, numbered: dict[int, AskedSkill]
) -> tuple[dict[str, str], list[ReplacedQuestion]]:
    """The accepted questions by skill URI, and every question that was not accepted."""
    taken: dict[str, str] = {}
    replaced: list[ReplacedQuestion] = []
    seen: set[int] = set()
    for item in answers.questions:
        skill = numbered.get(item.n)
        if skill is None:
            replaced.append(ReplacedQuestion(None, "unknown_number"))
        elif item.n in seen:
            replaced.append(ReplacedQuestion(skill.uri, "repeated"))
        else:
            seen.add(item.n)
            text = _one_line(item.question)
            reason = _refusal(text, skill)
            if reason is None:
                taken[skill.uri] = text
            else:
                replaced.append(ReplacedQuestion(skill.uri, reason))
    missing = (skill for n, skill in numbered.items() if n not in seen)
    replaced.extend(ReplacedQuestion(skill.uri, "missing") for skill in missing)
    return taken, replaced


def _question(skill: AskedSkill, taken: dict[str, str]) -> InterviewQuestion:
    if skill.uri in taken:
        return InterviewQuestion(
            skill_uri=skill.uri, skill_label=skill.label, question=taken[skill.uri], source="llm"
        )
    return InterviewQuestion(
        skill_uri=skill.uri,
        skill_label=skill.label,
        question=template_question(skill.label),
        source="template",
    )


async def questions_for(
    skills: Sequence[AskedSkill],
    occupation_label: str,
    llm: LLMClient,
    *,
    highlighted: Sequence[str] = (),
) -> QuestionSet:
    """One question for every skill: the model's for up to five, the template for the rest.

    Without skills there is no model call. When the model fails (unavailable, too long a prompt,
    invalid answer twice), every question is the template and `fallback_reason` says why.
    """
    ordered = _unique(skills)
    if not ordered:
        return QuestionSet((), None, ())
    asked = _for_the_model(ordered, highlighted)
    listed = {skill.uri for skill in asked}
    everyone = [*asked, *(skill for skill in ordered if skill.uri not in listed)]
    answers, failure = await _answers(llm, _request(asked, occupation_label))
    if answers is None:
        questions = tuple(_question(skill, {}) for skill in everyone)
        return QuestionSet(questions, failure, ())
    taken, replaced = _review(answers, dict(enumerate(asked, start=1)))
    questions = tuple(_question(skill, taken) for skill in everyone)
    return QuestionSet(questions, None, tuple(replaced))
