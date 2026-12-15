"""T-33 AC-14 and step B: readiness of the interview, and the outbox file of the lifespan.

`interview_prep` is a feature of the build. The calendars are read once, at the start, from
`<data>/synthetic/calendars/*.yaml`; a missing or empty folder and a file that cannot be read are
a reason in `/ready` (a Hungarian sentence that names neither a path nor a line of the file), the
graph does not start (503 with the reason) and the service does not crash. The outbox is opened in
the lifespan, in the state folder, and closed at shutdown.
"""

import shutil
import sqlite3

import pytest
from fastapi.testclient import TestClient

from api.api_rig import World, running, runtime_of, wait_for
from api.interview_rig import (
    OWNERS,
    approval_value,
    at_approval,
    at_today,
    calendar_folder,
    interview_cv,
    script_interview,
)
from api.run_rig import MESSAGE, calm, resume
from esco_hr_agent.api.ready import FEATURES
from esco_hr_agent.tools.outbox import Outbox

WORD = "naptár"
MARKER = "TITOK-naptar"
ALL = ["cv_match", "cv_skills", "interview_prep", "job_profile"]


def _calendar_reasons(client: TestClient) -> list[str]:
    """The reasons once no check is pending and one of them speaks of the calendars."""

    def settled() -> bool:
        reasons = client.get("/ready").json()["reasons"]
        return any(WORD in r for r in reasons) and not any("Még ellenőrzöm" in r for r in reasons)

    wait_for(settled, "a settled reason about the calendars", timeout_s=3)
    reasons: list[str] = client.get("/ready").json()["reasons"]
    return reasons


# --- the feature (AC-14) -----------------------------------------------------------------------


def test_ac14_the_interview_is_a_feature_of_the_build(app_client: TestClient) -> None:
    assert "interview_prep" in FEATURES
    assert runtime_of(app_client).readiness.deps is not None
    assert app_client.get("/ready").json()["features"] == ALL
    deps = runtime_of(app_client).readiness.deps
    assert deps is not None and set(deps.features) == set(ALL)


# --- the calendars ------------------------------------------------------------------------------


def _assert_not_ready_for_the_calendars(world: World, client: TestClient) -> None:
    reasons = _calendar_reasons(client)

    assert [WORD in reason for reason in reasons] == [True]  # the one thing that is missing
    (reason,) = reasons
    assert reason.strip() and reason.endswith(".")
    assert str(world.data_dir) not in reason and "synthetic" not in reason
    assert ".yaml" not in reason and MARKER not in reason and "line" not in reason
    response = client.get("/ready")
    assert response.status_code == 503 and response.json()["ready"] is False
    assert client.get("/health").status_code == 200  # the service did not crash
    session = client.post("/v1/sessions").json()["session_id"]
    refused = client.post(f"/v1/sessions/{session}/messages", json={"message": MESSAGE})
    assert refused.status_code == 503 and reason in refused.json()["detail"]
    assert client.get("/ready").json()["features"] == ALL


def test_a_missing_calendar_folder_is_a_reason_not_a_crash(world: World) -> None:
    shutil.rmtree(calendar_folder(world))

    with running(world, ready=False) as client:
        _assert_not_ready_for_the_calendars(world, client)


def test_an_empty_calendar_folder_is_a_reason(world: World) -> None:
    for path in calendar_folder(world).glob("*.yaml"):
        path.unlink()

    with running(world, ready=False) as client:
        _assert_not_ready_for_the_calendars(world, client)


def test_a_calendar_file_that_cannot_be_read_is_a_reason_without_its_content(world: World) -> None:
    (calendar_folder(world) / "calendar-b.yaml").write_text(
        f"owner: Interjúztató B\n{MARKER}: 1\n", encoding="utf-8"
    )

    with running(world, ready=False) as client:
        _assert_not_ready_for_the_calendars(world, client)


def test_a_calendar_that_is_not_yaml_at_all_is_a_reason_too(world: World) -> None:
    (calendar_folder(world) / "calendar-c.yaml").write_text(f"[{MARKER}\n", encoding="utf-8")

    with running(world, ready=False) as client:
        _assert_not_ready_for_the_calendars(world, client)


def test_the_calendars_are_read_once_at_the_start(world: World) -> None:
    with calm(world) as client:
        before = client.get("/v1/interviewers").json()
        assert before == {"interviewers": list(OWNERS)}

        shutil.rmtree(calendar_folder(world))

        assert client.get("/ready").status_code == 200
        assert client.get("/v1/interviewers").json() == before


# --- the outbox file ----------------------------------------------------------------------------


def test_the_outbox_is_opened_in_the_state_folder_and_closed_at_the_shutdown(world: World) -> None:
    assert not (world.state_dir / "outbox.sqlite").exists()

    with running(world) as client:
        outbox = runtime_of(client).outbox
        assert isinstance(outbox, Outbox)
        assert (world.state_dir / "outbox.sqlite").is_file()
        assert outbox.list_entries() == ()

    with pytest.raises(sqlite3.ProgrammingError):
        outbox.list_entries()


def test_the_outbox_keeps_its_entries_over_a_restart_of_the_service(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = at_approval(client)
        resume(client, offered.thread_id, approval_value(offered.draft_hash))
        (sent,) = runtime_of(client).outbox.list_entries()

    with running(world) as client:
        assert runtime_of(client).outbox.list_entries() == (sent,)
        assert client.get("/v1/outbox").json()["entries"][0]["outbox_id"] == sent.outbox_id
