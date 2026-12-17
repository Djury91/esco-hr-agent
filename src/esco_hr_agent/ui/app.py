"""The page (DESIGN 11.2). `streamlit run src/esco_hr_agent/ui/app.py` starts it; the address of
the API comes from `API_URL`.

Streamlit runs this script from the top on every interaction. The script draws everything the
memory (`UiData`) describes, then, if a request is queued, reads its stream into placeholders that
were drawn first and ends with a rerun. The footer and the MOCK badge are drawn on every run,
whatever else happens.
"""

from collections.abc import MutableMapping
from typing import Any

import streamlit as st
from streamlit.delta_generator import DeltaGenerator

from esco_hr_agent.ui import (
    chat,
    confirmations,
    cv_skills,
    interview,
    occupation_choice,
    panels,
    sidebar,
    texts,
)
from esco_hr_agent.ui.client import ApiClient, default_base_url
from esco_hr_agent.ui.errors import ApiError
from esco_hr_agent.ui.safe_text import plain
from esco_hr_agent.ui.state import CLIENT_KEY, ReadyInfo, UiData, ui_data


@st.cache_resource
def _shared_client(base_url: str) -> ApiClient:
    return ApiClient(base_url)


def get_client(store: MutableMapping[Any, Any]) -> ApiClient:
    """The client of the page; a test puts its own into the session state."""
    injected = store.get(CLIENT_KEY)
    if isinstance(injected, ApiClient):
        return injected
    return _shared_client(default_base_url())


def load_ready(client: ApiClient, data: UiData) -> tuple[ReadyInfo | None, str | None]:
    """`/ready` as the page needs it, or the reason that it cannot be had. A ready answer is kept
    (the model and the profile do not change under a running server) until a call fails because of
    the service: then `/ready` is asked again, and a failure of that keeps the old answer."""
    kept = data.ready if data.ready is not None and data.ready.ready else None
    if kept is not None and not data.ready_stale:
        return kept, None
    try:
        data.ready = ReadyInfo.parse(client.ready())
    except ApiError as error:  # a page that worked keeps working; the next action says what failed
        return (kept, None) if kept is not None else (None, error.message)
    data.ready_stale = False
    return data.ready, None


def render_footer() -> None:
    st.divider()
    st.caption(texts.FOOTER_ESCO)
    st.caption(texts.FOOTER_AI)


def draw_panels(steps: DeltaGenerator, rag: DeltaGenerator, data: UiData) -> None:
    """(Re)draw the two live panels into their placeholders."""
    with steps.container():
        panels.render_steps(data.steps, data.plan, data.usage, running=data.busy)
    with rag.container():
        panels.render_rag(data.rag)


def main() -> None:
    st.set_page_config(page_title=texts.PAGE_TITLE, layout="wide")
    data = ui_data(st.session_state)
    if data.busy and data.pending is None:  # a run that died without freeing the page
        data.busy = False
    client = get_client(st.session_state)
    st.title(texts.PAGE_TITLE)
    info, problem = load_ready(client, data)
    if info is not None and info.mock:
        st.warning(texts.MOCK_BADGE)
    if info is None or problem is not None:
        st.error(plain(problem or texts.UNREACHABLE))
        st.button(texts.RETRY, key="retry")
        render_footer()
        return
    if not info.ready:
        st.warning(plain(" ".join([texts.NOT_READY, *info.reasons])))
    usable = info.ready and not data.busy
    with st.sidebar:
        sidebar.render(client, data, info, enabled=usable)
    chat_column, panel_column = st.columns([3, 2])
    with panel_column:  # boxes of a fixed height: a redraw does not change the height of the page
        steps_slot = st.container(height=panels.STEPS_PANEL_HEIGHT).empty()
        rag_slot = st.container(height=panels.RAG_PANEL_HEIGHT).empty()
    with chat_column:
        chat.render_history(data)
        # under the conversation, where the "working" note and the question of a reselect come
        occupation_choice.render_revise(data)
        working = st.empty()
        occupation_choice.render_choice(data)
    st.chat_input(
        texts.CHAT_PLACEHOLDER,
        key="chat-text",
        on_submit=_submit_typed,
        args=(data,),
        disabled=not usable,
    )
    confirmations.render(client, data, enabled=usable)
    cv_skills.render(client, data)
    interview.render(client, data, info, enabled=usable)
    render_footer()
    draw_panels(steps_slot, rag_slot, data)
    if data.pending is not None:
        with working.container(), st.spinner(texts.WORKING):
            redraw = chat.run_pending(client, data, lambda: draw_panels(steps_slot, rag_slot, data))
        if redraw:
            st.rerun()


def _submit_typed(data: UiData) -> None:
    """The typed text goes without a hint: the plan reads the occupation out of it."""
    chat.request_message(data, str(st.session_state.get("chat-text") or ""))


if __name__ == "__main__":
    main()
