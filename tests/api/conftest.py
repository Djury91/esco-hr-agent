"""Fixtures of the API tests (T-22)."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.api_rig import World, build_world, running


@pytest.fixture
def world(tmp_path: Path) -> World:
    """The mini index, the tiny model files and an empty state folder."""
    return build_world(tmp_path)


@pytest.fixture
def app_client(world: World) -> Iterator[TestClient]:
    """The app over the mini world with the mock LLM, started and ready."""
    with running(world) as client:
        yield client
