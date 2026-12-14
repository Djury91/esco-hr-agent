"""`compose_answer`: the Hungarian answer and the run status, from templates (DESIGN 4.2, 13).

Every answer is a template and nothing calls the model (the summary comes in T-21).
The node is the one end of every route, so it never raises for a thin or odd state: what it
cannot explain ends in the general "not available" answer, never in an empty one. The order of
the cases is the order of their weight: a rejected input, then a fatal error, then the plan, then
the result of the search.
"""

from typing import Any

from esco_hr_agent.domain import (
    Answer,
    AnswerSection,
    CandidateAssessment,
    OccupationRef,
    RunStatus,
    SkillRow,
)
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.graph import messages
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.graph.nodes import Node
from esco_hr_agent.graph.routers import COMPOSE_ANSWER
from esco_hr_agent.graph.state import AgentState
from esco_hr_agent.tools.skill_gap import fully_read
from esco_hr_agent.trace import traced

_Composed = tuple[Answer, RunStatus]
_STATES = ("confirmed", "pending", "not_found")


def _plain(text: str, status: RunStatus) -> _Composed:
    return Answer(text=text), status


def _sectioned(sections: tuple[AnswerSection, ...]) -> Answer:
    """The text is the sections and nothing else, so a client may show either."""
    text = "\n\n".join(messages.titled(section.title, section.text) for section in sections)
    return Answer(text=text, sections=sections)


def _skill_lines(catalogue: Catalogue, uris: tuple[str, ...]) -> str:
    if not uris:
        return messages.NO_SKILLS
    return "\n".join(messages.skill_line(catalogue.display_name(uri)[0], uri) for uri in uris)


def _profile(catalogue: Catalogue, occupation: OccupationRef) -> _Composed:
    """The occupation with its ISCO code, URI and the skills by name and URI."""
    sections = (
        AnswerSection(
            title=messages.SECTION_OCCUPATION,
            text=messages.occupation_lines(occupation.label, occupation.isco_code, occupation.uri),
        ),
        AnswerSection(
            title=messages.SECTION_ESSENTIAL,
            text=_skill_lines(catalogue, occupation.essential_skills),
        ),
        AnswerSection(
            title=messages.SECTION_OPTIONAL,
            text=_skill_lines(catalogue, occupation.optional_skills),
        ),
    )
    return _sectioned(sections), "done"


def _unresolved(state: AgentState) -> _Composed | None:
    """The answer when the search found nothing reliable or the user chose none; else `None`.

    The one place for both routes, `job_profile` and `cv_match`: they end alike.
    """
    result = state.get("occupation_rag")
    if result is not None and result.verdict == "insufficient":
        return _plain(messages.NO_MATCH, "no_result")
    clarification = state.get("clarification")
    chose_none = clarification is not None and clarification.choice == "none"
    if chose_none and state.get("selected_occupation") is None:
        return _plain(messages.NONE_CHOSEN, "no_result")
    return None


def _job_profile(catalogue: Catalogue, state: AgentState) -> _Composed:
    unresolved = _unresolved(state)
    if unresolved is not None:
        return unresolved
    occupation = state.get("selected_occupation")
    if occupation is not None:
        return _profile(catalogue, occupation)
    return _plain(messages.GENERAL_UNAVAILABLE, "unavailable")


def _row_line(row: SkillRow) -> str:
    if row.state == "confirmed":
        return messages.confirmed_row(row.label, row.uri, row.evidence_lines)
    if row.state == "pending":
        return messages.pending_row(row.label, row.uri, row.evidence_lines)
    return messages.not_found_row(row.label, row.uri)


def _candidate_text(candidate: CandidateAssessment, injection_lines: tuple[int, ...]) -> str:
    """The essential skills of one candidate by state; no score, no order.

    The notes stand above the rows: they change how the rows are to be read.
    """
    if candidate.status == "unreadable":
        return messages.CANDIDATE_UNREADABLE
    if candidate.status == "llm_error":
        return messages.CANDIDATE_NOT_ASSESSED
    rows = [row for row in candidate.rows if row.required]
    counts = [sum(row.state == state for row in rows) for state in _STATES]
    lines = [messages.skill_counts(*counts)]
    if any(row.state == "pending" for row in rows):
        lines.append(messages.PENDING_NOTE)
    if not fully_read(candidate):
        lines.append(messages.half_read_note(candidate.unread_lines))
    if injection_lines:
        lines.append(messages.injection_note(injection_lines))
    return "\n".join([*lines, *map(_row_line, rows)])


def _match_status(candidates: list[CandidateAssessment]) -> RunStatus:
    """`done` if one candidate was assessed; else `unavailable` if one failed, else `no_result`."""
    if any(candidate.status in ("ok", "partial") for candidate in candidates):
        return "done"
    if any(candidate.status == "llm_error" for candidate in candidates):
        return "unavailable"
    return "no_result"


def _matches(state: AgentState) -> _Composed:
    """The template of the candidates in upload order: the occupation, then one section each."""
    occupation = state.get("selected_occupation")
    candidates = state.get("candidates", [])
    if occupation is None or not candidates:
        return _plain(messages.GENERAL_UNAVAILABLE, "unavailable")
    masked = state.get("masked_cvs", {})
    head = AnswerSection(
        title=messages.SECTION_OCCUPATION,
        text=messages.occupation_lines(occupation.label, occupation.isco_code, occupation.uri),
    )
    blocks = (
        AnswerSection(
            title=candidate.alias,
            text=_candidate_text(
                candidate,
                masked[candidate.cv_id].injection_lines if candidate.cv_id in masked else (),
            ),
        )
        for candidate in candidates
    )
    return _sectioned((head, *blocks)), _match_status(candidates)


def _cv_match(state: AgentState) -> _Composed:
    """A question for a missing CV or job; else the search outcome, else the candidates."""
    request, plan = state["request"], state["plan"]
    if not request.cv_ids:
        return _plain(messages.NEEDS_CV, "needs_input")
    if not plan.job_title and not request.session_occupation_uri:
        return _plain(messages.NEEDS_JOB, "needs_input")
    unresolved = _unresolved(state)
    return unresolved if unresolved is not None else _matches(state)


def compose(catalogue: Catalogue, state: AgentState) -> _Composed:
    """The answer and the status of the run as it stands."""
    guard = state.get("input_status")
    if guard is not None and guard.status == "rejected":
        return _plain(guard.reason or messages.REJECTED, "rejected")
    fatal = next((error for error in state.get("errors", []) if error.fatal), None)
    if fatal is not None:
        return _plain(*messages.error_text(fatal.code))
    plan = state.get("plan")
    if plan is None:
        return _plain(messages.GENERAL_UNAVAILABLE, "unavailable")
    if plan.source == "fallback":
        return _plain(messages.NOT_UNDERSTOOD, "no_result")
    if plan.intent == "out_of_scope":
        return _plain(messages.OUT_OF_SCOPE, "no_result")
    if plan.intent == "job_profile":
        return _job_profile(catalogue, state)
    if plan.intent == "cv_match":
        return _cv_match(state)
    return _plain(messages.GENERAL_UNAVAILABLE, "unavailable")


def make_compose_answer(deps: Deps) -> Node:
    """The node, with the catalogue (for the names of the skills) of `deps`."""

    @traced(COMPOSE_ANSWER)
    async def compose_answer(state: AgentState) -> dict[str, Any]:
        answer, status = compose(deps.catalogue, state)
        return {"answer": answer, "status": status}

    return compose_answer
