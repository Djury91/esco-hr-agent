"""T-26 AC-1, AC-13: the HTTP client and the reader of the event stream.

`httpx.MockTransport` is the API. The stream tests feed the reader chunks cut in the worst places:
one byte at a time, inside a multi-byte character, between a `\\r` and its `\\n`.
"""

import logging
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from esco_hr_agent.ui import client as client_module
from esco_hr_agent.ui.client import BUSY_PAUSE_S, BUSY_RETRIES, ApiClient, default_base_url
from esco_hr_agent.ui.errors import NOT_PAUSED_DETAIL, ApiError
from esco_hr_agent.ui.sse import read_events
from ui.ui_rig import (
    BASE,
    SESSION,
    THREAD,
    BreakingStream,
    ChunkStream,
    FakeApi,
    detail,
    encode,
    final_event,
    node_start,
    standard_run,
)

PING = b": ping\n\n"


def chunks_of(data: bytes, size: int) -> list[bytes]:
    return [data[i : i + size] for i in range(0, len(data), size)]


# --- AC-1: every method -------------------------------------------------------------------------


def test_ac1_create_session_posts_and_returns_the_id() -> None:
    api = FakeApi()

    assert api.client().create_session() == SESSION
    assert [(r.method, r.path) for r in api.requests] == [("POST", "/v1/sessions")]


def test_ac1_upload_cv_sends_the_text_as_plain_text_and_nothing_else() -> None:
    api = FakeApi()
    text = "Árvíztűrő tükörfúrógép\nEgy sor"

    answer = api.client().upload_cv(SESSION, text)

    (sent,) = api.requests
    assert (sent.method, sent.path) == ("POST", f"/v1/sessions/{SESSION}/cvs")
    assert sent.headers["content-type"] == "text/plain; charset=utf-8"
    assert sent.text == text
    assert answer["alias"] == "Jelölt A"


def test_ac1_stream_message_posts_the_payload_and_reads_the_events() -> None:
    api = FakeApi()
    api.messages.append(standard_run("Szia"))

    events = list(api.client().stream_message(SESSION, {"message": "szakács", "x": "ő"}))

    (sent,) = api.requests
    assert (sent.method, sent.path) == ("POST", f"/v1/sessions/{SESSION}/messages")
    assert sent.json == {"message": "szakács", "x": "ő"}
    assert sent.headers["accept"] == "text/event-stream"
    assert [event["event"] for event in events][-1] == "final"
    assert events[0] == {"event": "node_start", "data": node_start("guard_input")[1]}
    assert events[-1]["data"]["answer"]["text"] == "Szia"


def test_ac1_resume_posts_the_value_to_the_run() -> None:
    api = FakeApi()
    value = {"clarify": {"choice": "http://x/1"}}

    events = list(api.client().resume(THREAD, value))

    (sent,) = api.requests
    assert (sent.method, sent.path) == ("POST", f"/v1/runs/{THREAD}/resume")
    assert sent.json == value
    assert events[-1]["event"] == "final"


def test_ac1_get_run_gets_the_record_of_the_thread() -> None:
    api = FakeApi()
    api.plans.append({"intent": "job_profile"})

    run = api.client().get_run(THREAD)

    assert run["plan"] == {"intent": "job_profile"}
    assert [(r.method, r.path) for r in api.requests] == [("GET", f"/v1/runs/{THREAD}")]


def test_ac1_ready_returns_the_body_whether_ready_or_not() -> None:
    api = FakeApi()
    assert api.client().ready()["ready"] is True

    api.ready_status = 503
    api.ready = {"ready": False, "reasons": ["Még ellenőrzöm: a katalógus."], "mock": True}
    assert api.client().ready()["reasons"] == ["Még ellenőrzöm: a katalógus."]


def test_ac1_session_and_occupation_reads() -> None:
    api = FakeApi(occupation_uri="http://x/occ")
    client = api.client()

    assert client.get_session(SESSION)["occupation_uri"] == "http://x/occ"
    assert client.get_occupation("http://x/occ&y")["label"] == "szakács"
    client.delete_session(SESSION)

    assert [(r.method, r.path) for r in api.requests] == [
        ("GET", f"/v1/sessions/{SESSION}"),
        ("GET", "/v1/esco/occupation"),
        ("DELETE", f"/v1/sessions/{SESSION}"),
    ]


def test_the_base_url_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_URL", "http://elsewhere:9000")
    assert default_base_url() == "http://elsewhere:9000"
    monkeypatch.delenv("API_URL")
    # the API listens on 127.0.0.1 only; "localhost" tries ::1 first, which on Windows costs about
    # two seconds on every new connection before it falls back
    assert default_base_url() == "http://127.0.0.1:8000"


# --- the reader of the stream -------------------------------------------------------------------

RUN = [node_start("plan"), final_event("Árvíztűrő tükörfúrógép ő ű")]


@pytest.mark.parametrize("size", [1, 2, 3, 5, 7, 64, 10_000])
def test_ac1_the_events_are_the_same_however_the_chunks_are_cut(size: int) -> None:
    whole = list(read_events([encode(RUN)]))

    assert list(read_events(chunks_of(encode(RUN), size))) == whole
    assert [event["event"] for event in whole] == ["node_start", "final"]


def test_a_multi_byte_character_split_between_two_chunks_is_not_lost() -> None:
    data = encode([final_event("ő")])
    cut = data.index("ő".encode()) + 1  # between the two bytes of the letter

    (event,) = read_events([data[:cut], data[cut:]])

    assert event["data"]["answer"]["text"] == "ő"


def test_ping_comments_are_not_events_and_do_not_break_an_event() -> None:
    data = PING + encode([node_start("plan")]) + PING + PING + encode([final_event()])

    names = [event["event"] for event in read_events(chunks_of(data, 4))]

    assert names == ["node_start", "final"]


def test_a_comment_line_inside_an_event_is_skipped() -> None:
    data = b'event: final\n: a note\ndata: {"a": 1}\n\n'

    assert list(read_events([data])) == [{"event": "final", "data": {"a": 1}}]


def test_crlf_and_a_cr_at_the_end_of_a_chunk_are_one_line_break() -> None:
    data = b'event: final\r\ndata: {"a": 1}\r\n\r\n'

    assert list(read_events([data])) == list(read_events([data[:-3], data[-3:-2], data[-2:]]))
    assert list(read_events([b'event: x\rdata: {"a": 2}\r\r'])) == [
        {"event": "x", "data": {"a": 2}}
    ]


def test_several_data_lines_are_one_json_text() -> None:
    data = b'event: final\ndata: {"a":\ndata: 1}\n\n'

    assert list(read_events([data])) == [{"event": "final", "data": {"a": 1}}]


def test_a_block_without_data_is_not_an_event() -> None:
    assert list(read_events([b"event: final\n\n", b"retry: 5\n\n"])) == []


def test_an_event_that_was_cut_before_its_last_empty_line_is_dropped() -> None:
    data = encode([node_start("plan")]) + b'event: final\ndata: {"a": 1}\n'

    assert [event["event"] for event in read_events([data])] == ["node_start"]


@pytest.mark.parametrize(
    "data",
    [
        b"event: final\ndata: {broken\n\n",
        b"event: final\ndata: [1, 2]\n\n",
        b"event: final\ndata: \n\n",
        b"event: final\ndata: \xff\xfe\n\n",
        b"event: final\ndata: \xc5\n",  # a character cut off at the end of the stream
    ],
)
def test_a_broken_event_is_an_api_error_with_a_hungarian_message(data: bytes) -> None:
    with pytest.raises(ApiError) as caught:
        list(read_events([data]))

    assert caught.value.kind == "protocol"
    assert "nem tudtam értelmezni" in caught.value.message


# --- AC-13 and the errors -----------------------------------------------------------------------


def failing(error: Exception) -> ApiClient:
    def raise_it(request: httpx.Request) -> httpx.Response:
        raise error

    return ApiClient(BASE, transport=httpx.MockTransport(raise_it), sleep=lambda s: None)


def every_call(client: ApiClient) -> list[Callable[[], Any]]:
    return [
        client.ready,
        client.create_session,
        lambda: client.get_session(SESSION),
        lambda: client.upload_cv(SESSION, "szöveg"),
        lambda: client.get_run(THREAD),
        lambda: client.get_occupation("http://x"),
        lambda: list(client.stream_message(SESSION, {"message": "a"})),
        lambda: list(client.resume(THREAD, {"clarify": {"choice": "none"}})),
    ]


def test_ac13_an_unreachable_api_is_a_hungarian_message_on_every_call() -> None:
    url_with_ids = f"All connection attempts failed: {BASE}/v1/sessions/{SESSION}/messages"
    client = failing(httpx.ConnectError(url_with_ids))

    for call in every_call(client):
        with pytest.raises(ApiError) as caught:
            call()
        assert caught.value.kind == "unreachable"
        assert "nem érhető el" in caught.value.message
        assert SESSION not in caught.value.message + str(caught.value)
        assert caught.value.__cause__ is None and caught.value.__suppress_context__


def test_a_slow_api_is_a_timeout_message() -> None:
    client = failing(httpx.ReadTimeout(f"timed out {BASE}/v1/runs/{THREAD}"))

    with pytest.raises(ApiError) as caught:
        client.get_run(THREAD)

    assert caught.value.kind == "timeout"
    assert THREAD not in caught.value.message


def test_a_wrong_api_url_is_unreachable_not_a_traceback() -> None:
    client = ApiClient("not a url")

    with pytest.raises(ApiError) as caught:
        client.ready()

    assert caught.value.kind == "unreachable"


@pytest.mark.parametrize(
    ("status", "body", "kind", "text"),
    [
        (404, "Ismeretlen vagy lejárt munkamenet.", "not_found", "nem található"),
        (409, "Ebben a munkamenetben már fut egy kérés.", "busy", "Még fut az előző kérés."),
        (413, "A kérés törzse legfeljebb 1 MB lehet.", "too_large", "legfeljebb 1 MB"),
        (
            415,
            "Csak text/plain vagy application/json tartalom fogadható.",
            "unsupported",
            "text/plain",
        ),
        (422, "A CV szövege üres.", "invalid", "A CV szövege üres."),
        (422, [{"loc": ["reselect"], "type": "no_earlier_choice"}], "invalid", "korábbi választás"),
        (422, [{"loc": ["message"], "type": "string_type"}], "invalid", "nem fogadta el"),
        (500, "Belső hiba történt. Kérlek próbáld újra később.", "server", "belső hibát"),
        (502, None, "server", "belső hibát"),
        (
            503,
            "A szolgáltatás még nem kész. Még ellenőrzöm: az index.",
            "unavailable",
            "még nem kész",
        ),
        (400, None, "invalid", "nem fogadta el"),
    ],
)
def test_every_refusal_is_a_clear_hungarian_message(
    status: int, body: Any, kind: str, text: str
) -> None:
    api = FakeApi()
    api.messages.extend([detail(status, body)] * (BUSY_RETRIES + 1))

    with pytest.raises(ApiError) as caught:
        list(api.client().stream_message(SESSION, {"message": "a"}))

    assert (caught.value.kind, caught.value.status) == (kind, status)
    assert text in caught.value.message
    assert SESSION not in caught.value.message


def test_a_detail_that_is_not_a_short_sentence_is_not_shown() -> None:
    api = FakeApi()
    api.messages.append(detail(413, "x" * 5000))

    with pytest.raises(ApiError) as caught:
        list(api.client().stream_message(SESSION, {"message": "a"}))

    assert caught.value.message == "A kérés túl nagy: legfeljebb 1 MB lehet."


def test_a_refusal_without_json_is_still_a_clear_message() -> None:
    api = FakeApi()
    api.messages.append(httpx.Response(502, content=b"<html>bad gateway</html>"))

    with pytest.raises(ApiError) as caught:
        list(api.client().stream_message(SESSION, {"message": "a"}))

    assert caught.value.kind == "server"


def test_a_plain_call_with_an_error_status_raises_too() -> None:
    api = FakeApi()
    api.upload = lambda request: detail(422, "A CV szövege nem UTF-8 kódolású.")

    with pytest.raises(ApiError) as caught:
        api.client().upload_cv(SESSION, "x")

    assert caught.value.message == "A CV szövege nem UTF-8 kódolású."


def test_an_answer_that_is_not_an_object_is_a_protocol_error() -> None:
    api = FakeApi(ready=httpx.Response(200, json=["not", "an", "object"]))

    with pytest.raises(ApiError) as caught:
        api.client().ready()

    assert caught.value.kind == "protocol"


# --- 409: a short, bounded wait -----------------------------------------------------------------


def test_a_busy_session_is_asked_again_after_a_short_pause() -> None:
    api = FakeApi()
    busy = detail(409, "Ebben a munkamenetben már fut egy kérés.")
    api.messages.extend([busy, busy, standard_run("Végül")])

    events = list(api.client().stream_message(SESSION, {"message": "a"}))

    assert events[-1]["data"]["answer"]["text"] == "Végül"
    assert len(api.sent("POST", "/messages")) == 3
    assert api.sleeps == [BUSY_PAUSE_S, BUSY_PAUSE_S]


def test_a_session_that_stays_busy_gives_up_after_two_seconds() -> None:
    api = FakeApi()
    api.messages.extend([detail(409, "Ebben a munkamenetben már fut egy kérés.")] * 30)

    with pytest.raises(ApiError) as caught:
        list(api.client().stream_message(SESSION, {"message": "a"}))

    assert caught.value.kind == "busy"
    assert caught.value.message == "Még fut az előző kérés."
    assert len(api.sent("POST", "/messages")) == BUSY_RETRIES + 1
    assert sum(api.sleeps) <= 2.0


def test_a_run_that_waits_for_no_answer_is_not_retried() -> None:
    api = FakeApi()
    api.resumes.extend([detail(409, NOT_PAUSED_DETAIL)] * 3)

    with pytest.raises(ApiError) as caught:
        list(api.client().resume(THREAD, {"clarify": {"choice": "none"}}))

    assert caught.value.kind == "not_paused"
    assert api.sleeps == []
    assert len(api.sent("POST", "/resume")) == 1


# --- a stream that breaks -----------------------------------------------------------------------


def test_a_connection_that_drops_in_the_middle_is_a_message_not_a_traceback() -> None:
    api = FakeApi()
    broken = httpx.ReadError(f"peer closed {BASE}/v1/sessions/{SESSION}/messages")
    api.messages.append(
        httpx.Response(200, stream=BreakingStream(encode([node_start("plan")]), broken))
    )
    seen: list[str] = []

    with pytest.raises(ApiError) as caught:
        for event in api.client().stream_message(SESSION, {"message": "a"}):
            seen.append(event["event"])

    assert seen == ["node_start"]
    assert caught.value.kind == "stream_broken"
    assert "megszakadt" in caught.value.message
    assert SESSION not in caught.value.message


def test_a_quiet_stream_is_a_timeout() -> None:
    api = FakeApi()
    api.messages.append(
        httpx.Response(200, stream=BreakingStream(b"", httpx.ReadTimeout(f"quiet {SESSION}")))
    )

    with pytest.raises(ApiError) as caught:
        list(api.client().stream_message(SESSION, {"message": "a"}))

    assert caught.value.kind == "timeout"


class Closing(ChunkStream):
    closed = False

    def close(self) -> None:
        Closing.closed = True


def test_closing_the_generator_closes_the_connection() -> None:
    api = FakeApi()
    stream = Closing([encode([node_start("plan")]), encode([final_event()])])
    api.messages.append(httpx.Response(200, stream=stream))
    events = api.client().stream_message(SESSION, {"message": "a"})

    next(events)
    events.close()

    assert Closing.closed


def test_the_stream_is_sent_when_the_first_event_is_asked_for() -> None:
    api = FakeApi()
    events = api.client().stream_message(SESSION, {"message": "a"})

    assert api.requests == []
    next(events)
    assert len(api.requests) == 1
    events.close()


def test_the_url_of_a_request_is_never_logged_by_the_http_library() -> None:
    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING
    assert logging.getLogger("httpcore").getEffectiveLevel() >= logging.WARNING
    assert client_module.BUSY_RETRIES * client_module.BUSY_PAUSE_S <= 2.0
