"""The result of `cv_skills`: a list per candidate, every skill a suggestion (T-36 AC-7).

The run reads the CVs and proposes ESCO skills; nothing is confirmed, so the page shows no decision
widget, no coverage and no comparison (DESIGN 11.3: those exist only after a confirmation). Each
suggested skill carries the word "javaslat" and the CV lines that evidence it. The lines come from
the masked CV (`GET .../masked`), asked once per CV; if it cannot be had, the line numbers stay.
Every name and every CV line is foreign text and goes through `st.text` or `plain`.

Each suggested skill is a framed box (its name emphasised, the mark, its lines), and the mentions
without an ESCO skill are one more box, so the list does not run together (T-58).
"""

from typing import Any

import streamlit as st

from esco_hr_agent.ui import cv_view, texts
from esco_hr_agent.ui.client import ApiClient
from esco_hr_agent.ui.payload import dict_of, dicts_of, int_of, list_of, text_of
from esco_hr_agent.ui.safe_text import plain
from esco_hr_agent.ui.state import CvText, UiData

INTENT = "cv_skills"
_LISTED = ("ok", "partial")


def shows_list(data: UiData) -> bool:
    """Whether the finished run is a `cv_skills` run that answered. The plan is read by its own
    call, which can fail; then the candidates tell it: only a run without an occupation fills
    `suggested` or `unmatched` (the API's `CandidateView`)."""
    final = dict_of(data.final)
    if not data.candidates or text_of(final.get("status")) != "done":
        return False
    if data.plan is not None:
        return text_of(dict_of(data.plan).get("intent")) == INTENT
    return any(
        list_of(candidate.get("suggested")) or list_of(candidate.get("unmatched"))
        for candidate in data.candidates
    )


def render(client: ApiClient, data: UiData) -> None:
    """The lists under the chat, or nothing when the last run was not a `cv_skills` run."""
    if not shows_list(data):
        return
    st.divider()
    st.subheader(texts.CV_SKILLS_HEADER)
    st.caption(texts.CV_SKILLS_NOTE)
    for candidate in data.candidates:
        _render_candidate(client, data, candidate)


def _cv_text(client: ApiClient, data: UiData, cv_id: str) -> CvText:
    """The masked CV of a candidate, asked once (a failed ask is kept too)."""
    if cv_id not in data.skill_texts:
        data.skill_texts[cv_id] = cv_view.fetch(client, data.session_id, cv_id)
    return data.skill_texts[cv_id]


def _render_candidate(client: ApiClient, data: UiData, candidate: dict[str, Any]) -> None:
    st.subheader(plain(text_of(candidate.get("alias"))))
    if text_of(candidate.get("status")) not in _LISTED:
        st.text(texts.CANDIDATE_BLOCKED)
        return
    suggested = dicts_of(candidate.get("suggested"))
    unmatched = dicts_of(candidate.get("unmatched"))
    if not suggested and not unmatched:
        st.text(texts.CV_SKILLS_NONE)
        return
    cv = _cv_text(client, data, text_of(candidate.get("cv_id")))
    for skill in suggested:
        with st.container(border=True):
            st.markdown(f"**{plain(text_of(skill.get('label')))}**")
            st.caption(texts.SUGGESTION_MARK)
            for number in list_of(skill.get("lines")):
                if isinstance(number, int):
                    st.text(_evidence(number, cv))
    if not unmatched:
        return
    with st.container(border=True):
        st.caption(texts.UNMATCHED_HEADER)
        for mention in unmatched:
            line, text = int_of(mention.get("line")), text_of(mention.get("text"))
            st.text(texts.evidence_line(line, text))


def _evidence(number: int, cv: CvText) -> str:
    text = cv.lines.get(number)
    return f"{number}. sor" if text is None else texts.evidence_line(number, text)
