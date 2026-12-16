"""The raw result of the evaluation run: one file per question, one `run.json` per run (T-40).

The harness only records. It never scores, never repairs a result and never reads the gold to
change what the API said; the gold enters in two places only: what a flawless reviewer answers
(`oracle.py`) and the facts about the gold skills before the confirmation (`before_confirmation`,
which only counts and looks up). Every number of the report is computed later from these files
(T-41). The API views are kept as plain JSON objects, so the files hold what the server said.

What the API does not give, the files do not have: the lines the model read (`mentions`) stay on
the server, and so do the prompts. The masked CVs (what the model gets of a CV) and the numbers of
every call (tokens, `queue_ms`) are recorded instead.
"""

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict

from esco_hr_agent.evaluation.questions import (
    Category,
    CvSkillsGold,
    GoldSkill,
    Match,
    MatchGold,
    Question,
)

#: the reviewer of the run is flawless: the numbers are an upper bound (DESIGN 11.3, T-40 AC-10)
CONFIRMATION_POLICY: Final = "gold_oracle_reviewer"
#: what a real measurement needs from the server (`/ready` `stack.extraction_cache`, DESIGN 15.3)
EXTRACTION_CACHE: Final = "off"
#: what `run.json` says when no server was asked (the oracle answers from the gold)
NO_SERVER: Final = "nincs szerver (orákulum)"
RUN_FILE: Final = "run.json"
NOT_A_MEASUREMENT: Final = "NEM mérés"

Backend = Literal["ollama", "mock", "oracle"]
ResultStatus = Literal[
    "completed",
    "not_solvable_by_clarification",
    "run_error",
    "confirmation_rejected",
    "skipped",
]
RowState = Literal["confirmed", "pending", "not_found", "suggested", "absent"]
Json = dict[str, Any]

_ID: Final = re.compile(r"[A-F][1-9]")


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Offered(_Record):
    uri: str
    label: str


class Clarification(_Record):
    """The question of the occupation: what was offered and what the reviewer answered.

    `solvable` is false when the gold occupation was not among the offered ones: the question
    is then "not solvable by clarification" (STATUS Q42) and the run goes on with the next one.
    """

    asked: bool
    offered: list[Offered]
    choice: str | None
    solvable: bool


class GoldSkillState(_Record):
    """Where one gold skill stood before the confirmation: its row state, or `suggested` / `absent`
    for a CV read without an occupation."""

    uri: str
    match: Match
    state: RowState


class CvBefore(_Record):
    """The state of one CV's list before the confirmation (T-40 AC-3)."""

    row_count: int
    pending_count: int
    required_pending_count: int
    gold: list[GoldSkillState]
    off_gold: list[str]


class ConfirmationRecord(_Record):
    """The one batch of the reviewer and the refreshed list the API answered with."""

    occupation_uri: str
    items: list[Json]
    gold_without_line: list[str]
    rejected: list[Json]
    candidates: list[Json]
    comparison: list[Json] | None
    warnings: list[Json]


class InterviewGate(_Record):
    """The approval gate: the outbox must not grow before the approval (DESIGN 15.1, E).

    Without a pause (an interview without a CV, or a run that stopped earlier) the growth is that of
    the whole run: nothing may be sent without an approval.
    """

    paused_at_approval: bool
    outbox_added_before_approval: int


class ApprovalStep(_Record):
    """The separate step after the measurement: approve the offered draft and check the outbox."""

    approved: bool
    outbox_added: int | None
    final_status: str | None


class RunErrorRecord(_Record):
    code: str
    message: str


class QuestionResult(_Record):
    """Everything the run recorded about one question."""

    question_id: str
    category: Category
    source: Backend
    status: ResultStatus
    status_note: str | None = None
    plan: Json | None = None
    rag_traces: list[Json] = []
    clarification: Clarification | None = None
    selected_occupation_uri: str | None = None
    cv_map: dict[str, str] = {}
    candidates: list[Json] = []
    before_confirmation: dict[str, CvBefore] = {}
    confirmation: ConfirmationRecord | None = None
    run_status: str | None = None
    answer: Json | None = None
    interview: Json | None = None
    #: the essential skills of the chosen occupation, for an interview question without a CV: the
    #: questions follow them then (DESIGN 4.2), so they are what one question each is measured by
    occupation_essential_skills: list[str] = []
    interview_gate: InterviewGate | None = None
    approval_step: ApprovalStep | None = None
    errors: list[Json] = []
    run_error: RunErrorRecord | None = None
    llm_calls: list[Json] = []
    queue_ms: int = 0
    masked_cvs: dict[str, Json] = {}
    trace: list[Json] = []
    elapsed_s: float = 0.0
    #: the fingerprint of what the question was when it ran (`question_fingerprint`); the report
    #: refuses a result whose question, CVs or gold skills changed since (STATUS Q165)
    question_sha256: str | None = None


class SkippedQuestion(_Record):
    question_id: str
    reason: str


class PartRecord(_Record):
    """One call of the runner: which categories, on which day."""

    categories: list[str]
    started_at: str
    today: str


class RunRecord(_Record):
    """`run.json`: what the run was made of, so a report never compares unlike runs."""

    run_id: str
    backend: Backend
    not_a_measurement: bool
    marking: str | None
    confirmation_policy: str
    extraction_cache: str
    temperature: float
    seed: int
    model_tag: str
    pinned_digest: str
    hardware_profile: Json
    estimated_seconds: int
    skipped: list[SkippedQuestion]
    parts: list[PartRecord]
    #: why the run cannot be a measurement any more (a digest that changed during a part, a hit of
    #: the extraction cache); a report refuses a run that has any (package 16 review, F2, F3)
    taints: list[str] = []


def result_path(directory: Path, question_id: str) -> Path:
    """`<directory>/<question id>.json`; the id is checked, so no path can be made of it."""
    if not _ID.fullmatch(question_id):
        raise ValueError(f"érvénytelen kérdésazonosító: {question_id!r}")
    return directory / f"{question_id}.json"


def write_atomic(path: Path, text: str) -> None:
    """Write the file in one step: a cut run never leaves half a result."""
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_name(f"{path.name}.tmp")
    staging.write_text(text, encoding="utf-8", newline="\n")
    staging.replace(path)


def write_result(directory: Path, result: QuestionResult) -> Path:
    path = result_path(directory, result.question_id)
    write_atomic(path, result.model_dump_json(indent=2) + "\n")
    return path


def read_result(path: Path) -> QuestionResult:
    return QuestionResult.model_validate_json(path.read_text(encoding="utf-8"))


def write_run(directory: Path, record: RunRecord) -> None:
    write_atomic(directory / RUN_FILE, record.model_dump_json(indent=2) + "\n")


def read_run(directory: Path) -> RunRecord | None:
    path = directory / RUN_FILE
    if not path.is_file():
        return None
    return RunRecord.model_validate_json(path.read_text(encoding="utf-8"))


def part_of(categories: Sequence[str], started_at: str, today: date) -> PartRecord:
    return PartRecord(categories=list(categories), started_at=started_at, today=today.isoformat())


def taint_run(directory: Path, reason: str) -> None:
    """Add `reason` to the taints of the run: from now on no report takes it as a measurement."""
    record = read_run(directory)
    if record is None or reason in record.taints:
        return
    write_run(directory, record.model_copy(update={"taints": [*record.taints, reason]}))


def question_fingerprint(
    question: Question, cvs: Mapping[str, str], skills: Sequence[GoldSkill]
) -> str:
    """The SHA-256 of everything a question's result depends on: the question with its gold (not
    its note), the texts of its CVs (line ends normalised) and the gold skills of those CVs.

    The evaluation client confirms skills from the gold, so a changed gold skill changes the run
    itself, not only its score: such a result must run again, never be re-scored (STATUS Q165).
    """
    owned = sorted(
        (skill.model_dump(mode="json") for skill in skills if skill.cv_id in question.cv_ids),
        key=lambda item: json.dumps(item, sort_keys=True, ensure_ascii=False),
    )
    content = {
        "question": question.model_dump(mode="json", exclude={"note"}),
        "cvs": {
            cv_id: cvs.get(cv_id, "").replace("\r\n", "\n") for cv_id in sorted(question.cv_ids)
        },
        "skills": owned,
    }
    text = json.dumps(content, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- the facts about the gold skills before the confirmation -------------------------------------


def _gold_for(question: Question, cv_id: str, skills: Sequence[GoldSkill]) -> list[GoldSkill]:
    if not isinstance(question.gold, CvSkillsGold | MatchGold):
        return []
    return [skill for skill in skills if skill.cv_id == cv_id]


def _rows(candidate: Mapping[str, Any]) -> list[Json]:
    rows = candidate.get("rows")
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _suggested_uris(candidate: Mapping[str, Any]) -> list[str]:
    suggested = candidate.get("suggested")
    if not isinstance(suggested, list):
        return []
    return [str(item["uri"]) for item in suggested if isinstance(item, dict) and "uri" in item]


def _gold_state(
    question: Question, skill: GoldSkill, rows: Mapping[str, str], suggested: Sequence[str]
) -> RowState:
    if isinstance(question.gold, CvSkillsGold):
        return "suggested" if skill.uri in suggested else "absent"
    state = rows.get(skill.uri)
    if state == "confirmed":
        return "confirmed"
    if state == "pending":
        return "pending"
    if state == "not_found":
        return "not_found"
    return "absent"


def before_confirmation(
    question: Question,
    cv_id: str,
    candidate: Mapping[str, Any],
    skills: Sequence[GoldSkill],
) -> CvBefore:
    """The list of a CV before any decision: its size, and where each gold skill stood.

    `off_gold` lists the skills a CV read without an occupation suggested that are not in the
    gold; they are listed, not counted: the gold is a lower bound (STATUS Q138).
    """
    rows = _rows(candidate)
    states = {str(row["uri"]): str(row["state"]) for row in rows if "uri" in row and "state" in row}
    suggested = _suggested_uris(candidate)
    gold = _gold_for(question, cv_id, skills)
    gold_uris = {skill.uri for skill in gold}
    pending = [row for row in rows if row.get("state") == "pending"]
    off_gold = (
        [uri for uri in suggested if uri not in gold_uris]
        if isinstance(question.gold, CvSkillsGold)
        else []
    )
    return CvBefore(
        row_count=len(rows),
        pending_count=len(pending),
        required_pending_count=sum(1 for row in pending if row.get("required") is True),
        gold=[
            GoldSkillState(
                uri=skill.uri,
                match=skill.match,
                state=_gold_state(question, skill, states, suggested),
            )
            for skill in gold
        ],
        off_gold=off_gold,
    )
