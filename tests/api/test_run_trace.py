"""T-23 AC-8, AC-12, AC-13: the trace of a run, what the session keeps, the loop guard.

`GET /v1/runs/{thread_id}` is what the load test and the evaluation read: the whole trace with the
numbers of every model call. The loop test replaces the graph with one that never ends; everything
else runs the real graph.
"""

from typing import Any, TypedDict

import pytest
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableConfig
from langgraph.graph import START, StateGraph
from support.esco import COOK
from support.graph import PLAN

from api.api_rig import World, runtime_of, wait_until_ready
from api.run_rig import (
    ASK,
    TITLE,
    calm,
    cook_cv,
    names,
    new_session,
    nodes,
    only,
    parse_sse,
    paused,
    plans_for,
    scripted,
    send,
    serving,
    stuck,
    thread_of,
    until,
    upload,
)
from esco_hr_agent.llm.base import LlmUnavailable

VIEW_KEYS = {
    "thread_id",
    "state",
    "status",
    "plan",
    "trace",
    "rag_traces",
    "errors",
    "model",
    "interrupt",
}
CALL_KEYS = {
    "prompt_name",
    "prompt_tokens",
    "output_tokens",
    "queue_ms",
    "duration_ms",
    "repaired",
    "cache_hit",
    "outcome",
    "model",
    "digest",
    "server_errors",
    "prompt_eval_duration",
    "eval_duration",
    "load_duration",
}


def _view(client: TestClient, thread_id: str) -> dict[str, Any]:
    response = client.get(f"/v1/runs/{thread_id}")
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


# --- AC-8 and AC-12: a finished run ------------------------------------------------------------


def test_ac8_and_ac12_a_finished_run_has_its_whole_trace_and_the_session_keeps_the_result(
    world: World,
) -> None:
    cases = [cook_cv("alfa"), cook_cv("beta")]
    scripted(world, plans=[*plans_for("cv_match"), LlmUnavailable("down")], cvs=cases)
    with calm(world) as client:
        session_id = new_session(client)
        first, second = (upload(client, session_id, case) for case in cases)
        thread_id = thread_of(send(client, session_id))

        view = _view(client, thread_id)

        assert set(view) == VIEW_KEYS
        assert (view["state"], view["status"], view["interrupt"]) == ("finished", "done", None)
        assert view["model"] == {"label": "mock", "digest": "mock"}
        assert [event["node"] for event in view["trace"]] == [
            "guard_input",
            "plan",
            "resolve_occupation",
            "select_occupation",
            "assess_candidate",
            "assess_candidate",
            "compose_answer",
        ]
        assert set(view["plan"]) == {
            "intent",
            "job_title",
            "target_candidate",
            "constraints",
            "subtasks",
            "source",
        }
        assert (view["plan"]["intent"], view["plan"]["job_title"]) == ("cv_match", TITLE)
        assert view["plan"]["source"] == "llm" and view["errors"] == []
        # what the load test reads: the numbers of every call, per node
        calls = [call for event in view["trace"] for call in event["llm_calls"]]
        assert {call["prompt_name"] for call in calls} == {PLAN, "extract_skills.v3"}
        assert all(set(call) == CALL_KEYS and call["prompt_tokens"] > 0 for call in calls)
        assert all(
            set(event) >= {"node", "started_at", "ended_at", "elapsed_ms"}
            for event in view["trace"]
        )
        searches = view["rag_traces"]
        assert searches[0]["kind"] == "occupation" and searches[0]["verdict"] == "exact"
        assert searches[0]["attempts"][0]["hits"][0]["uri"] == COOK
        assert {"query", "kind", "verdict", "attempts", "events"} == set(searches[0])
        assert [s["kind"] for s in searches].count("skill") >= 2

        # AC-12: the assessment of every CV in upload order, and the chosen occupation
        session = runtime_of(client).store.get_session(session_id)
        assert session is not None
        assert [a.cv_id for a in session.assessments] == [first, second]
        assert all(a.status == "ok" and a.gap is not None for a in session.assessments)
        assert session.occupation_uri == COOK

        # errors of the graph itself are shown: an unavailable model is a fatal error, not a crash
        down = send(client, session_id)
        view = _view(client, thread_of(down))
        assert [(e["code"], e["node"], e["fatal"]) for e in view["errors"]] == [
            ("llm_unavailable", "plan", True)
        ]
        assert (view["state"], view["status"]) == ("finished", "unavailable")
        assert only(down, "final").data["errors"][0]["code"] == "llm_unavailable"


def test_ac8_a_paused_run_shows_its_question(world: World) -> None:
    scripted(world, plans=plans_for("job_profile"))
    with calm(world) as client:
        session_id = new_session(client)
        thread_id, _ = paused(client, session_id)

        view = _view(client, thread_id)

        assert (view["state"], view["status"]) == ("paused", None)
        assert view["interrupt"]["type"] == "occupation_choice"
        assert len(view["interrupt"]["payload"]["options"]) == 5
        assert [event["node"] for event in view["trace"]] == [
            "guard_input",
            "plan",
            "resolve_occupation",
        ]


async def test_ac8_a_run_is_running_then_failed_when_cut_off_and_a_paused_one_survives_a_restart(
    world: World,
) -> None:
    backend = stuck(world, plans=plans_for("job_profile", 3))
    backend.let_through = 1  # the first plan call goes on to the question
    async with serving(world) as served:
        session_id = await served.session()
        waiting = thread_of(await served.message(session_id, ASK))
        working = served.post_message(session_id, ASK)
        await until(lambda: backend.entered, "the second run to be in the model call")
        thread_id = f"{session_id}:2"

        view = await served.run_view(thread_id)

        assert (view["state"], view["status"]) == ("running", None)
        assert (await served.run_view(waiting))["state"] == "paused"
        # the server stops with the run in flight
    assert (await working).status_code == 200  # its stream ended, with an event
    assert names(parse_sse((await working).text))[-1] == "error"

    scripted(world, plans=plans_for("job_profile", 1))
    async with serving(world) as served:
        assert (await served.run_view(thread_id))["state"] == "failed"
        assert (await served.run_view(waiting))["state"] == "paused"
        # a run that waited for an answer can still be answered after a restart
        answer = await served.http.post(
            f"/v1/runs/{waiting}/resume", json={"clarify": {"choice": COOK}}
        )
        assert answer.status_code == 200
        assert (await served.run_view(waiting))["state"] == "finished"


# --- AC-13: the loop guard -----------------------------------------------------------------------


class _Loop(TypedDict, total=False):
    request: Any
    count: int


def _endless_graph(limits: list[int], checkpointer: Any) -> Any:
    """A graph whose one node always goes back to itself; it records the limit it was given."""

    def spin(state: _Loop, config: RunnableConfig) -> dict[str, int]:
        limits.append(config["recursion_limit"])
        return {"count": state.get("count", 0) + 1}

    graph = StateGraph(_Loop)
    graph.add_node("spin", spin)
    graph.add_edge(START, "spin")
    graph.add_conditional_edges("spin", lambda _state: "spin", ["spin"])
    return graph.compile(checkpointer=checkpointer)


def test_ac13_a_graph_that_never_ends_stops_at_the_limit_with_an_error_event(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    limits: list[int] = []
    monkeypatch.setattr(
        "esco_hr_agent.api.runs.build_graph",
        lambda _deps, checkpointer: _endless_graph(limits, checkpointer),
    )
    scripted(world)
    with calm(world) as client:
        session_id = new_session(client)

        events = send(client, session_id)

        assert names(events)[-1] == "error" and names(events).count("error") == 1
        assert events[-1].data["code"] == "recursion_limit"
        assert set(events[-1].data["message"].split()) >= {"túl", "sok"}
        assert nodes(events, "node_start") == ["spin"] * len(limits)
        assert set(limits) == {25} and 20 < len(limits) <= 25
        assert _view(client, thread_of(events))["state"] == "failed"

    limits.clear()
    with TestClient(world.app(world.settings(recursion_limit=7), world.override())) as small:
        wait_until_ready(small)

        events = send(small, new_session(small))

        assert events[-1].data["code"] == "recursion_limit"
        assert set(limits) == {7} and len(limits) <= 7
