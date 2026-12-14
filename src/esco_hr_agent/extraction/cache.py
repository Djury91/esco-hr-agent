"""The extraction cache (T-17, ADR-013 decision 5): the same sent text is extracted once.

An entry belongs to a scope. `demo` entries are the synthetic CVs of the demo: they are kept in a
SQLite file in the state directory. The entries of a session live in memory only and go with the
session (DESIGN 14.1), so the text of an uploaded CV is never written to the disk by this module.

A broken store is a miss, never a failed request: the error goes to the log with the key, which
holds hashes only.
"""

import asyncio
import hashlib
import logging
import sqlite3
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager, closing
from pathlib import Path
from typing import Final, Protocol

from pydantic import ValidationError

from esco_hr_agent.config import Settings
from esco_hr_agent.domain import MaskedCv
from esco_hr_agent.extraction.schemas import ExtractionResult
from esco_hr_agent.guards.cv_lines import numbered_prompt_text
from esco_hr_agent.llm.prompts import Prompt

DEMO: Final = "demo"
_SESSION: Final = "session:"
_FILE: Final = "extraction_cache.sqlite"
#: raise it when `extract.py` would make another result of the same model and text (the drop
#: rules, the continuation, `NUM_PREDICT`): the demo entries outlive an update of the code
RULES_VERSION = 1
_log = logging.getLogger(__name__)


def session_scope(session_id: str) -> str:
    """The scope of the CVs uploaded in one session."""
    return f"{_SESSION}{session_id}"


def _session_of(scope: str) -> str | None:
    """The session id of a scope, `None` for `demo`. Anything else is a programming error: a
    mistyped scope must not put the text of an uploaded CV on the disk."""
    if scope == DEMO:
        return None
    session_id = scope.removeprefix(_SESSION)
    if session_id == scope or not session_id:
        raise ValueError(f"unknown cache scope: {scope!r}")
    return session_id


def cache_key(cv: MaskedCv, prompt: Prompt, digest: str) -> str:
    """What decides the result: the text as it is sent, the prompt, the model and our rules.

    The sent text has no injection lines, so a change of the pattern list changes the key; the
    hash of the prompt file catches an edit without a new version.
    """
    text = hashlib.sha256(numbered_prompt_text(cv).encode("utf-8")).hexdigest()
    return f"{text}:{prompt.name}.v{prompt.version}:{prompt.sha256}:{digest}:r{RULES_VERSION}"


class ExtractionCache(Protocol):
    """Finished extractions by key and scope. A session also sees the `demo` entries."""

    def get(self, key: str, *, scope: str) -> ExtractionResult | None:
        """The stored result, or `None`."""
        ...

    def put(self, key: str, result: ExtractionResult, *, scope: str) -> None:
        """Store a complete result. Any other is ignored: a call that failed, the continuation
        of a `partial` result too, must be tried again (STATUS Q102)."""
        ...

    def drop_session(self, session_id: str) -> None:
        """Forget every entry of the session, also one that is still being made."""
        ...

    def single_flight(self, key: str, *, scope: str) -> AbstractAsyncContextManager[None]:
        """Hold back a second request for the same key until the first one is done."""
        ...


class _Flight:
    """The lock of one key and the number of requests that hold it or wait for it."""

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.users = 0


class StoredCache:
    """The cache in use: `demo` in a SQLite file, the sessions in memory."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._sessions: dict[str, dict[str, ExtractionResult]] = {}
        self._dropped: set[str] = set()
        self._flights: dict[tuple[asyncio.AbstractEventLoop, str, str], _Flight] = {}

    def get(self, key: str, *, scope: str) -> ExtractionResult | None:
        session = _session_of(scope)
        if session is not None and key in self._sessions.get(session, {}):
            return self._sessions[session][key]
        return self._read(key)

    def put(self, key: str, result: ExtractionResult, *, scope: str) -> None:
        session = _session_of(scope)
        if result.status != "ok":
            return
        if session is None:
            self._write(key, result)
        elif session not in self._dropped:
            self._sessions.setdefault(session, {})[key] = result

    def drop_session(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)
        self._dropped.add(session_id)

    @asynccontextmanager
    async def single_flight(self, key: str, *, scope: str) -> AsyncIterator[None]:
        # an asyncio lock never wakes a waiter of another event loop, so each loop has its own
        place = (asyncio.get_running_loop(), scope, key)
        flight = self._flights.setdefault(place, _Flight())
        flight.users += 1
        try:
            async with flight.lock:
                yield
        finally:
            flight.users -= 1
            if flight.users == 0:
                del self._flights[place]

    def _read(self, key: str) -> ExtractionResult | None:
        if not self._path.exists():
            return None
        try:
            with closing(sqlite3.connect(self._path)) as connection:
                row = connection.execute(
                    "SELECT result FROM extraction WHERE key = ?", (key,)
                ).fetchone()
            return None if row is None else ExtractionResult.model_validate_json(row[0])
        except (sqlite3.Error, OSError, ValidationError) as error:
            _note(error, key)
            return None

    def _write(self, key: str, result: ExtractionResult) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self._path)) as connection, connection:
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS extraction (key TEXT PRIMARY KEY, result TEXT)"
                )
                connection.execute(
                    "INSERT OR REPLACE INTO extraction VALUES (?, ?)",
                    (key, result.model_dump_json()),
                )
        except (sqlite3.Error, OSError) as error:
            _note(error, key)


class NoCache:
    """The cache switched off (DESIGN 15.3, 16.1): every request makes its own calls."""

    def get(self, key: str, *, scope: str) -> ExtractionResult | None:
        return None

    def put(self, key: str, result: ExtractionResult, *, scope: str) -> None:
        return None

    def drop_session(self, session_id: str) -> None:
        return None

    @asynccontextmanager
    async def single_flight(self, key: str, *, scope: str) -> AsyncIterator[None]:
        yield


def _note(error: Exception, key: str) -> None:
    """The kind of the error only: its message could quote the stored text."""
    _log.warning("cache_error: %s, key %s", type(error).__name__, key)


def create_cache(settings: Settings) -> ExtractionCache:
    """The cache that the settings ask for."""
    if settings.extraction_cache == "off":
        return NoCache()
    return StoredCache(settings.state_dir / _FILE)
