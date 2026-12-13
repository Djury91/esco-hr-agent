"""Shared test fixtures."""

from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """The repository root, where `pyproject.toml` and `.github/` live."""
    return Path(__file__).resolve().parent.parent
