"""T-31 AC-8 and AC-10 (with the card's "Pontosítások"): the mock outbox, a file under `app-state`.

Entries are written only through `send_invitation` (the one public way in); `list_entries`,
`find` and `forget_candidates` are the others. An entry is read through `entry_dict` with the
names `recipient`, `subject`, `body`, `sent_at`, `outbox_id`, `draft_hash` (the card names the
data, not the attributes).

Deleting a session deletes what belongs to it (DESIGN 14.1): the entry stays, with its subject,
time, receipt and timestamp, but the address and the body go, in the bytes of the file too.
"""

import contextlib
import logging
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from support.invitation import (
    BUDAPEST,
    CV_A,
    CV_B,
    EMAIL_A,
    EMAIL_B,
    PLACE_A,
    PLACE_B,
    SLOT,
    Clock,
    Resolver,
    approve,
    draft_b,
    entries_of,
    entry_dict,
    file_bytes,
    make_draft,
    make_outbox,
    present_in,
)

from esco_hr_agent.api.cv_store import CvStore
from esco_hr_agent.domain import InvitationDraft, SendReceipt
from esco_hr_agent.tools.invitation import send_invitation, with_body
from esco_hr_agent.tools.outbox import Letter, Outbox, OutboxBusyError

FILE = "outbox.sqlite"


def send(outbox: Outbox, draft: InvitationDraft, resolver: Resolver | None = None) -> SendReceipt:
    return send_invitation(draft, approve(draft), outbox, resolver or Resolver())


def both(tmp_path: Path) -> tuple[Outbox, SendReceipt, SendReceipt]:
    """An outbox with the letters of candidate A and candidate B."""
    outbox = make_outbox(tmp_path)
    return outbox, send(outbox, make_draft()), send(outbox, draft_b())


# --- AC-8: the receipt and the entry ----------------------------------------------------------


def test_ac8_a_new_outbox_is_empty(tmp_path: Path) -> None:
    outbox = make_outbox(tmp_path)

    assert list(outbox.list_entries()) == []
    assert outbox.find("0" * 64) is None


def test_ac8_the_receipt_has_the_time_of_the_clock_an_id_and_the_hash(tmp_path: Path) -> None:
    clock = Clock()
    outbox = make_outbox(tmp_path, clock)
    draft = make_draft()

    receipt = send(outbox, draft)

    assert receipt.sent_at == clock.now
    assert receipt.sent_at.utcoffset() is not None
    assert isinstance(receipt.outbox_id, str) and receipt.outbox_id.strip()
    assert receipt.draft_hash == draft.draft_hash


def test_ac8_the_entry_holds_recipient_subject_body_time_and_timestamp(tmp_path: Path) -> None:
    clock = Clock()
    outbox = make_outbox(tmp_path, clock)
    draft = make_draft()

    receipt = send(outbox, draft)

    [entry] = entries_of(outbox)
    assert entry["recipient"] == EMAIL_A
    assert entry["subject"] == draft.subject
    assert entry["body"] == draft.body
    assert entry["sent_at"] == receipt.sent_at == clock.now
    assert entry["outbox_id"] == receipt.outbox_id
    assert entry["draft_hash"] == draft.draft_hash
    day = SLOT.start.date().isoformat()
    assert any(day in str(value) for key, value in entry.items() if key != "body"), entry


def test_ac8_text_comes_back_exactly_with_accents_and_line_breaks(tmp_path: Path) -> None:
    outbox = make_outbox(tmp_path)
    draft = with_body(
        make_draft(), "Tisztelt Jelentkező!\n\nŰrlap: árvíztűrő tükörfúrógép — „kész”.\n"
    )

    send(outbox, draft)

    [entry] = entries_of(outbox)
    assert entry["body"] == "Tisztelt Jelentkező!\n\nŰrlap: árvíztűrő tükörfúrógép — „kész”.\n"
    assert entry["subject"] == draft.subject


def test_ac8_entries_come_in_the_order_of_sending_with_distinct_ids_and_times(
    tmp_path: Path,
) -> None:
    clock = Clock()
    outbox = make_outbox(tmp_path, clock)
    first = send(outbox, make_draft())
    clock.advance(60)
    second = send(outbox, draft_b())

    entries = entries_of(outbox)

    assert [e["outbox_id"] for e in entries] == [first.outbox_id, second.outbox_id]
    assert first.outbox_id != second.outbox_id
    assert first.sent_at < second.sent_at
    assert [e["sent_at"] for e in entries] == [first.sent_at, second.sent_at]


def test_ac8_the_entries_survive_a_restart_and_ids_stay_unique(tmp_path: Path) -> None:
    clock = Clock()
    outbox = make_outbox(tmp_path, clock)
    first = send(outbox, make_draft())
    before = entries_of(outbox)

    restarted = make_outbox(tmp_path, Clock(datetime(2027, 1, 5, 9, 0, tzinfo=BUDAPEST)))
    second = send(restarted, draft_b())

    assert entries_of(restarted)[:1] == before
    assert len(entries_of(restarted)) == 2
    assert second.outbox_id != first.outbox_id


def test_ac8_find_gives_the_receipt_data_of_a_sent_draft_and_nothing_for_another(
    tmp_path: Path,
) -> None:
    outbox = make_outbox(tmp_path)
    draft = make_draft()
    receipt = send(outbox, draft)

    found = outbox.find(draft.draft_hash)

    assert found is not None
    assert entry_dict(found)["outbox_id"] == receipt.outbox_id
    assert entry_dict(found)["draft_hash"] == draft.draft_hash
    assert outbox.find(draft_b().draft_hash) is None
    assert outbox.find("") is None
    assert outbox.find(draft.draft_hash.upper()) is None


# --- AC-10: listed, not changed; the deletion of a session keeps the entry ----------------------


def try_to_change(entry: Any) -> None:
    """Every way a caller might alter an entry; a refusal is fine, a change is not."""
    attempts = (
        lambda: setattr(entry, "recipient", "masik@example.test"),
        lambda: setattr(entry, "body", "Más"),
        lambda: entry.__setitem__("recipient", "masik@example.test"),
    )
    for attempt in attempts:
        with contextlib.suppress(AttributeError, TypeError, ValueError):
            attempt()


def test_ac10_what_list_entries_gave_cannot_change_the_outbox(tmp_path: Path) -> None:
    outbox, _, _ = both(tmp_path)
    snapshot = entries_of(outbox)

    listed: Any = outbox.list_entries()
    for entry in list(listed):
        try_to_change(entry)
    with contextlib.suppress(AttributeError, TypeError):
        listed.clear()

    assert entries_of(outbox) == snapshot
    assert entries_of(make_outbox(tmp_path)) == snapshot


def test_ac10_the_outbox_has_no_way_to_edit_or_delete_an_entry() -> None:
    names = [name for name in dir(Outbox) if not name.startswith("_")]
    editing = ("delete", "update", "remove", "edit", "modify", "clear", "purge", "drop", "erase")

    assert [name for name in names if name.startswith(editing)] == []
    assert {"list_entries", "find", "forget_candidates"} <= set(names)


def test_ac10_deleting_the_session_does_not_delete_the_sent_entry(tmp_path: Path) -> None:
    store = CvStore(tmp_path / "cv_store.sqlite", ttl_hours=24, clock=lambda: 0.0)
    try:
        session = store.create_session()
        cv = store.add_cv(
            session.session_id, f"Kiss Jolán\n{EMAIL_A}\nSzakács.", "ab" * 32, limit=5
        )
        outbox = make_outbox(tmp_path)
        draft = make_draft(cv_id=cv.cv_id)
        receipt = send_invitation(draft, approve(draft), outbox, store.resolve_contact)

        store.delete_session(session.session_id)
        outbox.forget_candidates([cv.cv_id])

        [entry] = entries_of(outbox)
        assert entry["outbox_id"] == receipt.outbox_id
        assert entry["subject"] == draft.subject
        assert entry["sent_at"] == receipt.sent_at
        assert entry["draft_hash"] == draft.draft_hash
    finally:
        store.close()


# --- forget_candidates: the address and the body go, the rest stays -----------------------------


def test_forget_keeps_the_entry_and_drops_only_the_address_and_the_body(tmp_path: Path) -> None:
    outbox, receipt_a, _ = both(tmp_path)
    before = entries_of(outbox)

    outbox.forget_candidates([CV_A])

    after = entries_of(outbox)
    assert len(after) == 2
    erased = after[0]
    assert erased["recipient"] != EMAIL_A
    assert erased["body"] != before[0]["body"]
    assert present_in([EMAIL_A, PLACE_A], repr(erased)) == []
    rest = {key for key in before[0] if key not in {"recipient", "body"}}
    assert {key: erased[key] for key in rest} == {key: before[0][key] for key in rest}
    assert erased["outbox_id"] == receipt_a.outbox_id
    assert after[1] == before[1]


def test_forget_leaves_neither_the_address_nor_the_body_in_the_bytes_of_the_file(
    tmp_path: Path,
) -> None:
    outbox, _, _ = both(tmp_path)
    path = tmp_path / FILE
    full = file_bytes(path)
    assert EMAIL_A.encode() in full
    assert PLACE_A.encode() in full

    outbox.forget_candidates([CV_A])

    blob = file_bytes(path)
    assert EMAIL_A.encode() not in blob
    assert b"kiss.jolan" not in blob
    assert PLACE_A.encode() not in blob
    assert EMAIL_B.encode() in blob
    assert PLACE_B.encode() in blob


def test_forget_leaves_nothing_of_a_long_body_that_filled_pages(tmp_path: Path) -> None:
    """A long edited body lives in overflow pages; `secure_delete` has to clear those too."""
    outbox = make_outbox(tmp_path)
    draft = with_body(make_draft(), ("ZEBRA-HOSSZU-A " * 4000) + "\nvege")
    send(outbox, draft)
    path = tmp_path / FILE
    assert b"ZEBRA-HOSSZU-A" in file_bytes(path)

    outbox.forget_candidates([CV_A])

    assert b"ZEBRA-HOSSZU-A" not in file_bytes(path)
    assert EMAIL_A.encode() not in file_bytes(path)


def test_forget_after_a_restart_still_clears_the_file(tmp_path: Path) -> None:
    both(tmp_path)

    restarted = make_outbox(tmp_path)
    restarted.forget_candidates([CV_A])

    blob = file_bytes(tmp_path / FILE)
    assert EMAIL_A.encode() not in blob
    assert PLACE_A.encode() not in blob
    assert EMAIL_B.encode() in blob


def test_forget_is_remembered_by_a_new_outbox_on_the_same_file(tmp_path: Path) -> None:
    outbox, _, _ = both(tmp_path)
    outbox.forget_candidates([CV_A])

    again = entries_of(make_outbox(tmp_path))

    assert again == entries_of(outbox)
    assert present_in([EMAIL_A, PLACE_A], repr(again)) == []


@pytest.mark.parametrize(
    "ids",
    [
        pytest.param([CV_A], id="list"),
        pytest.param((CV_A,), id="tuple"),
        pytest.param({CV_A}, id="set"),
        pytest.param(iter([CV_A]), id="iterator"),
    ],
)
def test_forget_takes_any_collection_of_ids(tmp_path: Path, ids: Any) -> None:
    outbox, _, _ = both(tmp_path)

    outbox.forget_candidates(ids)

    assert EMAIL_A.encode() not in file_bytes(tmp_path / FILE)


def test_forget_two_candidates_at_once(tmp_path: Path) -> None:
    outbox, _, _ = both(tmp_path)

    outbox.forget_candidates([CV_A, CV_B])

    blob = file_bytes(tmp_path / FILE)
    assert present_in([EMAIL_A, EMAIL_B, PLACE_A, PLACE_B], blob.decode("utf-8", "replace")) == []
    assert len(entries_of(outbox)) == 2


@pytest.mark.parametrize(
    "ids",
    [
        pytest.param([], id="nobody"),
        pytest.param(["cv_unknown"], id="unknown"),
        pytest.param(["' OR '1'='1", "%", "_", "cv_a%"], id="sql-looking"),
    ],
)
def test_forget_of_nobody_known_changes_nothing(tmp_path: Path, ids: list[str]) -> None:
    outbox, _, _ = both(tmp_path)
    before = entries_of(outbox)

    outbox.forget_candidates(ids)

    assert entries_of(outbox) == before
    assert EMAIL_A.encode() in file_bytes(tmp_path / FILE)


def test_forget_twice_is_the_same_as_once(tmp_path: Path) -> None:
    outbox, _, _ = both(tmp_path)
    outbox.forget_candidates([CV_A])
    once = entries_of(outbox)

    outbox.forget_candidates([CV_A])

    assert entries_of(outbox) == once


def test_a_forgotten_draft_is_still_sent_once_not_twice(tmp_path: Path) -> None:
    """Idempotence outlives the deletion: the receipt stays, so a replay writes nothing new."""
    outbox = make_outbox(tmp_path)
    draft = make_draft()
    first = send(outbox, draft)
    outbox.forget_candidates([CV_A])
    gone = Resolver({})

    again = send(outbox, draft, gone)

    assert again == first
    assert gone.calls == []
    assert len(entries_of(outbox)) == 1
    assert EMAIL_A.encode() not in file_bytes(tmp_path / FILE)


def test_forget_does_not_log_what_it_removes(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    outbox, _, _ = both(tmp_path)
    caplog.set_level(logging.DEBUG)

    outbox.forget_candidates([CV_A])

    text = "\n".join(f"{r.getMessage()} {r.args!r} {vars(r)!r}" for r in caplog.records)
    assert present_in([EMAIL_A, PLACE_A, "Tisztelt Jelentkező"], text) == []


# --- additions of the implementer: a busy file and what a repr shows ------------------------------


def test_added_a_locked_file_is_a_busy_error_nothing_is_written_and_a_retry_works(
    tmp_path: Path,
) -> None:
    clock = Clock()
    outbox = Outbox(tmp_path / FILE, clock=clock, busy_timeout_s=0.2)
    other = sqlite3.connect(tmp_path / FILE, isolation_level=None)
    draft = make_draft()
    other.execute("BEGIN IMMEDIATE")
    try:
        with pytest.raises(OutboxBusyError) as caught:
            send(outbox, draft)
        with pytest.raises(OutboxBusyError):
            outbox.forget_candidates([CV_A])
    finally:
        other.execute("ROLLBACK")
        other.close()

    assert present_in([EMAIL_A, PLACE_A, draft.body], str(caught.value)) == []
    assert entries_of(outbox) == []
    receipt = send(outbox, draft)
    assert [e["outbox_id"] for e in entries_of(outbox)] == [receipt.outbox_id]


def test_added_the_repr_of_an_entry_and_a_letter_shows_neither_address_nor_text(
    tmp_path: Path,
) -> None:
    outbox, _, _ = both(tmp_path)
    draft = make_draft()
    letter = Letter(
        draft_hash=draft.draft_hash,
        cv_id=CV_A,
        recipient=EMAIL_A,
        subject=draft.subject,
        body=draft.body,
        slot_start=draft.slot.start,
        slot_end=draft.slot.end,
    )

    shown = [repr(entry) for entry in outbox.list_entries()] + [repr(letter), str(letter)]

    assert (
        present_in([EMAIL_A, EMAIL_B, PLACE_A, PLACE_B, "Tisztelt Jelentkező"], "\n".join(shown))
        == []
    )
