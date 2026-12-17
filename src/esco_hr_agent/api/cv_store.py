"""The raw store and the sessions (DESIGN 4.4, 14.1; ADR-011): the only place of the raw text.

A raw CV and a raw message live only here, tied to a session. The graph gets references
(`get_text`), and the address of a candidate is read only by `resolve_contact` (for the sending of
an invitation).

Memory and disk. Every session and text is in memory, so a read never waits for the disk and is
safe on the event loop. Every change is written to a SQLite file first, then to memory (a failed
write changes nothing). The write methods block: the API calls them in a worker thread. The file
survives a restart, so a session lives its 24 hours across one.

Delete means delete. `secure_delete` makes SQLite overwrite what a `DELETE` frees with zeros, and
the file uses the default rollback journal (no WAL file keeps old pages). `get_session` and every
write treat a session as gone when its time is up, before the expiry job removes it; `get_text` and
`resolve_contact` read by reference, so the caller checks the session first (`live_session`).
"""

import secrets
import sqlite3
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from esco_hr_agent.domain import CandidateAssessment, Confirmation, candidate_alias
from esco_hr_agent.guards.pii_patterns import pattern_spans
from esco_hr_agent.guards.pii_text import build_view

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    created_at REAL NOT NULL,
    thread_count INTEGER NOT NULL,
    occupation_uri TEXT,
    confirmations TEXT NOT NULL,
    assessments TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cvs (
    cv_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    ref TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    text TEXT NOT NULL
);
"""
_CONFIRMATIONS = TypeAdapter(tuple[Confirmation, ...])
_ASSESSMENTS = TypeAdapter(tuple[CandidateAssessment, ...])
_HOUR_S = 3600


def _decision_key(item: Confirmation) -> tuple[str, str, str]:
    return item.cv_id, item.occupation_uri, item.skill_uri


class UnknownSession(KeyError):  # noqa: N818 - a lookup failure, like `KeyError`
    """The session does not exist or has expired."""


class SessionFull(Exception):  # noqa: N818 - a state, not an error class by name
    """The session already holds the most CVs it may."""


class DuplicateCv(Exception):  # noqa: N818 - a state, not an error class by name
    """The session holds this text already; `alias` names the CV it came as (T-57)."""

    def __init__(self, alias: str) -> None:
        super().__init__(alias)
        self.alias = alias


def same_text(first: str, second: str) -> bool:
    """Two uploads of one CV: the words in the same order, whatever the spaces and line breaks
    between them (a pasted copy and the file seldom agree on those)."""
    return first.split() == second.split()


@dataclass(frozen=True, slots=True)
class StoredCv:
    """What the API may tell about an uploaded CV: never its text."""

    cv_id: str
    alias: str
    sha256: str


@dataclass(frozen=True, slots=True)
class Session:
    """One session as a snapshot; every change makes a new one."""

    session_id: str
    created_at: float
    cvs: tuple[StoredCv, ...] = ()
    occupation_uri: str | None = None
    confirmations: tuple[Confirmation, ...] = ()
    assessments: tuple[CandidateAssessment, ...] = ()
    thread_count: int = 0
    message_refs: tuple[str, ...] = field(default=(), repr=False)

    @property
    def thread_ids(self) -> tuple[str, ...]:
        """Every thread this session started: `<session_id>:<n>`, one per message (DESIGN 4.4)."""
        return tuple(f"{self.session_id}:{number}" for number in range(1, self.thread_count + 1))


class CvStore:
    """The raw texts and the sessions; see the module text. Implements the `RawStore` protocol."""

    def __init__(self, path: Path, *, ttl_hours: int, clock: Callable[[], float]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path, check_same_thread=False)
        self._lifetime_s = ttl_hours * _HOUR_S
        self._clock = clock
        self._lock = threading.Lock()
        self._sessions: dict[str, Session] = {}
        self._texts: dict[str, str] = {}
        try:
            self._connection.execute("PRAGMA secure_delete=ON")
            self._connection.executescript(_SCHEMA)
            self._load()
        except BaseException:
            self._connection.close()
            raise

    def close(self) -> None:
        """Close the file; calling it again does nothing."""
        with self._lock:
            self._connection.close()

    # Reading: memory only, no lock, so it is safe on the event loop.

    def get_session(self, session_id: str, *, expired_too: bool = False) -> Session | None:
        """The session, or `None` when it is unknown or expired (unless `expired_too`)."""
        session = self._sessions.get(session_id)
        if session is None or (not expired_too and self._is_expired(session)):
            return None
        return session

    def expired_ids(self) -> list[str]:
        """The sessions whose time is up and that have not been removed yet."""
        return [
            session.session_id
            for session in list(self._sessions.values())
            if self._is_expired(session)
        ]

    def get_text(self, ref: str) -> str:
        """The raw text of a CV or a message; an unknown reference raises `KeyError`."""
        return self._texts[ref]

    def resolve_contact(self, cv_id: str) -> str | None:
        """The e-mail address of the candidate, found by the same finder that masks it.

        It is the first address of the CV, the one that became `[EMAIL_1]`; `None` if there is none.
        """
        view = build_view(self.get_text(cv_id)).text
        spans = sorted(
            (span for span in pattern_spans(view) if span.kind == "EMAIL"),
            key=lambda span: span.start,
        )
        return spans[0].key if spans else None

    # Writing: blocking, call from a worker thread.

    def create_session(self) -> Session:
        """A new, empty session with an id nobody can guess."""
        session = Session(secrets.token_urlsafe(32), self._clock())
        with self._lock:
            return self._saved(session)

    def add_cv(self, session_id: str, text: str, sha256: str, *, limit: int) -> StoredCv:
        """Keep the raw text of a CV as the next one of the session. The same text twice is
        `DuplicateCv`: it would be the same candidate under two letters (T-57)."""
        with self._lock:
            session = self._live(session_id)
            for kept in session.cvs:
                if same_text(self._texts.get(kept.cv_id, ""), text):
                    raise DuplicateCv(kept.alias)
            if len(session.cvs) >= limit:
                raise SessionFull
            cv_id = self._new_ref("cv")
            cv = StoredCv(cv_id, candidate_alias(len(session.cvs)), sha256)
            with self._connection:
                self._connection.execute(
                    "INSERT INTO cvs VALUES (?, ?, ?, ?, ?)",
                    (cv_id, session_id, len(session.cvs), sha256, text),
                )
            self._texts[cv_id] = text
            self._sessions[session_id] = replace(session, cvs=(*session.cvs, cv))
            return cv

    def add_message(self, session_id: str, text: str) -> str:
        """Keep a raw message; the reference goes into `ChatRequest.message_ref`."""
        with self._lock:
            session = self._live(session_id)
            ref = self._new_ref("msg")
            with self._connection:
                self._connection.execute(
                    "INSERT INTO messages VALUES (?, ?, ?)", (ref, session_id, text)
                )
            self._texts[ref] = text
            self._sessions[session_id] = replace(session, message_refs=(*session.message_refs, ref))
            return ref

    def next_thread_id(self, session_id: str) -> str:
        """The `thread_id` of the next run; the session notes it for the deletion."""
        with self._lock:
            session = self._live(session_id)
            updated = self._saved(replace(session, thread_count=session.thread_count + 1))
            return updated.thread_ids[-1]

    def set_occupation(self, session_id: str, occupation_uri: str | None) -> None:
        """Remember the occupation the user chose."""
        self._update(session_id, occupation_uri=occupation_uri)

    def set_confirmations(self, session_id: str, confirmations: tuple[Confirmation, ...]) -> None:
        """Replace the confirmations of the session."""
        self._update(session_id, confirmations=confirmations)

    def merge_confirmations(self, session_id: str, items: Sequence[Confirmation]) -> Session:
        """Add decisions to the session; one with the same key replaces the old one.

        The key is the CV, the occupation and the skill. The session is read, merged and written
        under one lock, so two saves at the same time lose no decision. Returns the new state.
        """
        with self._lock:
            session = self._live(session_id)
            incoming = {_decision_key(item): item for item in items}
            kept = [item for item in session.confirmations if _decision_key(item) not in incoming]
            merged = (*kept, *incoming.values())
            return self._saved(replace(session, confirmations=merged))

    def put_assessment(self, session_id: str, assessment: CandidateAssessment) -> None:
        """Keep the latest assessment of a CV; the order of the CVs is the order of the upload."""
        with self._lock:
            session = self._live(session_id)
            kept = [a for a in session.assessments if a.cv_id != assessment.cv_id]
            order = {cv.cv_id: number for number, cv in enumerate(session.cvs)}
            kept = sorted([*kept, assessment], key=lambda each: order.get(each.cv_id, len(order)))
            self._saved(replace(session, assessments=tuple(kept)))

    def delete_session(self, session_id: str) -> Session | None:
        """Remove the session and every text of it from the file and from memory.

        Returns what was removed (the caller needs the thread ids), `None` for an unknown id. An
        expired session that is still here is removed too.
        """
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return None
            with self._connection:
                for table in ("messages", "cvs", "sessions"):
                    self._connection.execute(
                        f"DELETE FROM {table} WHERE session_id = ?",
                        (session_id,),
                    )
            for ref in (*(cv.cv_id for cv in session.cvs), *session.message_refs):
                self._texts.pop(ref, None)
            del self._sessions[session_id]
            return session

    # Inside

    def _is_expired(self, session: Session) -> bool:
        return self._clock() >= session.created_at + self._lifetime_s

    def _live(self, session_id: str) -> Session:
        session = self.get_session(session_id)
        if session is None:
            raise UnknownSession
        return session

    def _update(self, session_id: str, **changes: Any) -> None:
        with self._lock:
            self._saved(replace(self._live(session_id), **changes))

    def _saved(self, session: Session) -> Session:
        with self._connection:
            self._write_session(session)
        self._sessions[session.session_id] = session
        return session

    def _write_session(self, session: Session) -> None:
        self._connection.execute(
            "INSERT OR REPLACE INTO sessions VALUES (?, ?, ?, ?, ?, ?)",
            (
                session.session_id,
                session.created_at,
                session.thread_count,
                session.occupation_uri,
                _CONFIRMATIONS.dump_json(session.confirmations).decode(),
                _ASSESSMENTS.dump_json(session.assessments).decode(),
            ),
        )

    def _new_ref(self, prefix: str) -> str:
        ref = f"{prefix}_{secrets.token_hex(8)}"
        while ref in self._texts:
            ref = f"{prefix}_{secrets.token_hex(8)}"
        return ref

    def _load(self) -> None:
        cvs = self._connection.execute(
            "SELECT session_id, cv_id, position, sha256, text FROM cvs ORDER BY position"
        ).fetchall()
        messages = self._connection.execute("SELECT session_id, ref, text FROM messages").fetchall()
        for row in self._connection.execute("SELECT * FROM sessions").fetchall():
            session_id = row[0]
            mine = [cv for cv in cvs if cv[0] == session_id]
            refs = tuple(message[1] for message in messages if message[0] == session_id)
            self._sessions[session_id] = Session(
                session_id=session_id,
                created_at=row[1],
                thread_count=row[2],
                occupation_uri=row[3],
                confirmations=_CONFIRMATIONS.validate_json(row[4]),
                assessments=_ASSESSMENTS.validate_json(row[5]),
                cvs=tuple(StoredCv(cv[1], candidate_alias(cv[2]), cv[3]) for cv in mine),
                message_refs=refs,
            )
        self._texts.update({cv[1]: cv[4] for cv in cvs})
        self._texts.update({message[1]: message[2] for message in messages})
