"""The protocol types and the scriptable mock backend (T-03, AC-1, AC-7, AC-8)."""

import asyncio
import dataclasses

import pytest
from support.llm import make_request

from esco_hr_agent.llm.base import (
    ChatTurn,
    LlmCallRecord,
    LlmRequest,
    LlmUnavailable,
    RawChat,
    ServerError,
    estimate_tokens,
)
from esco_hr_agent.llm.mock import MockBackend, MockReply, UnscriptedCall


def field_names(cls: type) -> list[str]:
    return [field.name for field in dataclasses.fields(cls)]


def test_request_fields_and_messages() -> None:
    assert field_names(LlmRequest)[:4] == ["prompt_name", "system", "user", "num_predict"]
    request = make_request(system="S", user="U")

    assert request.history == ()
    assert request.messages() == [
        {"role": "system", "content": "S"},
        {"role": "user", "content": "U"},
    ]


def test_messages_append_the_history_in_order() -> None:
    request = dataclasses.replace(
        make_request(system="S", user="U"),
        history=(ChatTurn("assistant", "bad"), ChatTurn("user", "fix it")),
    )

    assert [m["role"] for m in request.messages()] == ["system", "user", "assistant", "user"]
    assert request.messages()[-1]["content"] == "fix it"


def test_raw_chat_and_record_fields() -> None:
    assert field_names(RawChat) == [
        "content",
        "done_reason",
        "prompt_tokens",
        "output_tokens",
        "queue_ms",
        "duration_ms",
        "server_errors",
        "prompt_eval_duration",
        "eval_duration",
        "load_duration",
    ]
    assert field_names(ServerError) == ["code", "message", "lost_ms"]
    assert set(field_names(LlmCallRecord)) >= {
        "prompt_name",
        "prompt_tokens",
        "output_tokens",
        "queue_ms",
        "duration_ms",
        "repaired",
        "server_errors",
        "cache_hit",
        "model",
        "digest",
    }


@pytest.mark.parametrize(
    ("characters", "tokens"), [(0, 0), (1, 1), (287, 100), (288, 101), (574, 200), (575, 201)]
)
def test_token_estimate_is_ceil_of_chars_over_2_87(characters: int, tokens: int) -> None:
    assert estimate_tokens(characters) == tokens


async def test_answers_come_in_order_per_prompt_name() -> None:
    backend = MockBackend.from_responses({"a.v1": ["a1", "a2"], "b.v1": ["b1"]})

    got = [
        (await backend.chat(make_request(name), None)).content for name in ("a.v1", "b.v1", "a.v1")
    ]

    assert got == ["a1", "b1", "a2"]


async def test_raw_chat_of_the_mock_is_deterministic() -> None:
    backend = MockBackend.from_responses({"a.v1": ["x" * 287]})
    request = make_request("a.v1", system="s" * 100, user="u" * 187)

    raw = await backend.chat(request, None)

    assert raw.done_reason == "stop"
    assert raw.prompt_tokens == 100
    assert raw.output_tokens == 100
    assert (raw.queue_ms, raw.duration_ms, raw.server_errors) == (0, 0, ())


async def test_mock_reply_sets_the_done_reason() -> None:
    backend = MockBackend.from_responses({"a.v1": [MockReply("cut", done_reason="length")]})

    assert (await backend.chat(make_request("a.v1"), None)).done_reason == "length"


async def test_calls_lists_every_request_in_order() -> None:
    backend = MockBackend.from_responses({"a.v1": ["1", "2"]})
    first, second = make_request("a.v1", user="one"), make_request("a.v1", user="two")

    await backend.chat(first, {"type": "object"})
    await backend.chat(second, None)

    assert backend.calls == [first, second]


async def test_scripts_are_copied_and_not_consumed_from_the_callers_list() -> None:
    script = ["only"]
    backend = MockBackend.from_responses({"a.v1": script})

    await backend.chat(make_request("a.v1"), None)

    assert script == ["only"]


async def test_function_script_answers_from_the_request_with_parallel_calls() -> None:
    def answer(request: LlmRequest) -> str:
        return f"echo:{request.user}"

    backend = MockBackend.from_responses(
        {"a.v1": answer}, delay_s=lambda request: 0.05 if request.user == "slow" else 0.0
    )
    order: list[str] = []

    async def call(user: str) -> str:
        content = (await backend.chat(make_request("a.v1", user=user), None)).content
        order.append(user)
        return content

    results = list(await asyncio.gather(call("slow"), call("fast")))

    assert results == ["echo:slow", "echo:fast"]
    assert order == ["fast", "slow"]


async def test_unavailable_raises_on_every_call_and_records_it() -> None:
    backend = MockBackend.unavailable()

    for _ in range(2):
        with pytest.raises(LlmUnavailable):
            await backend.chat(make_request("a.v1"), None)

    assert len(backend.calls) == 2


async def test_scripted_unavailable_item_is_raised() -> None:
    error = LlmUnavailable("timeout", elapsed_ms=30_000)
    backend = MockBackend.from_responses({"a.v1": ["ok", error]})

    await backend.chat(make_request("a.v1"), None)
    with pytest.raises(LlmUnavailable) as caught:
        await backend.chat(make_request("a.v1"), None)

    assert caught.value is error


async def test_unscripted_prompt_fails_loudly() -> None:
    backend = MockBackend.from_responses({"a.v1": ["x"]})

    with pytest.raises(UnscriptedCall, match=r"other\.v1"):
        await backend.chat(make_request("other.v1"), None)

    assert [r.prompt_name for r in backend.calls] == ["other.v1"]


async def test_empty_script_fails_loudly() -> None:
    with pytest.raises(UnscriptedCall):
        await MockBackend.from_responses({}).chat(make_request("a.v1"), None)


async def test_exhausted_script_fails_loudly() -> None:
    backend = MockBackend.from_responses({"a.v1": ["x"]})
    await backend.chat(make_request("a.v1"), None)

    with pytest.raises(UnscriptedCall, match="run out"):
        await backend.chat(make_request("a.v1"), None)
