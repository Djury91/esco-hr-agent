"""Trace events of the graph nodes (DESIGN 5.2, `langgraph-patterns`).

`traced` wraps an async node: the node's partial update gets one `TraceEvent` in `trace`, with
the times and the LLM calls the node made (also those of a subgraph it called).
"""

import time
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from functools import wraps
from typing import Any

from pydantic.dataclasses import dataclass

from esco_hr_agent.llm.base import LlmCallRecord, recording_calls

_NS_PER_MS = 1_000_000


@dataclass(frozen=True, slots=True)
class TraceEvent:
    """One node run: UTC start and end, elapsed milliseconds and the LLM calls it made."""

    node: str
    started_at: datetime
    ended_at: datetime
    elapsed_ms: int
    llm_calls: tuple[LlmCallRecord, ...] = ()


def traced[**P](
    node: str,
) -> Callable[
    [Callable[P, Coroutine[Any, Any, dict[str, Any]]]],
    Callable[P, Coroutine[Any, Any, dict[str, Any]]],
]:
    """Decorator: add exactly one `TraceEvent` to the `trace` of the node's update.

    An exception passes through unchanged and leaves no event. The dict the node returned is
    not modified; the update is a new dict.
    """

    def decorate(
        function: Callable[P, Coroutine[Any, Any, dict[str, Any]]],
    ) -> Callable[P, Coroutine[Any, Any, dict[str, Any]]]:
        @wraps(function)
        async def run(*args: P.args, **kwargs: P.kwargs) -> dict[str, Any]:
            started_at = datetime.now(UTC)
            started = time.perf_counter_ns()
            with recording_calls() as calls:
                update = await function(*args, **kwargs)
            elapsed_ms = (time.perf_counter_ns() - started) // _NS_PER_MS
            event = TraceEvent(node, started_at, datetime.now(UTC), elapsed_ms, tuple(calls))
            return {**update, "trace": [event]}

        return run

    return decorate
