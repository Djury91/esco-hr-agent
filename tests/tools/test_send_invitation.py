"""T-31 AC-4 to AC-7 and AC-9 (with the card's "Pontosítások"): nothing leaves without approval.

The guarantee is: a letter reaches the outbox only for a draft that is whole (its content gives
its own hash), approved (`approve`, the hash of that very draft, an `edited_body` that is the
draft's body) and addressed (the CV has an e-mail address). Every other way ends in an exception
and an empty outbox. The order of the checks is the card's: whole draft, approval, an earlier
receipt for the hash, the address, the write.

Not fixed by the card (see the handoff): which reason wins between `rejected` and `hash_mismatch`
(the tests accept both), and the names of the exception attributes (`reason`).
"""

import ast
import inspect
import logging
import socket
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from support.invitation import (
    BUDAPEST,
    CV_A,
    CV_B,
    EMAIL_A,
    EMAIL_B,
    LABEL,
    PLACE_A,
    SLOT,
    Clock,
    Resolver,
    approve,
    draft_b,
    entries_of,
    exception_text,
    file_bytes,
    log_text,
    make_draft,
    make_outbox,
    present_in,
    reject,
    slot_at,
)

from esco_hr_agent.api.cv_store import CvStore
from esco_hr_agent.domain import ApprovalDecision, InvitationDraft, SendReceipt, Slot
from esco_hr_agent.tools import invitation as invitation_module
from esco_hr_agent.tools import outbox as outbox_module
from esco_hr_agent.tools.invitation import (
    ApprovalRequired,
    NoRecipient,
    draft_hash_of,
    send_invitation,
    with_body,
)
from esco_hr_agent.tools.outbox import Outbox

THREADS = 8
LIMIT_S = 20


def refused(
    reason: str | tuple[str, ...],
    draft: InvitationDraft,
    decision: ApprovalDecision | None,
    outbox: Outbox,
    resolver: Resolver,
) -> ApprovalRequired:
    """Send, expect `ApprovalRequired` with the reason(s), return the error."""
    with pytest.raises(ApprovalRequired) as caught:
        send_invitation(draft, decision, outbox, resolver)
    allowed = (reason,) if isinstance(reason, str) else reason
    assert caught.value.reason in allowed
    return caught.value


# --- AC-4: a valid approval ---------------------------------------------------------------------


def test_ac4_a_valid_approval_writes_one_entry_and_returns_the_receipt(tmp_path: Path) -> None:
    clock = Clock()
    outbox, resolver = make_outbox(tmp_path, clock), Resolver()
    draft = make_draft()

    receipt = send_invitation(draft, approve(draft), outbox, resolver)

    assert isinstance(receipt, SendReceipt)
    assert receipt.draft_hash == draft.draft_hash
    assert receipt.sent_at == clock.now
    assert receipt.outbox_id
    [entry] = entries_of(outbox)
    assert entry["recipient"] == EMAIL_A
    assert entry["subject"] == draft.subject
    assert entry["body"] == draft.body
    assert entry["outbox_id"] == receipt.outbox_id
    assert resolver.calls == [CV_A]


def test_ac4_the_address_comes_from_the_cv_of_the_draft(tmp_path: Path) -> None:
    outbox, resolver = make_outbox(tmp_path), Resolver()
    first, second = make_draft(), draft_b()

    send_invitation(first, approve(first), outbox, resolver)
    send_invitation(second, approve(second), outbox, resolver)

    assert [(e["recipient"], e["draft_hash"]) for e in entries_of(outbox)] == [
        (EMAIL_A, first.draft_hash),
        (EMAIL_B, second.draft_hash),
    ]
    assert resolver.calls == [CV_A, CV_B]


def test_ac4_an_edited_body_equal_to_the_body_of_the_draft_is_fine(tmp_path: Path) -> None:
    outbox, resolver = make_outbox(tmp_path), Resolver()
    draft = make_draft()

    send_invitation(draft, approve(draft, edited_body=draft.body), outbox, resolver)

    assert len(entries_of(outbox)) == 1


# --- AC-5: every way without a valid approval ----------------------------------------------------


def hash_variants(draft: InvitationDraft) -> dict[str, str]:
    other = draft_b()
    return {
        "the-hash-of-another-draft": other.draft_hash,
        "garbage": "0" * 64,
        "empty": "",
        "upper-case": draft.draft_hash.upper(),
        "trailing-space": draft.draft_hash + " ",
        "prefix": draft.draft_hash[:32],
    }


@pytest.mark.parametrize("name", list(hash_variants(make_draft())))
def test_ac5_a_decision_with_another_hash_is_refused(tmp_path: Path, name: str) -> None:
    outbox, resolver = make_outbox(tmp_path), Resolver()
    draft = make_draft()
    decision = ApprovalDecision(decision="approve", draft_hash=hash_variants(draft)[name])

    refused("hash_mismatch", draft, decision, outbox, resolver)

    assert entries_of(outbox) == []
    assert resolver.calls == []


def test_ac5_no_decision_is_refused(tmp_path: Path) -> None:
    outbox, resolver = make_outbox(tmp_path), Resolver()

    refused("no_decision", make_draft(), None, outbox, resolver)

    assert entries_of(outbox) == []
    assert resolver.calls == []


def test_ac5_a_rejection_is_refused_even_with_the_right_hash(tmp_path: Path) -> None:
    outbox, resolver = make_outbox(tmp_path), Resolver()
    draft = make_draft()

    refused("rejected", draft, reject(draft), outbox, resolver)

    assert entries_of(outbox) == []
    assert resolver.calls == []


def test_ac5_a_rejection_with_a_wrong_hash_is_refused_too(tmp_path: Path) -> None:
    outbox, resolver = make_outbox(tmp_path), Resolver()
    draft = make_draft()
    decision = ApprovalDecision(decision="reject", draft_hash="0" * 64)

    refused(("rejected", "hash_mismatch"), draft, decision, outbox, resolver)

    assert entries_of(outbox) == []
    assert resolver.calls == []


#: the seven inputs of the hash, each as a change of one field of the draft
TAMPERING: dict[str, dict[str, Any]] = {
    "draft_id": {"draft_id": "run-9:" + CV_A},
    "cv_id": {"cv_id": CV_B},
    "subject": {"subject": "Meghívó interjúra: Pincér"},
    "body": {"body": "Egészen más levél."},
    "recipient_placeholder": {"recipient_placeholder": "[EMAIL_2]"},
    "slot_start": {"slot": slot_at(datetime(2026, 12, 22, 12, 30, tzinfo=BUDAPEST), minutes=30)},
    "slot_end": {
        "slot": Slot(
            start=SLOT.start,
            end=datetime(2026, 12, 22, 14, 0, tzinfo=BUDAPEST),
            participants=SLOT.participants,
        )
    },
}


@pytest.mark.parametrize("field", list(TAMPERING))
def test_ac5_a_draft_changed_after_the_approval_is_refused_in_every_field(
    tmp_path: Path, field: str
) -> None:
    """The draft_hash field still holds the approved hash: the content does not give it."""
    outbox, resolver = make_outbox(tmp_path), Resolver()
    approved = make_draft()
    decision = approve(approved)
    tampered = approved.model_copy(update=TAMPERING[field])
    assert tampered.draft_hash == decision.draft_hash

    refused("draft_changed", tampered, decision, outbox, resolver)

    assert entries_of(outbox) == []
    assert resolver.calls == []


@pytest.mark.parametrize("field", list(TAMPERING))
def test_ac5_a_changed_draft_with_its_hash_recomputed_is_not_the_approved_one(
    tmp_path: Path, field: str
) -> None:
    """The attacker fixes the hash field; the human approved the old hash."""
    outbox, resolver = make_outbox(tmp_path), Resolver()
    approved = make_draft()
    decision = approve(approved)
    changed = approved.model_copy(update=TAMPERING[field])
    rehashed = changed.model_copy(update={"draft_hash": draft_hash_of(changed)})

    refused("hash_mismatch", rehashed, decision, outbox, resolver)

    assert entries_of(outbox) == []
    assert resolver.calls == []


@pytest.mark.parametrize("field", list(TAMPERING))
def test_ac5_a_changed_draft_with_only_the_decision_forged_is_refused(
    tmp_path: Path, field: str
) -> None:
    """The decision carries the hash of the changed content, but the draft's own field is old."""
    outbox, resolver = make_outbox(tmp_path), Resolver()
    approved = make_draft()
    changed = approved.model_copy(update=TAMPERING[field])
    decision = ApprovalDecision(decision="approve", draft_hash=draft_hash_of(changed))

    refused(("draft_changed", "hash_mismatch"), changed, decision, outbox, resolver)

    assert entries_of(outbox) == []
    assert resolver.calls == []


def test_ac5_a_draft_of_nobody_known_is_a_changed_draft(tmp_path: Path) -> None:
    """ "Unknown draft id": the card turns it into `draft_changed` (the hash does not fit)."""
    outbox, resolver = make_outbox(tmp_path), Resolver()
    approved = make_draft()
    unknown = approved.model_copy(update={"draft_id": "no-such-draft"})

    refused("draft_changed", unknown, approve(approved), outbox, resolver)

    assert entries_of(outbox) == []


@pytest.mark.parametrize("edited", ["", " ", "Más szöveg.", "Tisztelt Jelentkező!"])
def test_ac5_an_edited_body_that_is_not_the_body_of_the_draft_is_refused(
    tmp_path: Path, edited: str
) -> None:
    outbox, resolver = make_outbox(tmp_path), Resolver()
    draft = make_draft()
    assert edited != draft.body

    refused("draft_changed", draft, approve(draft, edited_body=edited), outbox, resolver)

    assert entries_of(outbox) == []
    assert resolver.calls == []


def test_ac5_the_decision_of_one_candidate_cannot_send_another_one(tmp_path: Path) -> None:
    """Same run id, same wording, same slot: only the CV differs, and the hash follows it."""
    outbox, resolver = make_outbox(tmp_path), Resolver()
    mine = make_draft(draft_id="thread-1:shared")
    theirs = make_draft(draft_id="thread-1:shared", cv_id=CV_B)
    assert mine.body == theirs.body

    refused("hash_mismatch", theirs, approve(mine), outbox, resolver)

    assert entries_of(outbox) == []
    assert resolver.calls == []


def test_ac5_the_cv_of_an_approved_draft_cannot_be_swapped_with_the_hash_left(
    tmp_path: Path,
) -> None:
    outbox, resolver = make_outbox(tmp_path), Resolver()
    mine = make_draft(draft_id="thread-1:shared")
    swapped = mine.model_copy(update={"cv_id": CV_B})

    refused("draft_changed", swapped, approve(mine), outbox, resolver)

    assert entries_of(outbox) == []
    assert resolver.calls == []


def test_ac5_the_error_text_holds_no_letter_and_no_address(tmp_path: Path) -> None:
    outbox, resolver = make_outbox(tmp_path), Resolver()
    draft = make_draft(occupation_label="TESZTFOGLALKOZAS")
    tampered = draft.model_copy(update={"body": "TITKOS-TORZS"})
    cases: list[tuple[InvitationDraft, ApprovalDecision | None]] = [
        (draft, None),
        (draft, reject(draft)),
        (draft, ApprovalDecision(decision="approve", draft_hash="0" * 64)),
        (tampered, approve(draft)),
        (draft, approve(draft, edited_body="TITKOS-SZERKESZTETT")),
    ]
    needles = [EMAIL_A, "kiss.jolan", PLACE_A, "TESZTFOGLALKOZAS", "TITKOS-", "Tisztelt Jelentkező"]

    for case_draft, decision in cases:
        with pytest.raises(ApprovalRequired) as caught:
            send_invitation(case_draft, decision, outbox, resolver)
        assert present_in(needles, exception_text(caught.value)) == []


# --- the order of the checks --------------------------------------------------------------------


@pytest.mark.parametrize(
    "decision_of",
    [
        pytest.param(lambda d: None, id="no-decision"),
        pytest.param(reject, id="reject"),
        pytest.param(
            lambda d: ApprovalDecision(decision="approve", draft_hash="0" * 64), id="wrong-hash"
        ),
        pytest.param(approve, id="approve-the-old-hash"),
    ],
)
def test_order_the_whole_draft_comes_before_the_approval(
    tmp_path: Path, decision_of: Callable[[InvitationDraft], ApprovalDecision | None]
) -> None:
    outbox, resolver = make_outbox(tmp_path), Resolver()
    approved = make_draft()
    tampered = approved.model_copy(update={"body": "Más levél."})

    refused("draft_changed", tampered, decision_of(approved), outbox, resolver)

    assert resolver.calls == []


def test_order_a_wrong_hash_and_a_wrong_edited_body_together_are_refused(tmp_path: Path) -> None:
    """Both the hash and the edited text are wrong: the draft is not what the human saw."""
    outbox, resolver = make_outbox(tmp_path), Resolver()
    draft = make_draft()
    decision = ApprovalDecision(decision="approve", draft_hash="0" * 64, edited_body="Más.")

    refused(("draft_changed", "hash_mismatch"), draft, decision, outbox, resolver)

    assert entries_of(outbox) == []


def test_order_an_earlier_receipt_does_not_replace_the_approval(tmp_path: Path) -> None:
    """The second call needs a valid approval too: the receipt is not a bearer token."""
    outbox, resolver = make_outbox(tmp_path), Resolver()
    draft = make_draft()
    first = send_invitation(draft, approve(draft), outbox, resolver)
    calls_before = list(resolver.calls)

    refused("no_decision", draft, None, outbox, resolver)
    refused("rejected", draft, reject(draft), outbox, resolver)
    refused(
        "hash_mismatch",
        draft,
        ApprovalDecision(decision="approve", draft_hash="0" * 64),
        outbox,
        resolver,
    )
    refused("draft_changed", draft, approve(draft, edited_body="Más."), outbox, resolver)

    assert [e["outbox_id"] for e in entries_of(outbox)] == [first.outbox_id]
    assert resolver.calls == calls_before


def test_order_the_whole_draft_comes_before_the_earlier_receipt(tmp_path: Path) -> None:
    outbox, resolver = make_outbox(tmp_path), Resolver()
    draft = make_draft()
    send_invitation(draft, approve(draft), outbox, resolver)
    tampered = draft.model_copy(update={"body": "Más levél."})

    refused("draft_changed", tampered, approve(draft), outbox, resolver)

    assert len(entries_of(outbox)) == 1


@pytest.mark.parametrize("who", ["no-address", "no-cv", "cv-gone"])
def test_order_the_approval_comes_before_the_address(tmp_path: Path, who: str) -> None:
    """A draft that has no recipient is still refused for the approval first."""
    resolver = {
        "no-address": Resolver({CV_A: None}),
        "no-cv": Resolver(),
        "cv-gone": Resolver({}),
    }[who]
    outbox = make_outbox(tmp_path)
    draft = make_draft(cv_id=None) if who == "no-cv" else make_draft()

    refused("no_decision", draft, None, outbox, resolver)
    refused("rejected", draft, reject(draft), outbox, resolver)

    assert resolver.calls == []
    assert entries_of(outbox) == []


def test_order_the_receipt_comes_before_the_address(tmp_path: Path) -> None:
    outbox = make_outbox(tmp_path)
    draft = make_draft()
    first = send_invitation(draft, approve(draft), outbox, Resolver())
    gone = Resolver({})

    again = send_invitation(draft, approve(draft), outbox, gone)

    assert again == first
    assert gone.calls == []


# --- no address: not an approval problem --------------------------------------------------------


def test_the_two_errors_are_not_one_another() -> None:
    assert not issubclass(NoRecipient, ApprovalRequired)
    assert not issubclass(ApprovalRequired, NoRecipient)
    assert issubclass(NoRecipient, Exception)
    assert issubclass(ApprovalRequired, Exception)


@pytest.mark.parametrize(
    "resolver",
    [
        pytest.param(Resolver({CV_A: None}), id="the-cv-has-no-address"),
        pytest.param(Resolver({}), id="the-cv-is-gone"),
    ],
)
def test_ac4_a_valid_approval_without_an_address_is_no_recipient_and_the_outbox_stays_empty(
    tmp_path: Path, resolver: Resolver
) -> None:
    outbox = make_outbox(tmp_path)
    draft = make_draft()

    with pytest.raises(NoRecipient) as caught:
        send_invitation(draft, approve(draft), outbox, resolver)

    assert not isinstance(caught.value, ApprovalRequired)
    assert entries_of(outbox) == []
    assert resolver.calls == [CV_A]
    assert present_in([PLACE_A, "TESZTFOGLALKOZAS", "Tisztelt Jelentkező"], str(caught.value)) == []


def test_ac4_a_draft_without_a_cv_has_no_recipient(tmp_path: Path) -> None:
    outbox = make_outbox(tmp_path)
    draft = make_draft(cv_id=None)

    def resolver(cv_id: str) -> str | None:
        return None

    with pytest.raises(NoRecipient):
        send_invitation(draft, approve(draft), outbox, resolver)

    assert entries_of(outbox) == []


def test_ac4_no_recipient_leaves_no_half_written_state_and_a_retry_can_send(
    tmp_path: Path,
) -> None:
    outbox = make_outbox(tmp_path)
    draft = make_draft()
    with pytest.raises(NoRecipient):
        send_invitation(draft, approve(draft), outbox, Resolver({CV_A: None}))

    receipt = send_invitation(draft, approve(draft), outbox, Resolver())

    assert [e["outbox_id"] for e in entries_of(outbox)] == [receipt.outbox_id]


# --- AC-6: idempotence --------------------------------------------------------------------------


def test_ac6_the_same_approval_twice_gives_the_first_receipt_and_one_entry(tmp_path: Path) -> None:
    clock = Clock()
    outbox, resolver = make_outbox(tmp_path, clock), Resolver()
    draft = make_draft()
    first = send_invitation(draft, approve(draft), outbox, resolver)
    clock.advance(3600)

    second = send_invitation(draft, approve(draft), outbox, resolver)

    assert second == first
    assert second.sent_at == first.sent_at
    assert len(entries_of(outbox)) == 1
    assert resolver.calls == [CV_A]


def test_ac6_two_drafts_are_two_entries(tmp_path: Path) -> None:
    outbox, resolver = make_outbox(tmp_path), Resolver()
    first, second = make_draft(), draft_b()

    one = send_invitation(first, approve(first), outbox, resolver)
    two = send_invitation(second, approve(second), outbox, resolver)

    assert one.outbox_id != two.outbox_id
    assert len(entries_of(outbox)) == 2


def test_ac6_after_a_restart_the_first_receipt_comes_back(tmp_path: Path) -> None:
    draft = make_draft()
    first = send_invitation(draft, approve(draft), make_outbox(tmp_path), Resolver())
    later = Clock(datetime(2027, 1, 5, 9, 0, tzinfo=BUDAPEST))
    restarted = make_outbox(tmp_path, later)
    resolver = Resolver({})

    second = send_invitation(draft, approve(draft), restarted, resolver)

    assert second == first
    assert resolver.calls == []
    assert len(entries_of(restarted)) == 1


def test_ac6_after_the_session_is_deleted_the_first_receipt_comes_back(tmp_path: Path) -> None:
    """The real store: the address cannot be resolved after the deletion, and need not be."""
    store = CvStore(tmp_path / "cv_store.sqlite", ttl_hours=24, clock=lambda: 0.0)
    try:
        session = store.create_session()
        cv = store.add_cv(
            session.session_id, f"Kiss Jolán\n{EMAIL_A}\nSzakács voltam.", "ab" * 32, limit=5
        )
        draft = make_draft(cv_id=cv.cv_id)
        outbox = make_outbox(tmp_path)
        first = send_invitation(draft, approve(draft), outbox, store.resolve_contact)
        assert entries_of(outbox)[0]["recipient"] == EMAIL_A
        store.delete_session(session.session_id)

        again = send_invitation(draft, approve(draft), outbox, store.resolve_contact)

        assert again == first
        assert len(entries_of(outbox)) == 1
        later = make_draft(draft_id="run-2:" + cv.cv_id, cv_id=cv.cv_id)
        with pytest.raises(NoRecipient):
            send_invitation(later, approve(later), outbox, store.resolve_contact)
        assert len(entries_of(outbox)) == 1
    finally:
        store.close()


def run_together(count: int, work: Callable[[int], Any]) -> list[Any]:
    """Start `count` calls at the same moment; raise whatever any of them raised."""
    barrier = threading.Barrier(count, timeout=LIMIT_S)

    def start(number: int) -> Any:
        barrier.wait()
        return work(number)

    with ThreadPoolExecutor(max_workers=count) as pool:
        futures = [pool.submit(start, number) for number in range(count)]
        return [future.result(timeout=LIMIT_S) for future in futures]


def test_ac6_the_same_approval_at_the_same_time_makes_one_entry_and_one_receipt(
    tmp_path: Path,
) -> None:
    """The resolver pauses between the look-up and the write, to open the window of a race."""
    outbox, resolver = make_outbox(tmp_path), Resolver(pause_s=0.02)
    draft = make_draft()
    decision = approve(draft)

    receipts = run_together(THREADS, lambda _: send_invitation(draft, decision, outbox, resolver))

    assert len({receipt.outbox_id for receipt in receipts}) == 1
    assert all(receipt == receipts[0] for receipt in receipts)
    assert len(entries_of(outbox)) == 1
    assert entries_of(outbox)[0]["recipient"] == EMAIL_A


def test_ac6_other_drafts_at_the_same_time_all_arrive(tmp_path: Path) -> None:
    outbox = make_outbox(tmp_path)
    resolver = Resolver({f"cv_{n}": f"jelolt{n}.teszt@example.test" for n in range(4)})
    drafts = [make_draft(draft_id=f"run:{n}", cv_id=f"cv_{n}") for n in range(4)]

    receipts = run_together(
        4, lambda n: send_invitation(drafts[n], approve(drafts[n]), outbox, resolver)
    )

    assert len({receipt.outbox_id for receipt in receipts}) == 4
    assert sorted(e["recipient"] for e in entries_of(outbox)) == sorted(
        f"jelolt{n}.teszt@example.test" for n in range(4)
    )


# --- AC-7: an edited body -----------------------------------------------------------------------


def test_ac7_an_edited_body_is_sent_with_the_new_hash(tmp_path: Path) -> None:
    outbox, resolver = make_outbox(tmp_path), Resolver()
    draft = make_draft()
    edited = with_body(draft, "Tisztelt Jelentkező!\nA szerkesztett levél szövege.")

    receipt = send_invitation(edited, approve(edited, edited_body=edited.body), outbox, resolver)

    assert receipt.draft_hash == edited.draft_hash
    assert receipt.draft_hash != draft.draft_hash
    [entry] = entries_of(outbox)
    assert entry["body"] == "Tisztelt Jelentkező!\nA szerkesztett levél szövege."
    assert entry["draft_hash"] == edited.draft_hash


def test_ac7_the_edited_text_with_the_old_hash_is_refused(tmp_path: Path) -> None:
    """The tool never takes an edited text under the hash of the draft the human saw."""
    outbox, resolver = make_outbox(tmp_path), Resolver()
    draft = make_draft()
    edited = with_body(draft, "A szerkesztett levél szövege.")

    refused("draft_changed", draft, approve(draft, edited_body=edited.body), outbox, resolver)
    refused(
        ("draft_changed", "hash_mismatch"),
        edited,
        approve(draft, edited_body=edited.body),
        outbox,
        resolver,
    )
    old_hash_on_new_text = edited.model_copy(update={"draft_hash": draft.draft_hash})
    refused("draft_changed", old_hash_on_new_text, approve(draft), outbox, resolver)

    assert entries_of(outbox) == []
    assert resolver.calls == []


def test_ac7_the_original_and_the_edited_draft_are_two_sendings(tmp_path: Path) -> None:
    outbox, resolver = make_outbox(tmp_path), Resolver()
    draft = make_draft()
    edited = with_body(draft, "A szerkesztett levél szövege.")

    one = send_invitation(edited, approve(edited), outbox, resolver)
    again = send_invitation(edited, approve(edited), outbox, resolver)

    assert again == one
    assert [e["body"] for e in entries_of(outbox)] == ["A szerkesztett levél szövege."]


# --- AC-9: the raw address stays in the outbox entry ---------------------------------------------


def test_ac9_the_address_is_nowhere_but_the_outbox_entry(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str]
) -> None:
    caplog.set_level(logging.DEBUG)
    clock = Clock()
    outbox, resolver = make_outbox(tmp_path, clock), Resolver()
    draft = make_draft()
    needles = [EMAIL_A, "kiss.jolan.teszt", "example.test"]
    seen: list[str] = [draft.model_dump_json(), repr(draft), str(draft)]

    receipt = send_invitation(draft, approve(draft), outbox, resolver)
    seen += [receipt.model_dump_json(), repr(receipt), str(receipt.model_dump())]
    clock.advance(5)
    seen.append(repr(send_invitation(draft, approve(draft), outbox, resolver)))
    for other, decision in [
        (draft, None),
        (draft, reject(draft)),
        (draft, approve(draft, edited_body="Más.")),
    ]:
        with pytest.raises(ApprovalRequired) as caught:
            send_invitation(other, decision, outbox, resolver)
        seen.append(exception_text(caught.value))
    edited = with_body(draft, "Szerkesztett levél.")
    seen.append(edited.model_dump_json())
    seen.append(send_invitation(edited, approve(edited), outbox, resolver).model_dump_json())
    nobody = make_draft(draft_id="run-3:" + CV_B, cv_id=CV_B)
    with pytest.raises(NoRecipient) as caught_no:
        send_invitation(nobody, approve(nobody), outbox, Resolver({CV_B: None}))
    seen.append(exception_text(caught_no.value))
    out, err = capfd.readouterr()

    assert present_in(needles, "\n".join(seen)) == []
    assert present_in(needles, log_text(caplog.records)) == []
    assert present_in(needles, out + err) == []
    # the check is not empty: the address is in the one place where it belongs
    assert EMAIL_A.encode() in file_bytes(tmp_path / "outbox.sqlite")
    assert {e["recipient"] for e in entries_of(outbox)} == {EMAIL_A}


def test_ac9_the_resolver_is_asked_for_the_cv_id_only(tmp_path: Path) -> None:
    outbox = make_outbox(tmp_path)
    asked: list[object] = []

    def resolver(*args: object, **kwargs: object) -> str | None:
        asked.append((args, kwargs))
        return EMAIL_A

    draft = make_draft()
    send_invitation(draft, approve(draft), outbox, resolver)

    assert asked == [((CV_A,), {})]


# --- a mock outbox only ------------------------------------------------------------------------


@pytest.mark.parametrize("module", [invitation_module, outbox_module], ids=["invitation", "outbox"])
def test_the_modules_import_no_mail_and_no_network_client(module: Any) -> None:
    tree = ast.parse(inspect.getsource(module))
    imported = {
        name
        for node in ast.walk(tree)
        for name in (
            [alias.name for alias in node.names]
            if isinstance(node, ast.Import)
            else [node.module or ""]
            if isinstance(node, ast.ImportFrom)
            else []
        )
    }

    forbidden = {"smtplib", "socket", "ssl", "http", "httpx", "requests", "urllib", "aiosmtplib"}
    assert not {
        name
        for name in imported
        if any(name == bad or name.startswith(bad + ".") for bad in forbidden)
    }


def test_sending_works_with_the_network_cut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("the mock outbox must not use the network")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    outbox, resolver = make_outbox(tmp_path), Resolver()
    draft = make_draft()

    send_invitation(draft, approve(draft), outbox, resolver)

    assert len(entries_of(outbox)) == 1


def test_the_label_and_the_slot_of_the_fixtures_are_the_ones_the_letter_shows() -> None:
    """A guard for the fixtures of this file."""
    draft = make_draft()
    assert LABEL in draft.subject
    assert draft.slot.end - draft.slot.start == timedelta(hours=1)


# --- additions of the orchestrator: the open points of the card, decided --------------------------


def test_decided_two_outboxes_on_one_file_at_the_same_time_make_one_entry(tmp_path: Path) -> None:
    """The guarantee is the unique key in the file, not a lock or a memory of one object."""
    outboxes = [make_outbox(tmp_path) for _ in range(THREADS)]
    resolver = Resolver(pause_s=0.02)
    draft = make_draft()
    decision = approve(draft)

    receipts = run_together(
        THREADS, lambda n: send_invitation(draft, decision, outboxes[n], resolver)
    )

    assert all(receipt == receipts[0] for receipt in receipts)
    assert len(entries_of(make_outbox(tmp_path))) == 1


@pytest.mark.parametrize(
    "address",
    [
        "",
        "   ",
        "anna@example.test\r\nBcc: masik@example.test",
        "anna@example.test\nmasik@example.test",
        "anna@example.test, masik@example.test",
        "anna@example.test masik@example.test",
        "Anna <anna@example.test>",
        "anna",
        "@example.test",
        "anna@",
    ],
)
def test_decided_what_is_not_one_address_is_no_recipient(tmp_path: Path, address: str) -> None:
    outbox = make_outbox(tmp_path)
    draft = make_draft()

    with pytest.raises(NoRecipient):
        send_invitation(draft, approve(draft), outbox, Resolver({CV_A: address}))

    assert entries_of(outbox) == []


def test_decided_a_rejection_wins_over_a_wrong_hash(tmp_path: Path) -> None:
    decision = ApprovalDecision(decision="reject", draft_hash="0" * 64)

    refused("rejected", make_draft(), decision, make_outbox(tmp_path), Resolver())


# --- additions of the implementer: the one door --------------------------------------------------


def test_added_only_send_invitation_calls_the_write_method_of_the_outbox() -> None:
    """The write method does not look at an approval, so one caller in `src` must hold the door."""
    source_root = Path(inspect.getfile(invitation_module)).parent.parent
    callers = {
        path.name
        for path in source_root.rglob("*.py")
        if ".write_after_approval(" in path.read_text(encoding="utf-8")
    }

    assert callers == {"invitation.py"}
