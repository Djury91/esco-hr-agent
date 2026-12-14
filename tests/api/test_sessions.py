"""T-22 AC-2, AC-6, AC-11, AC-13: sessions, deleting them and the 24 hours.

The erasing tests look into the SQLite files too: a deleted text can stay in a free page or in
the write-ahead log, and the API alone would never show it.
"""

import hashlib
import logging
from dataclasses import dataclass
from typing import Annotated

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
from esco_hr_agent.api.cv_store import StoredCv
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
        world.clock.advance(23.9)
        assert client.get(f"/v1/sessions/{session_id}").status_code == 200

        world.clock.advance(0.2)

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
    second = CV_TEXT.format(email="mas@example.hu", word="MASODIK")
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
