"""The endpoints of a run: a message, the answer to a question, the trace (DESIGN 11.1; T-23).

Every check that can refuse the request comes before anything is written: the session and the
thread (404), the readiness (503), the size and the shape of the body (413, 422), the CVs (422),
another run of the session (409), the state of the thread (409) and the answer against the open
question (422): an occupation among the offered ones, an approval of the offered draft, with a
letter that keeps its time line. The interview wishes are checked against the calendars before the
thread is kept. Only then is the message kept in the store and the run started. The answers name a
field and a rule, never a value.
"""

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from langgraph.types import Command

from esco_hr_agent.api.cv_store import CvStore, Session, UnknownSession
from esco_hr_agent.api.deps import (
    UNKNOWN_CV,
    UNKNOWN_SESSION,
    LiveSession,
    LiveThread,
    ReadyDeps,
    RunRefused,
    Runtime,
    RuntimeDep,
    read_body,
    refusal,
)
from esco_hr_agent.api.errors import parsed_body
from esco_hr_agent.api.runs import (
    Question,
    launch_run,
    main_graph,
    open_question,
    read_run,
    run_config,
    start_run,
)
from esco_hr_agent.api.schemas import (
    ApprovalValue,
    ClarifyValue,
    MessageBody,
    ResumeBody,
    RunView,
)
from esco_hr_agent.api.sse import RunStream
from esco_hr_agent.domain import ChatRequest, Intent, InterviewOptions
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.graph.nodes.approve import APPROVAL
from esco_hr_agent.graph.nodes.select import (
    NONE_CHOICE,
    OCCUPATION_CHOICE,
    InvalidResumeValue,
    check_choice,
)
from esco_hr_agent.tools.invitation import edit_problem

router = APIRouter()
NOT_PAUSED = "A futás nem vár válaszra."
_DEFAULT_RESELECT_INTENT: Intent = "job_profile"


@router.post("/v1/sessions/{session_id}/messages", response_model=None)
async def post_message(
    request: Request, session: LiveSession, runtime: RuntimeDep, deps: ReadyDeps
) -> RunStream:
    body = parsed_body(MessageBody, await read_body(request))
    cv_ids = _cv_ids(session, body)
    hint = _intent_hint(session, body)
    options = _interview_options(body, deps)
    try:
        runtime.runs.check_free(session.session_id)
        ref, thread_id = await asyncio.to_thread(_keep, runtime.store, session.session_id, body)
    except RunRefused as error:
        raise refusal(error) from None
    except UnknownSession:
        raise HTTPException(status_code=404, detail=UNKNOWN_SESSION) from None
    chat = ChatRequest(
        message_ref=ref,
        cv_ids=cv_ids,
        session_occupation_uri=session.occupation_uri,
        confirmations=session.confirmations,
        intent_hint=hint,
        interview_options=options,
        reselect=body.reselect,
        session_id=session.session_id,
    )
    try:
        return start_run(runtime, deps, session.session_id, thread_id, {"request": chat})
    except RunRefused as error:
        raise refusal(error) from None


@router.post("/v1/runs/{thread_id}/resume", response_model=None)
async def resume_run(
    request: Request, thread: LiveThread, runtime: RuntimeDep, deps: ReadyDeps
) -> RunStream:
    body = parsed_body(ResumeBody, await read_body(request))
    try:
        run = runtime.runs.claim(thread.session.session_id, thread.thread_id)
    except RunRefused as error:
        raise refusal(error) from None
    try:
        value = await _checked_value(runtime, deps, thread.thread_id, body)
    except BaseException:
        runtime.runs.abandon(run)
        raise
    try:
        return launch_run(runtime, deps, run, Command(resume=value))
    except RunRefused as error:
        raise refusal(error) from None


@router.get("/v1/runs/{thread_id}")
async def get_run(thread: LiveThread, runtime: RuntimeDep, deps: ReadyDeps) -> RunView:
    return await read_run(runtime, deps, thread.thread_id)


def _cv_ids(session: Session, body: MessageBody) -> tuple[str, ...]:
    """The CVs of the request: those named (all of them must be the session's own) or all."""
    own = tuple(cv.cv_id for cv in session.cvs)
    if body.cv_ids is None:
        return own
    if not set(body.cv_ids) <= set(own):  # another session's CV is not told from an unknown one
        raise HTTPException(status_code=422, detail=UNKNOWN_CV)
    return tuple(dict.fromkeys(body.cv_ids))


def _intent_hint(session: Session, body: MessageBody) -> Intent | None:
    """The hint of the request; "módosítom" needs an earlier choice and plans without the model."""
    if not body.reselect:
        return body.intent_hint
    if session.occupation_uri is None:
        raise HTTPException(
            status_code=422, detail=[{"loc": ["reselect"], "type": "no_earlier_choice"}]
        )
    return body.intent_hint or _DEFAULT_RESELECT_INTENT


def _interview_options(body: MessageBody, deps: Deps) -> InterviewOptions | None:
    """The interview wishes of the request; an interviewer must own one of the calendars."""
    given = body.interview_options
    if given is None:
        return None
    known = {calendar.owner for calendar in deps.calendars}
    for position, name in enumerate(given.interviewers):
        if name not in known:
            loc: list[str | int] = ["interview_options", "interviewers", position]
            raise _unprocessable(loc, "unknown_interviewer")
    return given.as_options()


def _keep(store: CvStore, session_id: str, body: MessageBody) -> tuple[str, str]:
    """The raw message into the store and the next thread of the session (blocking)."""
    return store.add_message(session_id, body.message), store.next_thread_id(session_id)


async def _checked_value(
    runtime: Runtime, deps: Deps, thread_id: str, body: ResumeBody
) -> dict[str, Any]:
    """The value to resume with, after the thread and the choice have been checked."""
    graph = main_graph(runtime, deps)
    snapshot = await graph.aget_state(run_config(runtime, thread_id))
    question = open_question(snapshot)
    if question is None:
        raise HTTPException(status_code=409, detail=NOT_PAUSED)
    return _resume_value(body, question)


def _resume_value(body: ResumeBody, question: Question) -> dict[str, Any]:
    if body.approval is not None:
        return _approval_value(body.approval, question)
    assert body.clarify is not None  # the body has exactly one of the two values
    return _choice_value(body.clarify, question)


def _choice_value(clarify: ClarifyValue, question: Question) -> dict[str, Any]:
    if question.type != OCCUPATION_CHOICE:
        raise _unprocessable(["clarify"], "not_asked")
    choice = clarify.choice
    offered = frozenset(
        option["uri"] for option in question.payload.get("options", ()) if "uri" in option
    )
    try:
        check_choice(choice, offered)
    except InvalidResumeValue as error:
        raise _unprocessable(["clarify", error.field], error.reason) from None
    if choice == NONE_CHOICE and not question.payload.get("allow_none"):
        raise _unprocessable(["clarify", "choice"], "not_offered")
    return {"choice": choice}


def _approval_value(approval: ApprovalValue, question: Question) -> dict[str, Any]:
    """The decision, if it is about the offered draft and (on approval) the letter keeps its time.

    Nothing is sent from here: a value that is refused never reaches the checkpoint, and the run
    waits for a good one.
    """
    if question.type != APPROVAL:
        raise _unprocessable(["approval"], "not_asked")
    draft = question.payload["draft"]
    if approval.draft_hash != draft["draft_hash"]:
        raise _unprocessable(["approval", "draft_hash"], "hash_mismatch")
    if approval.decision == "approve" and approval.edited_body is not None:
        problem = edit_problem(draft["body"], approval.edited_body)
        if problem is not None:
            raise _unprocessable(["approval", "edited_body"], problem)
    return approval.model_dump()


def _unprocessable(loc: list[str | int], kind: str) -> HTTPException:
    return HTTPException(status_code=422, detail=[{"loc": loc, "type": kind}])
