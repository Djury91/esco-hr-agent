"""The approval sheet of the invitation letter (DESIGN 4.3, 11.2, 13; T-36 AC-1..3, AC-11).

The payload of the `interrupt` is finished data: the draft the server made (subject, letter, hash,
placeholder of the recipient) and whether an address exists. The page shows the letter in an
editable box and, next to it and apart from it, the time the code checked (STATUS Q133): the code
compares only the "Időpont:" lines of an edited letter with those of the original, so a time
written anywhere else in the text is the person's to read, not the code's to know.

A click writes the decision into the memory (`chat.request_approval`); the hash it carries is the
one of the draft that was on the page, never computed here. The address is never on the page: the
payload has the placeholder only.
"""

from dataclasses import dataclass
from typing import Any, Literal

import streamlit as st

from esco_hr_agent.ui import texts
from esco_hr_agent.ui.chat import request_approval
from esco_hr_agent.ui.payload import dict_of, text_of
from esco_hr_agent.ui.state import UiData
from esco_hr_agent.ui.when import format_slot, parse_slot

_TIME_LABEL = "időpont:"
LETTER_HEIGHT = 360
MAX_LETTER_CHARS = 5000  # the API's MAX_EDITED_BODY: a longer edit is refused there


@dataclass(frozen=True)
class Draft:
    subject: str
    body: str
    draft_hash: str
    recipient_placeholder: str
    slot: tuple[str, str] | None  # the ISO start and end the code checked (STATUS Q136)


def parse_draft(sheet: dict[str, Any]) -> Draft | None:
    """The draft of the payload, or `None` while there is no letter or no hash to approve."""
    raw = dict_of(sheet.get("draft"))
    body, digest = text_of(raw.get("body")), text_of(raw.get("draft_hash"))
    if not body.strip() or not digest:
        return None
    slot = dict_of(raw.get("slot"))
    return Draft(
        text_of(raw.get("subject")),
        body,
        digest,
        text_of(raw.get("recipient_placeholder")),
        parse_slot(text_of(slot.get("start")), text_of(slot.get("end"))),
    )


def verified_time_lines(body: str) -> list[str]:
    """The "Időpont:" lines of the letter the server made: the one fact the code has checked."""
    return [line.strip() for line in body.splitlines() if _claims_time(line)]


def _claims_time(line: str) -> bool:
    # Simpler than the server's test (no NFKC, no hidden characters removed): enough for the
    # letter the server wrote, whose one time line is its own and whose other lines cannot start
    # with the label. An edit is checked by the server, not here.
    return line.strip().casefold().startswith(_TIME_LABEL)


def render(data: UiData, *, enabled: bool) -> None:
    """The form of the open approval; nothing is drawn when none is open."""
    sheet = data.approval
    if sheet is None:
        return
    st.subheader(texts.APPROVAL_HEADER)
    draft = parse_draft(sheet)
    if draft is None:
        st.warning(texts.DRAFT_MISSING)
        _render_buttons(data, None, enabled, sendable=False)
        return
    st.caption(texts.APPROVAL_INTRO)
    lines = verified_time_lines(draft.body)
    has_recipient = sheet.get("has_recipient") is True
    _render_header(draft)
    verified = _render_verified_time(draft.slot, lines)
    st.text_area(
        texts.LETTER_LABEL,
        value=draft.body,
        key=_body_key(data),
        height=LETTER_HEIGHT,
        # never shorter than the draft: the box would cut it, and the cut text would go as an edit
        max_chars=max(MAX_LETTER_CHARS, len(draft.body)),
        disabled=not enabled,
    )
    if not has_recipient:
        st.warning(texts.NO_RECIPIENT)
    _render_buttons(data, draft, enabled, sendable=has_recipient and verified)


def _body_key(data: UiData) -> str:
    return f"approval-body-{data.approval_serial}"


def _render_header(draft: Draft) -> None:
    with st.container(border=True):  # apart from the verified time and the letter (T-58)
        st.caption(texts.RECIPIENT)
        st.text(draft.recipient_placeholder)
        st.caption(texts.SUBJECT)
        st.text(draft.subject)


def _render_verified_time(slot: tuple[str, str] | None, lines: list[str]) -> bool:
    """The slot of the payload is the time the code checked; the time lines of the letter are the
    ones the server keeps as they are. Without either there is nothing verified to send."""
    if slot is None and not lines:
        st.warning(texts.NO_VERIFIED_TIME)
        return False
    with st.container(border=True):  # its own box (T-58)
        st.text(texts.VERIFIED_TIME_HEADER)
        if slot is not None:
            st.text(format_slot(*slot))
        if lines:
            if slot is not None:
                st.caption(texts.PROTECTED_LINE)
            for line in lines:
                st.text(line)
        st.caption(texts.VERIFIED_TIME_NOTE)
    return True


def _render_buttons(data: UiData, draft: Draft | None, enabled: bool, *, sendable: bool) -> None:
    digest = "" if draft is None else draft.draft_hash
    original = "" if draft is None else draft.body
    serial = data.approval_serial
    st.button(
        texts.APPROVE,
        key=f"approve-{serial}",
        type="primary",
        disabled=not (enabled and sendable and draft is not None),
        on_click=_decide,
        args=(data, "approve", digest, original),
    )
    st.button(
        texts.REJECT,
        key=f"reject-{serial}",
        disabled=not (enabled and draft is not None),
        on_click=_decide,
        args=(data, "reject", digest, original),
    )


def _decide(
    data: UiData, decision: Literal["approve", "reject"], draft_hash: str, original: str
) -> None:
    """The click: the text of the box is read now, and sent only if it differs from the draft."""
    typed = st.session_state.get(_body_key(data))
    edited = typed if isinstance(typed, str) and typed != original else None
    request_approval(data, decision, draft_hash, edited)
