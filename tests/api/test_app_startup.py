"""T-22 AC-1, AC-10, AC-14, AC-15: what the app builds at start, what it refuses, what it closes."""

import os
import socket
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import langsmith
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph
from langsmith.utils import get_env_var, tracing_is_enabled
from typing_extensions import TypedDict

from api.api_rig import World, on_app_loop, running, runtime_of
from esco_hr_agent.api.app import create_app, main
from esco_hr_agent.config import ConfigError
from esco_hr_agent.domain import ChatRequest
from esco_hr_agent.graph.deps import Deps


def test_the_lifespan_builds_the_parts(world: World, app_client: TestClient) -> None:
    runtime = runtime_of(app_client)

    deps = runtime.readiness.deps
    assert isinstance(deps, Deps)
    assert deps.features == {"job_profile", "cv_match", "cv_skills", "interview_prep"}
    assert deps.raw_store is runtime.store
    assert deps.extraction_cache is runtime.cache
    assert deps.catalogue.release == "v1.2.1"
    assert isinstance(runtime.checkpointer, AsyncSqliteSaver)
    assert (world.state_dir / "checkpoints.sqlite").is_file()
    assert (world.state_dir / "cv_store.sqlite").is_file()
    assert (world.state_dir / "outbox.sqlite").is_file()


def test_the_checkpointer_restores_our_own_types_in_strict_mode(app_client: TestClient) -> None:
    serde = runtime_of(app_client).checkpointer.serde
    request = ChatRequest(message_ref="msg_1", cv_ids=("cv_1",), session_id="s")

    restored = serde.loads_typed(serde.dumps_typed(request))

    assert restored == request


@pytest.mark.parametrize(
    ("change", "variable"),
    [
        ({"embedder_precision": "qint8"}, "EMBEDDER_PRECISION"),
        ({"hw_profile": "high"}, "HW_PROFILE"),
    ],
)
def test_an_unsupported_setting_stops_the_app_before_it_exists(
    world: World, change: dict[str, Any], variable: str
) -> None:
    unsupported = world.settings().model_copy(update=change)

    with pytest.raises(ConfigError, match=variable):
        create_app(unsupported, world.override())


def test_a_valid_setting_is_accepted(world: World) -> None:
    create_app(world.settings(), world.override())


def test_the_app_starts_without_the_data_but_not_ready(world: World) -> None:
    (world.index_dir / "catalogue.sqlite").unlink()

    with running(world, ready=False) as client:
        assert client.get("/health").status_code == 200
        assert runtime_of(client).readiness.deps is None


def test_the_tasks_stop_and_the_files_close_at_shutdown(world: World) -> None:
    with running(world) as client:
        tasks = runtime_of(client).tasks
        assert tasks
        assert not any(task.done() for task in tasks)

    assert all(task.done() for task in tasks)
    (world.state_dir / "cv_store.sqlite").unlink()
    (world.state_dir / "checkpoints.sqlite").unlink()


def test_a_start_that_fails_half_way_closes_what_it_opened(world: World) -> None:
    world.state_dir.mkdir()
    (world.state_dir / "checkpoints.sqlite").mkdir()

    with pytest.raises(sqlite3.OperationalError), TestClient(world.app()):
        pass

    (world.state_dir / "cv_store.sqlite").unlink()


# AC-14

TRACING_VARIABLES = (
    "LANGSMITH_TRACING",
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING",
    "LANGCHAIN_TRACING_V2",
)


class _State(TypedDict):
    seen: list[bool]


def _tiny_graph() -> Any:
    def node(state: _State) -> _State:
        return {"seen": [tracing_is_enabled() is True]}

    graph = StateGraph(_State)
    graph.add_node("node", node)
    graph.add_edge(START, "node")
    graph.add_edge("node", END)
    return graph.compile()


@pytest.fixture
def tracing_unset() -> Iterator[None]:
    """LangSmith as a fresh process finds it: no global switch, no cached environment."""
    langsmith.configure(enabled=None)
    get_env_var.cache_clear()  # type: ignore[attr-defined]
    yield
    langsmith.configure(enabled=None)
    get_env_var.cache_clear()  # type: ignore[attr-defined]


@pytest.mark.usefixtures("tracing_unset")
def test_the_tracing_is_off_whatever_the_environment_says(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in TRACING_VARIABLES:
        monkeypatch.setenv(name, "true")
    assert tracing_is_enabled() is True  # the danger is real: the environment alone turns it on

    world.app()

    assert tracing_is_enabled() is False


@pytest.mark.usefixtures("tracing_unset")
def test_no_network_call_leaves_during_a_run(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in TRACING_VARIABLES:
        monkeypatch.setenv(name, "true")
    attempts: list[object] = []

    with running(world) as client:
        graph = _tiny_graph()

        def refuse(self: socket.socket, address: object) -> None:
            attempts.append(address)
            raise OSError("no network in this test")

        monkeypatch.setattr(socket.socket, "connect", refuse)

        async def run() -> bool:
            result = await graph.ainvoke({"seen": []})
            return bool(result["seen"][0])

        assert on_app_loop(client, run) is False

    assert attempts == []


# AC-15


def test_the_entry_point_prints_one_line_and_returns_an_error_code(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = main({"EMBEDDER_PRECISION": "qint8"})

    captured = capsys.readouterr()
    assert code != 0
    assert captured.out == ""
    assert "EMBEDDER_PRECISION" in captured.err
    assert len(captured.err.strip().splitlines()) == 1
    assert "Traceback" not in captured.err


def test_the_process_exits_with_a_code_and_no_traceback(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "esco_hr_agent.api.app"],
        env={**os.environ, "EMBEDDER_PRECISION": "qint8"},
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=120,
        check=False,
    )

    assert done.returncode != 0
    assert "EMBEDDER_PRECISION" in done.stderr
    assert "Traceback" not in done.stderr
