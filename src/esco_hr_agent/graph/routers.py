"""The conditional routes of the main graph (DESIGN 4.3), as pure functions of the state.

The model proposes a label (`plan.intent`); here the code checks it against the allowed set and
falls back to the answer. Every router starts with the fatal-error check and decides on an
allowed set, so a thin or odd state ends in `compose_answer` and never raises. The one
exception is `candidate_sends`, which raises for a CV without a masked text and for a match
without an occupation: a candidate must never vanish silently.

An interview is about one candidate (Q118): with several CVs and no valid `target_candidate` in
the plan the routes end in the answer, so no CV is read that is not needed.
"""

from typing import Literal, get_args

from langgraph.types import Send

from esco_hr_agent.domain import CandidateTask, Intent, candidate_alias
from esco_hr_agent.graph.state import AgentState

PLAN = "plan"
RESOLVE_OCCUPATION = "resolve_occupation"
SELECT_OCCUPATION = "select_occupation"
ASSESS_CANDIDATE = "assess_candidate"
PREPARE_INTERVIEW = "prepare_interview"
APPROVE_AND_SEND = "approve_and_send"
COMPOSE_ANSWER = "compose_answer"

_INTENTS: tuple[str, ...] = get_args(Intent)
_SEARCH_FOUND = ("exact", "ambiguous")


def has_fatal_error(state: AgentState) -> bool:
    """True when any recorded error is fatal."""
    return any(error.fatal for error in state.get("errors", []))


def _intent(state: AgentState) -> str | None:
    """The plan's intent if it is in the allowed set, else None (also without a plan)."""
    plan = state.get("plan")
    if plan is None or plan.intent not in _INTENTS:
        return None
    return plan.intent


def _is_new_job_title(job_title: str | None) -> bool:
    return job_title is not None and job_title.strip() != ""


def interview_cv_id(state: AgentState) -> str | None:
    """The CV an interview is about: the target of the plan, or the one CV that was uploaded.

    `None` without a CV, and with several CVs when the plan names none of them (Q118). The plan
    node fills `target_candidate` from the message; a value that is not one of the CVs of the
    request counts for nothing, so a thin state never starts the work on the wrong person.
    """
    cv_ids = tuple(dict.fromkeys(state["request"].cv_ids))
    plan = state.get("plan")
    if plan is not None and plan.target_candidate in cv_ids:
        return plan.target_candidate
    return cv_ids[0] if len(cv_ids) == 1 else None


def candidate_sends(
    state: AgentState, mode: Literal["skills_only", "match"], only: str | None = None
) -> list[Send]:
    """One `Send` per distinct CV of the request, in upload order; with `only`, just that CV.

    The alias of a CV is its place among all uploads, whether or not the others run. In `match`
    mode each task carries the chosen occupation and only the confirmations of its own CV for that
    occupation. Raises `KeyError` for a CV without a masked text and `ValueError` for `match`
    without a chosen occupation.
    """
    occupation = state.get("selected_occupation") if mode == "match" else None
    if mode == "match" and occupation is None:
        raise ValueError("selected_occupation is required in match mode")
    request = state["request"]
    masked_cvs = state.get("masked_cvs", {})
    sends: list[Send] = []
    for position, cv_id in enumerate(dict.fromkeys(request.cv_ids)):
        if only is not None and cv_id != only:
            continue
        confirmations = (
            tuple(
                confirmation
                for confirmation in request.confirmations
                if confirmation.cv_id == cv_id and confirmation.occupation_uri == occupation.uri
            )
            if occupation is not None
            else ()
        )
        task = CandidateTask(
            cv_id=cv_id,
            alias=candidate_alias(position),
            cv=masked_cvs[cv_id],
            mode=mode,
            occupation=occupation,
            confirmations=confirmations,
            session_id=request.session_id,
        )
        sends.append(Send(ASSESS_CANDIDATE, task))
    return sends


def route_after_guard(state: AgentState) -> str:
    """Only an explicit `ok` of the guard goes on; no status means no check was made."""
    if has_fatal_error(state):
        return COMPOSE_ANSWER
    status = state.get("input_status")
    if status is None or status.status != "ok":
        return COMPOSE_ANSWER
    return PLAN


def route_after_plan(state: AgentState) -> str | list[Send]:
    """Out of scope, a missing CV or job, or an unknown intent end in the answer."""
    if has_fatal_error(state):
        return COMPOSE_ANSWER
    intent = _intent(state)
    request = state["request"]
    if intent is None or intent == "out_of_scope":
        return COMPOSE_ANSWER
    if intent == "cv_skills":
        return candidate_sends(state, "skills_only") if request.cv_ids else COMPOSE_ANSWER
    if intent == "job_profile":
        return RESOLVE_OCCUPATION
    if intent == "cv_match" and not request.cv_ids:
        return COMPOSE_ANSWER
    if intent == "interview_prep" and request.cv_ids and interview_cv_id(state) is None:
        return COMPOSE_ANSWER
    plan = state["plan"]
    new_title = _is_new_job_title(plan.job_title)
    if not new_title and not request.session_occupation_uri:
        return COMPOSE_ANSWER
    return RESOLVE_OCCUPATION if new_title or request.reselect else SELECT_OCCUPATION


def route_after_resolve(state: AgentState) -> str:
    """Only a search with a reliable hit list goes to the selection."""
    if has_fatal_error(state):
        return COMPOSE_ANSWER
    result = state.get("occupation_rag")
    if result is None or result.verdict not in _SEARCH_FOUND:
        return COMPOSE_ANSWER
    return SELECT_OCCUPATION


def route_after_select(state: AgentState) -> str | list[Send]:
    """Fan out to the candidates, or go to the interview; "none of these" ends in the answer.

    An interview reads only the CV it is about; without a valid one it ends in the answer.
    """
    if has_fatal_error(state):
        return COMPOSE_ANSWER
    intent = _intent(state)
    if state.get("selected_occupation") is None or intent not in ("cv_match", "interview_prep"):
        return COMPOSE_ANSWER
    if state["request"].cv_ids:
        if intent == "interview_prep":
            target = interview_cv_id(state)
            return COMPOSE_ANSWER if target is None else candidate_sends(state, "match", target)
        return candidate_sends(state, "match")
    return PREPARE_INTERVIEW if intent == "interview_prep" else COMPOSE_ANSWER


def route_after_assess(state: AgentState) -> str:
    """Only an interview goes on after the assessment."""
    if has_fatal_error(state):
        return COMPOSE_ANSWER
    return PREPARE_INTERVIEW if _intent(state) == "interview_prep" else COMPOSE_ANSWER


def route_after_prepare(state: AgentState) -> str:
    """Only an existing draft goes to the human approval."""
    if has_fatal_error(state):
        return COMPOSE_ANSWER
    interview = state.get("interview")
    if interview is None or interview.draft is None:
        return COMPOSE_ANSWER
    return APPROVE_AND_SEND


def route_after_approve(state: AgentState) -> str:
    """Always the answer, approved or rejected; a fatal error does not change that."""
    return COMPOSE_ANSWER
