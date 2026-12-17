"""T-22 AC-3, AC-4, AC-5: the upload of a CV as text.

The limit of 6 000 characters belongs to `guard_input` and not to the upload (AC-4): the upload
accepts a CV that the guard will reject at run time, so the user is told by the run and in words.
"""

import json
import logging
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from api.api_rig import runtime_of
from esco_hr_agent.extraction.cache import DEMO, cache_key, session_scope
from esco_hr_agent.extraction.schemas import ExtractionResult
from esco_hr_agent.graph.nodes.guard import masked_cv_or_none
from esco_hr_agent.llm.prompts import load_prompt

MARKER = "ZEBRAKEKSZ"
CV = f"Kiss Jolán\nEmail: jolan.kiss@example.hu\nSzakács, {MARKER}, 3 év tapasztalat"
URL = "/v1/sessions/{}/cvs"
PLAIN = {"content-type": "text/plain; charset=utf-8"}
MEGABYTE = 1024 * 1024


def new_session(client: TestClient) -> str:
    return str(client.post("/v1/sessions").json()["session_id"])


def post_text(client: TestClient, session_id: str, text: str | bytes) -> Any:
    return client.post(URL.format(session_id), content=text, headers=PLAIN)


# AC-3


def test_a_text_upload_gives_the_cv_id_the_alias_and_the_estimate(app_client: TestClient) -> None:
    session_id = new_session(app_client)

    response = post_text(app_client, session_id, CV)

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"cv_id", "alias", "pages", "estimated_seconds"}
    assert (body["alias"], body["pages"], body["estimated_seconds"]) == ("A jelölt", 1, 120)
    assert runtime_of(app_client).store.get_text(body["cv_id"]) == CV


def test_a_json_upload_is_the_same(app_client: TestClient) -> None:
    session_id = new_session(app_client)

    response = app_client.post(URL.format(session_id), json={"text": CV})

    assert response.status_code == 201
    assert runtime_of(app_client).store.get_text(response.json()["cv_id"]) == CV


def test_the_aliases_follow_the_order_of_the_upload(app_client: TestClient) -> None:
    session_id = new_session(app_client)

    aliases = [
        app_client.post(URL.format(session_id), json={"text": f"{n}. CV"}).json()["alias"]
        for n in range(3)
    ]

    assert aliases == ["A jelölt", "B jelölt", "C jelölt"]


@pytest.mark.parametrize("scope", ["session", DEMO])
def test_a_cv_that_is_in_the_cache_costs_no_time(app_client: TestClient, scope: str) -> None:
    session_id = new_session(app_client)
    runtime = runtime_of(app_client)
    cv = masked_cv_or_none("cv_x", CV, runtime.settings.max_cv_chars)
    assert cv is not None
    key = cache_key(cv, load_prompt("extract_skills", 3), runtime.llm.digest)
    result = ExtractionResult(status="ok", mentions=(), unread_lines=(), drops={}, calls=())
    runtime.cache.put(key, result, scope=session_scope(session_id) if scope == "session" else DEMO)

    cached = app_client.post(URL.format(session_id), json={"text": CV}).json()
    other = app_client.post(URL.format(session_id), json={"text": CV + " más"}).json()

    assert cached["estimated_seconds"] == 0
    assert other["estimated_seconds"] == 120


# AC-4


def test_the_sixth_cv_is_refused(app_client: TestClient) -> None:
    session_id = new_session(app_client)
    for number in range(5):
        assert (
            app_client.post(URL.format(session_id), json={"text": f"CV {number}"}).status_code
            == 201
        )

    response = app_client.post(URL.format(session_id), json={"text": "CV 5"})

    assert response.status_code == 422
    assert "legfeljebb 5 CV" in response.text
    assert len(app_client.get(f"/v1/sessions/{session_id}").json()["cvs"]) == 5


@pytest.mark.parametrize("text", ["", "   ", "\n\t \r\n"])
def test_an_empty_cv_is_refused(app_client: TestClient, text: str) -> None:
    session_id = new_session(app_client)

    assert post_text(app_client, session_id, text).status_code == 422
    assert app_client.post(URL.format(session_id), json={"text": text}).status_code == 422
    assert app_client.get(f"/v1/sessions/{session_id}").json()["cvs"] == []


def test_a_cv_longer_than_the_guard_limit_is_accepted_at_the_upload(
    app_client: TestClient,
) -> None:
    session_id = new_session(app_client)

    response = post_text(app_client, session_id, "szakács " * 751)  # 6 008 characters

    assert response.status_code == 201


def test_a_body_of_one_megabyte_is_accepted_and_one_byte_more_is_not(
    app_client: TestClient,
) -> None:
    session_id = new_session(app_client)

    fits = post_text(app_client, session_id, "a" * MEGABYTE)
    too_big = post_text(app_client, session_id, "a" * (MEGABYTE + 1))

    assert fits.status_code == 201
    assert too_big.status_code == 413
    assert len(app_client.get(f"/v1/sessions/{session_id}").json()["cvs"]) == 1


def test_a_body_without_a_length_is_cut_at_the_limit_too(app_client: TestClient) -> None:
    session_id = new_session(app_client)

    def chunks() -> Iterator[bytes]:
        for _ in range(3):
            yield b"a" * (MEGABYTE // 2)

    response = app_client.post(URL.format(session_id), content=chunks(), headers=PLAIN)

    assert response.status_code == 413
    assert app_client.get(f"/v1/sessions/{session_id}").json()["cvs"] == []


def test_the_byte_order_mark_of_a_windows_file_is_not_part_of_the_cv(
    app_client: TestClient,
) -> None:
    """The guard would mark the first line as suspicious: a hidden character in it. Two sessions:
    the same text twice in one is refused (T-57)."""
    session_id = new_session(app_client)

    plain = post_text(app_client, session_id, CV.encode("utf-8-sig"))
    in_json = app_client.post(
        URL.format(new_session(app_client)),
        content=json.dumps({"text": CV}).encode("utf-8-sig"),
        headers={"content-type": "application/json"},
    )

    store = runtime_of(app_client).store
    assert store.get_text(plain.json()["cv_id"]) == CV
    assert store.get_text(in_json.json()["cv_id"]) == CV


def test_a_failed_estimate_keeps_no_cv(
    app_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The client gets no `cv_id` then, so the CV must not take one of the five places."""
    session_id = new_session(app_client)

    def broken(*_args: object) -> None:
        raise RuntimeError("a fault in the masking")

    monkeypatch.setattr("esco_hr_agent.api.routes_cv.masked_cv_or_none", broken)
    response = post_text(app_client, session_id, CV)

    assert response.status_code == 500
    assert app_client.get(f"/v1/sessions/{session_id}").json()["cvs"] == []


def test_a_text_that_is_not_utf8_is_refused(app_client: TestClient) -> None:
    session_id = new_session(app_client)

    response = post_text(app_client, session_id, MARKER.encode() + b"\xff\xfe\x80")

    assert response.status_code == 422


def test_another_kind_of_content_is_refused(app_client: TestClient) -> None:
    session_id = new_session(app_client)

    response = app_client.post(
        URL.format(session_id), content=b"x", headers={"content-type": "image/png"}
    )

    assert response.status_code == 415


# AC-5 and AC-16: what the user sent never comes back and never reaches a log line


BAD_BODIES: list[tuple[str, bytes]] = [
    ("application/json", f'{{"text": {MARKER}}}'.encode()),
    ("application/json", f'{{"text": 5, "{MARKER}": 1}}'.encode()),
    ("application/json", f'{{"{MARKER}": "x"}}'.encode()),
    ("application/json", f'["{MARKER}"]'.encode()),
    ("application/json", f'{{"text": "{MARKER}", "{MARKER}": 1}}'.encode()),
    ("text/plain", MARKER.encode() + b"\xff"),
    ("image/png", MARKER.encode()),
]


@pytest.mark.parametrize(("content_type", "body"), BAD_BODIES)
def test_a_refused_upload_does_not_echo_the_text(
    app_client: TestClient,
    caplog: pytest.LogCaptureFixture,
    content_type: str,
    body: bytes,
) -> None:
    caplog.set_level(logging.DEBUG)
    session_id = new_session(app_client)

    response = app_client.post(
        URL.format(session_id), content=body, headers={"content-type": content_type}
    )

    assert response.status_code in (415, 422)
    assert MARKER not in response.text
    assert all(MARKER not in record.getMessage() for record in caplog.records)


def test_an_accepted_upload_does_not_echo_the_text_either(
    app_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    session_id = new_session(app_client)

    response = post_text(app_client, session_id, CV)

    assert MARKER not in response.text
    ours = [r for r in caplog.records if not r.name.startswith(("httpx", "httpcore"))]
    assert all(MARKER not in r.getMessage() and "jolan.kiss" not in r.getMessage() for r in ours)


# T-57 AC-7: the same CV twice in one session


def test_t57_the_same_text_twice_in_a_session_is_refused_with_the_letter_of_the_first(
    app_client: TestClient,
) -> None:
    session_id = new_session(app_client)
    assert post_text(app_client, session_id, CV).status_code == 201

    response = post_text(app_client, session_id, CV)

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Ez az önéletrajz már fel van töltve ebben a munkamenetben: A jelölt."
    )
    assert len(app_client.get(f"/v1/sessions/{session_id}").json()["cvs"]) == 1


def test_t57_a_copy_that_differs_only_in_spaces_and_line_breaks_is_the_same_cv(
    app_client: TestClient,
) -> None:
    session_id = new_session(app_client)
    assert post_text(app_client, session_id, "Egy sor\nKét  szó").status_code == 201
    assert post_text(app_client, session_id, "Más önéletrajz").status_code == 201

    response = post_text(app_client, session_id, "  Egy sor\r\n\r\nKét szó \n")

    assert response.status_code == 422
    assert response.json()["detail"].endswith(": A jelölt.")


def test_t57_the_same_text_is_welcome_in_another_session(app_client: TestClient) -> None:
    first, second = new_session(app_client), new_session(app_client)

    assert post_text(app_client, first, CV).status_code == 201
    assert post_text(app_client, second, CV).status_code == 201
