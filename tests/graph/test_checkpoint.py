"""The strict checkpoint serializer and its list of types (T-05, AC-11, AC-12).

LangGraph 1.3.3 only logs a type it does not know and gives back a plain dict (strict mode:
also logs, and gives the dict). A stdlib dataclass comes back with lists in the place of
tuples. So these tests compare the restored state level by level, type by type.
"""

import dataclasses
import logging
import operator
from datetime import UTC, datetime
from typing import Annotated, Any, Optional, Required, TypedDict, get_type_hints

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde import jsonplus
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send, interrupt
from pydantic import BaseModel
from pydantic.dataclasses import dataclass as pydantic_dataclass
from pydantic.dataclasses import is_pydantic_dataclass
from support.graph_state import (
    assert_same_types,
    full_state,
    full_task,
    own_class,
    referenced_types,
    unfilled_fields,
)

from esco_hr_agent.domain import (
    CandidateTask,
    ChatRequest,
    ErrorEvent,
    InputStatus,
    MaskedCv,
    OccupationRef,
    Plan,
)
from esco_hr_agent.graph.checkpoint import CHECKPOINT_TYPES, checkpoint_serializer
from esco_hr_agent.graph.state import AgentState
from esco_hr_agent.llm.base import LlmCallRecord, ServerError
from esco_hr_agent.rag.state import RagAttempt, RagHit, RagResult, RagTrace
from esco_hr_agent.retrieval.base import QueryVariants
from esco_hr_agent.trace import TraceEvent

OWN = own_class("esco_hr_agent")
BAD_LOG_LINES = ["unregistered type", "blocked deserialization", "could not reconstruct"]


@pytest.fixture(autouse=True)
def _fresh_warning_memory() -> None:
    """LangGraph logs each unknown type once per process; forget, so every test can see it."""
    jsonplus._warned_unregistered_types.clear()
    jsonplus._warned_blocked_types.clear()
    jsonplus._warned_unreconstructable_types.clear()


def _bad_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if any(text in record.getMessage().lower() for text in BAD_LOG_LINES)
    ]


def _round_trip(value: object) -> Any:
    serde = checkpoint_serializer()
    return serde.loads_typed(serde.dumps_typed(value))


# --- types of the test only ------------------------------------------------------------------


@pydantic_dataclass(frozen=True)
class _Stranger:
    """Looks like a state type but is not in `CHECKPOINT_TYPES`."""

    name: str
    parts: tuple[int, ...]


@dataclasses.dataclass(frozen=True)
class _PlainDataclass:
    parts: tuple[int, ...]


class _Leaf(BaseModel):
    value: int = 0


class _Branch(BaseModel):
    leaf: _Leaf | None = None
    leaves: tuple[_Leaf, ...] = ()
    never_set: str | None = None


class _Mid(BaseModel):
    by_name: dict[str, tuple[_Leaf, ...]]


@dataclasses.dataclass
class _InAnnotated:
    x: int = 0


@dataclasses.dataclass
class _InRequired:
    x: int = 0


@dataclasses.dataclass
class _InOptional:
    x: int = 0


@dataclasses.dataclass
class _InList:
    x: int = 0


class _Walked(TypedDict):
    required: Required[_InRequired]
    annotated: Annotated[list[_InAnnotated], operator.add]
    optional: Optional[_InOptional]  # noqa: UP045 - the old spelling is walked on purpose
    listed: list[_InList]
    deep: _Mid
    branch: _Branch | None


# --- AC-11: the registered types ---------------------------------------------------------------


def test_every_registered_type_is_a_model_or_a_pydantic_dataclass() -> None:
    """A stdlib dataclass would come back with lists instead of tuples."""
    assert len(CHECKPOINT_TYPES) > 20
    for registered in CHECKPOINT_TYPES:
        assert isinstance(registered, type)
        assert issubclass(registered, BaseModel) or is_pydantic_dataclass(registered), registered


CONVERTED = {
    LlmCallRecord: (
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
        "outcome",
        "prompt_eval_duration",
        "eval_duration",
        "load_duration",
    ),
    ServerError: ("code", "message", "lost_ms"),
    TraceEvent: ("node", "started_at", "ended_at", "elapsed_ms", "llm_calls"),
    QueryVariants: ("raw", "hu", "en"),
    RagHit: ("uri", "label", "lang", "cos"),
    RagAttempt: ("query", "hits"),
    RagTrace: ("query", "kind", "verdict", "attempts", "events"),
    RagResult: ("verdict", "hits", "degraded", "exact_label", "attempts", "trace"),
}


@pytest.mark.parametrize("cls", list(CONVERTED), ids=lambda cls: cls.__name__)
def test_the_earlier_dataclasses_are_pydantic_dataclasses_with_the_same_fields(
    cls: type,
) -> None:
    assert is_pydantic_dataclass(cls)
    assert cls in CHECKPOINT_TYPES
    assert tuple(field.name for field in dataclasses.fields(cls)) == CONVERTED[cls]


def test_the_converted_dataclasses_stay_frozen() -> None:
    state = full_state()
    event = state["trace"][0]
    result = state["occupation_rag"]
    assert result is not None
    attempt = result.trace.attempts[0]
    examples: list[tuple[object, str]] = [
        (event, "node"),
        (event.llm_calls[0], "model"),
        (event.llm_calls[0].server_errors[0], "code"),
        (result, "verdict"),
        (result.trace, "query"),
        (attempt, "hits"),
        (attempt.query, "raw"),
        (attempt.hits[0], "uri"),
    ]

    assert {type(item) for item, _ in examples} == set(CONVERTED)
    for item, field in examples:
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(item, field, getattr(item, field))


# --- the helper that builds the state ------------------------------------------------------------


def test_the_full_state_has_every_key_of_the_state() -> None:
    assert set(full_state()) == set(get_type_hints(AgentState))


def test_the_full_state_and_task_fill_every_field_of_every_type_the_state_can_hold() -> None:
    """A field added later makes this fail until `tests/support/graph_state.py` fills it."""
    reachable = referenced_types(AgentState, OWN) | referenced_types(CandidateTask, OWN)

    problems = unfilled_fields([full_state(), full_task()], reachable, OWN)

    assert problems == []


def test_the_completeness_check_does_catch_a_field_left_empty() -> None:
    """The check itself: it must report a type without an instance and an unset field."""
    accept = own_class(__name__)

    problems = unfilled_fields(
        [_Branch(leaf=_Leaf(value=3), leaves=(_Leaf(value=1),))], [_Branch, _Leaf, _Mid], accept
    )

    assert problems == [
        "_Branch.never_set: always empty, None or the default",
        "_Mid: no instance",
    ]


# --- AC-11: the round trip -----------------------------------------------------------------------


def test_the_full_state_comes_back_equal_and_of_the_same_types(
    caplog: pytest.LogCaptureFixture,
) -> None:
    state = full_state()

    with caplog.at_level(logging.DEBUG):
        back = _round_trip(state)

    assert_same_types(state, back)
    assert _bad_lines(caplog) == []


def test_a_candidate_task_comes_back_equal_and_of_the_same_types(
    caplog: pytest.LogCaptureFixture,
) -> None:
    task = full_task()

    with caplog.at_level(logging.DEBUG):
        back = _round_trip(task)

    assert isinstance(back, CandidateTask)
    assert_same_types(task, back)
    assert isinstance(back.cv, MaskedCv)
    assert isinstance(back.occupation, OccupationRef)
    assert isinstance(back.confirmations, tuple)
    assert _bad_lines(caplog) == []


def test_a_pending_send_with_a_task_survives_the_checkpoint() -> None:
    send = Send("assess_candidate", full_task())

    back = _round_trip(send)

    assert isinstance(back, Send)
    assert back.node == "assess_candidate"
    assert_same_types(send.arg, back.arg)
    assert back == send


@pytest.mark.parametrize(
    "value",
    [
        ChatRequest(message_ref="msg-1", cv_ids=("a", "b")),
        Plan(intent="cv_skills", subtasks=("x",), source="llm"),
        InputStatus(status="ok"),
        ErrorEvent(code="c", node="plan", message="m", fatal=True),
        datetime(2026, 12, 14, 12, 0, tzinfo=UTC),
    ],
    ids=lambda value: type(value).__name__,
)
def test_small_values_come_back_equal_and_of_the_same_type(value: object) -> None:
    assert_same_types(value, _round_trip(value))


def test_the_equality_helper_does_see_a_tuple_that_became_a_list() -> None:
    """Why the types are compared: a plain dataclass loses its tuples in this version."""
    original = _PlainDataclass(parts=(1, 2))
    serde = JsonPlusSerializer(allowed_msgpack_modules=[(__name__, "_PlainDataclass")])

    back = serde.loads_typed(serde.dumps_typed(original))

    assert isinstance(back.parts, list)
    with pytest.raises(AssertionError):
        assert_same_types(original, back)


# --- AC-11: the list is strict ------------------------------------------------------------------


def test_a_type_that_is_not_in_the_list_is_not_restored(
    caplog: pytest.LogCaptureFixture,
) -> None:
    serde = checkpoint_serializer()
    assert _Stranger not in CHECKPOINT_TYPES

    with caplog.at_level(logging.DEBUG):
        back = serde.loads_typed(serde.dumps_typed(_Stranger(name="x", parts=(1,))))

    assert not isinstance(back, _Stranger)
    assert isinstance(back, dict)
    assert any("blocked deserialization" in line.lower() for line in _bad_lines(caplog))


def test_the_log_check_sees_both_kinds_of_warning_of_langgraph(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A control for AC-12: the default serializer logs the "unregistered type" line."""
    permissive = JsonPlusSerializer(allowed_msgpack_modules=True)

    with caplog.at_level(logging.DEBUG):
        permissive.loads_typed(permissive.dumps_typed(_Stranger(name="x", parts=())))

    assert any("unregistered type" in line.lower() for line in _bad_lines(caplog))


# --- AC-12: the walk over the types --------------------------------------------------------------


def test_the_walk_finds_types_through_every_kind_of_wrapper() -> None:
    found = referenced_types(_Walked, own_class(__name__))

    assert found == {_InRequired, _InAnnotated, _InOptional, _InList, _Mid, _Leaf, _Branch}


def test_the_walk_finds_a_type_that_is_only_inside_a_dict_of_tuples_of_a_nested_model() -> None:
    assert referenced_types(_Mid, own_class(__name__)) == {_Mid, _Leaf}


def test_the_walk_ignores_types_of_other_packages_and_literals() -> None:
    assert referenced_types(dict[str, datetime | None], own_class(__name__)) == set()


def test_every_own_type_the_state_can_hold_is_registered() -> None:
    """AC-12: else LangGraph only logs and hands back a raw dict."""
    reachable = referenced_types(AgentState, OWN) | referenced_types(CandidateTask, OWN)

    missing = sorted(cls.__qualname__ for cls in reachable - set(CHECKPOINT_TYPES))

    assert missing == []


def test_the_walk_of_the_real_state_reaches_the_deep_types() -> None:
    """Without this the check above could pass over an empty set."""
    reachable = referenced_types(AgentState, OWN)

    assert {
        ChatRequest,
        MaskedCv,
        OccupationRef,
        RagResult,
        RagTrace,
        RagAttempt,
        RagHit,
        QueryVariants,
        TraceEvent,
        LlmCallRecord,
        ServerError,
    } <= reachable
    assert CandidateTask not in reachable  # it is not part of the state, the walk adds it


# --- AC-12: interrupt and resume -----------------------------------------------------------------


async def test_the_state_after_an_interrupt_and_a_resume_equals_the_state_before(
    caplog: pytest.LogCaptureFixture,
) -> None:
    expected = full_state()
    received: list[object] = []

    async def seed(state: AgentState) -> dict[str, Any]:
        return {key: value for key, value in full_state().items() if key != "request"}

    async def ask(state: AgentState) -> dict[str, Any]:
        received.append(interrupt({"question": "Jóváhagyod?"}))
        return {}

    graph = StateGraph(AgentState)
    graph.add_node("seed", seed)
    graph.add_node("ask", ask)
    graph.add_edge(START, "seed")
    graph.add_edge("seed", "ask")
    graph.add_edge("ask", END)
    compiled = graph.compile(checkpointer=InMemorySaver(serde=checkpoint_serializer()))
    config: Any = {"configurable": {"thread_id": "t-05"}}

    with caplog.at_level(logging.DEBUG):
        await compiled.ainvoke({"request": expected["request"]}, config)
        paused = await compiled.aget_state(config)
        resumed = await compiled.ainvoke(Command(resume="approve"), config)
        finished = await compiled.aget_state(config)

    assert paused.next == ("ask",)
    assert_same_types(expected, dict(paused.values))
    assert received == ["approve"]
    assert finished.next == ()
    assert_same_types(expected, dict(resumed))
    assert_same_types(expected, dict(finished.values))
    assert _bad_lines(caplog) == []
