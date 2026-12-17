"""The interview side of the page (DESIGN 8.4, 11.2; T-36 AC-4..6, AC-9).

Three parts. The settings (calendars, length, up to five highlighted skills, the candidate) are in
the sidebar and go out with the "Interjú előkészítése" button only. The sheet shows what the run
prepared: the confirmed day, the offered times, the questions with their source, and the open
approval. The outbox tab lists the letters that were "sent" (a mock: nothing leaves the machine); it
is read when the page opens and again after a send.

The page decides nothing here. The names of the calendars come from `GET /v1/interviewers`, the
times and questions from the payload, and the outbox from `GET /v1/outbox`; every foreign string is
drawn with `st.text` or `plain`.
"""

import unicodedata
from typing import Any

import streamlit as st

from esco_hr_agent.ui import approval, texts
from esco_hr_agent.ui.client import ApiClient
from esco_hr_agent.ui.errors import ApiError
from esco_hr_agent.ui.payload import dict_of, dicts_of, int_of, strings_of, text_of
from esco_hr_agent.ui.safe_text import plain
from esco_hr_agent.ui.state import (
    DEFAULT_DURATION_MIN,
    MAX_HIGHLIGHTED,
    ReadyInfo,
    UiData,
)
from esco_hr_agent.ui.when import format_moment, format_slot

FEATURE = "interview_prep"
MIN_DURATION_MIN = 15
MAX_DURATION_MIN = 240
DURATION_STEP_MIN = 15
MAX_SLOTS_SHOWN = 3
MAX_CALENDARS = 5  # the API's MAX_INTERVIEWERS


# --- the settings (sidebar) ----------------------------------------------------------------------


def render_settings(client: ApiClient, data: UiData, info: ReadyInfo, *, enabled: bool) -> None:
    """The interview settings, or nothing when this version of the service has no interview."""
    if FEATURE not in info.features:
        return
    with st.expander(texts.INTERVIEW_SETTINGS):
        _render_calendars(client, data, enabled)
        data.interview.duration_min = _render_duration(enabled)
        _render_highlights(data, enabled)
        _render_candidate(data, enabled)


def load_interviewers(client: ApiClient, data: UiData) -> None:
    """Ask the API for the owners of the calendars; a failure is remembered, not retried."""
    try:
        names = strings_of(client.interviewers().get("interviewers"))
    except ApiError as error:
        data.interviewers, data.interviewers_problem = None, error.message
        return
    data.interviewers, data.interviewers_problem = names, None


def _render_calendars(client: ApiClient, data: UiData, enabled: bool) -> None:
    if data.interviewers is None and data.interviewers_problem is None:
        load_interviewers(client, data)
    if data.interviewers is None:
        st.caption(texts.CALENDARS_UNAVAILABLE)
        st.button(
            texts.CALENDARS_RETRY,
            key="calendars-retry",
            disabled=not enabled,
            on_click=load_interviewers,
            args=(client, data),
        )
        data.interview.interviewers = []
        return
    data.interview.interviewers = st.multiselect(
        texts.CALENDARS_LABEL,
        data.interviewers,
        format_func=plain,
        key="interview-calendars",
        max_selections=MAX_CALENDARS,
        placeholder=texts.PICK_MANY,
        # "Select all" is English and would choose every calendar in one click (STATUS Q199)
        select_all=False,
        help=texts.CALENDARS_HELP,
        disabled=not enabled,
    )


def _render_duration(enabled: bool) -> int:
    chosen = st.number_input(
        texts.DURATION_LABEL,
        min_value=MIN_DURATION_MIN,
        max_value=MAX_DURATION_MIN,
        value=DEFAULT_DURATION_MIN,
        step=DURATION_STEP_MIN,
        key="interview-duration",
        disabled=not enabled,
    )
    return int(chosen) if chosen is not None else DEFAULT_DURATION_MIN


def fold(name: str) -> str:
    """The name for ordering: lower case, without accents (the order the server asks in)."""
    decomposed = unicodedata.normalize("NFKD", name.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def default_highlights(skills: tuple[tuple[str, str], ...]) -> list[str]:
    """The first five required skills by name: what the interview asks about unless told."""
    ordered = sorted(skills, key=lambda skill: (fold(skill[1]), skill[1], skill[0]))
    return [uri for uri, _ in ordered[:MAX_HIGHLIGHTED]]


def _render_highlights(data: UiData, enabled: bool) -> None:
    occupation = data.occupation
    if occupation is None or not occupation.essential:
        st.caption(texts.HIGHLIGHT_NEEDS_OCCUPATION)
        data.interview.highlighted = []
        return
    names = dict(occupation.essential)
    chosen = st.multiselect(
        texts.HIGHLIGHT_LABEL,
        list(names),
        default=default_highlights(occupation.essential),
        format_func=lambda uri: plain(names[uri]),
        key=f"interview-highlights-{occupation.uri}",
        max_selections=MAX_HIGHLIGHTED,
        placeholder=texts.PICK_MANY,
        select_all=False,
        disabled=not enabled,
    )
    data.interview.highlighted = chosen


def _render_candidate(data: UiData, enabled: bool) -> None:
    """One interview is about one candidate (STATUS Q118): with several CVs the user picks."""
    if len(data.cvs) < 2:
        data.interview.candidate = None
        return
    aliases = {cv.cv_id: cv.alias for cv in data.cvs}
    data.interview.candidate = st.selectbox(
        texts.CANDIDATE_LABEL,
        list(aliases),
        index=None,
        placeholder=texts.PICK_ONE,
        format_func=lambda cv_id: plain(aliases[cv_id]),
        key=f"interview-candidate-{'-'.join(aliases)}",
        disabled=not enabled,
    )


def lacks_candidate(data: UiData) -> bool:
    """Whether the interview button must wait for a choice of the candidate."""
    return len(data.cvs) > 1 and data.interview.candidate is None


# --- the tabs ------------------------------------------------------------------------------------


def render(client: ApiClient, data: UiData, info: ReadyInfo, *, enabled: bool) -> None:
    """The interview tab (sheet and approval) and the outbox tab, under the chat."""
    sheet = open_sheet(data)
    if FEATURE not in info.features and sheet is None:
        return
    if _outbox_due(data) and not data.busy:
        load_outbox(client, data)
    st.divider()
    sheet_tab, outbox_tab = st.tabs([texts.INTERVIEW_TAB, texts.OUTBOX_TAB], key="interview-tabs")
    with sheet_tab:
        if sheet is None:
            st.text(texts.NO_SHEET)
        else:
            render_sheet(sheet, has_cv=bool(data.cvs))
        approval.render(data, enabled=enabled)
        _render_decision_note(data)
    with outbox_tab:
        _render_outbox(client, data, enabled)


def _outbox_due(data: UiData) -> bool:
    """The list is read when the page opens (T-58) and after a letter may have gone; a failed read
    is not repeated on every redraw: the button tries again."""
    never_read = data.outbox is None and data.outbox_problem is None
    return data.outbox_stale or never_read


def open_sheet(data: UiData) -> dict[str, Any] | None:
    """The sheet to draw: the one of the open approval, else the one of the finished run."""
    if data.approval is not None:
        return data.approval
    interview = dict_of(data.final).get("interview")
    return interview if isinstance(interview, dict) else None


def _render_decision_note(data: UiData) -> None:
    """What came of the last click on the letter, under the buttons that made it (T-58)."""
    note = data.decision_note
    if note is None:
        return
    if note.failed:
        st.error(plain(note.text))
    else:
        st.info(plain(note.text))


# --- the sheet -----------------------------------------------------------------------------------


def render_sheet(sheet: dict[str, Any], *, has_cv: bool) -> None:
    """What the run prepared. A question is about a required skill without evidence in the CV
    when there is a CV; without one the questions follow the skills of the occupation."""
    st.subheader(f"{texts.SHEET_HEADER}: {plain(text_of(sheet.get('alias')))}")
    day = text_of(sheet.get("day_confirmation"))
    if day:
        st.text(day)
    _render_slots(dicts_of(sheet.get("slots")))
    _render_questions(dicts_of(sheet.get("questions")), has_cv=has_cv)
    pending = int_of(sheet.get("pending_count"))
    if pending > 0:
        st.text(texts.pending_note(pending))
    sent = text_of(sheet.get("sent_at"))
    if sent:
        st.text(f"{texts.SENT_NOTE}: {format_moment(sent)}")
        st.caption(texts.SENT_WHERE)


def _render_slots(slots: list[dict[str, Any]]) -> None:
    if not slots:
        return
    with st.container(border=True):  # one box for the times, one for each question (T-58)
        st.caption(texts.OFFERED_SLOTS)
        for slot in slots[:MAX_SLOTS_SHOWN]:
            when = format_slot(text_of(slot.get("start")), text_of(slot.get("end")))
            who = ", ".join(strings_of(slot.get("participants")))
            st.text(f"{when} ({who})" if who else when)


def _render_questions(questions: list[dict[str, Any]], *, has_cv: bool) -> None:
    if not questions:
        st.text(texts.NO_QUESTIONS)
        return
    st.caption(texts.QUESTIONS_HEADER)
    for question in questions:
        source = texts.SOURCE_LABELS.get(text_of(question.get("source")), texts.UNKNOWN_SOURCE)
        with st.container(border=True):
            st.text(f"{text_of(question.get('skill_label'))} · {source}")
            st.text(text_of(question.get("question")))
            if has_cv:
                st.caption(texts.NOT_FOUND_IN_CV)


# --- the outbox ----------------------------------------------------------------------------------


def load_outbox(client: ApiClient, data: UiData) -> None:
    """Read the list of "sent" letters; a failure keeps the old list and says why."""
    data.outbox_stale = False
    try:
        entries = dicts_of(client.outbox().get("entries"))
    except ApiError as error:
        data.outbox_problem = error.message
        return
    data.outbox, data.outbox_problem = entries, None


def _render_outbox(client: ApiClient, data: UiData, enabled: bool) -> None:
    st.caption(texts.OUTBOX_NOTE)
    st.button(
        texts.OUTBOX_REFRESH,
        key="outbox-refresh",
        disabled=not enabled,
        on_click=load_outbox,
        args=(client, data),
    )
    if data.outbox_problem:
        st.error(plain(data.outbox_problem))
    if data.outbox is None:
        if not data.outbox_problem:
            st.text(texts.OUTBOX_NOT_LOADED)
        return
    if not data.outbox:
        st.text(texts.OUTBOX_EMPTY)
    for entry in data.outbox:
        st.text(_outbox_line(entry))


def _outbox_line(entry: dict[str, Any]) -> str:
    when = format_slot(text_of(entry.get("slot_start")), text_of(entry.get("slot_end")))
    sent = format_moment(text_of(entry.get("sent_at")))
    placeholder = text_of(entry.get("recipient_placeholder"))
    return f"{text_of(entry.get('subject'))} · {when} · {placeholder} · elküldve: {sent}"
