"""A fake API for the tests of the load client (T-45): the endpoints it calls, scripted.

The fake answers a message by the first word of its text (`job_profile:3`, `ask:1`, ...) or by a
route table, records every call and tells how many messages were in flight at once.
"""

import asyncio
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from esco_hr_agent.api.schemas import ConfirmationsBody, MessageBody, ResumeBody

type Events = list[tuple[str, dict[str, Any]]]

ROW_URI = "http://data.europa.eu/esco/skill/pending-1"
OTHER_URI = "http://data.europa.eu/esco/skill/pending-2"
OCCUPATION = "http://data.europa.eu/esco/occupation/fake"
FIRST_OPTION = "http://data.europa.eu/esco/occupation/first"


def refused(model: type[BaseModel], body: Any) -> bool:
    """True if the real strict schema of the API would not take `body` (a 422)."""
    try:
        model.model_validate(body)
    except ValidationError:
        return True
    return False


class Ticker:
    """A clock that says 0, 1, 2, ... one number per reading."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        value = self.now
        self.now += 1.0
        return value


@dataclass
class Reply:
    events: Events = field(default_factory=list)
    status: int = 200
    delay_s: float = 0.0
    raw: str | None = None


def text_of(reply: Reply, thread: str) -> str:
    """The body of an event stream; every event names its thread, as the real ones do."""
    if reply.raw is not None:
        return reply.raw
    blocks = [
        f"event: {name}\ndata: {json.dumps({'thread_id': thread, **data})}\n\n"
        for name, data in reply.events
    ]
    return ": ping\n\n" + "".join(blocks)


def candidate(rows: Sequence[dict[str, Any]], cv_id: str = "cv-1") -> tuple[str, dict[str, Any]]:
    return "candidate", {"candidate": {"cv_id": cv_id, "rows": list(rows)}}


def row(uri: str, state: str = "pending", lines: Sequence[int] = (4,)) -> dict[str, Any]:
    return {"uri": uri, "state": state, "evidence_lines": list(lines)}


def ask_event(options: Sequence[str]) -> tuple[str, dict[str, Any]]:
    payload = {"type": "occupation_choice", "options": [{"uri": uri} for uri in options]}
    return "interrupt", {"type": "occupation_choice", "payload": payload}


def approval_event(draft_hash: str) -> tuple[str, dict[str, Any]]:
    payload = {"type": "approval", "draft": {"draft_hash": draft_hash, "body": "levél"}}
    return "interrupt", {"type": "approval", "payload": payload}


FINAL = ("final", {"status": "done"})
START_NODE = ("node_start", {"node": "plan", "parent": None})
RAG = ("rag", {"query": "q", "kind": "occupation", "verdict": "ok", "attempts": []})
NODE_END = ("node_end", {"node": "plan", "parent": None})


def llm_call(**changes: Any) -> dict[str, Any]:
    call: dict[str, Any] = {
        "prompt_tokens": 100,
        "output_tokens": 20,
        "queue_ms": 5,
        "repaired": False,
        "cache_hit": False,
        "server_errors": [],
        "prompt_eval_duration": 0,
        "eval_duration": 0,
    }
    return {**call, **changes}


STANDARD_TRACE: list[dict[str, Any]] = [
    {"node": "plan", "elapsed_ms": 30, "llm_calls": [llm_call()]},
    {"node": "search", "elapsed_ms": 70, "llm_calls": []},
]


class FakeApi:
    """The endpoints the client calls."""

    def __init__(self, routes: dict[str, str] | None = None) -> None:
        self.routes = routes or {}
        self.calls: list[tuple[str, str, Any]] = []
        self.sessions: list[str] = []
        self.in_flight = 0
        self.peak = 0
        self.run_view_statuses: list[int] = []
        self.run_trace: list[dict[str, Any]] = STANDARD_TRACE
        self.confirm_status = 200
        #: the draft hashes this fake offered; an approval of another one is refused, as the
        #: server refuses it
        self.issued_hashes: set[str] = set()
        self.cv_status = 201
        self.session_status = 201
        self.message_replies: dict[str, Reply] = {}
        self.resume_reply: Callable[[dict[str, Any]], Reply] = lambda _body: Reply([FINAL])
        self.on_message: Callable[[], None] = lambda: None
        self.threads = 0
        self.session_body: Any = {"session_id": "s", "occupation_uri": OCCUPATION, "cvs": []}
        self.run_view_body: Any = None
        self.ready: dict[str, Any] = {"ready": True, "mock": True, "reasons": []}

    def app(self) -> Starlette:
        return Starlette(
            routes=[
                Route("/ready", self.get_ready),
                Route("/v1/sessions", self.create, methods=["POST"]),
                Route("/v1/sessions/{sid}", self.read_session),
                Route("/v1/sessions/{sid}/cvs", self.upload, methods=["POST"]),
                Route("/v1/sessions/{sid}/messages", self.message, methods=["POST"]),
                Route("/v1/sessions/{sid}/confirmations", self.confirm, methods=["PUT"]),
                Route("/v1/runs/{thread}/resume", self.resume, methods=["POST"]),
                Route("/v1/runs/{thread}", self.run_view),
            ]
        )

    def client(self) -> httpx.AsyncClient:
        transport = httpx.ASGITransport(app=self.app())
        return httpx.AsyncClient(transport=transport, base_url="http://api")

    def paths(self) -> list[str]:
        return [f"{method} {path}" for method, path, _ in self.calls]

    async def get_ready(self, request: Request) -> Response:
        return JSONResponse(self.ready, status_code=200 if self.ready["ready"] else 503)

    async def create(self, request: Request) -> Response:
        self.calls.append(("POST", "/v1/sessions", None))
        session_id = f"s{len(self.sessions)}"
        self.sessions.append(session_id)
        if self.session_status != 201:
            return Response(status_code=self.session_status)
        return JSONResponse({"session_id": session_id}, status_code=201)

    async def read_session(self, request: Request) -> Response:
        self.calls.append(("GET", request.url.path, None))
        return JSONResponse(self.session_body)

    async def upload(self, request: Request) -> Response:
        body = (await request.body()).decode("utf-8")
        self.calls.append(("POST", request.url.path, (request.headers["content-type"], body)))
        if self.cv_status != 201:
            return Response(status_code=self.cv_status)
        return JSONResponse({"cv_id": "x", "alias": "A", "pages": 1}, status_code=201)

    async def message(self, request: Request) -> Response:
        body = await request.json()
        self.calls.append(("POST", request.url.path, body))
        if refused(MessageBody, body):
            return Response(status_code=422)
        self.threads += 1
        thread = f"t{self.threads}"
        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        try:
            self.on_message()
            await asyncio.sleep(0.01)
            reply = self.message_replies.get(body["message"]) or self.standard(body["message"])
            if reply.delay_s:
                await asyncio.sleep(reply.delay_s)
        finally:
            self.in_flight -= 1
        if reply.status != 200:
            return Response(status_code=reply.status)
        self.remember_drafts(reply)
        return Response(text_of(reply, thread), media_type="text/event-stream")

    def remember_drafts(self, reply: Reply) -> None:
        """The hashes of the drafts a reply offers, as the server keeps the one it offered."""
        for _name, data in reply.events:
            payload = data.get("payload") if isinstance(data, dict) else None
            if isinstance(data, dict) and data.get("type") == "approval" and payload:
                self.issued_hashes.add(str(payload["draft"]["draft_hash"]))

    def standard(self, message: str) -> Reply:
        route = self.routes.get(message) or message.partition(":")[0]
        if route == "ask":
            return Reply([START_NODE, ask_event([FIRST_OPTION, "other"])])
        if route == "interview_prep":
            return Reply([START_NODE, approval_event("hash-1")])
        if route == "cv_match":
            return Reply([START_NODE, RAG, candidate([row(ROW_URI)]), NODE_END, FINAL])
        if route == "cv_skills":
            return Reply([candidate([row(ROW_URI, "confirmed")]), FINAL])
        if route == "job_profile":
            return Reply([START_NODE, RAG, NODE_END, FINAL])
        return Reply([FINAL])

    async def resume(self, request: Request) -> Response:
        body = await request.json()
        self.calls.append(("POST", request.url.path, body))
        if refused(ResumeBody, body):
            return Response(status_code=422)
        approval = body.get("approval")
        if isinstance(approval, dict) and approval.get("draft_hash") not in self.issued_hashes:
            return Response(status_code=422)  # the server's `hash_mismatch` (STATUS Q146)
        reply = self.resume_reply(body)
        self.remember_drafts(reply)
        text = text_of(reply, request.path_params["thread"])
        return Response(text, media_type="text/event-stream")

    async def confirm(self, request: Request) -> Response:
        body = await request.json()
        self.calls.append(("PUT", request.url.path, body))
        if refused(ConfirmationsBody, body):
            return Response(status_code=422)
        if body["occupation_uri"] != self.session_body.get("occupation_uri"):
            return Response(status_code=422)  # not the occupation of the session (STATUS Q146)
        return Response(status_code=self.confirm_status)

    async def run_view(self, request: Request) -> Response:
        self.calls.append(("GET", request.url.path, None))
        status = self.run_view_statuses.pop(0) if self.run_view_statuses else 200
        if status != 200:
            return Response(status_code=status)
        if self.run_view_body is not None:
            return JSONResponse(self.run_view_body)
        return JSONResponse({"trace": self.run_trace, "state": "finished"})
