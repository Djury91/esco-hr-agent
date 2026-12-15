"""The FastAPI application: the factory, the lifespan and the entry point (DESIGN 11.1, 12.1).

`create_app` refuses an unsupported setting at once (a `ConfigError`), switches the LangSmith
tracing off in code and returns the app. The lifespan opens the raw store and the checkpointer,
starts the two background tasks (readiness and expiry) and, on the way out, stops the runs and
the tasks and closes everything it opened, also when the start failed half-way (`AsyncExitStack`).
The data (catalogue, index, model files) may be missing: the app starts, and `/ready` says what is
missing.
"""

import asyncio
import logging
import os
import sys
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from datetime import datetime

import aiosqlite
import langsmith
import uvicorn
from fastapi import FastAPI
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from starlette.responses import JSONResponse

from esco_hr_agent.api import (
    confirmations,
    routes_cv,
    routes_esco,
    routes_outbox,
    routes_runs,
    sessions,
)
from esco_hr_agent.api.cv_store import CvStore
from esco_hr_agent.api.deps import DepsOverride, Runtime, RuntimeDep
from esco_hr_agent.api.errors import install_error_handling
from esco_hr_agent.api.ready import Readiness
from esco_hr_agent.api.schemas import Health, ReadyResponse
from esco_hr_agent.config import ConfigError, Settings
from esco_hr_agent.extraction.cache import create_cache
from esco_hr_agent.graph.checkpoint import checkpoint_serializer
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.llm.factory import create_llm
from esco_hr_agent.tools.calendars import TIMEZONE
from esco_hr_agent.tools.outbox import Outbox

_TRACING_VARIABLES = (
    "LANGSMITH_TRACING",
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING",
    "LANGCHAIN_TRACING_V2",
)
_DEFAULT_HOST = "127.0.0.1"
_DEFAULT_PORT = 8000
#: seconds; `docker stop` kills the process after ten
_SHUTDOWN_GRACE_S = 5


def create_app(settings: Settings, deps_override: DepsOverride | None = None) -> FastAPI:
    """The application over `settings`; raises `ConfigError` for an unsupported setting."""
    checked = _validated(settings)
    _disable_tracing()
    _quiet_libraries()
    override = deps_override or DepsOverride()
    app = FastAPI(title="ESCO HR asszisztens", lifespan=_lifespan(checked, override))
    install_error_handling(app)
    app.include_router(sessions.router)
    app.include_router(routes_cv.router)
    app.include_router(routes_runs.router)
    app.include_router(confirmations.router)
    app.include_router(routes_esco.router)
    app.include_router(routes_outbox.router)
    app.add_api_route("/health", _health)
    app.add_api_route("/ready", _ready)
    return app


def _validated(settings: Settings) -> Settings:
    """The settings checked again: a copy made with `model_copy` skips the validators."""
    env = {
        name.upper(): str(value)
        for name, value in settings.model_dump(exclude={"rag"}).items()
        if value is not None
    }
    return Settings.from_env(env).model_copy(update={"rag": settings.rag})


def _disable_tracing() -> None:
    """No prompt may go to LangSmith, whatever the environment says (DESIGN 14.1)."""
    for name in _TRACING_VARIABLES:
        os.environ[name] = "false"
    langsmith.configure(enabled=False)


def _quiet_libraries() -> None:
    """No library may log what it stores: at DEBUG `aiosqlite` prints the SQL with its values, that
    is the checkpoints, and the checkpoint of a failed task holds the text of the exception."""
    logging.getLogger("aiosqlite").setLevel(logging.WARNING)


async def _health() -> Health:
    return Health()


async def _ready(runtime: RuntimeDep) -> JSONResponse:
    report: ReadyResponse = runtime.readiness.report()
    return JSONResponse(report.model_dump(), status_code=200 if report.ready else 503)


def _lifespan(
    settings: Settings, override: DepsOverride
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            app.state.runtime = await _start(settings, override, stack)
            yield

    return lifespan


async def _start(settings: Settings, override: DepsOverride, stack: AsyncExitStack) -> Runtime:
    """Open everything in order; each thing is put on the stack as soon as it is open."""
    store = await asyncio.to_thread(
        CvStore,
        settings.state_dir / "cv_store.sqlite",
        ttl_hours=settings.session_ttl_hours,
        clock=override.clock,
    )
    stack.callback(store.close)
    now = _budapest_time(override.clock)
    outbox = await asyncio.to_thread(Outbox, settings.state_dir / "outbox.sqlite", clock=now)
    stack.callback(outbox.close)
    checkpointer = await _open_checkpointer(settings, stack)
    backend = override.llm_backend or create_llm(settings)
    llm = LLMClient(backend)
    cache = create_cache(settings)
    readiness = Readiness(
        settings=settings,
        backend=backend,
        llm=llm,
        cache=cache,
        raw_store=store,
        outbox=outbox,
        contact_of=store.resolve_contact,
        now=now,
        model_spec=override.model_spec,
        embedder=override.embedder,
        qdrant=override.qdrant,
    )
    stack.callback(readiness.close)
    runtime = Runtime(
        settings,
        store,
        cache,
        checkpointer,
        llm,
        readiness,
        outbox,
        model=backend.model,
        ping_s=override.ping_s,
    )
    runtime.tasks = [
        asyncio.create_task(readiness.run_forever(override.poll_s)),
        asyncio.create_task(sessions.expire_forever(runtime, override.poll_s)),
    ]
    stack.push_async_callback(_stop, runtime.tasks)
    # Last in, first out: the runs end before the tasks, the checkpoint file and the store close.
    stack.push_async_callback(runtime.runs.stop_all)
    return runtime


def _budapest_time(clock: Callable[[], float]) -> Callable[[], datetime]:
    """The clock of the graph and of the outbox: the time of `clock` in Europe/Budapest."""

    def now() -> datetime:
        return datetime.fromtimestamp(clock(), TIMEZONE)

    return now


async def _open_checkpointer(settings: Settings, stack: AsyncExitStack) -> AsyncSqliteSaver:
    """The checkpoint file, with the strict serializer and zeroing of deleted content."""
    connection = await aiosqlite.connect(settings.state_dir / "checkpoints.sqlite")
    stack.push_async_callback(connection.close)
    await connection.execute("PRAGMA secure_delete=ON")
    saver = AsyncSqliteSaver(connection, serde=checkpoint_serializer())
    await saver.setup()
    return saver


async def _stop(tasks: list[asyncio.Task[None]]) -> None:
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


def main(env: Mapping[str, str] | None = None) -> int:
    """Start the server. A setting that cannot be used is one line on stderr and exit code 2."""
    values = os.environ if env is None else env
    try:
        app = create_app(Settings.from_env(values))
        port = _port(values)
    except ConfigError as error:
        print(f"Hiba: {error}", file=sys.stderr)
        return 2
    # No access log: the session id is in the address, and whoever knows it reaches the session.
    # The server waits this long for open streams; then the lifespan stops the runs that are left.
    uvicorn.run(
        app,
        host=values.get("API_HOST", _DEFAULT_HOST),
        port=port,
        access_log=False,
        timeout_graceful_shutdown=_SHUTDOWN_GRACE_S,
    )
    return 0


def _port(values: Mapping[str, str]) -> int:
    text = values.get("API_PORT", str(_DEFAULT_PORT))
    if not text.isdigit():
        raise ConfigError("API_PORT: egész szám kell")
    return int(text)


if __name__ == "__main__":
    raise SystemExit(main())
