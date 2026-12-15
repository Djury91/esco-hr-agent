"""The shared data models of the agent (DESIGN 5.1, 11.3): what nodes read, write and checkpoint.

Every model is frozen, refuses unknown fields and never echoes a refused value in its error
message (the value may be personal data). Sequences are tuples, so a model equals itself after
a checkpoint round trip. Later cards may add fields but not rename them.
"""

import math
import re
from datetime import datetime
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

from esco_hr_agent.rag.state import RagHit, Verdict

Intent = Literal["job_profile", "cv_match", "cv_skills", "interview_prep", "out_of_scope"]
RunStatus = Literal["done", "no_result", "needs_input", "unavailable", "rejected"]
PiiKind = Literal["NÉV", "EMAIL", "TEL", "CÍM", "SZÜLDÁT", "ÉLETKOR", "TAJ", "ADÓ", "SZIG", "URL"]

MAX_CANDIDATES = 5

_PLACEHOLDER = re.compile(rf"\[(?P<kind>{'|'.join(get_args(PiiKind))})_[0-9]+\]")
#: where a masked text came from: the user's message or one CV
PII_SOURCE = re.compile(r"message|cv:[A-Za-z0-9_-]+")


def candidate_alias(position: int) -> str:
    """The neutral name of the candidate at `position` (0 is "A jelölt"); no ranking is implied."""
    if not 0 <= position < MAX_CANDIDATES:
        raise ValueError(f"candidate position must be 0..{MAX_CANDIDATES - 1}")
    return f"{chr(ord('A') + position)} jelölt"


class _Model(BaseModel):
    """The configuration of every model of this module, written once."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


# --- the request (written by the API, read-only for the graph) ---------------------------------


class Confirmation(_Model):
    """The user's decision on one skill of one CV for one occupation (DESIGN 11.3)."""

    cv_id: str
    occupation_uri: str
    skill_uri: str
    decision: Literal["has", "has_not"]
    line: int | None = None


class InterviewOptions(_Model):
    """The interview wishes of the user; the code checks them in `prepare_interview`."""

    interviewers: tuple[str, ...] = ()
    duration_min: int = 60
    highlighted: tuple[str, ...] = ()


class ChatRequest(_Model):
    """One turn as the API hands it over. It holds the id of the raw message, never its text."""

    message_ref: str
    cv_ids: tuple[str, ...] = ()
    session_occupation_uri: str | None = None
    confirmations: tuple[Confirmation, ...] = ()
    intent_hint: Intent | None = None
    interview_options: InterviewOptions | None = None
    reselect: bool = False
    session_id: str | None = None


# --- the input guard (written by `guard_input`) ------------------------------------------------


class InputStatus(_Model):
    """The verdict of the guard; `reason` is a fixed Hungarian text without any user content."""

    status: Literal["ok", "rejected"]
    reason: str | None = None


class PiiFinding(_Model):
    """One masked item: its kind, placeholder and source, never the value itself.

    The placeholder must be `[KIND_n]` of the same kind, so a raw value cannot be stored here.
    """

    kind: PiiKind
    placeholder: str
    source: str

    @model_validator(mode="after")
    def _only_a_placeholder_of_the_kind(self) -> "PiiFinding":
        found = _PLACEHOLDER.fullmatch(self.placeholder)
        if found is None or found["kind"] != self.kind:
            raise ValueError("placeholder must look like [KIND_n] of the same kind")
        if PII_SOURCE.fullmatch(self.source) is None:
            raise ValueError("source must be 'message' or 'cv:<cv_id>'")
        return self


class MaskedCv(_Model):
    """A CV after masking, in numbered lines: the only form of a CV the model ever sees."""

    cv_id: str
    lines: dict[int, str]
    sha256: str
    injection_lines: tuple[int, ...] = ()
    header_lines: tuple[int, ...] = ()
    pii_counts: dict[str, int] = Field(default_factory=dict)
    char_count: int = 0

    @property
    def text(self) -> str:
        """The lines in line-number order, joined by newlines."""
        return "\n".join(self.lines[number] for number in sorted(self.lines))


# --- the plan (written by `plan`) --------------------------------------------------------------


class SchedulingConstraints(_Model):
    """The day wishes the model read from the message; the code verifies them (DESIGN 8.4)."""

    weekday: (
        Literal["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"] | None
    ) = None
    part_of_day: Literal["morning", "afternoon"] | None = None
    week: Literal["this_week", "next_week"] | None = None


class Plan(_Model):
    """The checked plan: `intent` is always one of the allowed labels, whoever proposed it."""

    intent: Intent
    job_title: str | None = None
    target_candidate: str | None = None
    constraints: SchedulingConstraints | None = None
    subtasks: tuple[str, ...] = ()
    source: Literal["llm", "hint", "fallback"]


# --- the occupation (written by `select_occupation`) -------------------------------------------


class OccupationRef(_Model):
    """The chosen ESCO occupation with the URIs of its skills; the label is Hungarian."""

    uri: str
    label: str
    lang: str
    isco_code: str
    essential_skills: tuple[str, ...] = ()
    optional_skills: tuple[str, ...] = ()


class OccupationOption(_Model):
    """One occupation offered to the user in the clarification."""

    uri: str
    label: str
    lang: str
    isco_code: str
    summary: str


class Clarification(_Model):
    """The question and the closed set of options; `choice` is an offered URI or "none"."""

    question: str
    options: tuple[OccupationOption, ...]
    choice: str | None = None


# --- the assessment of one CV (written by `assess_candidate`) ----------------------------------


class Mention(_Model):
    """A skill mention of the CV with its line and the search verdict; the line is a real one."""

    line: int
    text: str
    hu_term: str
    en_term: str
    verdict: Verdict
    candidates: tuple[RagHit, ...] = ()


class SkillRow(_Model):
    """One skill of the occupation; only `exact` or user-confirmed rows count as `confirmed`."""

    uri: str
    label: str
    lang: str
    required: bool
    state: Literal["confirmed", "pending", "not_found"]
    origin: Literal["exact", "user"] | None = None
    evidence_lines: tuple[int, ...] = ()


class SkillGapResult(_Model):
    """The skill gap, computed by code. There is no coverage while an essential skill is pending."""

    essential_matched: tuple[str, ...] = ()
    essential_pending: tuple[str, ...] = ()
    essential_not_found: tuple[str, ...] = ()
    optional_matched: tuple[str, ...] = ()
    optional_pending: tuple[str, ...] = ()
    optional_not_found: tuple[str, ...] = ()
    unknown_skills: tuple[str, ...] = ()
    essential_coverage: float | None = None

    @model_validator(mode="after")
    def _no_coverage_before_the_decision(self) -> "SkillGapResult":
        coverage = self.essential_coverage
        if coverage is None:
            return self
        if not math.isfinite(coverage) or not 0.0 <= coverage <= 1.0:
            raise ValueError("coverage must lie between 0 and 1")
        if self.essential_pending:
            raise ValueError("coverage is undefined while an essential skill is pending")
        return self


class CandidateAssessment(_Model):
    """The result for one CV; the reducer keeps one per `cv_id`, in upload order.

    `occupation_uri` is the occupation the rows were built for (`None`: none, or saved before the
    field existed), so a later change of the session's occupation cannot reuse them (T-24).
    """

    cv_id: str
    alias: str
    status: Literal["ok", "partial", "unreadable", "llm_error"]
    mentions: tuple[Mention, ...] = ()
    rows: tuple[SkillRow, ...] = ()
    unmatched: tuple[Mention, ...] = ()
    unread_lines: tuple[int, ...] = ()
    drops: dict[str, int] = Field(default_factory=dict)
    gap: SkillGapResult | None = None
    occupation_uri: str | None = None


class CandidateTask(_Model):
    """The input of one `assess_candidate` branch, built by a router and nothing else.

    It carries only this candidate's data, so a branch cannot see another candidate.
    """

    cv_id: str
    alias: str
    cv: MaskedCv
    mode: Literal["skills_only", "match"]
    occupation: OccupationRef | None = None
    confirmations: tuple[Confirmation, ...] = ()
    session_id: str | None = None


# --- the interview (written by `prepare_interview` and `approve_and_send`) ---------------------


class Slot(_Model):
    """A common free time of all participants."""

    start: datetime
    end: datetime
    participants: tuple[str, ...]


class InvitationDraft(_Model):
    """The invitation text with a placeholder recipient; `draft_hash` ties an approval to it.

    `cv_id` names the candidate whose address is looked up at sending (`None` on the route without
    a CV); `slot` is the interview time. Both are part of the hash.
    """

    draft_id: str
    cv_id: str | None
    subject: str
    body: str
    recipient_placeholder: str
    slot: Slot
    draft_hash: str


class InterviewQuestion(_Model):
    """A question about one skill that the CV does not evidence."""

    skill_uri: str
    skill_label: str
    question: str
    source: Literal["llm", "template"]


class InterviewPack(_Model):
    """Everything prepared for one candidate: questions, free times and the draft, if any."""

    candidate_alias: str
    questions: tuple[InterviewQuestion, ...] = ()
    pending_count: int = 0
    fallback_reason: str | None = None
    day_confirmation: str | None = None
    slots: tuple[Slot, ...] = ()
    draft: InvitationDraft | None = None


class ApprovalDecision(_Model):
    """The human decision on a draft; it counts only with the hash of that very draft."""

    decision: Literal["approve", "reject"]
    draft_hash: str
    edited_body: str | None = None


class SendReceipt(_Model):
    """The proof that an approved draft was sent (written after the approval only)."""

    sent_at: datetime
    outbox_id: str
    draft_hash: str


# --- the answer (written by `compose_answer`) --------------------------------------------------


class ComparisonRow(_Model):
    """One candidate in the comparison; `rank` is by coverage and `tied` marks equal coverage."""

    cv_id: str
    alias: str
    coverage: float
    rank: int
    tied: bool


class Comparison(_Model):
    """The comparison table; it exists only when no essential skill is pending."""

    rows: tuple[ComparisonRow, ...]


class AnswerSection(_Model):
    """A titled part of the answer."""

    title: str
    text: str


class Citation(_Model):
    """A checked source of the answer; `uri` is set for ESCO items."""

    number: int
    text: str
    uri: str | None = None


class Answer(_Model):
    """The Hungarian answer.

    `dropped` holds one reason for each sentence of the summary that the code left out, never the
    sentence itself: the whole answer goes to the client. `kept` is how many sentences of the
    summary stayed. `citations` are the facts that the kept sentences cite, with the numbers they
    had in the prompt.
    """

    text: str
    sections: tuple[AnswerSection, ...] = ()
    citations: tuple[Citation, ...] = ()
    dropped: tuple[str, ...] = ()
    kept: int = 0
    comparison: Comparison | None = None

    @property
    def dropped_count(self) -> int:
        """How many sentences the code dropped."""
        return len(self.dropped)


class ErrorEvent(_Model):
    """A failure or a note of a node; a `fatal` one sends every router to the answer."""

    code: str
    node: str
    message: str
    fatal: bool
