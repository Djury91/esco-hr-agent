"""The strict list of our own types a checkpoint may restore (DESIGN 5.1, ADR-011).

LangGraph 1.3.3 only logs a type that is not on the list and hands back a plain dict. The list
is written out by hand, in the order of the state, and a test walks the state types to prove it
is complete. Every type is a Pydantic model or a Pydantic dataclass, so tuples stay tuples.
"""

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from esco_hr_agent.domain import (
    Answer,
    AnswerSection,
    ApprovalDecision,
    CandidateAssessment,
    CandidateTask,
    ChatRequest,
    Citation,
    Clarification,
    Comparison,
    ComparisonRow,
    Confirmation,
    ErrorEvent,
    InputStatus,
    InterviewOptions,
    InterviewPack,
    InterviewQuestion,
    InvitationDraft,
    MaskedCv,
    Mention,
    OccupationOption,
    OccupationRef,
    PiiFinding,
    Plan,
    SchedulingConstraints,
    SendReceipt,
    SkillGapResult,
    SkillRow,
    Slot,
)
from esco_hr_agent.llm.base import LlmCallRecord, ServerError
from esco_hr_agent.rag.state import RagAttempt, RagHit, RagResult, RagTrace
from esco_hr_agent.retrieval.base import QueryVariants
from esco_hr_agent.trace import TraceEvent

CHECKPOINT_TYPES: tuple[type, ...] = (
    # the request and the input guard
    ChatRequest,
    Confirmation,
    InterviewOptions,
    MaskedCv,
    PiiFinding,
    InputStatus,
    # plan and occupation
    Plan,
    SchedulingConstraints,
    OccupationRef,
    OccupationOption,
    Clarification,
    # candidates
    CandidateTask,
    CandidateAssessment,
    Mention,
    SkillRow,
    SkillGapResult,
    # interview
    InterviewPack,
    InterviewQuestion,
    Slot,
    InvitationDraft,
    ApprovalDecision,
    SendReceipt,
    # answer and errors
    Answer,
    AnswerSection,
    Citation,
    Comparison,
    ComparisonRow,
    ErrorEvent,
    # search and trace (earlier cards)
    RagResult,
    RagTrace,
    RagAttempt,
    RagHit,
    QueryVariants,
    TraceEvent,
    LlmCallRecord,
    ServerError,
)


def checkpoint_serializer() -> JsonPlusSerializer:
    """A serializer that restores exactly the types of `CHECKPOINT_TYPES` and no other."""
    return JsonPlusSerializer(allowed_msgpack_modules=CHECKPOINT_TYPES)
