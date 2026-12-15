"""T-33 step B: `interview_options` of `POST /v1/sessions/{id}/messages` and `GET /v1/interviewers`.

`interviewers` are known calendar owners, at most 5, none twice; `duration_min` is 15 to 240 (the
finder raises for a duration that is not positive and overflows for a huge one); `highlighted` has
at most 5 skill URIs. Every breach is a 422 before anything is kept: no thread, no model call.

Decisions the card leaves open (see the handoff): the answer names the field as
`["interview_options", <field>, ...]` and gives a reason, never the sent value; the reasons are
not fixed here. `GET /v1/interviewers` is `{"interviewers": [<owner>, ...]}` in the order of the
calendar files.
"""

from datetime import datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from support.interview import MESSAGE

from api.api_rig import World, runtime_of
from api.interview_rig import (
    OWNERS,
    at_approval,
    at_today,
    interview_cv,
    script_interview,
    write_calendars,
)
from api.run_rig import calm, new_session, parse_sse, upload
from esco_hr_agent.llm.mock import MockBackend

MARKER = "TITOK-ertek"
SKILL = "http://data.europa.eu/esco/skill/fixture-{:04d}"
MANY_OWNERS = tuple(f"Teszt Interjúztató {number}" for number in range(1, 7))


def _skills(count: int) -> list[str]:
    return [SKILL.format(number) for number in range(1, count + 1)]


def _post(client: TestClient, session_id: str, options: object) -> Any:
    return client.post(
        f"/v1/sessions/{session_id}/messages",
        json={"message": MESSAGE, "interview_options": options},
    )


def _slots(client: TestClient, options: dict[str, Any]) -> list[dict[str, Any]]:
    paused = at_approval(client, interview_cv(), interview_options=options)
    slots: list[dict[str, Any]] = paused.payload["slots"]
    return slots


# --- GET /v1/interviewers ------------------------------------------------------------------------


def test_the_interviewers_are_the_owners_of_the_calendars(world: World) -> None:
    at_today(world)
    with calm(world) as client:
        response = client.get("/v1/interviewers")

        assert response.status_code == 200
        assert response.json() == {"interviewers": list(OWNERS)}


def test_the_interviewers_follow_the_calendar_files_whatever_their_number(world: World) -> None:
    write_calendars(world, MANY_OWNERS)
    with calm(world) as client:
        response = client.get("/v1/interviewers")

        assert response.status_code == 200
        assert response.json() == {"interviewers": list(MANY_OWNERS)}


def test_the_interviewers_list_is_read_only(world: World) -> None:
    with calm(world) as client:
        for call in (client.post, client.put, client.delete):
            assert call("/v1/interviewers").status_code == 405


# --- the refused options -------------------------------------------------------------------------

REFUSED: list[tuple[str, str, object]] = [
    ("an unknown interviewer", "interviewers", {"interviewers": [f"{MARKER} Nincs Ilyen"]}),
    ("a known and an unknown one", "interviewers", {"interviewers": [OWNERS[0], MARKER]}),
    ("an owner in other letters", "interviewers", {"interviewers": [OWNERS[0].lower()]}),
    ("the same owner twice", "interviewers", {"interviewers": [OWNERS[0], OWNERS[0]]}),
    ("a name that is no list", "interviewers", {"interviewers": OWNERS[0]}),
    ("a number as a name", "interviewers", {"interviewers": [5]}),
    ("a duration of 14 minutes", "duration_min", {"duration_min": 14}),
    ("a duration of 241 minutes", "duration_min", {"duration_min": 241}),
    ("a duration of zero", "duration_min", {"duration_min": 0}),
    ("a negative duration", "duration_min", {"duration_min": -60}),
    ("a huge duration", "duration_min", {"duration_min": 10**18}),
    ("a duration as text", "duration_min", {"duration_min": "60"}),
    ("a duration with a fraction", "duration_min", {"duration_min": 60.5}),
    ("a duration that is a boolean", "duration_min", {"duration_min": True}),
    ("six skills to highlight", "highlighted", {"highlighted": _skills(6)}),
    ("a highlight that is no list", "highlighted", {"highlighted": SKILL.format(1)}),
    ("a number as a highlight", "highlighted", {"highlighted": [5]}),
    ("a highlight longer than any skill URI", "highlighted", {"highlighted": ["x" * 201]}),
    ("another field", "", {"TITOK-mezo": 1}),
]


def test_every_breach_of_the_options_is_422_and_nothing_starts(world: World) -> None:
    at_today(world)
    backend: MockBackend = script_interview(world, [interview_cv()])
    with calm(world) as client:
        session_id = new_session(client)
        upload(client, session_id, interview_cv())
        calls = len(backend.calls)

        for name, field, options in REFUSED:
            response = _post(client, session_id, options)

            assert response.status_code == 422, name
            found = response.json()["detail"]
            assert found, name
            assert all(set(item) == {"loc", "type"} for item in found), name
            prefix = ["interview_options", field] if field else ["interview_options"]
            assert all(item["loc"][: len(prefix)] == prefix for item in found), (name, found)
            assert MARKER not in response.text and "TITOK" not in response.text, name
            session = runtime_of(client).store.get_session(session_id)
            assert session is not None and session.thread_count == 0, name
            assert len(backend.calls) == calls, name


def test_six_known_interviewers_are_refused_and_five_are_accepted(world: World) -> None:
    at_today(world)
    write_calendars(world, MANY_OWNERS)
    script_interview(world, [interview_cv("alfa"), interview_cv("beta")], runs=2)
    with calm(world) as client:
        session_id = new_session(client)
        upload(client, session_id, interview_cv("alfa"))

        too_many = _post(client, session_id, {"interviewers": list(MANY_OWNERS)})

        assert too_many.status_code == 422
        assert too_many.json()["detail"][0]["loc"][:2] == ["interview_options", "interviewers"]
        session = runtime_of(client).store.get_session(session_id)
        assert session is not None and session.thread_count == 0

        slots = _slots(client, {"interviewers": list(MANY_OWNERS[:5])})

        assert slots
        assert all(set(slot["participants"]) == set(MANY_OWNERS[:5]) for slot in slots)


# --- the accepted options ------------------------------------------------------------------------


def test_a_chosen_interviewer_is_the_only_one_in_the_slots_and_in_the_letter(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        paused = at_approval(
            client, interview_cv(), interview_options={"interviewers": [OWNERS[1]]}
        )

        assert paused.payload["slots"]
        assert all(slot["participants"] == [OWNERS[1]] for slot in paused.payload["slots"])
        assert OWNERS[1] in paused.body
        assert OWNERS[0] not in paused.body and OWNERS[2] not in paused.body


@pytest.mark.parametrize("options", [None, {}, {"interviewers": []}], ids=["none", "empty", "list"])
def test_without_a_choice_every_calendar_counts(
    world: World, options: dict[str, Any] | None
) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        fields: dict[str, Any] = {} if options is None else {"interview_options": options}
        paused = at_approval(client, interview_cv(), **fields)

        assert paused.payload["slots"]
        assert all(set(slot["participants"]) == set(OWNERS) for slot in paused.payload["slots"])


def test_the_shortest_interview_is_15_minutes(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        slots = _slots(client, {"duration_min": 15})

        assert slots
        lengths = {
            datetime.fromisoformat(s["end"]) - datetime.fromisoformat(s["start"]) for s in slots
        }
        assert {length.total_seconds() for length in lengths} == {15 * 60}


def test_the_longest_interview_is_240_minutes_and_a_run_starts(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        session_id = new_session(client)
        upload(client, session_id, interview_cv())

        response = _post(client, session_id, {"duration_min": 240})

        assert response.status_code == 200
        assert parse_sse(response.text)[-1].name in {"interrupt", "final"}


def test_five_highlighted_skills_are_accepted(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        session_id = new_session(client)
        upload(client, session_id, interview_cv())

        response = _post(client, session_id, {"highlighted": _skills(5)})

        assert response.status_code == 200
