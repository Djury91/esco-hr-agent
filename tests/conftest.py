"""Shared test fixtures."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from support.esco import mini_catalogue

from esco_hr_agent.esco.catalogue import Catalogue


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """The repository root, where `pyproject.toml` and `.github/` live."""
    return Path(__file__).resolve().parent.parent


@pytest.fixture
def esco_catalogue(tmp_path: Path) -> Iterator[Catalogue]:
    """The mini ESCO catalogue (T-02 fixture), open for the test and closed afterwards."""
    with mini_catalogue(tmp_path) as opened:
        yield opened
