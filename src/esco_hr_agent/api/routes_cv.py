"""The upload of a CV as text (DESIGN 11.1; T-22 AC-3, AC-4).

The limit of the length of a CV belongs to `guard_input`, which counts the masked text at run
time; the upload only refuses what is empty, not text, or too big for one request. The framework
has no limit of its own, so the body is read here, chunk by chunk, up to `MAX_BODY_BYTES`.
"""

import asyncio
import hashlib
from typing import Final

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, ValidationError

from esco_hr_agent.api.cv_store import SessionFull, UnknownSession
from esco_hr_agent.api.deps import UNKNOWN_SESSION, LiveSession, Runtime, RuntimeDep
from esco_hr_agent.api.errors import problems
from esco_hr_agent.api.schemas import CvUploaded
from esco_hr_agent.extraction.cache import cache_key, session_scope
from esco_hr_agent.extraction.extract import PROMPT_NAME, PROMPT_VERSION
from esco_hr_agent.graph.nodes.guard import masked_cv_or_none
from esco_hr_agent.llm.prompts import load_prompt

router = APIRouter(prefix="/v1/sessions/{session_id}/cvs")
MAX_BODY_BYTES: Final = 1024 * 1024
#: the reference machine takes about 2 minutes to read one CV (DESIGN 12.1)
SECONDS_PER_CV: Final = 120
_PLAIN = "text/plain"
_JSON = "application/json"


class _JsonUpload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str


@router.post("", status_code=201)
async def upload_cv(request: Request, session: LiveSession, runtime: RuntimeDep) -> CvUploaded:
    text = _text_of(await _read_body(request), request.headers.get("content-type"))
    if not text.strip():
        raise HTTPException(status_code=422, detail="A CV szövege üres.")
    try:
        cv_id, alias, seconds = await asyncio.to_thread(_keep, runtime, session.session_id, text)
    except UnknownSession:
        raise HTTPException(status_code=404, detail=UNKNOWN_SESSION) from None
    except SessionFull:
        limit = runtime.settings.max_cvs
        detail = f"Egy munkamenetbe legfeljebb {limit} CV tölthető fel."
        raise HTTPException(status_code=422, detail=detail) from None
    return CvUploaded(cv_id=cv_id, alias=alias, pages=1, estimated_seconds=seconds)


async def _read_body(request: Request) -> bytes:
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise _too_big()
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise _too_big()
    return bytes(body)


def _too_big() -> HTTPException:
    return HTTPException(status_code=413, detail="A kérés törzse legfeljebb 1 MB lehet.")


def _text_of(body: bytes, content_type: str | None) -> str:
    kind = (content_type or "").partition(";")[0].strip().lower()
    if kind not in (_PLAIN, _JSON):
        raise HTTPException(
            status_code=415, detail="Csak text/plain vagy application/json tartalom fogadható."
        )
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
