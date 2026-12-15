"""T-26 (Streamlit traps): the two-step submit, every way a run can end, and the secret ids.

A click must not start the stream in the same script run, and the page must be free again whatever
happens: a refusal, a cut connection, a broken event, a bug. `live_tree` is the page in the
middle of the stream: that is where the widgets must be disabled.
"""

import logging
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from ui.ui_rig import (
    SESSION,
    THREAD,
    BreakingStream,
    Event,
    FakeApi,
    detail,
    encode,
    final_event,
    live_tree,
    memory,
    node_start,
    open_app,
    page_text,
    sidebar_button,
    standard_run,
    stream_response,
)

BUSY = "Ebben a munkamenetben már fut egy kérés."


def values(elements: Any) -> list[str]:
    return [element.value for element in elements]


def say(app: AppTest, text: str) -> AppTest:
    app.chat_input[0].set_value(text).run()
    assert not app.exception
    return app


def assert_free(app: AppTest) -> None:
    """The page takes input again."""
    data = memory(app)
    assert (data.busy, data.pending) == (False, None)
    assert not app.chat_input[0].disabled
    assert not sidebar_button(app, "Új munkamenet").disabled


# --- the two steps ------------------------------------------------------------------------------


def test_the_stream_is_read_with_every_widget_disabled() -> None:
    api = FakeApi()
    api.plans.append(None)
    states: list[tuple[list[bool], bool]] = []

    def watch(chunk: int) -> None:
        tree = live_tree()
        states.append(([b.disabled for b in tree.button], tree.chat_input[0].disabled))

    api.between = watch
    app = open_app(api)
    say(app, "szakács")

    assert len(states) == 7
    for buttons, chat_disabled in states:
        assert buttons and all(buttons)
        assert chat_disabled
    assert_free(app)


def test_a_click_only_queues_the_request_and_the_next_run_sends_it() -> None:
    api = FakeApi()
    app = open_app(api)
    seen: list[int] = []
    api.between = lambda chunk: seen.append(len(api.sent("POST", "/messages")))

    say(app, "szakács")

    assert seen and set(seen) == {1}
    assert len(api.sent("POST", "/messages")) == 1


def test_a_second_click_during_the_stream_is_not_a_second_request() -> None:
    api = FakeApi()
    app = open_app(api)
    data = memory(app)

    def impatient(chunk: int) -> None:
        # the user cannot click a disabled button, but a stale click may still arrive
        from esco_hr_agent.ui.chat import request_message

        request_message(data, "türelmetlen")

    api.between = impatient
    say(app, "egy")

    assert [r.json["message"] for r in api.sent("POST", "/messages")] == ["egy"]


# --- every way out frees the page ---------------------------------------------------------------


def boom(request: httpx.Request) -> httpx.Response:
    raise RuntimeError(f"a bug with {request.url}")


def refused(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError(f"refused {request.url}")


def cut(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        stream=BreakingStream(encode([node_start("plan")]), httpx.ReadError(f"cut {request.url}")),
    )


def raw(*chunks: bytes) -> Callable[[httpx.Request], httpx.Response]:
    return lambda request: stream_response(list(chunks))


def slow(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout(f"slow {request.url}")


#: what the API does with the message, as the queue of answers (the last one is repeated by none)
ENDS: list[tuple[str, list[Any], str]] = [
    ("unreachable", [refused], "Az API nem érhető el"),
    ("timeout", [slow], "nem válaszolt időben"),
    ("not found", [detail(404, "Ismeretlen vagy lejárt munkamenet.")], "újat nyitottam"),
    ("busy", [detail(409, BUSY)] * 20, "Még fut az előző kérés"),
    ("too large", [detail(413, "A kérés törzse legfeljebb 1 MB lehet.")], "legfeljebb 1 MB"),
    ("unsupported", [detail(415, "Csak text/plain.")], "text\\/plain"),
    ("invalid", [detail(422, [{"loc": ["message"], "type": "string_type"}])], "nem fogadta el"),
    ("server", [detail(500, "Belső hiba történt.")], "belső hibát"),
    ("unavailable", [detail(503, "A szolgáltatás még nem kész.")], "még nem kész"),
    ("no final event", [[node_start("plan")]], "lezárás nélkül"),
    ("broken json", [raw(b"event: final\ndata: {broken\n\n")], "nem tudtam értelmezni"),
    ("not an object", [raw(b"event: final\ndata: [1]\n\n")], "nem tudtam értelmezni"),
    ("bad bytes", [raw(b"event: final\ndata: \xff\xfe\n\n")], "nem tudtam értelmezni"),
    ("cut connection", [cut], "megszakadt"),
    ("a bug", [boom], "Váratlan hiba"),
    ("empty stream", [raw()], "lezárás nélkül"),
    ("only pings", [raw(b": ping\n\n", b": ping\n\n")], "lezárás nélkül"),
]


@pytest.mark.parametrize(("name", "queue", "text"), ENDS, ids=[e[0] for e in ENDS])
def test_every_failed_run_is_a_hungarian_message_and_the_page_is_free(
    name: str, queue: list[Any], text: str
) -> None:
    api = FakeApi()
    api.messages.extend(queue)
    app = open_app(api)

    say(app, "szakács")

    assert any(text in error for error in values(app.error)), (name, values(app.error))
    assert_free(app)
    assert SESSION not in page_text(app) and THREAD not in page_text(app)
    for banned in ("Traceback", "RuntimeError", "httpx"):
        assert banned not in page_text(app)


def test_after_a_failed_run_the_next_message_works() -> None:
    api = FakeApi()
    api.messages.extend([detail(500, "Belső hiba történt."), standard_run("Most már megy.")])
    app = open_app(api)

    say(app, "egy")
    assert any("belső hibát" in error for error in values(app.error))
    say(app, "kettő")

    assert not app.error
    assert values(app.chat_message[-1].markdown) == ["Most már megy\\."]


def test_a_busy_session_is_retried_before_the_message_is_shown() -> None:
    api = FakeApi()
    api.messages.extend([detail(409, BUSY), detail(409, BUSY), standard_run("Végül.")])
    app = open_app(api)

    say(app, "szakács")

    assert not app.error
    assert len(api.sent("POST", "/messages")) == 3
    assert len(api.sleeps) == 2


def test_an_expired_session_opens_a_new_one_and_asks_to_upload_the_cvs_again() -> None:
    api = FakeApi()
    app = open_app(api)
    app.sidebar.text_area[0].set_value("egy cv").run()
    sidebar_button(app, "Beillesztett").click().run()
    api.messages.append(detail(404, "Ismeretlen vagy lejárt munkamenet."))

    say(app, "szakács")

    assert any("újra fel kell tölteni" in error for error in values(app.error))
    assert memory(app).session_id is None and memory(app).cvs == []
    assert not [t for t in values(app.sidebar.text) if t.startswith("Jelölt")]
    say(app, "újra")
    assert len(api.sent("POST", "/v1/sessions")) == 2
    assert not app.error


def test_a_text_that_is_not_an_object_in_an_event_does_not_crash_the_run() -> None:
    api = FakeApi()
    odd: list[Event] = [
        ("node_start", {"thread_id": THREAD, "node": 7, "parent": 3}),
        ("node_end", {"thread_id": THREAD, "node": None, "llm_calls": "x"}),
        ("rag", {"thread_id": THREAD, "attempts": "x", "query": 5}),
        ("candidate", {"thread_id": THREAD, "candidate": []}),
        ("final", {"thread_id": THREAD, "answer": "not a dict", "errors": "x", "status": 5}),
    ]
    api.messages.append(odd)
    app = open_app(api)

    say(app, "szakács")

    assert not app.exception
    assert_free(app)


# --- the stream itself --------------------------------------------------------------------------


def test_pings_between_the_events_are_ignored() -> None:
    api = FakeApi()
    events = standard_run("Ping után.")
    chunks = [b": ping\n\n" + encode([event]) + b": ping\n\n" for event in events]
    api.messages.append(raw(*chunks)(httpx.Request("POST", "http://x")))
    app = open_app(api)

    say(app, "szakács")

    assert not app.error
    assert values(app.chat_message[1].markdown) == ["Ping után\\."]


def test_a_character_cut_in_half_between_two_chunks_arrives_whole() -> None:
    api = FakeApi()
    data = encode([final_event("Árvíztűrő tükörfúrógép")])
    cut_at = data.index("ű".encode()) + 1
    api.messages.append(stream_response([data[:cut_at], data[cut_at:]]))
    app = open_app(api)

    say(app, "szakács")

    assert values(app.chat_message[1].markdown) == ["Árvíztűrő tükörfúrógép"]


def test_the_stream_is_closed_when_the_run_ends_early() -> None:
    api = FakeApi()
    closed: list[bool] = []

    class Tracking(BreakingStream):
        def close(self) -> None:
            closed.append(True)

    api.messages.append(
        httpx.Response(
            200,
            stream=Tracking(
                encode([final_event("kész"), node_start("plan")]), RuntimeError("never")
            ),
        )
    )
    app = open_app(api)

    say(app, "szakács")

    assert closed == [True]


# --- secrets ------------------------------------------------------------------------------------


def test_the_ids_are_not_on_the_page_in_the_url_or_in_a_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    api = FakeApi()
    api.messages.extend([standard_run(), [node_start("plan"), final_event("x")], boom])
    app = open_app(api)

    say(app, "egy")
    say(app, "kettő")
    say(app, "három")

    assert SESSION not in page_text(app) and THREAD not in page_text(app)
    assert "SECRET" not in caplog.text
    assert "SECRET" not in repr(app.query_params)
    assert memory(app).session_id == SESSION


def test_the_ids_are_not_in_any_message_of_an_error() -> None:
    api = FakeApi()
    api.messages.append(refused)
    app = open_app(api)

    say(app, "szakács")

    assert "SECRET" not in " ".join(values(app.error))
