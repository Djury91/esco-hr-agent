"""The node `approve_and_send` alone, on a hand-built state (T-33 AC-4 to AC-8, AC-11).

The node runs as the only node of a small graph over a saver, started with a pack and a draft that
the real `draft_invitation` made (`support/interview.py`). So the payload, the checks of the resume
value and the sending are tested without the nodes before it.

The rules that matter most, in the order of the tests:

* before `interrupt()` the node is cheap and has no effect: no model call, no address look-up,
  nothing in the outbox (S2: the node starts again from its first line on every resume);
* the resume value is checked inside `interrupt()`, so a refused value leaves the run paused;
* after `interrupt()` returned, nothing may raise, because LangGraph stores the value and would
  give it back at every later resume: every expected failure ends the run with `sent` empty.
"""

import asyncio
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from support.graph import GraphRig, config, make_graph_rig, resume, stored_bytes
from support.interview import (
    CONFIRMATION,
    INTERVIEW_FEATURES,
    LABELS,
    approval,
    approval_graph,
    approval_state,
    as_json,
    everything_that_leaves,
    make_pack,
    rejection,
    temp_outbox,
    watch_sending,
)
from support.invitation import (
    CV_A,
    EMAIL_A,
    SLOT,
    Clock,
    Resolver,
    draft_b,
    entries_of,
    make_draft,
)

from esco_hr_agent.domain import ApprovalDecision, InterviewPack, SendReceipt
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.graph.build import MainGraph
from esco_hr_agent.graph.nodes.select import InvalidResumeValue
from esco_hr_agent.tools.invitation import draft_hash_of, with_body

NODE = "approve_and_send"


def _rig(catalogue: Catalogue, **fields: Any) -> GraphRig:
    fields.setdefault("contacts", Resolver({CV_A: EMAIL_A}))
    return make_graph_rig(catalogue, features=INTERVIEW_FEATURES, **fields)


async def _pause(
    rig: GraphRig, pack: InterviewPack | None = None, *, email: bool = True
) -> tuple[MainGraph, dict[str, Any], InterviewPack]:
    """Start the node; it must stop at the question."""
    pack = pack if pack is not None else make_pack()
    graph = approval_graph(rig)
    result = await graph.ainvoke(approval_state(pack, email=email), config())
    assert "__interrupt__" in result
    return graph, result, pack


def _payload(result: dict[str, Any]) -> dict[str, Any]:
    (interrupt,) = result["__interrupt__"]
    payload: dict[str, Any] = interrupt.value
    return payload


def _hash(pack: InterviewPack) -> str:
    assert pack.draft is not None
    return pack.draft.draft_hash


async def _next_nodes(graph: MainGraph) -> tuple[str, ...]:
    return (await graph.aget_state(config())).next


def _no_fatal(final: dict[str, Any]) -> bool:
    return not any(error.fatal for error in final.get("errors", []))


# --- AC-4: the payload ------------------------------------------------------------------------


async def test_ac4_the_payload_has_what_the_sheet_shows(esco_catalogue: Catalogue) -> None:
    rig = _rig(esco_catalogue)
    draft = make_draft()

    _, result, pack = await _pause(rig, make_pack(draft))

    payload = _payload(result)
    assert payload["type"] == "approval"
    assert payload["alias"] == "A jelölt"
    assert payload["draft"]["subject"] == draft.subject
    assert payload["draft"]["body"] == draft.body
    assert payload["draft"]["draft_hash"] == draft.draft_hash
    assert payload["draft"]["recipient_placeholder"] == draft.recipient_placeholder
    assert payload["draft"]["slot"] == {  # the time the code checked, apart from the text (Q136)
        "start": draft.slot.start.isoformat(),
        "end": draft.slot.end.isoformat(),
        "participants": list(draft.slot.participants),
    }
    assert payload["has_recipient"] is True
    assert payload["pending_count"] == pack.pending_count == 2
    assert payload["day_confirmation"] == CONFIRMATION
    assert len(payload["slots"]) == len(pack.slots) == 2


async def test_ac4_the_user_sees_the_questions_before_deciding(esco_catalogue: Catalogue) -> None:
    """DESIGN 9.1: the name of the skill, the question and its source."""
    rig = _rig(esco_catalogue)

    _, result, pack = await _pause(rig)

    shown = as_json(_payload(result)["questions"])
    assert len(_payload(result)["questions"]) == len(pack.questions) == 2
    for question in pack.questions:
        assert question.question in shown
        assert LABELS[question.skill_uri] in shown
        assert question.source in shown
    keys = {"skill_uri", "skill_label", "question", "source"}
    assert [set(item) for item in _payload(result)["questions"]] == [keys, keys]


async def test_ac4_the_times_of_the_payload_are_iso_texts_with_the_interviewers(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue)

    _, result, pack = await _pause(rig)

    assert _payload(result)["slots"] == [
        {
            "start": slot.start.isoformat(),
            "end": slot.end.isoformat(),
            "participants": list(slot.participants),
        }
        for slot in pack.slots
    ]


async def test_ac4_the_payload_is_plain_data_that_can_be_stored_and_sent(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue)

    _, result, _ = await _pause(rig)

    assert json.dumps(_payload(result))


@pytest.mark.parametrize("email", [True, False])
async def test_ac4_has_recipient_comes_from_the_masking_not_from_the_address(
    esco_catalogue: Catalogue, email: bool
) -> None:
    """The masked CV counts the addresses it hid; the address itself is not looked up."""
    rig = _rig(esco_catalogue)

    _, result, _ = await _pause(rig, email=email)

    assert _payload(result)["has_recipient"] is email
    assert rig.contacts.calls == []


async def test_ac4_before_the_question_nothing_is_called_and_nothing_is_written(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue)

    _, result, _ = await _pause(rig)

    assert rig.backend.calls == []
    assert rig.contacts.calls == []
    assert rig.outbox.list_entries() == ()
    assert "sent" not in result and "approval" not in result


async def test_ac4_no_raw_address_in_the_payload_or_the_checkpoint(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue)

    graph, result, _ = await _pause(rig)

    assert EMAIL_A not in as_json(_payload(result))
    assert EMAIL_A not in repr(result)
    assert EMAIL_A.encode() not in stored_bytes(_saver_of(graph))


def _saver_of(graph: MainGraph) -> Any:
    """The `InMemorySaver` the graph was compiled with."""
    return graph.checkpointer


# --- AC-5: approve ----------------------------------------------------------------------------


async def test_ac5_an_approval_sends_after_the_question_with_the_hash_of_the_draft(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)

    final = await resume(graph, approval(_hash(pack)))

    assert final["approval"] == ApprovalDecision(decision="approve", draft_hash=_hash(pack))
    receipt = final["sent"]
    assert isinstance(receipt, SendReceipt)
    assert receipt.draft_hash == _hash(pack)
    assert receipt == rig.outbox.find(_hash(pack))
    (entry,) = entries_of(rig.outbox)
    assert entry["recipient"] == EMAIL_A
    assert entry["cv_id"] == CV_A
    assert entry["subject"] == pack.draft.subject  # type: ignore[union-attr]
    assert entry["body"] == pack.draft.body  # type: ignore[union-attr]
    assert entry["draft_hash"] == _hash(pack)
    assert entry["outbox_id"] == receipt.outbox_id
    assert rig.contacts.calls == [CV_A]
    assert _no_fatal(final)


async def test_ac5_one_trace_event_in_the_whole_run_and_no_model_call(
    esco_catalogue: Catalogue,
) -> None:
    """The first start stopped at the question and left no event; the second one made one."""
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)

    final = await resume(graph, approval(_hash(pack)))

    assert [event.node for event in final["trace"]] == [NODE]
    assert final["trace"][0].llm_calls == ()
    assert rig.backend.calls == []


async def test_ac5_a_second_resume_of_the_finished_thread_changes_nothing(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)
    first = await resume(graph, approval(_hash(pack)))

    second = await resume(graph, approval(_hash(pack)))

    assert second["sent"] == first["sent"]
    assert len(rig.outbox.list_entries()) == 1
    assert rig.contacts.calls == [CV_A]
    assert await _next_nodes(graph) == ()


async def test_ac5_an_unchanged_body_sent_back_is_no_edit(esco_catalogue: Catalogue) -> None:
    """A form may send the text back as it was; the hash and the letter stay the draft's."""
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)
    assert pack.draft is not None

    final = await resume(graph, approval(_hash(pack), pack.draft.body))

    (entry,) = entries_of(rig.outbox)
    assert entry["draft_hash"] == _hash(pack)
    assert entry["body"] == pack.draft.body
    assert final["sent"].draft_hash == _hash(pack)


async def test_ac5_the_same_approved_draft_from_two_graphs_is_one_letter(
    esco_catalogue: Catalogue, tmp_path: Path
) -> None:
    """Two runs on one file (the run was resumed twice, or from two processes): one entry."""
    clock = Clock()
    first = _rig(esco_catalogue, outbox=temp_outbox(tmp_path, clock, busy_timeout_s=5.0))
    second = _rig(esco_catalogue, outbox=temp_outbox(tmp_path, clock, busy_timeout_s=5.0))
    graph_one, _, pack = await _pause(first)
    graph_two, _, _ = await _pause(second)

    finals = await asyncio.gather(
        resume(graph_one, approval(_hash(pack))), resume(graph_two, approval(_hash(pack)))
    )

    assert len(first.outbox.list_entries()) == 1
    assert finals[0]["sent"] == finals[1]["sent"]
    assert finals[0]["sent"].outbox_id == first.outbox.list_entries()[0].outbox_id


async def test_ac5_a_restarted_process_still_resumes_the_paused_run(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)
    saver = _saver_of(graph)
    restarted = approval_graph(rig, saver)

    final = await resume(restarted, approval(_hash(pack)))

    assert final["sent"] == rig.outbox.find(_hash(pack))
    assert len(rig.outbox.list_entries()) == 1


# --- AC-6: the edited body --------------------------------------------------------------------


def _edited(pack: InterviewPack, old: str, new: str) -> str:
    assert pack.draft is not None
    assert old in pack.draft.body
    return pack.draft.body.replace(old, new)


async def test_ac6_an_edited_body_is_sent_under_its_own_new_hash(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)
    assert pack.draft is not None
    body = _edited(pack, "Tisztelt Jelentkező!", "Kedves Jelentkező!")
    new_hash = draft_hash_of(with_body(pack.draft, body))

    final = await resume(graph, approval(_hash(pack), body))

    assert new_hash != _hash(pack)
    (entry,) = entries_of(rig.outbox)
    assert entry["body"] == body
    assert entry["draft_hash"] == new_hash
    assert final["sent"].draft_hash == new_hash
    assert rig.outbox.find(_hash(pack)) is None
    assert final["approval"].decision == "approve"


async def test_ac6_any_line_but_the_time_line_may_be_edited(esco_catalogue: Catalogue) -> None:
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)
    assert pack.draft is not None
    body = _edited(pack, "Kérjük, jelezzen vissza", "Kérem, írjon vissza")
    body = body.replace("Üdvözlettel: a HR-csapat", "Üdvözlettel: a konyha")

    await resume(graph, approval(_hash(pack), body))

    (entry,) = entries_of(rig.outbox)
    assert entry["body"] == body


async def test_ac6_the_hash_of_the_edited_text_is_not_the_hash_the_user_saw(
    esco_catalogue: Catalogue,
) -> None:
    """The decision names the draft that was shown; the node computes the new hash itself."""
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)
    assert pack.draft is not None
    body = _edited(pack, "Tisztelt Jelentkező!", "Kedves Jelentkező!")
    new_hash = draft_hash_of(with_body(pack.draft, body))

    with pytest.raises(InvalidResumeValue):
        await resume(graph, approval(new_hash, body))

    assert await _next_nodes(graph) == (NODE,)
    assert rig.outbox.list_entries() == ()


# --- Q119: the time line cannot be edited -----------------------------------------------------


def _time_line(body: str) -> str:
    (line,) = [line for line in body.splitlines() if line.startswith("Időpont:")]
    return line


@pytest.mark.parametrize(
    "change",
    [
        lambda body: body.replace(_time_line(body) + "\n", ""),
        lambda body: body.replace(
            _time_line(body), "Időpont: 2026. december 23. (szerda) 12:00–13:00"
        ),
        lambda body: body.replace(_time_line(body), "Időpont: majd megbeszéljük"),
        lambda body: body.replace(_time_line(body), "Időpont:"),
        lambda body: body + "\nIdőpont: 2026. december 23. (szerda) 12:00–13:00",
        lambda body: body + "\n  IDŐPONT: szerdán délben",
        lambda body: body.replace(_time_line(body), _time_line(body) + " vagy szerdán"),
        lambda body: body.replace(_time_line(body), "Régi " + _time_line(body)),
    ],
    ids=[
        "removed",
        "other-day",
        "no-time",
        "empty",
        "second-line",
        "second-line-in-capitals",
        "longer",
        "inside-another-line",
    ],
)
async def test_q119_a_letter_without_the_checked_time_line_is_refused_and_the_run_stays_paused(
    esco_catalogue: Catalogue, change: Any
) -> None:
    """The check runs inside `interrupt()`: the user can correct the text and approve again."""
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)
    assert pack.draft is not None
    body = change(pack.draft.body)
    assert body != pack.draft.body

    with pytest.raises(InvalidResumeValue) as refused:
        await resume(graph, approval(_hash(pack), body))

    assert (refused.value.field, refused.value.reason) == ("edited_body", "time_line_changed")
    assert await _next_nodes(graph) == (NODE,)
    assert rig.outbox.list_entries() == ()
    assert rig.contacts.calls == []
    final = await resume(graph, approval(_hash(pack)))
    assert final["sent"] == rig.outbox.find(_hash(pack))


async def test_q119_windows_line_ends_and_spaces_around_the_time_line_are_no_change(
    esco_catalogue: Catalogue,
) -> None:
    """A browser or a client may send `\\r\\n`; the time itself is the same."""
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)
    assert pack.draft is not None
    line = _time_line(pack.draft.body)
    body = pack.draft.body.replace(line, f"  {line} ").replace("\n", "\r\n")

    final = await resume(graph, approval(_hash(pack), body))

    assert final["sent"] is not None
    assert len(rig.outbox.list_entries()) == 1


async def test_q119_a_rejection_is_never_refused_for_its_text(esco_catalogue: Catalogue) -> None:
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)

    final = await resume(graph, {**rejection(_hash(pack)), "edited_body": ""})

    assert final["approval"].decision == "reject"
    assert await _next_nodes(graph) == ()


@pytest.mark.parametrize(
    ("body", "reason"),
    [("", "empty"), ("   \n ", "empty"), ("Időpont \ud800", "not_encodable")],
    ids=["empty", "blank", "lone-surrogate"],
)
async def test_ac6_a_body_that_cannot_be_a_letter_is_refused_and_the_run_stays_paused(
    esco_catalogue: Catalogue, body: str, reason: str
) -> None:
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)

    with pytest.raises(InvalidResumeValue) as refused:
        await resume(graph, approval(_hash(pack), body))

    assert (refused.value.field, refused.value.reason) == ("edited_body", reason)
    assert await _next_nodes(graph) == (NODE,)
    assert rig.outbox.list_entries() == ()


# --- AC-7: reject, and values that are refused ------------------------------------------------


async def test_ac7_a_rejection_sends_nothing_and_looks_up_no_address(
    esco_catalogue: Catalogue, monkeypatch: pytest.MonkeyPatch
) -> None:
    spy = watch_sending(monkeypatch, refuse=True)
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)

    final = await resume(graph, rejection(_hash(pack)))

    assert final["approval"].decision == "reject"
    assert final.get("sent") is None
    assert rig.outbox.list_entries() == ()
    assert rig.contacts.calls == []
    assert spy.sends == [] and spy.writes == []
    assert _no_fatal(final)
    assert await _next_nodes(graph) == ()


async def test_ac7_a_rejection_may_carry_a_text_that_does_not_count(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)

    final = await resume(graph, {**rejection(_hash(pack)), "edited_body": "Bármi más szöveg"})

    assert final.get("sent") is None
    assert rig.outbox.list_entries() == ()


def _refused_values(pack: InterviewPack) -> list[Any]:
    assert pack.draft is not None
    good = _hash(pack)
    other = draft_b().draft_hash
    changed = draft_hash_of(with_body(pack.draft, pack.draft.body + " "))
    return [
        {"decision": "approve", "draft_hash": "0" * 64, "edited_body": None},
        {"decision": "approve", "draft_hash": "", "edited_body": None},
        {"decision": "approve", "draft_hash": other, "edited_body": None},
        {"decision": "approve", "draft_hash": changed, "edited_body": None},
        {"decision": "approve", "draft_hash": good.upper(), "edited_body": None},
        {"decision": "approve", "draft_hash": good + " ", "edited_body": None},
        {"decision": "reject", "draft_hash": other, "edited_body": None},
        {"decision": "maybe", "draft_hash": good, "edited_body": None},
        {"decision": "APPROVE", "draft_hash": good, "edited_body": None},
        {"decision": "", "draft_hash": good, "edited_body": None},
        {"decision": None, "draft_hash": good, "edited_body": None},
        {"decision": "approve", "draft_hash": None, "edited_body": None},
        {"decision": "approve", "draft_hash": 5, "edited_body": None},
        {"decision": "approve", "draft_hash": good, "edited_body": 5},
        {"decision": "approve", "draft_hash": good, "edited_body": ["a"]},
        {"decision": "approve", "draft_hash": good, "edited_body": None, "extra": 1},
        {"decision": "approve"},
        {"draft_hash": good},
        {"approve": True},
        {"choice": "approve"},
        "approve",
        good,
        ["approve", good],
        42,
        True,
    ]


async def test_ac7_every_wrong_value_is_refused_and_the_run_stays_paused(
    esco_catalogue: Catalogue,
) -> None:
    """Refused inside `interrupt()`: no value is stored, no address looked up, nothing written."""
    rig = _rig(esco_catalogue)
    graph, first, pack = await _pause(rig)

    for value in _refused_values(pack):
        with pytest.raises(InvalidResumeValue) as refused:
            await resume(graph, value)
        assert refused.value.field
        assert refused.value.reason
        assert await _next_nodes(graph) == (NODE,)
    assert rig.outbox.list_entries() == ()
    assert rig.contacts.calls == []
    assert rig.backend.calls == []
    after = await graph.aget_state(config())
    assert [item.value for item in after.interrupts] == [_payload(first)]
    final = await resume(graph, approval(_hash(pack)))
    assert final["sent"] == rig.outbox.find(_hash(pack))


async def test_ac7_the_refusal_does_not_echo_the_value(esco_catalogue: Catalogue) -> None:
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)

    with pytest.raises(InvalidResumeValue) as refused:
        await resume(graph, {**approval(_hash(pack)), "edited_body": 5, "secret": "TITOK-Zs9x"})

    assert "TITOK-Zs9x" not in str(refused.value) + repr(refused.value)


async def test_ac7_after_a_restart_the_paused_run_takes_the_next_valid_value(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)
    with pytest.raises(InvalidResumeValue):
        await resume(graph, {"decision": "approve", "draft_hash": "0" * 64})
    restarted = approval_graph(rig, _saver_of(graph))

    with pytest.raises(InvalidResumeValue):
        await resume(restarted, "approve")
    final = await resume(restarted, approval(_hash(pack)))

    assert final["sent"] == rig.outbox.find(_hash(pack))
    assert len(rig.outbox.list_entries()) == 1


async def test_ac7_the_hash_of_another_run_cannot_approve_this_draft(
    esco_catalogue: Catalogue,
) -> None:
    """Two sessions never have the same hash, so one approval is no key to another letter."""
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)
    another = make_draft(draft_id="run-9:" + CV_A)
    assert another.draft_hash != _hash(pack)

    with pytest.raises(InvalidResumeValue):
        await resume(graph, approval(another.draft_hash))

    assert rig.outbox.list_entries() == ()


# --- AC-11: the node starts again from the top on a resume ------------------------------------


async def test_ac11_refused_values_cost_no_model_call_and_no_lookup(
    esco_catalogue: Catalogue,
) -> None:
    """Each refused value starts the node again; the part before the question has no effect."""
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)

    for value in ("approve", {"decision": "approve"}, {"approve": True}):
        with pytest.raises(InvalidResumeValue):
            await resume(graph, value)

    assert rig.backend.calls == []
    assert rig.contacts.calls == []
    assert rig.outbox.list_entries() == ()
    assert _hash(pack)


async def test_ac11_the_address_is_looked_up_once_and_only_after_the_approval(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)
    with pytest.raises(InvalidResumeValue):
        await resume(graph, "approve")
    assert rig.contacts.calls == []

    await resume(graph, approval(_hash(pack)))
    await resume(graph, approval(_hash(pack)))

    assert rig.contacts.calls == [CV_A]


# --- nothing raises after the question --------------------------------------------------------


async def _must_end_without_a_letter(graph: MainGraph, pack: InterviewPack, rig: GraphRig) -> Any:
    """Approve; the run ends, `sent` is empty, a second resume does not fail."""
    final = await resume(graph, approval(_hash(pack)))

    assert final.get("sent") is None
    assert await _next_nodes(graph) == ()
    again = await resume(graph, approval(_hash(pack)))
    assert again.get("sent") is None
    assert rig.outbox.list_entries() == ()
    return final


@pytest.mark.parametrize("address", [None, "", "nem cím", "a@b.test, c@d.test"])
async def test_no_address_ends_the_run_without_a_letter(
    esco_catalogue: Catalogue, address: str | None
) -> None:
    """`NoRecipient`: also when the store has no entry for the CV at all."""
    rig = _rig(esco_catalogue, contacts=Resolver({CV_A: address}))
    graph, _, pack = await _pause(rig, email=False)

    final = await _must_end_without_a_letter(graph, pack, rig)

    assert _no_fatal(final)


async def test_a_cv_the_store_does_not_know_ends_the_run_without_a_letter(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue, contacts=Resolver({}))
    graph, _, pack = await _pause(rig)

    final = await _must_end_without_a_letter(graph, pack, rig)

    assert _no_fatal(final)


async def test_an_edited_text_without_an_address_also_ends_without_a_letter(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue, contacts=Resolver({CV_A: None}))
    graph, _, pack = await _pause(rig, email=False)
    body = _edited(pack, "Tisztelt Jelentkező!", "Kedves Jelentkező!")

    final = await resume(graph, approval(_hash(pack), body))

    assert final.get("sent") is None
    assert await _next_nodes(graph) == ()
    assert rig.outbox.list_entries() == ()


async def test_a_locked_outbox_ends_the_run_without_a_letter(
    esco_catalogue: Catalogue, tmp_path: Path
) -> None:
    """`OutboxBusyError`: the file stays locked past the timeout; nothing is written."""
    clock = Clock()
    outbox = temp_outbox(tmp_path, clock)
    rig = _rig(esco_catalogue, outbox=outbox, clock=clock)
    graph, _, pack = await _pause(rig)
    blocker = sqlite3.connect(tmp_path / "outbox.sqlite", isolation_level=None)
    try:
        blocker.execute("BEGIN EXCLUSIVE")
        final = await resume(graph, approval(_hash(pack)))
    finally:
        blocker.execute("ROLLBACK")
        blocker.close()

    assert final.get("sent") is None
    assert await _next_nodes(graph) == ()
    assert _no_fatal(final)
    assert outbox.list_entries() == ()
    again = await resume(graph, approval(_hash(pack)))
    assert again.get("sent") is None
    assert outbox.list_entries() == ()


async def test_a_time_that_has_passed_by_the_approval_ends_the_run_without_a_letter(
    esco_catalogue: Catalogue,
) -> None:
    """The session lives 24 hours; the clock of the deps decides, not the system clock."""
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)
    rig.clock.now = SLOT.start.replace(hour=12, minute=30)

    final = await _must_end_without_a_letter(graph, pack, rig)

    assert _no_fatal(final)


async def test_a_time_still_ahead_is_sent(esco_catalogue: Catalogue) -> None:
    """The control of the test above: the clock is a minute before the start."""
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)
    rig.clock.now = SLOT.start.replace(hour=11, minute=59)

    final = await resume(graph, approval(_hash(pack)))

    assert final["sent"] is not None
    assert len(rig.outbox.list_entries()) == 1


async def test_a_node_that_goes_round_the_gate_is_a_fatal_error_not_an_exception(
    esco_catalogue: Catalogue, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`ApprovalRequired` is a bug of the code, never of the user: a fatal note, no letter."""
    spy = watch_sending(monkeypatch, refuse=True)
    rig = _rig(esco_catalogue)
    graph, _, pack = await _pause(rig)

    final = await resume(graph, approval(_hash(pack)))

    assert final.get("sent") is None
    fatal = [error for error in final["errors"] if error.fatal]
    assert [error.node for error in fatal] == [NODE]
    assert len(spy.sends) == 1
    assert await _next_nodes(graph) == ()
    again = await resume(graph, approval(_hash(pack)))
    assert again.get("sent") is None
    assert rig.outbox.list_entries() == ()


async def test_no_failure_leaves_the_address_in_the_state_or_the_checkpoint(
    esco_catalogue: Catalogue, tmp_path: Path
) -> None:
    """Also after a send: the address is in the outbox file and nowhere the run keeps."""
    rig = _rig(esco_catalogue)
    graph, result, pack = await _pause(rig)

    final = await resume(graph, approval(_hash(pack)))

    assert [entry["recipient"] for entry in entries_of(rig.outbox)] == [EMAIL_A]
    assert EMAIL_A not in everything_that_leaves(rig, final, result)
    assert EMAIL_A.encode() not in stored_bytes(_saver_of(graph))
