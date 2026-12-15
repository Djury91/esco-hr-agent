"""The invitation letter and its sending (T-31, DESIGN 4.3, 7, 13, 14.1): no model, no network.

`draft_invitation` fills a fixed Hungarian template. The text of the occupation, the interviewers
and the place is untrusted (it comes from the user or the model), so it is cut to one clean line
first: a pasted line break cannot add a line to the letter, and a hidden character cannot turn
the subject around on the reader's screen.

`send_invitation` is the one way a letter reaches the outbox. The order is fixed and every step
is code, never a prompt: the draft is whole (its content gives its own hash), then the approval,
then an earlier receipt for the hash, then the address, then the write. The raw address is looked
up only at the last step, and it is never put into an exception, a log record or a receipt.
"""

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Final, Literal

from esco_hr_agent.domain import ApprovalDecision, InvitationDraft, SendReceipt, Slot
from esco_hr_agent.guards.characters import BLANK, without_hidden
from esco_hr_agent.guards.constraints import hungarian_date
from esco_hr_agent.tools.calendars import DAY_NAMES, TIMEZONE
from esco_hr_agent.tools.outbox import Letter, Outbox

ApprovalReason = Literal["no_decision", "rejected", "hash_mismatch", "draft_changed"]
EditProblem = Literal["empty", "not_encodable", "time_line_changed"]

RECIPIENT_PLACEHOLDER: Final = "[EMAIL_1]"
_SUBJECT: Final = "Meghívó interjúra"
_NO_PLACE: Final = "A helyszínről külön egyeztetünk."
_TIME_LABEL: Final = "időpont:"
_MAX_TEXT: Final = 200
_ELLIPSIS: Final = "…"
#: one address and nothing else: no second line, no second address, no name in front of it
_ONE_ADDRESS: Final = re.compile(r"[^\s@<>,;:()\[\]\\\"]{1,64}@[^\s@<>,;:()\[\]\\\"]{1,189}")
#: a character that must not stay in a line: control, lone surrogate, line and paragraph separator
_LINE_BREAKING: Final = frozenset({"Cc", "Cs", "Zl", "Zp"})


class ApprovalRequired(Exception):  # noqa: N818 - the name is the card's and the design's
    """The letter was not sent, because there is no valid approval of this very draft.

    `reason` says which check failed. The text holds the reason only, never the letter.
    """

    def __init__(self, reason: ApprovalReason) -> None:
        super().__init__(reason)
        self.reason = reason


class NoRecipient(Exception):  # noqa: N818 - the name is the card's
    """The approval was valid, but the candidate has no single e-mail address to write to."""


# --- the draft ---------------------------------------------------------------------------------


def draft_invitation(
    *,
    draft_id: str,
    cv_id: str | None,
    occupation_label: str,
    slot: Slot,
    interviewers: Sequence[str],
    location: str | None = None,
) -> InvitationDraft:
    """The invitation of one candidate, made from the template.

    `draft_id` comes from the caller (the thread of the run and the CV), so two sessions never get
    the same hash. Raises `ValueError` for a draft that would be wrong: no interviewer, a blank
    name or label, a time without a zone or one that ends before it starts.
    """
    label = _required_line(occupation_label, "the occupation label")
    names = [_required_line(name, "an interviewer name") for name in interviewers]
    if not names:
        raise ValueError("an invitation needs at least one interviewer")
    _check_slot(slot)
    body = _body(label, slot, names, _line(location or ""))
    draft = InvitationDraft(
        draft_id=draft_id,
        cv_id=cv_id,
        subject=f"{_SUBJECT}: {label}",
        body=body,
        recipient_placeholder=RECIPIENT_PLACEHOLDER,
        slot=slot,
        draft_hash="",
    )
    return draft.model_copy(update={"draft_hash": draft_hash_of(draft)})


def draft_hash_of(draft: InvitationDraft) -> str:
    """SHA-256 of the content a human approves, as JSON with sorted keys and UTF-8 text.

    The inputs are the draft and CV ids, subject, body, placeholder and the start and end of the
    time in UTC (the same moment in another zone gives the same hash). The `draft_hash` field is
    not an input. This is the one definition of the hash; the approval node uses it too.
    """
    content = {
        "draft_id": draft.draft_id,
        "cv_id": draft.cv_id,
        "subject": draft.subject,
        "body": draft.body,
        "recipient_placeholder": draft.recipient_placeholder,
        "slot_start": _utc(draft.slot.start),
        "slot_end": _utc(draft.slot.end),
    }
    canonical = json.dumps(content, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def with_body(draft: InvitationDraft, body: str) -> InvitationDraft:
    """The draft with an edited body and the hash of the new content; a blank body is refused."""
    if not body.strip():
        raise ValueError("the body of an invitation must not be empty")
    edited = draft.model_copy(update={"body": body})
    return edited.model_copy(update={"draft_hash": draft_hash_of(edited)})


def edited_body_problem(draft: InvitationDraft, body: str) -> EditProblem | None:
    """Why `body` cannot be the letter of `draft` after an edit, or `None` if it can."""
    return edit_problem(draft.body, body)


def edit_problem(original: str, body: str) -> EditProblem | None:
    """Why `body` cannot replace the letter `original`, or `None` if it can.

    It must have text and be encodable (a lone surrogate is not). The time line is the one fact the
    code has checked against the calendars (Q119), so the letter must keep exactly the lines that
    start with "Időpont:" of the original: not changed, not removed, no second one. A line counts
    whatever its case, the spaces before it and the hidden characters in it.
    """
    if not body.strip():
        return "empty"
    try:
        body.encode("utf-8")
    except UnicodeEncodeError:
        return "not_encodable"
    return None if _time_lines(body) == _time_lines(original) else "time_line_changed"


def _time_lines(body: str) -> list[str]:
    """The lines of the letter that claim to be the time line, without the spaces around them."""
    return [line.strip() for line in body.splitlines() if _claims_time(line)]


def _claims_time(line: str) -> bool:
    seen = unicodedata.normalize("NFKC", without_hidden(line)).casefold().strip()
    return seen.startswith(_TIME_LABEL)


def _line(text: str) -> str:
    """One clean line: no hidden or control character, no line break, one space between words."""
    plain = without_hidden(text).replace(BLANK, " ")
    spaced = "".join(" " if unicodedata.category(c) in _LINE_BREAKING else c for c in plain)
    clean = " ".join(spaced.split())
    if len(clean) <= _MAX_TEXT:
        return clean
    return clean[: _MAX_TEXT - 1].rstrip() + _ELLIPSIS


def _required_line(text: str, what: str) -> str:
    clean = _line(text)
    if not clean:
        raise ValueError(f"{what} must not be empty")
    return clean


def _aware(moment: datetime) -> datetime:
    if moment.utcoffset() is None:
        raise ValueError("the interview time must have a time zone")
    return moment


def _utc(moment: datetime) -> str:
    return _aware(moment).astimezone(UTC).isoformat()


def _check_slot(slot: Slot) -> None:
    if _aware(slot.end) <= _aware(slot.start):
        raise ValueError("the interview must end after it starts")


def _day(moment: datetime) -> str:
    return f"{hungarian_date(moment.date())} ({DAY_NAMES[moment.weekday()]})"


def _time_line(slot: Slot) -> str:
    start, end = slot.start.astimezone(TIMEZONE), slot.end.astimezone(TIMEZONE)
    if start.date() == end.date():
        return f"Időpont: {_day(start)} {start:%H:%M}–{end:%H:%M}"
    return f"Időpont: {_day(start)} {start:%H:%M} – {_day(end)} {end:%H:%M}"


def _names(names: Sequence[str]) -> str:
    if len(names) == 1:
        return names[0]
    return f"{', '.join(names[:-1])} és {names[-1]}"


def _body(label: str, slot: Slot, interviewers: Sequence[str], place: str) -> str:
    lines = [
        "Tisztelt Jelentkező!",
        "",
        f"Szeretnénk Önt interjúra meghívni a következő munkakörrel kapcsolatban: {label}.",
        "",
        _time_line(slot),
        f"{'Interjúztató' if len(interviewers) == 1 else 'Interjúztatók'}: {_names(interviewers)}",
        f"Helyszín: {place}" if place else _NO_PLACE,
        "",
        "Kérjük, jelezzen vissza, hogy az időpont megfelel-e Önnek.",
        "",
        "Üdvözlettel: a HR-csapat",
    ]
    return "\n".join(lines)


# --- the sending -------------------------------------------------------------------------------


def send_invitation(
    draft: InvitationDraft,
    decision: ApprovalDecision | None,
    outbox: Outbox,
    contact_resolver: Callable[[str], str | None],
) -> SendReceipt:
    """Write the approved letter to the outbox and return the receipt.

    Raises `ApprovalRequired` for anything but a valid approval of this very draft, and
    `NoRecipient` when the approval is valid but there is no address. The second call with the
    same approval returns the first receipt, without a look-up of the address.
    """
    if draft.draft_hash != draft_hash_of(draft):
        raise ApprovalRequired("draft_changed")
    _require_approval(draft, decision)
    earlier = outbox.find(draft.draft_hash)
    if earlier is not None:
        return earlier
    cv_id = _cv_id_of(draft)
    return outbox.write_after_approval(
        Letter(
            draft_hash=draft.draft_hash,
            cv_id=cv_id,
            recipient=_recipient_of(cv_id, contact_resolver),
            subject=draft.subject,
            body=draft.body,
            slot_start=draft.slot.start,
            slot_end=draft.slot.end,
        )
    )


def _require_approval(draft: InvitationDraft, decision: ApprovalDecision | None) -> None:
    if decision is None:
        raise ApprovalRequired("no_decision")
    if decision.decision != "approve":
        raise ApprovalRequired("rejected")
    if decision.draft_hash != draft.draft_hash:
        raise ApprovalRequired("hash_mismatch")
    if decision.edited_body is not None and decision.edited_body != draft.body:
        raise ApprovalRequired("draft_changed")


def _cv_id_of(draft: InvitationDraft) -> str:
    if draft.cv_id is None:
        raise NoRecipient("the draft has no candidate to write to")
    return draft.cv_id


def _recipient_of(cv_id: str, contact_resolver: Callable[[str], str | None]) -> str:
    try:
        address = contact_resolver(cv_id)
    except KeyError:
        address = None
    if address is None or not _ONE_ADDRESS.fullmatch(address.strip()):
        raise NoRecipient("the candidate has no single e-mail address")
    return address.strip()
