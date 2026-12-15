"""T-33 step B: erasing a session also erases what the outbox keeps of its candidates.

`erase_session` (the `DELETE` and the expiry job) stops the runs of the session and waits for them,
then calls `outbox.forget_candidates(<the CVs of the session>)` on a worker thread, and only then
lets the CV store forget the CVs: a letter that is still being written would put the address back
after the erase. Afterwards the address and the text of the letters of that session are in no file
of the server; the entry itself (subject, time, receipt) stays, and so do the letters of the other
sessions.

The "nothing that links to those CVs" of the work order is read as the card T-31 has it: the
address and the body go, the id of the (deleted) CV, the subject, the time and the receipt stay,
because the draft must still be sent only once.
"""

import asyncio
import threading
from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi.testclient import TestClient
from support.interview import MESSAGE, MESSAGE_B, QUESTIONS

from api.api_rig import World, bytes_below, running, runtime_of, wait_for
from api.interview_rig import (
    ADDRESS,
    BODY_PHRASE,
    OTHER_ADDRESS,
    Paused,
    approval_value,
    at_approval,
    at_today,
    interview_cv,
    interview_responses,
    outbox_entries,
    script_interview,
)
from api.run_rig import (
    StuckBackend,
    calm,
    new_session,
    resume,
    send,
    serving,
    thread_of,
    until,
    upload,
)


@dataclass
class Watch:
    """What happened to the stop of the runs, the outbox and the store, in order."""

    steps: list[str] = field(default_factory=list)
    loop_thread: int = 0
    forget_thread: int = 0
    forgotten: tuple[str, ...] = ()
    store_still_had_the_session: bool = False
    run_was_active: bool = True


def _watch(runtime: Any, session_id: str, thread_id: str | None = None) -> Watch:
    watch = Watch()
    real_stop = runtime.runs.stop_session
    real_forget = runtime.outbox.forget_candidates
    real_delete = runtime.store.delete_session

    async def stop(stopped: str) -> None:
        watch.loop_thread = threading.get_ident()
        await real_stop(stopped)
        watch.steps.append("stopped")

    def forget(cv_ids: Any) -> None:
        ids = tuple(cv_ids)
        watch.steps.append("forgot")
        watch.forget_thread = threading.get_ident()
        watch.forgotten = ids
        watch.store_still_had_the_session = (
            runtime.store.get_session(session_id, expired_too=True) is not None
        )
        watch.run_was_active = thread_id is not None and runtime.runs.is_active(thread_id)
        real_forget(ids)

    def delete(deleted: str) -> Any:
        watch.steps.append("deleted")
        return real_delete(deleted)

    runtime.runs.stop_session = stop
    runtime.outbox.forget_candidates = forget
    runtime.store.delete_session = delete
    return watch


def _cv_ids(client: TestClient, session_id: str) -> set[str]:
    session = runtime_of(client).store.get_session(session_id)
    assert session is not None
    return {cv.cv_id for cv in session.cvs}


def _sent(client: TestClient, offered: Paused) -> None:
    resume(client, offered.thread_id, approval_value(offered.draft_hash))


def test_the_erase_forgets_the_candidates_after_the_stop_and_before_the_store(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv("alfa"), interview_cv("beta", OTHER_ADDRESS)])
    with calm(world) as client:
        session_id = new_session(client)
        upload(client, session_id, interview_cv("alfa"))
        upload(client, session_id, interview_cv("beta", OTHER_ADDRESS))
        own = _cv_ids(client, session_id)
        assert len(own) == 2
        watch = _watch(runtime_of(client), session_id)

        assert client.delete(f"/v1/sessions/{session_id}").status_code == 204

        assert watch.steps == ["stopped", "forgot", "deleted"]
        assert set(watch.forgotten) == own and len(watch.forgotten) == 2
        assert watch.store_still_had_the_session
        assert watch.forget_thread != watch.loop_thread  # on a worker thread, not on the loop


def test_the_erase_of_a_session_with_a_sent_letter_keeps_only_the_receipt(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = at_approval(client)
        _sent(client, offered)
        (before,) = outbox_entries(client)
        listed = client.get("/v1/outbox").json()
        files = bytes_below(world.state_dir)
        assert ADDRESS.encode() in files and BODY_PHRASE.encode() in files  # the search can find

        assert client.delete(f"/v1/sessions/{offered.session_id}").status_code == 204

        (after,) = outbox_entries(client)
        assert (after.recipient, after.body) == ("", "")
        assert (after.outbox_id, after.draft_hash, after.subject) == (
            before.outbox_id,
            before.draft_hash,
            before.subject,
        )
        assert (after.slot_start, after.slot_end, after.sent_at) == (
            before.slot_start,
            before.slot_end,
            before.sent_at,
        )
        assert client.get("/v1/outbox").json() == listed
        files = bytes_below(world.state_dir)
        assert ADDRESS.encode() not in files
        assert BODY_PHRASE.encode() not in files


def test_the_erase_of_one_session_leaves_the_letters_of_the_other(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv("alfa"), interview_cv("beta", OTHER_ADDRESS)], runs=2)
    with calm(world) as client:
        mine = at_approval(client, interview_cv("alfa"))
        other = at_approval(client, interview_cv("beta", OTHER_ADDRESS))
        _sent(client, mine)
        _sent(client, other)

        assert client.delete(f"/v1/sessions/{mine.session_id}").status_code == 204

        first, second = outbox_entries(client)
        assert (first.recipient, first.body) == ("", "")
        assert second.recipient == OTHER_ADDRESS and second.body == other.body
        assert OTHER_ADDRESS.encode() in bytes_below(world.state_dir)
        assert ADDRESS.encode() not in bytes_below(world.state_dir)


def test_the_expiry_job_forgets_the_candidates_like_the_delete(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with running(world, poll_s=0.02) as client:
        offered = at_approval(client)
        _sent(client, offered)
        assert outbox_entries(client)[0].recipient == ADDRESS

        world.clock.advance(25)

        wait_for(lambda: outbox_entries(client)[0].recipient == "", "the job to forget the address")
        (entry,) = outbox_entries(client)
        assert entry.body == "" and entry.subject == offered.draft["subject"]
        # The outbox is the first step of the erase; the checkpoints and the session go after it,
        # so the files are read only when the last step (the session store) is done.
        store = runtime_of(client).store
        wait_for(
            lambda: store.get_session(offered.session_id, expired_too=True) is None,
            "the job to erase the whole session",
        )
        assert ADDRESS.encode() not in bytes_below(world.state_dir)
        assert BODY_PHRASE.encode() not in bytes_below(world.state_dir)


async def test_a_run_that_is_still_working_is_stopped_before_the_outbox_forgets(
    world: World,
) -> None:
    at_today(world)
    case = interview_cv()
    backend = StuckBackend(interview_responses([case]), stuck_on=QUESTIONS)
    world.backend = backend
    async with serving(world) as served:
        session_id = await served.session()
        await served.upload(session_id, case)
        running_message = served.post_message(session_id, MESSAGE)
        await until(lambda: backend.entered, "the question call to be in the model")
        thread_id = f"{session_id}:1"
        assert served.runtime.runs.is_active(thread_id)
        watch = _watch(served.runtime, session_id, thread_id)

        response = await served.http.delete(f"/v1/sessions/{session_id}")

        assert response.status_code == 204
        assert watch.steps == ["stopped", "forgot", "deleted"]
        assert not watch.run_was_active
        assert backend.cancelled == 1
        await running_message


async def test_an_erase_waits_for_a_send_that_is_already_writing(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Package review F1: a cancelled `to_thread` call keeps running. If the erase did not wait
    for the send, the row the send writes after `forget_candidates` would keep the address and
    the body of the letter after the session is gone."""
    at_today(world)
    case = interview_cv()
    script_interview(world, [case])
    async with serving(world) as served:
        session_id = await served.session()
        await served.upload(session_id, case)
        events = await served.message(session_id, MESSAGE)
        assert events[-1].name == "interrupt" and events[-1].data["type"] == "approval"
        thread_id = thread_of(events)
        draft_hash = str(events[-1].data["payload"]["draft"]["draft_hash"])
        outbox = served.runtime.outbox
        writing, release, written = threading.Event(), threading.Event(), threading.Event()
        write = outbox.write_after_approval

        def held_write(letter: Any) -> Any:
            writing.set()
            release.wait(10)
            try:
                return write(letter)
            finally:
                written.set()

        monkeypatch.setattr(outbox, "write_after_approval", held_write)
        approving = asyncio.create_task(
            served.http.post(f"/v1/runs/{thread_id}/resume", json=approval_value(draft_hash))
        )
        await until(writing.is_set, "the send to be inside the outbox write")
        erasing = asyncio.create_task(served.http.delete(f"/v1/sessions/{session_id}"))
        await asyncio.sleep(0.3)
        erase_waited = not erasing.done()
        release.set()
        assert (await asyncio.wait_for(erasing, 10)).status_code == 204
        assert await asyncio.to_thread(written.wait, 10)
        await asyncio.wait_for(approving, 10)

        assert erase_waited, "the erase returned while the send was still writing"
        (entry,) = outbox.list_entries()
        assert (entry.recipient, entry.body) == ("", "")
        assert ADDRESS.encode() not in bytes_below(world.state_dir)
        assert BODY_PHRASE.encode() not in bytes_below(world.state_dir)


def test_a_message_names_the_second_cv_and_the_erase_forgets_both(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv("alfa"), interview_cv("beta", OTHER_ADDRESS)])
    with calm(world) as client:
        session_id = new_session(client)
        upload(client, session_id, interview_cv("alfa"))
        upload(client, session_id, interview_cv("beta", OTHER_ADDRESS))
        events = send(client, session_id, MESSAGE_B)
        assert events[-1].name == "interrupt" and events[-1].data["type"] == "approval"
        assert events[-1].data["payload"]["alias"] == "B jelölt"
        watch = _watch(runtime_of(client), session_id)

        assert client.delete(f"/v1/sessions/{session_id}").status_code == 204

        assert len(watch.forgotten) == 2  # the CV that the interview did not read too
