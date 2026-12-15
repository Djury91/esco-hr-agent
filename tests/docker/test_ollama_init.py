"""`docker/ollama-init.sh` against a fake Ollama (T-28, AC-8, AC-9).

The script runs with a real `bash`, a fake `ollama` command (it records its arguments and fails on
request) and a fake HTTP server for `/api/tags`. Nothing here starts Docker or a model.
"""

import json
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from esco_hr_agent.config import Settings

SCRIPT = "docker/ollama-init.sh"
MODEL = "gemma3:4b-it-q4_K_M"
PINNED = "68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7"
OTHER = "0" * 64
SAME_START = PINNED[:12] + "0" * 52


def find_bash() -> str | None:
    """A real bash. On Windows `bash` on the PATH may be the WSL launcher, so Git's is used."""
    if sys.platform != "win32":
        return shutil.which("bash")
    git = shutil.which("git")
    if git is None:
        return None
    for parent in Path(git).resolve().parents:
        candidate = parent / "bin" / "bash.exe"
        if candidate.exists():
            return str(candidate)
    return None


BASH = find_bash()
pytestmark = pytest.mark.skipif(BASH is None, reason="needs bash (Git Bash on Windows)")


class FakeOllamaServer:
    """`GET /api/tags` for a list of models; a model listed in `after_pull` appears once the fake
    `ollama pull` has run (it creates the marker file)."""

    def __init__(self, marker: Path) -> None:
        self.models: list[tuple[str, str]] = []
        self.after_pull: list[tuple[str, str]] = []
        self.raw_body: bytes | None = None
        self._marker = marker
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if self.path != "/api/tags":
                    self.send_response(404)
                    self.end_headers()
                    return
                body = outer.body()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:
                return

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def body(self) -> bytes:
        if self.raw_body is not None:
            return self.raw_body
        listed = list(self.models)
        if self._marker.exists():
            listed += self.after_pull
        entries = [
            {
                "name": name,
                "model": name,
                "modified_at": "2026-12-15T10:00:00.123456789+01:00",
                "size": 3_000_000_000,
                "digest": digest,
                "details": {"format": "gguf", "family": "gemma3", "quantization_level": "Q4_K_M"},
            }
            for name, digest in listed
        ]
        return json.dumps({"models": entries}, separators=(",", ":")).encode()

    @property
    def address(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host!s}:{port}"

    def __enter__(self) -> "FakeOllamaServer":
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()


@dataclass
class Run:
    returncode: int
    output: str
    pulls: list[str]


@pytest.fixture
def server(tmp_path: Path) -> Iterator[FakeOllamaServer]:
    with FakeOllamaServer(tmp_path / "pulled") as running:
        yield running


def run_script(
    repo_root: Path,
    tmp_path: Path,
    server: FakeOllamaServer,
    *,
    pull_exit: int = 0,
    env: dict[str, str] | None = None,
    host: str | None = None,
) -> Run:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    log = tmp_path / "pulls.log"
    fake = fake_bin / "ollama"
    fake.write_text(
        "#!/bin/sh\n"
        f'echo "$@" >> "{log.as_posix()}"\n'
        'if [ "$1" = pull ]; then\n'
        f'  touch "{(tmp_path / "pulled").as_posix()}"\n'
        f"  exit {pull_exit}\n"
        "fi\n"
        "exit 0\n",
        encoding="utf-8",
        newline="\n",
    )
    fake.chmod(0o755)
    environment = {
        **os.environ,
        "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
        "OLLAMA_HOST": host or server.address,
        **(env or {}),
    }
    for name in ("LLM_MODEL", "LLM_DIGEST"):
        if env is None or name not in env:
            environment.pop(name, None)
    result = subprocess.run(
        [str(BASH), str(repo_root / SCRIPT)],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    pulls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return Run(result.returncode, result.stdout + result.stderr, [p for p in pulls if "pull" in p])


# AC-8: the content of the script


def test_the_script_pins_the_model_and_the_digest_of_the_settings(repo_root: Path) -> None:
    text = (repo_root / SCRIPT).read_text(encoding="utf-8")
    settings = Settings()

    assert settings.llm_model == MODEL
    assert settings.llm_digest == PINNED
    assert f"LLM_MODEL:-{MODEL}" in text
    assert f"LLM_DIGEST:-{PINNED}" in text


def test_the_script_stops_on_the_first_error_and_exits_non_zero_on_a_mismatch(
    repo_root: Path,
) -> None:
    text = (repo_root / SCRIPT).read_text(encoding="utf-8")

    assert text.startswith("#!/usr/bin/env bash\n")
    assert "set -euo pipefail" in text
    assert "exit 1" in text


def test_the_script_has_unix_line_endings_and_no_secret(repo_root: Path) -> None:
    raw = (repo_root / SCRIPT).read_bytes()

    assert b"\r" not in raw
    assert b"TOKEN" not in raw
    assert b"PASSWORD" not in raw


# AC-9: the three cases, and the edges around them


def test_matching_digest_exits_zero_without_a_download(
    repo_root: Path, tmp_path: Path, server: FakeOllamaServer
) -> None:
    server.models = [(MODEL, PINNED)]

    result = run_script(repo_root, tmp_path, server)

    assert result.returncode == 0, result.output
    assert result.pulls == []


def test_a_missing_model_is_downloaded_and_then_checked(
    repo_root: Path, tmp_path: Path, server: FakeOllamaServer
) -> None:
    server.after_pull = [(MODEL, PINNED)]

    result = run_script(repo_root, tmp_path, server)

    assert result.returncode == 0, result.output
    assert result.pulls == [f"pull {MODEL}"]


def test_a_different_digest_fails_and_names_both_values(
    repo_root: Path, tmp_path: Path, server: FakeOllamaServer
) -> None:
    server.models = [(MODEL, OTHER)]

    result = run_script(repo_root, tmp_path, server)

    assert result.returncode != 0
    assert PINNED in result.output
    assert OTHER in result.output
    assert MODEL in result.output


def test_a_digest_that_differs_only_after_the_short_id_fails(
    repo_root: Path, tmp_path: Path, server: FakeOllamaServer
) -> None:
    server.models = [(MODEL, SAME_START)]

    result = run_script(repo_root, tmp_path, server)

    assert result.returncode != 0
    assert SAME_START in result.output


def test_a_different_digest_after_the_download_fails_too(
    repo_root: Path, tmp_path: Path, server: FakeOllamaServer
) -> None:
    server.after_pull = [(MODEL, OTHER)]

    result = run_script(repo_root, tmp_path, server)

    assert result.returncode != 0
    assert PINNED in result.output
    assert OTHER in result.output


def test_a_failed_download_fails(repo_root: Path, tmp_path: Path, server: FakeOllamaServer) -> None:
    server.after_pull = [(MODEL, PINNED)]

    result = run_script(repo_root, tmp_path, server, pull_exit=1)

    assert result.returncode != 0
    assert result.pulls == [f"pull {MODEL}"]


def test_a_model_that_is_still_missing_after_the_download_fails(
    repo_root: Path, tmp_path: Path, server: FakeOllamaServer
) -> None:
    result = run_script(repo_root, tmp_path, server)

    assert result.returncode != 0
    assert MODEL in result.output


def test_an_unreachable_server_fails_closed(repo_root: Path, tmp_path: Path) -> None:
    with FakeOllamaServer(tmp_path / "pulled") as dead:
        address = dead.address
    result = run_script(repo_root, tmp_path, dead, host=address)

    assert result.returncode != 0


def test_a_malformed_answer_fails_closed(
    repo_root: Path, tmp_path: Path, server: FakeOllamaServer
) -> None:
    server.raw_body = b'{"models":[{"name":"' + MODEL.encode() + b'","digest":"zz"}]}'

    result = run_script(repo_root, tmp_path, server)

    assert result.returncode != 0


def test_another_model_with_the_pinned_digest_does_not_count(
    repo_root: Path, tmp_path: Path, server: FakeOllamaServer
) -> None:
    server.models = [("other:1b", PINNED)]

    result = run_script(repo_root, tmp_path, server)

    assert result.returncode != 0
    assert result.pulls == [f"pull {MODEL}"]


def test_the_digest_of_the_right_model_is_read_when_several_are_listed(
    repo_root: Path, tmp_path: Path, server: FakeOllamaServer
) -> None:
    server.models = [("other:1b", OTHER), (MODEL, PINNED), ("third:2b", OTHER)]

    result = run_script(repo_root, tmp_path, server)

    assert result.returncode == 0, result.output


def test_model_and_digest_can_be_overridden_by_the_environment(
    repo_root: Path, tmp_path: Path, server: FakeOllamaServer
) -> None:
    qwen = "qwen3:4b-instruct-2507-q4_K_M"
    digest = "0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0"
    server.models = [(qwen, digest)]

    result = run_script(repo_root, tmp_path, server, env={"LLM_MODEL": qwen, "LLM_DIGEST": digest})

    assert result.returncode == 0, result.output
    assert result.pulls == []


def test_the_host_can_be_given_without_a_scheme(
    repo_root: Path, tmp_path: Path, server: FakeOllamaServer
) -> None:
    server.models = [(MODEL, PINNED)]

    result = run_script(repo_root, tmp_path, server, host=server.address.removeprefix("http://"))

    assert result.returncode == 0, result.output
