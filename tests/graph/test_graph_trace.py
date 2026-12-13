"""`traced` in a graph compiled over `AgentState` (T-05, AC-5).

The card names the file `tests/graph/test_trace.py`; pytest (rootdir import mode, no packages
in `tests/`) cannot hold a second `test_trace.py` next to `tests/unit/test_trace.py`, so it is
named after the graph instead.
"""

from collections import Counter
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from pydantic import BaseModel, ConfigDict
from support.llm import make_request

from esco_hr_agent.domain import ChatRequest
from esco_hr_agent.graph.state import AgentState
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.llm.mock import MockBackend
from esco_hr_agent.trace import TraceEvent, traced

GOOD = '{"ok": true}'
PROMPTS = [
    "first.v1",
    "second.v1",
    "left_a.v1",
    "left_b.v1",
    "right.v1",
    "slow.v1",
    "slow_more.v1",
    "fast.v1",
]


class Ok(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool


class Branch(TypedDict):
    tag: str


def _client(slow: set[str]) -> tuple[LLMClient, MockBackend]:
    """A client on a mock where the prompts in `slow` take longer, so branches interleave."""
    backend = MockBackend.from_responses(
        {name: [GOOD] for name in PROMPTS},
        delay_s=lambda request: 0.06 if request.prompt_name in slow else 0.0,
    )
    return LLMClient(backend), backend


def _events(final: dict[str, Any]) -> list[TraceEvent]:
    events = final["trace"]
    assert all(isinstance(event, TraceEvent) for event in events)
    return list(events)


def _calls(event: TraceEvent) -> list[str]:
    return [call.prompt_name for call in event.llm_calls]


async def test_two_sequential_and_two_parallel_nodes_each_leave_exactly_one_event() -> None:
    client, backend = _client(slow={"left_a.v1"})

    @traced("first")
    async def first(state: AgentState) -> dict[str, Any]:
        await client.generate_structured(make_request("first.v1"), Ok)
        return {"masked_message": "első"}

    @traced("second")
    async def second(state: AgentState) -> dict[str, Any]:
        await client.generate_structured(make_request("second.v1"), Ok)
        return {}

    @traced("left")
    async def left(state: Branch) -> dict[str, Any]:
        await client.generate_structured(make_request("left_a.v1"), Ok)
        await client.generate_structured(make_request("left_b.v1"), Ok)
        return {}

    @traced("right")
    async def right(state: Branch) -> dict[str, Any]:
        await client.generate_structured(make_request("right.v1"), Ok)
        return {}

    def fan_out(state: AgentState) -> list[Send]:
        return [Send("left", {"tag": "l"}), Send("right", {"tag": "r"})]

    graph = StateGraph(AgentState)
    graph.add_node("first", first)
    graph.add_node("second", second)
    graph.add_node("left", left, input_schema=Branch)
    graph.add_node("right", right, input_schema=Branch)
    graph.add_edge(START, "first")
    graph.add_edge("first", "second")
    graph.add_conditional_edges("second", fan_out, ["left", "right"])
    graph.add_edge("left", END)
    graph.add_edge("right", END)

    final = await graph.compile().ainvoke({"request": ChatRequest(message_ref="m")})

    events = _events(final)
    assert Counter(event.node for event in events) == {
        "first": 1,
        "second": 1,
        "left": 1,
        "right": 1,
    }
    nodes = [event.node for event in events]
    assert nodes[:2] == ["first", "second"]
    by_node = {event.node: event for event in events}
    assert _calls(by_node["first"]) == ["first.v1"]
    assert _calls(by_node["second"]) == ["second.v1"]
    assert _calls(by_node["left"]) == ["left_a.v1", "left_b.v1"]
    assert _calls(by_node["right"]) == ["right.v1"]
    # the branches really overlapped: the right call ran while the left one was still busy
    names = [request.prompt_name for request in backend.calls]
    assert names.index("right.v1") < names.index("left_b.v1")
    assert final["masked_message"] == "első"


async def test_the_same_node_sent_twice_gives_two_events_with_only_their_own_calls() -> None:
    client, backend = _client(slow={"slow.v1"})

    @traced("branch")
    async def branch(state: Branch) -> dict[str, Any]:
        if state["tag"] == "slow":
            await client.generate_structured(make_request("slow.v1"), Ok)
            await client.generate_structured(make_request("slow_more.v1"), Ok)
        else:
            await client.generate_structured(make_request("fast.v1"), Ok)
        return {}

    def fan_out(state: AgentState) -> list[Send]:
        return [Send("branch", {"tag": "slow"}), Send("branch", {"tag": "fast"})]

    graph = StateGraph(AgentState)
    graph.add_node("branch", branch, input_schema=Branch)
    graph.add_conditional_edges(START, fan_out, ["branch"])
    graph.add_edge("branch", END)

    final = await graph.compile().ainvoke({"request": ChatRequest(message_ref="m")})

    events = _events(final)
    assert [event.node for event in events] == ["branch", "branch"]
    assert sorted(tuple(_calls(event)) for event in events) == [
        ("fast.v1",),
        ("slow.v1", "slow_more.v1"),
    ]
    names = [request.prompt_name for request in backend.calls]
    assert names.index("fast.v1") < names.index("slow_more.v1")


async def test_a_sequential_node_after_the_branches_sees_all_their_events_and_adds_one() -> None:
    client, _ = _client(slow={"slow.v1"})
    seen: list[list[str]] = []

    @traced("branch")
    async def branch(state: Branch) -> dict[str, Any]:
        await client.generate_structured(make_request(f"{state['tag']}.v1"), Ok)
        return {}

    @traced("join")
    async def join(state: AgentState) -> dict[str, Any]:
        seen.append(sorted(event.node for event in state["trace"]))
        return {}

    def fan_out(state: AgentState) -> list[Send]:
        return [Send("branch", {"tag": "slow"}), Send("branch", {"tag": "fast"})]

    graph = StateGraph(AgentState)
    graph.add_node("branch", branch, input_schema=Branch)
    graph.add_node("join", join)
    graph.add_conditional_edges(START, fan_out, ["branch"])
    graph.add_edge("branch", "join")
    graph.add_edge("join", END)

    final = await graph.compile().ainvoke({"request": ChatRequest(message_ref="m")})

    assert seen == [["branch", "branch"]]
    assert sorted(event.node for event in _events(final)) == ["branch", "branch", "join"]
    assert _calls(_events(final)[-1]) == []
