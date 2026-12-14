"""Gaps of the T-33 tests: what the mutation run and the review of the graph code found.

A test from the mutation run names the change it kills. They use the helpers of the card's tests
(`support/interview.py`).
"""

import sqlite3
from typing import Any

import pytest
from support.graph import GraphRig, make_graph_rig, resume
from support.interview import (
    INTERVIEW_FEATURES,
    QUESTIONS,
    approval,
    approval_graph,
    approval_state,
    default_questions,
    make_pack,
    prepare_state,
)
from support.invitation import CV_A, EMAIL_A, SLOT, Resolver, entries_of

from esco_hr_agent.domain import ApprovalDecision, InterviewOptions, InterviewPack
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.graph.build import MainGraph
from esco_hr_agent.graph.nodes.prepare import make_prepare_interview
from esco_hr_agent.graph.nodes.select import InvalidResumeValue
from esco_hr_agent.tools.invitation import send_invitation
from esco_hr_agent.tools.outbox import Outbox

NODE = "approve_and_send"
ZERO_WIDTH_SPACE = chr(0x200B)
FULL_WIDTH_CAPITAL_I = chr(0xFF29)
LINE_SEPARATOR = chr(0x2028)
EM_SPACE = chr(0x2003)


def _rig(catalogue: Catalogue) -> GraphRig:
    return make_graph_rig(
        catalogue, features=INTERVIEW_FEATURES, contacts=Resolver({CV_A: EMAIL_A})
    )


async def _pause(rig: GraphRig) -> tuple[MainGraph, InterviewPack, str]:
    pack = make_pack()
    graph = approval_graph(rig)
    result = await graph.ainvoke(approval_state(pack), {"configurable": {"thread_id": "t1"}})
    assert "__interrupt__" in result
    assert pack.draft is not None
    return graph, pack, pack.draft.draft_hash


async def _refused(graph: MainGraph, value: Any) -> InvalidResumeValue:
    with pytest.raises(InvalidResumeValue) as refused:
        await resume(graph, value)
    return refused.value


async def test_a_time_that_starts_this_very_moment_is_not_sent(esco_catalogue: Catalogue) -> None:
    """Kills: the check of the time that has passed taking `>` for `>=`."""
    rig = _rig(esco_catalogue)
    graph, _, draft_hash = await _pause(rig)
    rig.clock.now = SLOT.start

    final = await resume(graph, approval(draft_hash))

    assert final.get("sent") is None
    assert rig.outbox.list_entries() == ()


async def test_a_letter_that_went_out_before_is_never_reported_as_not_sent(
    esco_catalogue: Catalogue,
) -> None:
    """The process can stop after the write and before the checkpoint. A resume after the time of
    the interview must then give the receipt of the first send, not "the time has passed"."""
    rig = _rig(esco_catalogue)
    graph, pack, draft_hash = await _pause(rig)
    assert pack.draft is not None
    decision = ApprovalDecision(decision="approve", draft_hash=draft_hash)
    receipt = send_invitation(pack.draft, decision, rig.outbox, rig.contacts)
    rig.clock.now = SLOT.start

    final = await resume(graph, approval(draft_hash))

    assert final["sent"] == receipt
    assert not final.get("errors")
    assert len(rig.outbox.list_entries()) == 1


async def test_a_file_error_of_the_outbox_ends_the_run_without_a_letter(
    esco_catalogue: Catalogue, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A full disk is no lock, but it must not raise after the question either."""
    rig = _rig(esco_catalogue)
    graph, _, draft_hash = await _pause(rig)

    def full(self: Outbox, letter: object) -> None:
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(Outbox, "write_after_approval", full)

    final = await resume(graph, approval(draft_hash))

    assert final.get("sent") is None
    (note,) = final["errors"]
    assert (note.code, note.fatal) == ("outbox_busy", False)
    assert (await graph.aget_state({"configurable": {"thread_id": "t1"}})).next == ()


async def test_a_bad_calendar_question_fails_before_the_slow_model_call(
    esco_catalogue: Catalogue,
) -> None:
    """The times are cheap and the questions take a minute: the times come first."""
    rig = make_graph_rig(
        esco_catalogue, features=INTERVIEW_FEATURES, llm={QUESTIONS: default_questions()}
    )
    state = prepare_state(esco_catalogue, options=InterviewOptions(duration_min=0))

    with pytest.raises(ValueError):
        await make_prepare_interview(rig.deps)(state)

    assert rig.backend.calls == []


async def test_a_hash_that_is_not_a_text_is_refused_even_when_it_could_be_read_as_one(
    esco_catalogue: Catalogue,
) -> None:
    """Kills: the resume schema without `strict` (bytes are read as text in the lax mode)."""
    rig = _rig(esco_catalogue)
    graph, _, draft_hash = await _pause(rig)

    refused = await _refused(
        graph, {"decision": "approve", "draft_hash": draft_hash.encode(), "edited_body": None}
    )

    assert refused.field == "draft_hash"
    assert rig.outbox.list_entries() == ()


async def test_the_letter_that_goes_out_has_unix_line_ends(esco_catalogue: Catalogue) -> None:
    """Kills: the line ends of an edited letter not being made `\\n`."""
    rig = _rig(esco_catalogue)
    graph, pack, draft_hash = await _pause(rig)
    assert pack.draft is not None
    body = pack.draft.body.replace("Tisztelt Jelentkező!", "Kedves Jelentkező!")

    await resume(graph, approval(draft_hash, body.replace("\n", "\r\n")))

    (entry,) = entries_of(rig.outbox)
    assert entry["body"] == body
    assert "\r" not in entry["body"]


@pytest.mark.parametrize(
    "second_line",
    [
        f"{ZERO_WIDTH_SPACE}Időpont: szerdán délben",
        f"I{ZERO_WIDTH_SPACE}dőpont: szerdán délben",
        f"{FULL_WIDTH_CAPITAL_I}dőpont: szerdán délben",
        f"Üdvözlettel{LINE_SEPARATOR}Időpont: szerdán délben",
        f"{EM_SPACE}Időpont: szerdán délben",
    ],
    ids=["hidden-before", "hidden-inside", "full-width-letter", "line-separator", "wide-space"],
)
async def test_a_second_time_line_is_found_however_it_is_written(
    esco_catalogue: Catalogue, second_line: str
) -> None:
    """Kills: the time line check without `without_hidden`, NFKC or `splitlines`."""
    rig = _rig(esco_catalogue)
    graph, pack, draft_hash = await _pause(rig)
    assert pack.draft is not None

    refused = await _refused(graph, approval(draft_hash, f"{pack.draft.body}\n{second_line}"))

    assert (refused.field, refused.reason) == ("edited_body", "time_line_changed")
    assert rig.outbox.list_entries() == ()
