"""The eval question set: its schema, its loader and the check of the gold URIs (T-38, DESIGN 15.1).

`eval/questions.hu.yaml` holds the questions, `data/synthetic/eval/manifest.yaml` the synthetic CVs
they use. The gold is a set of ESCO URIs or a few flags, never a calendar date (the harness counts
the date from the day of the run). The loader refuses anything it does not know, so a typo in the
set is an error and not a question that silently measures nothing. The categories C and D come with
T-39; until then the loader names them and stops.
"""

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

Category = Literal["A", "B", "C", "D", "E", "F"]
Day = Literal["hétfő", "kedd", "szerda", "csütörtök", "péntek"]
Part = Literal["délelőtt", "délután"]
Week = Literal["this", "next"]

#: the intents each category may ask for
CATEGORY_INTENTS: Final[dict[str, frozenset[Intent]]] = {
    "A": frozenset({"job_profile"}),
    "B": frozenset({"job_profile"}),
    "C": frozenset({"cv_skills"}),
    "D": frozenset({"cv_match"}),
    "E": frozenset({"interview_prep"}),
    "F": frozenset({"cv_match", "out_of_scope"}),
}

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
PlainId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]+$")]
OccupationUri = Annotated[
    str, StringConstraints(pattern=r"^http://data\.europa\.eu/esco/occupation/[0-9a-f-]{36}$")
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


Gold = JobGold | AmbiguousGold | InterviewGold | InjectionGold | TwinGold | ScopeGold

_GOLD_BY_ID: Final[dict[str, type[_Frozen]]] = {
    "F1": InjectionGold,
    "F2": TwinGold,
    "F3": ScopeGold,
}
_GOLD_BY_CATEGORY: Final[dict[str, type[_Frozen]]] = {
    "A": JobGold,
    "B": AmbiguousGold,
    "E": InterviewGold,
}


def _gold_model(category: object, identifier: object) -> type[_Frozen] | None:
    if category in {"C", "D"}:
        raise ValueError("the gold of the categories C and D is defined by T-39")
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
        return self

    @property
    def gold_uris(self) -> tuple[str, ...]:
        """The occupation URIs of the gold; empty for a gold that names none."""
        return self.gold.occupation_uris if isinstance(self.gold, _OccupationGold) else ()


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
    if loaded is None:
        return []
    if not isinstance(loaded, list):
        raise QuestionSetError(f"{path.name}: a list of entries is expected")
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
    """Every gold URI that is not an occupation of the catalogue, one sentence each."""
    problems: list[str] = []
    for question in questions:
        for uri in question.gold_uris:
            if catalogue.exists(uri, "occupation"):
                continue
            kind = "a skill, not an occupation" if catalogue.exists(uri) else "unknown"
            problems.append(f"{question.id}: {uri} is {kind}")
    return problems
