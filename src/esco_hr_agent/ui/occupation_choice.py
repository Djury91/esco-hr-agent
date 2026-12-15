"""The question of the occupation (`interrupt`) and "módosítom" (DESIGN 4.3, 11.2; T-26 AC-7..9).

The payload of the question is finished data: the question, up to five options with their name,
ISCO code, first sentence and ESCO link, and `allow_none`. The UI adds nothing and ranks nothing:
no option is pre-selected, and "Folytatás" stays disabled until the user picks one. Every piece of
text is foreign (it comes from the catalogue or the model) and goes through `plain`; the one link
is built from the `esco_link` field and only if it is an address on the ESCO portal.
"""

from dataclasses import dataclass
from typing import Any

import streamlit as st

from esco_hr_agent.ui import texts
from esco_hr_agent.ui.chat import request_reselect, request_resume
from esco_hr_agent.ui.payload import dicts_of, text_of
from esco_hr_agent.ui.safe_text import esco_url, plain
from esco_hr_agent.ui.state import UiData

NONE_CHOICE = "none"


@dataclass(frozen=True)
class Option:
    uri: str
    label: str
    lang: str
    isco_code: str
    summary: str
    link: str | None


def parse_options(question: dict[str, Any]) -> list[Option]:
    """The options in the order of the payload; one without a URI or a name is skipped."""
    options = []
    for raw in dicts_of(question.get("options")):
        uri, label = text_of(raw.get("uri")), text_of(raw.get("label"))
        if uri and label:
            options.append(
                Option(
                    uri,
                    label,
                    text_of(raw.get("lang")),
                    text_of(raw.get("isco_code")),
                    text_of(raw.get("summary")),
                    esco_url(raw.get("esco_link")),
                )
            )
    return options


def option_label(option: Option) -> str:
    """The text of one radio option: name, ISCO code, and a note when the name is English."""
    parts = [plain(option.label)]
    if option.isco_code:
        parts.append(f"{texts.ISCO}: {plain(option.isco_code)}")
    if option.lang == "en":
        parts.append(plain(texts.ENGLISH_NAME))
    return " · ".join(parts)


def option_caption(option: Option) -> str:
    """The first sentence of the description and the link to the ESCO page."""
    caption = plain(option.summary)
    if option.link is not None:
        caption = f"{caption} [{texts.OPEN_ESCO}]({option.link})".strip()
    return caption


def render_choice(data: UiData) -> None:
    """The open question as a radio; nothing is drawn when no question is open."""
    question = data.question
    if question is None:
        return
    options = parse_options(question)
    allow_none = question.get("allow_none") is True
    if not options and not allow_none:
        return
    st.subheader(texts.CHOICE_HEADER)
    st.markdown(plain(text_of(question.get("question"))))
    values = [option.uri for option in options] + ([NONE_CHOICE] if allow_none else [])
    labels = {option.uri: option_label(option) for option in options}
    labels[NONE_CHOICE] = texts.CHOICE_NONE
    captions = [option_caption(option) for option in options] + ([""] if allow_none else [])
    choice = st.radio(
        texts.CHOICE_LABEL,
        values,
        index=None,
        format_func=labels.__getitem__,
        captions=captions,
        key=f"choice-{data.question_serial}",
        disabled=data.busy,
    )
    names = {option.uri: option.label for option in options} | {NONE_CHOICE: texts.CHOICE_NONE}
    shown = "" if choice is None else names[choice]
    st.button(
        texts.CHOICE_CONTINUE,
        key=f"continue-{data.question_serial}",
        disabled=choice is None or data.busy,
        on_click=request_resume,
        args=(data, choice or "", shown),
    )


def render_revise(data: UiData) -> None:
    """The chosen occupation with the "módosítom" button next to it."""
    if data.occupation is None:
        return
    name = plain(data.occupation.label)
    if data.occupation.lang == "en":
        name = f"{name} ({plain(texts.ENGLISH_NAME)})"
    st.markdown(f"**{texts.SELECTED_OCCUPATION}:** {name}")
    st.button(
        texts.REVISE,
        key="revise",
        disabled=data.busy or data.occupation_message is None,
        on_click=request_reselect,
        args=(data,),
    )
