"""The upload of a CV as text or as a PDF (DESIGN 11.1; T-22 AC-3, AC-4; T-34 AC-3).

The limit of the length of a CV belongs to `guard_input`, which counts the masked text at run
time; the upload only refuses what is empty, not text, or too big for one request. The framework
has no limit of its own, so a text body is read chunk by chunk, up to `MAX_BODY_BYTES`, by
`deps.read_body`, which the endpoints of the runs use too.

A PDF comes as `multipart/form-data` with one `file` field, or as an `application/pdf` body. It
may be 2 MB, text 1 MB, and what it is the content says (`%PDF-`), not the declared type and not
the name of the file; the name is never read, logged or returned (it may be a person's name). The
limit holds while the body is read, in both forms. The multipart parser keeps the file in memory,
never in a temporary file. The text of the PDF is read by `read_cv_text` (a worker thread, with
limits) and stored raw, like a pasted CV: it reaches the model only through `guard_input`.
"""

import asyncio
import hashlib
from collections.abc import AsyncGenerator
from typing import Final

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, ValidationError
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from esco_hr_agent.api.cv_store import SessionFull, UnknownSession
from esco_hr_agent.api.deps import (
    MAX_BODY_BYTES,
    UNKNOWN_SESSION,
    LiveSession,
    Runtime,
    RuntimeDep,
    read_body,
)
from esco_hr_agent.api.errors import problems
from esco_hr_agent.api.schemas import CvUploaded
from esco_hr_agent.extraction.cache import cache_key, session_scope
from esco_hr_agent.extraction.extract import PROMPT_NAME, PROMPT_VERSION
from esco_hr_agent.graph import messages
from esco_hr_agent.graph.nodes.guard import masked_cv_or_none
from esco_hr_agent.llm.prompts import load_prompt
from esco_hr_agent.tools.cv_text import (
    MAX_PDF_BYTES,
    CvText,
    UnreadableDocument,
    read_cv_text,
)

router = APIRouter(prefix="/v1/sessions/{session_id}/cvs")
#: the reference machine takes about 2 minutes to read one CV (DESIGN 12.1)
SECONDS_PER_CV: Final = 120
_PLAIN = "text/plain"
_JSON = "application/json"
_PDF = "application/pdf"
_FORM = "multipart/form-data"
_FILE_FIELD = "file"
#: what a multipart body may hold besides the file: the boundaries and the headers of the part
_FORM_OVERHEAD: Final = 16 * 1024
_PDF_START: Final = b"%PDF-"
_BAD_FORM = "A feltöltés nem értelmezhető: egyetlen „file” mezőben küldd a fájlt."
_WRONG_TYPE = (
    "Csak text/plain, application/json, application/pdf vagy multipart/form-data fogadható."
)
_TOO_BIG_PDF = "A PDF legfeljebb 2 MB lehet."
_TOO_BIG_TEXT = "A kérés törzse legfeljebb 1 MB lehet."


class _JsonUpload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str


@router.post("", status_code=201)
async def upload_cv(request: Request, session: LiveSession, runtime: RuntimeDep) -> CvUploaded:
    document = await _document(request, runtime)
    if not document.text.strip():
        raise HTTPException(status_code=422, detail="A CV szövege üres.")
    try:
        cv_id, alias, seconds = await asyncio.to_thread(
            _keep, runtime, session.session_id, document.text
        )
    except UnknownSession:
        raise HTTPException(status_code=404, detail=UNKNOWN_SESSION) from None
    except SessionFull:
        limit = runtime.settings.max_cvs
        detail = f"Egy munkamenetbe legfeljebb {limit} CV tölthető fel."
        raise HTTPException(status_code=422, detail=detail) from None
    return CvUploaded(cv_id=cv_id, alias=alias, pages=document.pages, estimated_seconds=seconds)


async def _document(request: Request, runtime: Runtime) -> CvText:
    """The raw text and the page count of the upload, whatever its form."""
    kind = (request.headers.get("content-type") or "").partition(";")[0].strip().lower()
    if kind in (_PLAIN, _JSON):
        return CvText(text=_text_of(await read_body(request), kind), pages=1)
    if kind not in (_PDF, _FORM):
        raise HTTPException(status_code=415, detail=_WRONG_TYPE)
    data = await (_form_file(request) if kind == _FORM else _limited_body(request, MAX_PDF_BYTES))
    if len(data) > (MAX_PDF_BYTES if data.startswith(_PDF_START) else MAX_BODY_BYTES):
        raise _too_big(data)
    try:
        return await read_cv_text(data, max_cv_chars=runtime.settings.max_cv_chars)
    except UnreadableDocument as error:
        detail = messages.unreadable_document(error.reason)
        raise HTTPException(status_code=422, detail=detail) from None


def _too_big(data: bytes) -> HTTPException:
    return HTTPException(
        status_code=413, detail=_TOO_BIG_PDF if data.startswith(_PDF_START) else _TOO_BIG_TEXT
    )


async def _limited_chunks(request: Request, limit: int) -> AsyncGenerator[bytes, None]:
    """The body chunk by chunk; a chunk over `limit` is a 413 and nothing more is read."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise HTTPException(status_code=413, detail=_TOO_BIG_PDF)
    seen = 0
    async for chunk in request.stream():
        seen += len(chunk)
        if seen > limit:
            raise HTTPException(status_code=413, detail=_TOO_BIG_PDF)
        yield chunk


async def _limited_body(request: Request, limit: int) -> bytes:
    return b"".join([chunk async for chunk in _limited_chunks(request, limit)])


class _InMemoryParser(MultiPartParser):
    """The multipart parser of Starlette, with a file that never goes to a temporary file."""

    spool_max_size = MAX_PDF_BYTES + _FORM_OVERHEAD


async def _form_file(request: Request) -> bytes:
    """The bytes of the one `file` field of a multipart body; anything else in it is a 422."""
    stream = _limited_chunks(request, MAX_PDF_BYTES + _FORM_OVERHEAD)
    parser = _InMemoryParser(
        request.headers, stream, max_files=1, max_fields=0, max_part_size=_FORM_OVERHEAD
    )
    try:
        form = await parser.parse()
    except MultiPartException:
        raise HTTPException(status_code=422, detail=_BAD_FORM) from None
    try:
        items = form.multi_items()
        if len(items) != 1 or items[0][0] != _FILE_FIELD or not isinstance(items[0][1], UploadFile):
            raise HTTPException(status_code=422, detail=_BAD_FORM)
        return await items[0][1].read()
    finally:
        await form.close()


def _text_of(body: bytes, kind: str) -> str:
    try:
        decoded = body.decode("utf-8-sig")  # without the mark that Windows editors put first
    except UnicodeDecodeError:
        raise HTTPException(status_code=422, detail="A CV szövege nem UTF-8 kódolású.") from None
    if kind == _PLAIN:
        return decoded
    try:
        return _JsonUpload.model_validate_json(decoded).text
    except ValidationError as error:
        found = problems(error.errors(include_input=False, include_context=False))
        raise HTTPException(status_code=422, detail=found) from None


def _keep(runtime: Runtime, session_id: str, text: str) -> tuple[str, str, int]:
    """Estimate the extraction, then store the CV: a failed estimate must not leave a CV behind
    that the client knows nothing about. Blocking: the hash, the file and the masking."""
    seconds = _estimated_seconds(runtime, session_id, text)
    sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
    cv = runtime.store.add_cv(session_id, text, sha256, limit=runtime.settings.max_cvs)
    return cv.cv_id, cv.alias, seconds


def _estimated_seconds(runtime: Runtime, session_id: str, text: str) -> int:
    """0 when the extraction of this very text, as the model would get it, is in the cache."""
    # The CV has no id yet, and the key of the cache does not hold one.
    masked = masked_cv_or_none("cv_new", text, runtime.settings.max_cv_chars)
    if masked is not None:
        key = cache_key(masked, load_prompt(PROMPT_NAME, PROMPT_VERSION), runtime.llm.digest)
        if runtime.cache.get(key, scope=session_scope(session_id)) is not None:
            return 0
    return SECONDS_PER_CV
