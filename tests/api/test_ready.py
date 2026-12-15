"""T-22 AC-7, AC-8, AC-9, AC-12: `/health`, `/ready` and the dependency of the running endpoints."""

import asyncio
import threading
import time
from pathlib import Path
from typing import Annotated, Any

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from qdrant_client import models
from support.esco import MINI_RELEASE, mini_records

from api.api_rig import (
    TEST_SPEC,
    World,
    running,
    runtime_of,
    wait_for,
    wait_until_ready,
)
from esco_hr_agent.api.app import create_app
from esco_hr_agent.api.deps import ready_deps
from esco_hr_agent.config import ConfigError
from esco_hr_agent.esco.catalogue import Catalogue, CatalogueError, build_catalogue
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.ingest.pipeline import CATALOGUE_FILE
from esco_hr_agent.llm.mock import MockBackend
from esco_hr_agent.retrieval.embedder import HashEmbedder
from esco_hr_agent.retrieval.model_files import ModelSpec, model_directory
from esco_hr_agent.retrieval.vector_store import connect, embedder_collection_name, point_id


class WarmingBackend(MockBackend):
    """A backend that is ready only after `fails` failed warm-ups, like Ollama starting late."""

    def __init__(self, fails: int) -> None:
        super().__init__({})
        self.fails = fails
        self.warm_ups = 0
        self._reason: str | None = "A modell még nem melegedett be: a bemelegítő hívás nem futott."

    def is_ready(self) -> bool:
        return self._reason is None

    def not_ready_reason(self) -> str | None:
        return self._reason

    async def warm_up(self) -> None:
        self.warm_ups += 1
        ready = self.warm_ups > self.fails
        self._reason = (
            None if ready else "A bemelegítő hívás nem sikerült: az Ollama nem érhető el."
        )


class BrokenBackend(WarmingBackend):
    """A warm-up that raises instead of keeping the reason, `fails` times."""

    async def warm_up(self) -> None:
        await super().warm_up()
        if not self.is_ready():
            raise RuntimeError("a fault in the backend")


class HangingBackend(WarmingBackend):
    """A warm-up that never comes back, like a server that accepts the call and stays silent."""

    async def warm_up(self) -> None:
        await asyncio.Event().wait()


def reasons_of(client: TestClient) -> list[str]:
    reasons = client.get("/ready").json()["reasons"]
    assert isinstance(reasons, list)
    return [str(reason) for reason in reasons]


def settled_reasons(client: TestClient, word: str) -> list[str]:
    """The reasons once no check is pending any more and `word` is among them."""

    def settled() -> bool:
        reasons = reasons_of(client)
        return any(word in r for r in reasons) and not any("Még ellenőrzöm" in r for r in reasons)

    wait_for(settled, f"a settled reason with {word}")
    return reasons_of(client)


# AC-7


def test_health_is_ok_even_when_nothing_is_ready(world: World) -> None:
    (world.index_dir / CATALOGUE_FILE).unlink()

    with running(world, ready=False) as client:
        response = client.get("/health")

    assert (response.status_code, response.json()) == (200, {"status": "ok"})


# AC-8, AC-12


def test_everything_true_is_ready_with_the_six_fields(app_client: TestClient) -> None:
    response = app_client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {
        "ready": True,
        "reasons": [],
        "mock": True,
        "features": ["cv_match", "cv_skills", "interview_prep", "job_profile"],
        "model": {"label": "mock", "digest": "mock"},
        "hw_profile": "default",
        "stack": {"extraction_cache": "on", "use_mmap": None},
    }


def test_the_not_ready_answer_names_the_model_and_the_profile_too(world: World) -> None:
    (world.index_dir / CATALOGUE_FILE).unlink()

    with running(world, ready=False) as client:
        response = client.get("/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["model"] == {"label": "mock", "digest": "mock"}
    assert body["hw_profile"] == "default"


def test_review_the_stack_settings_a_measurement_needs_are_reported(world: World) -> None:
    """STATUS Q146: the load test reads these from the server, not from its own environment."""
    app = create_app(world.settings(extraction_cache="off", use_mmap=True), world.override())

    with TestClient(app) as client:
        wait_until_ready(client)
        stack = client.get("/ready").json()["stack"]

    assert stack == {"extraction_cache": "off", "use_mmap": True}


def test_the_profile_of_the_settings_is_reported(world: World) -> None:
    app = create_app(world.settings(hw_profile="low"), world.override())

    with TestClient(app) as client:
        wait_until_ready(client)
        assert client.get("/ready").json()["hw_profile"] == "low"


def test_the_real_backend_is_not_marked_mock(world: World) -> None:
    settings = world.settings(llm_backend="ollama", app_mode="normal")
    backend = WarmingBackend(fails=0)

    app = create_app(settings, world.override(llm_backend=backend))
    with TestClient(app) as client:
        wait_until_ready(client)
        body = client.get("/ready").json()

    assert body["mock"] is False
    assert backend.warm_ups >= 1


def test_normal_mode_with_the_mock_backend_does_not_start(world: World) -> None:
    unsupported = world.settings().model_copy(update={"app_mode": "normal"})

    with pytest.raises(ConfigError, match="APP_MODE"):
        create_app(unsupported, world.override())


def test_a_missing_catalogue_is_named(world: World) -> None:
    (world.index_dir / CATALOGUE_FILE).unlink()

    with running(world, ready=False) as client:
        reasons = settled_reasons(client, "katalógus hiányzik")
        response = client.get("/ready")

    assert response.status_code == 503
    assert response.json()["ready"] is False
    assert any("katalógus hiányzik" in reason for reason in reasons)


def test_a_catalogue_of_another_release_is_named(world: World) -> None:
    (world.index_dir / CATALOGUE_FILE).unlink()
    build_catalogue(mini_records(), world.index_dir / CATALOGUE_FILE, "v9.9.9")

    with running(world, ready=False) as client:
        reasons = settled_reasons(client, "más kiadású")

    assert any("v9.9.9" in reason for reason in reasons)


def test_a_model_file_with_another_hash_is_named(world: World) -> None:
    folder = model_directory(world.data_dir, TEST_SPEC)
    (folder / "onnx" / "model.onnx").write_bytes(b"other bytes!")

    with running(world, ready=False) as client:
        reasons = settled_reasons(client, "modellfájl")

    assert any("nem a rögzített" in reason for reason in reasons)


def test_a_missing_model_file_is_named(world: World) -> None:
    (model_directory(world.data_dir, TEST_SPEC) / "onnx" / "tokenizer.json").unlink()

    with running(world, ready=False) as client:
        reasons = settled_reasons(client, "modellfájl")

    assert any("Hiányzik" in reason for reason in reasons)


def test_a_missing_collection_is_named(world: World) -> None:
    world.qdrant.delete_collection(embedder_collection_name(MINI_RELEASE, HashEmbedder()))

    with running(world, ready=False) as client:
        reasons = settled_reasons(client, "nem létezik")

    assert any("Qdrant-gyűjtemény" in reason for reason in reasons)


def test_a_qdrant_that_does_not_answer_is_named_with_its_address(world: World) -> None:
    closed = connect("http://127.0.0.1:9", timeout_s=1)

    with running(world, ready=False, qdrant=closed) as client:
        reasons = settled_reasons(client, "Qdrant")

    assert reasons == ["A Qdrant nem érhető el: http://127.0.0.1:6333."]


def test_a_check_that_breaks_is_named_and_repeated(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("secret detail")

    with monkeypatch.context() as patch:
        patch.setattr("esco_hr_agent.api.ready.verify_model_files", broken)
        with running(world, ready=False) as client:
            reasons = settled_reasons(client, "RuntimeError")
            patch.undo()
            wait_until_ready(client)

    assert "Az ellenőrzés hibával leállt: a beágyazó modellfájl (RuntimeError)." in reasons


def test_an_error_in_the_warm_up_does_not_end_the_checks(world: World) -> None:
    backend = BrokenBackend(fails=2)

    with running(world, llm_backend=backend):
        pass

    assert backend.warm_ups == 3


def test_a_warm_up_that_hangs_does_not_hold_up_the_other_checks(world: World) -> None:
    (world.index_dir / CATALOGUE_FILE).unlink()
    hanging = "A modell még nem melegedett be: a bemelegítő hívás nem futott."

    with running(world, ready=False, llm_backend=HangingBackend(fails=1)) as client:
        settled_reasons(client, "katalógus hiányzik")
        build_catalogue(mini_records(), world.index_dir / CATALOGUE_FILE, MINI_RELEASE)
        wait_for(lambda: reasons_of(client) == [hanging], "only the model to be missing")


def test_the_endpoints_wait_for_the_model_even_if_the_index_is_ready(world: World) -> None:
    """The usual order of a start: the data is checked long before the model is warm."""
    app = world.app(override=world.override(llm_backend=HangingBackend(fails=1)))

    def probe(deps: Annotated[Deps, Depends(ready_deps)]) -> dict[str, bool]:
        return {"ran": deps is not None}

    app.add_api_route("/_probe", probe)
    with TestClient(app) as client:
        settled_reasons(client, "bemelegítő")
        response = client.get("/_probe")
        deps = runtime_of(client).readiness.deps

    assert deps is None
    assert response.status_code == 503
    assert "A modell még nem melegedett be" in response.json()["detail"]


def test_a_check_that_passed_is_not_repeated(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """Hashing the real model file takes 11 s of a CPU that the model needs."""
    calls: list[Path] = []

    def counted(data_dir: Path, spec: ModelSpec) -> None:
        calls.append(data_dir)

    monkeypatch.setattr("esco_hr_agent.api.ready.verify_model_files", counted)
    backend = WarmingBackend(fails=20)  # twenty more rounds of the same length

    with running(world, llm_backend=backend):
        pass

    assert len(calls) == 1


def test_what_a_check_opens_after_the_shutdown_is_closed(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A check runs in a thread, and cancelling its task does not stop the thread."""
    started, go_on, opened = threading.Event(), threading.Event(), list[Catalogue]()
    real_open = Catalogue.open

    def slow_open(path: Path, *, expected_release: str) -> Catalogue:
        started.set()
        assert go_on.wait(10)
        opened.append(real_open(path, expected_release=expected_release))
        return opened[0]

    monkeypatch.setattr("esco_hr_agent.api.ready.Catalogue.open", slow_open)
    with TestClient(world.app()) as client:
        assert started.wait(10)
        readiness = runtime_of(client).readiness
        readiness.close()
        go_on.set()
        wait_for(lambda: len(opened) == 1, "the check to end")
        wait_for(lambda: _is_closed(opened[0]), "the catalogue to be closed")


def test_a_qdrant_connection_made_after_the_shutdown_is_closed(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    started, go_on, closed = threading.Event(), threading.Event(), threading.Event()

    class Client:
        def close(self) -> None:
            closed.set()

    def slow_connect(url: str, timeout_s: int) -> Client:
        started.set()
        assert go_on.wait(10)
        return Client()

    monkeypatch.setattr("esco_hr_agent.api.ready.connect", slow_connect)
    with TestClient(world.app(override=world.override(qdrant=None))) as client:
        assert started.wait(10)
        runtime_of(client).readiness.close()
        go_on.set()

        assert closed.wait(10)


def _is_closed(catalogue: Catalogue) -> bool:
    try:
        catalogue.uris_of("skill")
    except CatalogueError:
        return True
    return False


def test_a_collection_with_a_hole_is_named(world: World) -> None:
    name = embedder_collection_name(MINI_RELEASE, HashEmbedder())
    lost = next(record.uri for record in mini_records() if record.kind == "skill")
    world.qdrant.delete(name, points_selector=models.PointIdsList(points=[point_id(lost)]))

    with running(world, ready=False) as client:
        reasons = settled_reasons(client, "hiányos")

    assert any(lost in reason for reason in reasons)


def test_a_model_that_never_warms_up_is_named(world: World) -> None:
    backend = WarmingBackend(fails=10**6)

    with running(world, ready=False, llm_backend=backend) as client:
        wait_for(lambda: backend.warm_ups >= 2, "the warm-up to be tried again")
        reasons = settled_reasons(client, "bemelegítő")
        status = client.get("/ready").status_code

    assert status == 503
    assert reasons == ["A bemelegítő hívás nem sikerült: az Ollama nem érhető el."]


def test_the_warm_up_is_repeated_until_it_succeeds(world: World) -> None:
    backend = WarmingBackend(fails=3)

    with running(world, llm_backend=backend):
        pass

    assert backend.warm_ups == 4


def test_every_missing_condition_is_named_at_once(world: World) -> None:
    (world.index_dir / CATALOGUE_FILE).unlink()
    (model_directory(world.data_dir, TEST_SPEC) / "onnx" / "model.onnx").write_bytes(b"x")

    with running(world, ready=False, llm_backend=WarmingBackend(fails=10**6)) as client:
        wait_for(lambda: all("Még" not in r for r in reasons_of(client)), "no check pending")
        reasons = reasons_of(client)

    assert any("katalógus hiányzik" in reason for reason in reasons)
    assert any("nem a rögzített" in reason for reason in reasons)
    assert any("bemelegítő" in reason for reason in reasons)


def test_ready_answers_fast_while_a_slow_check_runs(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    release = threading.Event()

    def slow(data_dir: Path, spec: Any) -> Path:
        release.wait(30)
        return model_directory(data_dir, spec)

    monkeypatch.setattr("esco_hr_agent.api.ready.verify_model_files", slow)

    with running(world, ready=False) as client:
        started = time.monotonic()
        response = client.get("/ready")
        health = client.get("/health")
        elapsed = time.monotonic() - started
        release.set()
        wait_until_ready(client)

    assert elapsed < 2
    assert response.status_code == 503
    assert any("ellenőrzöm" in reason for reason in response.json()["reasons"])
    assert health.status_code == 200


# AC-9: the shared dependency of the endpoints that run the graph


def probe_app(world: World) -> TestClient:
    app = world.app()

    def probe(deps: Annotated[Deps, Depends(ready_deps)]) -> dict[str, bool]:
        return {"has_catalogue": deps.catalogue is not None}

    app.add_api_route("/_probe", probe)
    return TestClient(app)


def test_the_running_endpoints_answer_503_with_the_reason_when_not_ready(world: World) -> None:
    (world.index_dir / CATALOGUE_FILE).unlink()

    with probe_app(world) as client:
        wait_for(lambda: client.get("/_probe").status_code == 503, "503")
        wait_for(lambda: "katalógus hiányzik" in client.get("/_probe").text, "the reason")
        assert runtime_of(client).readiness.deps is None


def test_the_running_endpoints_get_the_deps_when_ready(world: World) -> None:
    with probe_app(world) as client:
        wait_until_ready(client)
        response = client.get("/_probe")

    assert (response.status_code, response.json()) == (200, {"has_catalogue": True})
