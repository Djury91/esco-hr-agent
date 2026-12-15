"""The images and the stacks, run with Docker (T-28, AC-13, AC-14; the checks of AC-1, 2, 5, 7).

Marked `docker`: `uv run poe test-manual` runs them, `poe check` does not. They need Docker, the
base images (a pull the first time) and, for the full flows, the network. Every test uses its own
compose project name, builds only what that project owns, and removes only that project's
containers, networks, volumes and images by name; nothing else on the machine is touched.

- The image and stack checks run against an empty index, so they need no embedder file.
- `test_mock_stack_serves_a_job_profile_after_ingest` (AC-13) runs the real ingestion: about nine
  minutes and the embedder download (`network`).
- `test_real_stack_is_ready_with_the_pinned_model` (AC-14) downloads the 3.35 GB model; it runs
  only with `ESCO_DOCKER_REAL_MODEL=1`.
"""

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

pytestmark = pytest.mark.docker

IMAGE_PROJECT = "esco-t28-images"
STACK_PROJECT = "esco-t28-stack"
API_PORT = 18000
UI_PORT = 18501
LOOPBACK = "127.0.0.1"
FORBIDDEN_IN_UI = ("onnxruntime", "qdrant_client", "bm25s", "tokenizers", "langgraph")
BUILD_TIMEOUT_S = 1500
FULL_INGEST_TIMEOUT_S = 2400


def docker(*args: str, timeout: int = 300, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["docker", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        check=False,
    )
    if check:
        assert result.returncode == 0, f"docker {' '.join(args)}\n{result.stdout}\n{result.stderr}"
    return result


def compose(
    repo_root: Path,
    project: str,
    files: tuple[str, ...],
    *args: str,
    timeout: int = 300,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    file_args = [part for file in files for part in ("-f", file)]
    command = ["compose", "-p", project, *file_args, *args]
    result = subprocess.run(
        ["docker", *command],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        check=False,
    )
    if check:
        assert result.returncode == 0, (
            f"docker {' '.join(command)}\n{result.stdout}\n{result.stderr}"
        )
    return result


def remove_project(repo_root: Path, project: str, files: tuple[str, ...]) -> None:
    """Remove the containers, network, volumes and locally built images of one project."""
    compose(
        repo_root,
        project,
        files,
        "--profile",
        "setup",
        "down",
        "--volumes",
        "--remove-orphans",
        "--rmi",
        "local",
        check=False,
    )


def get(url: str) -> tuple[int, str]:
    """Status and body; an error status is returned, a refused connection raises `OSError`."""
    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8")


def wait_for(url: str, *, seconds: int) -> tuple[int, str]:
    """The first answer from `url`, whatever its status; fails if nothing answers in time."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            return get(url)
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(2)


@pytest.fixture(scope="module")
def images(repo_root: Path) -> Iterator[dict[str, str]]:
    """The `api` and `ui` images, built from the mock compose file."""
    files = ("compose.mock.yaml",)
    compose(repo_root, IMAGE_PROJECT, files, "--profile", "setup", "build", timeout=BUILD_TIMEOUT_S)
    try:
        yield {"api": f"{IMAGE_PROJECT}-api", "ui": f"{IMAGE_PROJECT}-ui"}
    finally:
        remove_project(repo_root, IMAGE_PROJECT, files)


@pytest.fixture
def stack_files(repo_root: Path, tmp_path: Path) -> tuple[str, ...]:
    """The mock compose file and a override that moves the host ports away from 8000 and 8501."""
    override = tmp_path / "ports.yaml"
    override.write_text(
        "services:\n"
        "  api:\n"
        f'    ports: !override ["{LOOPBACK}:{API_PORT}:8000"]\n'
        "  ui:\n"
        f'    ports: !override ["{LOOPBACK}:{UI_PORT}:8501"]\n',
        encoding="utf-8",
    )
    return ("compose.mock.yaml", str(override))


@pytest.fixture
def stack(repo_root: Path, stack_files: tuple[str, ...]) -> Iterator[tuple[str, ...]]:
    remove_project(repo_root, STACK_PROJECT, stack_files)
    try:
        yield stack_files
    finally:
        remove_project(repo_root, STACK_PROJECT, stack_files)


def test_every_compose_file_and_the_dev_combination_is_valid(repo_root: Path) -> None:
    for files in (
        ("compose.yaml",),
        ("compose.mock.yaml",),
        ("compose.yaml", "compose.dev.yaml"),
    ):
        compose(repo_root, "esco-t28-config", files, "config", "--quiet")


def test_the_dev_file_publishes_the_two_ports_on_loopback_only(repo_root: Path) -> None:
    result = compose(
        repo_root,
        "esco-t28-config",
        ("compose.yaml", "compose.dev.yaml"),
        "config",
        "--format",
        "json",
    )
    published = {
        name: [(port["host_ip"], port["published"]) for port in service.get("ports", [])]
        for name, service in json.loads(result.stdout)["services"].items()
    }

    assert published["ollama"] == [(LOOPBACK, "11434")]
    assert published["qdrant"] == [(LOOPBACK, "6333")]
    assert published["api"] == [(LOOPBACK, "8000")]
    assert published["ui"] == [(LOOPBACK, "8501")]


@pytest.mark.parametrize("target", ["api", "ui"])
def test_the_image_runs_as_a_non_root_user(images: dict[str, str], target: str) -> None:
    uid = docker("run", "--rm", "--entrypoint", "id", images[target], "-u").stdout.strip()

    assert uid == "1000"


def test_the_api_image_has_no_torch_no_model_file_and_no_data(images: dict[str, str]) -> None:
    image = images["api"]

    torch = docker(
        "run", "--rm", "--entrypoint", "python", image, "-c", "import torch", check=False
    )
    assert torch.returncode != 0
    # the test models inside the onnxruntime package are the package's, not ours
    search = (
        "find / -xdev -not -path '*/site-packages/*' "
        "\\( -name '*.onnx' -o -name '*.safetensors' -o -name '*.gguf' -o -name '*.sqlite' \\) "
        "-print 2>/dev/null; true"
    )
    found = docker("run", "--rm", "--entrypoint", "sh", image, "-c", search)
    assert found.stdout.strip() == ""
    data = docker("run", "--rm", "--entrypoint", "ls", image, "-A", "/app/data").stdout
    assert data.strip() == ""


def test_the_api_image_starts_the_server_module_and_reports_a_bad_setting(
    images: dict[str, str],
) -> None:
    result = docker("run", "--rm", "-e", "LLM_BACKEND=nope", images["api"], check=False)

    assert result.returncode == 2
    assert "LLM_BACKEND" in result.stderr


def test_the_ui_image_has_no_ml_or_graph_package_and_imports_the_app(
    images: dict[str, str],
) -> None:
    image = images["ui"]
    probe = (
        "import importlib.util as u; "
        f"print([n for n in {FORBIDDEN_IN_UI!r} if u.find_spec(n) is not None])"
    )

    found = docker("run", "--rm", "--entrypoint", "python", image, "-c", probe).stdout.strip()
    imported = docker(
        "run", "--rm", "--entrypoint", "python", image, "-c", "import esco_hr_agent.ui.app"
    )

    assert found == "[]"
    assert imported.returncode == 0


def test_a_fresh_named_volume_over_the_state_folder_is_writable_by_the_user(
    images: dict[str, str],
) -> None:
    volume = f"esco-t28-state-{uuid.uuid4().hex[:8]}"
    try:
        result = docker(
            "run",
            "--rm",
            "-v",
            f"{volume}:/app/app-state",
            "--entrypoint",
            "sh",
            images["api"],
            "-c",
            "touch /app/app-state/probe.sqlite && stat -c %U /app/app-state",
        )
    finally:
        docker("volume", "rm", volume, check=False)

    assert result.stdout.strip() == "app"


def test_the_api_without_an_index_is_alive_but_not_ready_and_binds_to_loopback(
    repo_root: Path, stack: tuple[str, ...]
) -> None:
    compose(
        repo_root,
        STACK_PROJECT,
        stack,
        "up",
        "--build",
        "--detach",
        "qdrant",
        "api",
        timeout=BUILD_TIMEOUT_S,
    )

    health, _ = wait_for(f"http://{LOOPBACK}:{API_PORT}/health", seconds=120)
    ready, body = get(f"http://{LOOPBACK}:{API_PORT}/ready")

    assert health == 200
    assert ready == 503
    report = json.loads(body)
    assert report["ready"] is False
    assert report["mock"] is True
    assert report["reasons"]
    bound = docker("port", f"{STACK_PROJECT}-api-1", "8000/tcp").stdout.split()
    assert bound == [f"{LOOPBACK}:{API_PORT}"]
    qdrant_ports = docker("port", f"{STACK_PROJECT}-qdrant-1", check=False).stdout.strip()
    assert qdrant_ports == ""


def test_the_ui_serves_its_page_on_loopback(repo_root: Path, stack: tuple[str, ...]) -> None:
    compose(
        repo_root,
        STACK_PROJECT,
        stack,
        "up",
        "--build",
        "--detach",
        "--no-deps",
        "ui",
        timeout=BUILD_TIMEOUT_S,
    )

    status, body = wait_for(f"http://{LOOPBACK}:{UI_PORT}/_stcore/health", seconds=90)
    page, _ = get(f"http://{LOOPBACK}:{UI_PORT}/")

    assert (status, body) == (200, "ok")
    assert page == 200
    bound = docker("port", f"{STACK_PROJECT}-ui-1", "8501/tcp").stdout.split()
    assert bound == [f"{LOOPBACK}:{UI_PORT}"]


@pytest.mark.network
def test_mock_stack_serves_a_job_profile_after_ingest(
    repo_root: Path, stack: tuple[str, ...]
) -> None:
    """AC-13: ingestion, then the mock stack: `/ready` 200, the UI up, a `job_profile` answer."""
    compose(
        repo_root,
        STACK_PROJECT,
        stack,
        "run",
        "--build",
        "--rm",
        "ingest",
        timeout=FULL_INGEST_TIMEOUT_S,
    )
    compose(
        repo_root,
        STACK_PROJECT,
        stack,
        "up",
        "--build",
        "--detach",
        "--wait",
        "--wait-timeout",
        "400",
        timeout=BUILD_TIMEOUT_S,
    )

    ready, _ = get(f"http://{LOOPBACK}:{API_PORT}/ready")
    page, _ = get(f"http://{LOOPBACK}:{UI_PORT}/")
    assert (ready, page) == (200, 200)
    request = urllib.request.Request(
        f"http://{LOOPBACK}:{API_PORT}/v1/sessions", method="POST", data=b"{}"
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        session = json.loads(response.read())["session_id"]
    message = urllib.request.Request(
        f"http://{LOOPBACK}:{API_PORT}/v1/sessions/{session}/messages",
        method="POST",
        data=json.dumps(
            {
                "message": "Pék munkatársat keresünk, éjszakai műszakra.",
                "intent_hint": "job_profile",
            }
        ).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(message, timeout=120) as response:
        stream = response.read().decode("utf-8")
        assert response.status == 200
    assert stream.strip()


@pytest.mark.network
@pytest.mark.skipif(
    os.environ.get("ESCO_DOCKER_REAL_MODEL") != "1",
    reason="downloads the 3.35 GB model; set ESCO_DOCKER_REAL_MODEL=1",
)
def test_real_stack_is_ready_with_the_pinned_model(repo_root: Path) -> None:
    """AC-14: `ingest`, then `up`; `ollama-init` ends with 0 and `/ready` is 200."""
    files = ("compose.yaml",)
    remove_project(repo_root, STACK_PROJECT, files)
    try:
        compose(
            repo_root,
            STACK_PROJECT,
            files,
            "run",
            "--build",
            "--rm",
            "ingest",
            timeout=FULL_INGEST_TIMEOUT_S,
        )
        compose(
            repo_root,
            STACK_PROJECT,
            files,
            "up",
            "--build",
            "--detach",
            "--wait",
            "--wait-timeout",
            "1200",
            timeout=3600,
        )
        init = docker(
            "inspect", f"{STACK_PROJECT}-ollama-init-1", "--format", "{{.State.ExitCode}}"
        )
        assert init.stdout.strip() == "0"
        status, _ = get(f"http://{LOOPBACK}:8000/ready")
        assert status == 200
    finally:
        remove_project(repo_root, STACK_PROJECT, files)
