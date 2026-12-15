"""T-33 step B: the raw e-mail address of a candidate is in the CV store and, after the approval,
in the outbox, and in no other place the system keeps or shows.

After a sent invitation (the address was looked up at the last moment, in the sending tool) the
bytes of the checkpoint file (the database, its log, its shared memory), every event of the stream,
the view of the run, the answer of `/v1/outbox` and every log line are searched for the address and
its parts. Each search has a positive control: the placeholder is in the checkpoint, the address is
in the outbox and in the CV store, so a search that finds nothing is not a search that cannot find.
"""

import logging

import pytest
from support.invitation import log_text, present_in

from api.api_rig import World, bytes_below
from api.interview_rig import (
    ADDRESS,
    approval_value,
    at_approval,
    at_today,
    edited,
    interview_cv,
    script_interview,
    text_of,
)
from api.run_rig import calm, resume

PARTS = (ADDRESS, ADDRESS.partition("@")[0], ADDRESS.partition("@")[2], "example.test")


def _checkpoint_bytes(world: World) -> bytes:
    return b"".join(
        path.read_bytes()
        for path in sorted(world.state_dir.glob("checkpoints.sqlite*"))
        if path.is_file()
    )


@pytest.mark.parametrize("edit", [False, True], ids=["as drafted", "edited"])
def test_the_raw_address_never_reaches_the_checkpoint_the_stream_or_the_logs(
    world: World, caplog: pytest.LogCaptureFixture, edit: bool
) -> None:
    caplog.set_level(logging.DEBUG)
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = at_approval(client)
        text = edited(offered.body) if edit else None

        events = resume(
            client, offered.thread_id, approval_value(offered.draft_hash, edited_body=text)
        )

        assert events[-1].name == "final" and events[-1].data["interview"]["sent_at"] is not None
        shown = "\n".join(
            [
                text_of(offered.events),
                text_of(events),
                client.get(f"/v1/runs/{offered.thread_id}").text,
                client.get("/v1/outbox").text,
                client.get(f"/v1/sessions/{offered.session_id}").text,
            ]
        )
        checkpoint = _checkpoint_bytes(world)
        everything = bytes_below(world.state_dir)

        # the controls: the masked CV is in the checkpoint, the address is where it belongs
        assert b"[EMAIL_1]" in checkpoint
        assert ADDRESS.encode() in (world.state_dir / "outbox.sqlite").read_bytes()
        assert ADDRESS.encode() in (world.state_dir / "cv_store.sqlite").read_bytes()
        assert ADDRESS.encode() in everything
        # the search
        assert present_in(PARTS, shown) == []
        for part in PARTS:
            assert part.encode() not in checkpoint, part
        assert present_in(PARTS, log_text(caplog.records)) == []
        assert "[EMAIL_1]" in shown  # the placeholder is what the user sees


def test_the_raw_address_is_not_in_the_checkpoint_while_the_run_waits_for_the_approval(
    world: World,
) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = at_approval(client)

        checkpoint = _checkpoint_bytes(world)

        assert b"[EMAIL_1]" in checkpoint
        assert all(part.encode() not in checkpoint for part in PARTS)
        assert present_in(PARTS, text_of(offered.events)) == []
        assert offered.payload["has_recipient"] is True


def test_a_rejected_letter_leaves_no_address_in_the_checkpoint_or_the_outbox(
    world: World,
) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        offered = at_approval(client)

        resume(client, offered.thread_id, approval_value(offered.draft_hash, "reject"))

        assert all(part.encode() not in _checkpoint_bytes(world) for part in PARTS)
        outbox = (world.state_dir / "outbox.sqlite").read_bytes()
        assert all(part.encode() not in outbox for part in PARTS)
