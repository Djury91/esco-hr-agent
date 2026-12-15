"""T-33 step B (follow-up of T-34): one reader of the body, with the limit as a parameter.

`deps.read_body(request, limit=...)` is the one reader that stops at the limit while it reads, and
`routes_cv` uses it instead of a copy of its own. The behaviour does not change: a text body may be
1 MB, a PDF 2 MB, in the form or as a body, and the reading stops at the first chunk over the limit
(the tests count the chunks the client was asked for).
"""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastapi import HTTPException
from support.pdf import padded_pdf

from api.api_rig import World
from api.run_rig import serving
from esco_hr_agent.api import routes_cv
from esco_hr_agent.api.deps import MAX_BODY_BYTES, read_body
from esco_hr_agent.tools.cv_text import MAX_PDF_BYTES

KIB = 1024
URL = "/v1/sessions/{}/cvs"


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


async def _read(request: _Chunks, limit: int) -> bytes:
    stream: Any = request
    return await read_body(stream, limit=limit)


# --- the reader ---------------------------------------------------------------------------------


async def test_the_limit_stops_the_reading_and_does_not_wait_for_the_end() -> None:
    request = _Chunks(count=1000, size=KIB)

    with pytest.raises(HTTPException) as caught:
        await _read(request, 10 * KIB)

    assert caught.value.status_code == 413
    assert request.taken == 11  # the chunk that went over the limit was the last one taken


async def test_the_limit_lets_through_exactly_what_it_allows() -> None:
    request = _Chunks(count=10, size=KIB)

    body = await _read(request, 10 * KIB)

    assert len(body) == 10 * KIB


async def test_a_declared_length_over_the_limit_is_refused_before_any_chunk() -> None:
    request = _Chunks(count=3, size=10, declared=str(10 * KIB + 1))

    with pytest.raises(HTTPException) as caught:
        await _read(request, 10 * KIB)

    assert caught.value.status_code == 413
    assert request.taken == 0


async def test_a_limit_larger_than_the_default_lets_a_larger_body_through() -> None:
    request = _Chunks(count=2, size=MAX_PDF_BYTES // 2 + 1)  # a little over 2 MB

    body = await _read(request, MAX_PDF_BYTES + 16 * KIB)

    assert len(body) == 2 * (MAX_PDF_BYTES // 2 + 1)


async def test_without_a_limit_the_body_may_be_one_megabyte() -> None:
    fits = _Chunks(count=2, size=MAX_BODY_BYTES // 2)
    too_big = _Chunks(count=2, size=MAX_BODY_BYTES // 2 + 1)
    stream: Any = fits

    assert len(await read_body(stream)) == MAX_BODY_BYTES
    with pytest.raises(HTTPException) as caught:
        await read_body(too_big)  # type: ignore[arg-type]
    assert caught.value.status_code == 413


def test_the_upload_has_no_reader_of_its_own() -> None:
    assert not hasattr(routes_cv, "_limited_chunks")


# --- the endpoints, with the body cut while it is read ------------------------------------------


class _Counted:
    """An upload body that says how many chunks the server asked for."""

    def __init__(self, first: bytes, chunk: int, count: int) -> None:
        self.first, self.chunk, self.count, self.taken = first, chunk, count, 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        self.taken += 1
        yield self.first
        for _ in range(self.count):
            self.taken += 1
            yield b"0" * self.chunk


async def test_a_text_body_over_one_megabyte_is_cut_while_it_is_read(world: World) -> None:
    async with serving(world) as served:
        session_id = await served.session()
        body = _Counted(b"a" * (256 * KIB), 256 * KIB, 1000)

        response = await served.http.post(
            URL.format(session_id), content=body, headers={"content-type": "text/plain"}
        )

        assert response.status_code == 413
        assert response.json()["detail"] == "A kérés törzse legfeljebb 1 MB lehet."
        assert body.taken == 5  # four chunks are 1 MB, the fifth is the one over it


async def test_a_pdf_body_over_two_megabytes_is_cut_while_it_is_read(world: World) -> None:
    async with serving(world) as served:
        session_id = await served.session()
        body = _Counted(b"%PDF-1.4\n", 512 * KIB, 1000)

        response = await served.http.post(
            URL.format(session_id), content=body, headers={"content-type": "application/pdf"}
        )

        assert response.status_code == 413
        assert response.json()["detail"] == "A PDF legfeljebb 2 MB lehet."
        assert body.taken == 5  # the first line and the fourth chunk of 512 KiB are over 2 MB


async def test_a_pdf_in_a_form_over_two_megabytes_is_cut_while_it_is_read(world: World) -> None:
    head = (
        b'--LIMIT\r\nContent-Disposition: form-data; name="file"; filename="cv.pdf"\r\n'
        b"Content-Type: application/pdf\r\n\r\n%PDF-1.4\n"
    )
    async with serving(world) as served:
        session_id = await served.session()
        body = _Counted(head, 512 * KIB, 1000)

        response = await served.http.post(
            URL.format(session_id),
            content=body,
            headers={"content-type": "multipart/form-data; boundary=LIMIT"},
        )

        assert response.status_code == 413
        assert body.taken == 6


async def test_the_limits_are_still_one_and_two_megabytes_to_the_byte(world: World) -> None:
    async with serving(world) as served:
        session_id = await served.session()
        text = "a" * MAX_BODY_BYTES

        fits = await served.http.post(
            URL.format(session_id), content=text, headers={"content-type": "text/plain"}
        )
        over = await served.http.post(
            URL.format(session_id), content=text + "a", headers={"content-type": "text/plain"}
        )
        pdf = await served.http.post(
            URL.format(session_id),
            content=padded_pdf(MAX_PDF_BYTES),
            headers={"content-type": "application/pdf"},
        )
        pdf_over = await served.http.post(
            URL.format(session_id),
            content=padded_pdf(MAX_PDF_BYTES + 1),
            headers={"content-type": "application/pdf"},
        )

        assert [r.status_code for r in (fits, over, pdf, pdf_over)] == [201, 413, 201, 413]
