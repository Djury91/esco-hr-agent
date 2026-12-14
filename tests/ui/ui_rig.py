"""Helpers of the UI tests (T-26): a fake API over `httpx.MockTransport` and the `AppTest` harness.

`FakeApi` answers like the real API (same paths, same JSON shapes, same Hungarian `detail` texts)
and records every request, so a test asserts what the UI sent. A run is a list of SSE events or a
list of raw chunks (to cut a character in half), or any `httpx.Response`. `live_tree` reads the
page as the browser would see it in the middle of a run, which is how a test proves that the
widgets are disabled while a stream is read.
"""

import json
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from streamlit.runtime.scriptrunner_utils.script_run_context import get_script_run_ctx
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import ElementTree, parse_tree_from_messages

from esco_hr_agent.ui.client import ApiClient
from esco_hr_agent.ui.state import CLIENT_KEY, STATE_KEY, UiData

APP_FILE = Path(__file__).resolve().parents[2] / "src" / "esco_hr_agent" / "ui" / "app.py"
BASE = "http://api.test"
SESSION = "sess-SECRET-abc123"
THREAD = f"{SESSION}:1"
BASE_URI = "http://data.europa.eu/esco/occupation/"
COOK_URI = BASE_URI + "cook-0001"
WAITER_URI = BASE_URI + "waiter-0002"
ESCO_PAGE = "https://esco.ec.europa.eu/hu/classification/occupation?uri="

Event = tuple[str, dict[str, Any]]
Handler = Callable[[httpx.Request], httpx.Response]


# --- events -------------------------------------------------------------------------------------


def node_start(node: str, parent: str | None = None) -> Event:
    return "node_start", {"thread_id": THREAD, "node": node, "parent": parent}


def llm_call(
    *, queue_ms: int = 0, cache_hit: bool = False, server_errors: Sequence[tuple[int, int]] = ()
) -> dict[str, Any]:
    return {
        "prompt_name": "plan",
        "prompt_tokens": 100,
        "output_tokens": 20,
        "queue_ms": queue_ms,
        "duration_ms": 900,
        "repaired": False,
        "cache_hit": cache_hit,
        "outcome": "ok",
        "server_errors": [{"code": code, "lost_ms": lost} for code, lost in server_errors],
    }


def node_end(
    node: str,
    parent: str | None = None,
    *,
    elapsed_ms: int | None = 120,
    calls: Sequence[dict[str, Any]] = (),
    prompt_tokens: int = 0,
    output_tokens: int = 0,
    retries: int = 0,
) -> Event:
    return "node_end", {
        "thread_id": THREAD,
        "node": node,
        "parent": parent,
        "elapsed_ms": elapsed_ms,
        "llm_calls": list(calls),
        "prompt_tokens": prompt_tokens,
        "output_tokens": output_tokens,
        "retries": retries,
    }


def hit(uri: str, label: str, cos: float | None, lang: str = "hu") -> dict[str, Any]:
    return {"uri": uri, "label": label, "lang": lang, "cos": cos}


def rag_event(
    *,
    query: str = "szakács",
    kind: str = "occupation",
    verdict: str = "exact",
    attempts: Sequence[Sequence[dict[str, Any]]] | None = None,
) -> Event:
    tried = attempts if attempts is not None else [[hit(COOK_URI, "szakács", 0.912)]]
    return "rag", {
        "thread_id": THREAD,
        "query": query,
        "kind": kind,
        "verdict": verdict,
        "attempts": [
            {"query": {"raw": query, "hu": query, "en": "cook"}, "hits": list(hits)}
            for hits in tried
        ],
    }


def candidate_event(alias: str = "Jelölt A") -> Event:
    candidate: dict[str, Any] = {
        "cv_id": "cv-1",
        "alias": alias,
        "status": "ok",
        "rows": [],
        "gap": None,
    }
    return "candidate", {"thread_id": THREAD, "candidate": candidate}


def option(
    uri: str,
    label: str,
    *,
    isco: str = "5120",
    summary: str = "Ételeket készít.",
    lang: str = "hu",
    link: str | None = None,
) -> dict[str, Any]:
    return {
        "uri": uri,
        "label": label,
        "lang": lang,
        "isco_code": isco,
        "summary": summary,
        "esco_link": ESCO_PAGE + uri if link is None else link,
    }


def default_options() -> list[dict[str, Any]]:
    return [
        option(COOK_URI, "szakács", isco="5120"),
        option(WAITER_URI, "pincér", isco="5131", summary="Vendéget szolgál ki."),
        option(BASE_URI + "c-3", "séf", isco="3434"),
        option(BASE_URI + "c-4", "konyhai kisegítő", isco="9412"),
        option(BASE_URI + "c-5", "cukrász", isco="7512"),
    ]


def interrupt_event(options: Sequence[dict[str, Any]] | None = None) -> Event:
    payload = {
        "type": "occupation_choice",
        "question": "Melyik foglalkozásra gondoltál?",
        "options": list(default_options() if options is None else options),
        "allow_none": True,
    }
    return "interrupt", {"thread_id": THREAD, "type": "occupation_choice", "payload": payload}


def final_event(text: str = "Ez a válasz.", status: str = "done", **answer: Any) -> Event:
    body = {
        "text": text,
        "sections": [],
        "citations": [],
        "dropped_count": 0,
        "comparison": None,
        **answer,
    }
    return "final", {"thread_id": THREAD, "status": status, "answer": body, "errors": []}


def error_event(message: str = "A szolgáltatás átmenetileg nem elérhető.") -> Event:
    return "error", {"thread_id": THREAD, "code": "llm_unavailable", "message": message}


def standard_run(text: str = "Ez a válasz.") -> list[Event]:
    return [
        node_start("guard_input"),
        node_end("guard_input"),
        node_start("plan"),
        node_end("plan", calls=[llm_call(queue_ms=40)], prompt_tokens=100, output_tokens=20),
        node_start("compose_answer"),
        node_end("compose_answer"),
        final_event(text),
    ]


def encode(events: Sequence[Event]) -> bytes:
    return b"".join(
        f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()
        for name, data in events
    )


class ChunkStream(httpx.SyncByteStream):
    """A body that comes in the chunks the test chose; `between` runs before each chunk."""

    def __init__(
        self, chunks: Sequence[bytes], between: Callable[[int], None] | None = None
    ) -> None:
        self._chunks = list(chunks)
        self._between = between

    def __iter__(self) -> Iterator[bytes]:
        for number, chunk in enumerate(self._chunks):
            if self._between is not None:
                self._between(number)
            yield chunk


class BreakingStream(httpx.SyncByteStream):
    """A body that gives `first`, then fails with `error`, like a connection that drops."""

    def __init__(self, first: bytes, error: Exception) -> None:
        self._first, self._error = first, error

    def __iter__(self) -> Iterator[bytes]:
        yield self._first
        raise self._error


def stream_response(
    chunks: Sequence[bytes], between: Callable[[int], None] | None = None
) -> httpx.Response:
    return httpx.Response(
        200, headers={"content-type": "text/event-stream"}, stream=ChunkStream(chunks, between)
    )


def one_event_per_chunk(events: Sequence[Event]) -> list[bytes]:
    return [encode([event]) for event in events]


def detail(status: int, detail: Any) -> httpx.Response:
    return httpx.Response(status, json={"detail": detail})


# --- the fake API -------------------------------------------------------------------------------


@dataclass
class Recorded:
    method: str
    path: str
    body: bytes
    headers: dict[str, str]

    @property
    def json(self) -> Any:
        return json.loads(self.body)

    @property
    def text(self) -> str:
        return self.body.decode("utf-8")


def ready_body(**changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "ready": True,
        "reasons": [],
        "mock": True,
        "features": ["cv_match", "job_profile"],
        "model": {"label": "mock", "digest": "mock"},
        "hw_profile": "default",
    }
    return {**body, **changes}


@dataclass
class FakeApi:
    """The API as the UI sees it. Queue what the next calls should answer."""

    ready: Handler | httpx.Response | dict[str, Any] = field(default_factory=ready_body)
    ready_status: int = 200
    occupation_uri: str | None = None
    occupation_label: str = "szakács"
    occupation_lang: str = "hu"
    messages: deque[Handler | httpx.Response | Sequence[Event]] = field(default_factory=deque)
    resumes: deque[Handler | httpx.Response | Sequence[Event]] = field(default_factory=deque)
    plans: deque[dict[str, Any] | None] = field(default_factory=deque)
    upload: Handler | None = None
    run_view: Handler | None = None
    requests: list[Recorded] = field(default_factory=list)
    uploaded: int = 0
    sleeps: list[float] = field(default_factory=list)
    between: Callable[[int], None] | None = None

    def client(self) -> ApiClient:
        return ApiClient(BASE, transport=httpx.MockTransport(self.handle), sleep=self.sleeps.append)

    def sent(self, method: str, suffix: str) -> list[Recorded]:
        return [r for r in self.requests if r.method == method and r.path.endswith(suffix)]

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append(Recorded(request.method, path, request.content, dict(request.headers)))
        routes: dict[tuple[str, str], Handler] = {
            ("GET", "/ready"): self._ready,
            ("POST", "/v1/sessions"): lambda r: httpx.Response(201, json={"session_id": SESSION}),
            ("GET", f"/v1/sessions/{SESSION}"): self._session,
            ("DELETE", f"/v1/sessions/{SESSION}"): lambda r: httpx.Response(204),
            ("POST", f"/v1/sessions/{SESSION}/cvs"): self._upload,
            ("POST", f"/v1/sessions/{SESSION}/messages"): lambda r: self._run(self.messages, r),
            ("POST", f"/v1/runs/{THREAD}/resume"): lambda r: self._run(self.resumes, r),
            ("GET", f"/v1/runs/{THREAD}"): self._run_view,
            ("GET", "/v1/esco/occupation"): self._occupation,
        }
        handler = routes.get((request.method, path))
        if handler is None:
            return detail(404, "Ismeretlen vagy lejárt munkamenet.")
        return handler(request)

    def _ready(self, request: httpx.Request) -> httpx.Response:
        if isinstance(self.ready, httpx.Response):
            return self.ready
        if callable(self.ready):
            return self.ready(request)
        return httpx.Response(self.ready_status, json=self.ready)

    def _session(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"session_id": SESSION, "occupation_uri": self.occupation_uri, "cvs": []}
        )

    def _upload(self, request: httpx.Request) -> httpx.Response:
        if self.upload is not None:
            return self.upload(request)
        self.uploaded += 1
        body = {
            "cv_id": f"cv-{self.uploaded}",
            "alias": f"Jelölt {chr(64 + self.uploaded)}",
            "pages": 1,
            "estimated_seconds": 120,
        }
        return httpx.Response(201, json=body)

    def _run(
        self, queue: deque[Handler | httpx.Response | Sequence[Event]], request: httpx.Request
    ) -> httpx.Response:
        item = queue.popleft() if queue else standard_run()
        if isinstance(item, httpx.Response):
            return item
        if callable(item):
            return item(request)
        return stream_response(one_event_per_chunk(item), self.between)

    def _run_view(self, request: httpx.Request) -> httpx.Response:
        if self.run_view is not None:
            return self.run_view(request)
        plan = self.plans.popleft() if self.plans else None
        return httpx.Response(200, json={"thread_id": THREAD, "plan": plan})

    def _occupation(self, request: httpx.Request) -> httpx.Response:
        uri = request.url.params.get("uri")
        body = {"uri": uri, "label": self.occupation_label, "display_lang": self.occupation_lang}
        return httpx.Response(200, json=body)


def plan_view(
    intent: str = "job_profile", subtasks: Sequence[str] = ("Keresés",)
) -> dict[str, Any]:
    return {
        "intent": intent,
        "job_title": None,
        "target_candidate": None,
        "constraints": None,
        "subtasks": list(subtasks),
        "source": "llm",
    }


# --- the page -----------------------------------------------------------------------------------


def open_app(api: FakeApi, *, run: bool = True) -> AppTest:
    """The page over `api`, run once."""
    app = AppTest.from_file(str(APP_FILE), default_timeout=20)
    app.session_state[CLIENT_KEY] = api.client()
    return app.run() if run else app


def live_tree() -> ElementTree:
    """The page as the browser has it right now, in the middle of a script run."""
    context = get_script_run_ctx()
    assert context is not None
    runner = context._enqueue.__self__  # type: ignore[attr-defined]
    return parse_tree_from_messages(list(runner.forward_msg_queue._queue))


def page_text(app: AppTest | ElementTree) -> str:
    """Everything the page shows as text, labels and options included, one string."""
    from google.protobuf.json_format import MessageToJson

    parts: list[str] = []

    def walk(node: Any) -> None:
        proto = getattr(node, "proto", None)
        if proto is not None and not isinstance(proto, str):
            parts.append(MessageToJson(proto))
        for child in getattr(node, "children", {}).values():
            walk(child)

    walk(app._tree if isinstance(app, AppTest) else app)
    return "\n".join(parts)


#: element types whose text is never read as Markdown by the browser
PLAIN_TYPES = frozenset({"text", "dataframe", "code", "json"})


def markdown_surfaces(app: AppTest) -> list[str]:
    """The JSON of every element that the browser may render as Markdown (all but `PLAIN_TYPES`).

    Labels, options, captions, help texts, alerts and expander titles are among them: Streamlit
    renders Markdown in all of those, which is where a foreign text must already be inert.
    """
    from google.protobuf.json_format import MessageToJson

    found: list[str] = []

    def walk(node: Any) -> None:
        proto = getattr(node, "proto", None)
        if proto is not None and not isinstance(proto, str) and node.type not in PLAIN_TYPES:
            found.append(MessageToJson(proto))
        for child in getattr(node, "children", {}).values():
            walk(child)

    walk(app._tree)
    return found


def sidebar_button(app: AppTest, start: str) -> Any:
    """The one sidebar button whose label starts with `start`."""
    (found,) = [b for b in app.sidebar.button if b.label.startswith(start)]
    return found


def memory(app: AppTest) -> UiData:
    """The memory of the page (`UiData`) after a run."""
    data = app.session_state[STATE_KEY]
    assert isinstance(data, UiData)
    return data
