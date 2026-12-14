"""T-23 AC-14, AC-16, AC-17, AC-18: what stays inside, and who stops a run.

The runs here are held in the middle of a model call (`StuckBackend`), so a test acts exactly then:
it deletes the session, lets the session expire, drops the connection or stops the server, and
looks at what is left in the files and in the logs afterwards.
"""

import asyncio
import logging

import pytest
from support.assess import EXACT_S1, EXACT_S3, EXTRACT, case_of
from support.graph import PLAN, plan_json

from api.api_rig import World, runtime_of
from api.run_rig import (
    ASK,
    MESSAGE,
    TITLE,
    Event,
    calm,
    cook_cv,
    names,
    new_session,
    only,
    option_uris,
    parse_sse,
    plans_for,
    scripted,
    send,
    serving,
    state_bytes,
    stuck,
    thread_of,
    until,
    upload,
)
from esco_hr_agent.api.deps import RUN_BUSY, ActiveRun, RunRefused, RunRegistry
from esco_hr_agent.api.runs import RUN_STOPPED, start_run
from esco_hr_agent.api.schemas import StreamEvent
from esco_hr_agent.domain import ChatRequest

NAME = "Kiss Jolán"
EMAIL = "jolan.kiss@example.hu"
PHONE = "+36 30 555 0199"
SECRET = "TITOK-kivétel-Zs9x"
WORD = "ZEBRAKEKSZ"


def _ours(caplog: pytest.LogCaptureFixture) -> str:
    """The log lines of this server (the test client logs the address of its own requests)."""
    skipped = ("httpx", "httpcore")
    return "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith(skipped))


# --- AC-14: nothing raw leaves -----------------------------------------------------------------


def test_ac14_the_stream_the_trace_and_the_log_hold_no_raw_data_even_when_a_node_fails(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    case = case_of(
        "cv-alfa",
        "alfa",
        [EXACT_S1, EXACT_S3],
        extra_lines=[f"Név: {NAME}", f"Elérhetőség: {EMAIL}, {PHONE}"],
    )
    calls = {"plan": 0}

    def plan(_request: object) -> str:
        calls["plan"] += 1
        if calls["plan"] == 2:
            raise RuntimeError(f"{SECRET} {NAME} {EMAIL}")
        return plan_json("cv_match", TITLE)

    scripted(world, cvs=[case], plans=plan)
    message = f"{MESSAGE}. Név: {NAME}, e-mail: {EMAIL}, telefon: {PHONE}"
    with calm(world) as client:
        session_id = new_session(client)
        upload(client, session_id, case)
        seen: list[str] = []
        threads: list[str] = []

        for _ in range(2):  # a run that answers, and a run whose node raises
            response = client.post(f"/v1/sessions/{session_id}/messages", json={"message": message})
            events = parse_sse(response.text)
            thread_id = thread_of(events)
            threads.append(thread_id)
            seen += [response.text, client.get(f"/v1/runs/{thread_id}").text]

        assert [names(parse_sse(t))[-1] for t in seen[::2]] == ["final", "error"]
        # the premise: the checkpoint really holds the exception text, and the raw store the data
        files = state_bytes(world.state_dir)
        assert SECRET.encode() in files
        assert EMAIL.encode() in (world.state_dir / "cv_store.sqlite").read_bytes()
        assert EMAIL.encode() not in (world.state_dir / "checkpoints.sqlite").read_bytes()

        everything = "\n".join(seen)
        for marker in (NAME, "Jolán", EMAIL, PHONE, SECRET, "555 0199"):
            assert marker not in everything, marker
            assert marker not in _ours(caplog), marker
        for line in case.lines[1:]:  # no line of the CV leaves, only labels and line numbers
            assert line not in everything, line
        assert message not in everything
        secrets = [session_id, *threads]
        assert not [s for s in secrets if s in _ours(caplog)]  # the id is a key: never logged


# --- AC-16: the delete and the expiry stop a run first ------------------------------------------


async def test_ac16_a_delete_or_an_expiry_stops_the_run_and_waits_before_it_erases(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = stuck(world, plans=plans_for("job_profile", 2), stuck_calls=2)
    async with serving(world, poll_s=0.01) as served:  # the expiry job looks often
        runtime = served.runtime
        activity: list[bool] = []
        real_delete = runtime.checkpointer.adelete_thread

        async def watched(thread_id: str) -> None:
            activity.append(runtime.runs.is_active(thread_id))
            await real_delete(thread_id)

        monkeypatch.setattr(runtime.checkpointer, "adelete_thread", watched)
        gone: list[tuple[str, str]] = []
        for number, how in enumerate(("delete", "expire"), start=1):
            session_id = await served.session()
            call = served.post_message(session_id, f"{MESSAGE}. {WORD}{number}")
            thread_id = f"{session_id}:1"

            def entered(n: int = number) -> bool:
                return backend.entries == n

            def written(t: str = thread_id) -> bool:  # the premise: the run has written already
                return t.encode() in state_bytes(world.state_dir)

            await until(entered, "the run to be in the model call")
            await until(written, "the run to have written a checkpoint")

            if how == "delete":
                assert (await served.http.delete(f"/v1/sessions/{session_id}")).status_code == 204
            else:
                world.clock.advance(25)

                def erased(s: str = session_id) -> bool:
                    return not _kept(served, s)

                await until(erased, "the expiry job")

            ended = await asyncio.wait_for(call, 10)
            events = parse_sse(ended.text)
            assert names(events)[-1] == "error"
            assert only(events, "error").data["code"] == "run_stopped"
            assert backend.cancelled == number
            assert not runtime.runs.is_active(thread_id)
            gone.append((session_id, thread_id))

        assert activity == [False, False]  # the run had ended before its checkpoints were deleted
        data = state_bytes(world.state_dir)
        for session_id, thread_id in gone:
            assert session_id.encode() not in data and thread_id.encode() not in data
        assert WORD.encode() not in data
        for _, thread_id in gone:
            assert (await served.http.get(f"/v1/runs/{thread_id}")).status_code == 404


def _kept(served, session_id: str) -> bool:  # type: ignore[no-untyped-def]
    return served.runtime.store.get_session(session_id, expired_too=True) is not None


async def test_ac16_a_message_that_comes_in_the_middle_of_a_delete_is_404_and_leaves_nothing(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = scripted(world, plans=plans_for("job_profile", 2))
    async with serving(world) as served:
        session_id = await served.session()
        await served.message(session_id)
        plans = len(backend.calls)
        deleting, go_on = asyncio.Event(), asyncio.Event()
        real_delete = served.runtime.checkpointer.adelete_thread

        async def held(thread_id: str) -> None:
            deleting.set()
            await go_on.wait()
            await real_delete(thread_id)

        monkeypatch.setattr(served.runtime.checkpointer, "adelete_thread", held)
        delete = asyncio.create_task(served.http.delete(f"/v1/sessions/{session_id}"))
        await asyncio.wait_for(deleting.wait(), 10)

        late = await served.post_message(session_id, f"{MESSAGE}. {WORD}")

        assert late.status_code == 404
        go_on.set()
        assert (await asyncio.wait_for(delete, 10)).status_code == 204
        assert len(backend.calls) == plans
        data = state_bytes(world.state_dir)
        assert session_id.encode() not in data and WORD.encode() not in data


async def test_ac16_a_session_that_is_being_erased_starts_no_new_run() -> None:
    registry = RunRegistry()
    gate = asyncio.Event()

    async def work(run: ActiveRun) -> None:
        await gate.wait()

    run = registry.claim("s", "s:1")
    with registry.erasing("s"):
        with pytest.raises(RunRefused) as refused:
            registry.claim("s", "s:2")
        assert refused.value.reason == "session_gone"
        # a run claimed just before the erase began is refused its start, not let through
        with pytest.raises(RunRefused):
            registry.launch(run, work)
        assert registry.claim("other", "other:1").thread_id == "other:1"
    registry.launch(run, work)
    assert registry.is_active("s:1")

    stopping = asyncio.create_task(registry.stop_session("s"))
    await asyncio.sleep(0)
    assert not stopping.done() or (run.task is not None and run.task.done())
    await asyncio.wait_for(stopping, 5)

    assert run.task is not None and run.task.cancelled()
    assert not registry.is_active("s:1") and registry.is_active("other:1")


# --- the end of the stream -----------------------------------------------------------------------


async def test_the_run_is_over_when_its_last_event_goes_out(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A client may answer the question, or read the trace, the moment it sees the event: it must
    not get a 409 or `running` because the server is still tidying up."""
    stuck(world, plans=plans_for("job_profile", 3), stuck_calls=0)
    async with serving(world) as served:
        runs = served.runtime.runs
        seen: list[tuple[str, bool]] = []
        real_emit = ActiveRun.emit

        def emit(run: ActiveRun, event: StreamEvent) -> None:
            seen.append((event.name, runs.is_active(run.thread_id)))
            real_emit(run, event)

        monkeypatch.setattr(ActiveRun, "emit", emit)
        session_id = await served.session()
        question = await served.message(session_id, ASK)
        choice = {"clarify": {"choice": option_uris(question[-1])[0]}}
        await served.http.post(f"/v1/runs/{thread_of(question)}/resume", json=choice)

        async def broken(*_args: object) -> None:
            raise RuntimeError("a fault at the end")

        monkeypatch.setattr("esco_hr_agent.api.runs._finish", broken)
        await served.message(session_id)

    closing = [(name, active) for name, active in seen if name in ("interrupt", "final", "error")]
    assert closing == [("interrupt", False), ("final", False), ("error", False)]
    assert all(active for name, active in seen if name.startswith("node_"))


async def test_ac10_a_run_that_is_stopped_before_its_first_step_still_ends_its_stream(
    world: World,
) -> None:
    """The task is cancelled before it ever ran, so nothing inside it can close the queue."""
    backend = scripted(world, plans=plans_for("job_profile"))
    async with serving(world, ping_s=0.01) as served:
        runtime, session_id = served.runtime, await served.session()
        deps = runtime.readiness.deps
        assert deps is not None
        request = ChatRequest(message_ref="m", session_id=session_id)

        stream = start_run(runtime, deps, session_id, f"{session_id}:1", {"request": request})
        await runtime.runs.stop_session(session_id)  # no turn of the loop in between

        async def read() -> str:
            return "".join([str(chunk) async for chunk in stream.body_iterator])

        events = parse_sse(await asyncio.wait_for(read(), 5))
        assert [(e.name, e.data["code"], e.data["message"]) for e in events] == [
            ("error", "run_stopped", RUN_STOPPED)
        ]
        assert not runtime.runs.is_active(f"{session_id}:1")
        assert backend.calls == []


# --- one run at a time in a session ------------------------------------------------------------


async def test_a_second_message_during_a_run_is_409_and_leaves_nothing(world: World) -> None:
    """Two runs of a session would race for its occupation: the slower one, started earlier, would
    put the old choice back. Other sessions are not held up."""
    backend = stuck(world, plans=plans_for("job_profile", 3))
    async with serving(world) as served:
        session_id, other = await served.session(), await served.session()
        first = served.post_message(session_id)
        await until(lambda: backend.entered, "the first run to be in the model call")

        second = await asyncio.wait_for(served.post_message(session_id, f"{MESSAGE}. {WORD}"), 5)

        assert (second.status_code, second.json()) == (409, {"detail": RUN_BUSY})
        assert WORD.encode() not in state_bytes(world.state_dir)
        session = served.runtime.store.get_session(session_id)
        assert session is not None and session.thread_ids == (f"{session_id}:1",)

        elsewhere = served.post_message(other)
        await until(lambda: served.runtime.runs.is_active(f"{other}:1"), "the other session to run")
        backend.release.set()
        assert names(parse_sse((await first).text))[-1] == "final"
        assert names(parse_sse((await elsewhere).text))[-1] == "final"
        assert names(await served.message(session_id))[-1] == "final"


async def test_a_question_that_waits_is_not_a_run_but_its_answer_waits_for_the_running_one(
    world: World,
) -> None:
    backend = stuck(world, plans=plans_for("job_profile", 2))
    backend.let_through = 1
    async with serving(world) as served:
        session_id = await served.session()
        question = await served.message(session_id, ASK)
        path = f"/v1/runs/{thread_of(question)}/resume"
        choice = {"clarify": {"choice": option_uris(question[-1])[0]}}

        running = served.post_message(session_id)  # the open question does not refuse it
        await until(lambda: backend.entered, "the second message to be in the model call")
        refused = await asyncio.wait_for(served.http.post(path, json=choice), 5)
        assert refused.status_code == 409

        backend.release.set()
        assert names(parse_sse((await running).text))[-1] == "final"
        answered = await served.http.post(path, json=choice)  # the question is still open
        assert names(parse_sse(answered.text))[-1] == "final"


# --- AC-17: a dropped connection, the shutdown ---------------------------------------------------


async def test_ac17_a_dropped_connection_stops_the_run_and_frees_the_slot(world: World) -> None:
    backend = stuck(world, plans=plans_for("job_profile", 2))
    async with serving(world) as served:
        session_id = await served.session()
        call = served.raw_call(f"/v1/sessions/{session_id}/messages", {"message": MESSAGE})
        call.start()
        await until(lambda: backend.entered and "node_start" in call.text, "the run to be working")

        call.disconnect()

        await until(lambda: backend.cancelled == 1, "the model call to be cancelled")
        await call.finished()
        thread_id = f"{session_id}:1"
        await until(lambda: not served.runtime.runs.is_active(thread_id), "the task to end")
        assert (await served.run_view(thread_id))["state"] == "failed"
        # the slot of the model is free: the next call does not wait behind the dropped one
        events = await asyncio.wait_for(served.message(session_id), 10)
        assert names(events)[-1] == "final"


async def test_ac17_the_shutdown_stops_the_runs_that_are_still_going_and_waits_for_them(
    world: World,
) -> None:
    backend = stuck(world, plans=plans_for("job_profile"))
    async with serving(world) as served:
        session_id = await served.session()
        call = served.post_message(session_id)
        await until(lambda: backend.entered, "the run to be in the model call")
        runtime = served.runtime

    ended = await asyncio.wait_for(call, 10)
    assert backend.cancelled == 1
    assert names(parse_sse(ended.text))[-1] == "error"
    assert not runtime.runs.is_active(f"{session_id}:1")
    with pytest.raises(RunRefused):  # a request that still got in cannot start a run any more
        runtime.runs.claim(session_id, f"{session_id}:2")


# --- AC-18: the second message does not extract again -----------------------------------------


def test_ac18_the_second_message_of_the_session_makes_no_extraction_call(world: World) -> None:
    case = cook_cv("alfa")
    backend = scripted(world, plans=plans_for("cv_match", 2), cvs=[case])
    with calm(world) as client:
        session_id = new_session(client)
        upload(client, session_id, case)

        first = send(client, session_id)
        extractions = [c for c in backend.calls if c.prompt_name == EXTRACT]
        second = send(client, session_id)

        assert len(extractions) == 1
        assert len([c for c in backend.calls if c.prompt_name == EXTRACT]) == 1
        assert [c.prompt_name for c in backend.calls].count(PLAN) == 2
        assert _candidate(first) == _candidate(second)
        view = client.get(f"/v1/runs/{thread_of(second)}").json()
        assessed = next(e for e in view["trace"] if e["node"] == "assess_candidate")
        assert assessed["llm_calls"] and all(c["cache_hit"] for c in assessed["llm_calls"])
        # the sums of the event are the work of this run: an answer from the cache cost nothing
        assert _tokens(first)[0] > 0 and _tokens(first)[1] > 0
        assert _tokens(second) == (0, 0)
        assert runtime_of(client).store.get_session(session_id) is not None


def _tokens(events: list[Event]) -> tuple[int, int]:
    (end,) = [
        e.data for e in events if e.name == "node_end" and e.data["node"] == "assess_candidate"
    ]
    assert end["llm_calls"]  # the calls are listed either way, with their `cache_hit`
    return end["prompt_tokens"], end["output_tokens"]


def _candidate(events: list[Event]) -> object:
    return only(events, "candidate").data["candidate"]
