"""T-33 AC-13: `GET /v1/outbox`, the log of the "sent" invitations (step B).

The list is empty until a letter has been approved, and then it has one entry per letter with the
subject, the time, the receipt and the placeholder of the recipient. It never has the address,
the text of the letter or the id of the CV (the raw text of the answer is searched, not only the
keys).

Decisions the card leaves open (see the handoff): the answer is `{"entries": [...]}`, oldest
first; an entry has exactly `outbox_id` and `sent_at` (the receipt), `subject`, `slot_start`,
`slot_end` and `recipient_placeholder`; the hash of the draft is not shown, because it is made
from the id of the CV; the endpoint is read-only.
"""

from datetime import datetime
from typing import Any

from fastapi.testclient import TestClient

from api.api_rig import World
from api.interview_rig import (
    ADDRESS,
    BODY_PHRASE,
    OTHER_ADDRESS,
    TODAY_AT_TEN,
    Paused,
    approval_value,
    at_approval,
    at_today,
    final_of,
    interview_cv,
    outbox_entries,
    script_interview,
)
from api.run_rig import calm, resume

ENTRY_KEYS = {"outbox_id", "sent_at", "subject", "slot_start", "slot_end", "recipient_placeholder"}


def _outbox(client: TestClient) -> Any:
    response = client.get("/v1/outbox")
    assert response.status_code == 200, response.text
    return response


def _send(client: TestClient, offered: Paused) -> list[Any]:
    return resume(client, offered.thread_id, approval_value(offered.draft_hash))


def _instant(text: str) -> datetime:
    return datetime.fromisoformat(text)


def test_ac13_the_outbox_is_empty_until_a_letter_is_approved(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv("alfa"), interview_cv("beta")], runs=2)
    with calm(world) as client:
        assert _outbox(client).json() == {"entries": []}

        offered = at_approval(client, interview_cv("alfa"))
        assert _outbox(client).json() == {"entries": []}  # the draft is not sent

        resume(client, offered.thread_id, approval_value(offered.draft_hash, "reject"))
        assert _outbox(client).json() == {"entries": []}  # a rejection is not sent either

        refused = client.post(
            f"/v1/runs/{at_approval(client, interview_cv('beta')).thread_id}/resume",
            json=approval_value("0" * 64),
        )
        assert refused.status_code == 422
        assert _outbox(client).json() == {"entries": []}


def test_ac13_after_an_approval_the_outbox_has_one_entry_with_subject_time_receipt(
    world: World,
) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = at_approval(client)

        events = _send(client, offered)

        (entry,) = _outbox(client).json()["entries"]
        assert set(entry) == ENTRY_KEYS
        (stored,) = outbox_entries(client)
        assert entry["outbox_id"] == stored.outbox_id
        assert _instant(entry["sent_at"]) == _instant(final_of(events)["interview"]["sent_at"])
        assert _instant(entry["sent_at"]) == TODAY_AT_TEN
        assert entry["subject"] == offered.draft["subject"]
        first = offered.payload["slots"][0]
        assert _instant(entry["slot_start"]) == _instant(first["start"])
        assert _instant(entry["slot_end"]) == _instant(first["end"])
        assert entry["recipient_placeholder"] == offered.draft["recipient_placeholder"]


def test_ac13_an_entry_has_no_address_no_text_and_no_cv_id_anywhere_in_the_answer(
    world: World,
) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = at_approval(client)
        _send(client, offered)

        raw = _outbox(client).text

        assert (
            "entries" in raw and offered.draft["subject"] in raw
        )  # the search has something to find
        for secret in (
            ADDRESS,
            ADDRESS.partition("@")[0],
            "@",
            offered.cv_id,
            "cv_id",
            offered.draft_hash,
            BODY_PHRASE,
            "Tisztelt Jelentkező",
            "Üdvözlettel",
            offered.body.splitlines()[-1],
        ):
            assert secret not in raw, secret


def test_ac13_an_edited_letter_is_shown_by_its_subject_not_by_its_text(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = at_approval(client)
        text = offered.body.replace("Tisztelt Jelentkező!", "TITOK-megszolitas!")
        resume(client, offered.thread_id, approval_value(offered.draft_hash, edited_body=text))

        raw = _outbox(client).text

        assert "TITOK-megszolitas" not in raw
        assert len(_outbox(client).json()["entries"]) == 1


def test_ac13_the_entries_come_oldest_first_and_each_letter_is_one_entry(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv("alfa"), interview_cv("beta", OTHER_ADDRESS)], runs=2)
    with calm(world) as client:
        first = at_approval(client, interview_cv("alfa"))
        second = at_approval(client, interview_cv("beta", OTHER_ADDRESS))
        _send(client, first)
        world.clock.advance(1 / 60)
        _send(client, second)
        assert _send_again(client, first) == 409

        entries = _outbox(client).json()["entries"]

        assert [e["outbox_id"] for e in entries] == [e.outbox_id for e in outbox_entries(client)]
        assert len(entries) == 2 and entries[0]["outbox_id"] != entries[1]["outbox_id"]
        assert _instant(entries[0]["sent_at"]) < _instant(entries[1]["sent_at"])
        assert OTHER_ADDRESS not in _outbox(client).text


def _send_again(client: TestClient, offered: Paused) -> int:
    return client.post(
        f"/v1/runs/{offered.thread_id}/resume", json=approval_value(offered.draft_hash)
    ).status_code


def test_ac13_the_outbox_cannot_be_changed_through_the_api(world: World) -> None:
    with calm(world) as client:
        for call in (client.post, client.put, client.patch, client.delete):
            assert call("/v1/outbox").status_code == 405
