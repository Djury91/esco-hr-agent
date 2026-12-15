"""The first full start on the reference machine (T-29, AC-10). Manual, needs Docker and hardware.

Marked `docker`: `uv run poe test-manual` runs it, `poe check` does not. It does not start the
stack: run `docker compose run --build --rm ingest` and `docker compose up --build` first (about
30 minutes the first time, the downloads included), and leave the machine idle. The test then runs
`uv run poe measure-memory --yes` (about 5 to 10 minutes, one real-model request) and checks that
the report was filled with real values and a verdict.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.docker

REPORT = Path("docs/measurements/memory-first-start.md")
MEASURE_TIMEOUT_S = 1500
VERDICT = re.compile(r"^## Verdikt\s+(?P<text>.+)$", re.MULTILINE | re.DOTALL)


@pytest.fixture
def report(repo_root: Path) -> Path:
    return repo_root / REPORT


def test_first_full_start_is_measured_and_gets_a_verdict(repo_root: Path, report: Path) -> None:
    env = {**os.environ, "LLM_BACKEND": "ollama", "APP_MODE": "normal", "PYTHONIOENCODING": "utf-8"}

    done = subprocess.run(
        ["uv", "run", "poe", "measure-memory", "--yes"],
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=MEASURE_TIMEOUT_S,
        check=False,
    )

    assert done.returncode == 0, done.stdout + done.stderr
    text = report.read_text(encoding="utf-8")
    assert "még nem mérve" not in text.lower()
    assert "indítás után" in text
    assert "terhelés alatt 1" in text
    verdict = VERDICT.search(text)
    assert verdict is not None
    assert re.match(r"(Elfér|Nem fér el|Nem állapítható meg)", verdict.group("text").strip())
