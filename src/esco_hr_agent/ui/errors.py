"""What the UI says when the API cannot be used: one error type, one Hungarian message each.

The message is chosen here, from the status and the kind of the failure. It never holds the URL of
the request, an id, or text that the user or the model wrote: `httpx` puts the URL into its
exceptions, and the URL of a session endpoint holds the session id, which is a secret.
"""

from typing import Any, Literal

from esco_hr_agent.ui import texts

ErrorKind = Literal[
    "unreachable",
    "timeout",
    "not_found",
    "busy",
    "not_paused",
    "too_large",
    "unsupported",
    "invalid",
    "unavailable",
    "server",
    "protocol",
    "stream_broken",
]
#: the answer of the API to a resume that no question waits for (`routes_runs.NOT_PAUSED`)
NOT_PAUSED_DETAIL = "A futás nem vár válaszra."
_MAX_DETAIL = 300


class ApiError(Exception):
    """A failed call; `message` is Hungarian and safe to show."""

    def __init__(self, kind: ErrorKind, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.kind: ErrorKind = kind
        self.message = message
        self.status = status


def from_status(status: int, body: Any) -> ApiError:
    """The error of an HTTP status; `body` is the parsed JSON of the answer or `None`."""
    detail = body.get("detail") if isinstance(body, dict) else None
    text = _sentence(detail)
    if status == 404:
        return ApiError("not_found", texts.NOT_FOUND, status)
    if status == 409:
        if text == NOT_PAUSED_DETAIL:
            return ApiError("not_paused", NOT_PAUSED_DETAIL, status)
        return ApiError("busy", texts.BUSY, status)
    if status == 413:
        return ApiError("too_large", text or texts.TOO_LARGE, status)
    if status == 415:
        return ApiError("unsupported", text or texts.UNSUPPORTED, status)
    if status == 422:
        return ApiError("invalid", text or _invalid(detail), status)
    if status == 503:
        return ApiError("unavailable", text or texts.SERVICE_UNAVAILABLE, status)
    if status >= 500:
        return ApiError("server", texts.SERVER_ERROR, status)
    return ApiError("invalid", texts.INVALID, status)


def _sentence(detail: Any) -> str | None:
    """The `detail` of the API if it is one short sentence."""
    if isinstance(detail, str) and detail.strip() and len(detail) <= _MAX_DETAIL:
        return detail
    return None


def _invalid(detail: Any) -> str:
    """The message for the list form of a 422: the first error kind we have a sentence for."""
    if isinstance(detail, list):
        for problem in detail:
            known = _known(problem)
            if known is not None:
                return known
    return texts.INVALID


def _known(problem: Any) -> str | None:
    """The sentence for one problem of the list. The same kind can mean two things (`not_asked`),
    so a problem about the `approval` is looked up among the approval sentences first."""
    if not isinstance(problem, dict):
        return None
    kind, place = problem.get("type"), problem.get("loc")
    if not isinstance(kind, str):
        return None
    if isinstance(place, list) and place[:1] == ["approval"] and kind in texts.APPROVAL_DETAILS:
        return texts.APPROVAL_DETAILS[kind]
    return texts.INVALID_DETAILS.get(kind)
