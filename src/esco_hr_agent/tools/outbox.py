"""The mock outbox: the log of "sent" invitations, a SQLite file under `app-state` (T-31, DESIGN 7).

Nothing is sent anywhere; the file is the proof that an approved letter left. Entries are only
added (`write_after_approval`, called by `send_invitation` alone) and read (`list_entries`,
`find`). The one change allowed is `forget_candidates`: when a session is deleted, the address and
the body of its letters go and the rest of the entry stays (DESIGN 14.1).

Sending once is the work of the file, not of this object: `draft_hash` is a unique key, and the
insert ignores a second row with the same key. Several `Outbox` objects on one file, or several
processes, still write one entry, and each caller gets the first receipt. The lock of an object only
protects its own connection. A file that stays locked past the timeout raises `OutboxBusyError`;
nothing was written, and the same call can be made again.

`secure_delete` makes SQLite overwrite what an `UPDATE` or a `DELETE` frees, overflow pages of a
long body included, and the file uses the default rollback journal (no WAL file keeps old pages).
It is set on every connection, because SQLite keeps it per connection.
"""

import secrets
import sqlite3
import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from esco_hr_agent.domain import SendReceipt

_SCHEMA = """
CREATE TABLE IF NOT EXISTS outbox (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    outbox_id TEXT NOT NULL UNIQUE,
    draft_hash TEXT NOT NULL UNIQUE,
    cv_id TEXT NOT NULL,
    recipient TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    slot_start TEXT NOT NULL,
    slot_end TEXT NOT NULL,
    sent_at TEXT NOT NULL
);
"""
_COLUMNS = "outbox_id, draft_hash, cv_id, recipient, subject, body, slot_start, slot_end, sent_at"
_BUSY_CODES = frozenset({sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED})
_LOW_BYTE = 0xFF
DEFAULT_BUSY_TIMEOUT_S = 10.0


class OutboxBusyError(Exception):
    """The outbox file stayed locked past the timeout; nothing was written."""


@dataclass(frozen=True, slots=True)
class Letter:
    """What `send_invitation` hands over for writing; its repr shows neither address nor text."""

    draft_hash: str
    cv_id: str
    recipient: str = field(repr=False)
    subject: str
    body: str = field(repr=False)
    slot_start: datetime
    slot_end: datetime


class OutboxEntry(BaseModel):
    """One "sent" letter as the outbox keeps it; the repr hides the address and the body."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    outbox_id: str
    draft_hash: str
    cv_id: str
    recipient: str = Field(repr=False)
    subject: str
    body: str = Field(repr=False)
    slot_start: datetime
    slot_end: datetime
    sent_at: datetime


def _is_busy(error: sqlite3.OperationalError) -> bool:
    return error.sqlite_errorcode & _LOW_BYTE in _BUSY_CODES


def _entry(row: tuple[str, ...]) -> OutboxEntry:
    return OutboxEntry.model_validate(dict(zip(OutboxEntry.model_fields, row, strict=True)))


def _receipt(draft_hash: str, outbox_id: str, sent_at: str) -> SendReceipt:
    return SendReceipt(
        sent_at=datetime.fromisoformat(sent_at), outbox_id=outbox_id, draft_hash=draft_hash
    )


class Outbox:
    """The mock outbox file; see the module text. Safe to share between threads."""

    def __init__(
        self,
        path: Path,
        *,
        clock: Callable[[], datetime],
        busy_timeout_s: float = DEFAULT_BUSY_TIMEOUT_S,
    ) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(
            path, timeout=busy_timeout_s, check_same_thread=False, isolation_level=None
        )
        self._clock = clock
        self._lock = threading.Lock()
        try:
            with self._guarded() as database:
                database.execute("PRAGMA secure_delete=ON")
                database.executescript(_SCHEMA)
        except BaseException:
            self._connection.close()
            raise

    def close(self) -> None:
        """Close the file; calling it again does nothing."""
        with self._lock:
            self._connection.close()

    def list_entries(self) -> tuple[OutboxEntry, ...]:
        """Every entry, oldest first. The entries cannot be changed."""
        with self._guarded() as database:
            rows = database.execute(f"SELECT {_COLUMNS} FROM outbox ORDER BY seq").fetchall()
        return tuple(_entry(row) for row in rows)

    def find(self, draft_hash: str) -> SendReceipt | None:
        """The receipt of the draft with this hash, or `None` if it was never sent."""
        with self._guarded() as database:
            row = database.execute(
                "SELECT outbox_id, sent_at FROM outbox WHERE draft_hash = ?", (draft_hash,)
            ).fetchone()
        return None if row is None else _receipt(draft_hash, row[0], row[1])

    def write_after_approval(self, letter: Letter) -> SendReceipt:
        """Add the letter and return its receipt; for `send_invitation` only, after the approval.

        Nothing here looks at an approval: the caller has checked it. Never call this from
        anywhere else. A letter whose `draft_hash` is already in the file is not added again;
        the first receipt comes back, also for two callers that write at the same moment.
        """
        sent_at = self._now()
        row = (
            f"out_{secrets.token_hex(8)}",
            letter.draft_hash,
            letter.cv_id,
            letter.recipient,
            letter.subject,
            letter.body,
            letter.slot_start.isoformat(),
            letter.slot_end.isoformat(),
            sent_at.isoformat(),
        )
        with self._transaction() as database:
            database.execute(
                f"INSERT INTO outbox ({_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(draft_hash) DO NOTHING",
                row,
            )
            kept = database.execute(
                "SELECT outbox_id, sent_at FROM outbox WHERE draft_hash = ?", (letter.draft_hash,)
            ).fetchone()
        return _receipt(letter.draft_hash, kept[0], kept[1])

    def forget_candidates(self, cv_ids: Iterable[str]) -> None:
        """Clear the address and the body of the letters to these candidates, in one transaction.

        The entry, its subject, time, receipt and timestamp stay, so the draft is still sent once.
        Unknown ids and a second call change nothing.
        """
        ids = [(cv_id,) for cv_id in dict.fromkeys(cv_ids)]
        if not ids:
            return
        with self._transaction() as database:
            database.executemany("UPDATE outbox SET recipient = '', body = '' WHERE cv_id = ?", ids)

    # Inside

    def _now(self) -> datetime:
        now = self._clock()
        if now.utcoffset() is None:
            raise ValueError("the clock of the outbox must give a timezone-aware time")
        return now

    @contextmanager
    def _guarded(self) -> Iterator[sqlite3.Connection]:
        """The connection under the lock; a file that stays locked becomes `OutboxBusyError`."""
        with self._lock:
            try:
                yield self._connection
            except sqlite3.OperationalError as error:
                if _is_busy(error):
                    raise OutboxBusyError(
                        "the outbox file is locked; nothing was written"
                    ) from None
                raise

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        """One write transaction; the write lock is taken first, so two writers never deadlock."""
        with self._guarded() as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                yield database
                database.execute("COMMIT")
            except BaseException:
                if database.in_transaction:
                    database.rollback()
                raise
