"""T-22 AC-2, AC-6, AC-11, AC-13: sessions, deleting them and the 24 hours.

The erasing tests look into the SQLite files too: a deleted text can stay in a free page or in
the write-ahead log, and the API alone would never show it.
"""

import hashlib
import logging
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Annotated, Any

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from api.api_rig import (
    World,
    bytes_below,
    on_app_loop,
    run_guard,
    running,
    runtime_of,
    wait_for,
)
from api.confirm_rig import Overlap
from esco_hr_agent.api.cv_store import CvStore, Session, StoredCv, UnknownSession
from esco_hr_agent.api.deps import owned_cv
from esco_hr_agent.domain import CandidateAssessment, Confirmation
from esco_hr_agent.extraction.cache import cache_key, session_scope
from esco_hr_agent.extraction.schemas import ExtractionResult
from esco_hr_agent.guards.cv_lines import build_masked_cv
from esco_hr_agent.llm.prompts import load_prompt

SKILL = "http://data.europa.eu/esco/skill/fixture-0001"
OCCUPATION = "http://data.europa.eu/esco/occupation/fixture-0001"
EMAIL = "jolan.kiss@example.hu"
CV_TEXT = "Kiss Jolán\nEmail: {email}\n{word} gyorsétterem, szakács, 3 év tapasztalat"
MESSAGE_TEXT = "Szakácsot keresek, {word}. Írjatok a(z) {email} címre."


def create_session(client: TestClient) -> str:
    return str(client.post("/v1/sessions").json()["session_id"])


def upload(client: TestClient, session_id: str, text: str) -> dict[str, object]:
    response = client.post(
        f"/v1/sessions/{session_id}/cvs", content=text, headers={"content-type": "text/plain"}
    )
    assert response.status_code == 201
    return dict(response.json())


# AC-2: create


def test_a_new_session_has_an_id_nobody_can_guess(app_client: TestClient) -> None:
    first = app_client.post("/v1/sessions")
    second = app_client.post("/v1/sessions")

    assert first.status_code == 201
    assert set(first.json()) == {"session_id"}
    ids = {first.json()["session_id"], second.json()["session_id"]}
    assert len(ids) == 2
    assert all(len(session_id) >= 40 for session_id in ids)


def test_the_session_id_never_reaches_a_log_line(
    app_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    session_id = create_session(app_client)

    upload(app_client, session_id, "szöveg")
    app_client.get(f"/v1/sessions/{session_id}")
    app_client.get("/v1/sessions/nincs-ilyen")
    app_client.delete(f"/v1/sessions/{session_id}")

    ours = [r for r in caplog.records if not r.name.startswith(("httpx", "httpcore"))]
    assert all(session_id not in r.getMessage() for r in ours)
    assert all(session_id not in str(r.args) for r in ours)


# AC-6


def test_an_unknown_session_is_404_everywhere(app_client: TestClient) -> None:
    for response in (
        app_client.get("/v1/sessions/nincs-ilyen"),
        app_client.delete("/v1/sessions/nincs-ilyen"),
        app_client.post("/v1/sessions/nincs-ilyen/cvs", content="x"),
    ):
        assert response.status_code == 404


def test_a_deleted_session_is_404(app_client: TestClient) -> None:
    session_id = create_session(app_client)

    assert app_client.delete(f"/v1/sessions/{session_id}").status_code == 204
    assert app_client.get(f"/v1/sessions/{session_id}").status_code == 404
    assert app_client.delete(f"/v1/sessions/{session_id}").status_code == 404


def test_an_expired_session_is_404_before_the_job_even_runs(world: World) -> None:
    with running(world, poll_s=3600) as client:
        session_id = create_session(client)
        created = world.clock.now
        world.clock.now = created + 24 * 3600 - 1
        assert client.get(f"/v1/sessions/{session_id}").status_code == 200

        world.clock.now = created + 24 * 3600

        assert client.get(f"/v1/sessions/{session_id}").status_code == 404
        assert client.post(f"/v1/sessions/{session_id}/cvs", content="x").status_code == 404


def test_the_cv_of_another_session_is_404_like_an_unknown_one(world: World) -> None:
    app = world.app()

    def probe(cv: Annotated[StoredCv, Depends(owned_cv)]) -> dict[str, str]:
        return {"cv_id": cv.cv_id}

    app.add_api_route("/_probe/{session_id}/cvs/{cv_id}", probe)
    with TestClient(app) as client:
        mine, theirs = create_session(client), create_session(client)
        upload(client, mine, "az enyém")
        cv_id = str(upload(client, theirs, "az övé")["cv_id"])

        own = client.get(f"/_probe/{theirs}/cvs/{cv_id}")
        foreign = client.get(f"/_probe/{mine}/cvs/{cv_id}")
        unknown = client.get(f"/_probe/{mine}/cvs/cv_nincs")

    assert (own.status_code, own.json()) == (200, {"cv_id": cv_id})
    assert foreign.status_code == unknown.status_code == 404
    assert foreign.json() == unknown.json()


# AC-13


def test_the_summary_has_the_aliases_and_hashes_but_no_text(app_client: TestClient) -> None:
    session_id = create_session(app_client)
    first = CV_TEXT.format(email=EMAIL, word="ELSO")
    second = CV_TEXT.format(email="mas@example.hu", word="MASODIK") + "\n "
    upload(app_client, session_id, first)
    upload(app_client, session_id, second)
    runtime_of(app_client).store.set_occupation(session_id, OCCUPATION)

    response = app_client.get(f"/v1/sessions/{session_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["session_id"] == session_id
    assert body["occupation_uri"] == OCCUPATION
    assert [(cv["alias"], cv["sha256"]) for cv in body["cvs"]] == [
        ("A jelölt", hashlib.sha256(first.encode()).hexdigest()),
        ("B jelölt", hashlib.sha256(second.encode()).hexdigest()),
    ]
    assert all(set(cv) == {"cv_id", "alias", "sha256"} for cv in body["cvs"])
    assert "ELSO" not in response.text
    assert EMAIL not in response.text


# AC-2 and AC-11: one erasing for the delete and for the expiry


@dataclass
class Seeded:
    """What a session holds, and the words that must be gone from the files afterwards."""

    session_id: str
    cv_id: str
    message_ref: str
    threads: list[str]
    key: str
    word: str

    @property
    def email(self) -> str:
        return f"{self.word.lower()}@example.hu"


def seed(client: TestClient, word: str) -> Seeded:
    """A session with a CV, a message, a choice, a confirmation, an assessment, a cache entry and
    two checkpointed runs."""
    runtime = runtime_of(client)
    session_id = create_session(client)
    email = f"{word.lower()}@example.hu"
    cv_id = str(upload(client, session_id, CV_TEXT.format(email=email, word=word))["cv_id"])
    message_ref = runtime.store.add_message(
        session_id, MESSAGE_TEXT.format(word=f"{word}-UZENET", email=email)
    )
    runtime.store.set_occupation(session_id, OCCUPATION)
    runtime.store.set_confirmations(
        session_id,
        (Confirmation(cv_id=cv_id, occupation_uri=OCCUPATION, skill_uri=SKILL, decision="has"),),
    )
    runtime.store.put_assessment(
        session_id, CandidateAssessment(cv_id=cv_id, alias="A jelölt", status="ok")
    )
    key = cache_key(build_masked_cv(cv_id, "egy sor", {}), load_prompt("extract_skills", 3), "mock")
    result = ExtractionResult(status="ok", mentions=(), unread_lines=(), drops={}, calls=())
    runtime.cache.put(key, result, scope=session_scope(session_id))
    threads = [run_guard(client, session_id, message_ref, (cv_id,)) for _ in range(2)]
    return Seeded(session_id, cv_id, message_ref, threads, key, word)


def checkpoint_exists(client: TestClient, thread: str) -> bool:
    runtime = runtime_of(client)

    async def look() -> bool:
        config = {"configurable": {"thread_id": thread}}
        return await runtime.checkpointer.aget_tuple(config) is not None  # type: ignore[arg-type]

    return on_app_loop(client, look)


def text_is_kept(client: TestClient, ref: str) -> bool:
    try:
        runtime_of(client).store.get_text(ref)
    except KeyError:
        return False
    return True


def files_hold(world: World, text: str) -> bool:
    return text.encode() in bytes_below(world.state_dir)


def assert_present(client: TestClient, world: World, seeded: Seeded) -> None:
    runtime = runtime_of(client)
    assert text_is_kept(client, seeded.cv_id)
    assert text_is_kept(client, seeded.message_ref)
    assert runtime.cache.get(seeded.key, scope=session_scope(seeded.session_id)) is not None
    assert all(checkpoint_exists(client, thread) for thread in seeded.threads)
    assert files_hold(world, seeded.email)
    assert files_hold(world, f"{seeded.word}-UZENET")
    assert files_hold(world, seeded.word)


def assert_erased(client: TestClient, world: World, seeded: Seeded) -> None:
    runtime = runtime_of(client)
    assert runtime.store.get_session(seeded.session_id) is None
    assert not text_is_kept(client, seeded.cv_id)
    assert not text_is_kept(client, seeded.message_ref)
    assert runtime.cache.get(seeded.key, scope=session_scope(seeded.session_id)) is None
    assert not any(checkpoint_exists(client, thread) for thread in seeded.threads)
    assert not files_hold(world, seeded.word)
    assert not files_hold(world, f"{seeded.word}-UZENET")
    assert not files_hold(world, seeded.email)


def test_the_raw_text_is_in_the_store_and_the_checkpoint_has_the_masked_one_only(
    world: World, app_client: TestClient
) -> None:
    seeded = seed(app_client, "ZEBRAKEKSZ")
    files = world.state_dir

    checkpoints = b"".join(p.read_bytes() for p in files.glob("checkpoints.sqlite*"))
    store = b"".join(p.read_bytes() for p in files.glob("cv_store.sqlite*"))

    assert b"ZEBRAKEKSZ-UZENET" in checkpoints
    assert seeded.email.encode() not in checkpoints
    assert "Kiss Jolán".encode() not in checkpoints
    assert seeded.email.encode() in store
    assert runtime_of(app_client).store.resolve_contact(seeded.cv_id) == seeded.email


def test_delete_removes_everything_and_leaves_the_other_session(
    world: World, app_client: TestClient
) -> None:
    mine = seed(app_client, "ZEBRAKEKSZ")
    other = seed(app_client, "PINGVINKEKSZ")
    assert_present(app_client, world, mine)

    response = app_client.delete(f"/v1/sessions/{mine.session_id}")

    assert response.status_code == 204
    assert_erased(app_client, world, mine)
    assert text_is_kept(app_client, other.cv_id)
    assert all(checkpoint_exists(app_client, thread) for thread in other.threads)
    assert files_hold(world, "PINGVINKEKSZ-UZENET")


def test_the_expiry_job_removes_everything_like_the_delete(world: World) -> None:
    with running(world) as client:
        old = seed(client, "ZEBRAKEKSZ")
        world.clock.advance(12)
        young = seed(client, "PINGVINKEKSZ")
        assert_present(client, world, old)

        world.clock.advance(12.5)

        wait_for(lambda: not text_is_kept(client, old.cv_id), "the job to remove the session")
        assert_erased(client, world, old)
        assert text_is_kept(client, young.cv_id)
        assert client.get(f"/v1/sessions/{young.session_id}").status_code == 200
        assert files_hold(world, "PINGVINKEKSZ-UZENET")


def test_a_session_lives_through_a_restart_and_expires_after_it(world: World) -> None:
    with running(world) as client:
        session_id = create_session(client)
        cv_id = str(
            upload(client, session_id, CV_TEXT.format(email=EMAIL, word="ZEBRAKEKSZ"))["cv_id"]
        )
        runtime_of(client).store.set_occupation(session_id, OCCUPATION)

    with running(world) as client:
        body = client.get(f"/v1/sessions/{session_id}").json()
        assert [cv["cv_id"] for cv in body["cvs"]] == [cv_id]
        assert body["occupation_uri"] == OCCUPATION
        assert EMAIL in runtime_of(client).store.get_text(cv_id)

        world.clock.advance(25)

        wait_for(lambda: not text_is_kept(client, cv_id), "the job to remove the old session")
        assert not files_hold(world, "ZEBRAKEKSZ")


def test_one_session_that_cannot_be_erased_does_not_stop_the_expiry_job(
    world: World, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    with running(world) as client:
        stuck, other = seed(client, "ZEBRAKEKSZ"), seed(client, "PINGVINKEKSZ")
        checkpointer = runtime_of(client).checkpointer
        real_delete = checkpointer.adelete_thread

        async def failing(thread_id: str) -> None:
            if thread_id in stuck.threads:
                raise OSError(f"részlet: {thread_id}")
            await real_delete(thread_id)

        monkeypatch.setattr(checkpointer, "adelete_thread", failing)
        world.clock.advance(25)

        wait_for(lambda: not text_is_kept(client, other.cv_id), "the other session to be removed")
        assert text_is_kept(client, stuck.cv_id)
        monkeypatch.undo()
        wait_for(lambda: not text_is_kept(client, stuck.cv_id), "the next round to remove it")
        assert_erased(client, world, stuck)

    lines = [r.getMessage() for r in caplog.records if "expiry_failed" in r.getMessage()]
    assert set(lines) == {"expiry_failed: OSError"}


def test_a_delete_that_cannot_empty_the_checkpoint_log_fails_and_can_be_repeated(
    world: World,
) -> None:
    """Another reader of the file (a backup, a viewer) keeps the log, and the log has the rows."""
    with running(world) as client:
        mine = seed(client, "ZEBRAKEKSZ")
        saver = runtime_of(client).checkpointer

        async def do_not_wait() -> None:
            await saver.conn.execute("PRAGMA busy_timeout=0")

        on_app_loop(client, do_not_wait)
        reader = sqlite3.connect(world.state_dir / "checkpoints.sqlite")
        try:
            reader.execute("BEGIN")
            reader.execute("SELECT count(*) FROM checkpoints").fetchone()
            blocked = client.delete(f"/v1/sessions/{mine.session_id}")
        finally:
            reader.close()
        repeated = client.delete(f"/v1/sessions/{mine.session_id}")

        assert blocked.status_code == 500
        assert repeated.status_code == 204
        assert_erased(client, world, mine)


# The store alone


class _NoCommit:
    """A connection whose transactions fail at the end, as on a full disk."""

    def __init__(self, real: sqlite3.Connection) -> None:
        self._real = real

    def __enter__(self) -> None:
        self._real.__enter__()

    def __exit__(self, *_error: object) -> None:
        self._real.rollback()
        raise sqlite3.OperationalError("database or disk is full")

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


def test_a_session_that_could_not_be_written_is_not_in_memory_either(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = CvStore(world.state_dir / "cv_store.sqlite", ttl_hours=24, clock=world.clock)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(store, "_connection", _NoCommit(store._connection))
            with pytest.raises(sqlite3.OperationalError):
                store.create_session()
        world.clock.advance(25)

        assert store.expired_ids() == []
    finally:
        store.close()


def test_the_contact_is_the_first_address_of_the_cv(world: World) -> None:
    """The one that became `[EMAIL_1]`; the invitation goes there."""
    store = CvStore(world.state_dir / "cv_store.sqlite", ttl_hours=24, clock=world.clock)
    try:
        session = store.create_session()
        text = "Kiss Jolán\nzoltan.elso@example.hu\nReferencia: anna.masodik@example.hu"
        with_two = store.add_cv(session.session_id, text, "0", limit=5)
        with_none = store.add_cv(session.session_id, "Kiss Jolán\nSzakács", "1", limit=5)

        assert store.resolve_contact(with_two.cv_id) == "zoltan.elso@example.hu"
        assert store.resolve_contact(with_none.cv_id) is None
    finally:
        store.close()


# T-24 AC-16: merging decisions into the session, under the lock of the store

OTHER_OCCUPATION = "http://data.europa.eu/esco/occupation/fixture-0002"
OTHER_SKILL = "http://data.europa.eu/esco/skill/fixture-0002"


def _decision(cv_id: str, skill: str, decision: str, occupation: str = OCCUPATION) -> Confirmation:
    line = 2 if decision == "has" else None
    return Confirmation(
        cv_id=cv_id,
        occupation_uri=occupation,
        skill_uri=skill,
        decision=decision,  # type: ignore[arg-type]
        line=line,
    )


def test_t24_ac16_a_merge_replaces_by_key_and_keeps_every_other_decision(world: World) -> None:
    store = CvStore(world.state_dir / "cv_store.sqlite", ttl_hours=24, clock=world.clock)
    try:
        session = store.create_session()
        sid = session.session_id
        cv_id = store.add_cv(sid, "Szakács", "0", limit=5).cv_id
        other_cv = store.add_cv(sid, "Pincér", "1", limit=5).cv_id
        store.set_occupation(sid, OCCUPATION)
        store.put_assessment(sid, CandidateAssessment(cv_id=cv_id, alias="A jelölt", status="ok"))
        old = _decision(cv_id, SKILL, "has")
        kept = [
            _decision(cv_id, OTHER_SKILL, "has_not"),  # another skill
            _decision(other_cv, SKILL, "has_not"),  # another CV
            _decision(cv_id, SKILL, "has_not", OTHER_OCCUPATION),  # another occupation
        ]
        store.set_confirmations(sid, (old, *kept))
        before = store.get_session(sid)
        assert before is not None
        new = _decision(cv_id, SKILL, "has_not")

        merged = store.merge_confirmations(sid, (new,))

        assert isinstance(merged, Session)
        assert len(merged.confirmations) == 4
        assert set(merged.confirmations) == {new, *kept}
        assert merged == store.get_session(sid)
        # nothing but the confirmations moved
        assert merged == Session(
            session_id=before.session_id,
            created_at=before.created_at,
            cvs=before.cvs,
            occupation_uri=OCCUPATION,
            confirmations=merged.confirmations,
            assessments=before.assessments,
            thread_count=before.thread_count,
            message_refs=before.message_refs,
        )
    finally:
        store.close()


def test_t24_ac16_a_merge_of_new_keys_adds_to_what_is_there_and_nothing_changes_for_no_items(
    world: World,
) -> None:
    store = CvStore(world.state_dir / "cv_store.sqlite", ttl_hours=24, clock=world.clock)
    try:
        sid = store.create_session().session_id
        cv_id = store.add_cv(sid, "Szakács", "0", limit=5).cv_id
        first, second = _decision(cv_id, SKILL, "has"), _decision(cv_id, OTHER_SKILL, "has_not")

        store.merge_confirmations(sid, (first,))
        merged = store.merge_confirmations(sid, (second,))
        unchanged = store.merge_confirmations(sid, ())

        assert set(merged.confirmations) == {first, second}
        assert unchanged == merged
    finally:
        store.close()


def test_t24_ac16_a_merge_is_written_to_the_file(world: World) -> None:
    path = world.state_dir / "cv_store.sqlite"
    store = CvStore(path, ttl_hours=24, clock=world.clock)
    try:
        sid = store.create_session().session_id
        cv_id = store.add_cv(sid, "Szakács", "0", limit=5).cv_id
        kept = _decision(cv_id, SKILL, "has")
        store.merge_confirmations(sid, (kept,))
    finally:
        store.close()

    reopened = CvStore(path, ttl_hours=24, clock=world.clock)
    try:
        session = reopened.get_session(sid)
        assert session is not None and session.confirmations == (kept,)
    finally:
        reopened.close()


def test_t24_ac16_a_merge_into_an_unknown_or_expired_session_raises_unknown_session(
    world: World,
) -> None:
    store = CvStore(world.state_dir / "cv_store.sqlite", ttl_hours=24, clock=world.clock)
    try:
        sid = store.create_session().session_id
        cv_id = store.add_cv(sid, "Szakács", "0", limit=5).cv_id
        item = _decision(cv_id, SKILL, "has")

        with pytest.raises(UnknownSession):
            store.merge_confirmations("nincs-ilyen", (item,))
        world.clock.advance(25)
        with pytest.raises(UnknownSession):
            store.merge_confirmations(sid, (item,))
        assert store.get_session(sid, expired_too=True) is not None
        stored = store.get_session(sid, expired_too=True)
        assert stored is not None and stored.confirmations == ()  # nothing slipped in
    finally:
        store.close()


def test_t24_ac16_a_merge_that_cannot_be_written_changes_nothing_in_memory(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = CvStore(world.state_dir / "cv_store.sqlite", ttl_hours=24, clock=world.clock)
    try:
        sid = store.create_session().session_id
        cv_id = store.add_cv(sid, "Szakács", "0", limit=5).cv_id
        kept = _decision(cv_id, SKILL, "has")
        store.merge_confirmations(sid, (kept,))
        with monkeypatch.context() as patch:
            patch.setattr(store, "_connection", _NoCommit(store._connection))
            with pytest.raises(sqlite3.OperationalError):
                store.merge_confirmations(sid, (_decision(cv_id, OTHER_SKILL, "has_not"),))

        session = store.get_session(sid)
        assert session is not None and session.confirmations == (kept,)
    finally:
        store.close()


def test_t24_ac16_two_merges_at_the_same_time_lose_no_decision(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = CvStore(world.state_dir / "cv_store.sqlite", ttl_hours=24, clock=world.clock)
    try:
        sid = store.create_session().session_id
        cv_id = store.add_cv(sid, "Szakács", "0", limit=5).cv_id
        first, second = _decision(cv_id, SKILL, "has"), _decision(cv_id, OTHER_SKILL, "has_not")
        overlap = Overlap(store, monkeypatch)
        with ThreadPoolExecutor(max_workers=2) as pool:
            try:
                one = pool.submit(store.merge_confirmations, sid, (first,))
                wait_for(lambda: overlap.held.is_set() or one.done(), "the first merge to write")
                reached = overlap.held.is_set()
                if not reached:
                    one.result()  # the merge failed: say why
                assert reached, "the first merge never reached the file"
                two = pool.submit(store.merge_confirmations, sid, (second,))
                wait_for(
                    lambda: overlap.second_save_arrived or two.done(), "the second merge to arrive"
                )
            finally:
                overlap.release()
            one.result()
            two.result()

        session = store.get_session(sid)
        assert session is not None
        assert set(session.confirmations) == {first, second}
        assert len(session.confirmations) == 2
    finally:
        store.close()
