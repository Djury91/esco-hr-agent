"""The masked, numbered CV next to the rows of a candidate (DESIGN 11.3, 14.2).

The server makes the masked CV anew on every call, so the page fetches it once per CV and keeps
it in the table (`TableState.cv_texts`); a failed fetch is kept too, as its message, and is
asked again only when the user presses the button. Every line is drawn with `st.text`, so a CV
line that holds Markdown, HTML, a link or an instruction shows as plain characters. The lines
that the guard marked as an instruction and the lines the model could not process are marked in
the text, and the candidate is told about the first kind, for the person who decides.
"""

from collections.abc import Collection
from typing import Any

import streamlit as st

from esco_hr_agent.ui import texts
from esco_hr_agent.ui.client import ApiClient
from esco_hr_agent.ui.errors import ApiError
from esco_hr_agent.ui.payload import dicts_of, int_of, list_of, text_of
from esco_hr_agent.ui.safe_text import plain
from esco_hr_agent.ui.state import CvText, TableState, UiData

#: the height of the CV pane and of the rows beside it (T-57: two panes, each scrolling inside)
CV_HEIGHT = 560


def fetch(client: ApiClient, session_id: str | None, cv_id: str) -> CvText:
    """The masked CV from the API, or the message of the failure."""
    if session_id is None:
        return CvText(problem=texts.CV_UNAVAILABLE)
    try:
        body = client.get_masked_cv(session_id, cv_id)
    except ApiError as error:
        return CvText(problem=error.message)
    lines = {
        number: text_of(line.get("text"))
        for line in dicts_of(body.get("lines"))
        if (number := int_of(line.get("number"))) >= 1  # a line without a number is left out
    }
    suspect = frozenset(
        number for number in list_of(body.get("injection_lines")) if isinstance(number, int)
    )
    return CvText(lines, suspect)


def cv_text_of(client: ApiClient, data: UiData, table: TableState, cv_id: str) -> CvText:
    """The CV text of the table, fetched on first use and never again on a redraw."""
    found = table.cv_texts.get(cv_id)
    if found is None:
        found = fetch(client, data.session_id, cv_id)
        table.cv_texts[cv_id] = found
    return found


def numbered_text(cv: CvText, unread: Collection[int]) -> str:
    """The lines as one plain text; the suspect and the unprocessed ones carry a mark."""
    shown = []
    for number in sorted(cv.lines):
        marks = []
        if number in cv.injection_lines:
            marks.append(texts.CV_SUSPECT_MARK)
        if number in unread:
            marks.append(texts.CV_UNREAD_MARK)
        line = " ".join(cv.lines[number].split())
        shown.append(" ".join([f"{number:<3} {line}", *marks]))
    return "\n".join(shown)


def render(client: ApiClient, data: UiData, table: TableState, candidate: dict[str, Any]) -> None:
    """The CV pane of one candidate."""
    cv_id = text_of(candidate.get("cv_id"))
    cv = cv_text_of(client, data, table, cv_id)
    st.caption(texts.CV_HEADER)
    if cv.problem is not None:
        st.text(cv.problem)
        if st.button(texts.CV_RETRY, key=f"cv-retry-{table.serial}-{cv_id}"):
            del table.cv_texts[cv_id]
            st.rerun()
        return
    if cv.injection_lines:
        alias = plain(text_of(candidate.get("alias")))
        st.warning(texts.suspect_candidate(alias, sorted(cv.injection_lines)))
    unread = {
        number for number in list_of(candidate.get("unread_lines")) if isinstance(number, int)
    }
    with st.container(height=CV_HEIGHT):
        st.text(numbered_text(cv, unread))
