"""The SSE stream of a run (DESIGN 11.1; T-23): from the chunks of LangGraph to events and bytes.

The graph streams in two modes at once, `updates` and `tasks`, with `subgraphs=True`, in the typed
`v2` form: every part has a `type`, a namespace `ns` and `data`. The namespace is `()` for the main
graph and ends with the id of the calling task for a subgraph. `EventTranslator` turns a part into
events from named fields:

* `tasks`, the start of a task: `node_start`. The `input` of a task is the whole state and the
  `result` too: they are never read, only the name and the id of the task.
* `updates`, one node's update: `rag` for every new search trace, `candidate` for every new
  candidate (main graph only), then `node_end` from the `trace` of the update; the update itself
  is never dumped. `{"__interrupt__": (Interrupt, ...)}` is the question: `interrupt`.

`RunStream` is the response. It only reads the queue of the run, answers silence with a `: ping`
line (a model call may take minutes) and, however the response ends, asks the run to stop if it
has not ended yet: it never owns the run.
"""

import asyncio
from collections.abc import AsyncIterator, Mapping
from typing import Any, Final

from langgraph.types import Interrupt, StreamPart, TasksStreamPart, UpdatesStreamPart
from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from esco_hr_agent.api.deps import ActiveRun
from esco_hr_agent.api.schemas import (
    CandidateEvent,
    CandidateView,
    InterruptEvent,
    LlmCallView,
    NodeEnd,
    NodeStart,
    RagCore,
    RagEvent,
    StreamEvent,
)
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.trace import TraceEvent

PING: Final = ": ping\n\n"
INTERRUPT_KEY: Final = "__interrupt__"


def encode(event: StreamEvent) -> str:
    """The event as the lines of the SSE format; the JSON has no raw line break."""
    return f"event: {event.name}\ndata: {event.model_dump_json()}\n\n"


class EventTranslator:
    """Turns the chunks of one run into events; remembers the names of the tasks it saw."""

    def __init__(self, thread_id: str, catalogue: Catalogue) -> None:
        self._thread_id = thread_id
        self._catalogue = catalogue
        self._names: dict[str, str] = {}

    def feed(self, part: StreamPart[Any, Any]) -> list[StreamEvent]:
        """The events of one part of the stream, in order."""
        if part["type"] == "tasks":
            return self._task(part)
        if part["type"] == "updates":
            return self._updates(part)
        return []

    def _task(self, part: TasksStreamPart) -> list[StreamEvent]:
        data = part["data"]
        if "input" not in data:  # the end of a task: `updates` tells the rest
            return []
        self._names[data["id"]] = data["name"]
        node = NodeStart(
            thread_id=self._thread_id, node=data["name"], parent=self._parent(part["ns"])
        )
        return [node]

    def _updates(self, part: UpdatesStreamPart) -> list[StreamEvent]:
        events: list[StreamEvent] = []
        for node, update in part["data"].items():
            if node == INTERRUPT_KEY:
                events.extend(self._interrupts(update))
            elif isinstance(update, Mapping):
                events.extend(self._node_update(part["ns"], node, update))
        return events

    def _interrupts(self, interrupts: tuple[Interrupt, ...]) -> list[StreamEvent]:
        events: list[StreamEvent] = []
        for interrupt in interrupts:
            value = interrupt.value
            if not isinstance(value, Mapping) or not isinstance(value.get("type"), str):
                raise TypeError("an interrupt must carry a mapping with a type")
            events.append(
                InterruptEvent(thread_id=self._thread_id, type=value["type"], payload=dict(value))
            )
        return events

    def _node_update(
        self, namespace: tuple[str, ...], node: str, update: Mapping[str, Any]
    ) -> list[StreamEvent]:
        events: list[StreamEvent] = []
        if not namespace:
            events.extend(self._searches(update))
            events.extend(self._candidates(update))
        events.append(self._node_end(namespace, node, update))
        return events

    def _searches(self, update: Mapping[str, Any]) -> list[StreamEvent]:
        """The searches of one node update. An update of one candidate is the assessment of that
        CV, so its searches are the ones of its phrases and carry its alias (T-58)."""
        candidates = update.get("candidates", ())
        alias = candidates[0].alias if len(candidates) == 1 else None
        return [
            RagEvent(thread_id=self._thread_id, alias=alias, **RagCore.fields_of(trace))
            for trace in update.get("rag_traces", ())
        ]

    def _candidates(self, update: Mapping[str, Any]) -> list[StreamEvent]:
        return [
            CandidateEvent(
                thread_id=self._thread_id, candidate=CandidateView.of(candidate, self._catalogue)
            )
            for candidate in update.get("candidates", ())
        ]

    def _node_end(
        self, namespace: tuple[str, ...], node: str, update: Mapping[str, Any]
    ) -> NodeEnd:
        event = _own_trace(node, update)
        calls = [LlmCallView.of(call) for call in event.llm_calls] if event is not None else []
        made = [call for call in calls if not call.cache_hit]  # a cached answer cost nothing now
        return NodeEnd(
            thread_id=self._thread_id,
            node=node,
            parent=self._parent(namespace),
            elapsed_ms=event.elapsed_ms if event is not None else None,
            llm_calls=calls,
            prompt_tokens=sum(call.prompt_tokens for call in made),
            output_tokens=sum(call.output_tokens for call in made),
            retries=sum(call.repaired + len(call.server_errors) for call in made),
        )

    def _parent(self, namespace: tuple[str, ...]) -> str | None:
        """The node whose subgraph the namespace is: its last part ends with the id of the task."""
        if not namespace:
            return None
        task_id = namespace[-1].rpartition(":")[2]
        return self._names.get(task_id, namespace[-1].partition(":")[0])


def _own_trace(node: str, update: Mapping[str, Any]) -> TraceEvent | None:
    """The trace event the node wrote itself, if the update has one."""
    return next((event for event in update.get("trace", ()) if event.node == node), None)


class RunStream(StreamingResponse):
    """The response of a run: the events of its queue as `text/event-stream`."""

    def __init__(self, run: ActiveRun, ping_s: float) -> None:
        super().__init__(
            _chunks(run, ping_s),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
        self._run = run

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            # A client that left (any way the server tells us) must not keep a model call busy.
            self._run.cancel()


async def _chunks(run: ActiveRun, ping_s: float) -> AsyncIterator[str]:
    while True:
        try:
            event = await asyncio.wait_for(run.events.get(), ping_s)
        except TimeoutError:
            yield PING
            continue
        if event is None:
            return
        yield encode(event)
