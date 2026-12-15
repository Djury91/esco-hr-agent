"""T-33 AC-7, API half: the `approval` value of `POST /v1/runs/{thread_id}/resume` (step B).

The value is checked **before** the run continues: the open question must be an approval, the hash
must be the offered one, the edited letter must have text, be encodable, at most 5 000 characters
and keep the time line exactly (`edited_body_problem`), and no other field is allowed. Every
failure is a 422 that names the field and the reason (never the value), the run stays paused (a
later correct answer still works), no model call is made and the outbox stays empty. On `reject`
the edited letter does not matter.

Decisions the card leaves open, taken here in the strictest reasonable way (see the handoff):

* the problem is `{"loc": ["approval", <field>], "type": <reason>}`, as the answers of `clarify`;
  the reason of our own checks is `hash_mismatch`, `empty`, `time_line_changed`; the shape errors
  keep the names of the validator (`missing`, `literal_error`, `string_type`, `extra_forbidden`,
  `string_too_long`);
* an approval at another kind of question, and another kind of value at an approval, are
  `not_asked`, with the loc of the value that was sent (`approval` or `clarify`).
"""

import json
from typing import Any

from fastapi.testclient import TestClient
from support.esco import COOK
from support.interview import NOT_SENT

from api.api_rig import World, runtime_of
from api.interview_rig import (
    TIME_LABEL,
    Paused,
    approval_value,
    at_approval,
    at_today,
    edited,
    final_of,
    interview_cv,
    outbox_entries,
    post_resume,
    run_state,
    script_interview,
)
from api.run_rig import calm, new_session, paused, plans_for, resume, scripted, state_bytes
from esco_hr_agent.llm.mock import MockBackend

MAX_EDITED = 5000
WRONG_HASH = "0" * 64
MARKER = "TITOK-szoveg"


def _problem(field: str, kind: str) -> dict[str, Any]:
    return {"loc": ["approval", field], "type": kind}


def _time_line(body: str) -> str:
    (line,) = [line for line in body.splitlines() if line.startswith(TIME_LABEL)]
    return line


def _without_time_line(body: str) -> str:
    return "\n".join(line for line in body.splitlines() if not line.startswith(TIME_LABEL))


def _refused(offered: Paused) -> list[tuple[str, dict[str, Any], list[dict[str, Any]]]]:
    """Every refused approval: its name, the value sent, and the problem the answer must name."""
    h, body = offered.draft_hash, offered.body
    moved = body.replace(_time_line(body), f"{TIME_LABEL} 2026. december 23. (szerda) 09:00–10:00")
    second = f"{body}\n{TIME_LABEL} 2026. december 23. (szerda) 09:00–10:00"
    long_text = body + "\n" + "x" * (MAX_EDITED + 1 - len(body) - 1)
    assert len(long_text) == MAX_EDITED + 1

    def value(**fields: Any) -> dict[str, Any]:
        return {"approval": {"decision": "approve", "draft_hash": h, "edited_body": None, **fields}}

    def without(field: str) -> dict[str, Any]:
        sent = value()
        del sent["approval"][field]
        return sent

    return [
        (
            "another hash",
            approval_value(WRONG_HASH),
            [_problem("draft_hash", "hash_mismatch")],
        ),
        (
            "the hash of a reject sent as approve of another draft",
            approval_value(WRONG_HASH, "reject"),
            [_problem("draft_hash", "hash_mismatch")],
        ),
        ("no hash", without("draft_hash"), [_problem("draft_hash", "missing")]),
        ("no decision", without("decision"), [_problem("decision", "missing")]),
        ("a hash that is a number", value(draft_hash=5), [_problem("draft_hash", "string_type")]),
        ("an unknown decision", value(decision="send"), [_problem("decision", "literal_error")]),
        (
            "a decision in capitals",
            value(decision="APPROVE"),
            [_problem("decision", "literal_error")],
        ),
        (
            "another field",
            value(**{MARKER: 1}),
            [{"loc": ["approval"], "type": "extra_forbidden"}],
        ),
        (
            "an edited body that is a number",
            value(edited_body=5),
            [_problem("edited_body", "string_type")],
        ),
        ("an empty edited body", value(edited_body=""), [_problem("edited_body", "empty")]),
        ("a blank edited body", value(edited_body=" \n\t "), [_problem("edited_body", "empty")]),
        (
            "no time line",
            value(edited_body=f"{MARKER}\n{_without_time_line(body)}"),
            [_problem("edited_body", "time_line_changed")],
        ),
        (
            "another time",
            value(edited_body=f"{MARKER}\n{moved}"),
            [_problem("edited_body", "time_line_changed")],
        ),
        (
            "a second time line",
            value(edited_body=f"{MARKER}\n{second}"),
            [_problem("edited_body", "time_line_changed")],
        ),
        (
            "a letter over 5 000 characters",
            value(edited_body=long_text),
            [_problem("edited_body", "string_too_long")],
        ),
    ]


def _offered(client: TestClient) -> Paused:
    return at_approval(client)


# --- the good answers ----------------------------------------------------------------------------


def test_ac7_an_approval_of_the_offered_draft_sends_the_letter_once(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = _offered(client)
        assert outbox_entries(client) == ()

        events = resume(client, offered.thread_id, approval_value(offered.draft_hash))

        assert events[-1].name == "final"
        (entry,) = outbox_entries(client)
        assert (entry.draft_hash, entry.subject, entry.body) == (
            offered.draft_hash,
            offered.draft["subject"],
            offered.body,
        )
        assert final_of(events)["interview"]["sent_at"] is not None
        assert run_state(client, offered.thread_id) == "finished"
        assert (
            post_resume(client, offered.thread_id, approval_value(offered.draft_hash)).status_code
            == 409
        )
        assert len(outbox_entries(client)) == 1


def test_ac7_an_edited_letter_that_keeps_its_time_line_goes_out_with_a_new_hash(
    world: World,
) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = _offered(client)
        new_text = edited(offered.body)

        events = resume(
            client, offered.thread_id, approval_value(offered.draft_hash, edited_body=new_text)
        )

        assert events[-1].name == "final"
        (entry,) = outbox_entries(client)
        assert entry.body == new_text and entry.body != offered.body
        assert entry.draft_hash != offered.draft_hash


def test_ac7_a_letter_of_exactly_5000_characters_is_accepted(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = _offered(client)
        text = offered.body + "\n" + "x" * (MAX_EDITED - len(offered.body) - 1)
        assert len(text) == MAX_EDITED

        response = post_resume(
            client, offered.thread_id, approval_value(offered.draft_hash, edited_body=text)
        )

        assert response.status_code == 200
        (entry,) = outbox_entries(client)
        assert entry.body == text


# --- the refusals --------------------------------------------------------------------------------


def test_ac7_a_refused_approval_is_422_names_field_and_reason_and_changes_nothing(
    world: World,
) -> None:
    at_today(world)
    backend = script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = _offered(client)
        calls = len(backend.calls)
        view = client.get(f"/v1/runs/{offered.thread_id}").json()

        for name, value, problems in _refused(offered):
            response = post_resume(client, offered.thread_id, value)

            assert response.status_code == 422, name
            assert response.json() == {"detail": problems}, name
            assert MARKER not in response.text, name
            assert run_state(client, offered.thread_id) == "paused", name
            assert outbox_entries(client) == (), name
            assert len(backend.calls) == calls, name  # the run did not continue

        assert b"TITOK" not in state_bytes(world.state_dir)
        assert client.get(f"/v1/runs/{offered.thread_id}").json()["interrupt"] == view["interrupt"]

        # the run still waits for a good answer
        good = resume(client, offered.thread_id, approval_value(offered.draft_hash))

        assert good[-1].name == "final"
        assert len(outbox_entries(client)) == 1


def test_ac7_after_a_refused_edit_the_corrected_letter_goes_out(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = _offered(client)
        broken = _without_time_line(offered.body)
        refused = post_resume(
            client, offered.thread_id, approval_value(offered.draft_hash, edited_body=broken)
        )
        assert refused.status_code == 422 and outbox_entries(client) == ()

        fixed = edited(offered.body, "Kedves Jelölt!")
        events = resume(
            client, offered.thread_id, approval_value(offered.draft_hash, edited_body=fixed)
        )

        assert events[-1].name == "final"
        (entry,) = outbox_entries(client)
        assert entry.body == fixed


def test_ac7_a_letter_with_a_lone_surrogate_is_422_and_the_run_waits(world: World) -> None:
    """The JSON parser already refuses `\\ud800`, so the reason is `json_invalid` (no field)."""
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = _offered(client)
        raw = json.dumps(approval_value(offered.draft_hash, edited_body="x\ud800y"))

        response = client.post(
            f"/v1/runs/{offered.thread_id}/resume",
            content=raw,
            headers={"content-type": "application/json"},
        )

        assert response.status_code == 422
        assert run_state(client, offered.thread_id) == "paused"
        assert outbox_entries(client) == ()
        assert (
            resume(client, offered.thread_id, approval_value(offered.draft_hash))[-1].name
            == "final"
        )


def test_ac7_the_hash_of_another_sessions_draft_is_refused(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv("alfa"), interview_cv("beta")], runs=2)
    with calm(world) as client:
        first = at_approval(client, interview_cv("alfa"))
        second = at_approval(client, interview_cv("beta"))
        assert first.draft_hash != second.draft_hash

        response = post_resume(client, second.thread_id, approval_value(first.draft_hash))

        assert response.status_code == 422
        assert response.json() == {"detail": [_problem("draft_hash", "hash_mismatch")]}
        assert outbox_entries(client) == ()
        assert [run_state(client, p.thread_id) for p in (first, second)] == ["paused", "paused"]


# --- reject --------------------------------------------------------------------------------------


def test_ac7_a_rejection_sends_nothing_and_the_edited_body_does_not_matter(world: World) -> None:
    at_today(world)
    script_interview(
        world, [interview_cv("alfa"), interview_cv("beta"), interview_cv("gamma")], runs=3
    )
    with calm(world) as client:
        for tag, edit in (("alfa", None), ("beta", ""), ("gamma", f"{MARKER} nincs időpont-sor")):
            offered = at_approval(client, interview_cv(tag))

            events = resume(
                client, offered.thread_id, approval_value(offered.draft_hash, "reject", edit)
            )

            final = final_of(events)
            assert NOT_SENT in final["answer"]["text"], repr(edit)
            assert final["interview"]["sent_at"] is None
            assert outbox_entries(client) == ()
            assert run_state(client, offered.thread_id) == "finished"


def test_ac7_a_rejection_of_another_hash_is_still_422(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = _offered(client)

        response = post_resume(client, offered.thread_id, approval_value(WRONG_HASH, "reject"))

        assert response.status_code == 422
        assert response.json() == {"detail": [_problem("draft_hash", "hash_mismatch")]}
        assert run_state(client, offered.thread_id) == "paused"


# --- the type of the question --------------------------------------------------------------------


def test_ac7_an_answer_of_another_type_at_an_approval_is_422_and_the_run_waits(
    world: World,
) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = _offered(client)

        response = post_resume(client, offered.thread_id, {"clarify": {"choice": COOK}})

        assert response.status_code == 422
        assert response.json() == {"detail": [{"loc": ["clarify"], "type": "not_asked"}]}
        assert run_state(client, offered.thread_id) == "paused"
        assert outbox_entries(client) == ()
        assert (
            resume(client, offered.thread_id, approval_value(offered.draft_hash))[-1].name
            == "final"
        )


def test_ac7_an_approval_at_the_question_of_the_occupation_is_422_and_the_run_waits(
    world: World,
) -> None:
    backend: MockBackend = scripted(world, plans=plans_for("job_profile"))
    with calm(world) as client:
        session_id = new_session(client)
        thread_id, question = paused(client, session_id)
        calls = len(backend.calls)

        response = post_resume(client, thread_id, approval_value("0" * 64))

        assert response.status_code == 422
        assert response.json() == {"detail": [{"loc": ["approval"], "type": "not_asked"}]}
        assert run_state(client, thread_id) == "paused"
        assert len(backend.calls) == calls
        assert runtime_of(client).outbox.list_entries() == ()
        view = client.get(f"/v1/runs/{thread_id}").json()
        assert view["interrupt"]["type"] == "occupation_choice"
        assert resume(client, thread_id, {"clarify": {"choice": COOK}})[-1].name == "final"
        assert question[-1].name == "interrupt"
