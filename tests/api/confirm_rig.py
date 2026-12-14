"""Helpers of the tests of the confirmation endpoint (T-24): sessions with stored assessments.

The endpoint recalculates from what the session stores (DESIGN 11.3), so most tests do not run the
graph: `seed` puts CVs into a session, `assess` stores the assessment a run would have stored. The
real search of the app cannot offer a skill that no label of the mini catalogue names, so this is
also the only way to get a `pending` row without a second mock. The tests that must see a real run
(AC-4, AC-15) use `send` and `switch`.

`Overlap` makes two writes meet at a known point: it holds the first write of the store at its
first step and tells when the second save has reached the store (it waits for the lock, or it
writes without one). Nothing waits for a time to pass.
"""

import hashlib
import logging
import sqlite3
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response  # the client of `TestClient` (a dependency of Starlette)
from support.assess import S1, S3, S5, CvCase, kitchen_cv
from support.esco import COOK
from support.extraction import cv_from_lines
from support.matching import occupation_ref

from api.api_rig import runtime_of
from api.run_rig import ASK, Event, resume, send, thread_of
from esco_hr_agent.api.cv_store import CvStore
from esco_hr_agent.api.deps import Runtime
from esco_hr_agent.domain import CandidateAssessment, Mention, candidate_alias
from esco_hr_agent.extraction.rows import build_rows
from esco_hr_agent.rag.state import RagHit, Verdict
from esco_hr_agent.tools.skill_gap import fully_read, gap_of_rows

WAIT_S = 10


# --- sessions ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Seeded:
    """A session of the store with its CVs: the cases and the ids the store gave them."""

    session_id: str
    cases: tuple[CvCase, ...]
    cv_ids: tuple[str, ...]

    def line(self, position: int, fragment: str) -> int:
        """The number of the first line of the CV at `position` that holds `fragment`."""
        return self.cases[position].line(fragment)


def seed(runtime: Runtime, *cases: CvCase, occupation: str | None = COOK) -> Seeded:
    """A session with the raw CVs in it and, unless `occupation` is `None`, its occupation set."""
    store = runtime.store
    session = store.create_session()
    cv_ids = tuple(
        store.add_cv(
            session.session_id, case.raw, hashlib.sha256(case.raw.encode()).hexdigest(), limit=5
        ).cv_id
        for case in cases
    )
    if occupation is not None:
        store.set_occupation(session.session_id, occupation)
    return Seeded(session.session_id, tuple(cases), cv_ids)


def mention(case: CvCase, fragment: str, verdict: Verdict, *uris: str) -> Mention:
    """A mention on the line of the case that holds `fragment`; the candidates are `uris`."""
    line = case.line(fragment)
    return Mention(
        line=line,
        text=case.lines[line - 1],
        hu_term=fragment,
        en_term=fragment,
        verdict=verdict,
        candidates=tuple(RagHit(uri, "címke", "hu", 0.9) for uri in uris),
    )


def kitchen_mentions(case: CvCase) -> tuple[Mention, ...]:
    """What a run finds in `kitchen_cv`: `S1`, `S3` exact, `S5` offered, one finding nothing."""
    return (
        mention(case, "Ételek elkészítése", "exact", S1),
        mention(case, "Konyhai eszközök", "exact", S3),
        mention(case, "áruátvétel", "ambiguous", S5),
        mention(case, "Szabadidő", "insufficient"),
    )


def assess(
    runtime: Runtime,
    seeded: Seeded,
    position: int,
    mentions: Sequence[Mention],
    *,
    status: str = "ok",
    unread_lines: Sequence[int] = (),
    occupation: str = COOK,
    stamped: bool = True,
) -> CandidateAssessment:
    """Store the assessment `assess_candidate` would have made for the CV at `position`.

    `stamped=False` leaves the occupation out, as an assessment saved before the field existed.
    An `unreadable` or `llm_error` assessment has no mentions, no rows and no gap, as in the node.
    """
    deps = runtime.readiness.deps
    assert deps is not None
    cv_id = seeded.cv_ids[position]
    failed = status in ("unreadable", "llm_error")
    fields: dict[str, Any] = {
        "cv_id": cv_id,
        "alias": candidate_alias(position),
        "status": status,
        "mentions": () if failed else tuple(mentions),
        "unread_lines": tuple(unread_lines),
    }
    if stamped:
        fields["occupation_uri"] = occupation
    draft = CandidateAssessment(**fields)
    if failed:
        stored = draft
    else:
        reference = occupation_ref(deps.catalogue, occupation)
        masked = cv_from_lines(list(seeded.cases[position].lines), cv_id)
        rows = build_rows(masked, draft.mentions, reference, (), deps.catalogue)
        gap = gap_of_rows(occupation, rows, deps.catalogue, complete=fully_read(draft))
        stored = draft.model_copy(update={"rows": rows, "gap": gap})
    runtime.store.put_assessment(seeded.session_id, stored)
    return stored


def kitchens(runtime: Runtime, *tags: str) -> Seeded:
    """A session of one `kitchen_cv` per tag, every one assessed for the cook, upload order."""
    cases = [kitchen_cv(f"cv-{tag}", tag) for tag in tags]
    seeded = seed(runtime, *cases)
    for position, case in enumerate(cases):
        assess(runtime, seeded, position, kitchen_mentions(case))
    return seeded


def switch(client: TestClient, session_id: str, occupation: str, **fields: Any) -> list[Event]:
    """Choose `occupation` with the "módosítom" button: a run that asks, and the answer to it.

    The intent is a `job_profile` unless `fields` say `intent_hint`. No model call is planned.
    """
    events = send(client, session_id, ASK, reselect=True, **fields)
    assert events[-1].name == "interrupt"
    return resume(client, thread_of(events), {"clarify": {"choice": occupation}})


# --- requests and answers ----------------------------------------------------------------------


def item(cv_id: str, skill: str, decision: str | None, line: object) -> dict[str, Any]:
    """One item of a batch; `line` is always sent (as `null` when there is none)."""
    return {"cv_id": cv_id, "skill_uri": skill, "decision": decision, "line": line}


def has(cv_id: str, skill: str, line: int | None) -> dict[str, Any]:
    return item(cv_id, skill, "has", line)


def has_not(cv_id: str, skill: str, line: int | None = None) -> dict[str, Any]:
    return item(cv_id, skill, "has_not", line)


def path(session_id: str) -> str:
    return f"/v1/sessions/{session_id}/confirmations"


def put(
    client: TestClient, session_id: str, items: Sequence[object], occupation: str = COOK
) -> Response:
    return client.put(path(session_id), json={"occupation_uri": occupation, "items": list(items)})


def candidate_of(body: dict[str, Any], cv_id: str) -> dict[str, Any]:
    (found,) = [each for each in body["candidates"] if each["cv_id"] == cv_id]
    assert isinstance(found, dict)
    return found


def states(candidate: dict[str, Any]) -> dict[str, tuple[str, str | None]]:
    """The state and the origin of every row of a candidate, by skill URI."""
    return {row["uri"]: (row["state"], row["origin"]) for row in candidate["rows"]}


def evidence(candidate: dict[str, Any]) -> dict[str, list[int]]:
    return {row["uri"]: row["evidence_lines"] for row in candidate["rows"]}


def coverage(body: dict[str, Any], cv_id: str) -> float | None:
    gap = candidate_of(body, cv_id)["gap"]
    if gap is None:
        return None
    value = gap["essential_coverage"]
    assert value is None or isinstance(value, float)
    return value


def saved(runtime: Runtime, session_id: str) -> dict[tuple[str, str, str], tuple[str, int | None]]:
    """The decisions of the session by key `(cv_id, occupation_uri, skill_uri)`."""
    session = runtime.store.get_session(session_id)
    assert session is not None
    return {
        (each.cv_id, each.occupation_uri, each.skill_uri): (each.decision, each.line)
        for each in session.confirmations
    }


def ours(caplog: pytest.LogCaptureFixture) -> str:
    """The log lines of this server (the test client logs the address of its own requests)."""
    skipped = ("httpx", "httpcore")
    return "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith(skipped))


def debug_log(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)


def runtime_for(client: TestClient) -> Runtime:
    return runtime_of(client)


# --- two writes that meet ------------------------------------------------------------------------


class Overlap:
    """Holds the first write of `store` until the second save is known to have reached it.

    `held` is set while the first write waits at its first step (it has read the session and
    decided what to write). `second_save_arrived` is true as soon as another thread waits for the
    lock of the store (a store that merges under the lock) or starts a write of its own (a store
    that does not): at that moment the test lets the first write go. With a lock the second save
    can only finish after the first; without one it has already written, and the first write then
    overwrites it.
    """

    def __init__(self, store: CvStore, monkeypatch: pytest.MonkeyPatch) -> None:
        self.held = threading.Event()
        self.contended = threading.Event()
        self.second_write = threading.Event()
        self.go = threading.Event()
        self._writes = 0
        self._counting = threading.Lock()
        monkeypatch.setattr(store, "_connection", _HeldConnection(store._connection, self))
        monkeypatch.setattr(store, "_lock", _ProbedLock(store._lock, self))

    @property
    def second_save_arrived(self) -> bool:
        return self.contended.is_set() or self.second_write.is_set()

    def count_write(self) -> int:
        with self._counting:
            number = self._writes
            self._writes += 1
        return number

    def release(self) -> None:
        self.go.set()


class _HeldConnection:
    """The connection of the store; the first `with` on it waits for `Overlap.go`."""

    def __init__(self, real: sqlite3.Connection, overlap: Overlap) -> None:
        self._real = real
        self._overlap = overlap

    def __enter__(self) -> sqlite3.Connection:
        if self._overlap.count_write() == 0:
            self._overlap.held.set()
            assert self._overlap.go.wait(WAIT_S), "the test never let the first write go"
        else:
            self._overlap.second_write.set()
        return self._real.__enter__()

    def __exit__(self, *error: Any) -> None:
        self._real.__exit__(*error)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


class _ProbedLock:
    """The lock of the store; it says when a thread has to wait for it."""

    def __init__(self, inner: Any, overlap: Overlap) -> None:
        self._inner = inner
        self._overlap = overlap

    def __enter__(self) -> bool:
        if not self._inner.acquire(blocking=False):
            self._overlap.contended.set()
            self._inner.acquire()
        return True

    def __exit__(self, *error: Any) -> None:
        self._inner.release()
