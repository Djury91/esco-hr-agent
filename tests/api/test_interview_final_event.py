"""T-33 step B: the `interview` field of the `final` event, and the approval question on the wire.

The sheet of the interview (T-36) is drawn from `final.interview`: the alias, the questions with
their source, `pending_count`, the confirmation of the day, the times and `sent_at`. It is `null`
for every other intent, and `sent_at` is `null` until a letter has really been sent. The question
(`interrupt`) has the payload of the node, and the run view shows the same one.

Decisions the card leaves open (see the handoff): the questions and the times have the keys of the
payload of the approval (`skill_uri`, `skill_label`, `question`, `source`; `start`, `end`,
`participants`); `sent_at` is an ISO time; the key `interview` is always present.
"""

from datetime import datetime

from support.assess import S2, S4, S5, S6
from support.esco import COOK
from support.interview import CONFIRMATION, LABELS, NO_ADDRESS, NOT_SENT

from api.api_rig import World
from api.interview_rig import (
    ADDRESS,
    TODAY_AT_TEN,
    approval_value,
    at_approval,
    at_today,
    final_of,
    interview_cv,
    outbox_entries,
    script_interview,
    text_of,
)
from api.run_rig import (
    MESSAGE as JOB_MESSAGE,
)
from api.run_rig import (
    calm,
    cook_cv,
    new_session,
    only,
    plans_for,
    resume,
    scripted,
    send,
    upload,
)

INTERVIEW_KEYS = {"alias", "questions", "pending_count", "day_confirmation", "slots", "sent_at"}
QUESTION_KEYS = {"skill_uri", "skill_label", "question", "source"}
SLOT_KEYS = {"start", "end", "participants"}
PAYLOAD_KEYS = {
    "type",
    "alias",
    "draft",
    "has_recipient",
    "questions",
    "pending_count",
    "day_confirmation",
    "slots",
}
DRAFT_KEYS = {"subject", "body", "draft_hash", "recipient_placeholder", "slot"}


def test_the_interview_of_a_sent_letter_has_its_sheet_and_the_time_of_sending(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = at_approval(client)

        events = resume(client, offered.thread_id, approval_value(offered.draft_hash))

        interview = final_of(events)["interview"]
        assert set(interview) == INTERVIEW_KEYS
        assert interview["alias"] == "A jelölt"
        assert interview["questions"] == offered.payload["questions"]
        assert all(set(q) == QUESTION_KEYS for q in interview["questions"])
        assert all(q["source"] == "llm" for q in interview["questions"])
        assert interview["pending_count"] == 0
        assert CONFIRMATION in interview["day_confirmation"]
        assert interview["slots"] == offered.payload["slots"]
        assert interview["slots"] and all(set(s) == SLOT_KEYS for s in interview["slots"])
        assert datetime.fromisoformat(interview["sent_at"]) == TODAY_AT_TEN


def test_the_interview_asks_about_the_skills_the_cv_does_not_show(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = at_approval(client)

        labels = {q["skill_label"] for q in offered.payload["questions"]}

        # the CV shows S1 and S3; the other four essential skills of the cook are asked about
        assert labels == {LABELS[uri] for uri in (S2, S4, S5, S6)}


def test_the_interview_of_a_rejected_letter_has_no_time_of_sending(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = at_approval(client)

        events = resume(client, offered.thread_id, approval_value(offered.draft_hash, "reject"))

        final = final_of(events)
        assert set(final["interview"]) == INTERVIEW_KEYS
        assert final["interview"]["sent_at"] is None
        assert NOT_SENT in final["answer"]["text"]


def test_a_candidate_without_an_address_gets_the_note_and_no_time_of_sending(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv(address=None)])
    with calm(world) as client:
        offered = at_approval(client, interview_cv(address=None))
        assert offered.payload["has_recipient"] is False

        events = resume(client, offered.thread_id, approval_value(offered.draft_hash))

        final = final_of(events)
        assert NO_ADDRESS in final["answer"]["text"]
        assert final["interview"]["sent_at"] is None
        assert outbox_entries(client) == ()


def test_the_other_intents_have_an_interview_that_is_null(world: World) -> None:
    case = cook_cv("alfa")
    scripted(world, plans=plans_for("job_profile") + plans_for("cv_match"), cvs=[case])
    with calm(world) as client:
        job = new_session(client)
        match = new_session(client)
        upload(client, match, case)

        job_final = only(send(client, job, JOB_MESSAGE), "final").data
        match_final = only(send(client, match, JOB_MESSAGE), "final").data

        for final in (job_final, match_final):
            assert "interview" in final and final["interview"] is None
            assert final["status"] == "done"
        assert COOK in {c["uri"] for c in job_final["answer"]["citations"]}


def test_the_question_of_the_approval_carries_the_payload_of_the_node(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = at_approval(client)

        assert set(offered.payload) == PAYLOAD_KEYS
        assert set(offered.draft) == DRAFT_KEYS
        assert set(offered.draft["slot"]) == SLOT_KEYS
        assert offered.payload["has_recipient"] is True
        assert all(set(q) == QUESTION_KEYS for q in offered.payload["questions"])
        assert all(set(s) == SLOT_KEYS for s in offered.payload["slots"])
        assert CONFIRMATION in offered.payload["day_confirmation"]
        assert ADDRESS not in text_of(offered.events)
        view = client.get(f"/v1/runs/{offered.thread_id}").json()
        assert view["state"] == "paused"
        assert view["interrupt"] == {"type": "approval", "payload": offered.payload}
