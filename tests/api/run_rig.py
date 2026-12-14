"""Helpers of the tests of the runs (T-23): scripted models, the SSE reader, an async harness.

`scripted` puts a mock LLM into a `World` before the app starts. `StuckBackend` holds a call until
the test lets it go (or the call is cancelled), so a test can act while a run is in the middle of
a model call without sleeping. `serving` starts the whole app on the loop of the test, which makes
requests that overlap, a request that is dropped half-way and a shutdown with a run in flight
ordinary code; `RawCall` is the request that the test can drop.
"""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable, Mapping, MutableMapping, Sequence
from contextlib import AbstractContextManager, asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from support.assess import EXACT_S1, EXACT_S3, EXTRACT, CvAnswers, CvCase, case_of
from support.esco import COOK
from support.graph import FINE_SUMMARY, PLAN, SUMMARY, plan_json

from api.api_rig import World, on_app_loop, running, runtime_of
from esco_hr_agent.api.deps import Runtime
from esco_hr_agent.api.runs import main_graph, run_config
from esco_hr_agent.llm.base import LlmRequest, RawChat
from esco_hr_agent.llm.mock import MockBackend, Script, ScriptItem

#: the job title is in the message: the occupation is taken without a question
MESSAGE = "Szakácsot keresek az éttermembe"
#: the job title is not in the message: the run asks which of the five occupations is meant
ASK = "Valakit keresek a konyhára, aki ételeket készít"
TITLE = "szakács"
OCCUPATION_CHOICE = "occupation_choice"
THE_COOK = COOK


@dataclass(frozen=True)
class Event:
    """One event of a stream."""

    name: str
    data: dict[str, Any]


def parse_sse(text: str) -> list[Event]:
    """The events of a stream; the comment lines (pings) are not events."""
    events: list[Event] = []
    for block in text.split("\n\n"):
        lines = [line for line in block.split("\n") if line]
        if not lines or all(line.startswith(":") for line in lines):
            continue
        name = next(line[len("event: ") :] for line in lines if line.startswith("event: "))
        data = "".join(line[len("data: ") :] for line in lines if line.startswith("data: "))
        events.append(Event(name, json.loads(data)))
    return events


def state_bytes(directory: Path) -> bytes:
    """The content of every file below the directory, also while the app has them open.

    The shared-memory file of SQLite (`-shm`) is locked while a write is going on (Windows); it
    holds an index of the log, never the data, so a file that cannot be read is skipped.
    """
    chunks: list[bytes] = []
    for path in directory.rglob("*"):
        if path.is_file():
            try:
                chunks.append(path.read_bytes())
            except PermissionError:
                continue
    return b"".join(chunks)


def names(events: Sequence[Event]) -> list[str]:
    return [event.name for event in events]


def nodes(events: Sequence[Event], kind: str, *, parent: str | None = None) -> list[str]:
    """The node names of the `node_start` or `node_end` events of one level, in order."""
    return [e.data["node"] for e in events if e.name == kind and e.data["parent"] == parent]


def only(events: Sequence[Event], name: str) -> Event:
    (found,) = [event for event in events if event.name == name]
    return found


def calm(world: World, **changes: Any) -> AbstractContextManager[TestClient]:
    """`running` with background tasks that sleep between rounds: they would spin the loop, which
    the runs share, thousands of times a second (the readiness is checked at once anyway)."""
    return running(world, **{"poll_s": 5.0, **changes})


def cook_cv(tag: str = "alfa") -> CvCase:
    """A synthetic CV with two exact skills of the cook and no personal data."""
    return case_of(f"cv-{tag}", tag, [EXACT_S1, EXACT_S3])


def scripted(
    world: World,
    *,
    plans: Script = (),
    cvs: Sequence[CvCase] = (),
    backend: MockBackend | None = None,
    **more: Script,
) -> MockBackend:
    """Put a scripted mock into the world: plans in order, the CV answers by CV, a fine summary."""
    responses: dict[str, Script] = {SUMMARY: lambda _request: FINE_SUMMARY}
    if plans:
        responses[PLAN] = plans if callable(plans) else list(plans)
    if cvs:
        responses[EXTRACT] = CvAnswers(cvs)
    responses.update(more)
    chosen = backend if backend is not None else MockBackend.from_responses(responses)
    world.backend = chosen
    return chosen


def plans_for(intent: str, times: int = 1, title: str | None = TITLE) -> list[str]:
    return [plan_json(intent, title)] * times


class StuckBackend(MockBackend):
    """A mock with one slot, like the model server: a call to `stuck_on` waits for `release`.

    `entries` counts the calls that have waited (`entered` says at least one has); `cancelled`
    counts those that were cancelled while they waited; the first `let_through` calls to
    `stuck_on` are answered at once. The slot is a lock, so a call that is still waiting keeps the
    next one out: a cancelled call must give the slot back.
    """

    def __init__(
        self, responses: Mapping[str, Script], *, stuck_on: str = PLAN, stuck_calls: int = 1
    ) -> None:
        super().__init__(responses)
        self._stuck_on = stuck_on
        self._stuck_calls = stuck_calls
        self.let_through = 0
        self.release = asyncio.Event()
        self.slot = asyncio.Lock()
        self.entered = False
        self.entries = 0
        self.cancelled = 0

    async def chat(self, request: LlmRequest, json_schema: dict[str, Any] | None) -> RawChat:
        async with self.slot:
            if request.prompt_name == self._stuck_on and self.let_through > 0:
                self.let_through -= 1
            elif request.prompt_name == self._stuck_on and self._stuck_calls > 0:
                self._stuck_calls -= 1
                self.entered = True
                self.entries += 1
                try:
                    await self.release.wait()
                except asyncio.CancelledError:
                    self.cancelled += 1
                    raise
            return await super().chat(request, json_schema)


def stuck(
    world: World,
    *,
    plans: Sequence[ScriptItem] = (),
    stuck_on: str = PLAN,
    stuck_calls: int = 1,
    **more: Script,
) -> StuckBackend:
    """A `StuckBackend` with the usual scripts, put into the world."""
    responses: dict[str, Script] = {SUMMARY: lambda _request: FINE_SUMMARY}
    if plans:
        responses[PLAN] = list(plans)
    responses.update(more)
    backend = StuckBackend(responses, stuck_on=stuck_on, stuck_calls=stuck_calls)
    world.backend = backend
    return backend


# --- the blocking client (TestClient) ----------------------------------------------------------


def new_session(client: TestClient) -> str:
    return str(client.post("/v1/sessions").json()["session_id"])


def upload(client: TestClient, session_id: str, case: CvCase) -> str:
    response = client.post(
        f"/v1/sessions/{session_id}/cvs", content=case.raw, headers={"content-type": "text/plain"}
    )
    assert response.status_code == 201
    return str(response.json()["cv_id"])


def send(client: TestClient, session_id: str, message: str = MESSAGE, **fields: Any) -> list[Event]:
    """Post a message that must be accepted and read the whole stream."""
    response = client.post(
        f"/v1/sessions/{session_id}/messages", json={"message": message, **fields}
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return parse_sse(response.text)


def resume(client: TestClient, thread_id: str, value: object) -> list[Event]:
    """Resume a run with `value` as the whole body; the stream must be accepted."""
    response = client.post(f"/v1/runs/{thread_id}/resume", json=value)
    assert response.status_code == 200, response.text
    return parse_sse(response.text)


def thread_of(events: Sequence[Event]) -> str:
    threads = {event.data["thread_id"] for event in events}
    assert len(threads) == 1
    return str(threads.pop())


def paused(client: TestClient, session_id: str, **fields: Any) -> tuple[str, list[Event]]:
    """A run that stops at the question of the occupation: its thread and its events."""
    events = send(client, session_id, ASK, **fields)
    assert events[-1].name == "interrupt"
    return thread_of(events), events


def graph_values(client: TestClient, thread_id: str) -> dict[str, Any]:
    """The state the checkpoint holds for the thread (the test may read all of it)."""
    runtime = runtime_of(client)

    async def read() -> dict[str, Any]:
        return await _values(runtime, thread_id)

    return on_app_loop(client, read)


async def _values(runtime: Runtime, thread_id: str) -> dict[str, Any]:
    deps = runtime.readiness.deps
    assert deps is not None
    snapshot = await main_graph(runtime, deps).aget_state(run_config(runtime, thread_id))
    return dict(snapshot.values)


def option_uris(interrupt: Event) -> list[str]:
    return [option["uri"] for option in interrupt.data["payload"]["options"]]


# --- the async harness -------------------------------------------------------------------------


async def until(condition: Callable[[], bool], what: str, timeout_s: float = 10) -> None:
    """Poll on the loop of the test until `condition` holds."""
    deadline = time.monotonic() + timeout_s
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for: {what}")
        await asyncio.sleep(0.005)


@dataclass
class Served:
    """The app running on the loop of the test, with an HTTP client over it."""

    app: FastAPI
    http: httpx.AsyncClient
    world: World

    @property
    def runtime(self) -> Runtime:
        runtime: Runtime = self.app.state.runtime
        return runtime

    async def session(self) -> str:
        return str((await self.http.post("/v1/sessions")).json()["session_id"])

    async def upload(self, session_id: str, case: CvCase) -> str:
        response = await self.http.post(
            f"/v1/sessions/{session_id}/cvs",
            content=case.raw,
            headers={"content-type": "text/plain"},
        )
        assert response.status_code == 201
        return str(response.json()["cv_id"])

    def post_message(
        self, session_id: str, message: str = MESSAGE, **fields: Any
    ) -> "asyncio.Task[httpx.Response]":
        """A message in flight: the task ends with the stream."""
        request = self.http.post(
            f"/v1/sessions/{session_id}/messages", json={"message": message, **fields}
        )
        return asyncio.create_task(request)

    async def message(self, session_id: str, message: str = MESSAGE, **fields: Any) -> list[Event]:
        response = await self.post_message(session_id, message, **fields)
        assert response.status_code == 200, response.text
        return parse_sse(response.text)

    async def values(self, thread_id: str) -> dict[str, Any]:
        return await _values(self.runtime, thread_id)

    async def run_view(self, thread_id: str) -> dict[str, Any]:
        response = await self.http.get(f"/v1/runs/{thread_id}")
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        return body

    def raw_call(self, path: str, body: Mapping[str, Any]) -> "RawCall":
        return RawCall(self.app, path, json.dumps(body).encode())


@asynccontextmanager
async def serving(world: World, **changes: Any) -> AsyncIterator[Served]:
    """Start the app (lifespan included) on this loop, wait until it is ready, stop it after."""
    app = world.app(override=world.override(**{"poll_s": 5.0, **changes}))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            served = Served(app, http, world)
            await until(lambda: served.runtime.readiness.deps is not None, "the app to be ready")
            yield served


class RawCall:
    """A POST that the test drives by hand: it sees the stream as it comes and can drop the call.

    `disconnect` is what a client that goes away does: the next `receive` of the app answers
    `http.disconnect`.
    """

    def __init__(self, app: FastAPI, path: str, body: bytes) -> None:
        self._app = app
        self._path = path
        self._body = body
        self._sent_body = False
        self._gone = asyncio.Event()
        self._chunks: list[bytes] = []
        self.status: int | None = None
        self.task: asyncio.Task[None] | None = None

    @property
    def text(self) -> str:
        return b"".join(self._chunks).decode()

    def start(self) -> None:
        self.task = asyncio.create_task(self._app(self._scope(), self._receive, self._send))

    def disconnect(self) -> None:
        self._gone.set()

    async def finished(self) -> None:
        assert self.task is not None
        await asyncio.wait_for(self.task, 10)

    def _scope(self) -> dict[str, Any]:
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(self._body)).encode()),
        ]
        return {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": self._path,
            "raw_path": self._path.encode(),
            "query_string": b"",
            "root_path": "",
            "headers": headers,
            "server": ("test", 80),
            "client": ("127.0.0.1", 1),
        }

    async def _receive(self) -> dict[str, Any]:
        if not self._sent_body:
            self._sent_body = True
            return {"type": "http.request", "body": self._body, "more_body": False}
        await self._gone.wait()
        return {"type": "http.disconnect"}

    async def _send(self, message: MutableMapping[str, Any]) -> None:
        if message["type"] == "http.response.start":
            self.status = message["status"]
        elif message["type"] == "http.response.body":
            self._chunks.append(message.get("body", b""))
