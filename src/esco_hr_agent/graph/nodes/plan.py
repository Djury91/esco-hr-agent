"""`plan`: classify the request and turn it into an executable plan (DESIGN 4.2, 8.1; T-06).

The model proposes four things (`plan.v2`); the code checks them. The intent must be one of the
allowed labels (the schema refuses any other, with one repair call), and it must be a feature of
this build, else the run ends with a fatal `not_available_in_this_version` error. The candidate
the model names is a label (`cv-2`) that the code turns back into a real CV id. An invalid answer
twice gives the fallback plan (`out_of_scope`, source `fallback`), an unavailable model a fatal
error and no plan. A button's `intent_hint` skips the model altogether.

An interview is about one candidate (Q118). The code reads who from the message
(`graph/candidate_ref.py`): with one CV that one, with several the one the message names; the
model's `target_candidate` is not used for it. The model's proposal for the day (`constraints`) is
kept for an interview only; `prepare_interview` compares it with the message.
"""

import re
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from esco_hr_agent.domain import ChatRequest, Intent, Plan, SchedulingConstraints
from esco_hr_agent.graph import messages
from esco_hr_agent.graph.candidate_ref import candidate_positions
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
#: `plan.v2` reads the job title of a question too (T-55, STATUS Q202); `plan.v1` stays as the
#: prompt of the measurements up to T-52
PLAN_VERSION = 2
PLAN_NUM_PREDICT = 120

_CV_LABEL = re.compile(r"cv-([1-9][0-9]*)")

Source = Literal["llm", "hint", "fallback"]


class PlanProposal(BaseModel):
    """The answer of the plan prompt. All four fields are required, as in the measured prompt."""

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
        prompt_name=f"{PLAN_PROMPT}.v{PLAN_VERSION}",
        system=load_prompt(PLAN_PROMPT, PLAN_VERSION).text,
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


@dataclass(frozen=True, slots=True)
class _Proposal:
    """What the plan is made from: the intent and the raw wishes of the model or of a button."""

    intent: Intent
    source: Source
    job_title: str | None = None
    label: str | None = None
    constraints: SchedulingConstraints | None = None


def _named_cv(message: str, cv_ids: tuple[str, ...]) -> str | None:
    """The CV an interview is about: the only one, or the one the message names (Q118)."""
    if len(cv_ids) <= 1:
        return cv_ids[0] if cv_ids else None
    positions = candidate_positions(message)
    if len(positions) == 1 and positions[0] <= len(cv_ids):
        return cv_ids[positions[0] - 1]
    return None


def _target(state: AgentState, proposal: _Proposal) -> str | None:
    request = state["request"]
    if proposal.intent == "interview_prep":
        return _named_cv(state["masked_message"], _distinct_cvs(request))
    return _candidate_id(proposal.label, request)


def _subtasks(
    intent: Intent, request: ChatRequest, job_title: str | None, target: str | None
) -> tuple[str, ...]:
    """The steps of the plan; a request the router sends straight to the answer has only that."""
    cvs = _distinct_cvs(request)
    no_job = job_title is None and not request.session_occupation_uri
    asks_who = intent == "interview_prep" and len(cvs) > 1 and target is None
    if (intent in ("cv_match", "interview_prep") and no_job) or asks_who:
        return (messages.SUBTASK_ANSWER,)
    # An occupation of an earlier turn is used when nothing new is named and the user keeps it.
    known = (
        request.session_occupation_uri is not None and not request.reselect and job_title is None
    )
    position = cvs.index(target) if target in cvs else 0
    return build_subtasks(intent, len(cvs), known, position)


def _plan_update(deps: Deps, state: AgentState, proposal: _Proposal) -> dict[str, Any]:
    """The checked plan; an intent this build cannot carry out is a fatal error."""
    request, intent = state["request"], proposal.intent
    available = intent == "out_of_scope" or intent in deps.features
    target = _target(state, proposal)
    subtasks = (
        _subtasks(intent, request, proposal.job_title, target)
        if available
        else build_subtasks("out_of_scope", 0, False)
    )
    plan = Plan(
        intent=intent,
        job_title=proposal.job_title,
        target_candidate=target,
        constraints=proposal.constraints if intent == "interview_prep" else None,
        subtasks=subtasks,
        source=proposal.source,
    )
    if available:
        return {"plan": plan}
    return {"plan": plan, "errors": [messages.fatal_error(messages.ERROR_NOT_AVAILABLE, PLAN)]}


def make_plan(deps: Deps) -> Node:
    """The node, with the model client and the features of `deps`."""

    @traced(PLAN)
    async def plan(state: AgentState) -> dict[str, Any]:
        hint = state["request"].intent_hint
        if hint is not None:
            return _plan_update(deps, state, _Proposal(hint, "hint"))
        try:
            proposed = (await deps.llm.generate_structured(_llm_request(state), PlanProposal)).value
        except LlmUnavailable:
            return {"errors": [messages.fatal_error(messages.ERROR_LLM_UNAVAILABLE, PLAN)]}
        except (LlmInvalidOutput, LlmContextOverflow):
            return _plan_update(deps, state, _Proposal("out_of_scope", "fallback"))
        title = (proposed.job_title or "").strip() or None
        return _plan_update(
            deps,
            state,
            _Proposal(
                proposed.intent, "llm", title, proposed.target_candidate, proposed.constraints
            ),
        )

    return plan
