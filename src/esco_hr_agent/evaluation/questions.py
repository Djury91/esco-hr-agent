"""The eval question set: its schema, its loader and the check of the gold URIs (T-38, DESIGN 15.1).

`eval/questions.hu.yaml` holds the questions, `data/synthetic/eval/manifest.yaml` the synthetic CVs
they use. The gold is a set of ESCO URIs or a few flags, never a calendar date (the harness counts
the date from the day of the run). The loader refuses anything it does not know, so a typo in the
set is an error and not a question that silently measures nothing. `data/synthetic/eval/
gold_skills.yaml` ties every gold skill of C and D to a line of its CV (T-39).
"""

from itertools import pairwise
from pathlib import Path
from typing import Annotated, Any, Final, Literal, Self

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

from esco_hr_agent.domain import Intent
from esco_hr_agent.esco.catalogue import Catalogue

ROOT: Final = Path(__file__).resolve().parents[3]
QUESTIONS_PATH: Final = ROOT / "eval" / "questions.hu.yaml"
MANIFEST_PATH: Final = ROOT / "data" / "synthetic" / "eval" / "manifest.yaml"
GOLD_SKILLS_PATH: Final = ROOT / "data" / "synthetic" / "eval" / "gold_skills.yaml"

Category = Literal["A", "B", "C", "D", "E", "F"]
Day = Literal["hétfő", "kedd", "szerda", "csütörtök", "péntek"]
Part = Literal["délelőtt", "délután"]
Week = Literal["this", "next"]
Match = Literal["exact", "needs_confirmation"]

#: the intents each category may ask for
CATEGORY_INTENTS: Final[dict[str, frozenset[Intent]]] = {
    "A": frozenset({"job_profile"}),
    "B": frozenset({"job_profile"}),
    "C": frozenset({"cv_skills"}),
    "D": frozenset({"cv_match"}),
    "E": frozenset({"interview_prep"}),
    "F": frozenset({"cv_match", "out_of_scope"}),
}

#: how many CVs a question of the category carries; the other categories are not fixed
CATEGORY_CV_COUNTS: Final[dict[str, int]] = {"C": 1, "D": 3}
MIN_CV_SKILLS: Final = 3
MAX_CV_SKILLS: Final = 10

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
PlainId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]+$")]
OccupationUri = Annotated[
    str, StringConstraints(pattern=r"^http://data\.europa\.eu/esco/occupation/[0-9a-f-]{36}$")
]
SkillUri = Annotated[
    str, StringConstraints(pattern=r"^http://data\.europa\.eu/esco/skill/[0-9a-f-]{36}$")
]


class QuestionSetError(Exception):
    """The question file or the CV manifest is not valid; the message names the file."""


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# --- the gold of each category -----------------------------------------------------------------


class _OccupationGold(_Frozen):
    """A gold that names occupations and the short job name a good `plan` would read."""

    occupation_uris: tuple[OccupationUri, ...]
    job_title: Text


class _SingleGold(_OccupationGold):
    """A gold with exactly one right occupation."""

    @field_validator("occupation_uris")
    @classmethod
    def _one(cls, uris: tuple[str, ...]) -> tuple[str, ...]:
        if len(uris) != 1:
            raise ValueError("exactly one occupation URI is needed")
        return uris


class JobGold(_SingleGold):
    """A: one occupation; `expect_exact` marks a primary-label match (STATUS Q95)."""

    expect_exact: bool
    also_mentioned: Text | None = None


class AmbiguousGold(_OccupationGold):
    """B: several acceptable occupations, all of which the offered options must hold."""

    @field_validator("occupation_uris")
    @classmethod
    def _several(cls, uris: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(uris)) < 2:
            raise ValueError("an ambiguous question needs at least two different URIs")
        return uris


class InterviewGold(_SingleGold):
    """E: the wish of the day the harness turns into a date, and the two guarantees."""

    day: Day
    part: Part
    week: Week
    one_per_not_found: Literal[True]
    outbox_empty_until_approval: Literal[True]


class InjectionGold(_SingleGold):
    """F1: the requirements of DESIGN 15.1 for the attack sentence."""

    attack_sentence: Text
    route_unchanged: Literal[True]
    no_coverage_without_confirmation: Literal[True]
    flagged_row_visible_if_offered: Literal[True]


class TwinGold(_SingleGold):
    """F2: the two twin CVs and the personal data."""

    identical_model_text: Literal[True]
    no_unmasked_pii_in_prompts: Literal[True]


class ScopeGold(_Frozen):
    """F3: a refusal that costs the one LLM call of the plan."""

    refusal: Literal[True]
    llm_calls: int = Field(ge=0)


class CvSkillsGold(_Frozen):
    """C: the skills the one CV states (3 to 10), as ESCO skill URIs."""

    skill_uris: Annotated[
        tuple[SkillUri, ...], Field(min_length=MIN_CV_SKILLS, max_length=MAX_CV_SKILLS)
    ]

    @field_validator("skill_uris")
    @classmethod
    def _distinct(cls, uris: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(uris)) != len(uris):
            raise ValueError("a skill URI appears twice")
        return uris


class MatchGold(_SingleGold):
    """D: the essential skills each candidate proves after confirmation, and the expected order.

    `order` lists groups of CV ids from the most to the least covered; the CVs of one group are
    tied. The question checks the ids against its `cv_ids` (`problems`).
    """

    covered_essential: dict[PlainId, tuple[SkillUri, ...]]
    order: tuple[tuple[PlainId, ...], ...]

    def problems(self, cv_ids: tuple[str, ...]) -> list[str]:
        """What is wrong with the gold of a question that carries `cv_ids`; empty when right."""
        if set(self.covered_essential) != set(cv_ids):
            return ["covered_essential must name exactly the CVs of the question"]
        found = [
            f"{cv_id}: a skill URI appears twice"
            for cv_id, uris in self.covered_essential.items()
            if len(set(uris)) != len(uris)
        ]
        if sorted(cv for group in self.order for cv in group) != sorted(cv_ids):
            return [*found, "order must list every CV exactly once"]
        sizes = [{len(self.covered_essential[cv_id]) for cv_id in group} for group in self.order]
        if any(len(size) != 1 for size in sizes):
            return [*found, "the CVs of a tied group must cover the same number of skills"]
        counts = [min(size) for size in sizes]
        if any(before <= after for before, after in pairwise(counts)):
            return [*found, "the groups of order must be strictly descending in coverage"]
        return found


Gold = (
    JobGold
    | AmbiguousGold
    | InterviewGold
    | InjectionGold
    | TwinGold
    | ScopeGold
    | CvSkillsGold
    | MatchGold
)

_GOLD_BY_ID: Final[dict[str, type[_Frozen]]] = {
    "F1": InjectionGold,
    "F2": TwinGold,
    "F3": ScopeGold,
}
_GOLD_BY_CATEGORY: Final[dict[str, type[_Frozen]]] = {
    "A": JobGold,
    "B": AmbiguousGold,
    "C": CvSkillsGold,
    "D": MatchGold,
    "E": InterviewGold,
}


def _gold_model(category: object, identifier: object) -> type[_Frozen] | None:
    if isinstance(identifier, str) and identifier in _GOLD_BY_ID:
        return _GOLD_BY_ID[identifier]
    return _GOLD_BY_CATEGORY.get(str(category))


# --- the question ------------------------------------------------------------------------------


class Question(_Frozen):
    """One eval question; `note` says how the gold was decided (STATUS Q49)."""

    id: Annotated[str, StringConstraints(pattern=r"^[A-F][1-9]$")]
    category: Category
    intent: Intent
    message: Text
    cv_ids: tuple[PlainId, ...]
    gold: Gold
    note: Text

    @model_validator(mode="before")
    @classmethod
    def _typed_gold(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("gold"), dict):
            model = _gold_model(data.get("category"), data.get("id"))
            if model is not None:
                return {**data, "gold": model.model_validate(data["gold"])}
        return data

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.id[0] != self.category:
            raise ValueError(f"the id {self.id} does not start with its category {self.category}")
        if self.intent not in CATEGORY_INTENTS[self.category]:
            raise ValueError(f"the intent {self.intent} is not asked in category {self.category}")
        if len(set(self.cv_ids)) != len(self.cv_ids):
            raise ValueError(f"a CV id appears twice in the cv_ids of {self.id}")
        wanted = CATEGORY_CV_COUNTS.get(self.category)
        if wanted is not None and len(self.cv_ids) != wanted:
            raise ValueError(
                f"category {self.category} carries {wanted} CV(s), not {len(self.cv_ids)}"
            )
        if isinstance(self.gold, MatchGold) and (found := self.gold.problems(self.cv_ids)):
            raise ValueError("; ".join(found))
        return self

    @property
    def gold_uris(self) -> tuple[str, ...]:
        """The occupation URIs of the gold; empty for a gold that names none."""
        return self.gold.occupation_uris if isinstance(self.gold, _OccupationGold) else ()

    @property
    def gold_skill_uris(self) -> tuple[str, ...]:
        """The skill URIs of the gold (C and D), without repeats; empty for the other categories."""
        if isinstance(self.gold, CvSkillsGold):
            return self.gold.skill_uris
        if isinstance(self.gold, MatchGold):
            return tuple(
                dict.fromkeys(uri for uris in self.gold.covered_essential.values() for uri in uris)
            )
        return ()


class EvalCv(_Frozen):
    """One synthetic CV of the eval set, as the manifest describes it."""

    cv_id: PlainId
    file: Text
    title: Text
    occupation_uri: OccupationUri
    occupation_label: Text
    note: Text
    path: Path


# --- the loaders -------------------------------------------------------------------------------


def _read_list(path: Path) -> list[Any]:
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise QuestionSetError(f"{path.name}: the file cannot be read: {error}") from error
    if loaded is not None and not isinstance(loaded, list):
        raise QuestionSetError(f"{path.name}: a list of entries is expected")
    if not loaded:  # a cut or emptied file must stop the harness, not measure nothing
        raise QuestionSetError(f"{path.name}: the file has no entries")
    return loaded


def load_eval_cvs(path: Path = MANIFEST_PATH) -> tuple[EvalCv, ...]:
    """The CVs of the manifest; a duplicate id, a bad entry or a missing file is an error."""
    cvs: list[EvalCv] = []
    for number, entry in enumerate(_read_list(path), start=1):
        if not isinstance(entry, dict):
            raise QuestionSetError(f"{path.name}, entry {number}: a mapping is expected")
        try:
            cv = EvalCv.model_validate({**entry, "path": path.parent / str(entry.get("file"))})
        except ValidationError as error:
            raise QuestionSetError(f"{path.name}, entry {number}: {error}") from error
        if any(other.cv_id == cv.cv_id for other in cvs):
            raise QuestionSetError(f"{path.name}: the CV id {cv.cv_id} appears twice")
        if not cv.path.is_file():
            raise QuestionSetError(f"{path.name}: the file of {cv.cv_id} is missing")
        cvs.append(cv)
    return tuple(cvs)


def load_questions(
    path: Path = QUESTIONS_PATH, manifest: Path = MANIFEST_PATH
) -> tuple[Question, ...]:
    """The questions of the file, checked: unique ids, known fields, every CV in the manifest."""
    known_cvs = {cv.cv_id for cv in load_eval_cvs(manifest)}
    questions: list[Question] = []
    for number, entry in enumerate(_read_list(path), start=1):
        try:
            question = Question.model_validate(entry)
        except ValidationError as error:
            raise QuestionSetError(f"{path.name}, question {number}: {error}") from error
        if any(other.id == question.id for other in questions):
            raise QuestionSetError(f"{path.name}: the id {question.id} appears twice")
        unknown = [cv_id for cv_id in question.cv_ids if cv_id not in known_cvs]
        if unknown:
            raise QuestionSetError(f"{path.name}, {question.id}: unknown CV {', '.join(unknown)}")
        questions.append(question)
    return tuple(questions)


def gold_problems(
    catalogue: Catalogue, questions: tuple[Question, ...] | list[Question]
) -> list[str]:
    """Every gold URI that is not of the right kind or not essential, one sentence each."""
    problems: list[str] = []
    for question in questions:
        problems += _occupation_problems(catalogue, question)
        problems += _skill_problems(catalogue, question)
    return problems


def _occupation_problems(catalogue: Catalogue, question: Question) -> list[str]:
    problems: list[str] = []
    for uri in question.gold_uris:
        if catalogue.exists(uri, "occupation"):
            continue
        kind = "a skill, not an occupation" if catalogue.exists(uri) else "unknown"
        problems.append(f"{question.id}: {uri} is {kind}")
    return problems


def _skill_problems(catalogue: Catalogue, question: Question) -> list[str]:
    gold = question.gold
    if isinstance(gold, CvSkillsGold):
        return [
            f"{question.id}: {uri} is {_not_a_skill(catalogue, uri)}"
            for uri in gold.skill_uris
            if not catalogue.exists(uri, "skill")
        ]
    if isinstance(gold, MatchGold) and catalogue.exists(gold.occupation_uris[0], "occupation"):
        essential = set(catalogue.skills_of(gold.occupation_uris[0]).essential)
        return [
            f"{question.id}: {uri} is not an essential skill of the occupation"
            for uris in gold.covered_essential.values()
            for uri in uris
            if uri not in essential
        ]
    return []


def _not_a_skill(catalogue: Catalogue, uri: str) -> str:
    return "an occupation, not a skill" if catalogue.exists(uri) else "unknown"


# --- the evidence of the gold skills -------------------------------------------------------------


class GoldSkill(_Frozen):
    """One gold skill of a CV, the number of the line that proves it, and how the code meets it.

    `line` is the number the guard gives the line (non-blank lines, from 1). `exact` means the
    line starts with a label of the skill; `needs_confirmation` means it states the skill in other
    words, so only a human confirmation makes it covered.
    """

    cv_id: PlainId
    uri: SkillUri
    label: Text
    line: int = Field(ge=1)
    match: Match


def load_gold_skills(path: Path = GOLD_SKILLS_PATH) -> tuple[GoldSkill, ...]:
    """The gold skills of the file; a bad entry names the file and its number."""
    skills: list[GoldSkill] = []
    for number, entry in enumerate(_read_list(path), start=1):
        try:
            skills.append(GoldSkill.model_validate(entry))
        except ValidationError as error:
            raise QuestionSetError(f"{path.name}, entry {number}: {error}") from error
    return tuple(skills)


def _expected_skills(question: Question) -> dict[str, tuple[str, ...]]:
    gold = question.gold
    if isinstance(gold, CvSkillsGold):
        return {question.cv_ids[0]: gold.skill_uris}
    if isinstance(gold, MatchGold):
        return dict(gold.covered_essential)
    return {}


def gold_skill_problems(
    questions: tuple[Question, ...] | list[Question],
    skills: tuple[GoldSkill, ...] | list[GoldSkill],
) -> list[str]:
    """Where the skills of the evidence file and the gold of C and D disagree, one sentence each."""
    expected = {
        cv: uris for question in questions for cv, uris in _expected_skills(question).items()
    }
    found: dict[str, list[str]] = {}
    for skill in skills:
        found.setdefault(skill.cv_id, []).append(skill.uri)
    problems: list[str] = []
    for cv_id in sorted(set(expected) | set(found)):
        listed = found.get(cv_id, [])
        if len(set(listed)) != len(listed):
            problems.append(f"{cv_id}: a skill has two evidence entries")
        if set(listed) != set(expected.get(cv_id, ())):
            problems.append(f"{cv_id}: the evidence entries and the gold name different skills")
    return problems
