"""The bodies of the requests and answers of the API (DESIGN 11.1). None carries the text of a CV.

The views of a run (`TraceView`, `RagTraceView`, `CandidateView`, ...) are built from named fields,
one by one, never by dumping a state or an update: a field that is not named here cannot leave the
server, whatever a node puts into the state later. A view never holds the raw message, the text of
a CV or the text of an exception. The events of the stream (`NodeStart`, ..., `RunError`) share one
base, `StreamEvent`, so that the encoder needs nothing but the class.
"""

from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Any, ClassVar, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from esco_hr_agent.domain import (
    Answer,
    CandidateAssessment,
    Citation,
    Comparison,
    ErrorEvent,
    InterviewOptions,
    InterviewPack,
    InterviewQuestion,
    MaskedCv,
    Plan,
    RunStatus,
    SchedulingConstraints,
    SendReceipt,
    SkillGapResult,
    SkillRow,
    Slot,
)
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.esco.links import portal_link
from esco_hr_agent.esco.models import Description, FallbackField, LabelLists, PreferredLabel
from esco_hr_agent.graph.render import (
    Suggestion,
    is_skills_only,
    suggestions_of,
    unmatched_of,
    vetted_suggestions,
)
from esco_hr_agent.llm.base import LlmCallRecord, ServerError
from esco_hr_agent.rag.state import RagAttempt, RagHit, RagTrace
from esco_hr_agent.retrieval.base import QueryVariants
from esco_hr_agent.tools.outbox import OutboxEntry
from esco_hr_agent.tools.questions import template_question
from esco_hr_agent.trace import TraceEvent


class _Body(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Health(_Body):
    status: str = "ok"


class ModelView(_Body):
    """The label and the digest of the model this server runs."""

    label: str
    digest: str


class StackView(_Body):
    """The settings of this server a measurement must know (STATUS Q146): the load test reads
    them here, not from its own environment. `use_mmap` goes to Ollama with every call; `None`
    means it is not sent, and Ollama's CPU default (off) holds."""

    extraction_cache: Literal["on", "off"]
    use_mmap: bool | None


class ReadyResponse(_Body):
    """`reasons` are Hungarian sentences, one per missing condition; `features` are sorted. The
    model and the hardware profile are what the UI shows next to the answer (T-26); `stack` is
    for the load test (T-46)."""

    ready: bool
    reasons: list[str]
    mock: bool
    features: list[str]
    model: ModelView
    hw_profile: str
    stack: StackView


class SessionCreated(_Body):
    session_id: str


class CvSummary(_Body):
    cv_id: str
    alias: str
    sha256: str


class SessionSummary(_Body):
    session_id: str
    occupation_uri: str | None
    cvs: list[CvSummary]


class CvUploaded(_Body):
    cv_id: str
    alias: str
    pages: int
    estimated_seconds: int


# --- the requests ------------------------------------------------------------------------------

#: the intents a button may name; `out_of_scope` is a verdict of the plan, never a request
IntentHint = Literal["job_profile", "cv_match", "cv_skills", "interview_prep"]


class _Request(BaseModel):
    """A request body: no unknown field, no coercion (`"true"` is not a boolean)."""

    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


MAX_INTERVIEWERS: Final = 5
MAX_HIGHLIGHTED: Final = 5
#: an ESCO skill URI is well under this; a longer item is no skill and would only fill the state
MAX_HIGHLIGHT_CHARS: Final = 200
MIN_DURATION_MIN: Final = 15
MAX_DURATION_MIN: Final = 240
#: the longest letter a user may send back from the approval
MAX_EDITED_BODY: Final = 5000


class InterviewOptionsBody(_Request):
    """The interview wishes of a message. The names of the interviewers are checked against the
    calendars of the server by the route; the rest is checked here, strictly (a duration that
    is not positive breaks the finder, a huge one overflows it)."""

    interviewers: list[str] = Field(default_factory=list, max_length=MAX_INTERVIEWERS)
    duration_min: int = Field(default=60, ge=MIN_DURATION_MIN, le=MAX_DURATION_MIN)
    highlighted: list[Annotated[str, Field(max_length=MAX_HIGHLIGHT_CHARS)]] = Field(
        default_factory=list, max_length=MAX_HIGHLIGHTED
    )

    @field_validator("interviewers")
    @classmethod
    def _each_once(cls, names: list[str]) -> list[str]:
        if len(set(names)) != len(names):
            raise ValueError("an interviewer is named twice")
        return names

    def as_options(self) -> InterviewOptions:
        return InterviewOptions(
            interviewers=tuple(self.interviewers),
            duration_min=self.duration_min,
            highlighted=tuple(self.highlighted),
        )


class MessageBody(_Request):
    """`POST /v1/sessions/{id}/messages`; `cv_ids` left out means every CV of the session."""

    message: str
    cv_ids: list[str] | None = None
    intent_hint: IntentHint | None = None
    interview_options: InterviewOptionsBody | None = None
    reselect: bool = False

    @field_validator("message")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("the message is empty")
        return value


class ClarifyValue(_Request):
    """The answer to the question of the occupation: an offered URI or `none`."""

    choice: str


class ApprovalValue(_Request):
    """The decision on a draft: the hash it is about and, on approval, the edited letter.

    The hash and the letter are checked against the open question before the run goes on.
    """

    decision: Literal["approve", "reject"]
    draft_hash: str
    edited_body: str | None = Field(default=None, max_length=MAX_EDITED_BODY)


class ResumeBody(_Request):
    """`POST /v1/runs/{thread_id}/resume`: exactly one of the two values."""

    clarify: ClarifyValue | None = None
    approval: ApprovalValue | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> Self:
        if (self.clarify is None) == (self.approval is None):
            raise ValueError("exactly one of clarify and approval is needed")
        return self


class ConfirmationItem(_Request):
    """One decision of a batch. A `has` names the CV line that shows the skill."""

    cv_id: str
    skill_uri: str
    decision: Literal["has", "has_not"]
    line: int | None = None


class ConfirmationsBody(_Request):
    """`PUT /v1/sessions/{id}/confirmations`: the decisions of one occupation, as one batch."""

    occupation_uri: str
    items: list[ConfirmationItem] = Field(min_length=1)


# --- the views of a run ------------------------------------------------------------------------

RunState = Literal["running", "paused", "finished", "failed"]


class ServerErrorView(_Body):
    code: int
    lost_ms: int

    @classmethod
    def of(cls, error: ServerError) -> Self:
        return cls(code=error.code, lost_ms=error.lost_ms)


class LlmCallView(_Body):
    """One model call: the numbers of the load test and the evaluation, never the prompt."""

    prompt_name: str
    prompt_tokens: int
    output_tokens: int
    queue_ms: int
    duration_ms: int
    repaired: bool
    cache_hit: bool
    outcome: str
    model: str
    digest: str
    server_errors: list[ServerErrorView]
    prompt_eval_duration: int
    eval_duration: int
    load_duration: int

    @classmethod
    def of(cls, record: LlmCallRecord) -> Self:
        return cls(
            prompt_name=record.prompt_name,
            prompt_tokens=record.prompt_tokens,
            output_tokens=record.output_tokens,
            queue_ms=record.queue_ms,
            duration_ms=record.duration_ms,
            repaired=record.repaired,
            cache_hit=record.cache_hit,
            outcome=record.outcome,
            model=record.model,
            digest=record.digest,
            server_errors=[ServerErrorView.of(error) for error in record.server_errors],
            prompt_eval_duration=record.prompt_eval_duration,
            eval_duration=record.eval_duration,
            load_duration=record.load_duration,
        )


class TraceView(_Body):
    """One node run of the trace (`TraceEvent`)."""

    node: str
    started_at: datetime
    ended_at: datetime
    elapsed_ms: int
    llm_calls: list[LlmCallView]

    @classmethod
    def of(cls, event: TraceEvent) -> Self:
        return cls(
            node=event.node,
            started_at=event.started_at,
            ended_at=event.ended_at,
            elapsed_ms=event.elapsed_ms,
            llm_calls=[LlmCallView.of(call) for call in event.llm_calls],
        )


class QueryView(_Body):
    raw: str
    hu: str
    en: str

    @classmethod
    def of(cls, query: QueryVariants) -> Self:
        return cls(raw=query.raw, hu=query.hu, en=query.en)


class HitView(_Body):
    """A hit with its dense cosine (`None` when the dense search did not find it)."""

    uri: str
    label: str
    lang: str
    cos: float | None

    @classmethod
    def of(cls, hit: RagHit) -> Self:
        return cls(uri=hit.uri, label=hit.label, lang=hit.lang, cos=hit.cos)


class RagAttemptView(_Body):
    query: QueryView
    hits: list[HitView]

    @classmethod
    def of(cls, attempt: RagAttempt) -> Self:
        return cls(
            query=QueryView.of(attempt.query), hits=[HitView.of(hit) for hit in attempt.hits]
        )


class RagCore(_Body):
    """What one search tried and what it decided."""

    query: str
    kind: str
    verdict: str
    attempts: list[RagAttemptView]

    @classmethod
    def fields_of(cls, trace: RagTrace) -> dict[str, Any]:
        return {
            "query": trace.query,
            "kind": trace.kind,
            "verdict": trace.verdict,
            "attempts": [RagAttemptView.of(attempt) for attempt in trace.attempts],
        }


class RagTraceView(RagCore):
    """A search of the run with the node events of its subgraph."""

    events: list[TraceView]

    @classmethod
    def of(cls, trace: RagTrace) -> Self:
        events = [TraceView.of(event) for event in trace.events]
        return cls(**cls.fields_of(trace), events=events)


class RowView(_Body):
    """One skill of the occupation for one candidate: the state and the evidence lines.

    `question` is the interview question of a required skill without evidence (the template of
    `tools.questions`, the same text everywhere); every other row has none.
    """

    uri: str
    label: str
    lang: str
    required: bool
    state: str
    origin: str | None
    evidence_lines: list[int]
    question: str | None

    @classmethod
    def of(cls, row: SkillRow) -> Self:
        asked = row.required and row.state == "not_found"
        return cls(
            uri=row.uri,
            label=row.label,
            lang=row.lang,
            required=row.required,
            state=row.state,
            origin=row.origin,
            evidence_lines=list(row.evidence_lines),
            question=template_question(row.label) if asked else None,
        )


class GapView(_Body):
    """The skill gap of a candidate: URIs and the coverage, which is `None` while undecided."""

    essential_matched: list[str]
    essential_pending: list[str]
    essential_not_found: list[str]
    optional_matched: list[str]
    optional_pending: list[str]
    optional_not_found: list[str]
    unknown_skills: list[str]
    essential_coverage: float | None

    @classmethod
    def of(cls, gap: SkillGapResult) -> Self:
        return cls(
            essential_matched=list(gap.essential_matched),
            essential_pending=list(gap.essential_pending),
            essential_not_found=list(gap.essential_not_found),
            optional_matched=list(gap.optional_matched),
            optional_pending=list(gap.optional_pending),
            optional_not_found=list(gap.optional_not_found),
            unknown_skills=list(gap.unknown_skills),
            essential_coverage=gap.essential_coverage,
        )


class SuggestedView(_Body):
    """An ESCO skill suggested for a CV without an occupation, with the lines that evidence it."""

    uri: str
    label: str
    lang: str
    lines: list[int]
    exact: bool

    @classmethod
    def of(cls, suggestion: Suggestion) -> Self:
        return cls(
            uri=suggestion.uri,
            label=suggestion.label,
            lang=suggestion.lang,
            lines=list(suggestion.lines),
            exact=suggestion.exact,
        )


class UnmatchedView(_Body):
    """A mention of a CV that no ESCO skill matched; `text` is the masked CV line."""

    text: str
    line: int


class CandidateView(_Body):
    """The result for one CV. The lines the model read (`mentions`) stay on the server.

    `suggested` and `unmatched` are filled only for a run without an occupation (`cv_skills`);
    then `rows` and `gap` stay empty.
    """

    cv_id: str
    alias: str
    status: str
    unread_lines: list[int]
    drops: dict[str, int]
    rows: list[RowView]
    gap: GapView | None
    suggested: list[SuggestedView]
    unmatched: list[UnmatchedView]

    @classmethod
    def of(cls, candidate: CandidateAssessment, catalogue: Catalogue | None = None) -> Self:
        """The view; with a `catalogue`, a suggested skill it does not know is left out, as in the
        text of the answer. Every view the API sends is built with the catalogue."""
        skills_only = is_skills_only(candidate)
        suggestions = suggestions_of(candidate)
        if catalogue is not None:
            suggestions, _ = vetted_suggestions(catalogue, suggestions)
        return cls(
            cv_id=candidate.cv_id,
            alias=candidate.alias,
            status=candidate.status,
            unread_lines=list(candidate.unread_lines),
            drops=dict(candidate.drops),
            rows=[RowView.of(row) for row in candidate.rows],
            gap=GapView.of(candidate.gap) if candidate.gap is not None else None,
            suggested=[SuggestedView.of(item) for item in suggestions] if skills_only else [],
            unmatched=[
                UnmatchedView(text=item.text, line=item.line) for item in unmatched_of(candidate)
            ]
            if skills_only
            else [],
        )


class SectionView(_Body):
    title: str
    text: str


class CitationView(_Body):
    """A checked source; `esco_link` is the portal page of an ESCO item, made from its URI."""

    number: int
    text: str
    uri: str | None
    esco_link: str | None

    @classmethod
    def of(cls, citation: Citation) -> Self:
        return cls(
            number=citation.number,
            text=citation.text,
            uri=citation.uri,
            esco_link=portal_link(citation.uri),
        )


class ComparisonRowView(_Body):
    cv_id: str
    alias: str
    coverage: float
    rank: int
    tied: bool


class ConfirmationWarning(_Body):
    """A decision that rests on a line the guard marked as an injection suspect (DESIGN 11.3)."""

    cv_id: str
    skill_uri: str
    warning: Literal["injection_suspect"]


class ConfirmationsView(_Body):
    """The refreshed list after a save: every CV assessed for the occupation, in upload order."""

    occupation_uri: str
    candidates: list[CandidateView]
    comparison: list[ComparisonRowView] | None
    warnings: list[ConfirmationWarning]

    @classmethod
    def of(
        cls,
        occupation_uri: str,
        candidates: Sequence[CandidateAssessment],
        comparison: Comparison | None,
        warnings: Sequence[ConfirmationWarning],
        catalogue: Catalogue,
    ) -> Self:
        return cls(
            occupation_uri=occupation_uri,
            candidates=[CandidateView.of(candidate, catalogue) for candidate in candidates],
            comparison=_comparison_rows(comparison),
            warnings=list(warnings),
        )


class MaskedLineView(_Body):
    number: int
    text: str


class MaskedCvView(_Body):
    """The CV as the model got it: masked, in numbered lines."""

    cv_id: str
    alias: str
    lines: list[MaskedLineView]
    injection_lines: list[int]
    header_lines: list[int]

    @classmethod
    def of(cls, alias: str, cv: MaskedCv) -> Self:
        return cls(
            cv_id=cv.cv_id,
            alias=alias,
            lines=[MaskedLineView(number=n, text=cv.lines[n]) for n in sorted(cv.lines)],
            injection_lines=list(cv.injection_lines),
            header_lines=list(cv.header_lines),
        )


class AnswerView(_Body):
    """The answer; `dropped_count` is how many sentences the code left out (not the sentences),
    `dropped_reasons` the same by reason code, `kept_count` how many stayed (STATUS Q142)."""

    text: str
    sections: list[SectionView]
    citations: list[CitationView]
    dropped_count: int
    dropped_reasons: dict[str, int]
    kept_count: int
    comparison: list[ComparisonRowView] | None

    @classmethod
    def of(cls, answer: Answer) -> Self:
        return cls(
            text=answer.text,
            sections=[SectionView(title=s.title, text=s.text) for s in answer.sections],
            citations=[CitationView.of(citation) for citation in answer.citations],
            dropped_count=answer.dropped_count,
            dropped_reasons=dict(Counter(answer.dropped)),
            kept_count=answer.kept,
            comparison=_comparison_rows(answer.comparison),
        )


def _comparison_rows(comparison: Comparison | None) -> list[ComparisonRowView] | None:
    if comparison is None:
        return None
    return [
        ComparisonRowView(
            cv_id=row.cv_id, alias=row.alias, coverage=row.coverage, rank=row.rank, tied=row.tied
        )
        for row in comparison.rows
    ]


class ErrorView(_Body):
    """A failure or note a node recorded; `message` is a fixed text, never an exception text."""

    code: str
    node: str
    message: str
    fatal: bool

    @classmethod
    def of(cls, error: ErrorEvent) -> Self:
        return cls(code=error.code, node=error.node, message=error.message, fatal=error.fatal)


class InterviewQuestionView(_Body):
    """A question of the interview, with the skill it is about and who wrote it."""

    skill_uri: str
    skill_label: str
    question: str
    source: str

    @classmethod
    def of(cls, question: InterviewQuestion) -> Self:
        return cls(
            skill_uri=question.skill_uri,
            skill_label=question.skill_label,
            question=question.question,
            source=question.source,
        )


class SlotView(_Body):
    """A free time of the interviewers; `start` and `end` are ISO times, as in the approval."""

    start: str
    end: str
    participants: list[str]

    @classmethod
    def of(cls, slot: Slot) -> Self:
        return cls(
            start=slot.start.isoformat(),
            end=slot.end.isoformat(),
            participants=list(slot.participants),
        )


class InterviewView(_Body):
    """The sheet of the interview (T-36 draws it): never the letter, the address or a CV id.

    `sent_at` is `None` until a letter has really been sent.
    """

    alias: str
    questions: list[InterviewQuestionView]
    pending_count: int
    day_confirmation: str | None
    slots: list[SlotView]
    sent_at: datetime | None

    @classmethod
    def of(cls, pack: InterviewPack, receipt: SendReceipt | None) -> Self:
        return cls(
            alias=pack.candidate_alias,
            questions=[InterviewQuestionView.of(question) for question in pack.questions],
            pending_count=pack.pending_count,
            day_confirmation=pack.day_confirmation,
            slots=[SlotView.of(slot) for slot in pack.slots],
            sent_at=receipt.sent_at if receipt is not None else None,
        )


class OutboxEntryView(_Body):
    """A "sent" letter: the subject, the time, the receipt and the placeholder of the recipient.

    The address, the text of the letter, the hash of the draft and the id of the CV stay out.
    """

    outbox_id: str
    sent_at: datetime
    subject: str
    slot_start: datetime
    slot_end: datetime
    recipient_placeholder: str

    @classmethod
    def of(cls, entry: OutboxEntry, placeholder: str) -> Self:
        return cls(
            outbox_id=entry.outbox_id,
            sent_at=entry.sent_at,
            subject=entry.subject,
            slot_start=entry.slot_start,
            slot_end=entry.slot_end,
            recipient_placeholder=placeholder,
        )


class OutboxView(_Body):
    """`GET /v1/outbox`: the letters that were sent, oldest first."""

    entries: list[OutboxEntryView]


class InterviewersView(_Body):
    """`GET /v1/interviewers`: the owners of the calendars, in the order of the files."""

    interviewers: list[str]


class PlanView(_Body):
    intent: str
    job_title: str | None
    target_candidate: str | None
    constraints: SchedulingConstraints | None
    subtasks: list[str]
    source: str

    @classmethod
    def of(cls, plan: Plan) -> Self:
        return cls(
            intent=plan.intent,
            job_title=plan.job_title,
            target_candidate=plan.target_candidate,
            constraints=plan.constraints,
            subtasks=list(plan.subtasks),
            source=plan.source,
        )


class InterruptView(_Body):
    """The open question of a paused run: its type and the payload the node offered."""

    type: str
    payload: dict[str, Any]


class RunView(_Body):
    """`GET /v1/runs/{thread_id}`: where the run is and everything it recorded."""

    thread_id: str
    state: RunState
    status: RunStatus | None
    plan: PlanView | None
    trace: list[TraceView]
    rag_traces: list[RagTraceView]
    errors: list[ErrorView]
    model: ModelView
    interrupt: InterruptView | None


# --- the ESCO records -------------------------------------------------------------------------


class SkillRef(_Body):
    """A skill of an occupation: the label to show and its language."""

    uri: str
    label: str
    lang: str


class _EscoRecordView(_Body):
    """What an occupation and a skill share; `label` is in `display_lang` (`en` if no Hungarian)."""

    uri: str
    label: str
    display_lang: str
    preferred_label: PreferredLabel
    alt_labels: LabelLists
    description: Description
    lang_fallback: list[FallbackField]
    esco_link: str


class OccupationView(_EscoRecordView):
    kind: Literal["occupation"] = "occupation"
    isco_code: str | None
    essential_skills: list[SkillRef]
    optional_skills: list[SkillRef]


class SkillView(_EscoRecordView):
    kind: Literal["skill"] = "skill"
    skill_type: str | None
    reuse_level: str | None


# --- the events of the stream ------------------------------------------------------------------


class StreamEvent(_Body):
    """One event of the SSE stream. `name` is the `event:` line; every event names its thread."""

    name: ClassVar[str]
    thread_id: str


class NodeStart(StreamEvent):
    """A node started; `parent` is the node whose subgraph it runs in (`None`: the main graph)."""

    name: ClassVar[str] = "node_start"
    node: str
    parent: str | None


class NodeEnd(StreamEvent):
    """A node ended. The calls of the node include those of its subgraph, which come in their own
    `node_end` events too: sum them per level, not across levels. The sums leave out the calls
    that came from the cache (`cache_hit`). `retries` counts the repair calls and the 5xx answers
    that were tried again."""

    name: ClassVar[str] = "node_end"
    node: str
    parent: str | None
    elapsed_ms: int | None
    llm_calls: list[LlmCallView]
    prompt_tokens: int
    output_tokens: int
    retries: int


class RagEvent(StreamEvent, RagCore):
    """One search of the run finished: queries, hits with their scores, the verdict.

    `alias` is the alias of the candidate whose CV phrase the search was, when the node that made
    it assessed exactly one candidate (T-58); `None` for any other search, such as the occupation.
    """

    name: ClassVar[str] = "rag"
    alias: str | None = None


class CandidateEvent(StreamEvent):
    """The result of one candidate, as soon as it is ready."""

    name: ClassVar[str] = "candidate"
    candidate: CandidateView


class InterruptEvent(StreamEvent):
    """The run stopped for a question; resume it with `POST /v1/runs/{thread_id}/resume`."""

    name: ClassVar[str] = "interrupt"
    type: str
    payload: dict[str, Any]


class FinalEvent(StreamEvent):
    """The end of a run that answered."""

    name: ClassVar[str] = "final"
    status: RunStatus
    answer: AnswerView
    errors: list[ErrorView]
    interview: InterviewView | None


class RunError(StreamEvent):
    """The end of a run that did not answer: a fixed code and a fixed Hungarian message."""

    name: ClassVar[str] = "error"
    code: str
    message: str
