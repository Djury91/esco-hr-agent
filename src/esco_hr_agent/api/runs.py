"""Starting, driving and reading a run (DESIGN 4.3, 4.4, 11.1; T-23).

A run is one task that the server owns, registered in `Runtime.runs` by its `thread_id`. The task
streams the graph and puts the events into the queue of the run; the response only reads that
queue (`sse.RunStream`). Whatever ends the task, the queue ends with one of `final`, `interrupt` or
`error`, so a client never waits for an end that does not come.

A run can be resumed only while it has an unanswered interrupt (`open_question`); the value is
checked against the options of the question before anything is written, so a refused value never
reaches the checkpoint (DESIGN 4.3). Only fixed texts and named fields leave this module: the
checkpoint holds the `repr` of an exception, and none of it is read.
"""

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.errors import GraphRecursionError
from langgraph.types import Command, StateSnapshot

from esco_hr_agent.api.cv_store import CvStore, UnknownSession
from esco_hr_agent.api.deps import ActiveRun, Runtime
from esco_hr_agent.api.schemas import (
    AnswerView,
    ErrorView,
    FinalEvent,
    InterruptEvent,
    InterruptView,
    InterviewView,
    ModelView,
    PlanView,
    RagTraceView,
    RunError,
    RunState,
    RunView,
    StreamEvent,
    TraceView,
)
from esco_hr_agent.api.sse import EventTranslator, RunStream
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.graph.build import MainGraph, build_graph
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.graph.state import AgentState

RUN_STOPPED = "A futás leállt."
RUN_FAILED = "A futás hibával leállt. Kérlek próbáld újra később."
RECURSION_LIMIT = "A futás túl sok lépést tett, ezért leállt."
NO_ANSWER = "A futás nem adott választ."
GraphInput = AgentState | Command[Any]
_log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Question:
    """The open question of a paused run: its type and the payload the node offered."""

    type: str
    payload: dict[str, Any]


def main_graph(runtime: Runtime, deps: Deps) -> MainGraph:
    """The compiled graph for `deps`; it is built once and kept while `deps` stays the same."""
    cached = runtime.graph
    if cached is not None and cached[0] is deps:
        return cached[1]
    graph = build_graph(deps, runtime.checkpointer)
    runtime.graph = (deps, graph)
    return graph


def run_config(runtime: Runtime, thread_id: str) -> RunnableConfig:
    """The config of a run: its thread and the limit of the supersteps (the loop guard)."""
    return RunnableConfig(
        configurable={"thread_id": thread_id},
        recursion_limit=runtime.settings.recursion_limit,
    )


def open_question(snapshot: StateSnapshot) -> Question | None:
    """The unanswered interrupt of the thread, if it has one.

    The `next` of a snapshot is not enough: a run that stopped with an error has one too. The
    interrupts of the tasks are the question. A task that failed after a refused answer still
    shows its interrupt, and the thread is still waiting for a good answer.
    """
    for task in snapshot.tasks:
        for interrupt in task.interrupts:
            value = interrupt.value
            if isinstance(value, Mapping) and isinstance(value.get("type"), str):
                return Question(value["type"], dict(value))
    return None


def run_state(running: bool, snapshot: StateSnapshot) -> RunState:
    """Where the run is: a task of this server, an open question, a finished answer or neither."""
    if running:
        return "running"
    if open_question(snapshot) is not None:
        return "paused"
    if not snapshot.next and "answer" in snapshot.values:
        return "finished"
    return "failed"


async def read_run(runtime: Runtime, deps: Deps, thread_id: str) -> RunView:
    """The state of the run and its whole trace, from named fields of the checkpoint only."""
    graph = main_graph(runtime, deps)
    snapshot = await graph.aget_state(run_config(runtime, thread_id))
    values = snapshot.values
    plan = values.get("plan")
    question = open_question(snapshot)
    return RunView(
        thread_id=thread_id,
        state=run_state(runtime.runs.is_active(thread_id), snapshot),
        status=values.get("status"),
        plan=PlanView.of(plan) if plan is not None else None,
        trace=[TraceView.of(event) for event in values.get("trace", ())],
        rag_traces=[RagTraceView.of(trace) for trace in values.get("rag_traces", ())],
        errors=[ErrorView.of(error) for error in values.get("errors", ())],
        model=ModelView(label=runtime.model, digest=runtime.llm.digest),
        interrupt=InterruptView(type=question.type, payload=question.payload) if question else None,
    )


def start_run(
    runtime: Runtime, deps: Deps, session_id: str, thread_id: str, graph_input: GraphInput
) -> RunStream:
    """Register the thread and start its task; `RunRefused` if the session has a run already."""
    run = runtime.runs.claim(session_id, thread_id)
    return launch_run(runtime, deps, run, graph_input)


def launch_run(runtime: Runtime, deps: Deps, run: ActiveRun, graph_input: GraphInput) -> RunStream:
    """Start the task of a claimed run. A refusal gives the claim back."""
    try:
        graph = main_graph(runtime, deps)
        config = run_config(runtime, run.thread_id)
        runtime.runs.launch(
            run, lambda active: _drive(runtime, graph, active, graph_input, config, deps.catalogue)
        )
        if run.task is not None:
            run.task.add_done_callback(lambda _task: _end_stream(run))
    except BaseException:
        runtime.runs.abandon(run)
        raise
    return RunStream(run, runtime.ping_s)


async def _drive(
    runtime: Runtime,
    graph: MainGraph,
    run: ActiveRun,
    graph_input: GraphInput,
    config: RunnableConfig,
    catalogue: Catalogue,
) -> None:
    """The task of a run: stream the graph into the queue and end it with one closing event.

    The closing event goes out last, when the checkpoint is written and the thread is free: a
    client may answer the question, or read the trace, the moment it sees the event.
    """
    translator = EventTranslator(run.thread_id, catalogue)
    closing: list[StreamEvent] = []
    try:
        parts = graph.astream(
            graph_input, config, stream_mode=["updates", "tasks"], subgraphs=True, version="v2"
        )
        async for part in parts:
            for event in translator.feed(part):
                if isinstance(event, InterruptEvent):
                    closing.append(event)
                else:
                    run.emit(event)
        if not closing:
            closing = [await _finish(runtime, graph, run, config)]
    except asyncio.CancelledError:
        closing = [_stopped(run.thread_id)]
        raise
    except Exception as error:  # the run ends with an event, whatever went wrong
        # The type only: the text of an error may hold a CV, and the thread id is a secret.
        _log.error("run_failed: %s", type(error).__name__)
        closing = [_failure(run.thread_id, error)]
    finally:
        runtime.runs.release(run)
        for event in closing:
            run.emit(event)
        run.close()


def _end_stream(run: ActiveRun) -> None:
    """A task cancelled before its first step never enters `_drive`: the stream ends here."""
    if not run.closed:
        run.emit(_stopped(run.thread_id))
        run.close()


def _stopped(thread_id: str) -> RunError:
    return RunError(thread_id=thread_id, code="run_stopped", message=RUN_STOPPED)


def _failure(thread_id: str, error: Exception) -> RunError:
    if isinstance(error, GraphRecursionError):
        return RunError(thread_id=thread_id, code="recursion_limit", message=RECURSION_LIMIT)
    return RunError(thread_id=thread_id, code="run_failed", message=RUN_FAILED)


async def _finish(
    runtime: Runtime, graph: MainGraph, run: ActiveRun, config: RunnableConfig
) -> StreamEvent:
    """The graph ended: keep the result in the session and give the closing event."""
    values = (await graph.aget_state(config)).values
    answer, status = values.get("answer"), values.get("status")
    if answer is None or status is None:
        return RunError(thread_id=run.thread_id, code="no_answer", message=NO_ANSWER)
    await asyncio.to_thread(_remember, runtime.store, run.session_id, values)
    return FinalEvent(
        thread_id=run.thread_id,
        status=status,
        answer=AnswerView.of(answer),
        errors=[ErrorView.of(error) for error in values.get("errors", ())],
        interview=_interview_of(values),
    )


def _interview_of(values: Mapping[str, Any]) -> InterviewView | None:
    """The sheet of the interview of a run that prepared one; the time of the sending, if sent."""
    pack = values.get("interview")
    return None if pack is None else InterviewView.of(pack, values.get("sent"))


def _remember(store: CvStore, session_id: str, values: Mapping[str, Any]) -> None:
    """Keep the chosen occupation and the assessment of every CV in the session (blocking)."""
    try:
        chosen = values.get("selected_occupation")
        if chosen is not None:
            store.set_occupation(session_id, chosen.uri)
        for candidate in values.get("candidates", ()):
            store.put_assessment(session_id, candidate)
    except UnknownSession:
        _log.warning("session_gone_before_the_result_was_kept")
