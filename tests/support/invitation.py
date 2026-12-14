"""Builders and probes of the T-31 tests: drafts, a spy for the contact resolver, a clock, the
bytes of the outbox file, and the scan for a raw address.

Everything here is invented data. The addresses end in `example.test` / `example.invalid`.

The shape of an outbox entry is not fixed by the card beyond its fields (recipient, subject, body,
time, timestamp, plus the ids). The tests read an entry through `entry_dict` and use only:
`recipient`, `subject`, `body`, `sent_at`, `outbox_id`, `draft_hash`.
"""

import dataclasses
import logging
import time
import traceback
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from datetime import time as time_of_day
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from esco_hr_agent.domain import ApprovalDecision, InvitationDraft, Slot
from esco_hr_agent.tools.calendars import Calendar, WeeklyBand
from esco_hr_agent.tools.invitation import draft_invitation
from esco_hr_agent.tools.outbox import Outbox

BUDAPEST = ZoneInfo("Europe/Budapest")
NOW = datetime(2026, 12, 14, 10, 0, tzinfo=BUDAPEST)

CV_A = "cv_a0000000000000001"
CV_B = "cv_b0000000000000002"
EMAIL_A = "kiss.jolan.teszt@example.test"
EMAIL_B = "nagy.pal.teszt@example.invalid"
#: only the body holds these (the subject holds the label), so a byte search for them is clean
PLACE_A = "KULONLEGES-HELYSZIN-A"
PLACE_B = "KULONLEGES-HELYSZIN-B"
LABEL = "Szakács"

SLOT = Slot(
    start=datetime(2026, 12, 22, 12, 0, tzinfo=BUDAPEST),
    end=datetime(2026, 12, 22, 13, 0, tzinfo=BUDAPEST),
    participants=("Teszt Anna", "Teszt Pál"),
)


def slot_at(start: datetime, minutes: int = 60) -> Slot:
    """A slot of `minutes` from `start`; the zone of `start` is kept."""
    return Slot(start=start, end=start + timedelta(minutes=minutes), participants=("Teszt Anna",))


def make_draft(**changes: Any) -> InvitationDraft:
    """A draft of candidate A made by the real `draft_invitation`; `changes` replace arguments."""
    arguments: dict[str, Any] = {
        "draft_id": f"run-1:{CV_A}",
        "cv_id": CV_A,
        "occupation_label": LABEL,
        "slot": SLOT,
        "interviewers": ("Teszt Anna",),
        "location": f"Budapest, Teszt utca 1. ({PLACE_A})",
    }
    arguments.update(changes)
    return draft_invitation(**arguments)


def draft_b(**changes: Any) -> InvitationDraft:
    """A draft of candidate B: another run, another CV, another place."""
    arguments: dict[str, Any] = {
        "draft_id": f"run-2:{CV_B}",
        "cv_id": CV_B,
        "location": f"Budapest, Teszt utca 2. ({PLACE_B})",
    }
    arguments.update(changes)
    return make_draft(**arguments)


def approve(draft: InvitationDraft, edited_body: str | None = None) -> ApprovalDecision:
    """The approval of exactly this draft."""
    return ApprovalDecision(
        decision="approve", draft_hash=draft.draft_hash, edited_body=edited_body
    )


def reject(draft: InvitationDraft) -> ApprovalDecision:
    """The rejection of this draft (with its right hash, so only the word `reject` is wrong)."""
    return ApprovalDecision(decision="reject", draft_hash=draft.draft_hash)


class Resolver:
    """A contact resolver that records its calls; an unknown id raises `KeyError` (as the store)."""

    def __init__(self, addresses: Mapping[str, str | None] | None = None, *, pause_s: float = 0.0):
        self.addresses = {CV_A: EMAIL_A, CV_B: EMAIL_B} if addresses is None else dict(addresses)
        self.pause_s = pause_s
        self.calls: list[str] = []

    def __call__(self, cv_id: str) -> str | None:
        self.calls.append(cv_id)
        if self.pause_s:
            time.sleep(self.pause_s)
        return self.addresses[cv_id]


class Clock:
    """A settable clock with a time zone, for the outbox."""

    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


def make_outbox(directory: Path, clock: Clock | None = None, name: str = "outbox.sqlite") -> Outbox:
    """An outbox in `directory` on a fixed clock."""
    return Outbox(directory / name, clock=clock or Clock())


def entry_dict(entry: object) -> dict[str, Any]:
    """The fields of an outbox entry, whatever its class (model, dataclass or mapping)."""
    if isinstance(entry, BaseModel):
        return entry.model_dump()
    if dataclasses.is_dataclass(entry) and not isinstance(entry, type):
        return dataclasses.asdict(entry)
    if isinstance(entry, Mapping):
        return dict(entry)
    return dict(vars(entry))


def entries_of(outbox: Outbox) -> list[dict[str, Any]]:
    """Every entry of the outbox as a dict, oldest first."""
    return [entry_dict(entry) for entry in outbox.list_entries()]


def file_bytes(path: Path) -> bytes:
    """The database file and everything next to it (journal, WAL, shared memory)."""
    return b"".join(
        other.read_bytes() for other in sorted(path.parent.glob(path.name + "*")) if other.is_file()
    )


def exception_text(error: BaseException) -> str:
    """Everything a reader of the exception sees: message, args, repr, traceback with the chain."""
    return "\n".join(
        [str(error), repr(error), repr(error.args), "".join(traceback.format_exception(error))]
    )


def log_text(records: Iterable[logging.LogRecord]) -> str:
    """Every part of every log record, also what a handler would format later."""
    parts: list[str] = []
    for record in records:
        parts.extend(
            [record.getMessage(), str(record.msg), repr(record.args), str(record.exc_text)]
        )
        parts.append(repr(vars(record)))
    return "\n".join(parts)


def missing_from(needles: Iterable[str], haystack: str) -> list[str]:
    """The needles that the haystack does not contain."""
    return [needle for needle in needles if needle not in haystack]


def present_in(needles: Iterable[str], haystack: str) -> list[str]:
    """The needles that the haystack contains (the leak list; it must be empty)."""
    return [needle for needle in needles if needle in haystack]


# --- interviewer calendars (T-33 tests) --------------------------------------------------------

OWNERS = ("Teszt Anna", "Teszt Pál", "Teszt Géza")
WORKDAYS = range(5)


def free_calendars(owners: Iterable[str] = OWNERS) -> tuple[Calendar, ...]:
    """One calendar per owner without a single busy band: every working time is common."""
    return tuple(Calendar(owner=owner) for owner in owners)


def busy_mornings(owner: str, until: time_of_day = time_of_day(12)) -> Calendar:
    """A calendar that is busy from 08:00 to `until` on every working day."""
    bands = tuple(WeeklyBand(day, time_of_day(8), until) for day in WORKDAYS)
    return Calendar(owner=owner, weekly=bands)


def always_busy(owner: str) -> Calendar:
    """A calendar that is busy for the whole working time of every working day."""
    return Calendar(
        owner=owner, weekly=tuple(WeeklyBand(d, time_of_day(8), time_of_day(17)) for d in WORKDAYS)
    )
