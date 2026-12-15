"""`approve_and_send`: the human approves the draft, and only then does the letter go (T-33).

The one gate of the system with a side effect (DESIGN 4.3, 13). The node stops with an `interrupt`
that shows the user everything the decision needs: the letter, the questions, the offered times and
the confirmation of the day. Only an explicit `approve` for the hash of the shown draft sends.

Three rules shape the code:

* Before `interrupt()` the node is cheap and has no effect, because LangGraph starts it again from
  its first line on every resume (S2): no model call, no address look-up, no write.
* The resume value is checked inside `interrupt()` as its `response_schema`, so a refused value is
  never stored and the run stays paused (as in `select_occupation`). The check is the shape, the
  hash of the draft, and for an edited letter the rule of `edited_body_problem` (the time line).
* After `interrupt()` returned nothing may raise: LangGraph has stored the value and would give it
  back at every later resume. The expected failures of the sending (no address, an outbox file that
  cannot be written, a time that has passed) end the run with a note and an empty `sent`; the
  answer says why.

The raw address is looked up in the sending tool at the last moment and never reaches the state.
"""

import asyncio
import logging
import sqlite3
from collections.abc import Callable
from typing import Any, Literal, Self

from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from esco_hr_agent.domain import (
    ApprovalDecision,
    InterviewPack,
    InvitationDraft,
    SendReceipt,
    Slot,
)
from esco_hr_agent.graph import messages
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.graph.nodes import Node
from esco_hr_agent.graph.nodes.select import InvalidResumeValue, refused_resume
from esco_hr_agent.graph.routers import APPROVE_AND_SEND
from esco_hr_agent.graph.state import AgentState
from esco_hr_agent.tools.invitation import (
    ApprovalRequired,
    NoRecipient,
    edited_body_problem,
    send_invitation,
    with_body,
)
from esco_hr_agent.tools.outbox import OutboxBusyError
from esco_hr_agent.trace import traced

APPROVAL = "approval"

_log = logging.getLogger(__name__)


class _TimePassed(Exception):  # noqa: N818 - an outcome, not an error
    """The interview time has already begun at the moment of the approval."""


class _ApprovalResume(BaseModel):
    """The shape of the resume value: the decision, the hash it is about, the edited letter."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)

    decision: Literal["approve", "reject"]
    draft_hash: str
    edited_body: str | None = None


def _resume_model(draft: InvitationDraft) -> type[_ApprovalResume]:
    """The resume schema of one question: the shape, and a decision about this very draft."""

    class DraftResume(_ApprovalResume):
        @model_validator(mode="after")
        def _is_about_this_draft(self) -> Self:
            if self.draft_hash != draft.draft_hash:
                raise InvalidResumeValue("draft_hash", "hash_mismatch")
            if self.decision == "approve" and self.edited_body is not None:
                problem = edited_body_problem(draft, self.edited_body)
                if problem is not None:
                    raise InvalidResumeValue("edited_body", problem)
            return self

    return DraftResume


def _payload(state: AgentState, pack: InterviewPack, draft: InvitationDraft) -> dict[str, Any]:
    """What the user decides on, as plain data. The address is not here, only whether one exists."""
    masked = state.get("masked_cvs", {}).get(draft.cv_id or "")
    return {
        "type": APPROVAL,
        "alias": pack.candidate_alias,
        "draft": {
            "subject": draft.subject,
            "body": draft.body,
            "draft_hash": draft.draft_hash,
            "recipient_placeholder": draft.recipient_placeholder,
            "slot": _slot_view(draft.slot),  # the time the code checked, apart from the text
        },
        "has_recipient": masked is not None and masked.pii_counts.get("EMAIL", 0) > 0,
        "questions": [question.model_dump() for question in pack.questions],
        "pending_count": pack.pending_count,
        "day_confirmation": pack.day_confirmation,
        "slots": [_slot_view(slot) for slot in pack.slots],
    }


def _slot_view(slot: Slot) -> dict[str, Any]:
    return {
        "start": slot.start.isoformat(),
        "end": slot.end.isoformat(),
        "participants": list(slot.participants),
    }


def _approved(
    draft: InvitationDraft, resume: _ApprovalResume
) -> tuple[InvitationDraft, ApprovalDecision]:
    """The letter that goes out and the approval of exactly that letter.

    A text that differs from the draft is a new draft with its own hash; the approval is then for
    that hash, because the user saw and approved this text. Line ends are made `\\n`.
    """
    body = None if resume.edited_body is None else _unix_lines(resume.edited_body)
    if body is None or body == draft.body:
        return draft, ApprovalDecision(decision="approve", draft_hash=draft.draft_hash)
    edited = with_body(draft, body)
    return edited, ApprovalDecision(
        decision="approve", draft_hash=edited.draft_hash, edited_body=body
    )


def _unix_lines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def make_approve_and_send(deps: Deps) -> Node:
    """The node, with the outbox, the address look-up and the clock of `deps`."""

    @traced(APPROVE_AND_SEND)
    async def approve_and_send(state: AgentState) -> dict[str, Any]:
        pack = state.get("interview")
        if pack is None or pack.draft is None:
            raise ValueError("approve_and_send needs a draft")
        draft = pack.draft
        try:
            resume = interrupt(_payload(state, pack, draft), response_schema=_resume_model(draft))
        except ValidationError as error:
            raise refused_resume(error) from None
        if resume.decision == "reject":
            return {"approval": ApprovalDecision(decision="reject", draft_hash=draft.draft_hash)}
        return await _send_approved(deps, *_approved(draft, resume))

    return approve_and_send


async def _send_approved(
    deps: Deps, draft: InvitationDraft, decision: ApprovalDecision
) -> dict[str, Any]:
    """Send the approved letter; a failure to expect is a note and an empty `sent`."""
    try:
        receipt = await _finish_in_thread(_send_in_time, deps, draft, decision)
    except _TimePassed:
        return _not_sent(decision, messages.ERROR_TIME_PASSED)
    except NoRecipient:
        return _not_sent(decision, messages.ERROR_NO_RECIPIENT)
    except (OutboxBusyError, sqlite3.Error) as error:
        # a locked file or a full disk: the transaction was rolled back, nothing is in the outbox
        _log.warning("outbox_write_failed: %s", type(error).__name__)
        return _not_sent(decision, messages.ERROR_OUTBOX_BUSY)
    except ApprovalRequired:
        # the node gave a valid approval, so this is a bug of the code and never the user's doing
        return {
            "approval": decision,
            "errors": [messages.fatal_error(messages.ERROR_SEND_REFUSED, APPROVE_AND_SEND)],
        }
    return {"approval": decision, "sent": receipt}


async def _finish_in_thread(
    send: Callable[[Deps, InvitationDraft, ApprovalDecision], SendReceipt],
    deps: Deps,
    draft: InvitationDraft,
    decision: ApprovalDecision,
) -> SendReceipt:
    """Run the send on a worker thread and wait for it to end even when the run is cancelled.

    A cancelled `to_thread` call keeps running on its thread. The erase of a session stops the
    runs and only then forgets the candidates in the outbox, so a send that wrote its row after
    the forget would leave the address and the letter in the file (package review F1). Here the
    run ends only after the send, and then the cancel goes on.
    """
    work = asyncio.ensure_future(asyncio.to_thread(send, deps, draft, decision))
    cancelled = False
    while not work.done():
        try:
            await asyncio.wait({work})  # never cancels `work` and never raises its error
        except asyncio.CancelledError:
            cancelled = True
    if cancelled:
        work.exception()  # read it, so that asyncio does not report it as never retrieved
        raise asyncio.CancelledError
    return work.result()


def _send_in_time(deps: Deps, draft: InvitationDraft, decision: ApprovalDecision) -> SendReceipt:
    """Send unless the time has passed. A letter that went out earlier (the process stopped before
    the checkpoint) gives its first receipt, whatever the time is now. Blocking."""
    if deps.now() >= draft.slot.start and deps.outbox.find(draft.draft_hash) is None:
        raise _TimePassed
    return send_invitation(draft, decision, deps.outbox, deps.contact_of)


def _not_sent(decision: ApprovalDecision, code: str) -> dict[str, Any]:
    return {"approval": decision, "errors": [messages.note_error(code, APPROVE_AND_SEND)]}
