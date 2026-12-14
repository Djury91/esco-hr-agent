"""`plan`: classify the request and turn it into an executable plan (DESIGN 4.2, 8.1; T-06).

The model proposes four things (`plan.v1`); the code checks them. The intent must be one of the
allowed labels (the schema refuses any other, with one repair call), and it must be a feature of
this build, else the run ends with a fatal `not_available_in_this_version` error. The candidate
the model names is a label (`cv-2`) that the code turns back into a real CV id. An invalid answer
twice gives the fallback plan (`out_of_scope`, source `fallback`), an unavailable model a fatal
error and no plan. A button's `intent_hint` skips the model altogether.
"""

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from esco_hr_agent.domain import ChatRequest, Intent, Plan, SchedulingConstraints
from esco_hr_agent.graph import messages
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.graph.nodes import Node
from esco_hr_agent.graph.routers import PLAN
from esco_hr_agent.graph.state import AgentState
from esco_hr_agent.graph.subtasks import build_subtasks
from esco_hr_agent.llm.base import (
    LlmContextOverflow,
    LlmInvalidOutput,
    LlmRequest,
    LlmUnavailable,
)
from esco_hr_agent.llm.prompts import load_prompt, tagged
from esco_hr_agent.trace import traced

PLAN_PROMPT = "plan"
PLAN_NUM_PREDICT = 120

_CV_LABEL = re.compile(r"cv-([1-9][0-9]*)")

Source = Literal["llm", "hint", "fallback"]


class PlanProposal(BaseModel):
    """The answer of `plan.v1`. All four fields are required, as in the measured prompt."""

    model_config = ConfigDict(extra="forbid")

    intent: Intent
    job_title: str | None
    target_candidate: str | None
    constraints: SchedulingConstraints | None


def _distinct_cvs(request: ChatRequest) -> tuple[str, ...]:
    return tuple(dict.fromkeys(request.cv_ids))


def _llm_request(state: AgentState) -> LlmRequest:
    """The prompt: the message as a tagged block and the CVs by number only, never by text."""
    labels = ", ".join(
        f"cv-{number}" for number in range(1, len(_distinct_cvs(state["request"])) + 1)
    )
    user = f"{tagged('message', state['masked_message'])}\n{tagged('cv_ids', labels)}"
    return LlmRequest(
        prompt_name=f"{PLAN_PROMPT}.v1",
        system=load_prompt(PLAN_PROMPT, 1).text,
        user=user,
        num_predict=PLAN_NUM_PREDICT,
    )


def _candidate_id(label: str | None, request: ChatRequest) -> str | None:
    """The CV id of a label such as `cv-2`; `None` for any label the model was not shown."""
    found = _CV_LABEL.fullmatch(label.strip()) if label is not None else None
    if found is None:
        return None
    position = int(found[1]) - 1
    cv_ids = _distinct_cvs(request)
    return cv_ids[position] if position < len(cv_ids) else None


def _plan_update(
    deps: Deps,
    request: ChatRequest,
    intent: Intent,
    job_title: str | None,
    target_candidate: str | None,
    source: Source,
) -> dict[str, Any]:
    """The checked plan; an intent this build cannot carry out is a fatal error."""
    available = intent == "out_of_scope" or intent in deps.features
    cv_count = len(_distinct_cvs(request))
    # An occupation of an earlier turn is used when nothing new is named and the user keeps it.
    known = (
        request.session_occupation_uri is not None and not request.reselect and job_title is None
    )
    no_job = job_title is None and not request.session_occupation_uri
    if intent == "cv_match" and no_job:
        # the router sends this request to the question in the answer: no search, no assessment
        subtasks: tuple[str, ...] = (messages.SUBTASK_ANSWER,)
    else:
        subtasks = build_subtasks(intent if available else "out_of_scope", cv_count, known)
    plan = Plan(
        intent=intent,
        job_title=job_title,
        target_candidate=target_candidate,
        subtasks=subtasks,
        source=source,
    )
    if available:
        return {"plan": plan}
    return {"plan": plan, "errors": [messages.fatal_error(messages.ERROR_NOT_AVAILABLE, PLAN)]}


def make_plan(deps: Deps) -> Node:
    """The node, with the model client and the features of `deps`."""

    @traced(PLAN)
    async def plan(state: AgentState) -> dict[str, Any]:
        request = state["request"]
        if request.intent_hint is not None:
            return _plan_update(deps, request, request.intent_hint, None, None, "hint")
        try:
            proposal = (await deps.llm.generate_structured(_llm_request(state), PlanProposal)).value
        except LlmUnavailable:
            return {"errors": [messages.fatal_error(messages.ERROR_LLM_UNAVAILABLE, PLAN)]}
        except (LlmInvalidOutput, LlmContextOverflow):
            return _plan_update(deps, request, "out_of_scope", None, None, "fallback")
        title = (proposal.job_title or "").strip() or None
        candidate = _candidate_id(proposal.target_candidate, request)
        return _plan_update(deps, request, proposal.intent, title, candidate, "llm")

    return plan
