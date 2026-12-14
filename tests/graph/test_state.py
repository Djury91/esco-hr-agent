"""`AgentState` and its reducers (T-05, AC-1, AC-3, AC-4)."""

import asyncio
import copy
import itertools
import operator
import types
from typing import (
    Annotated,
    Any,
    NotRequired,
    Required,
    TypedDict,
    Union,
    get_args,
    get_origin,
    get_type_hints,
)

import pytest
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from support.graph_state import NOON, masked_cv, rag_result

from esco_hr_agent.domain import (
    Answer,
    ApprovalDecision,
    CandidateAssessment,
    CandidateTask,
    ChatRequest,
    Clarification,
    ErrorEvent,
    InputStatus,
    InterviewPack,
    MaskedCv,
    OccupationRef,
    PiiFinding,
    Plan,
    RunStatus,
    SendReceipt,
    candidate_alias,
)
from esco_hr_agent.graph.state import AgentState, merge_candidates
from esco_hr_agent.rag.state import RagResult, RagTrace
from esco_hr_agent.trace import TraceEvent

FIELDS: dict[str, Any] = {
    "request": ChatRequest,
    "masked_message": str,
    "masked_cvs": dict[str, MaskedCv],
    "pii_report": list[PiiFinding],
    "input_status": InputStatus,
    "plan": Plan,
    "occupation_rag": RagResult | None,
    "selected_occupation": OccupationRef | None,
    "clarification": Clarification | None,
    "candidates": list[CandidateAssessment],
    "interview": InterviewPack | None,
    "approval": ApprovalDecision | None,
    "sent": SendReceipt | None,
    "answer": Answer,
    "status": RunStatus,
    "trace": list[TraceEvent],
    "rag_traces": list[RagTrace],
    "errors": list[ErrorEvent],
}
REDUCED = {"candidates", "trace", "rag_traces", "errors"}


def _bare(hint: Any) -> Any:
    """The hint without `Required`, `NotRequired` and the metadata of `Annotated`."""
    while get_origin(hint) in (Required, NotRequired, Annotated):
        hint = get_args(hint)[0]
    return hint


def _metadata(hint: Any) -> tuple[Any, ...]:
    while get_origin(hint) in (Required, NotRequired):
        hint = get_args(hint)[0]
    return tuple(get_args(hint)[1:]) if get_origin(hint) is Annotated else ()


def _members(hint: Any) -> frozenset[Any]:
    """The members of a union (`X | None` and `Optional[X]` alike), or the hint itself."""
    if get_origin(hint) in (types.UnionType, Union):
        return frozenset(get_args(hint))
    return frozenset({hint})


# --- AC-1 -----------------------------------------------------------------------------------


def test_the_state_has_exactly_the_fields_of_design_5_1() -> None:
    hints = get_type_hints(AgentState, include_extras=True)

    assert set(hints) == set(FIELDS)


def test_only_the_request_is_required() -> None:
    assert AgentState.__required_keys__ == frozenset({"request"})
    assert AgentState.__optional_keys__ == frozenset(FIELDS) - {"request"}


@pytest.mark.parametrize("name", sorted(FIELDS))
def test_each_field_has_the_type_of_design_5_1(name: str) -> None:
    hint = _bare(get_type_hints(AgentState, include_extras=True)[name])

    if name == "status":
        assert set(get_args(hint)) == {
            "done",
            "no_result",
            "needs_input",
            "unavailable",
            "rejected",
        }
    else:
        assert _members(hint) == _members(FIELDS[name])


def test_a_state_with_only_the_request_is_valid_for_the_graph() -> None:
    graph = StateGraph(AgentState)
    graph.add_node("noop", lambda state: {})
    graph.add_edge(START, "noop")
    graph.add_edge("noop", END)

    compiled = graph.compile()

    assert "noop" in compiled.get_graph().nodes


# --- AC-4 -----------------------------------------------------------------------------------


def test_only_the_four_accumulating_fields_have_a_reducer() -> None:
    hints = get_type_hints(AgentState, include_extras=True)

    reduced = {name for name, hint in hints.items() if _metadata(hint)}

    assert reduced == REDUCED


@pytest.mark.parametrize("name", ["trace", "rag_traces", "errors"])
def test_the_append_fields_use_operator_add(name: str) -> None:
    hint = get_type_hints(AgentState, include_extras=True)[name]

    assert _metadata(hint) == (operator.add,)


def test_the_candidates_field_uses_the_merge_reducer() -> None:
    hint = get_type_hints(AgentState, include_extras=True)["candidates"]

    assert _metadata(hint) == (merge_candidates,)


def _event(node: str) -> TraceEvent:
    return TraceEvent(node=node, started_at=NOON, ended_at=NOON, elapsed_ms=0)


def _error(code: str) -> ErrorEvent:
    return ErrorEvent(code=code, node="n", message="m", fatal=False)


async def test_two_updates_of_the_append_fields_are_concatenated_in_order() -> None:
    """AC-4: the input counts as the first update, a node's update comes after it."""

    async def one(state: AgentState) -> dict[str, Any]:
        return {
            "trace": [_event("one")],
            "rag_traces": [RagTrace("a", "skill", "exact", (), ())],
            "errors": [_error("one")],
        }

    async def two(state: AgentState) -> dict[str, Any]:
        return {
            "trace": [_event("two-a"), _event("two-b")],
            "rag_traces": [RagTrace("b", "skill", "exact", (), ())],
            "errors": [_error("two")],
        }

    graph = StateGraph(AgentState)
    graph.add_node("one", one)
    graph.add_node("two", two)
    graph.add_edge(START, "one")
    graph.add_edge("one", "two")
    graph.add_edge("two", END)

    final = await graph.compile().ainvoke(
        {
            "request": ChatRequest(message_ref="m"),
            "trace": [_event("input")],
            "errors": [_error("input")],
        }
    )

    assert [e.node for e in final["trace"]] == ["input", "one", "two-a", "two-b"]
    assert [t.query for t in final["rag_traces"]] == ["a", "b"]
    assert [e.code for e in final["errors"]] == ["input", "one", "two"]


async def test_the_other_fields_are_overwritten_not_merged() -> None:
    async def one(state: AgentState) -> dict[str, Any]:
        return {
            "masked_message": "első",
            "masked_cvs": {"x": masked_cv("x")},
            "pii_report": [PiiFinding(kind="NÉV", placeholder="[NÉV_1]", source="message")],
            "occupation_rag": rag_result("exact"),
        }

    async def two(state: AgentState) -> dict[str, Any]:
        return {
            "masked_message": "második",
            "masked_cvs": {"y": masked_cv("y")},
            "pii_report": [],
            "occupation_rag": None,
        }

    graph = StateGraph(AgentState)
    graph.add_node("one", one)
    graph.add_node("two", two)
    graph.add_edge(START, "one")
    graph.add_edge("one", "two")
    graph.add_edge("two", END)

    final = await graph.compile().ainvoke({"request": ChatRequest(message_ref="m")})

    assert final["masked_message"] == "második"
    assert list(final["masked_cvs"]) == ["y"]
    assert final["pii_report"] == []
    assert final["occupation_rag"] is None


# --- AC-3: merge_candidates -----------------------------------------------------------------

# The ids sort the opposite way to the aliases: a merge that sorts by `cv_id` fails.
IDS = ["z-cv", "m-cv", "k-cv", "a-cv"]


def made(position: int, *, status: str = "ok", cv_id: str | None = None) -> CandidateAssessment:
    return CandidateAssessment.model_validate(
        {
            "cv_id": cv_id or IDS[position],
            "alias": candidate_alias(position),
            "status": status,
        }
    )


@pytest.mark.parametrize("count", [3, 4])
def test_the_result_does_not_depend_on_the_order_of_arrival(count: int) -> None:
    """AC-3: every order and every split between `left` and `right` gives the upload order."""
    expected = [made(position) for position in range(count)]

    for order in itertools.permutations(expected):
        for split in range(count + 1):
            result = merge_candidates(list(order[:split]), list(order[split:]))
            assert result == expected, f"order {[c.alias for c in order]} split {split}"


def test_the_order_follows_the_alias_and_not_the_cv_id() -> None:
    late_id_first = made(0)  # cv_id "z-cv", alias "A jelölt"

    result = merge_candidates([made(1)], [late_id_first])

    assert [c.alias for c in result] == ["A jelölt", "B jelölt"]
    assert [c.cv_id for c in result] == ["z-cv", "m-cv"]


def test_a_later_result_of_the_same_cv_wins() -> None:
    old = made(1, status="partial")
    new = made(1, status="ok")

    assert merge_candidates([made(0), old], [new]) == [made(0), new]
    assert merge_candidates([old], [new])[0].status == "ok"
    assert merge_candidates([new], [old])[0].status == "partial"


def test_a_repeat_inside_one_list_keeps_the_later_one_too() -> None:
    old = made(0, status="llm_error")
    new = made(0, status="ok")

    result = merge_candidates([], [old, made(1), new])

    assert result == [new, made(1)]


def test_a_cv_appears_once() -> None:
    result = merge_candidates([made(0), made(1)], [made(1), made(0), made(2)])

    assert [c.cv_id for c in result] == [IDS[0], IDS[1], IDS[2]]


def test_the_inputs_are_not_modified_and_the_result_is_a_new_list() -> None:
    left = [made(1), made(3), made(0)]
    right = [made(2), made(0, status="partial")]
    left_before, right_before = copy.copy(left), copy.copy(right)

    result = merge_candidates(left, right)

    assert left == left_before  # neither sorted nor reversed in place
    assert right == right_before
    assert [c.alias for c in left] == ["B jelölt", "D jelölt", "A jelölt"]
    assert result is not left
    assert result is not right
    result.clear()
    assert len(left) == 3
    assert len(right) == 2


def test_the_elements_are_the_same_objects_not_copies() -> None:
    first, second = made(0), made(1)

    result = merge_candidates([second], [first])

    assert result[0] is first
    assert result[1] is second


def test_empty_on_both_sides_is_empty() -> None:
    assert merge_candidates([], []) == []


def test_empty_on_one_side_gives_the_other_in_upload_order() -> None:
    items = [made(2), made(0), made(1)]

    assert merge_candidates([], items) == sorted(items, key=lambda c: c.alias)
    assert merge_candidates(items, []) == sorted(items, key=lambda c: c.alias)


class _Branch(TypedDict):
    position: int
    delay: float


async def test_as_the_reducer_of_a_graph_branches_in_reverse_order_still_give_upload_order() -> (
    None
):
    """AC-3 in a compiled graph: real `Send` branches, the first one finishes last."""
    finished: list[str] = []
    joined: list[list[str]] = []

    def fan_out(state: AgentState) -> list[Send]:
        delays = [0.12, 0.06, 0.0]
        return [Send("work", {"position": p, "delay": delays[p]}) for p in range(3)]

    async def work(state: _Branch) -> dict[str, Any]:
        await asyncio.sleep(state["delay"])
        assessment = made(state["position"])
        finished.append(assessment.alias)
        return {"candidates": [assessment]}

    async def join(state: AgentState) -> dict[str, Any]:
        joined.append([c.alias for c in state["candidates"]])
        return {}

    graph = StateGraph(AgentState)
    graph.add_node("work", work, input_schema=_Branch)
    graph.add_node("join", join)
    graph.add_conditional_edges(START, fan_out, ["work"])
    graph.add_edge("work", "join")
    graph.add_edge("join", END)

    final = await graph.compile().ainvoke({"request": ChatRequest(message_ref="m")})

    assert finished == ["C jelölt", "B jelölt", "A jelölt"], "the branches did not finish reversed"
    assert [c.alias for c in final["candidates"]] == ["A jelölt", "B jelölt", "C jelölt"]
    assert joined == [["A jelölt", "B jelölt", "C jelölt"]], "the next node ran more than once"


async def test_two_branches_for_the_same_cv_leave_one_candidate_in_a_graph() -> None:
    def fan_out(state: AgentState) -> list[Send]:
        return [
            Send("work", {"position": 0, "delay": 0.05}),
            Send("work", {"position": 0, "delay": 0.0}),
        ]

    async def work(state: _Branch) -> dict[str, Any]:
        await asyncio.sleep(state["delay"])
        status = "partial" if state["delay"] else "ok"
        return {"candidates": [made(state["position"], status=status)]}

    graph = StateGraph(AgentState)
    graph.add_node("work", work, input_schema=_Branch)
    graph.add_conditional_edges(START, fan_out, ["work"])
    graph.add_edge("work", END)

    final = await graph.compile().ainvoke({"request": ChatRequest(message_ref="m")})

    assert [c.cv_id for c in final["candidates"]] == [IDS[0]]


def test_no_field_of_a_candidate_task_is_a_field_of_the_state() -> None:
    """LangGraph makes a channel of every field of the `Send` input too (T-19), so a shared name
    would silently be one channel for two things."""
    assert set(CandidateTask.model_fields) & set(AgentState.__annotations__) == set()
