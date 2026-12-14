"""T-23 AC-5, AC-6, AC-7, AC-11: answering the question of a paused run.

The checks of the API come before the run is resumed, so a value that is refused never reaches the
checkpoint (the file is searched for it), and the thread keeps waiting for a good answer.
"""

import asyncio

from fastapi.testclient import TestClient
from support.esco import COOK, WAITER
from support.graph import SUMMARY

from api.api_rig import World, runtime_of
from api.run_rig import (
    ASK,
    MESSAGE,
    calm,
    cook_cv,
    graph_values,
    names,
    new_session,
    nodes,
    only,
    option_uris,
    paused,
    plans_for,
    resume,
    scripted,
    send,
    serving,
    state_bytes,
    stuck,
    thread_of,
    until,
    upload,
)
from esco_hr_agent.api.deps import UNKNOWN_RUN

NOT_OFFERED = "http://data.europa.eu/esco/occupation/TITOK-nem-felajanlott"


def _occupation(client: TestClient, session_id: str) -> str | None:
    return str(client.get(f"/v1/sessions/{session_id}").json()["occupation_uri"] or "") or None


def _state(client: TestClient, thread_id: str) -> str:
    return str(client.get(f"/v1/runs/{thread_id}").json()["state"])


# --- AC-5: a valid answer ---------------------------------------------------------------------


def test_ac5_a_valid_choice_finishes_the_run_and_the_session_remembers_it(world: World) -> None:
    scripted(world, plans=plans_for("job_profile", 2))
    with calm(world) as client:
        session_id = new_session(client)
        thread_id, _ = paused(client, session_id)

        events = resume(client, thread_id, {"clarify": {"choice": COOK}})

        assert names(events)[-1] == "final"
        final = only(events, "final").data
        assert final["status"] == "done" and COOK in {
            c["uri"] for c in final["answer"]["citations"]
        }
        assert {e.data["thread_id"] for e in events} == {thread_id}
        # the question is asked again from its first line: the node starts anew, the plan does not
        assert nodes(events, "node_start") == ["select_occupation", "compose_answer"]
        assert _occupation(client, session_id) == COOK
        assert _state(client, thread_id) == "finished"
        assert graph_values(client, thread_id)["selected_occupation"].uri == COOK

        # "none of these": an honest answer, and the earlier choice of the session stays
        second, _ = paused(client, session_id)
        none = resume(client, second, {"clarify": {"choice": "none"}})

        assert only(none, "final").data["status"] == "no_result"
        assert _occupation(client, session_id) == COOK


# --- AC-6: a refused value ---------------------------------------------------------------------

REFUSED: list[object] = [
    {"clarify": {"choice": NOT_OFFERED}},
    {"clarify": {"choice": ""}},
    {"clarify": {"choice": "None"}},
    {"clarify": {"choice": None}},
    {"clarify": {"choice": 5}},
    {"clarify": {"choice": [COOK]}},
    {"clarify": {}},
    {"clarify": {"choice": COOK, "TITOK-extra": 1}},
    {"clarify": None},
    {"clarify": "TITOK-szoveg"},
    {"clarify": [COOK]},
    {"clarify": 7},
    {"clarify": {"choice": COOK}, "approval": {"decision": "approve"}},
    {"approval": {"decision": "approve", "draft_hash": "TITOK-hash"}},
    {"approval": None},
    {"TITOK-kulcs": 1},
    {},
    [],
    ["TITOK-lista"],
    "TITOK-szoveg",
    None,
    5,
]


def test_ac6_a_refused_value_is_422_leaves_no_trace_and_the_run_keeps_waiting(
    world: World,
) -> None:
    scripted(world, plans=plans_for("job_profile"))
    with calm(world) as client:
        session_id = new_session(client)
        thread_id, question = paused(client, session_id)
        before = graph_values(client, thread_id)

        for value in REFUSED:
            response = client.post(f"/v1/runs/{thread_id}/resume", json=value)

            assert response.status_code == 422, value
            assert all(set(problem) == {"loc", "type"} for problem in response.json()["detail"])
            assert "TITOK" not in response.text
            assert _state(client, thread_id) == "paused"

        # nothing of the refused values was stored: the checkpoint holds no resume write at all
        assert b"TITOK" not in state_bytes(world.state_dir)
        assert graph_values(client, thread_id).keys() == before.keys()
        view = client.get(f"/v1/runs/{thread_id}").json()
        assert view["interrupt"]["type"] == "occupation_choice"
        assert [o["uri"] for o in view["interrupt"]["payload"]["options"]] == option_uris(
            question[-1]
        )

        events = resume(client, thread_id, {"clarify": {"choice": WAITER}})

        assert only(events, "final").data["status"] == "done"
        assert _occupation(client, session_id) == WAITER


def test_ac6_a_choice_is_checked_against_the_options_that_were_asked(world: World) -> None:
    scripted(world, plans=plans_for("job_profile"))
    with calm(world) as client:
        session_id = new_session(client)
        thread_id, _ = paused(client, session_id)

        response = client.post(
            f"/v1/runs/{thread_id}/resume", json={"clarify": {"choice": NOT_OFFERED}}
        )

        assert response.status_code == 422
        assert response.json() == {
            "detail": [{"loc": ["clarify", "choice"], "type": "not_offered"}]
        }


async def test_ac6_of_two_resumes_at_the_same_time_the_second_gets_409(world: World) -> None:
    backend = stuck(world, plans=plans_for("job_profile"), stuck_on=SUMMARY)
    async with serving(world) as served:
        session_id = await served.session()
        events = await served.message(session_id, ASK)
        thread_id = thread_of(events)
        body = {"clarify": {"choice": COOK}}

        first = asyncio.create_task(served.http.post(f"/v1/runs/{thread_id}/resume", json=body))
        await until(lambda: backend.entered, "the first resume to be in the model call")
        second = await served.http.post(f"/v1/runs/{thread_id}/resume", json=body)

        assert second.status_code == 409
        assert (await served.run_view(thread_id))["state"] == "running"
        backend.release.set()
        assert (await first).status_code == 200
        assert (await served.run_view(thread_id))["state"] == "finished"
        assert backend.cancelled == 0
        assert [c.prompt_name for c in backend.calls].count(SUMMARY) == 1


# --- AC-7: a thread that cannot be resumed ----------------------------------------------------


def test_ac7_an_unknown_deleted_or_expired_thread_is_404_and_a_finished_one_409(
    world: World,
) -> None:
    scripted(world, plans=plans_for("job_profile", 3))
    body = {"clarify": {"choice": COOK}}
    with calm(world, poll_s=3600) as client:
        session_id = new_session(client)
        thread_id, _ = paused(client, session_id)
        for unknown in (
            "nincs-ilyen:1",
            "nincs-ilyen",
            ":1",
            f"{session_id}:2",  # the session never started a second thread
            f"{session_id}:0",
            f"{session_id}:x",
            f"{session_id}:01",
        ):
            for call in (
                client.post(f"/v1/runs/{unknown}/resume", json=body),
                client.get(f"/v1/runs/{unknown}"),
            ):
                assert call.status_code == 404, unknown

        finished = resume(client, thread_id, body)
        assert names(finished)[-1] == "final"
        again = client.post(f"/v1/runs/{thread_id}/resume", json=body)
        assert again.status_code == 409
        assert _state(client, thread_id) == "finished"

        gone, _ = paused(client, session_id)
        assert client.delete(f"/v1/sessions/{session_id}").status_code == 204
        assert client.post(f"/v1/runs/{gone}/resume", json=body).status_code == 404
        assert client.get(f"/v1/runs/{gone}").status_code == 404
        assert client.post(f"/v1/runs/{gone}/resume", json=body).json()["detail"] == UNKNOWN_RUN

        old = new_session(client)
        waiting, _ = paused(client, old)
        world.clock.advance(25)
        assert client.post(f"/v1/runs/{waiting}/resume", json=body).status_code == 404
        assert client.get(f"/v1/runs/{waiting}").status_code == 404


def test_ac7_the_thread_of_one_session_is_not_reachable_with_the_id_of_another(
    world: World,
) -> None:
    scripted(world, plans=plans_for("job_profile", 3))
    body = {"clarify": {"choice": COOK}}
    with calm(world) as client:
        first, second = new_session(client), new_session(client)
        first_one, _ = paused(client, first)
        first_two, _ = paused(client, first)
        second_one, _ = paused(client, second)

        resume(client, second_one, body)

        # the run of the other session went on; these two keep waiting
        assert [_state(client, t) for t in (first_one, first_two)] == ["paused", "paused"]
        assert _occupation(client, first) is None and _occupation(client, second) == COOK
        # the second thread of the first session is no thread of the second session
        assert first_two.rpartition(":")[2] == "2"
        crossed = f"{second}:2"
        assert client.post(f"/v1/runs/{crossed}/resume", json=body).status_code == 404
        assert client.get(f"/v1/runs/{crossed}").status_code == 404
        assert [_state(client, t) for t in (first_one, first_two)] == ["paused", "paused"]


# --- AC-11: "módosítom" ------------------------------------------------------------------------


def test_ac11_reselect_opens_the_same_list_again_without_planning_with_the_model(
    world: World,
) -> None:
    backend = scripted(world, plans=plans_for("job_profile"))  # one plan: the first run only
    with calm(world) as client:
        session_id = new_session(client)
        first_thread, question = paused(client, session_id)
        resume(client, first_thread, {"clarify": {"choice": COOK}})
        assert _occupation(client, session_id) == COOK

        events = send(client, session_id, ASK, reselect=True)

        assert events[-1].name == "interrupt"
        assert set(option_uris(events[-1])) == set(option_uris(question[-1]))
        assert option_uris(events[-1])[0] == COOK  # the earlier choice heads the list
        view = client.get(f"/v1/runs/{thread_of(events)}").json()
        assert view["plan"]["source"] == "hint"
        assert view["state"] == "paused"
        assert [c.prompt_name for c in backend.calls].count("plan.v1") == 1

        new = resume(client, thread_of(events), {"clarify": {"choice": WAITER}})

        assert only(new, "final").data["status"] == "done"
        assert _occupation(client, session_id) == WAITER


def test_ac11_reselect_without_an_earlier_choice_is_422(world: World) -> None:
    scripted(world, plans=plans_for("job_profile"))
    with calm(world) as client:
        session_id = new_session(client)

        response = client.post(
            f"/v1/sessions/{session_id}/messages", json={"message": MESSAGE, "reselect": True}
        )

        assert response.status_code == 422
        assert response.json()["detail"] == [{"loc": ["reselect"], "type": "no_earlier_choice"}]
        session = runtime_of(client).store.get_session(session_id)
        assert session is not None and session.thread_count == 0


def test_ac11_a_cv_match_can_be_reselected_with_its_hint(world: World) -> None:
    case = cook_cv("alfa")
    scripted(world, plans=plans_for("job_profile"), cvs=[case])
    with calm(world) as client:
        session_id = new_session(client)
        cv_id = upload(client, session_id, case)
        first, _ = paused(client, session_id)
        resume(client, first, {"clarify": {"choice": COOK}})

        events = send(client, session_id, ASK, reselect=True, intent_hint="cv_match")
        question = events[-1]
        assert question.name == "interrupt"
        done = resume(client, thread_of(events), {"clarify": {"choice": COOK}})

        assert [e.name for e in done].count("candidate") == 1
        assert only(done, "final").data["status"] == "done"
        session = runtime_of(client).store.get_session(session_id)
        assert session is not None and [a.cv_id for a in session.assessments] == [cv_id]
