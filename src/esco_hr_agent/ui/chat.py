"""The conversation: the two-step submit, the run of a request and the drawing of the answers.

A click must not start a run in the same script run. Streamlit runs the script again on every
interaction, and a rerun cuts a running stream (the server then stops the run). So a click only
writes a `Pending` request into the memory and marks the page busy (`request_message`,
`request_resume`); the next drawing shows every widget disabled and only then reads the stream
(`run_pending`). Whatever happens in between (an error, a refused request, a cut connection, an
unexpected exception) the page is free again in the `finally` of `run_pending`.
"""

import logging
import re
from collections.abc import Callable, Generator
from contextlib import closing
from typing import Any, Literal

import streamlit as st

from esco_hr_agent.ui import texts
from esco_hr_agent.ui.client import ApiClient
from esco_hr_agent.ui.errors import ApiError
from esco_hr_agent.ui.payload import dict_of, dicts_of, int_of, text_of
from esco_hr_agent.ui.safe_text import esco_url, plain, plain_with_esco_links
from esco_hr_agent.ui.selection import refresh_occupation
from esco_hr_agent.ui.sse import SseEvent
from esco_hr_agent.ui.state import (
    ChatEntry,
    DecisionNote,
    Pending,
    TableState,
    UiData,
    forget_session,
    reset_turn,
)

#: how often the plan is asked for while the run goes on: it appears in the checkpoint a moment
#: after the node ended, and an answer that never comes must not become a flood of requests
PLAN_ATTEMPTS = 6
OCCUPATION_QUESTION = "occupation_choice"
APPROVAL_QUESTION = "approval"
UNAVAILABLE = "unavailable"
TERMINAL = frozenset({"final", "error", "interrupt"})
HINTS = frozenset({"job_profile", "cv_match", "cv_skills", "interview_prep"})
_log = logging.getLogger(__name__)
#: the failures after which the service may have changed: `/ready` is read again
_SERVICE_FAILURES = frozenset({"unreachable", "timeout", "unavailable", "server", "stream_broken"})
#: the kind of a portal page, from its address (`/classification/occupation?uri=…`)
_PAGE_KIND = re.compile(r"/classification/(occupation|skill)\?")


# --- the first step: a click writes the request down ------------------------------------------


def request_message(
    data: UiData,
    message: str,
    *,
    shown: str | None = None,
    intent_hint: str | None = None,
    reselect: bool = False,
) -> None:
    """Queue a message. `shown` is the line of the conversation when it differs from `message`."""
    if data.busy or data.pending is not None or not message.strip():
        return
    body: dict[str, Any] = {"message": message}
    if intent_hint is not None:
        body["intent_hint"] = intent_hint
    if reselect:
        body["reselect"] = True
    elif intent_hint == "interview_prep":
        body.update(data.interview.extras())
    data.messages.append(ChatEntry("user", message if shown is None else shown))
    _queue(data, Pending("message", body))


def request_resume(data: UiData, choice: str, shown: str) -> None:
    """Queue the answer to the open question of the occupation."""
    if data.busy or data.pending is not None or data.question is None:
        return
    data.messages.append(ChatEntry("user", shown))
    _queue(data, Pending("resume", {"clarify": {"choice": choice}}))


def request_approval(
    data: UiData,
    decision: Literal["approve", "reject"],
    draft_hash: str,
    edited_body: str | None,
) -> None:
    """Queue the decision on the draft of the open approval. `draft_hash` is the hash of the draft
    the page showed; it must be the one of the open approval, and without one nothing is queued.
    A rejection never carries a text."""
    if data.busy or data.pending is not None or not draft_hash:
        return
    offered = dict_of(dict_of(data.approval).get("draft")).get("draft_hash")
    if offered != draft_hash:
        return
    shown = texts.APPROVED_SHOWN if decision == "approve" else texts.REJECTED_SHOWN
    data.messages.append(ChatEntry("user", shown))
    value = {
        "decision": decision,
        "draft_hash": draft_hash,
        "edited_body": edited_body if decision == "approve" else None,
    }
    _queue(data, Pending("resume", {"approval": value}))


def request_retry(data: UiData) -> None:
    """ "Újra": the last message goes again as it was, without a new line in the conversation."""
    body = data.last_message
    if data.busy or data.pending is not None or body is None:
        return
    _queue(data, Pending("message", dict(body)))


def request_reselect(data: UiData) -> None:
    """ "Módosítom": the message that gave the occupation goes again, with `reselect`. The label of
    the button is never the message: the question is the old one, and the plan follows the hint."""
    if data.occupation_message is None:
        return
    intent = text_of(dict_of(data.plan).get("intent"))
    hint = intent if intent in HINTS else None
    request_message(
        data,
        data.occupation_message,
        shown=texts.REVISE_MESSAGE,
        intent_hint=hint,
        reselect=True,
    )


def _queue(data: UiData, pending: Pending) -> None:
    if pending.kind == "message":
        data.last_message = dict(pending.body)
    data.pending = pending
    data.busy = True
    data.error = None
    data.decision_note = None


# --- the second step: the stream ---------------------------------------------------------------


def run_pending(client: ApiClient, data: UiData, on_update: Callable[[], None]) -> bool:
    """Send the queued request and read its events. Returns whether the page should be redrawn.

    `on_update` draws the live panels. The control exceptions of Streamlit (a rerun, a stop) are
    not `Exception`s and pass through. One comes when a click arrives during the run: the request
    is dropped and the page stays busy, so the callback of that click, which runs before the next
    draw, drops the click instead of sending a second request; the next draw frees the page
    (`app.main`), and the user is told that the run was cut.
    """
    pending = data.pending
    if pending is None:
        data.busy = False
        return False
    try:
        _execute(client, data, pending, on_update)
    except ApiError as error:
        handle_error(data, error)
    except Exception as error:  # a broken event or a bug must end in a message, not a traceback
        _log.warning("ui_run_failed: %s", type(error).__name__)  # the type only: no CV text
        data.error = texts.UNEXPECTED
    except BaseException:
        data.pending = None
        data.error = texts.RUN_CUT
        raise
    if "approval" in pending.body:
        note_decision(data)
    data.pending = None
    data.busy = False
    return True


def note_decision(data: UiData) -> None:
    """Keep what came of a decision on the letter, for the tab of the letter (T-58): the
    conversation that also shows it is above the tabs, out of sight of the clicked button."""
    if data.error:
        data.decision_note = DecisionNote(data.error, failed=True)
        return
    last = data.messages[-1] if data.messages else None
    if last is None or last.role != "assistant" or not last.text.strip():
        return
    failed = last.is_error or (last.answer is not None and _unavailable(last.answer))
    data.decision_note = DecisionNote(last.text, failed=failed)


def _execute(
    client: ApiClient, data: UiData, pending: Pending, on_update: Callable[[], None]
) -> None:
    if pending.kind == "message":
        session_id = ensure_session(client, data)
        reset_turn(data)
        data.turn_message = text_of(pending.body.get("message"))
        events = client.stream_message(session_id, pending.body)
    else:
        events = client.resume(_thread_of(data), pending.body)
    consume(events, client, data, on_update)
    if _approves(pending) and data.final is None:
        data.outbox_stale = True  # the letter may have gone before the line broke: look again


def _approves(pending: Pending) -> bool:
    return dict_of(pending.body.get("approval")).get("decision") == "approve"


def ensure_session(client: ApiClient, data: UiData) -> str:
    """The id of the session; the first call opens it."""
    if data.session_id is None:
        data.session_id = client.create_session()
    return data.session_id


def _thread_of(data: UiData) -> str:
    if data.thread_id is None:
        raise ApiError("not_found", texts.NOT_FOUND)
    return data.thread_id


def handle_error(data: UiData, error: ApiError) -> None:
    """A refused or broken call. A 422 on a resume leaves the question open (AC-9); a 404 means
    that the session is gone: the UI starts a new one and says so."""
    data.error = error.message
    note_failure(data, error)
    if error.kind == "not_found":
        forget_session(data)
        data.error = texts.SESSION_EXPIRED
    elif error.kind == "not_paused":
        data.question = None
        data.approval = None


def note_failure(data: UiData, error: ApiError) -> None:
    """A call that failed because of the service, not because of the request: the page asks
    `/ready` again before it trusts the model line it has."""
    if error.kind in _SERVICE_FAILURES:
        data.ready_stale = True


def consume(
    events: Generator[SseEvent, None, None],
    client: ApiClient,
    data: UiData,
    on_update: Callable[[], None],
) -> None:
    """Fold the events into the memory, one by one, drawing after each; close the stream."""
    plan_tries = 0
    plan_ended = False
    ended = False
    with closing(events):
        for event in events:
            name = text_of(event.get("event"))
            payload = dict_of(event.get("data"))
            if name != "interrupt":  # the run went on: the old question is answered
                data.question = None
                data.approval = None
            _apply(name, payload, data)
            if name == "node_end" and text_of(payload.get("node")) == "plan":
                plan_ended = True
            elif plan_ended and data.plan is None and plan_tries < PLAN_ATTEMPTS:
                plan_tries += 1
                _fetch_plan(client, data)
            on_update()
            if name in TERMINAL:
                ended = True
                break
    if not ended:
        data.error = texts.NO_FINAL
    if data.plan is None:
        _fetch_plan(client, data)
    if ended and data.final is not None:
        refresh_occupation(client, data)
        update_table(data)
    on_update()


def update_table(data: UiData) -> None:
    """The table follows the run. Another occupation ends it; a finished `cv_match` run opens a
    new one; every other run (a question, a job, the skills of the CVs) leaves it as it is, with
    the unsaved decisions in it."""
    occupation = data.occupation
    if data.table is not None and (
        occupation is None or data.table.occupation_uri != occupation.uri
    ):
        data.table = None
    answer = dict_of(dict_of(data.final).get("answer"))
    matched = text_of(dict_of(data.plan).get("intent")) == "cv_match"
    if occupation is None or not matched or text_of(dict_of(data.final).get("status")) != "done":
        return
    if data.candidates:
        comparison = dicts_of(answer.get("comparison")) if answer.get("comparison") else None
        order = [cv.cv_id for cv in data.cvs]
        data.table = TableState.of(occupation.uri, data.candidates, comparison, order)


def _apply(name: str, payload: dict[str, Any], data: UiData) -> None:
    thread = payload.get("thread_id")
    if isinstance(thread, str) and thread:
        data.thread_id = thread
    if name == "node_start":
        data.steps.start(payload)
    elif name == "node_end":
        data.steps.finish(payload)
        data.usage.add(payload)
    elif name == "rag":
        data.rag.add(payload)
    elif name == "candidate":
        candidate = dict_of(payload.get("candidate"))
        data.candidates.append(candidate)
        data.steps.candidate(text_of(candidate.get("alias")))
    elif name == "interrupt":
        _on_interrupt(payload, data)
    elif name == "final":
        data.final = payload
        if dict_of(payload.get("interview")).get("sent_at"):
            data.outbox_stale = True
        data.messages.append(
            ChatEntry("assistant", text_of(dict_of(payload.get("answer")).get("text")), payload)
        )
    elif name == "error":
        data.messages.append(ChatEntry("assistant", text_of(payload.get("message")), is_error=True))


def _on_interrupt(payload: dict[str, Any], data: UiData) -> None:
    kind = text_of(payload.get("type"))
    if kind == OCCUPATION_QUESTION:
        data.question = dict_of(payload.get("payload"))
        data.question_serial += 1
    elif kind == APPROVAL_QUESTION and _has_draft(dict_of(payload.get("payload"))):
        data.approval = dict_of(payload.get("payload"))
        data.approval_serial += 1
    else:  # a question this version of the UI cannot show must not hang the run in silence
        data.error = texts.UNEXPECTED


def _has_draft(question: dict[str, Any]) -> bool:
    """An approval without a draft object is not one this page can show: it is a broken event."""
    return isinstance(question.get("draft"), dict)


def _fetch_plan(client: ApiClient, data: UiData) -> None:
    """The plan from the run record; a failed or empty answer changes nothing."""
    if data.thread_id is None:
        return
    try:
        plan = client.get_run(data.thread_id).get("plan")
    except ApiError:
        return
    if isinstance(plan, dict):
        data.plan = plan


# --- drawing ------------------------------------------------------------------------------------


def render_history(data: UiData) -> None:
    for entry in data.messages:
        role = "user" if entry.role == "user" else "assistant"
        with st.chat_message(role):
            if entry.answer is not None:
                _render_answer(entry.answer)
            elif entry.is_error:
                st.error(plain(entry.text))
            else:
                st.markdown(plain(entry.text))
    _render_retry(data)
    if data.error:
        st.error(plain(data.error))


def _render_retry(data: UiData) -> None:
    """ "Újra" under the newest answer when it says that the service was not available."""
    last = data.messages[-1] if data.messages else None
    if last is None or last.answer is None or not _unavailable(last.answer):
        return
    st.button(
        texts.RETRY_RUN, key="retry-run", disabled=data.busy, on_click=request_retry, args=(data,)
    )


def _unavailable(final: dict[str, Any]) -> bool:
    return text_of(final.get("status")) == UNAVAILABLE


def _render_answer(final: dict[str, Any]) -> None:
    answer = dict_of(final.get("answer"))
    if _unavailable(final):  # no hit, no source, no table: only the honest "not available"
        st.error(plain(text_of(answer.get("text"))))
        st.caption(texts.STATUS_NOTES[UNAVAILABLE])
        return
    st.markdown(plain_with_esco_links(text_of(answer.get("text"))))
    note = texts.STATUS_NOTES.get(text_of(final.get("status")))
    if note:
        st.caption(note)
    if answer.get("dropped_count"):
        st.caption(texts.DROPPED_NOTE)
    for error in dicts_of(final.get("errors")):
        st.caption(plain(text_of(error.get("message"))))
    citations = dicts_of(answer.get("citations"))
    if citations:
        st.caption(texts.CITATIONS_HEADER)
    for citation in citations:
        st.markdown(plain(f"[{citation.get('number')}] {text_of(citation.get('text'))}"))
    for url, numbers in source_pages(citations).items():
        st.link_button(texts.open_esco(_page_kind(url), numbers), url)


def source_pages(citations: list[dict[str, Any]]) -> dict[str, list[int]]:
    """The ESCO pages of the sources, each with the numbers of its sources, in the order they first
    come (T-56): the facts of one occupation are on one page, so they share one button. A link that
    is not on the portal is never offered, whatever the API says."""
    pages: dict[str, list[int]] = {}
    for citation in citations:
        url = esco_url(citation.get("esco_link"))
        if url is not None:
            pages.setdefault(url, []).append(int_of(citation.get("number")))
    return pages


def _page_kind(url: str) -> str | None:
    match = _PAGE_KIND.search(url)
    return None if match is None else match[1]
