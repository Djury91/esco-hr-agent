"""Test runner setup: markers, async, pinned LangGraph, CI workflow (T-01, AC-9..11, AC-13).

The four `test_sample_*` tests carry one marker each. They keep `poe test-llm` and
`poe test-manual` from ending with pytest's exit code 5 ("no tests collected") until real marked
tests exist, and they give the selection checks below something to select.
"""

import asyncio
import re
import shlex
import subprocess
import sys
import tomllib
from importlib.metadata import version
from pathlib import Path

import pytest

MARKERS = ("llm", "embed", "docker", "network")
SELF = Path(__file__)


def collected_by(repo_root: Path, *pytest_args: str) -> set[str]:
    """Names of the tests of this file that pytest collects with the given arguments."""
    result = subprocess.run(
        [sys.executable, "-m", "pytest", str(SELF), "--collect-only", "-q", *pytest_args],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return set(re.findall(r"::(test_sample_\w+)", result.stdout))


def poe_pytest_args(repo_root: Path, task: str) -> list[str]:
    """The arguments a `poe` task passes to pytest (the part after the `pytest` word)."""
    pyproject = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))
    command = shlex.split(pyproject["tool"]["poe"]["tasks"][task]["cmd"])
    assert command[0] == "pytest"
    return command[1:]


@pytest.mark.llm
def test_sample_llm() -> None:
    """Placeholder for `poe test-llm`; it does not call a model."""


@pytest.mark.embed
def test_sample_embed() -> None:
    """Placeholder for `poe test-manual`."""


@pytest.mark.docker
def test_sample_docker() -> None:
    """Placeholder for `poe test-manual`."""


@pytest.mark.network
def test_sample_network() -> None:
    """Placeholder for `poe test-manual`."""


def test_all_four_markers_are_registered(pytestconfig: pytest.Config) -> None:
    registered = {line.split(":")[0].strip() for line in pytestconfig.getini("markers")}

    assert set(MARKERS) <= registered


def test_strict_markers_and_default_deselection_are_configured(pytestconfig: pytest.Config) -> None:
    addopts = " ".join(pytestconfig.getini("addopts"))

    assert "--strict-markers" in addopts
    assert "not llm and not embed and not docker and not network" in addopts


def test_default_run_skips_every_marked_sample(repo_root: Path) -> None:
    assert collected_by(repo_root) == set()


def test_test_llm_task_selects_only_the_llm_tests(repo_root: Path) -> None:
    selected = collected_by(repo_root, *poe_pytest_args(repo_root, "test-llm"))

    assert selected == {"test_sample_llm"}


def test_test_manual_task_selects_embed_docker_and_network(repo_root: Path) -> None:
    selected = collected_by(repo_root, *poe_pytest_args(repo_root, "test-manual"))

    assert selected == {"test_sample_embed", "test_sample_docker", "test_sample_network"}


async def test_async_tests_run_without_a_marker() -> None:
    await asyncio.sleep(0)


def test_asyncio_mode_is_auto(pytestconfig: pytest.Config) -> None:
    assert pytestconfig.getini("asyncio_mode") == "auto"


def test_langgraph_is_pinned_to_the_design_series() -> None:
    major, minor, *_ = version("langgraph").split(".")

    assert (int(major), int(minor)) == (1, 3)


def workflow_text(repo_root: Path) -> str:
    return (repo_root / ".github" / "workflows" / "check.yml").read_text(encoding="utf-8")


def test_workflow_runs_check_on_pull_requests_and_main(repo_root: Path) -> None:
    text = workflow_text(repo_root)

    assert re.search(r"^on:\s*\n\s+pull_request:", text, re.MULTILINE)
    assert re.search(r"^\s+push:\s*\n\s+branches: \[main\]", text, re.MULTILINE)
    assert "runs-on: ubuntu-latest" in text
    assert "uv sync --locked" in text
    assert "uv run poe check" in text


def test_workflow_has_read_only_permissions_and_no_secrets(repo_root: Path) -> None:
    text = workflow_text(repo_root)

    assert re.search(r"^permissions:\s*\n\s+contents: read\s*$", text, re.MULTILINE)
    assert "secrets." not in text


def test_every_action_is_pinned_to_a_full_commit_hash(repo_root: Path) -> None:
    uses = re.findall(r"^\s*(?:-\s*)?uses:\s*(\S.*)$", workflow_text(repo_root), re.MULTILINE)

    assert uses
    for reference in uses:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40} # v\d+(\.\d+)*", reference), reference


def test_uv_version_is_pinned_in_the_workflow(repo_root: Path) -> None:
    assert re.search(r'version: "\d+\.\d+\.\d+"', workflow_text(repo_root))
