"""T-22 AC-16: no answer and no log line of an error repeats what the user sent.

FastAPI's own 422 puts the sent value into the answer (`input`), and an unexpected exception puts
its message into the log; both would carry a CV. The probe routes below stand in for the typed
endpoints of the next cards.
"""

import logging
from typing import Any

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict

from api.api_rig import World
from esco_hr_agent.api.app import main

MARKER = "ZEBRAKEKSZ"


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    count: int


def probe_app(world: World) -> FastAPI:
    app = world.app()

    def take(item: Item) -> dict[str, str]:
        return {"name": item.name}

    def explode() -> None:
        raise RuntimeError(f"belső részlet: {MARKER}")

    async def explode_async() -> None:
        raise ValueError(f"belső részlet: {MARKER}")

    app.add_api_route("/_probe/body", take, methods=["POST"])
    app.add_api_route("/_probe/boom", explode)
    app.add_api_route("/_probe/boom-async", explode_async)
    return app


def post(client: TestClient, content: str) -> Any:
    return client.post(
        "/_probe/body", content=content.encode(), headers={"content-type": "application/json"}
    )


def ours(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if not r.name.startswith(("httpx", "httpcore"))]


@pytest.mark.parametrize(
    "body",
    [
        f'{{"name": "{MARKER}"',
        f'{{"name": 5, "count": "{MARKER}"}}',
        f'{{"name": "a", "count": 1, "{MARKER}": 1}}',
        f'{{"name": {{"{MARKER}": 1}}, "count": 1}}',
        f'["{MARKER}"]',
        MARKER,
    ],
)
def test_the_422_does_not_repeat_what_was_sent(
    world: World, caplog: pytest.LogCaptureFixture, body: str
) -> None:
    caplog.set_level(logging.DEBUG)
    with TestClient(probe_app(world)) as client:
        response = post(client, body)

    assert response.status_code == 422
    assert MARKER not in response.text
    assert all(MARKER not in record.getMessage() for record in ours(caplog))


def test_the_422_names_only_the_path_and_the_kind_of_the_error(world: World) -> None:
    with TestClient(probe_app(world)) as client:
        response = post(client, '{"count": "x"}')

    details = response.json()["detail"]
    assert {(tuple(d["loc"]), d["type"]) for d in details} == {
        (("body", "name"), "missing"),
        (("body", "count"), "int_parsing"),
    }
    assert all(set(d) == {"loc", "type"} for d in details)


@pytest.mark.parametrize("path", ["/_probe/boom", "/_probe/boom-async"])
def test_an_unexpected_error_is_a_fixed_500_and_the_log_has_the_type_only(
    world: World, caplog: pytest.LogCaptureFixture, path: str
) -> None:
    caplog.set_level(logging.DEBUG)
    with TestClient(probe_app(world)) as client:
        response = client.get(path)

    assert response.status_code == 500
    assert set(response.json()) == {"detail"}
    assert MARKER not in response.text
    records = ours(caplog)
    assert any(r.getMessage().endswith(("RuntimeError", "ValueError")) for r in records)
    assert all(MARKER not in r.getMessage() for r in records)
    assert all(r.exc_info is None and r.exc_text is None for r in records)


def test_the_server_is_started_without_an_access_log_and_does_not_wait_for_streams_to_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without a limit the server waits for every open stream before it stops the runs, and a
    container is killed before that (`docker stop` gives it ten seconds)."""
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: calls.append(options))

    code = main(
        {"LLM_BACKEND": "mock", "APP_MODE": "test", "API_HOST": "0.0.0.0", "API_PORT": "9000"}
    )

    assert code == 0
    assert calls == [
        {"host": "0.0.0.0", "port": 9000, "access_log": False, "timeout_graceful_shutdown": 5}
    ]
