"""Helpers of the API tests of T-33, step B: calendars, a clock and a run that stops at approval.

The world is the mini index of `api_rig`, the three synthetic calendars of the repository (which
`build_world` copies) and a clock that says Monday 2026-12-14, 10:00 in Budapest, so "jövő héten
kedden" is 2026-12-22 as in the graph tests. The mock model is scripted: the plan says
`interview_prep` with the wish "next week, Tuesday", the CV answers come by CV, and the question
prompt answers a question for every skill it is asked about.

The CV of the rig shows the skills `S1` and `S3` (exact) and writes an address on one line, so the
interview asks about `S2`, `S4`, `S5`, `S6`, and the guard masks the address (`has_recipient`).
Nothing here imports a name that step B adds: a missing feature shows as a failed assertion in the
test that needs it.
"""

import json
import shutil
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from support.assess import EXACT_S1, EXACT_S3, EXTRACT, CvAnswers, CvCase, case_of
from support.graph import FINE_SUMMARY, PLAN, SUMMARY, plan_json
from support.interview import MESSAGE, NEXT_TUESDAY, QUESTIONS, default_questions
from support.invitation import BUDAPEST

from api.api_rig import World, runtime_of
from api.run_rig import (
    Event,
    new_session,
    only,
    send,
    thread_of,
    upload,
)
from esco_hr_agent.llm.mock import MockBackend, Script

TODAY_AT_TEN = datetime(2026, 12, 14, 10, 0, tzinfo=BUDAPEST)
ADDRESS = "alfa.jelolt.teszt@example.test"
OTHER_ADDRESS = "beta.jelolt.teszt@example.test"
#: the three owners of the synthetic calendars, in the order of the file names
OWNERS = ("Interjúztató A", "Interjúztató B", "Interjúztató C")
#: a sentence that only the body of the letter holds (the subject does not)
BODY_PHRASE = "Szeretnénk Önt interjúra meghívni"
TIME_LABEL = "Időpont:"


def interview_cv(tag: str = "alfa", address: str | None = ADDRESS) -> CvCase:
    """A synthetic CV with `S1` and `S3` exact, and, if `address` is given, one line with it."""
    contact = [f"Elérhetőség: {address}"] if address else []
    return case_of(f"cv-{tag}", tag, [EXACT_S1, EXACT_S3], extra_lines=contact)


def at_today(world: World) -> None:
    """The clock of the world: Monday 2026-12-14, 10:00 in Budapest (before the app starts)."""
    world.clock.now = TODAY_AT_TEN.timestamp()


def calendar_folder(world: World) -> Path:
    return world.data_dir / "synthetic" / "calendars"


def write_calendars(world: World, owners: Sequence[str]) -> None:
    """Replace the calendars of the world by one free calendar for every owner."""
    folder = calendar_folder(world)
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    for number, owner in enumerate(owners, start=1):
        (folder / f"calendar-{number:02d}.yaml").write_text(f"owner: {owner}\n", encoding="utf-8")


def script_interview(
    world: World,
    cases: Sequence[CvCase],
    *,
    runs: int = 1,
    questions: Script | None = None,
    **more: Script,
) -> MockBackend:
    """The mock of the world: `runs` plans for an interview, the CV answers, the questions."""
    world.backend = MockBackend.from_responses(interview_responses(cases, runs, questions, more))
    return world.backend


def interview_responses(
    cases: Sequence[CvCase],
    runs: int = 1,
    questions: Script | None = None,
    more: Mapping[str, Script] | None = None,
) -> dict[str, Script]:
    """The scripts of the mock for `runs` interview requests on these CVs."""
    plan = plan_json("interview_prep", "szakács", None, NEXT_TUESDAY)
    return {
        SUMMARY: lambda _request: FINE_SUMMARY,
        PLAN: [plan] * runs,
        EXTRACT: CvAnswers(cases),
        QUESTIONS: questions if questions is not None else default_questions(),
        **(more or {}),
    }


@dataclass(frozen=True)
class Paused:
    """A run that stopped at the approval: the session, the CV, the thread and what was offered."""

    session_id: str
    cv_id: str
    thread_id: str
    events: list[Event]

    @property
    def payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = self.events[-1].data["payload"]
        return payload

    @property
    def draft(self) -> dict[str, Any]:
        draft: dict[str, Any] = self.payload["draft"]
        return draft

    @property
    def draft_hash(self) -> str:
        return str(self.draft["draft_hash"])

    @property
    def body(self) -> str:
        return str(self.draft["body"])


def at_approval(
    client: TestClient,
    case: CvCase | None = None,
    *,
    message: str = MESSAGE,
    **fields: Any,
) -> Paused:
    """A new session with one CV; ask for the interview; the run must stop at the approval."""
    case = case if case is not None else interview_cv()
    session_id = new_session(client)
    cv_id = upload(client, session_id, case)
    events = send(client, session_id, message, **fields)
    assert events[-1].name == "interrupt", [event.name for event in events]
    assert events[-1].data["type"] == "approval", events[-1].data["type"]
    return Paused(session_id, cv_id, thread_of(events), events)


def approval_value(
    draft_hash: str, decision: str = "approve", edited_body: str | None = None
) -> dict[str, Any]:
    """The body of `POST /v1/runs/{thread}/resume` for an approval."""
    return {
        "approval": {"decision": decision, "draft_hash": draft_hash, "edited_body": edited_body}
    }


def post_resume(client: TestClient, thread_id: str, value: object) -> Any:
    return client.post(f"/v1/runs/{thread_id}/resume", json=value)


def final_of(events: Sequence[Event]) -> dict[str, Any]:
    final: dict[str, Any] = only(events, "final").data
    return final


def outbox_entries(client: TestClient) -> tuple[Any, ...]:
    """The entries of the outbox as the server holds them (not through the endpoint)."""
    return runtime_of(client).outbox.list_entries()


def run_state(client: TestClient, thread_id: str) -> str:
    return str(client.get(f"/v1/runs/{thread_id}").json()["state"])


def edited(body: str, greeting: str = "Kedves Jelentkező!") -> str:
    """The letter with another greeting; the time line stays as it was."""
    assert body.startswith("Tisztelt Jelentkező!")
    return greeting + body[len("Tisztelt Jelentkező!") :]


def text_of(events: Sequence[Event]) -> str:
    """Every byte of a stream as the client would read it again (JSON text of every event)."""
    return "\n".join(json.dumps(event.data, ensure_ascii=False) for event in events)


def keys_of(value: Mapping[str, Any]) -> set[str]:
    return set(value)
