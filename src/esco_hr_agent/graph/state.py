"""The state of the main graph (DESIGN 5.1) and the reducer of the candidates."""

import operator
from typing import Annotated, Required, TypedDict

from esco_hr_agent.domain import (
    Answer,
    ApprovalDecision,
    CandidateAssessment,
    ChatRequest,
    Clarification,
    ErrorEvent,
    InputStatus,
    InterviewPack,
    MaskedCv,
    OccupationRef,
    PiiFinding,
    Plan,
    RunStatus,
    SendReceipt,
)
from esco_hr_agent.rag.state import RagResult, RagTrace
from esco_hr_agent.trace import TraceEvent


def merge_candidates(
    left: list[CandidateAssessment], right: list[CandidateAssessment]
) -> list[CandidateAssessment]:
    """Join two result lists: one per `cv_id` (the later wins), in upload order (by alias).

    The result does not depend on the order in which the parallel branches finished. Neither
    input is changed.
    """
    latest = {assessment.cv_id: assessment for assessment in [*left, *right]}
    return sorted(latest.values(), key=lambda assessment: (assessment.alias, assessment.cv_id))


class AgentState(TypedDict, total=False):
    """The state of one run. Each field has one writing node (DESIGN 5.1) except the reduced ones.

    Only `request` exists at the start; the other fields appear when their node has run.
    """

    request: Required[ChatRequest]
    masked_message: str
    masked_cvs: dict[str, MaskedCv]
    pii_report: list[PiiFinding]
    input_status: InputStatus
    plan: Plan
    occupation_rag: RagResult | None
    selected_occupation: OccupationRef | None
    clarification: Clarification | None
    candidates: Annotated[list[CandidateAssessment], merge_candidates]
    interview: InterviewPack | None
    approval: ApprovalDecision | None
    sent: SendReceipt | None
    answer: Answer
    status: RunStatus
    trace: Annotated[list[TraceEvent], operator.add]
    rag_traces: Annotated[list[RagTrace], operator.add]
    errors: Annotated[list[ErrorEvent], operator.add]
