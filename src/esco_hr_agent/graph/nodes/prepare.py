"""`prepare_interview`: questions, common free times and the draft of the letter (DESIGN 4.2; T-33).

Everything but the questions is code. The model writes the questions for the skills the CV does not
evidence (`tools/questions.py`, one call, at most five skills, the rest from a template); the day
the user asked for is read from the message (`resolve_constraints`, the model's proposal is only
compared); the free times come from the calendars of the chosen interviewers
(`find_interview_slots`); the draft is the fixed template (`draft_invitation`) for the first time,
so the hash is the hash of what the user will see.

A candidate that could not be assessed (`llm_error`, `unreadable`) gets no question and no draft.
Without a CV there is nobody to write to: the questions follow the essential skills of the
occupation, the times are listed, and there is no draft and no approval.

The node reads nothing outside the state and the injected `Deps`, and it changes nothing: not the
outbox, no address look-up. The raw address never reaches it.
"""

from typing import Any

from esco_hr_agent.domain import (
    CandidateAssessment,
    ErrorEvent,
    InterviewOptions,
    InterviewPack,
    InvitationDraft,
    OccupationRef,
    Slot,
)
from esco_hr_agent.graph import messages
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.graph.nodes import Node
from esco_hr_agent.graph.routers import PREPARE_INTERVIEW, interview_cv_id
from esco_hr_agent.graph.state import AgentState
from esco_hr_agent.guards.constraints import ResolvedConstraints, resolve_constraints
from esco_hr_agent.tools.calendars import TIMEZONE
from esco_hr_agent.tools.invitation import draft_invitation
from esco_hr_agent.tools.questions import (
    AskedSkill,
    QuestionSet,
    questions_for,
    skills_of_occupation,
    skills_to_ask,
)
from esco_hr_agent.tools.slots import DayConstraint, default_window, find_interview_slots
from esco_hr_agent.trace import traced

_ASSESSED = ("ok", "partial")


def _assessment(state: AgentState, cv_id: str) -> CandidateAssessment | None:
    return next((c for c in state.get("candidates", []) if c.cv_id == cv_id), None)


def _wish(deps: Deps, state: AgentState) -> tuple[ResolvedConstraints | None, DayConstraint | None]:
    """The wishes of the message as the code reads them, and the same for the slot finder."""
    today = deps.now().astimezone(TIMEZONE).date()
    resolved = resolve_constraints(
        state["masked_message"], state["plan"].constraints, today, intent="interview_prep"
    )
    return resolved, resolved.day_constraint(today) if resolved is not None else None


def _slots(deps: Deps, options: InterviewOptions, constraint: DayConstraint | None) -> list[Slot]:
    """Up to three common free times from tomorrow on, for the chosen interviewers.

    Without a choice all calendars count. A choice that matches no calendar leaves no time.
    """
    calendars = [
        calendar
        for calendar in deps.calendars
        if not options.interviewers or calendar.owner in options.interviewers
    ]
    if not calendars:
        return []
    return find_interview_slots(
        calendars,
        default_window(deps.now()),
        options.duration_min,
        constraint=constraint,
    )


def _asked(
    deps: Deps, occupation: OccupationRef, candidate: CandidateAssessment | None
) -> tuple[tuple[AskedSkill, ...], int]:
    """The skills to ask about, and how many required ones still wait for a decision."""
    if candidate is None:
        return skills_of_occupation(occupation, deps.catalogue), 0
    return skills_to_ask(candidate.rows)


def _draft(
    state: AgentState,
    occupation: OccupationRef,
    cv_id: str | None,
    slots: list[Slot],
) -> InvitationDraft | None:
    """The letter for the first time; only for a candidate and when there is a time."""
    if cv_id is None or not slots:
        return None
    first = slots[0]
    return draft_invitation(
        draft_id=f"{state['request'].message_ref}:{cv_id}",
        cv_id=cv_id,
        occupation_label=occupation.label,
        slot=first,
        interviewers=first.participants,
    )


def _notes(resolved: ResolvedConstraints | None, questions: QuestionSet) -> list[ErrorEvent]:
    """A fixed, non-fatal note for what the trace should count; never any text of the user."""
    notes: list[ErrorEvent] = []
    if resolved is not None and resolved.mismatch:
        notes.append(messages.note_error(messages.ERROR_CONSTRAINT_MISMATCH, PREPARE_INTERVIEW))
    if questions.replaced:
        notes.append(messages.note_error(messages.ERROR_QUESTIONS_REPLACED, PREPARE_INTERVIEW))
    return notes


async def _prepare(
    deps: Deps,
    state: AgentState,
    occupation: OccupationRef,
    cv_id: str | None,
    candidate: CandidateAssessment | None,
) -> dict[str, Any]:
    """The pack of an interview that can be prepared (an assessed candidate, or no CV at all)."""
    options = state["request"].interview_options or InterviewOptions()
    resolved, constraint = _wish(deps, state)
    slots = _slots(deps, options, constraint)  # cheap, so it fails before the slow model call
    asked, pending = _asked(deps, occupation, candidate)
    questions = await questions_for(
        asked, occupation.label, deps.llm, highlighted=options.highlighted
    )
    pack = InterviewPack(
        candidate_alias=_alias_of(candidate),
        questions=questions.questions,
        pending_count=pending,
        fallback_reason=questions.fallback_reason,
        day_confirmation=resolved.confirmation_text if resolved else None,
        slots=tuple(slots),
        draft=_draft(state, occupation, cv_id, slots),
    )
    update: dict[str, Any] = {"interview": pack}
    if notes := _notes(resolved, questions):
        update["errors"] = notes
    return update


def _alias_of(candidate: CandidateAssessment | None) -> str:
    return candidate.alias if candidate is not None else messages.NO_CANDIDATE_ALIAS


def make_prepare_interview(deps: Deps) -> Node:
    """The node, with the model client, the calendars and the clock of `deps`."""

    @traced(PREPARE_INTERVIEW)
    async def prepare_interview(state: AgentState) -> dict[str, Any]:
        occupation = state.get("selected_occupation")
        if occupation is None:
            raise ValueError("prepare_interview needs the selected occupation")
        cv_id = interview_cv_id(state)
        candidate = None if cv_id is None else _assessment(state, cv_id)
        if cv_id is not None and (candidate is None or candidate.status not in _ASSESSED):
            return {"interview": InterviewPack(candidate_alias=_alias_of(candidate))}
        return await _prepare(deps, state, occupation, cv_id, candidate)

    return prepare_interview
