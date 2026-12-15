"""The load client: it calls the API over HTTP as the UI does and steps on by a fixed rule.

Every request gets its own session (a session takes one run at a time). The steps a person would
take are taken at once, by these rules, and the time of a person is not in the measurement:

* the question of the occupation is answered with the first option (STATUS Q42);
* the approval of an interview draft is the client's (`approve:client` in `auto_steps`), with the
  `draft_hash` of the draft that was offered; the server checks it as it checks a person's;
* the confirmation of a `cv_match` is one batch that says "has" for every pending row (or
  "has_not" for a row without an evidence line). The batch has no meaning, only its time is
  measured, as the second stage of the request.

An error of one request (5xx, 422, a timeout, a cut stream) is a record with an `error`, never an
exception out of `run_load`: the other requests go on (T-45 AC-9). Nothing here is deterministic
about the server: the server's guarantees (the hash check, the approval) are not bypassed.
"""

import asyncio
import json
import time
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

import httpx

from esco_hr_agent.loadtest.metrics import Stage, StageRecord, Status, TraceSummary
from esco_hr_agent.loadtest.mix import PlannedRequest

MAX_SEGMENTS: Final = 6
TRACE_RETRIES: Final = 3
TRACE_RETRY_S: Final = 0.5
_FIRST_CONTENT: Final = frozenset({"rag", "candidate"})
_CLARIFY_FIRST: Final = "clarify:first_option"
_APPROVE: Final = "approve:client"
_CONFIRM_ALL: Final = "confirm:batch"
_RESUME: Final = "/v1/runs/{thread}/resume"

Clock = Callable[[], float]
Sleep = Callable[[float], Awaitable[None]]
Sink = Callable[[StageRecord], None]
Guard = Callable[[], bool]


class _RequestError(Exception):
    """A request that cannot go on: `kind` is a short code, `status` the HTTP status if any."""

    def __init__(self, kind: str, status: int | None = None) -> None:
        super().__init__(kind)
        self.kind = kind
        self.status = status


@dataclass(frozen=True)
class SseEvent:
    name: str
    data: dict[str, Any]
    at: float


@dataclass
class Stopwatch:
    """The measured time of one stage: the sum of its segments, nothing between them.

    The user's thinking and reading time falls between two segments, so it is never added.
    """

    clock: Clock
    elapsed_s: float = 0.0
    first_content_s: float | None = None
    segments: int = 0
    opened_at: float = 0.0

    def open(self) -> None:
        self.opened_at = self.clock()
        self.segments += 1

    def note(self, event: SseEvent) -> None:
        if self.first_content_s is None and event.name in _FIRST_CONTENT:
            self.first_content_s = self.elapsed_s + (event.at - self.opened_at)

    def close(self) -> None:
        self.elapsed_s += self.clock() - self.opened_at


class LoadClient:
    """Runs the requests of the mix against one API; `clock` is monotonic, `wall` the epoch.

    The default clock is `time.perf_counter`: on Windows with Python 3.12 `time.monotonic` ticks
    in 15.6 ms steps (GetTickCount64), too coarse for the ms latencies of the mock run (STATUS
    Q146).
    """

    def __init__(
        self,
        http: httpx.AsyncClient,
        cv_texts: Mapping[str, str],
        *,
        timeout_s: float,
        clock: Clock = time.perf_counter,
        wall: Clock = time.time,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._http = http
        self._cv_texts = cv_texts
        self._timeout_s = timeout_s
        self._clock = clock
        self._wall = wall
        self._sleep = sleep

    async def run_request(self, planned: PlannedRequest) -> list[StageRecord]:
        """The stage records of one request: one, or two for a `cv_match` that ran through."""
        started_at = self._wall()
        watch = Stopwatch(self._clock)
        steps: list[str] = []
        events: list[SseEvent] = []
        thread_ids: list[str] = []
        failure: _RequestError | None = None
        try:
            session_id = await self._prepare(planned)
            await self._drive(session_id, planned, watch, steps, events, thread_ids)
        except _RequestError as error:
            failure = error
            session_id = ""
        except (KeyError, TypeError, ValueError) as error:
            failure = _RequestError(f"bad_response:{type(error).__name__}")
            session_id = ""
        trace = await self._trace(thread_ids[-1]) if thread_ids else None
        first = None if watch.first_content_s is None else watch.first_content_s * 1000
        records = [
            _record(planned, "run", started_at, watch, first, failure, steps, trace),
        ]
        if failure is None and planned.route == "cv_match":
            records.append(await self._confirm(planned, session_id, events))
        return records

    # --- the steps -----------------------------------------------------------------------------

    async def _prepare(self, planned: PlannedRequest) -> str:
        """A session with the CVs of the request; this is the user's work, not measured."""
        created = await self._call("POST", "/v1/sessions")
        session_id = str(created.json()["session_id"])
        for cv_id in planned.cv_ids:
            text = self._cv_texts[cv_id]
            await self._call(
                "POST",
                f"/v1/sessions/{session_id}/cvs",
                content=text.encode("utf-8"),
                headers={"content-type": "text/plain"},
            )
        return session_id

    async def _drive(
        self,
        session_id: str,
        planned: PlannedRequest,
        watch: Stopwatch,
        steps: list[str],
        events: list[SseEvent],
        thread_ids: list[str],
    ) -> None:
        """The message and the answers to its questions, until the run ends."""
        path = f"/v1/sessions/{session_id}/messages"
        body: dict[str, Any] = {"message": planned.message}
        for _ in range(MAX_SEGMENTS):
            segment = await self._segment(path, body, watch)
            events.extend(segment)
            thread_ids.extend({e.data["thread_id"] for e in segment if "thread_id" in e.data})
            last = segment[-1] if segment else None
            if last is None:
                raise _RequestError("empty_stream")
            if last.name == "final":
                return
            if last.name == "error":
                raise _RequestError(f"run_error:{last.data.get('code', '?')}")
            if last.name != "interrupt":
                raise _RequestError("stream_cut")
            path, body = _answer(last, planned, steps)
        raise _RequestError("too_many_questions")

    async def _segment(
        self, path: str, body: Mapping[str, Any], watch: Stopwatch
    ) -> list[SseEvent]:
        """One streamed POST read to its end, within the time limit; it is part of the stage."""
        watch.open()
        try:
            async with asyncio.timeout(self._timeout_s):
                async with self._http.stream("POST", path, json=body) as response:
                    if response.status_code != 200:
                        await response.aread()
                        raise _RequestError(f"http_{response.status_code}", response.status_code)
                    found: list[SseEvent] = []
                    async for event in self._events(response):
                        watch.note(event)
                        found.append(event)
                    return found
        except TimeoutError:
            raise _RequestError("timeout") from None
        except httpx.HTTPError as error:
            raise _RequestError(f"transport:{type(error).__name__}") from None
        finally:
            watch.close()

    async def _events(self, response: httpx.Response) -> AsyncIterator[SseEvent]:
        name = ""
        data: list[str] = []
        async for line in response.aiter_lines():
            if line.startswith(":"):
                continue
            if line:
                field_name, _, value = line.partition(":")
                if field_name == "event":
                    name = value.strip()
                elif field_name == "data":
                    data.append(value.strip())
            elif name and data:
                yield SseEvent(name, json.loads("".join(data)), self._clock())
                name, data = "", []

    async def _confirm(
        self, planned: PlannedRequest, session_id: str, events: Sequence[SseEvent]
    ) -> StageRecord:
        """The second stage of a `cv_match`: one batch of confirmations, timed alone."""
        started_at = self._wall()
        watch = Stopwatch(self._clock)
        failure: _RequestError | None = None
        items = _batch(events)
        if not items:
            return _record(
                planned, "confirm", started_at, watch, None, None, [], None, skipped=True
            )
        watch.open()
        try:
            session = await self._call("GET", f"/v1/sessions/{session_id}")
            occupation = session.json()["occupation_uri"]
            if not isinstance(occupation, str):
                # no chosen occupation: the server would refuse the batch, the client asks nothing
                raise _RequestError("no_occupation")
            body = {"occupation_uri": occupation, "items": items}
            await self._call("PUT", f"/v1/sessions/{session_id}/confirmations", json=body)
        except _RequestError as error:
            failure = error
        except (KeyError, TypeError, ValueError) as error:
            failure = _RequestError(f"bad_response:{type(error).__name__}")
        watch.close()
        return _record(planned, "confirm", started_at, watch, None, failure, [_CONFIRM_ALL], None)

    async def _trace(self, thread_id: str) -> TraceSummary | None:
        """The trace of the run; a 503 means the service is busy, so it is asked again."""
        retries = 0
        while True:
            try:
                view = await self._call("GET", f"/v1/runs/{thread_id}")
            except _RequestError as error:
                if error.status != 503 or retries >= TRACE_RETRIES:
                    return None
                retries += 1
                await self._sleep(TRACE_RETRY_S)
            else:
                try:
                    return trace_summary(view.json(), retries)
                except (KeyError, TypeError, ValueError):
                    return None

    async def _call(self, method: str, path: str, **options: Any) -> httpx.Response:
        """A short request that must answer 2xx; the time limit and the transport errors count."""
        try:
            async with asyncio.timeout(self._timeout_s):
                response = await self._http.request(method, path, **options)
        except TimeoutError:
            raise _RequestError("timeout") from None
        except httpx.HTTPError as error:
            raise _RequestError(f"transport:{type(error).__name__}") from None
        if not response.is_success:
            raise _RequestError(f"http_{response.status_code}", response.status_code)
        return response


def _answer(
    interrupt: SseEvent, planned: PlannedRequest, steps: list[str]
) -> tuple[str, dict[str, Any]]:
    """The path and the body of the answer to a question of the run, by the fixed rules."""
    thread = str(interrupt.data["thread_id"])
    payload = interrupt.data.get("payload", {})
    path = _RESUME.format(thread=thread)
    kind = interrupt.data.get("type")
    if kind == "occupation_choice":
        options = payload.get("options") or []
        if not options:
            raise _RequestError("no_option_to_choose")
        steps.append(_CLARIFY_FIRST)
        return path, {"clarify": {"choice": options[0]["uri"]}}
    if kind == "approval" and planned.auto_approve:
        steps.append(_APPROVE)
        draft_hash = payload["draft"]["draft_hash"]
        return path, {"approval": {"decision": "approve", "draft_hash": draft_hash}}
    raise _RequestError(f"unexpected_question:{kind}")


def _batch(events: Sequence[SseEvent]) -> list[dict[str, Any]]:
    """One decision for every pending row of the candidates the run sent, each skill once."""
    items: dict[tuple[str, str], dict[str, Any]] = {}
    for event in events:
        if event.name != "candidate":
            continue
        candidate = event.data["candidate"]
        for row in candidate["rows"]:
            if row["state"] != "pending":
                continue
            line = row["evidence_lines"][0] if row["evidence_lines"] else None
            decision = "has" if line is not None else "has_not"
            key = (candidate["cv_id"], row["uri"])
            items[key] = {
                "cv_id": key[0],
                "skill_uri": key[1],
                "decision": decision,
                "line": line,
            }
    return list(items.values())


def trace_summary(view: Mapping[str, Any], client_retries: int = 0) -> TraceSummary:
    """The numbers of one run from its `RunView`; the calls of the cache are not counted."""
    node_ms: Counter[str] = Counter()
    calls: list[Mapping[str, Any]] = []
    for event in view["trace"]:
        node_ms[event["node"]] += int(event["elapsed_ms"])
        calls.extend(event["llm_calls"])
    made = [call for call in calls if not call["cache_hit"]]
    return TraceSummary(
        node_ms=dict(node_ms),
        llm_calls=len(made),
        cache_hits=len(calls) - len(made),
        prompt_tokens=sum(call["prompt_tokens"] for call in made),
        output_tokens=sum(call["output_tokens"] for call in made),
        queue_ms=sum(call["queue_ms"] for call in made),
        server_errors=sum(len(call["server_errors"]) for call in made),
        repairs=sum(1 for call in made if call["repaired"]),
        prefill_ns=sum(call["prompt_eval_duration"] for call in made),
        decode_ns=sum(call["eval_duration"] for call in made),
        client_retries=client_retries,
    )


def _record(
    planned: PlannedRequest,
    stage: Stage,
    started_at: float,
    watch: Stopwatch,
    first_content_ms: float | None,
    failure: _RequestError | None,
    steps: Sequence[str],
    trace: TraceSummary | None,
    *,
    skipped: bool = False,
) -> StageRecord:
    status: Status = "skipped" if skipped else "error" if failure is not None else "ok"
    return StageRecord(
        index=planned.index,
        route=planned.route,
        stage=stage,
        status=status,
        started_at=started_at,
        elapsed_ms=watch.elapsed_s * 1000,
        first_content_ms=first_content_ms,
        http_status=None if failure is None else failure.status,
        error=None if failure is None else failure.kind,
        segments=watch.segments,
        auto_steps=tuple(steps),
        trace=trace,
    )


@dataclass(frozen=True)
class RunResult:
    records: tuple[StageRecord, ...]
    wall_s: float
    stopped_reason: str | None


async def run_load(
    client: LoadClient,
    requests: Sequence[PlannedRequest],
    *,
    concurrency: int,
    sink: Sink,
    guard: Guard | None = None,
    stop_reason: str = "",
    clock: Clock = time.perf_counter,
) -> RunResult:
    """Run the requests with `concurrency` workers; `guard` is asked before each one starts."""
    if concurrency < 1:
        raise ValueError("the concurrency must be at least 1")
    pending = iter(requests)
    records: list[StageRecord] = []
    stopped: list[str] = []

    async def worker() -> None:
        while not stopped:
            planned = next(pending, None)
            if planned is None:
                return
            if guard is not None and not guard():
                stopped.append(stop_reason)
                return
            for record in await client.run_request(planned):
                records.append(record)
                sink(record)

    started = clock()
    await asyncio.gather(*(worker() for _ in range(concurrency)))
    return RunResult(tuple(records), clock() - started, stopped[0] if stopped else None)
