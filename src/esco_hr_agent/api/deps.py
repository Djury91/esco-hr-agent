"""What the routes share: the running parts, the test overrides and the guards of the endpoints.

`Runtime` is built by the lifespan and lives in `app.state.runtime`. The dependencies below turn
"unknown session", "a CV of another session" and "not ready yet" into the same answers everywhere:
404 for the first two (a CV of another session is not told apart from one that does not exist) and
503, with the missing conditions, for the last (DESIGN 13).

The runs the server owns are in `RunRegistry`. One run is one task, registered by its `thread_id`
before it does anything; the response only reads its events. A delete, an expiry, a dropped
connection and the shutdown all stop that one task and wait for it, so nothing writes a checkpoint
of a session after the session is gone (T-23).
"""

import asyncio
import time
from collections import Counter
from collections.abc import Callable, Coroutine, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Annotated, Any, Final

from fastapi import Depends, HTTPException, Request
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from qdrant_client import QdrantClient

from esco_hr_agent.api.cv_store import CvStore, Session, StoredCv
from esco_hr_agent.api.ready import Readiness
from esco_hr_agent.api.schemas import StreamEvent
from esco_hr_agent.config import Settings
from esco_hr_agent.extraction.cache import ExtractionCache
from esco_hr_agent.graph.build import MainGraph
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.llm.base import LLMBackend
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.retrieval.embedder import Embedder
from esco_hr_agent.retrieval.model_files import E5_SMALL_FP32, ModelSpec
from esco_hr_agent.tools.outbox import Outbox

UNKNOWN_SESSION = "Ismeretlen vagy lejárt munkamenet."
UNKNOWN_CV = "Ismeretlen önéletrajz ebben a munkamenetben."
UNKNOWN_RUN = "Ismeretlen vagy lejárt futás."
RUN_BUSY = "Ebben a munkamenetben már fut egy kérés."
SHUTTING_DOWN = "A szolgáltatás leáll, kérlek próbáld újra később."
#: a request body may be 1 MB at most; the framework has no limit of its own
MAX_BODY_BYTES: Final = 1024 * 1024
BODY_TOO_BIG: Final = "A kérés törzse legfeljebb 1 MB lehet."


@dataclass(frozen=True, slots=True)
class DepsOverride:
    """Parts a test puts in place of the real ones; every default is the real thing.

    `poll_s` is the pause between two rounds of the background tasks (the readiness checks and
    the removal of expired sessions). `ping_s` is how long a stream may be silent before a
    `: ping` line goes out.
    """

    embedder: Embedder | None = None
    qdrant: QdrantClient | None = None
    llm_backend: LLMBackend | None = None
    model_spec: ModelSpec = E5_SMALL_FP32
    clock: Callable[[], float] = time.time
    poll_s: float = 30.0
    ping_s: float = 15.0


class RunRefused(Exception):  # noqa: N818 - a refusal, not an error class by name
    """A run cannot be registered: `reason` is `busy`, `session_gone` or `closed`."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(eq=False)
class ActiveRun:
    """One registered run: its thread, its session, its event queue and its task.

    `task` is `None` while the request is still being checked. `events` ends with `None`, and
    `closed` says that it has been put there.
    """

    thread_id: str
    session_id: str
    events: asyncio.Queue[StreamEvent | None] = field(default_factory=asyncio.Queue)
    task: asyncio.Task[None] | None = None
    closed: bool = False

    def emit(self, event: StreamEvent) -> None:
        self.events.put_nowait(event)

    def close(self) -> None:
        """Tell the reader that no event follows."""
        self.closed = True
        self.events.put_nowait(None)

    def cancel(self) -> None:
        """Ask the task to stop; it does nothing for a run that is done."""
        if self.task is not None and not self.task.done():
            self.task.cancel()


class RunRegistry:
    """The runs of this server by `thread_id`; see the module text."""

    def __init__(self) -> None:
        self._runs: dict[str, ActiveRun] = {}
        self._erasing: Counter[str] = Counter()
        self._closed = False

    def is_active(self, thread_id: str) -> bool:
        return thread_id in self._runs

    def claim(self, session_id: str, thread_id: str) -> ActiveRun:
        """Register the thread before its run is checked or written; see `check_free`."""
        self.check_free(session_id)
        run = ActiveRun(thread_id, session_id)
        self._runs[thread_id] = run
        return run

    def check_free(self, session_id: str) -> None:
        """`RunRefused` unless a run of the session can start now: one run per session.

        Two runs would race for the occupation of the session, and the one that started earlier but
        ends later would put the old choice back. A question that waits is not a run.
        """
        self._check_open(session_id)
        if any(run.session_id == session_id for run in self._runs.values()):
            raise RunRefused("busy")

    def abandon(self, run: ActiveRun) -> None:
        """Give a claim back that was never launched (the request was refused)."""
        if run.task is None:
            self.release(run)

    def launch(
        self, run: ActiveRun, work: Callable[[ActiveRun], Coroutine[Any, Any, None]]
    ) -> None:
        """Start the task of a claimed run; a session that is being erased gets none."""
        self._check_open(run.session_id)
        run.task = asyncio.create_task(work(run))
        run.task.add_done_callback(lambda _task: self.release(run))

    @contextmanager
    def erasing(self, session_id: str) -> Iterator[None]:
        """While it is open, no run of the session can start (the erase stops the running ones)."""
        self._erasing[session_id] += 1
        try:
            yield
        finally:
            self._erasing[session_id] -= 1
            if self._erasing[session_id] <= 0:
                del self._erasing[session_id]

    async def stop_session(self, session_id: str) -> None:
        """Stop the runs of a session and wait until their tasks have ended."""
        await self._stop([run for run in self._runs.values() if run.session_id == session_id])

    async def stop_all(self) -> None:
        """Stop every run (the shutdown) and refuse new ones."""
        self._closed = True
        await self._stop(list(self._runs.values()))

    def _check_open(self, session_id: str) -> None:
        if self._closed:
            raise RunRefused("closed")
        if session_id in self._erasing:
            raise RunRefused("session_gone")

    def release(self, run: ActiveRun) -> None:
        """Free the thread; the task calls it when it has nothing left to write."""
        if self._runs.get(run.thread_id) is run:
            del self._runs[run.thread_id]

    @staticmethod
    async def _stop(runs: list[ActiveRun]) -> None:
        tasks = [run.task for run in runs if run.task is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


@dataclass
class Runtime:
    """Everything the lifespan opened. `tasks` are the background tasks it stops at shutdown.

    `outbox` is the file of "sent" letters (`app-state/outbox.sqlite`); the lifespan closes it.

    `model` is the label of the backend; `graph` is the compiled graph and the `Deps` it was
    built from (`runs.main_graph`).
    """

    settings: Settings
    store: CvStore
    cache: ExtractionCache
    checkpointer: AsyncSqliteSaver
    llm: LLMClient
    readiness: Readiness
    outbox: Outbox
    model: str = ""
    ping_s: float = 15.0
    tasks: list[asyncio.Task[None]] = field(default_factory=list)
    runs: RunRegistry = field(default_factory=RunRegistry)
    graph: tuple[Deps, MainGraph] | None = None


async def get_runtime(request: Request) -> Runtime:
    runtime: Runtime = request.app.state.runtime
    return runtime


RuntimeDep = Annotated[Runtime, Depends(get_runtime)]


async def live_session(session_id: str, runtime: RuntimeDep) -> Session:
    """The session of the path; an unknown or expired one is 404."""
    session = runtime.store.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail=UNKNOWN_SESSION)
    return session


LiveSession = Annotated[Session, Depends(live_session)]


async def owned_cv(cv_id: str, session: LiveSession) -> StoredCv:
    """The CV of the path, if it belongs to the session of the path; else 404, never 403."""
    for cv in session.cvs:
        if cv.cv_id == cv_id:
            return cv
    raise HTTPException(status_code=404, detail=UNKNOWN_CV)


@dataclass(frozen=True, slots=True)
class ThreadRef:
    """A thread of a live session."""

    session: Session
    thread_id: str


async def live_thread(thread_id: str, runtime: RuntimeDep) -> ThreadRef:
    """The thread of the path (`<session_id>:<n>`); a thread of an unknown, deleted or expired
    session, or one the session never started, is 404."""
    session_id = thread_id.rpartition(":")[0]
    session = runtime.store.get_session(session_id)
    if session is None or thread_id not in session.thread_ids:
        raise HTTPException(status_code=404, detail=UNKNOWN_RUN)
    return ThreadRef(session, thread_id)


LiveThread = Annotated[ThreadRef, Depends(live_thread)]


async def ready_deps(runtime: RuntimeDep) -> Deps:
    """The dependencies of the graph; 503 with the missing conditions while any is missing."""
    deps = runtime.readiness.deps
    if deps is None:
        reasons = " ".join(runtime.readiness.reasons())
        raise HTTPException(status_code=503, detail=f"A szolgáltatás még nem kész. {reasons}")
    return deps


ReadyDeps = Annotated[Deps, Depends(ready_deps)]


def refusal(error: RunRefused) -> HTTPException:
    """The answer to a run that could not be registered."""
    if error.reason == "busy":
        return HTTPException(status_code=409, detail=RUN_BUSY)
    if error.reason == "closed":
        return HTTPException(status_code=503, detail=SHUTTING_DOWN)
    return HTTPException(status_code=404, detail=UNKNOWN_SESSION)


async def read_body(
    request: Request, limit: int = MAX_BODY_BYTES, too_big: str = BODY_TOO_BIG
) -> bytes:
    """The body, chunk by chunk, up to `limit` bytes; a longer one is 413 with the text `too_big`.

    The reading stops at the first chunk over the limit, and a declared length over it is refused
    before any chunk is taken.
    """
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise HTTPException(status_code=413, detail=too_big)
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise HTTPException(status_code=413, detail=too_big)
    return bytes(body)
