"""`TraceEvent` and the `traced` decorator (T-04, AC-15)."""

import asyncio
import dataclasses
import inspect
import operator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, TypedDict

import pytest
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict
from support.llm import make_request, scripted_client

from esco_hr_agent.llm.base import recording_calls
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.llm.mock import MockBackend
from esco_hr_agent.trace import TraceEvent, traced


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool


GOOD = '{"ok": true}'


def event(node: str = "earlier") -> TraceEvent:
    now = datetime.now(UTC)
    return TraceEvent(node=node, started_at=now, ended_at=now, elapsed_ms=0)


def test_a_trace_event_is_a_frozen_value_with_no_calls_by_default() -> None:
    first = event("a")

    assert first.llm_calls == ()
    assert first == dataclasses.replace(first)
    field = "node"
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(first, field, "b")


async def test_a_traced_node_adds_exactly_one_event_to_its_update() -> None:
    @traced("my_node")
    async def node(state: dict[str, Any]) -> dict[str, Any]:
        return {"answer": state["x"] + 1}

    update = await node({"x": 1})

    assert update["answer"] == 2
    assert set(update) == {"answer", "trace"}
    assert len(update["trace"]) == 1
    only = update["trace"][0]
    assert isinstance(only, TraceEvent)
    assert only.node == "my_node"
    assert only.llm_calls == ()


async def test_a_node_that_returns_nothing_still_leaves_one_event() -> None:
    @traced("quiet")
    async def node(state: dict[str, Any]) -> dict[str, Any]:
        return {}

    update = await node({})

    assert set(update) == {"trace"}
    assert [e.node for e in update["trace"]] == ["quiet"]


async def test_the_event_has_utc_times_and_an_elapsed_time_that_fits_them() -> None:
    @traced("slow")
    async def node(state: dict[str, Any]) -> dict[str, Any]:
        await asyncio.sleep(0.05)
        return {}

    before = datetime.now(UTC)
    update = await node({})
    after = datetime.now(UTC)

    only = update["trace"][0]
    assert only.started_at.utcoffset() == timedelta(0)
    assert only.ended_at.utcoffset() == timedelta(0)
    assert before - timedelta(milliseconds=50) <= only.started_at <= only.ended_at
    assert only.ended_at <= after + timedelta(milliseconds=50)
    assert isinstance(only.elapsed_ms, int)
    assert 40 <= only.elapsed_ms < 5000
    spread_ms = (only.ended_at - only.started_at) / timedelta(milliseconds=1)
    assert abs(only.elapsed_ms - spread_ms) <= 50


async def test_with_an_existing_trace_only_the_new_event_is_returned() -> None:
    @traced("third")
    async def node(state: dict[str, Any]) -> dict[str, Any]:
        return {"x": 1}

    earlier = [event("first"), event("second")]
    state: dict[str, Any] = {"trace": earlier}

    update = await node(state)

    assert [e.node for e in update["trace"]] == ["third"]
    assert len(earlier) == 2
    assert len(state["trace"]) == 2


async def test_the_dict_the_node_returned_is_not_modified() -> None:
    given: dict[str, Any] = {"x": 1}

    @traced("node")
    async def node(state: dict[str, Any]) -> dict[str, Any]:
        return given

    update = await node({})

    assert given == {"x": 1}
    assert update is not given
    assert update["x"] == 1


async def test_an_exception_is_not_swallowed_and_leaves_no_event() -> None:
    boom = RuntimeError("boom")

    @traced("failing")
    async def node(state: dict[str, Any]) -> dict[str, Any]:
        raise boom

    with pytest.raises(RuntimeError) as caught:
        await node({})

    assert caught.value is boom


def test_a_traced_node_is_a_coroutine_function() -> None:
    @traced("node")
    async def node(state: dict[str, Any]) -> dict[str, Any]:
        return {}

    assert inspect.iscoroutinefunction(node)


async def test_the_event_lists_the_llm_calls_the_node_made_and_no_others() -> None:
    llm = scripted_client(
        {"before.v1": [GOOD], "in1.v1": [GOOD], "in2.v1": [GOOD], "after.v1": [GOOD]}
    )

    @traced("llm_node")
    async def node(state: dict[str, Any]) -> dict[str, Any]:
        await llm.client.generate_structured(make_request("in1.v1"), Answer)
        await llm.client.generate_structured(make_request("in2.v1"), Answer)
        return {}

    with recording_calls() as outer:
        await llm.client.generate_structured(make_request("before.v1"), Answer)
        update = await node({})
        await llm.client.generate_structured(make_request("after.v1"), Answer)

    only = update["trace"][0]
    assert isinstance(only.llm_calls, tuple)
    assert [call.prompt_name for call in only.llm_calls] == ["in1.v1", "in2.v1"]
    # nested logs (AC-16): the caller's own log sees the node's calls as well
    assert [call.prompt_name for call in outer] == ["before.v1", "in1.v1", "in2.v1", "after.v1"]


async def test_a_call_that_failed_inside_the_node_still_reaches_the_callers_log() -> None:
    llm = scripted_client({"in.v1": [GOOD]})

    @traced("failing_llm_node")
    async def node(state: dict[str, Any]) -> dict[str, Any]:
        await llm.client.generate_structured(make_request("in.v1"), Answer)
        raise RuntimeError("after the call")

    with recording_calls() as outer, pytest.raises(RuntimeError):
        await node({})

    assert [call.prompt_name for call in outer] == ["in.v1"]


async def test_parallel_runs_of_traced_nodes_keep_their_calls_apart() -> None:
    backend = MockBackend.from_responses(
        {"slow.v1": [GOOD, GOOD], "fast.v1": [GOOD]},
        delay_s=lambda request: 0.03 if request.prompt_name == "slow.v1" else 0.0,
    )
    client = LLMClient(backend)

    @traced("slow_node")
    async def slow(state: dict[str, Any]) -> dict[str, Any]:
        await client.generate_structured(make_request("slow.v1"), Answer)
        await client.generate_structured(make_request("slow.v1"), Answer)
        return {}

    @traced("fast_node")
    async def fast(state: dict[str, Any]) -> dict[str, Any]:
        await client.generate_structured(make_request("fast.v1"), Answer)
        return {}

    slow_update, fast_update = await asyncio.gather(slow({}), fast({}))

    assert [c.prompt_name for c in slow_update["trace"][0].llm_calls] == ["slow.v1", "slow.v1"]
    assert [c.prompt_name for c in fast_update["trace"][0].llm_calls] == ["fast.v1"]


class _State(TypedDict):
    x: int
    trace: Annotated[list[TraceEvent], operator.add]


async def test_traced_nodes_in_a_graph_append_one_event_each_in_order() -> None:
    @traced("one")
    async def one(state: _State) -> dict[str, Any]:
        return {"x": state["x"] + 1}

    @traced("two")
    async def two(state: _State) -> dict[str, Any]:
        return {"x": state["x"] * 10}

    graph = StateGraph(_State)
    graph.add_node("one", one)
    graph.add_node("two", two)
    graph.add_edge(START, "one")
    graph.add_edge("one", "two")
    graph.add_edge("two", END)

    final = await graph.compile().ainvoke({"x": 1, "trace": []})

    assert final["x"] == 20
    assert [e.node for e in final["trace"]] == ["one", "two"]
