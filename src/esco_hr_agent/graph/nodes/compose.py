"""`compose_answer`: the Hungarian answer and the run status, from templates (DESIGN 4.2, 13).

In this card every answer is a template and nothing calls the model (the summary comes in T-21).
The node is the one end of every route, so it never raises for a thin or odd state: what it
cannot explain ends in the general "not available" answer, never in an empty one. The order of
the cases is the order of their weight: a rejected input, then a fatal error, then the plan, then
the result of the search.
"""

from typing import Any

from esco_hr_agent.domain import Answer, AnswerSection, OccupationRef, RunStatus
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.graph import messages
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.graph.nodes import Node
from esco_hr_agent.graph.routers import COMPOSE_ANSWER
from esco_hr_agent.graph.state import AgentState
from esco_hr_agent.trace import traced

_Composed = tuple[Answer, RunStatus]


def _plain(text: str, status: RunStatus) -> _Composed:
    return Answer(text=text), status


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
    text = "\n\n".join(messages.titled(section.title, section.text) for section in sections)
    return Answer(text=text, sections=sections), "done"


def _job_profile(catalogue: Catalogue, state: AgentState) -> _Composed:
    result = state.get("occupation_rag")
    if result is not None and result.verdict == "insufficient":
        return _plain(messages.NO_MATCH, "no_result")
    occupation = state.get("selected_occupation")
    if occupation is not None:
        return _profile(catalogue, occupation)
    clarification = state.get("clarification")
    if clarification is not None and clarification.choice == "none":
        return _plain(messages.NONE_CHOSEN, "no_result")
    return _plain(messages.GENERAL_UNAVAILABLE, "unavailable")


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
    return _plain(messages.GENERAL_UNAVAILABLE, "unavailable")


def make_compose_answer(deps: Deps) -> Node:
    """The node, with the catalogue (for the names of the skills) of `deps`."""

    @traced(COMPOSE_ANSWER)
    async def compose_answer(state: AgentState) -> dict[str, Any]:
        answer, status = compose(deps.catalogue, state)
        return {"answer": answer, "status": status}

    return compose_answer
