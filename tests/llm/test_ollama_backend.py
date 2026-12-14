"""`OllamaBackend` on `httpx.MockTransport` (T-07, AC-1 and AC-3 to AC-8): no model, no network."""

import asyncio
import dataclasses
import json
import logging
import ssl
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from pydantic import BaseModel, ConfigDict
from support.llm import make_request

from esco_hr_agent.config import Settings
from esco_hr_agent.graph.checkpoint import checkpoint_serializer
from esco_hr_agent.llm import ollama
from esco_hr_agent.llm.base import (
    ChatTurn,
    LlmCallRecord,
    LlmContextOverflow,
    LlmRequest,
    LlmUnavailable,
    RawChat,
    ServerError,
)
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.llm.factory import create_llm
from esco_hr_agent.llm.mock import MockBackend
from esco_hr_agent.llm.ollama import OllamaBackend
from esco_hr_agent.llm.schema import ollama_schema

MARKER = "SECRET-MARKER-7731"
ANSWER = '{"ok": true}'
OTHER_DIGEST = "a" * 64


class Shape(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool


def settings(**changes: Any) -> Settings:
    return Settings(llm_backend="ollama", app_mode="normal", **changes)


def reply_body(content: str = ANSWER, **changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": "gemma3:4b-it-q4_K_M",
        "message": {"role": "assistant", "content": content},
        "done": True,
        "done_reason": "stop",
        "total_duration": 9_000_000_000,
        "load_duration": 3_000_000,
        "prompt_eval_count": 50,
        "prompt_eval_duration": 1_400_000_000,
        "eval_count": 7,
        "eval_duration": 800_000_000,
    }
    return {**body, **changes}


def ok(**changes: Any) -> httpx.Response:
    return httpx.Response(200, json=reply_body(**changes))


Step = httpx.Response | Exception


class Server:
    """A fake Ollama: it records every request and answers from `steps`, then with `ok()`.

    A request whose user message is in `hold` waits for that event before it answers.
    """

    def __init__(self, *steps: Step, delay_s: float = 0) -> None:
        self._steps = list(steps)
        self._delay_s = delay_s
        self.requests: list[httpx.Request] = []
        self.hold: dict[str, asyncio.Event] = {}
        self.active = 0
        self.max_active = 0
        self.tags: Step = httpx.Response(
            200,
            json={
                "models": [{"name": settings().llm_model, "digest": settings().llm_digest}],
            },
        )

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    @property
    def chats(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path == "/api/chat"]

    def users(self) -> list[str]:
        return [json.loads(r.content)["messages"][1]["content"] for r in self.chats]

    async def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/api/tags":
            return _result(self.tags)
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            user = json.loads(request.content)["messages"][1]["content"]
            if user in self.hold:
                await self.hold[user].wait()
            await asyncio.sleep(self._delay_s)
            return _result(self._steps.pop(0) if self._steps else ok())
        finally:
            self.active -= 1


def _result(step: Step) -> httpx.Response:
    if isinstance(step, Exception):
        raise step
    return step


def backend(server: Server, **changes: Any) -> OllamaBackend:
    return OllamaBackend(settings(**changes), transport=server.transport)


def request_of(user: str = "user text", **changes: Any) -> LlmRequest:
    return make_request(user=user, **changes)


async def until(condition: Callable[[], bool]) -> None:
    for _ in range(500):
        if condition():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("the condition did not become true")


def fast_timeout(monkeypatch: pytest.MonkeyPatch, seconds: float) -> None:
    monkeypatch.setattr(ollama, "call_timeout_s", lambda *args, **kwargs: seconds)


async def failure_of(call: Awaitable[object]) -> LlmUnavailable:
    with pytest.raises(LlmUnavailable) as caught:
        await call
    return caught.value


# --- AC-1: the request ---------------------------------------------------------------------------


async def test_the_request_goes_to_api_chat_with_the_fixed_options() -> None:
    server = Server()
    schema = ollama_schema(Shape)

    await backend(server).chat(request_of(num_predict=120), schema)

    [sent] = server.chats
    assert sent.method == "POST"
    assert str(sent.url) == "http://127.0.0.1:11434/api/chat"
    body = json.loads(sent.content)
    assert body == {
        "model": "gemma3:4b-it-q4_K_M",
        "messages": [
            {"role": "system", "content": "system text"},
            {"role": "user", "content": "user text"},
        ],
        "stream": False,
        "keep_alive": -1,
        "format": schema,
        "options": {
            "temperature": 0,
            "seed": 42,
            "num_ctx": 4096,
            "num_thread": 4,
            "num_predict": 120,
        },
    }


async def test_a_text_call_sends_no_format() -> None:
    server = Server()

    await backend(server).chat(request_of(), None)

    assert "format" not in json.loads(server.chats[0].content)


async def test_the_repair_turns_are_sent_as_messages() -> None:
    server = Server()
    request = dataclasses.replace(
        request_of(), history=(ChatTurn("assistant", "bad"), ChatTurn("user", "fix"))
    )

    await backend(server).chat(request, None)

    roles = [m["role"] for m in json.loads(server.chats[0].content)["messages"]]
    assert roles == ["system", "user", "assistant", "user"]


async def test_use_mmap_is_sent_only_when_it_is_set() -> None:
    unset, off = Server(), Server()

    await backend(unset).chat(request_of(), None)
    await backend(off, use_mmap=False).chat(request_of(), None)

    assert "use_mmap" not in json.loads(unset.chats[0].content)["options"]
    assert json.loads(off.chats[0].content)["options"]["use_mmap"] is False


async def test_the_options_follow_the_settings() -> None:
    server = Server()

    await backend(server, seed=7, num_ctx=2048, num_thread=2).chat(request_of(), None)

    options = json.loads(server.chats[0].content)["options"]
    assert (options["seed"], options["num_ctx"], options["num_thread"]) == (7, 2048, 2)


async def test_think_is_never_sent() -> None:
    server = Server()

    await backend(server).chat(request_of(), None)

    assert "think" not in json.loads(server.chats[0].content)


# --- AC-3: the context window --------------------------------------------------------------------


async def test_a_prompt_that_does_not_fit_is_not_sent() -> None:
    server = Server()
    request = request_of(user="x" * 12_000, num_predict=640)

    with pytest.raises(LlmContextOverflow):
        await backend(server).chat(request, None)

    assert server.requests == []


async def test_the_fit_is_checked_with_the_estimate_and_the_output_budget() -> None:
    server = Server()
    exact = OllamaBackend(
        settings(num_ctx=1000), transport=server.transport, estimator=lambda chars: 900
    )

    await exact.chat(request_of(num_predict=100), None)
    with pytest.raises(LlmContextOverflow):
        await exact.chat(request_of(num_predict=101), None)

    assert len(server.chats) == 1


async def test_the_overflow_message_has_no_prompt_text() -> None:
    server = Server()
    request = request_of(user=MARKER * 2000, num_predict=640)

    with pytest.raises(LlmContextOverflow) as caught:
        await backend(server).chat(request, None)

    assert MARKER not in str(caught.value)


# --- AC-4: the queue and the time limit ----------------------------------------------------------


async def test_three_parallel_calls_run_one_after_another() -> None:
    server = Server(delay_s=0.05)
    llm = backend(server)

    results = await asyncio.gather(*(llm.chat(request_of(f"call-{i}"), None) for i in range(3)))

    assert server.max_active == 1
    assert server.users() == ["call-0", "call-1", "call-2"]
    queue = [r.queue_ms for r in results]
    assert queue[0] < 30
    assert queue[1] >= 40
    assert queue[2] >= 90


async def test_a_second_slot_lets_two_calls_run_together() -> None:
    server = Server(delay_s=0.05)
    llm = backend(server, ollama_num_parallel=2)

    await asyncio.gather(*(llm.chat(request_of(f"call-{i}"), None) for i in range(3)))

    assert server.max_active == 2


async def test_the_time_to_open_the_client_is_not_waiting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llm = backend(Server())
    open_client = llm._http

    def slow() -> httpx.AsyncClient:
        time.sleep(0.3)
        return open_client()

    monkeypatch.setattr(llm, "_http", slow)

    raw = await llm.chat(request_of(), None)

    assert raw.queue_ms < 150


async def test_the_certificates_are_read_once_and_not_for_every_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reading them takes 0.4 s and blocks the event loop (measured on the real server)."""
    reads: list[None] = []
    read = ssl.create_default_context

    def counted(*args: Any, **kwargs: Any) -> ssl.SSLContext:
        reads.append(None)
        return read(*args, **kwargs)

    monkeypatch.setattr(ssl, "create_default_context", counted)
    async with one_answer_server() as (url, seen):
        llm = OllamaBackend(settings(ollama_url=url))
        for _ in range(3):
            await llm.chat(request_of(), None)

    assert len(seen) == 3
    assert len(reads) == 1


async def test_a_host_that_does_not_connect_fails_soon() -> None:
    server = Server()

    await backend(server).chat(request_of(num_predict=640), None)

    (sent,) = server.chats
    assert sent.extensions["timeout"] == {"connect": 10, "read": None, "write": None, "pool": None}


async def test_the_time_limit_starts_when_the_request_is_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fast_timeout(monkeypatch, 0.3)
    server = Server(delay_s=0.2)
    llm = backend(server)

    results = await asyncio.gather(*(llm.chat(request_of(f"call-{i}"), None) for i in range(3)))

    assert results[2].queue_ms >= 380
    assert all(r.content == ANSWER for r in results)


async def test_a_call_that_is_too_slow_fails_with_the_time_spent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fast_timeout(monkeypatch, 0.1)
    server = Server(delay_s=5)

    error = await failure_of(backend(server).chat(request_of(), None))

    assert len(server.chats) == 1
    assert error.elapsed_ms >= 90
    assert error.server_errors == ()


async def test_the_limit_is_taken_from_the_estimate_and_the_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[Any, ...]] = []

    def record(*args: Any) -> int:
        seen.append(args)
        return 30

    monkeypatch.setattr(ollama, "call_timeout_s", record)
    llm = OllamaBackend(
        settings(prefill_tokens_per_s=20, decode_tokens_per_s=5),
        transport=Server().transport,
        estimator=lambda chars: 123,
    )

    await llm.chat(request_of(num_predict=77), None)

    assert seen == [(123, 77, 20, 5)]


async def test_a_waiting_call_that_is_cancelled_gives_its_place_to_the_next() -> None:
    server = Server()
    server.hold["first"] = asyncio.Event()
    llm = backend(server)
    first = asyncio.create_task(llm.chat(request_of("first"), None))
    await until(lambda: len(server.chats) == 1)
    second = asyncio.create_task(llm.chat(request_of("second"), None))
    third = asyncio.create_task(llm.chat(request_of("third"), None))
    await asyncio.sleep(0.02)

    second.cancel()
    server.hold["first"].set()

    await first
    await asyncio.wait_for(third, timeout=2)
    assert server.users() == ["first", "third"]
    assert second.cancelled()


async def test_a_running_call_that_is_cancelled_gives_its_place_to_the_next() -> None:
    server = Server()
    server.hold["first"] = asyncio.Event()
    llm = backend(server)
    first = asyncio.create_task(llm.chat(request_of("first"), None))
    await until(lambda: len(server.chats) == 1)
    second = asyncio.create_task(llm.chat(request_of("second"), None))
    await asyncio.sleep(0.02)

    first.cancel()

    result = await asyncio.wait_for(second, timeout=2)
    assert result.content == ANSWER
    assert first.cancelled()


@pytest.mark.parametrize("ticks", range(6))
async def test_a_cancel_at_any_moment_of_a_hand_over_loses_no_place(ticks: int) -> None:
    server = Server()
    server.hold["first"] = asyncio.Event()
    llm = backend(server)
    first = asyncio.create_task(llm.chat(request_of("first"), None))
    await until(lambda: len(server.chats) == 1)
    second = asyncio.create_task(llm.chat(request_of("second"), None))
    third = asyncio.create_task(llm.chat(request_of("third"), None))
    await asyncio.sleep(0.02)

    server.hold["first"].set()
    for _ in range(ticks):
        await asyncio.sleep(0)
    second.cancel()

    await asyncio.wait_for(asyncio.gather(first, third), timeout=2)
    assert "third" in server.users()
    await asyncio.gather(second, return_exceptions=True)


async def test_the_queue_works_across_event_loops() -> None:
    server = Server(delay_s=0.05)
    llm = backend(server)

    def run(number: int) -> RawChat:
        return asyncio.run(llm.chat(request_of(f"call-{number}"), None))

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(run, range(4)))

    assert all(r.content == ANSWER for r in results)
    assert server.max_active == 1


async def test_the_backend_can_be_used_in_one_loop_after_another() -> None:
    llm = backend(Server())

    first = await asyncio.to_thread(lambda: asyncio.run(llm.chat(request_of(), None)))
    second = await llm.chat(request_of(), None)

    assert first.content == second.content == ANSWER


# --- AC-5: retry on 5xx --------------------------------------------------------------------------


async def test_a_500_is_retried_once_with_the_same_request() -> None:
    server = Server(httpx.Response(500, text=MARKER), ok())

    raw = await backend(server).chat(request_of(), None)

    assert raw.content == ANSWER
    assert len(server.chats) == 2
    assert server.chats[0].content == server.chats[1].content
    [error] = raw.server_errors
    assert error.code == 500
    assert error.lost_ms >= 0
    assert MARKER not in error.message


async def test_two_server_errors_end_in_unavailable_without_a_third_try() -> None:
    server = Server(httpx.Response(500, text=MARKER), httpx.Response(503, text=MARKER), ok())

    error = await failure_of(backend(server).chat(request_of(), None))

    assert len(server.chats) == 2
    assert [e.code for e in error.server_errors] == [500, 503]
    assert MARKER not in repr(error.server_errors)
    assert MARKER not in error.reason


async def test_the_retry_gets_a_new_time_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    fast_timeout(monkeypatch, 0.3)
    server = Server(httpx.Response(500), ok(), delay_s=0.2)

    raw = await backend(server).chat(request_of(), None)

    assert raw.content == ANSWER
    # The timer of Windows may wake up to 16 ms early. Both attempts together took longer than one
    # limit (300 ms): that is what the test is about.
    assert raw.server_errors[0].lost_ms >= 160
    assert raw.duration_ms >= 320


async def test_a_retry_does_not_wait_in_the_queue_again() -> None:
    server = Server(httpx.Response(500), ok(), delay_s=0.02)
    llm = backend(server)

    first, second = await asyncio.gather(
        llm.chat(request_of("first"), None), llm.chat(request_of("second"), None)
    )

    assert server.users() == ["first", "first", "second"]
    assert first.queue_ms < 20
    assert second.queue_ms >= 40


async def test_the_client_keeps_the_server_errors_in_the_record_and_does_not_repair() -> None:
    server = Server(httpx.Response(500), httpx.Response(500))
    client = LLMClient(backend(server))

    with pytest.raises(LlmUnavailable) as caught:
        await client.generate_structured(request_of(), Shape)

    [record] = caught.value.calls
    assert record.outcome == "unavailable"
    assert [e.code for e in record.server_errors] == [500, 500]
    assert len(server.chats) == 2


# --- AC-6: no retry on anything else -------------------------------------------------------------


@pytest.mark.parametrize(
    "step",
    [
        httpx.ReadTimeout("slow"),
        httpx.ConnectTimeout("slow"),
        httpx.ConnectError("refused"),
        httpx.ReadError("cut"),
        httpx.Response(404, text=MARKER),
        httpx.Response(400, text=MARKER),
        httpx.Response(429, text=MARKER),
    ],
    ids=lambda step: type(step).__name__ if isinstance(step, Exception) else str(step.status_code),
)
async def test_other_failures_are_unavailable_after_one_try(step: Step) -> None:
    server = Server(step, ok())

    error = await failure_of(backend(server).chat(request_of(MARKER), None))

    assert len(server.chats) == 1
    assert error.server_errors == ()
    assert MARKER not in error.reason
    assert MARKER not in repr(error)
    assert error.reason


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text=f"not json {MARKER}"),
        httpx.Response(200, json=[reply_body()]),
        httpx.Response(200, json={"done": True}),
        httpx.Response(200, json=reply_body(done=False)),
        httpx.Response(200, json=reply_body(message={"role": "assistant", "content": 5})),
        httpx.Response(200, json=reply_body(done_reason=3)),
        httpx.Response(200, json=reply_body(eval_count="7")),
        httpx.Response(200, json=reply_body(eval_count=True)),
        httpx.Response(200, json=reply_body(eval_count=-1)),
        httpx.Response(200, json={"error": MARKER}),
    ],
)
async def test_a_200_that_is_not_a_whole_answer_is_unavailable(response: httpx.Response) -> None:
    server = Server(response, ok())

    error = await failure_of(backend(server).chat(request_of(), None))

    assert len(server.chats) == 1
    assert MARKER not in error.reason


async def test_a_failure_leaves_nothing_in_the_log(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    server = Server(httpx.Response(500, text=MARKER), httpx.Response(500, text=MARKER))

    await failure_of(backend(server).chat(request_of(MARKER), None))
    await backend(Server()).chat(request_of(MARKER), None)

    assert MARKER not in caplog.text


@pytest.mark.parametrize(
    "step", [httpx.ConnectError(MARKER), httpx.ReadTimeout(MARKER)], ids=["connect", "timeout"]
)
async def test_the_exception_does_not_chain_the_http_error(step: httpx.RequestError) -> None:
    """An httpx error holds its request, and the request holds the prompt."""
    error = await failure_of(backend(Server(step)).chat(request_of(), None))

    assert error.__cause__ is None
    assert error.__suppress_context__
    assert MARKER not in str(error)


async def test_an_error_status_is_never_an_answer() -> None:
    """Even if the body looks like a whole answer; the reason names the status."""
    server = Server(httpx.Response(404, json=reply_body()))

    error = await failure_of(backend(server).chat(request_of(), None))

    assert "404" in error.reason
    assert len(server.chats) == 1


# --- privacy: no proxy, no redirect --------------------------------------------------------------


@asynccontextmanager
async def one_answer_server() -> AsyncIterator[tuple[str, list[bytes]]]:
    """A real local socket that answers every request; gives its URL and the heads it got."""
    seen: list[bytes] = []
    body = json.dumps(reply_body()).encode()

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        seen.append(await reader.readuntil(b"\r\n\r\n"))
        head = f"HTTP/1.1 200 OK\r\ncontent-length: {len(body)}\r\nconnection: close\r\n\r\n"
        writer.write(head.encode() + body)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}", seen
    finally:
        server.close()


async def test_the_environment_proxy_is_not_used(monkeypatch: pytest.MonkeyPatch) -> None:
    """A real socket: with a mock transport httpx ignores the proxy variables anyway."""
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    async with one_answer_server() as (url, seen):
        raw = await OllamaBackend(settings(ollama_url=url)).chat(request_of(), None)

    assert raw.content == ANSWER
    assert seen[0].startswith(b"POST /api/chat HTTP/1.1")


async def test_a_redirect_is_not_followed() -> None:
    redirect = httpx.Response(307, headers={"location": "http://elsewhere.invalid/api/chat"})
    server = Server(redirect, ok())

    await failure_of(backend(server).chat(request_of(), None))

    assert [str(r.url) for r in server.requests] == ["http://127.0.0.1:11434/api/chat"]


# --- AC-7: the counters --------------------------------------------------------------------------


async def test_the_counters_of_ollama_are_in_the_answer() -> None:
    server = Server()

    raw = await backend(server).chat(request_of(), None)

    assert raw.prompt_tokens == 50
    assert raw.output_tokens == 7
    assert raw.prompt_eval_duration == 1_400_000_000
    assert raw.eval_duration == 800_000_000
    assert raw.load_duration == 3_000_000
    assert raw.done_reason == "stop"
    assert raw.server_errors == ()


async def test_missing_counters_are_zero() -> None:
    body = reply_body()
    for name in ("prompt_eval_count", "prompt_eval_duration", "load_duration"):
        del body[name]
    server = Server(httpx.Response(200, json=body))

    raw = await backend(server).chat(request_of(), None)

    assert (raw.prompt_tokens, raw.prompt_eval_duration, raw.load_duration) == (0, 0, 0)


async def test_the_record_of_the_client_has_the_counters_and_round_trips() -> None:
    client = LLMClient(backend(Server()))

    result = await client.generate_structured(request_of(), Shape)

    [record] = result.calls
    assert record.prompt_tokens == 50
    assert record.output_tokens == 7
    assert record.prompt_eval_duration == 1_400_000_000
    assert record.eval_duration == 800_000_000
    assert record.load_duration == 3_000_000
    serde = checkpoint_serializer()
    assert serde.loads_typed(serde.dumps_typed(record)) == record


def test_a_record_without_the_new_counters_still_loads() -> None:
    record = LlmCallRecord(
        prompt_name="plan.v1",
        prompt_tokens=1,
        output_tokens=1,
        queue_ms=0,
        duration_ms=0,
        repaired=False,
        server_errors=(ServerError(500, "x", 1),),
        cache_hit=False,
        model="m",
        digest="d",
    )

    assert (record.prompt_eval_duration, record.eval_duration, record.load_duration) == (0, 0, 0)


async def test_the_duration_covers_both_tries() -> None:
    server = Server(httpx.Response(500), ok(), delay_s=0.05)

    raw = await backend(server).chat(request_of(), None)

    assert raw.duration_ms >= 90


# --- AC-8: warm-up and the digest ----------------------------------------------------------------


async def test_the_backend_is_not_ready_before_the_warm_up() -> None:
    llm = backend(Server())

    assert not llm.is_ready()
    reason = llm.not_ready_reason()
    assert reason is not None
    assert "bemeleg" in reason


async def test_the_backend_is_ready_after_a_good_warm_up() -> None:
    server = Server()
    llm = backend(server)

    await llm.warm_up()

    assert llm.is_ready()
    assert llm.not_ready_reason() is None
    assert [r.url.path for r in server.requests] == ["/api/tags", "/api/chat"]
    assert json.loads(server.chats[0].content)["options"]["num_predict"] <= 16


async def test_a_different_digest_keeps_the_backend_not_ready_and_names_both() -> None:
    server = Server()
    server.tags = httpx.Response(
        200, json={"models": [{"name": settings().llm_model, "digest": OTHER_DIGEST}]}
    )
    llm = backend(server)

    await llm.warm_up()

    assert not llm.is_ready()
    reason = llm.not_ready_reason()
    assert reason is not None
    assert settings().llm_model in reason
    assert settings().llm_digest in reason
    assert OTHER_DIGEST in reason
    assert server.chats == []


async def test_the_digest_is_the_one_of_the_configured_model() -> None:
    server = Server()
    server.tags = httpx.Response(
        200,
        json={
            "models": [
                {"name": "other:1b", "digest": OTHER_DIGEST},
                {"name": settings().llm_model, "digest": settings().llm_digest},
            ]
        },
    )
    llm = backend(server)

    await llm.warm_up()

    assert llm.not_ready_reason() is None


async def test_a_missing_model_keeps_the_backend_not_ready() -> None:
    server = Server()
    server.tags = httpx.Response(200, json={"models": [{"name": "other:1b", "digest": "b" * 64}]})
    llm = backend(server)

    await llm.warm_up()

    reason = llm.not_ready_reason()
    assert not llm.is_ready()
    assert reason is not None
    assert settings().llm_model in reason


@pytest.mark.parametrize(
    "tags",
    [
        httpx.ConnectError("refused"),
        httpx.Response(500, text=MARKER),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"models": "x"}),
        httpx.Response(200, json={"models": [{"name": settings().llm_model}]}),
    ],
    ids=["connect", "500", "not-json", "bad-models", "no-digest"],
)
async def test_an_unreadable_model_list_keeps_the_backend_not_ready(tags: Step) -> None:
    server = Server()
    server.tags = tags
    llm = backend(server)

    await llm.warm_up()

    reason = llm.not_ready_reason()
    assert not llm.is_ready()
    assert reason
    assert MARKER not in reason
    assert server.chats == []


async def test_a_failed_warm_up_call_keeps_the_backend_not_ready() -> None:
    server = Server(httpx.Response(500, text=MARKER), httpx.Response(500, text=MARKER))
    llm = backend(server)

    await llm.warm_up()

    reason = llm.not_ready_reason()
    assert not llm.is_ready()
    assert reason
    assert MARKER not in reason


async def test_the_warm_up_has_time_to_load_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """The first call reads 3.3 GB from the disk: the limit of a short call is not for it."""
    fast_timeout(monkeypatch, 0.05)
    server = Server(delay_s=0.3)
    llm = backend(server)

    await llm.warm_up()

    assert llm.not_ready_reason() is None
    assert ollama.WARM_UP_TIMEOUT_S == 120


async def test_a_warm_up_that_hangs_ends(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ollama, "WARM_UP_TIMEOUT_S", 0.1)
    llm = backend(Server(delay_s=5))

    await llm.warm_up()

    assert not llm.is_ready()


async def test_a_later_good_warm_up_clears_the_reason() -> None:
    server = Server(httpx.Response(500), httpx.Response(500))
    llm = backend(server)
    await llm.warm_up()

    await llm.warm_up()

    assert llm.is_ready()
    assert llm.not_ready_reason() is None


def test_the_backend_names_the_model_and_the_digest_of_the_settings() -> None:
    llm = backend(Server())

    assert llm.model == settings().llm_model
    assert llm.digest == settings().llm_digest


# --- the factory ---------------------------------------------------------------------------------


def test_the_factory_gives_the_ollama_backend_and_never_the_mock() -> None:
    llm = create_llm(settings())

    assert isinstance(llm, OllamaBackend)
    assert not isinstance(llm, MockBackend)
