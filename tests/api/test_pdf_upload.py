"""T-34 AC-3 and AC-10: the upload of a CV as a PDF.

A PDF comes as `multipart/form-data` with one `file` field or as an `application/pdf` body. The
type is the content, the limit holds while the body is read, the name of the file is never used,
and what is unreadable is a Hungarian 422 with the reason.
"""

import logging
import tempfile
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from support.pdf import (
    encrypted_pdf,
    image_only_pdf,
    padded_pdf,
    stream_pdf,
    text_pdf,
)

from api.api_rig import runtime_of
from esco_hr_agent.api.deps import MAX_BODY_BYTES
from esco_hr_agent.api.routes_cv import _limited_chunks
from esco_hr_agent.graph import messages
from esco_hr_agent.tools.cv_text import MAX_PDF_BYTES, MAX_PDF_PAGES

URL = "/v1/sessions/{}/cvs"
MARKER = "ZEBRAKEKSZ"
NAME_MARKER = "Kovacs-Bela-Onéletrajz"
LINES = [f"Szakács, {MARKER}", "Ételek elkészítése az étlap szerint"]
PDF_HEADER = {"content-type": "application/pdf"}
BAD_FORM = "A feltöltés nem értelmezhető: egyetlen „file” mezőben küldd a fájlt."


def new_session(client: TestClient) -> str:
    return str(client.post("/v1/sessions").json()["session_id"])


def post_form(
    client: TestClient,
    session_id: str,
    data: bytes,
    *,
    field: str = "file",
    name: str = "cv.pdf",
    kind: str = "application/pdf",
) -> Any:
    return client.post(URL.format(session_id), files={field: (name, data, kind)})


def post_pdf(client: TestClient, session_id: str, data: bytes) -> Any:
    return client.post(URL.format(session_id), content=data, headers=PDF_HEADER)


def cvs_of(client: TestClient, session_id: str) -> list[Any]:
    cvs: list[Any] = client.get(f"/v1/sessions/{session_id}").json()["cvs"]
    return cvs


# --- AC-3: the upload -----------------------------------------------------------------------------


def test_ac3_a_multipart_pdf_gives_the_cv_id_the_alias_the_pages_and_the_estimate(
    app_client: TestClient,
) -> None:
    session_id = new_session(app_client)

    response = post_form(app_client, session_id, text_pdf([LINES, ["Második oldal"]]))

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"cv_id", "alias", "pages", "estimated_seconds"}
    assert (body["alias"], body["pages"], body["estimated_seconds"]) == ("A jelölt", 2, 120)
    stored = runtime_of(app_client).store.get_text(body["cv_id"])
    assert stored == "\n".join([*LINES, "Második oldal"])


def test_ac3_an_application_pdf_body_is_the_same(app_client: TestClient) -> None:
    session_id = new_session(app_client)

    response = post_pdf(app_client, session_id, text_pdf([LINES]))

    assert response.status_code == 201
    assert response.json()["pages"] == 1
    assert runtime_of(app_client).store.get_text(response.json()["cv_id"]) == "\n".join(LINES)


def test_ac3_a_text_upload_still_has_one_page(app_client: TestClient) -> None:
    session_id = new_session(app_client)

    response = post_form(app_client, session_id, "Szakács\nszakács".encode(), kind="text/plain")

    assert (response.status_code, response.json()["pages"]) == (201, 1)


def test_ac3_the_pdfs_take_the_places_of_the_cvs_in_order(app_client: TestClient) -> None:
    session_id = new_session(app_client)

    aliases = [
        post_pdf(app_client, session_id, text_pdf([[f"{n}. CV"]])).json()["alias"] for n in range(3)
    ]

    assert aliases == ["A jelölt", "B jelölt", "C jelölt"]
    assert len(cvs_of(app_client, session_id)) == 3


@pytest.mark.parametrize(
    ("make", "reason"),
    [
        (lambda: image_only_pdf(), "image_only"),
        (lambda: encrypted_pdf("jelszo", text_pdf([LINES])), "encrypted"),
        (lambda: text_pdf([[f"oldal {n}"] for n in range(MAX_PDF_PAGES + 1)]), "too_many_pages"),
        (lambda: b"%PDF-1.4\nez csak a feje egy fajlnak", "corrupt"),
        (lambda: stream_pdf(b" " * (40 * 1024 * 1024)), "corrupt"),
    ],
    ids=["image_only", "encrypted", "too_many_pages", "corrupt", "bomb"],
)
@pytest.mark.parametrize("form", [True, False], ids=["multipart", "body"])
def test_ac3_an_unreadable_file_is_a_422_with_the_reason_and_keeps_nothing(
    app_client: TestClient, make: Any, reason: str, form: bool
) -> None:
    session_id = new_session(app_client)
    data = make()

    response = (
        post_form(app_client, session_id, data) if form else post_pdf(app_client, session_id, data)
    )

    assert response.status_code == 422
    assert response.json()["detail"] == messages.unreadable_document(reason)
    assert cvs_of(app_client, session_id) == []


def test_ac3_the_text_of_the_refusal_for_an_image_pdf_is_the_one_of_the_card(
    app_client: TestClient,
) -> None:
    session_id = new_session(app_client)

    response = post_pdf(app_client, session_id, image_only_pdf())

    assert response.json()["detail"] == "A fájl nem olvasható: kép alapú PDF, OCR nincs."


def test_ac3_every_reason_has_a_hungarian_text_that_names_the_reason() -> None:
    reasons = {"encrypted", "image_only", "too_large", "too_many_pages", "corrupt"}

    assert set(messages.UNREADABLE_DOCUMENT) == reasons
    for reason in reasons:
        text = messages.unreadable_document(reason)
        assert text.startswith("A fájl nem olvasható: ") and text.endswith(".")
        assert "hiányzik" not in text


def test_ac3_a_reason_without_a_text_is_told_as_a_corrupt_file() -> None:
    assert messages.unreadable_document("nincs-ilyen") == messages.unreadable_document("corrupt")


def test_ac3_a_pdf_for_an_unknown_session_is_a_404(app_client: TestClient) -> None:
    assert post_pdf(app_client, "nincs-ilyen", text_pdf([LINES])).status_code == 404


# --- the type is the content ---------------------------------------------------------------------


def test_the_content_decides_not_the_declared_type_or_the_name(app_client: TestClient) -> None:
    session_id = new_session(app_client)
    pdf = text_pdf([LINES])

    as_text_file = post_form(app_client, session_id, pdf, name="cv.txt", kind="text/plain")
    as_text_body = post_pdf(app_client, session_id, "Szakács\nszakács".encode())

    assert as_text_file.status_code == 201
    assert runtime_of(app_client).store.get_text(as_text_file.json()["cv_id"]) == "\n".join(LINES)
    assert as_text_body.status_code == 201
    assert runtime_of(app_client).store.get_text(as_text_body.json()["cv_id"]) == "Szakács\nszakács"


def test_binary_content_that_is_no_pdf_is_corrupt(app_client: TestClient) -> None:
    session_id = new_session(app_client)

    response = post_form(app_client, session_id, b"\x89PNG\r\n\x1a\n\xff\xfe", kind="image/png")

    assert response.status_code == 422
    assert response.json()["detail"] == messages.unreadable_document("corrupt")


# --- the limits: 2 MB for a PDF, 1 MB for the rest, held while the body is read -------------------


@pytest.mark.parametrize("form", [True, False], ids=["multipart", "body"])
def test_a_pdf_of_two_megabytes_is_read_and_one_byte_more_is_413(
    app_client: TestClient, form: bool
) -> None:
    session_id = new_session(app_client)

    def send(data: bytes) -> Any:
        if form:
            return post_form(app_client, session_id, data)
        return post_pdf(app_client, session_id, data)

    fits = send(padded_pdf(MAX_PDF_BYTES))
    too_big = send(padded_pdf(MAX_PDF_BYTES + 1))

    assert fits.status_code == 201
    assert too_big.status_code == 413
    assert too_big.json()["detail"] == "A PDF legfeljebb 2 MB lehet."
    assert len(cvs_of(app_client, session_id)) == 1


def test_a_text_file_may_be_one_megabyte_and_not_a_byte_more(app_client: TestClient) -> None:
    session_id = new_session(app_client)

    fits = post_form(app_client, session_id, b"a" * MAX_BODY_BYTES, kind="text/plain")
    too_big = post_form(app_client, session_id, b"a" * (MAX_BODY_BYTES + 1), kind="text/plain")
    body = post_pdf(app_client, session_id, b"b" * (MAX_BODY_BYTES + 1))

    assert fits.status_code == 201
    assert (too_big.status_code, body.status_code) == (413, 413)
    assert too_big.json()["detail"] == "A kérés törzse legfeljebb 1 MB lehet."
    assert len(cvs_of(app_client, session_id)) == 1


def test_a_body_without_a_length_is_cut_at_the_limit(app_client: TestClient) -> None:
    session_id = new_session(app_client)

    def chunks() -> Iterator[bytes]:
        yield b"%PDF-1.4\n"
        for _ in range(5):
            yield b"0" * (MAX_PDF_BYTES // 2)

    response = app_client.post(URL.format(session_id), content=chunks(), headers=PDF_HEADER)

    assert response.status_code == 413
    assert cvs_of(app_client, session_id) == []


def test_a_multipart_body_far_over_the_limit_is_413_and_never_stored(
    app_client: TestClient,
) -> None:
    session_id = new_session(app_client)

    response = post_form(app_client, session_id, b"%PDF-" + b"0" * (3 * MAX_PDF_BYTES))

    assert response.status_code == 413
    assert cvs_of(app_client, session_id) == []


class _Chunks:
    """A request that counts how many chunks were taken from its stream."""

    def __init__(self, count: int, size: int, declared: str | None = None) -> None:
        self.headers = {} if declared is None else {"content-length": declared}
        self.taken = 0
        self._count, self._size = count, size

    async def stream(self) -> AsyncIterator[bytes]:
        for _ in range(self._count):
            self.taken += 1
            yield b"0" * self._size


async def _drain(request: _Chunks, limit: int) -> list[bytes]:
    stream: Any = request
    return [chunk async for chunk in _limited_chunks(stream, limit)]


async def test_the_limit_stops_the_reading_and_does_not_wait_for_the_end() -> None:
    from fastapi import HTTPException

    request = _Chunks(count=1000, size=1024)

    with pytest.raises(HTTPException) as caught:
        await _drain(request, 10 * 1024)

    assert caught.value.status_code == 413
    assert request.taken == 11  # the chunk that went over the limit was the last one taken


async def test_the_limit_lets_through_exactly_what_it_allows() -> None:
    request = _Chunks(count=10, size=1024)

    chunks = await _drain(request, 10 * 1024)

    assert sum(map(len, chunks)) == 10 * 1024


async def test_a_declared_length_over_the_limit_is_refused_before_any_chunk() -> None:
    from fastapi import HTTPException

    request = _Chunks(count=3, size=10, declared=str(10 * 1024 + 1))

    with pytest.raises(HTTPException) as caught:
        await _drain(request, 10 * 1024)

    assert caught.value.status_code == 413
    assert request.taken == 0


# --- the form: one file, in memory ---------------------------------------------------------------


def test_a_form_with_a_wrong_field_name_is_refused(app_client: TestClient) -> None:
    session_id = new_session(app_client)

    response = post_form(app_client, session_id, text_pdf([LINES]), field="cv")

    assert (response.status_code, response.json()["detail"]) == (422, BAD_FORM)
    assert cvs_of(app_client, session_id) == []


def test_a_form_with_two_files_is_refused(app_client: TestClient) -> None:
    session_id = new_session(app_client)
    pdf = text_pdf([LINES])

    response = app_client.post(
        URL.format(session_id),
        files=[("file", ("a.pdf", pdf, "application/pdf")), ("file", ("b.pdf", pdf, "x/y"))],
    )

    assert (response.status_code, response.json()["detail"]) == (422, BAD_FORM)
    assert cvs_of(app_client, session_id) == []


def test_a_form_with_another_field_next_to_the_file_is_refused(app_client: TestClient) -> None:
    session_id = new_session(app_client)

    response = app_client.post(
        URL.format(session_id),
        data={"note": "megjegyzes"},
        files={"file": ("a.pdf", text_pdf([LINES]), "application/pdf")},
    )

    assert (response.status_code, response.json()["detail"]) == (422, BAD_FORM)


def test_a_form_without_a_file_or_a_boundary_is_refused(app_client: TestClient) -> None:
    session_id = new_session(app_client)

    empty = app_client.post(
        URL.format(session_id),
        content=b"--xx--\r\n",
        headers={"content-type": "multipart/form-data; boundary=xx"},
    )
    no_boundary = app_client.post(
        URL.format(session_id), content=b"x", headers={"content-type": "multipart/form-data"}
    )
    garbage = app_client.post(
        URL.format(session_id),
        content=b"nem multipart torzs",
        headers={"content-type": "multipart/form-data; boundary=xx"},
    )

    assert [r.status_code for r in (empty, no_boundary, garbage)] == [422, 422, 422]
    assert {r.json()["detail"] for r in (empty, no_boundary, garbage)} == {BAD_FORM}
    assert cvs_of(app_client, session_id) == []


def test_an_empty_text_file_is_refused_like_an_empty_cv(app_client: TestClient) -> None:
    session_id = new_session(app_client)

    response = post_form(app_client, session_id, b"  \n ", kind="text/plain")

    assert (response.status_code, response.json()["detail"]) == (422, "A CV szövege üres.")


def test_another_type_than_the_four_is_still_415(app_client: TestClient) -> None:
    session_id = new_session(app_client)

    response = app_client.post(
        URL.format(session_id), content=b"x", headers={"content-type": "image/png"}
    )

    assert response.status_code == 415
    assert "application/pdf" in response.json()["detail"]


def test_a_large_pdf_in_a_form_never_goes_to_a_temporary_file(
    app_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The text of a CV does not get to the disk outside the store that deletes it."""
    made: list[Any] = []
    real = tempfile.SpooledTemporaryFile

    class Spy(real):  # type: ignore[valid-type, misc]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            made.append(self)

    monkeypatch.setattr("starlette.formparsers.SpooledTemporaryFile", Spy)
    session_id = new_session(app_client)

    response = post_form(app_client, session_id, padded_pdf(MAX_PDF_BYTES))

    assert response.status_code == 201
    assert made, "the parser made no file at all: the test does not look at the right place"
    assert all(not file._rolled for file in made)


# --- AC-10: the name and the metadata of the file, and the raw text ------------------------------


def test_ac10_the_name_and_the_metadata_of_the_file_are_nowhere(
    app_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    session_id = new_session(app_client)
    info = {"Author": "Kovács Béla", "Title": f"Önéletrajz {MARKER}-META"}
    pdf = text_pdf([LINES], info=info)

    response = post_form(app_client, session_id, pdf, name=f"{NAME_MARKER}.pdf")

    assert response.status_code == 201
    cv_id = response.json()["cv_id"]
    stored = runtime_of(app_client).store.get_text(cv_id)
    assert stored == "\n".join(LINES)
    shown = response.text + str(app_client.get(f"/v1/sessions/{session_id}").json()) + stored
    assert not any(word in shown for word in ("Kovács", "Béla", "META", NAME_MARKER, "Kovacs"))
    ours = [r for r in caplog.records if not r.name.startswith(("httpx", "httpcore"))]
    assert all("Kovacs" not in r.getMessage() and "META" not in r.getMessage() for r in ours), (
        "a log line holds the name or the metadata of the file"
    )


@pytest.mark.parametrize("form", [True, False], ids=["multipart", "body"])
def test_ac10_a_refused_file_does_not_echo_its_name_or_text(
    app_client: TestClient, caplog: pytest.LogCaptureFixture, form: bool
) -> None:
    caplog.set_level(logging.DEBUG)
    session_id = new_session(app_client)
    broken = b"%PDF-1.4\n" + MARKER.encode() + b" nem fajl"

    response = (
        post_form(app_client, session_id, broken, name=f"{NAME_MARKER}.pdf")
        if form
        else post_pdf(app_client, session_id, broken)
    )

    assert response.status_code == 422
    assert MARKER not in response.text and NAME_MARKER not in response.text
    assert all(
        MARKER not in r.getMessage() and NAME_MARKER not in r.getMessage() for r in caplog.records
    )


def test_ac10_the_text_of_the_pdf_is_stored_raw_and_masked_only_for_the_model(
    app_client: TestClient,
) -> None:
    """The store keeps what the user sent (the address is needed to send the invitation)."""
    session_id = new_session(app_client)
    pdf = text_pdf([[f"Szakács {MARKER}", "Email: jolan.kiss@example.hu"]])

    response = post_pdf(app_client, session_id, pdf)

    runtime = runtime_of(app_client)
    cv_id = response.json()["cv_id"]
    assert "jolan.kiss@example.hu" in runtime.store.get_text(cv_id)
    assert runtime.store.resolve_contact(cv_id) == "jolan.kiss@example.hu"
