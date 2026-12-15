"""Helpers of the API tests (T-22): a data folder with the mini index, the app on top of it.

`build_world` writes what the API reads at start: the mini catalogue, the four BM25 files, a tiny
stand-in for the model files (the real ones are 470 MB) and a filled in-memory Qdrant. `running`
starts the app with the mock LLM over that world and waits until `/ready` says yes.
"""

import asyncio
import hashlib
import shutil
import time
from collections.abc import Callable, Coroutine, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, get_args

from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableConfig
from qdrant_client import QdrantClient
from support.esco import MINI_RELEASE, mini_records

from esco_hr_agent.api.app import create_app
from esco_hr_agent.api.deps import DepsOverride, Runtime
from esco_hr_agent.config import Settings
from esco_hr_agent.domain import ChatRequest
from esco_hr_agent.esco.catalogue import build_catalogue
from esco_hr_agent.esco.models import Kind
from esco_hr_agent.graph.build import build_graph
from esco_hr_agent.graph.nodes.guard import GUARD_INPUT
from esco_hr_agent.ingest.pipeline import CATALOGUE_FILE, lexical_file_name
from esco_hr_agent.llm.base import LLMBackend
from esco_hr_agent.llm.mock import MockBackend
from esco_hr_agent.retrieval.bm25 import Bm25Index, Lang
from esco_hr_agent.retrieval.documents import dense_text
from esco_hr_agent.retrieval.embedder import HashEmbedder
from esco_hr_agent.retrieval.model_files import ModelFile, ModelSpec, model_directory
from esco_hr_agent.retrieval.vector_store import (
    VectorStore,
    embedder_collection_name,
    point_from_record,
)

KINDS: tuple[Kind, ...] = get_args(Kind)
LANGS: tuple[Lang, ...] = get_args(Lang)
TEST_FILES = {"onnx/model.onnx": b"model bytes", "onnx/tokenizer.json": b"tokenizer bytes"}
TEST_SPEC = ModelSpec(
    repo="test/model",
    revision="0" * 40,
    files=tuple(
        ModelFile(path, len(content), hashlib.sha256(content).hexdigest())
        for path, content in TEST_FILES.items()
    ),
)
POLL_S = 0.01
CALENDAR_SOURCE = Path(__file__).resolve().parents[2] / "data" / "synthetic" / "calendars"


class FakeClock:
    """A clock the test moves by hand."""

    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, hours: float) -> None:
        self.now += hours * 3600


@dataclass
class World:
    """The folders and the stand-ins an app is started over; a test may spoil any part first."""

    data_dir: Path
    state_dir: Path
    qdrant: QdrantClient
    clock: FakeClock = field(default_factory=FakeClock)
    backend: LLMBackend = field(default_factory=lambda: MockBackend.from_responses({}))

    @property
    def index_dir(self) -> Path:
        return self.data_dir / "index"

    def settings(self, **changes: Any) -> Settings:
        values: dict[str, Any] = {
            "llm_backend": "mock",
            "app_mode": "test",
            "data_dir": self.data_dir,
            "state_dir": self.state_dir,
        }
        return Settings(**{**values, **changes})

    def override(self, **changes: Any) -> DepsOverride:
        values: dict[str, Any] = {
            "embedder": HashEmbedder(),
            "qdrant": self.qdrant,
            "llm_backend": self.backend,
            "model_spec": TEST_SPEC,
            "clock": self.clock,
            "poll_s": POLL_S,
        }
        return DepsOverride(**{**values, **changes})

    def app(
        self, settings: Settings | None = None, override: DepsOverride | None = None
    ) -> FastAPI:
        return create_app(settings or self.settings(), override or self.override())


def build_world(tmp_path: Path) -> World:
    data_dir = tmp_path / "data"
    index_dir = data_dir / "index"
    index_dir.mkdir(parents=True)
    records = mini_records()
    build_catalogue(records, index_dir / CATALOGUE_FILE, MINI_RELEASE)
    for kind in KINDS:
        for lang in LANGS:
            of_kind = [record for record in records if record.kind == kind]
            Bm25Index.build(of_kind, lang).save(index_dir / lexical_file_name(kind, lang))
    folder = model_directory(data_dir, TEST_SPEC)
    for path, content in TEST_FILES.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_bytes(content)
    calendars = data_dir / "synthetic" / "calendars"  # the synthetic ones of the repository (T-33)
    calendars.mkdir(parents=True)
    for source in sorted(CALENDAR_SOURCE.glob("*.yaml")):
        shutil.copy(source, calendars / source.name)
    embedder = HashEmbedder()
    client = QdrantClient(":memory:")
    store = VectorStore(client, embedder_collection_name(MINI_RELEASE, embedder))
    store.ensure_collection()
    vectors = embedder.embed_passages([dense_text(record) for record in records])
    store.upsert_if_changed(
        [point_from_record(record, vectors[i], MINI_RELEASE) for i, record in enumerate(records)]
    )
    return World(data_dir, tmp_path / "app-state", client)


def wait_for(condition: Callable[[], bool], what: str, timeout_s: float = 10) -> None:
    """Poll until `condition` holds; the background tasks of the app run on their own."""
    deadline = time.monotonic() + timeout_s
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for: {what}")
        time.sleep(0.01)


def wait_until_ready(client: TestClient) -> None:
    wait_for(lambda: client.get("/ready").status_code == 200, "/ready to be 200")


def runtime_of(client: TestClient) -> Runtime:
    runtime = client.app.state.runtime  # type: ignore[attr-defined]
    assert isinstance(runtime, Runtime)
    return runtime


def on_app_loop[T](client: TestClient, work: Callable[[], Coroutine[Any, Any, T]]) -> T:
    """Run a coroutine function on the event loop of the app (the checkpointer lives there)."""
    assert client.portal is not None
    result: T = client.portal.call(work)
    return result


def run_guard(
    client: TestClient, session_id: str, message_ref: str, cv_ids: tuple[str, ...]
) -> str:
    """Run the real graph up to the end of `guard_input` on a new thread; return its `thread_id`.

    The checkpoint of that thread holds what the graph stores after the guard: masked data only.
    """
    runtime = runtime_of(client)

    async def run() -> str:
        deps = runtime.readiness.deps
        assert deps is not None
        graph = build_graph(deps, runtime.checkpointer)
        thread = await asyncio.to_thread(runtime.store.next_thread_id, session_id)
        request = ChatRequest(message_ref=message_ref, cv_ids=cv_ids, session_id=session_id)
        config = RunnableConfig(configurable={"thread_id": thread})
        await graph.ainvoke({"request": request}, config, interrupt_after=[GUARD_INPUT])
        return thread

    return on_app_loop(client, run)


@contextmanager
def running(world: World, *, ready: bool = True, **changes: Any) -> Iterator[TestClient]:
    """The app over `world`, started (lifespan) and, by default, ready."""
    with TestClient(world.app(override=world.override(**changes))) as client:
        if ready:
            wait_until_ready(client)
        yield client


def bytes_below(directory: Path) -> bytes:
    """The content of every file of the directory, the journals of SQLite too."""
    return b"".join(path.read_bytes() for path in directory.rglob("*") if path.is_file())
