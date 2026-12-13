"""`LLMClient`: validation, one repair, fail closed, records, call log, factory (T-03)."""

import asyncio
import dataclasses
import json
from typing import Any, Literal

import pytest
from pydantic import BaseModel, ConfigDict
from support.llm import make_request, scripted_client

from esco_hr_agent.config import Settings
from esco_hr_agent.llm.base import (
    LlmCallRecord,
    LlmContextOverflow,
    LlmInvalidOutput,
    LlmRequest,
    LlmUnavailable,
    RawChat,
    ServerError,
    call_log,
    recording_calls,
)
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.llm.factory import create_llm
from esco_hr_agent.llm.mock import MockBackend, MockReply, UnscriptedCall
from esco_hr_agent.llm.prompts import load_prompt

GOOD = json.dumps({"intent": "a", "count": 1})
MARKER = "SECRET-MARKER-7731"


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: Literal["a", "b"]
    count: int


class Braces(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Literal["{error}", "{x}"]


def test_nothing_is_recorded_without_a_log_context() -> None:
    assert call_log.get() is None


async def test_valid_json_gives_the_model_and_one_record() -> None:
    llm = scripted_client({"plan.v1": [GOOD]})

    result = await llm.client.generate_structured(make_request(), Answer)

    assert result.value == Answer(intent="a", count=1)
    assert len(result.calls) == 1
    assert len(llm.backend.calls) == 1
    assert llm.backend.calls[0].history == ()


async def test_the_json_schema_is_given_to_the_backend() -> None:
    seen: list[dict[str, Any] | None] = []

    class Spy(MockBackend):
        async def chat(self, request: LlmRequest, json_schema: dict[str, Any] | None) -> RawChat:
            seen.append(json_schema)
            return await super().chat(request, json_schema)

    await LLMClient(Spy.from_responses({"plan.v1": [GOOD]})).generate_structured(
        make_request(), Answer
    )

    assert seen[0] is not None
    assert seen[0]["required"] == ["intent", "count"]


async def test_free_text_is_returned_as_it_is() -> None:
    llm = scripted_client({"summary.v1": ["Szabad szöveg."]})

    with recording_calls() as log:
        result = await llm.client.generate_text(make_request("summary.v1"))

    assert result.text == "Szabad szöveg."
    assert not result.truncated
    assert list(result.calls) == list(log)
    assert [record.prompt_name for record in log] == ["summary.v1"]


async def test_invalid_json_gets_one_repair_that_can_succeed() -> None:
    llm = scripted_client({"plan.v1": ["not json at all", GOOD]})
    request = make_request(system="S", user="U", num_predict=77)

    result = await llm.client.generate_structured(request, Answer)

    assert result.value.intent == "a"
    assert len(llm.backend.calls) == 2
    repair = llm.backend.calls[1]
    assert repair.prompt_name == "plan.v1"
    assert repair.num_predict == 77
    messages = repair.messages()
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
    assert messages[:2] == request.messages()
    assert messages[2]["content"] == "not json at all"
    assert messages[3]["content"].startswith("Your previous answer could not be used: ")
    assert "{error}" not in messages[3]["content"]
    assert [record.repaired for record in result.calls] == [False, True]


async def test_wrong_schema_is_repaired_and_the_error_names_the_field() -> None:
    bad = json.dumps({"intent": "zzz", "count": 1})
    llm = scripted_client({"plan.v1": [bad, GOOD]})

    await llm.client.generate_structured(make_request(), Answer)

    assert "intent" in llm.backend.calls[1].history[1].content


async def test_code_fences_are_not_stripped() -> None:
    llm = scripted_client({"plan.v1": [f"```json\n{GOOD}\n```", GOOD]})

    await llm.client.generate_structured(make_request(), Answer)

    assert len(llm.backend.calls) == 2


async def test_braces_in_the_error_and_in_the_answer_are_filled_in_literally() -> None:
    llm = scripted_client({"plan.v1": ['{"code": "{nope}"}', '{"code": "{x}"}']})

    result = await llm.client.generate_structured(make_request(), Braces)

    assert result.value.code == "{x}"
    assert "'{error}' or '{x}'" in llm.backend.calls[1].history[1].content


async def test_invalid_twice_raises_after_exactly_two_calls() -> None:
    llm = scripted_client({"plan.v1": ["nope", '{"intent": "a"}', GOOD]})

    with pytest.raises(LlmInvalidOutput) as caught:
        await llm.client.generate_structured(make_request(), Answer)

    assert len(llm.backend.calls) == 2
    error = caught.value
    assert (error.prompt_name, error.path, error.kind) == ("plan.v1", "count", "missing")
    assert [record.repaired for record in error.calls] == [False, True]
    assert [record.outcome for record in error.calls] == ["invalid", "invalid"]


async def test_not_json_twice_names_the_whole_answer() -> None:
    llm = scripted_client({"plan.v1": ["x", "y"]})

    with pytest.raises(LlmInvalidOutput) as caught:
        await llm.client.generate_structured(make_request(), Answer)

    assert (caught.value.path, caught.value.kind) == ("$", "not_json")


async def test_a_cut_off_answer_counts_as_invalid_even_if_it_parses() -> None:
    llm = scripted_client({"plan.v1": [MockReply(GOOD, done_reason="length"), GOOD]})

    result = await llm.client.generate_structured(make_request(), Answer)

    assert len(llm.backend.calls) == 2
    assert "cut off" in llm.backend.calls[1].history[1].content
    assert result.calls[0].outcome == "invalid"


async def test_cut_off_twice_is_invalid_output_of_kind_truncated() -> None:
    cut = MockReply(GOOD, done_reason="length")
    llm = scripted_client({"plan.v1": [cut, cut]})

    with pytest.raises(LlmInvalidOutput) as caught:
        await llm.client.generate_structured(make_request(), Answer)

    assert caught.value.kind == "truncated"
    assert len(llm.backend.calls) == 2


async def test_unavailable_is_raised_without_repair_retry_or_mock_fallback() -> None:
    backend = MockBackend.unavailable()

    with pytest.raises(LlmUnavailable) as caught:
        await LLMClient(backend).generate_structured(make_request(), Answer)

    assert len(backend.calls) == 1
    assert [record.outcome for record in caught.value.calls] == ["unavailable"]


async def test_unavailable_text_call_is_raised_too() -> None:
    with pytest.raises(LlmUnavailable):
        await LLMClient(MockBackend.unavailable()).generate_text(make_request())


async def test_unavailable_in_the_repair_keeps_the_first_record_and_the_lost_time() -> None:
    errors = (ServerError(500, "prediction aborted", 4200), ServerError(500, "again", 900))
    failure = LlmUnavailable("two 5xx", server_errors=errors, elapsed_ms=5100, queue_ms=30)
    llm = scripted_client({"plan.v1": ["not json", failure]})

    with recording_calls() as log, pytest.raises(LlmUnavailable) as caught:
        await llm.client.generate_structured(make_request(), Answer)

    records = caught.value.calls
    assert [(r.repaired, r.outcome) for r in records] == [(False, "invalid"), (True, "unavailable")]
    assert records[1].server_errors == errors
    assert (records[1].duration_ms, records[1].queue_ms) == (5100, 30)
    assert list(log) == list(records)


async def test_call_record_fields_for_a_mock_call() -> None:
    llm = scripted_client({"plan.v1": [GOOD]})
    request = make_request(system="s" * 100, user="u" * 187)

    result = await llm.client.generate_structured(request, Answer)

    record = result.calls[0]
    assert record == LlmCallRecord(
        prompt_name="plan.v1",
        prompt_tokens=100,
        output_tokens=-(-len(GOOD) * 100 // 287),
        queue_ms=0,
        duration_ms=0,
        repaired=False,
        server_errors=(),
        cache_hit=False,
        model="mock",
        digest="mock",
        outcome="ok",
    )


async def test_server_errors_of_a_successful_call_reach_the_record() -> None:
    class Retried(MockBackend):
        async def chat(self, request: LlmRequest, json_schema: dict[str, Any] | None) -> RawChat:
            raw = await super().chat(request, json_schema)
            return dataclasses.replace(raw, server_errors=(ServerError(500, "x", 10),))

    result = await LLMClient(Retried.from_responses({"plan.v1": [GOOD]})).generate_structured(
        make_request(), Answer
    )

    assert result.calls[0].server_errors == (ServerError(500, "x", 10),)


async def test_records_go_to_the_call_log_when_it_is_set() -> None:
    llm = scripted_client({"plan.v1": ["bad", GOOD]})

    with recording_calls() as log:
        result = await llm.client.generate_structured(make_request(), Answer)

    assert list(log) == list(result.calls)
    assert call_log.get() is None


async def test_without_a_log_context_nothing_shared_is_written() -> None:
    llm = scripted_client({"plan.v1": [GOOD, GOOD]})

    await llm.client.generate_structured(make_request(), Answer)

    assert call_log.get() is None
    with recording_calls() as log:
        pass
    assert log == []


async def test_concurrent_branches_keep_separate_logs() -> None:
    def answer(request: LlmRequest) -> str:
        return GOOD

    backend = MockBackend.from_responses(
        {"one.v1": answer, "two.v1": answer},
        delay_s=lambda request: 0.02 if request.prompt_name == "one.v1" else 0.0,
    )
    client = LLMClient(backend)

    async def branch(name: str, calls: int) -> list[LlmCallRecord]:
        with recording_calls() as log:
            for _ in range(calls):
                await client.generate_structured(make_request(name), Answer)
            return list(log)

    first, second = await asyncio.gather(
        asyncio.create_task(branch("one.v1", 2)), asyncio.create_task(branch("two.v1", 3))
    )

    assert [r.prompt_name for r in first] == ["one.v1"] * 2
    assert [r.prompt_name for r in second] == ["two.v1"] * 3
    assert call_log.get() is None


async def test_errors_and_records_never_contain_prompt_or_answer_text() -> None:
    answers = [
        f"{MARKER} not json",
        json.dumps({"intent": MARKER, "count": MARKER, MARKER: 1}),
    ]
    llm = scripted_client({"plan.v1": answers})
    request = make_request(system=f"system {MARKER}", user=f"user {MARKER}")

    with recording_calls() as log, pytest.raises(LlmInvalidOutput) as caught:
        await llm.client.generate_structured(request, Answer)

    error = caught.value
    texts = [str(error), repr(error), repr(error.calls), repr(list(log))]
    chained = error.__cause__ or error.__context__
    while chained is not None:
        texts += [str(chained), repr(chained)]
        chained = chained.__cause__ or chained.__context__
    assert error.__cause__ is None
    assert error.__context__ is None
    assert all(MARKER not in text for text in texts)
    assert MARKER in llm.backend.calls[1].history[0].content


async def test_an_unexpected_key_name_stays_out_of_the_error_but_not_out_of_the_repair() -> None:
    bad = json.dumps({"intent": "a", "count": 1, MARKER: 1})
    llm = scripted_client({"plan.v1": [bad, bad]})

    with pytest.raises(LlmInvalidOutput) as caught:
        await llm.client.generate_structured(make_request(), Answer)

    assert caught.value.path == "<key>"
    assert MARKER not in str(caught.value)
    assert MARKER in llm.backend.calls[1].history[1].content


def test_the_repair_prompt_template_is_the_one_the_client_uses() -> None:
    assert load_prompt("repair_json", 1).text.count("{error}") == 1


def test_create_llm_mock_gives_an_empty_scripted_mock() -> None:
    backend = create_llm(Settings(llm_backend="mock", app_mode="test"))

    assert isinstance(backend, MockBackend)
    assert backend.calls == []


async def test_create_llm_mock_has_no_script() -> None:
    backend = create_llm(Settings(llm_backend="mock", app_mode="test"))

    with pytest.raises(UnscriptedCall):
        await backend.chat(make_request(), None)


def test_create_llm_ollama_is_not_implemented_and_does_not_fall_back() -> None:
    with pytest.raises(NotImplementedError, match="T-07"):
        create_llm(Settings(llm_backend="ollama", app_mode="normal"))


async def test_a_cut_off_text_is_marked_truncated() -> None:
    llm = scripted_client({"summary.v1": [MockReply("Félbehagyott mon", done_reason="length")]})

    result = await llm.client.generate_text(make_request("summary.v1"))

    assert result.truncated


class Numbers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    n: int = 0
    f: float = 0.0
    b: bool = False


@pytest.mark.parametrize(
    "answer",
    [
        '{"n": "1"}',
        '{"n": true}',
        '{"n": 1.5}',
        '{"b": "yes"}',
        '{"b": 1}',
        '{"f": "0.5"}',
        '{"f": NaN}',
        '{"f": -Infinity}',
        '{"f": 1e999}',
        '{"n": 1, "n": 2}',
        '{"n": 1} and more text',
        '{"n": ' + "9" * 5000 + "}",
        "[" * 100_000,
        "",
    ],
)
async def test_loose_or_odd_json_is_not_coerced(answer: str) -> None:
    llm = scripted_client({"plan.v1": [answer, '{"n": 3}']})

    result = await llm.client.generate_structured(make_request(), Numbers)

    assert result.value.n == 3
    assert result.calls[0].outcome == "invalid"
    assert len(llm.backend.calls) == 2


async def test_a_whole_number_is_fine_for_a_float() -> None:
    llm = scripted_client({"plan.v1": ['{"f": 1}']})

    result = await llm.client.generate_structured(make_request(), Numbers)

    assert result.value.f == 1.0


class Inner(BaseModel):
    count: int


class Outer(BaseModel):
    by_name: dict[str, Inner]


async def test_a_key_chosen_by_the_model_stays_out_of_the_error() -> None:
    bad = json.dumps({"by_name": {MARKER: {"count": "x"}}})
    llm = scripted_client({"plan.v1": [bad, bad]})

    with pytest.raises(LlmInvalidOutput) as caught:
        await llm.client.generate_structured(make_request(), Outer)

    assert caught.value.path == "by_name.<key>.count"
    assert MARKER not in repr(caught.value)


async def test_a_repair_that_does_not_fit_the_context_is_invalid_output() -> None:
    overflow = LlmContextOverflow("plan.v1", prompt_tokens=3900, num_predict=640, num_ctx=4096)
    llm = scripted_client({"plan.v1": [MockReply("{", done_reason="length"), overflow]})

    with recording_calls() as log, pytest.raises(LlmInvalidOutput) as caught:
        await llm.client.generate_structured(make_request(), Answer)

    assert caught.value.kind == "truncated"
    assert [record.outcome for record in caught.value.calls] == ["invalid"]
    assert list(log) == list(caught.value.calls)


async def test_a_first_call_that_does_not_fit_the_context_is_raised_as_it_is() -> None:
    overflow = LlmContextOverflow("plan.v1", prompt_tokens=4000, num_predict=640, num_ctx=4096)
    llm = scripted_client({"plan.v1": [overflow]})

    with pytest.raises(LlmContextOverflow, match="4000"):
        await llm.client.generate_structured(make_request(), Answer)


# AC-16 (T-04): recording_calls can be nested


def names(records: list[LlmCallRecord]) -> list[str]:
    return [record.prompt_name for record in records]


async def test_an_inner_log_passes_its_records_to_the_outer_log_on_exit() -> None:
    llm = scripted_client({"a.v1": [GOOD], "b.v1": [GOOD], "c.v1": [GOOD]})

    with recording_calls() as outer:
        await llm.client.generate_structured(make_request("a.v1"), Answer)
        with recording_calls() as inner:
            await llm.client.generate_structured(make_request("b.v1"), Answer)
            assert names(inner) == ["b.v1"]
        assert names(inner) == ["b.v1"]
        assert call_log.get() is outer
        await llm.client.generate_structured(make_request("c.v1"), Answer)

    assert names(outer) == ["a.v1", "b.v1", "c.v1"]
    assert call_log.get() is None


async def test_the_inner_records_reach_the_outer_log_when_the_inner_block_fails() -> None:
    llm = scripted_client({"a.v1": [LlmUnavailable("down")]})

    with recording_calls() as outer, pytest.raises(LlmUnavailable), recording_calls() as inner:
        await llm.client.generate_structured(make_request("a.v1"), Answer)

    assert [record.outcome for record in inner] == ["unavailable"]
    assert list(outer) == list(inner)
    assert call_log.get() is None


async def test_records_survive_an_unrelated_exception_in_the_inner_block() -> None:
    llm = scripted_client({"a.v1": [GOOD]})

    with recording_calls() as outer, pytest.raises(ZeroDivisionError), recording_calls():
        await llm.client.generate_structured(make_request("a.v1"), Answer)
        1 / 0  # noqa: B018

    assert names(outer) == ["a.v1"]


async def test_three_levels_and_siblings_each_record_once() -> None:
    llm = scripted_client({"a.v1": [GOOD], "b.v1": [GOOD], "c.v1": [GOOD], "d.v1": [GOOD]})

    with recording_calls() as outer:
        with recording_calls() as middle:
            with recording_calls() as innermost:
                await llm.client.generate_structured(make_request("a.v1"), Answer)
            await llm.client.generate_structured(make_request("b.v1"), Answer)
        with recording_calls() as sibling:
            await llm.client.generate_structured(make_request("c.v1"), Answer)
        await llm.client.generate_structured(make_request("d.v1"), Answer)

    assert names(innermost) == ["a.v1"]
    assert names(middle) == ["a.v1", "b.v1"]
    assert names(sibling) == ["c.v1"]
    assert names(outer) == ["a.v1", "b.v1", "c.v1", "d.v1"]


async def test_parallel_branches_do_not_mix_their_inner_logs() -> None:
    def answer(request: LlmRequest) -> str:
        return GOOD

    backend = MockBackend.from_responses(
        {"one.v1": answer, "two.v1": answer},
        delay_s=lambda request: 0.02 if request.prompt_name == "one.v1" else 0.0,
    )
    client = LLMClient(backend)

    async def branch(name: str, calls: int) -> list[LlmCallRecord]:
        with recording_calls() as log:
            for _ in range(calls):
                await client.generate_structured(make_request(name), Answer)
            return list(log)

    with recording_calls() as outer:
        first, second = await asyncio.gather(
            asyncio.create_task(branch("one.v1", 2)), asyncio.create_task(branch("two.v1", 3))
        )
        assert call_log.get() is outer

    assert names(first) == ["one.v1"] * 2
    assert names(second) == ["two.v1"] * 3
    assert sorted(names(outer)) == ["one.v1"] * 2 + ["two.v1"] * 3
    assert call_log.get() is None
