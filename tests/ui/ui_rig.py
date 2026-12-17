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
from esco_hr_agent.ui.state import (
    CLIENT_KEY,
    STATE_KEY,
    CvEntry,
    Occupation,
    TableState,
    UiData,
)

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
    alias: str | None = None,
) -> Event:
    tried = attempts if attempts is not None else [[hit(COOK_URI, "szakács", 0.912)]]
    return "rag", {
        "thread_id": THREAD,
        "query": query,
        "kind": kind,
        "verdict": verdict,
        "alias": alias,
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
    essential_skills: list[dict[str, Any]] = field(default_factory=list)
    messages: deque[Handler | httpx.Response | Sequence[Event]] = field(default_factory=deque)
    resumes: deque[Handler | httpx.Response | Sequence[Event]] = field(default_factory=deque)
    plans: deque[dict[str, Any] | None] = field(default_factory=deque)
    upload: Handler | None = None
    run_view: Handler | None = None
    saves: deque[Handler | httpx.Response | dict[str, Any]] = field(default_factory=deque)
    masked: dict[str, dict[str, Any]] = field(default_factory=dict)
    interviewers: list[str] | None = None
    # an empty outbox, as on a new server; `None` makes the list fail (the page reads it at open)
    outbox: Handler | httpx.Response | list[dict[str, Any]] | None = field(default_factory=list)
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
            ("GET", "/v1/interviewers"): self._interviewers,
            ("GET", "/v1/outbox"): self._outbox,
        }
        handler = routes.get((request.method, path))
        if handler is None and path.startswith(f"/v1/sessions/{SESSION}/"):
            handler = self._session_part(request.method, path)
        if handler is None:
            return detail(404, "Ismeretlen vagy lejárt munkamenet.")
        return handler(request)

    def _session_part(self, method: str, path: str) -> Handler | None:
        """The confirmations and the masked CVs of the session (T-27)."""
        if (method, path) == ("PUT", f"/v1/sessions/{SESSION}/confirmations"):
            return self._save
        if method == "GET" and path.endswith("/masked"):
            cv_id = path.removesuffix("/masked").rsplit("/", 1)[-1]
            return lambda request: self._masked_cv(cv_id)
        return None

    def _save(self, request: httpx.Request) -> httpx.Response:
        assert self.saves, "a save nobody expected"
        item = self.saves.popleft()
        if isinstance(item, httpx.Response):
            return item
        if callable(item):
            return item(request)
        return httpx.Response(200, json=item)

    def _masked_cv(self, cv_id: str) -> httpx.Response:
        body = self.masked.get(cv_id)
        if body is None:
            return detail(404, "Ismeretlen vagy lejárt munkamenet.")
        return httpx.Response(200, json=body)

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
        body = {
            "uri": uri,
            "label": self.occupation_label,
            "display_lang": self.occupation_lang,
            "essential_skills": self.essential_skills,
        }
        return httpx.Response(200, json=body)

    def _interviewers(self, request: httpx.Request) -> httpx.Response:
        if self.interviewers is None:
            return detail(503, "A szolgáltatás még nem kész.")
        return httpx.Response(200, json={"interviewers": self.interviewers})

    def _outbox(self, request: httpx.Request) -> httpx.Response:
        if self.outbox is None:
            return detail(503, "A kimenő levelek listája most nem olvasható.")
        if isinstance(self.outbox, httpx.Response):
            return self.outbox
        if callable(self.outbox):
            return self.outbox(request)
        return httpx.Response(200, json={"entries": self.outbox})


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


# --- the confirmation table (T-27) --------------------------------------------------------------

SKILL_URI = "http://data.europa.eu/esco/skill/"


def skill_row(
    number: int,
    label: str | None = None,
    *,
    state: str = "pending",
    required: bool = True,
    lines: Sequence[int] = (),
    lang: str = "hu",
) -> dict[str, Any]:
    """A row as `RowView` sends it. `question` follows the API: only a required row that was not
    found has one."""
    name = label or f"készség {number}"
    asked = required and state == "not_found"
    return {
        "uri": f"{SKILL_URI}s-{number}",
        "label": name,
        "lang": lang,
        "required": required,
        "state": state,
        "origin": "user" if state == "confirmed" else None,
        "evidence_lines": list(lines),
        "question": f"Mondana rá példát: {name}?" if asked else None,
    }


def skill_uri(number: int) -> str:
    return f"{SKILL_URI}s-{number}"


def candidate_view(
    cv_id: str,
    alias: str,
    rows: Sequence[dict[str, Any]],
    *,
    status: str = "ok",
    unread: Sequence[int] = (),
    coverage: float | None = None,
) -> dict[str, Any]:
    """A candidate as `CandidateView` sends it. The gap lists follow the rows; the coverage is the
    one the test names (the API's number is not computed here, and is `None` while it waits)."""

    def uris(required: bool, state: str) -> list[str]:
        return [r["uri"] for r in rows if r["required"] is required and r["state"] == state]

    gap = {
        "essential_matched": uris(True, "confirmed"),
        "essential_pending": uris(True, "pending"),
        "essential_not_found": uris(True, "not_found"),
        "optional_matched": uris(False, "confirmed"),
        "optional_pending": uris(False, "pending"),
        "optional_not_found": uris(False, "not_found"),
        "unknown_skills": [],
        "essential_coverage": coverage,
    }
    return {
        "cv_id": cv_id,
        "alias": alias,
        "status": status,
        "unread_lines": list(unread),
        "drops": {},
        "rows": list(rows),
        "gap": None if status not in ("ok", "partial") else gap,
    }


def masked_body(
    cv_id: str, lines: Sequence[str], *, injection: Sequence[int] = ()
) -> dict[str, Any]:
    """The masked CV as `MaskedCvView` sends it; the lines are numbered from 1."""
    return {
        "cv_id": cv_id,
        "alias": "x",
        "lines": [{"number": n, "text": t} for n, t in enumerate(lines, start=1)],
        "injection_lines": list(injection),
        "header_lines": [],
    }


def confirmations_answer(
    candidates: Sequence[dict[str, Any]],
    *,
    comparison: Sequence[dict[str, Any]] | None = None,
    warnings: Sequence[tuple[str, str]] = (),
) -> dict[str, Any]:
    return {
        "occupation_uri": COOK_URI,
        "candidates": list(candidates),
        "comparison": None if comparison is None else list(comparison),
        "warnings": [
            {"cv_id": cv, "skill_uri": skill, "warning": "injection_suspect"}
            for cv, skill in warnings
        ],
    }


def open_table(
    api: FakeApi,
    candidates: Sequence[dict[str, Any]],
    *,
    comparison: Sequence[dict[str, Any]] | None = None,
    cv_lines: int = 10,
    serve_cvs: bool = True,
) -> AppTest:
    """The page with the table of a finished `cv_match` run already in the memory, as if the run
    had just ended. The masked CVs are served as `cv_lines` plain lines each, unless the test
    put its own into `api.masked`."""
    api.occupation_uri = COOK_URI
    for found in candidates if serve_cvs else ():
        cv_id = found["cv_id"]
        api.masked.setdefault(
            cv_id, masked_body(cv_id, [f"sor {n}" for n in range(1, cv_lines + 1)])
        )
    app = open_app(api, run=False)
    app.session_state[STATE_KEY] = UiData(
        session_id=SESSION,
        cvs=[CvEntry(found["cv_id"], found["alias"], 0) for found in candidates],
        occupation=Occupation(COOK_URI, "szakács", "hu"),
        table=TableState.of(
            COOK_URI, candidates, None if comparison is None else list(comparison), []
        ),
    )
    return app.run()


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


def markdown_surfaces(app: AppTest, plain_types: frozenset[str] = PLAIN_TYPES) -> list[str]:
    """The JSON of every element that the browser may render as Markdown (all but `plain_types`).

    Labels, options, captions, help texts, alerts and expander titles are among them: Streamlit
    renders Markdown in all of those, which is where a foreign text must already be inert.
    """
    from google.protobuf.json_format import MessageToJson

    found: list[str] = []

    def walk(node: Any) -> None:
        proto = getattr(node, "proto", None)
        if proto is not None and not isinstance(proto, str) and node.type not in plain_types:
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


# --- the interview (T-36) -----------------------------------------------------------------------

LETTER_TIME = "Időpont: 2026. december 22., kedd 10:00–11:00"
LETTER = (
    "Tisztelt Jelentkező!\n\n"
    "Szeretnénk Önt interjúra meghívni a következő munkakörrel kapcsolatban: szakács.\n\n"
    f"{LETTER_TIME}\n"
    "Interjúztató: Kiss Anna\n"
    "A helyszínről külön egyeztetünk.\n\n"
    "Kérjük, jelezzen vissza, hogy az időpont megfelel-e Önnek.\n\n"
    "Üdvözlettel: a HR-csapat"
)
DRAFT_HASH = "5b2f0c9d" * 8
DAY_CONFIRMATION = "Így értettem: jövő hét kedd, 2026. december 22."
ALL_FEATURES = ["cv_match", "cv_skills", "interview_prep", "job_profile"]


def slot_view(day: int = 22, hour: int = 10, who: Sequence[str] = ("Kiss Anna",)) -> dict[str, Any]:
    return {
        "start": f"2026-12-{day:02d}T{hour:02d}:00:00+01:00",
        "end": f"2026-12-{day:02d}T{hour + 1:02d}:00:00+01:00",
        "participants": list(who),
    }


def question_view(number: int, source: str = "llm") -> dict[str, Any]:
    return {
        "skill_uri": f"{SKILL_URI}s-{number}",
        "skill_label": f"készség {number}",
        "question": f"Mesélj a(z) {number}. készségről?",
        "source": source,
    }


def approval_payload(**changes: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "type": "approval",
        "alias": "Jelölt A",
        "draft": {
            "subject": "Meghívó interjúra: szakács",
            "body": LETTER,
            "draft_hash": DRAFT_HASH,
            "recipient_placeholder": "[EMAIL_1]",
            "slot": slot_view(22, 10),
        },
        "has_recipient": True,
        "questions": [question_view(1), question_view(2, "template")],
        "pending_count": 2,
        "day_confirmation": DAY_CONFIRMATION,
        "slots": [slot_view(22, 10), slot_view(22, 14), slot_view(23, 9)],
    }
    return {**payload, **changes}


def approval_event(**changes: Any) -> Event:
    payload = approval_payload(**changes)
    return "interrupt", {"thread_id": THREAD, "type": "approval", "payload": payload}


def interview_view(**changes: Any) -> dict[str, Any]:
    view: dict[str, Any] = {
        "alias": "Jelölt A",
        "questions": [question_view(1), question_view(2, "template")],
        "pending_count": 0,
        "day_confirmation": None,
        "slots": [slot_view()],
        "sent_at": None,
    }
    return {**view, **changes}


def final_with_interview(interview: dict[str, Any] | None, text: str = "Kész.") -> Event:
    name, data = final_event(text)
    return name, {**data, "interview": interview}


def outbox_entry(number: int = 1, subject: str = "Meghívó interjúra: szakács") -> dict[str, Any]:
    return {
        "outbox_id": f"out-{number}",
        "sent_at": "2026-12-15T10:00:00+01:00",
        "subject": subject,
        "slot_start": "2026-12-22T10:00:00+01:00",
        "slot_end": "2026-12-22T11:00:00+01:00",
        "recipient_placeholder": "[EMAIL_1]",
    }


def essential(number: int, label: str) -> dict[str, Any]:
    return {"uri": skill_uri(number), "label": label, "lang": "hu"}
