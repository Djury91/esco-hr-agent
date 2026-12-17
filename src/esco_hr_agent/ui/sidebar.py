"""The sidebar: CVs, the demo samples, the model, the quick buttons (DESIGN 11.2; T-26 AC-3, AC-4,
AC-14).

The quick buttons send a fixed text with an `intent_hint`. `cv_match` and `interview_prep` work on
the occupation the session has chosen, so they stay disabled until there is one and say which one
they will use (STATUS Q113). Text the user types in the chat never carries a hint: with a hint the
plan is made without the model, and nobody would read a new occupation out of the message.
"""

from contextlib import suppress
from pathlib import Path

import streamlit as st

from esco_hr_agent.samples import (
    Sample,
    SampleError,
    default_samples_dir,
    load_samples,
    read_sample_text,
)
from esco_hr_agent.ui import interview, texts
from esco_hr_agent.ui.chat import ensure_session, handle_error, request_message
from esco_hr_agent.ui.client import ApiClient
from esco_hr_agent.ui.errors import ApiError
from esco_hr_agent.ui.payload import int_of, text_of
from esco_hr_agent.ui.safe_text import plain
from esco_hr_agent.ui.state import CvEntry, ReadyInfo, UiData, forget_session

DIGEST_SHOWN = 12


def render(client: ApiClient, data: UiData, info: ReadyInfo, *, enabled: bool) -> None:
    """All of the sidebar. `enabled` is false while a run is going or the service is not ready."""
    st.subheader(texts.SIDEBAR_CVS)
    _render_upload(client, data, enabled)
    _render_samples(client, data, enabled)
    _render_cv_list(data)
    interview.render_settings(client, data, info, enabled=enabled)
    st.subheader(texts.QUICK_HEADER)
    _render_quick(data, info, enabled)
    st.divider()
    st.text(f"{texts.MODEL_LINE}: {info.model_label} ({info.model_digest[:DIGEST_SHOWN]})")
    st.text(f"{texts.HW_LINE}: {info.hw_profile}")
    if st.button(texts.NEW_SESSION, key="new-session", disabled=not enabled):
        _new_session(client, data)
        st.rerun()


# --- CVs ----------------------------------------------------------------------------------------


def is_full(data: UiData) -> bool:
    """The session holds as many CVs as the API takes: adding is off, and says why (T-57)."""
    return len(data.cvs) >= texts.MAX_CVS


def add_cv(client: ApiClient, data: UiData, text: str, sample: str | None = None) -> None:
    """Upload one CV text: the answer goes into the list, a failure into `data.error`."""
    if not text.strip():
        data.error = texts.EMPTY_CV
        return
    try:
        uploaded = client.upload_cv(ensure_session(client, data), text)
    except ApiError as error:
        handle_error(data, error)
        return
    entry = CvEntry(
        text_of(uploaded.get("cv_id")),
        text_of(uploaded.get("alias")),
        int_of(uploaded.get("estimated_seconds")),
        sample,
    )
    data.cvs = [cv for cv in data.cvs if cv.cv_id != entry.cv_id] + [entry]
    data.error = None


def _render_upload(client: ApiClient, data: UiData, enabled: bool) -> None:
    enabled = enabled and not is_full(data)
    files = st.file_uploader(
        texts.UPLOAD_LABEL,
        type=["txt", "md"],
        accept_multiple_files=True,
        key=f"upload-{data.field_serial}",
        disabled=not enabled,
    )
    if files:
        for file in files:  # the name of a file can be a person's name: it is never used
            try:
                text = file.getvalue().decode("utf-8-sig")
            except UnicodeDecodeError:
                data.error = texts.NOT_UTF8
                continue
            add_cv(client, data, text)
        data.field_serial += 1  # an empty uploader: the same files are not sent again
        st.rerun()
    pasted = st.text_area(texts.PASTE_LABEL, key=f"paste-{data.field_serial}", disabled=not enabled)
    if st.button(texts.PASTE_BUTTON, key="paste-add", disabled=not enabled or not pasted.strip()):
        add_cv(client, data, pasted)
        data.field_serial += 1
        st.rerun()


def _render_samples(client: ApiClient, data: UiData, enabled: bool) -> None:
    enabled = enabled and not is_full(data)
    st.caption(texts.SAMPLES_HEADER)
    st.caption(texts.SAMPLES_NOTE)
    directory = default_samples_dir()
    try:
        samples = {sample.cv_id: sample for sample in load_samples(directory)}
    except SampleError:
        st.caption(texts.SAMPLES_UNAVAILABLE)
        return
    chosen = st.selectbox(
        texts.SAMPLE_LABEL,
        list(samples),
        format_func=lambda cv_id: samples[cv_id].title,
        key="sample",
        disabled=not enabled,
    )
    if chosen is not None:
        st.caption(plain(samples[chosen].note))
    if st.button(texts.SAMPLE_BUTTON, key="sample-add", disabled=not enabled or chosen is None):
        _add_sample(client, data, directory, samples[str(chosen)])
        st.rerun()


def _add_sample(client: ApiClient, data: UiData, directory: Path, sample: Sample) -> None:
    try:
        text = read_sample_text(directory, sample)
    except SampleError:
        data.error = texts.SAMPLES_UNAVAILABLE
        return
    add_cv(client, data, text, sample.title)


def _render_cv_list(data: UiData) -> None:
    if not data.cvs:
        return
    st.caption(texts.uploaded_header(len(data.cvs)))
    for cv in data.cvs:
        st.text(texts.cv_line(cv.alias, texts.estimate(cv.estimated_seconds), cv.sample))
    if any(cv.estimated_seconds <= 0 for cv in data.cvs):
        st.caption(texts.CACHED_NOTE)
    st.caption(texts.CVS_NOTE)
    if is_full(data):
        st.caption(texts.CVS_FULL)


def _new_session(client: ApiClient, data: UiData) -> None:
    """Leave the session: the server erases its CVs and answers at once."""
    if data.session_id is not None:
        with suppress(ApiError):  # it expires by itself; the user is not asked to wait for it
            client.delete_session(data.session_id)
    forget_session(data)
    data.messages = []
    data.error = None


# --- quick buttons ------------------------------------------------------------------------------


def _render_quick(data: UiData, info: ReadyInfo, enabled: bool) -> None:
    _render_job_form(data, info, enabled)
    occupation = data.occupation
    chosen = None if occupation is None else plain(occupation.label)
    for intent, label, message, needs_occupation in (
        ("cv_match", texts.QUICK_MATCH, texts.MATCH_MESSAGE, True),
        ("cv_skills", texts.QUICK_SKILLS, texts.SKILLS_MESSAGE, False),
        ("interview_prep", texts.QUICK_INTERVIEW, texts.INTERVIEW_MESSAGE, True),
    ):
        waits_for_candidate = intent == "interview_prep" and interview.lacks_candidate(data)
        problem = _problem(intent, info, needs_occupation and chosen is None, waits_for_candidate)
        names = chosen if needs_occupation and intent in info.features else None
        st.button(
            label if names is None else texts.for_occupation(label, names),
            key=f"quick-{intent}",
            help=problem or names,
            disabled=problem is not None or not enabled,
            on_click=request_message,
            args=(data, message),
            kwargs={"intent_hint": intent},
        )
        if problem is not None:
            st.caption(problem)


def _problem(
    intent: str, info: ReadyInfo, lacks_occupation: bool, lacks_candidate: bool = False
) -> str | None:
    """Why a quick button is disabled, in Hungarian, or `None`."""
    if intent not in info.features:
        return texts.FEATURE_UNAVAILABLE
    if lacks_occupation:
        return texts.NEEDS_OCCUPATION
    if lacks_candidate:
        return texts.CANDIDATE_NEEDED
    return None


def _render_job_form(data: UiData, info: ReadyInfo, enabled: bool) -> None:
    """ "Kit keresel?": the whole message is the question, so it cannot be a fixed text."""
    problem = _problem("job_profile", info, False)
    st.button(
        texts.QUICK_JOB,
        key="quick-job_profile",
        help=problem,
        disabled=problem is not None or not enabled,
        on_click=_open_job_form,
        args=(data,),
    )
    if problem is not None:
        st.caption(problem)
    if data.job_form_open and problem is None:
        description = st.text_area(
            texts.QUICK_JOB_FIELD, key=f"job-{data.field_serial}", disabled=not enabled
        )
        st.button(
            texts.QUICK_JOB_SEND,
            key="job-send",
            disabled=not enabled or not description.strip(),
            on_click=_send_job,
            args=(data,),
        )


def _open_job_form(data: UiData) -> None:
    data.job_form_open = True


def _send_job(data: UiData) -> None:
    """The text is read here and not bound at the draw: the box and the button can change in one
    round trip, and the latest text is the one the user sees."""
    description = st.session_state.get(f"job-{data.field_serial}")
    if not isinstance(description, str) or not description.strip():
        return
    data.job_form_open = False
    data.field_serial += 1
    request_message(data, description, intent_hint="job_profile")
