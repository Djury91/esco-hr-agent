"""T-26: the logic under the page, without Streamlit: the memory, the queue and the run.

`AppTest` proves what the browser would show; these tests prove the rules that no page can show:
the page is freed on every way out (also for the control exceptions of Streamlit, which are not
`Exception`s), a stream is closed at once and not when the garbage collector gets to it, and a
click that arrives while a request is queued is dropped.
"""

from collections.abc import Generator
from typing import Any

import pytest

from esco_hr_agent.ui.chat import (
    consume,
    handle_error,
    request_message,
    request_reselect,
    request_resume,
    run_pending,
)
from esco_hr_agent.ui.errors import ApiError
from esco_hr_agent.ui.sse import SseEvent
from esco_hr_agent.ui.state import Occupation, UiData
from ui.ui_rig import (
    SESSION,
    THREAD,
    FakeApi,
    detail,
    interrupt_event,
    memory,
    open_app,
    plan_view,
    standard_run,
)


class Stop(BaseException):
    """What `st.rerun()` and a stopped script raise: not an `Exception`."""


def queued(message: str = "szakács") -> UiData:
    data = UiData()
    request_message(data, message)
    return data


def event(name: str, **data: Any) -> SseEvent:
    return {"event": name, "data": {"thread_id": THREAD, **data}}


# --- the queue ----------------------------------------------------------------------------------


def test_a_request_marks_the_page_busy_and_shows_the_user_line() -> None:
    data = queued("szakács")

    assert data.busy and data.pending is not None
    assert data.pending.body == {"message": "szakács"}
    assert [(m.role, m.text) for m in data.messages] == [("user", "szakács")]


def test_a_second_request_while_one_is_queued_is_dropped() -> None:
    data = queued("egy")

    request_message(data, "kettő")
    request_resume(data, "none", "none")

    assert data.pending is not None and data.pending.body == {"message": "egy"}
    assert len(data.messages) == 1


@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_a_blank_message_is_not_a_request(text: str) -> None:
    data = UiData()

    request_message(data, text)

    assert (data.busy, data.pending, data.messages) == (False, None, [])


def test_a_resume_needs_an_open_question() -> None:
    data = UiData()

    request_resume(data, "none", "none")

    assert data.pending is None


def test_the_body_has_a_hint_and_reselect_only_when_asked() -> None:
    data = UiData()
    request_message(data, "a", shown="A", intent_hint="cv_match", reselect=True)

    assert data.pending is not None
    assert data.pending.body == {"message": "a", "intent_hint": "cv_match", "reselect": True}
    assert data.messages[0].text == "A"


def test_a_reselect_without_a_message_that_gave_the_occupation_is_not_a_request() -> None:
    data = UiData(occupation=Occupation("u", "szakács", "hu"))

    request_reselect(data)

    assert data.pending is None


def test_a_reselect_without_a_known_plan_has_no_hint_and_an_unknown_intent_is_dropped() -> None:
    data = UiData(occupation_message="szakácsot keresek")
    request_reselect(data)
    assert data.pending is not None
    assert data.pending.body == {"message": "szakácsot keresek", "reselect": True}

    other = UiData(occupation_message="x", plan=plan_view("out_of_scope"))
    request_reselect(other)
    assert other.pending is not None and "intent_hint" not in other.pending.body


# --- the run frees the page ---------------------------------------------------------------------


def test_the_page_is_free_after_a_run_that_ends_well() -> None:
    api = FakeApi()
    data = queued()

    assert run_pending(api.client(), data, lambda: None) is True

    assert (data.busy, data.pending, data.error) == (False, None, None)
    assert data.session_id == SESSION and data.thread_id == THREAD


def test_the_page_is_free_after_an_api_error() -> None:
    api = FakeApi()
    api.messages.append(detail(500, "Belső hiba történt."))
    data = queued()

    run_pending(api.client(), data, lambda: None)

    assert (data.busy, data.pending) == (False, None)
    assert data.error is not None and "belső hibát" in data.error


def test_the_page_is_free_after_a_bug() -> None:
    api = FakeApi()
    data = queued()

    def explode() -> None:
        raise RuntimeError(f"bug with {SESSION}")

    run_pending(api.client(), data, explode)

    assert (data.busy, data.pending) == (False, None)
    assert data.error == "Váratlan hiba történt a felületen. Próbáld újra."
    assert SESSION not in (data.error or "")


def test_a_click_that_cut_the_stream_does_not_send_a_second_request() -> None:
    """A second click during a run makes Streamlit stop the script that reads the stream. The
    callback of that click runs before the next draw: it must find the page busy and drop the
    click, and the user is told that the first run was cut."""
    api = FakeApi()
    data = queued()

    def stop() -> None:
        raise Stop

    with pytest.raises(Stop):
        run_pending(api.client(), data, stop)

    assert data.pending is None
    assert data.busy is True
    assert data.error == (
        "A futás megszakadt, mert közben újra kattintottál. A választ nem láttam; "
        "ha kell, kérd újra."
    )
    request_message(data, "még egyszer")
    request_resume(data, "first", "az első")
    assert data.pending is None
    assert [m.text for m in data.messages] == ["szakács"]


def test_the_next_draw_frees_the_page_after_a_cut_stream() -> None:
    api = FakeApi()
    api.messages.append(standard_run())
    app = open_app(api)
    memory(app).busy = True

    app.run()

    assert memory(app).busy is False
    assert not app.chat_input[0].disabled


def test_without_a_queued_request_there_is_nothing_to_do_and_nothing_to_redraw() -> None:
    data = UiData(busy=True)

    assert run_pending(FakeApi().client(), data, lambda: None) is False
    assert data.busy is False


def test_the_panels_are_redrawn_after_every_event_and_once_more_at_the_end() -> None:
    api = FakeApi()
    api.messages.append(standard_run())
    data = queued()
    draws: list[int] = []

    run_pending(api.client(), data, lambda: draws.append(len(data.steps.steps)))

    assert len(draws) == 7 + 1
    assert draws[0] == 1 and draws[-1] == 3


def test_a_stale_busy_flag_without_a_request_frees_itself_on_the_next_run() -> None:
    api = FakeApi()
    app = open_app(api)
    memory(app).busy = True

    app.run()

    assert not app.chat_input[0].disabled
    assert memory(app).busy is False


# --- the stream is closed at once ---------------------------------------------------------------


class Source:
    """A stream the test holds a reference to, so that only an explicit close can close it."""

    def __init__(self, events: list[SseEvent]) -> None:
        self.closed = False
        self.generator = self._run(events)

    def _run(self, events: list[SseEvent]) -> Generator[SseEvent, None, None]:
        try:
            yield from events
        finally:
            self.closed = True


def test_the_stream_is_closed_when_the_last_event_has_come() -> None:
    source = Source([event("node_start", node="plan"), event("final", answer={"text": "x"})])

    consume(source.generator, FakeApi().client(), UiData(), lambda: None)

    assert source.closed


def test_the_stream_is_closed_when_an_event_breaks_the_run() -> None:
    source = Source([event("node_start", node="plan"), event("final", answer={"text": "x"})])

    def explode() -> None:
        raise RuntimeError("draw failed")

    with pytest.raises(RuntimeError):
        consume(source.generator, FakeApi().client(), UiData(), explode)

    assert source.closed


def test_events_after_the_final_one_are_not_read() -> None:
    source = Source(
        [event("final", answer={"text": "kész"}), event("final", answer={"text": "még"})]
    )
    data = UiData()

    consume(source.generator, FakeApi().client(), data, lambda: None)

    assert [m.text for m in data.messages] == ["kész"]


def test_a_stream_without_a_closing_event_is_an_error_message() -> None:
    data = UiData()

    consume(
        Source([event("node_start", node="plan")]).generator, FakeApi().client(), data, lambda: None
    )

    assert data.error is not None and "lezárás nélkül" in data.error


def test_an_interrupt_of_an_unknown_kind_does_not_hang_the_run_in_silence() -> None:
    data = UiData()
    unknown = event("interrupt", type="approval", payload={"type": "approval"})

    consume(Source([unknown]).generator, FakeApi().client(), data, lambda: None)

    assert data.question is None
    assert data.error is not None and "Váratlan hiba" in data.error


def test_the_question_arrives_with_its_payload_and_a_new_serial() -> None:
    data = UiData()
    _, interrupt = interrupt_event()

    consume(
        Source([event("interrupt", **interrupt)]).generator, FakeApi().client(), data, lambda: None
    )

    assert data.question is not None and len(data.question["options"]) == 5
    assert data.question_serial == 1


def test_the_plan_is_loaded_at_the_end_when_the_run_never_asked() -> None:
    api = FakeApi()
    api.plans.append(plan_view("cv_match"))
    data = UiData(thread_id=THREAD)

    consume(
        Source([event("final", answer={"text": "x"})]).generator, api.client(), data, lambda: None
    )

    assert data.plan is not None and data.plan["intent"] == "cv_match"


def test_the_plan_is_not_asked_for_more_than_a_few_times() -> None:
    api = FakeApi()
    events = [event("node_end", node="plan")] + [event("node_start", node="x")] * 30
    data = UiData(thread_id=THREAD)

    consume(Source(events).generator, api.client(), data, lambda: None)

    assert len(api.sent("GET", f"/v1/runs/{THREAD}")) <= 6 + 1


# --- the errors ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "question_kept", "session_kept"),
    [
        ("invalid", True, True),
        ("server", True, True),
        ("unreachable", True, True),
        ("not_paused", False, True),
        ("not_found", False, False),
    ],
)
def test_what_an_error_does_to_the_memory(
    kind: Any, question_kept: bool, session_kept: bool
) -> None:
    data = UiData(session_id="s", question={"options": []}, occupation=Occupation("u", "x", "hu"))

    handle_error(data, ApiError(kind, "Üzenet."))

    assert (data.question is not None) is question_kept
    assert (data.session_id is not None) is session_kept
    assert (data.occupation is not None) is session_kept
    assert data.error is not None


def test_an_expired_session_keeps_the_conversation_and_drops_the_rest() -> None:
    data = UiData(session_id="s")
    request_message(data, "szakács")
    data.pending = None
    data.busy = False

    handle_error(data, ApiError("not_found", "x"))

    assert [m.text for m in data.messages] == ["szakács"]
    assert "újat nyitottam" in (data.error or "")
