"""Errors that never repeat what the user sent (DESIGN 14.1, T-22 AC-16).

FastAPI's own 422 answer puts the sent value into the `input` field, and an unexpected exception
puts its message into the log; both could carry a CV. Here an answer names the path of the field
and the kind of the error, and an unexpected error is a fixed text with the type of the exception
in the log. A user's text can also be a key of an object, so a path part is kept only if it looks
like a field name.
"""

import logging
import re
from collections.abc import Iterable, Mapping
from typing import Any, cast

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

INTERNAL_ERROR = "Belső hiba történt. Kérlek próbáld újra később."
_FIELD_NAME = re.compile(r"[A-Za-z0-9_]{1,40}")
_log = logging.getLogger(__name__)


def problems(errors: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The path and the kind of every error, nothing else (no input, no message)."""
    return [{"loc": _safe_path(error), "type": str(error["type"])} for error in errors]


def parsed_body[M: BaseModel](model: type[M], body: bytes) -> M:
    """The body as `model`; a 422 that names the fields and the rules, never the values."""
    try:
        return model.model_validate_json(body)
    except ValidationError as error:
        found = problems(error.errors(include_input=False, include_context=False))
        raise HTTPException(status_code=422, detail=found) from None


def _safe_path(error: Mapping[str, Any]) -> list[str | int]:
    path = list(error["loc"])
    if error["type"] == "extra_forbidden":
        path = path[:-1]  # the last part is a key the user chose
    return [part if isinstance(part, int) or _FIELD_NAME.fullmatch(part) else "?" for part in path]


async def _invalid_request(request: Request, error: Exception) -> JSONResponse:
    errors = cast(RequestValidationError, error).errors()
    return JSONResponse({"detail": problems(errors)}, status_code=422)


class FailClosed:
    """The outermost layer of our app: an unexpected error is a 500 with a fixed text.

    A pure ASGI layer, not an exception handler: Starlette re-raises after a handler of `Exception`,
    and the server would then write the traceback, with the message of the error, to its log. If the
    answer has started (a stream), nothing can be sent any more and the stream just ends.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        started = False

        async def watch(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self._app(scope, receive, watch)
        except Exception as error:
            _log.error("unexpected_error: %s", type(error).__name__)
            if not started:
                answer = JSONResponse({"detail": INTERNAL_ERROR}, status_code=500)
                await answer(scope, receive, send)


def install_error_handling(app: FastAPI) -> None:
    """Replace the 422 answer and catch what nobody else catches."""
    app.add_exception_handler(RequestValidationError, _invalid_request)
    app.add_middleware(FailClosed)
