"""The HTTP client of the API, the way the load test uses it too (DESIGN 11.1; T-26 AC-1).

Every method returns plain dictionaries and lists: the UI does not rebuild the server's models.
A failed call raises `ApiError`, whose message is Hungarian and holds no URL and no id.
The ids of a session and of a run are secrets (whoever knows one reaches the session), so they
are only ever put into the path of a request, never into a log line or a message.
"""

import json
import logging
import os
import time
from collections.abc import Callable, Generator, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

from esco_hr_agent.ui import texts
from esco_hr_agent.ui.errors import ApiError, from_status
from esco_hr_agent.ui.payload import dicts_of, list_of, text_of
from esco_hr_agent.ui.sse import SseEvent, read_events

API_URL_ENV = "API_URL"
#: the address the API listens on by default; "localhost" would try ::1 first (slow on Windows)
DEFAULT_API_URL = "http://127.0.0.1:8000"
#: a busy session is retried for about two seconds: a run that was just cut stops a moment later
BUSY_RETRIES = 8
BUSY_PAUSE_S = 0.25
_CALL_TIMEOUT = httpx.Timeout(30.0, connect=5.0)
#: the server pings every 15 s while a model call runs, so a quiet minute means a dead server
_STREAM_TIMEOUT = httpx.Timeout(30.0, connect=5.0, read=60.0)

# httpx logs the URL of every request at INFO, and the URL holds an id.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)


@dataclass(frozen=True)
class Problem:
    """One refused item of a batch: its place (`index` is `None` for the batch itself) and kind."""

    index: int | None
    field: str
    kind: str


class BatchRejectedError(ApiError):
    """A save that the API answered with 422 and a list of problems: nothing was saved."""

    def __init__(self, error: ApiError, problems: Sequence[Problem]) -> None:
        super().__init__(error.kind, error.message, error.status)
        self.problems = tuple(problems)


def default_base_url() -> str:
    """The address of the API: `API_URL`, else the local default."""
    return os.environ.get(API_URL_ENV) or DEFAULT_API_URL


class ApiClient:
    """One client per browser session or per process; `httpx.Client` is safe to share."""

    def __init__(
        self,
        base_url: str,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"), transport=transport, timeout=_CALL_TIMEOUT
        )
        self._sleep = sleep

    def close(self) -> None:
        self._http.close()

    # --- plain calls ---------------------------------------------------------------------------

    def ready(self) -> dict[str, Any]:
        """`/ready`: the body is the answer both when ready (200) and when not (503)."""
        try:
            response = self._http.get("/ready")
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            raise _transport_error(error, streaming=False) from None
        if response.status_code not in (200, 503):
            raise from_status(response.status_code, _body_of(response))
        return _object(_body_of(response))

    def create_session(self) -> str:
        session_id = self._call("POST", "/v1/sessions").get("session_id")
        if not isinstance(session_id, str) or not session_id:
            raise ApiError("protocol", texts.PROTOCOL)
        return session_id

    def get_session(self, session_id: str) -> dict[str, Any]:
        return self._call("GET", f"/v1/sessions/{_part(session_id)}")

    def delete_session(self, session_id: str) -> None:
        self._call("DELETE", f"/v1/sessions/{_part(session_id)}")

    def upload_cv(self, session_id: str, text: str) -> dict[str, Any]:
        """The text of one CV as `text/plain`; no file name is ever sent."""
        return self._call(
            "POST",
            f"/v1/sessions/{_part(session_id)}/cvs",
            content=text.encode("utf-8"),
            headers={"Content-Type": "text/plain; charset=utf-8"},
        )

    def get_run(self, thread_id: str) -> dict[str, Any]:
        return self._call("GET", f"/v1/runs/{_part(thread_id)}")

    def get_occupation(self, uri: str) -> dict[str, Any]:
        return self._call("GET", "/v1/esco/occupation", params={"uri": uri})

    def get_masked_cv(self, session_id: str, cv_id: str) -> dict[str, Any]:
        """The CV as the model got it: masked, in numbered lines. The server makes it anew on
        every call, so the page asks once per CV."""
        return self._call("GET", f"/v1/sessions/{_part(session_id)}/cvs/{_part(cv_id)}/masked")

    def interviewers(self) -> dict[str, Any]:
        """The owners of the calendars of the server, in the order of the files."""
        return self._call("GET", "/v1/interviewers")

    def outbox(self) -> dict[str, Any]:
        """The letters that were "sent", oldest first; there is no address in it."""
        return self._call("GET", "/v1/outbox")

    def put_confirmations(
        self, session_id: str, occupation_uri: str, items: Sequence[dict[str, Any]]
    ) -> dict[str, Any]:
        """Save a batch of decisions; a refused batch raises `BatchRejectedError`."""
        path = f"/v1/sessions/{_part(session_id)}/confirmations"
        body = {"occupation_uri": occupation_uri, "items": list(items)}
        response = self._send("PUT", path, json=body)
        if response.status_code == 422:
            raise BatchRejectedError(
                from_status(422, _body_of(response)), _problems(_body_of(response))
            )
        return self._answer(response)

    # --- streams -------------------------------------------------------------------------------

    def stream_message(
        self, session_id: str, payload: dict[str, Any]
    ) -> Generator[SseEvent, None, None]:
        """A run: the events of the stream. The request is sent when the first event is asked."""
        return self._stream(f"/v1/sessions/{_part(session_id)}/messages", payload)

    def resume(self, thread_id: str, value: dict[str, Any]) -> Generator[SseEvent, None, None]:
        """The paused run goes on with `value` (`{"clarify": ...}` or `{"approval": ...}`)."""
        return self._stream(f"/v1/runs/{_part(thread_id)}/resume", value)

    def _stream(self, path: str, body: dict[str, Any]) -> Generator[SseEvent, None, None]:
        response = self._open(path, body)
        try:
            yield from read_events(_chunks(response))
        finally:
            response.close()

    def _open(self, path: str, body: dict[str, Any]) -> httpx.Response:
        """The open response of the stream; a busy session is asked again a few times."""
        attempt = 0
        while True:
            request = self._http.build_request(
                "POST",
                path,
                content=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
                timeout=_STREAM_TIMEOUT,
            )
            try:
                response = self._http.send(request, stream=True)
            except (httpx.HTTPError, httpx.InvalidURL) as error:
                raise _transport_error(error, streaming=False) from None
            if response.status_code < 400:
                return response
            failure = _failure(response)
            if failure.kind != "busy" or attempt >= BUSY_RETRIES:
                raise failure
            attempt += 1
            self._sleep(BUSY_PAUSE_S)

    # --- helpers -------------------------------------------------------------------------------

    def _call(self, method: str, path: str, **options: Any) -> dict[str, Any]:
        return self._answer(self._send(method, path, **options))

    def _send(self, method: str, path: str, **options: Any) -> httpx.Response:
        try:
            return self._http.request(method, path, **options)
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            raise _transport_error(error, streaming=False) from None

    @staticmethod
    def _answer(response: httpx.Response) -> dict[str, Any]:
        if response.status_code >= 400:
            raise from_status(response.status_code, _body_of(response))
        if response.status_code == 204:
            return {}
        return _object(_body_of(response))


def _chunks(response: httpx.Response) -> Generator[bytes, None, None]:
    try:
        yield from response.iter_bytes()
    except (httpx.HTTPError, httpx.StreamError) as error:
        raise _transport_error(error, streaming=True) from None


def _failure(response: httpx.Response) -> ApiError:
    """The error of a refused stream request; the body is read and the response closed."""
    try:
        response.read()
        body = _body_of(response)
    except httpx.HTTPError:
        body = None
    finally:
        response.close()
    return from_status(response.status_code, body)


def _transport_error(error: Exception, *, streaming: bool) -> ApiError:
    """The error of a call that did not get an answer. The text of `error` is dropped: it holds
    the URL, and the URL holds an id."""
    if isinstance(error, httpx.TimeoutException) and not isinstance(error, httpx.ConnectTimeout):
        return ApiError("timeout", texts.TIMEOUT)
    if streaming and not isinstance(error, httpx.ConnectError | httpx.ConnectTimeout):
        return ApiError("stream_broken", texts.STREAM_BROKEN)
    return ApiError("unreachable", texts.UNREACHABLE)


def _body_of(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _object(body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ApiError("protocol", texts.PROTOCOL)
    return body


def _problems(body: Any) -> list[Problem]:
    """The problems of a 422 `detail`; `loc` is `["items", 3, "line"]` or `["occupation_uri"]`."""
    detail = body.get("detail") if isinstance(body, dict) else None
    return [_problem(entry) for entry in dicts_of(detail)]


def _problem(entry: dict[str, Any]) -> Problem:
    place = list_of(entry.get("loc"))
    kind = text_of(entry.get("type"))
    if len(place) > 1 and place[0] == "items" and isinstance(place[1], int):
        return Problem(place[1], text_of(place[2]) if len(place) > 2 else "", kind)
    return Problem(None, text_of(place[0]) if place else "", kind)


def _part(identifier: str) -> str:
    """An id as one path segment; a `:` is legal there, a `/` is not."""
    return quote(identifier, safe=":")
