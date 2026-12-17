"""`resolve_occupation`: search the ESCO occupations for the request (DESIGN 4.2, 6.1; T-06).

The search text is the user's whole masked message for a job profile (and for "módosítom"),
else the short job title when the user wrote it, else the message again (STATUS Q200; T-53); the
job title also goes in as the exact-match term, so it can give an `exact` verdict on a long
advertisement. With `reselect` the primary label of the earlier
occupation is an exact-match term too, which puts the earlier choice at the head of the list.
The verdict and the order come from the search, not from this node.

The model proposes the job title, the code decides. A title whose words are in the user's text,
inflected or not (`job_title_in_text`, STATUS Q96), is an exact-match term. Any other title is
only proposed: it names an occupation only when the search found that occupation too (STATUS
Q198; T-52). So a description without a title ("aki a konyhában ételeket készít") still gets the
model's reading at the head of the list when the search agrees, while a title from elsewhere (on
the real model, an example of its own prompt when the session holds a CV) changes nothing. Such a
title is never the search text either: searched by itself it would always find its own occupation,
and the check would be empty (`cv_match`, `interview_prep`; STATUS Q200, T-53).
"""

from typing import Any

from esco_hr_agent.domain import ChatRequest, Plan
from esco_hr_agent.esco.catalogue import UnknownUri
from esco_hr_agent.graph import messages
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.graph.job_title import job_title_in_text
from esco_hr_agent.graph.nodes import Node
from esco_hr_agent.graph.routers import RESOLVE_OCCUPATION
from esco_hr_agent.graph.state import AgentState
from esco_hr_agent.llm.base import LlmUnavailable
from esco_hr_agent.retrieval.base import ToolUnavailable
from esco_hr_agent.trace import traced


def _query(plan: Plan, request: ChatRequest, masked_message: str, title_in_text: bool) -> str:
    if plan.intent == "job_profile" or request.reselect or plan.job_title is None:
        return masked_message
    return plan.job_title if title_in_text else masked_message


def make_resolve_occupation(deps: Deps) -> Node:
    """The node, with the search and the catalogue of `deps`."""

    def exact_terms(plan: Plan, request: ChatRequest, title_in_text: bool) -> tuple[str, ...]:
        terms = [plan.job_title] if plan.job_title and title_in_text else []
        if request.reselect and request.session_occupation_uri is not None:
            earlier = deps.catalogue.get_occupation(request.session_occupation_uri)
            terms.append(earlier.preferred_label.hu)
        return tuple(terms)

    @traced(RESOLVE_OCCUPATION)
    async def resolve_occupation(state: AgentState) -> dict[str, Any]:
        request, plan = state["request"], state["plan"]
        title = plan.job_title
        title_in_text = bool(title) and job_title_in_text(title or "", state["masked_message"])
        proposed = (title,) if title and not title_in_text else ()
        try:
            terms = exact_terms(plan, request, title_in_text)
        except UnknownUri:
            error = messages.fatal_error(
                messages.ERROR_UNKNOWN_SESSION_OCCUPATION, RESOLVE_OCCUPATION
            )
            return {"errors": [error]}
        query = _query(plan, request, state["masked_message"], title_in_text)
        try:
            result = await deps.search(
                query, "occupation", exact_terms=terms, proposed_terms=proposed
            )
        except ToolUnavailable:
            error = messages.fatal_error(messages.ERROR_SEARCH_UNAVAILABLE, RESOLVE_OCCUPATION)
            return {"occupation_rag": None, "errors": [error]}
        except LlmUnavailable:
            # The search asks the model for better words after a weak first attempt.
            error = messages.fatal_error(messages.ERROR_LLM_UNAVAILABLE, RESOLVE_OCCUPATION)
            return {"occupation_rag": None, "errors": [error]}
        return {"occupation_rag": result, "rag_traces": [result.trace]}

    return resolve_occupation
