"""T-23 AC-1, AC-2, AC-3, AC-4, AC-9, AC-10, AC-15: a message is one run, streamed as SSE.

The app runs over the mini world with the real graph, the real hybrid search over the mini index
and a scripted mock model. The paths: `MESSAGE` names the job ("szakács"), so the occupation is
taken without a question; `ASK` does not, so the run stops at the question of the five hits.
"""

import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient
from support.assess import S1
from support.esco import CASHIER, COOK, DEVELOPER, SHOP_ASSISTANT, WAITER
from support.graph import PLAN, plan_json

from api.api_rig import World, runtime_of
from api.run_rig import (
    MESSAGE,
    OCCUPATION_CHOICE,
    Event,
    calm,
    cook_cv,
    graph_values,
    names,
    new_session,
    nodes,
    only,
    option_uris,
    parse_sse,
    paused,
    plans_for,
    scripted,
    send,
    thread_of,
    upload,
)
from esco_hr_agent.api.deps import UNKNOWN_CV, ActiveRun
from esco_hr_agent.api.schemas import RunError
from esco_hr_agent.api.sse import PING, RunStream
from esco_hr_agent.domain import Confirmation
from esco_hr_agent.esco.links import esco_link
from esco_hr_agent.llm.mock import MockBackend

EMAIL = "dezso.teszt@example.org"
FIVE = {COOK, WAITER, DEVELOPER, SHOP_ASSISTANT, CASHIER}


def _match_world(world: World, *tags: str, times: int = 1) -> list[Any]:
    cases = [cook_cv(tag) for tag in tags]
    scripted(world, plans=plans_for("cv_match", times), cvs=cases)
    return cases


# --- AC-1: the body, the store, the request of the graph -----------------------------------------


def test_ac1_the_raw_message_goes_to_the_store_and_the_graph_gets_its_reference(
    world: World,
) -> None:
    scripted(world, plans=plans_for("job_profile"))
    message = f"{MESSAGE}, írj a {EMAIL} címre"
    with calm(world) as client:
        session_id = new_session(client)

        events = send(client, session_id, message)

        store = runtime_of(client).store
        (ref,) = store.get_session(session_id).message_refs  # type: ignore[union-attr]
        assert store.get_text(ref) == message
        request = graph_values(client, thread_of(events))["request"]
        assert (request.message_ref, request.session_id) == (ref, session_id)
        assert EMAIL not in repr(graph_values(client, thread_of(events)))
        assert events[-1].name == "final"


def test_ac1_the_cvs_default_to_all_of_the_session_and_the_rest_of_the_body_reaches_the_graph(
    world: World,
) -> None:
    cases = _match_world(world, "alfa", "beta", times=1)
    with calm(world) as client:
        session_id = new_session(client)
        first, second = (upload(client, session_id, case) for case in cases)
        store = runtime_of(client).store
        store.set_occupation(session_id, COOK)
        confirmation = Confirmation(
            cv_id=first, occupation_uri=COOK, skill_uri=S1, decision="has", line=2
        )
        store.set_confirmations(session_id, (confirmation,))

        everyone = send(client, session_id, intent_hint="cv_match")

        request = graph_values(client, thread_of(everyone))["request"]
        assert request.cv_ids == (first, second)  # all of them, in the order of the upload
        # the candidates come as they are ready, in no fixed order
        assert {e.data["candidate"]["cv_id"] for e in everyone if e.name == "candidate"} == {
            first,
            second,
        }
        assert request.session_occupation_uri == COOK
        assert request.confirmations == (confirmation,)
        assert request.intent_hint == "cv_match" and request.reselect is False

        options = {"interviewers": ["Interjúztató A", "Interjúztató B"], "duration_min": 45}
        named = send(
            client,
            session_id,
            cv_ids=[second, second],
            intent_hint="cv_match",
            interview_options=options,
        )

        request = graph_values(client, thread_of(named))["request"]
        assert request.cv_ids == (second,)  # named, and a repeated id counts once
        assert request.interview_options.duration_min == 45
        assert request.interview_options.interviewers == ("Interjúztató A", "Interjúztató B")
        assert [e.data["candidate"]["cv_id"] for e in named if e.name == "candidate"] == [second]


# --- AC-2: the events -------------------------------------------------------------------------


def test_ac2_a_cv_match_streams_every_kind_of_event_with_its_named_fields(world: World) -> None:
    cases = _match_world(world, "alfa", "beta")
    with calm(world) as client:
        session_id = new_session(client)
        for case in cases:
            upload(client, session_id, case)

        events = send(client, session_id)

    kinds = set(names(events))
    assert kinds == {"node_start", "node_end", "rag", "candidate", "final"}
    keys = {name: set(only_first(events, name).data) for name in kinds}
    assert keys == {
        "node_start": {"thread_id", "node", "parent"},
        "node_end": {
            "thread_id",
            "node",
            "parent",
            "elapsed_ms",
            "llm_calls",
            "prompt_tokens",
            "output_tokens",
            "retries",
        },
        "rag": {"thread_id", "query", "kind", "verdict", "attempts", "alias"},
        "candidate": {"thread_id", "candidate"},
        "final": {"thread_id", "status", "answer", "errors", "interview"},
    }
    assert len({event.data["thread_id"] for event in events}) == 1
    assert names(events)[-1] == "final"
    assert {e.data["candidate"]["alias"] for e in events if e.name == "candidate"} == {
        "A jelölt",
        "B jelölt",
    }
    searches = [e.data for e in events if e.name == "rag"]
    assert [search["kind"] for search in searches].count("occupation") == 1
    occupation = next(search for search in searches if search["kind"] == "occupation")
    assert occupation["verdict"] == "exact"
    hit = occupation["attempts"][0]["hits"][0]
    assert set(hit) == {"uri", "label", "lang", "cos"} and hit["uri"] == COOK


def test_t58_a_skill_search_names_the_candidate_and_the_occupation_search_none(
    world: World,
) -> None:
    cases = _match_world(world, "alfa", "beta")
    with calm(world) as client:
        session_id = new_session(client)
        for case in cases:
            upload(client, session_id, case)

        events = send(client, session_id)

    searches = [e.data for e in events if e.name == "rag"]
    occupation = [s for s in searches if s["kind"] == "occupation"]
    skills = [s for s in searches if s["kind"] == "skill"]
    assert [s["alias"] for s in occupation] == [None]
    assert skills, "the match made no skill search"
    assert {s["alias"] for s in skills} == {"A jelölt", "B jelölt"}
    # every search of a candidate comes before the candidate's own event
    order = [e.data.get("alias") or e.data.get("candidate", {}).get("alias") for e in events]
    for alias in ("A jelölt", "B jelölt"):
        seen = [n for n, e in enumerate(events) if e.name == "candidate" and order[n] == alias]
        assert all(
            n < seen[0] for n, e in enumerate(events) if e.name == "rag" and order[n] == alias
        )


def only_first(events: list[Event], name: str) -> Event:
    return next(event for event in events if event.name == name)


def test_ac2_node_end_carries_the_time_the_calls_the_tokens_and_the_retries(world: World) -> None:
    scripted(world, plans=plans_for("job_profile"))
    with calm(world) as client:
        session_id = new_session(client)

        events = send(client, session_id)

    plan_end = next(e.data for e in events if e.name == "node_end" and e.data["node"] == "plan")
    (call,) = plan_end["llm_calls"]
    assert call["prompt_name"] == PLAN
    assert plan_end["prompt_tokens"] == call["prompt_tokens"] > 0
    assert plan_end["output_tokens"] == call["output_tokens"] > 0
    assert plan_end["retries"] == 0
    assert isinstance(plan_end["elapsed_ms"], int)
    assert {"queue_ms", "duration_ms", "repaired", "cache_hit", "model", "digest"} <= set(call)
    # the steps of the RAG subgraph come under the node that called it
    inner = nodes(events, "node_start", parent="resolve_occupation")
    assert inner[:3] == ["formulate_query", "hybrid_retrieve", "grade"]
    assert nodes(events, "node_end", parent="resolve_occupation") == inner
    assert "formulate_query" not in nodes(events, "node_start")  # a main-graph event has no parent


def test_ac2_a_repaired_call_counts_as_a_retry(world: World) -> None:
    broken = "ez nem JSON"
    scripted(world, plans=[broken, plan_json("job_profile", "szakács")])
    with calm(world) as client:
        session_id = new_session(client)

        events = send(client, session_id)

    plan_end = next(e.data for e in events if e.name == "node_end" and e.data["node"] == "plan")
    assert len(plan_end["llm_calls"]) == 2
    assert plan_end["retries"] == 1


def test_ac2_a_silent_stream_gets_a_ping_line_and_ends_with_the_run() -> None:
    async def scenario() -> list[str]:
        run = ActiveRun("t:1", "t")
        chunks = aiter(RunStream(run, 0.01).body_iterator)
        seen = [str(await anext(chunks))]  # nothing was emitted: the wait ends in a ping
        run.emit(RunError(thread_id="t:1", code="x", message="y"))
        seen.append(str(await anext(chunks)))
        run.close()
        with pytest.raises(StopAsyncIteration):
            await anext(chunks)
        return seen

    seen = asyncio.run(scenario())

    assert seen[0] == PING == ": ping\n\n"
    assert seen[1].startswith("event: error\ndata: {")
    assert seen[1].endswith("\n\n")


def test_ac2_a_long_model_call_does_not_silence_the_stream(world: World) -> None:
    backend = MockBackend.from_responses(
        {PLAN: plans_for("job_profile"), "summary.v1": lambda _r: "A szakács foglalkozásról [1]."},
        delay_s=lambda request: 0.3 if request.prompt_name == PLAN else 0.0,
    )
    scripted(world, backend=backend)
    with calm(world, ping_s=0.02) as client:
        session_id = new_session(client)

        response = client.post(f"/v1/sessions/{session_id}/messages", json={"message": MESSAGE})

    assert response.text.count(": ping\n\n") >= 1
    assert parse_sse(response.text)[-1].name == "final"


# --- AC-3: the job profile ---------------------------------------------------------------------


def test_ac3_a_job_profile_streams_start_end_pairs_of_the_nodes_and_one_final(
    world: World,
) -> None:
    scripted(world, plans=plans_for("job_profile"))
    with calm(world) as client:
        session_id = new_session(client)

        events = send(client, session_id)

        state = graph_values(client, thread_of(events))
    order = ["guard_input", "plan", "resolve_occupation", "select_occupation", "compose_answer"]
    assert nodes(events, "node_start") == order
    assert nodes(events, "node_end") == order
    main = [
        (e.name, e.data["node"])
        for e in events
        if e.name in ("node_start", "node_end") and e.data["parent"] is None
    ]
    assert main == [(kind, node) for node in order for kind in ("node_start", "node_end")]
    assert names(events).count("final") == 1 and names(events)[-1] == "final"
    final = only(events, "final").data
    assert final["answer"]["text"] == state["answer"].text
    assert final["status"] == state["status"] == "done"
    assert COOK in {c["uri"] for c in final["answer"]["citations"]}
    # the UI opens the portal page; the concept URI itself is no page of the portal
    links = {c["uri"]: c["esco_link"] for c in final["answer"]["citations"]}
    assert links[COOK] == esco_link("occupation", COOK)
    assert final["errors"] == []


# --- AC-4: the question ------------------------------------------------------------------------


def test_ac4_without_an_exact_hit_the_stream_ends_with_the_question_and_the_run_pauses(
    world: World,
) -> None:
    scripted(world, plans=plans_for("job_profile"))
    with calm(world) as client:
        session_id = new_session(client)

        thread_id, events = paused(client, session_id)

        question = events[-1]
        assert question.name == "interrupt"
        assert set(question.data) == {"thread_id", "type", "payload"}
        assert question.data["type"] == OCCUPATION_CHOICE
        assert question.data["payload"]["allow_none"] is True
        assert len(question.data["payload"]["options"]) == 5
        assert set(option_uris(question)) == FIVE
        assert thread_id == f"{session_id}:1" == question.data["thread_id"]
        assert "final" not in names(events) and "error" not in names(events)
        view = client.get(f"/v1/runs/{thread_id}").json()
        assert view["state"] == "paused"


# --- AC-9: the hint ----------------------------------------------------------------------------


def test_ac9_a_valid_hint_plans_without_the_model(world: World) -> None:
    cases = [cook_cv("alfa")]
    backend = scripted(world, cvs=cases)  # no plan script: a call of the plan would fail
    with calm(world) as client:
        session_id = new_session(client)
        upload(client, session_id, cases[0])
        runtime_of(client).store.set_occupation(session_id, COOK)

        events = send(client, session_id, intent_hint="cv_match")

        assert events[-1].name == "final"
        assert PLAN not in [request.prompt_name for request in backend.calls]
        view = client.get(f"/v1/runs/{thread_of(events)}").json()
        assert view["plan"]["source"] == "hint" and view["plan"]["intent"] == "cv_match"
        assert view["trace"][1]["node"] == "plan" and view["trace"][1]["llm_calls"] == []


# --- AC-10: a failing node ---------------------------------------------------------------------


def test_ac10_an_exception_in_a_node_ends_the_stream_with_an_error_event(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    secret = "TITOK-kivétel-77"

    def explode(_request: object) -> str:
        raise RuntimeError(secret)

    scripted(world, plans=explode)
    with calm(world) as client:
        session_id = new_session(client)

        events = send(client, session_id)

        assert names(events)[-1] == "error" and names(events).count("error") == 1
        assert "final" not in names(events)
        error = events[-1].data
        assert set(error) == {"thread_id", "code", "message"} and error["code"] == "run_failed"
        assert nodes(events, "node_start") == ["guard_input", "plan"]  # the plan did not end
        assert secret not in "".join(str(event.data) for event in events)
        assert client.get(f"/v1/runs/{error['thread_id']}").json()["state"] == "failed"
        # the server is still fine after it
        assert client.get("/health").status_code == 200
    assert secret not in caplog.text


# --- AC-15: refusals before anything is stored ---------------------------------------------------


def _nothing_stored(client: TestClient, session_id: str) -> None:
    session = runtime_of(client).store.get_session(session_id)
    assert session is not None
    assert (session.message_refs, session.thread_count) == ((), 0)


def test_ac15_a_service_that_is_not_ready_is_503_with_the_reasons_and_stores_nothing(
    world: World,
) -> None:
    scripted(world, plans=plans_for("job_profile"))
    (world.index_dir / "catalogue.sqlite").unlink()
    with calm(world, ready=False) as client:
        session_id = new_session(client)

        response = client.post(f"/v1/sessions/{session_id}/messages", json={"message": MESSAGE})

        assert response.status_code == 503
        assert "katalógus" in response.json()["detail"]
        _nothing_stored(client, session_id)
        thread = runtime_of(client).store.next_thread_id(session_id)
        resumed = client.post(f"/v1/runs/{thread}/resume", json={"clarify": {"choice": COOK}})
        assert resumed.status_code == 503 and "katalógus" in resumed.json()["detail"]


INVALID_BODIES: list[object] = [
    {},
    {"message": ""},
    {"message": "   \n"},
    {"message": None},
    {"message": 5},
    {"message": MESSAGE, "extra": 1},
    {"message": MESSAGE, "cv_ids": "cv_1"},
    {"message": MESSAGE, "cv_ids": [1]},
    {"message": MESSAGE, "reselect": "yes"},
    {"message": MESSAGE, "interview_options": {"duration_min": "x"}},
    {"message": MESSAGE, "interview_options": {"nincs": 1}},
    [],
    "szöveg",
]
WRONG_HINTS = ("out_of_scope", "fordítás", "", 7, ["cv_match"])


def test_ac9_and_ac15_a_refused_request_is_answered_alike_and_stores_nothing(
    world: World,
) -> None:
    scripted(world, plans=plans_for("job_profile"))
    with calm(world) as client:
        mine, theirs = new_session(client), new_session(client)
        upload(client, mine, cook_cv("alfa"))
        foreign = upload(client, theirs, cook_cv("beta"))
        url = f"/v1/sessions/{mine}/messages"

        for body in INVALID_BODIES:  # AC-15: the shape of the body
            response = client.post(url, json=body)
            assert response.status_code == 422, body
            assert all(set(problem) == {"loc", "type"} for problem in response.json()["detail"])
        for hint in WRONG_HINTS:  # AC-9: `out_of_scope` is a verdict, not a request
            response = client.post(url, json={"message": MESSAGE, "intent_hint": hint})
            assert response.status_code == 422, hint
            assert response.json()["detail"][0]["loc"] == ["intent_hint"]
        not_json = client.post(
            url,
            content=b'{"message": "TITOK-nem-json',
            headers={"content-type": "application/json"},
        )
        assert not_json.status_code == 422 and "TITOK-nem-json" not in not_json.text
        # an unknown CV and the CV of another session are told apart by nobody
        answers = [
            client.post(url, json={"message": MESSAGE, "cv_ids": [cv_id]})
            for cv_id in (foreign, "cv_nincs_ilyen")
        ]
        assert [a.status_code for a in answers] == [422, 422]
        assert answers[0].json() == answers[1].json() == {"detail": UNKNOWN_CV}
        # a body over 1 MB, declared or streamed in chunks
        declared = client.post(url, json={"message": "a" * (1024 * 1024 + 1)})
        chunked = client.post(
            url,
            content=iter([b"x" * 600_000, b"x" * 600_000]),
            headers={"content-type": "application/json"},
        )
        assert (declared.status_code, chunked.status_code) == (413, 413)
        assert (
            client.post("/v1/sessions/nincs-ilyen/messages", json={"message": MESSAGE}).status_code
            == 404
        )
        _nothing_stored(client, mine)
        _nothing_stored(client, theirs)
