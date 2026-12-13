"""`resolve_occupation`: search the ESCO occupations for the request (DESIGN 4.2, 6.1; T-06).

The search text is the user's whole masked message for a job profile (and for "módosítom"),
else the short job title; the job title also goes in as the exact-match term, so it can give an
`exact` verdict on a long advertisement. With `reselect` the primary label of the earlier
occupation is an exact-match term too, which puts the earlier choice at the head of the list.
The verdict and the order come from the search, not from this node.
"""

from typing import Any

from esco_hr_agent.domain import ChatRequest, Plan
from esco_hr_agent.esco.catalogue import UnknownUri
from esco_hr_agent.graph import messages
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.graph.nodes import Node
from esco_hr_agent.graph.routers import RESOLVE_OCCUPATION
from esco_hr_agent.graph.state import AgentState
from esco_hr_agent.llm.base import LlmUnavailable
from esco_hr_agent.retrieval.base import ToolUnavailable
from esco_hr_agent.trace import traced


def _query(plan: Plan, request: ChatRequest, masked_message: str) -> str:
    if plan.intent == "job_profile" or request.reselect or plan.job_title is None:
        return masked_message
    return plan.job_title


def make_resolve_occupation(deps: Deps) -> Node:
    """The node, with the search and the catalogue of `deps`."""

    def exact_terms(plan: Plan, request: ChatRequest) -> tuple[str, ...]:
        terms = [plan.job_title] if plan.job_title else []
        if request.reselect and request.session_occupation_uri is not None:
            earlier = deps.catalogue.get_occupation(request.session_occupation_uri)
            terms.append(earlier.preferred_label.hu)
        return tuple(terms)

    @traced(RESOLVE_OCCUPATION)
    async def resolve_occupation(state: AgentState) -> dict[str, Any]:
        request, plan = state["request"], state["plan"]
        try:
            terms = exact_terms(plan, request)
        except UnknownUri:
            error = messages.fatal_error(
                messages.ERROR_UNKNOWN_SESSION_OCCUPATION, RESOLVE_OCCUPATION
            )
            return {"errors": [error]}
        query = _query(plan, request, state["masked_message"])
        try:
            result = await deps.search(query, "occupation", exact_terms=terms)
        except ToolUnavailable:
            error = messages.fatal_error(messages.ERROR_SEARCH_UNAVAILABLE, RESOLVE_OCCUPATION)
            return {"occupation_rag": None, "errors": [error]}
        except LlmUnavailable:
            # The search asks the model for better words after a weak first attempt.
            error = messages.fatal_error(messages.ERROR_LLM_UNAVAILABLE, RESOLVE_OCCUPATION)
            return {"occupation_rag": None, "errors": [error]}
        return {"occupation_rag": result, "rag_traces": [result.trace]}

    return resolve_occupation
