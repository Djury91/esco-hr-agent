"""What the routes share: the running parts, the test overrides and the guards of the endpoints.

`Runtime` is built by the lifespan and lives in `app.state.runtime`. The dependencies below turn
"unknown session", "a CV of another session" and "not ready yet" into the same answers everywhere:
404 for the first two (a CV of another session is not told apart from one that does not exist) and
503, with the missing conditions, for the last (DESIGN 13).
"""

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from qdrant_client import QdrantClient

from esco_hr_agent.api.cv_store import CvStore, Session, StoredCv
from esco_hr_agent.api.ready import Readiness
from esco_hr_agent.config import Settings
from esco_hr_agent.extraction.cache import ExtractionCache
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.llm.base import LLMBackend
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.retrieval.embedder import Embedder
from esco_hr_agent.retrieval.model_files import E5_SMALL_FP32, ModelSpec

UNKNOWN_SESSION = "Ismeretlen vagy lejárt munkamenet."
UNKNOWN_CV = "Ismeretlen önéletrajz ebben a munkamenetben."


@dataclass(frozen=True, slots=True)
class DepsOverride:
    """Parts a test puts in place of the real ones; every default is the real thing.

    `poll_s` is the pause between two rounds of the background tasks (the readiness checks and
    the removal of expired sessions).
    """

    embedder: Embedder | None = None
    qdrant: QdrantClient | None = None
    llm_backend: LLMBackend | None = None
    model_spec: ModelSpec = E5_SMALL_FP32
    clock: Callable[[], float] = time.time
    poll_s: float = 30.0


@dataclass
class Runtime:
    """Everything the lifespan opened. `tasks` are the background tasks it stops at shutdown."""

    settings: Settings
    store: CvStore
    cache: ExtractionCache
    checkpointer: AsyncSqliteSaver
    llm: LLMClient
    readiness: Readiness
    tasks: list[asyncio.Task[None]] = field(default_factory=list)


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


async def ready_deps(runtime: RuntimeDep) -> Deps:
    """The dependencies of the graph; 503 with the missing conditions while any is missing."""
    deps = runtime.readiness.deps
    if deps is None:
        reasons = " ".join(runtime.readiness.reasons())
        raise HTTPException(status_code=503, detail=f"A szolgáltatás még nem kész. {reasons}")
    return deps
