"""Scriptable mock backend: deterministic, no model needed (DESIGN 8, `local-llm` skill).

Scripting. `MockBackend.from_responses` maps a prompt name to the answers, which are given in
order, one per call of that prompt. The repair call of the client has the *same prompt name*
as the call it repairs (its `history` is not empty), so it takes the next answer of the same
list: `{"plan.v1": [bad_answer, good_answer]}` scripts a repair that succeeds, and
`{"plan.v1": [bad_answer, bad_answer]}` one that fails. An item is a string (JSON text, done
reason `stop`), a `MockReply` (to choose the done reason) or an `LlmError` (raised).

Instead of a list a prompt name can map to a function `LlmRequest -> str`. Branches that run
in parallel finish in no fixed order, so such a function must take the answer from the request
content (and may look at `request.history` to tell a repair from a first call).

A prompt without a script, or a list that has run out, raises `UnscriptedCall`: the mock never
invents an answer. Every call, failed or not, is appended to `calls`.
"""

import asyncio
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Self

from esco_hr_agent.llm.base import (
    LlmError,
    LlmRequest,
    LlmUnavailable,
    RawChat,
    estimate_tokens,
)


class UnscriptedCall(Exception):  # noqa: N818 - the name is fixed by the card
    """The mock was called for a prompt (or a call number) that the script does not cover."""


@dataclass(frozen=True, slots=True)
class MockReply:
    """A scripted answer with an explicit done reason (for example `length`)."""

    content: str
    done_reason: str | None = "stop"


ScriptItem = str | MockReply | LlmError
Script = Sequence[ScriptItem] | Callable[[LlmRequest], str]


class MockBackend:
    """A backend that answers from a script; see the module docstring."""

    model = "mock"
    digest = "mock"

    def __init__(
        self,
        responses: Mapping[str, Script],
        *,
        unavailable: bool = False,
        delay_s: Callable[[LlmRequest], float] | None = None,
    ) -> None:
        self._queues: dict[str, deque[ScriptItem]] = {
            name: deque(script) for name, script in responses.items() if not callable(script)
        }
        self._functions: dict[str, Callable[[LlmRequest], str]] = {
            name: script for name, script in responses.items() if callable(script)
        }
        self._unavailable = unavailable
        self._delay_s = delay_s
        self.calls: list[LlmRequest] = []

    @classmethod
    def from_responses(
        cls,
        responses: Mapping[str, Script],
        *,
        delay_s: Callable[[LlmRequest], float] | None = None,
    ) -> Self:
        """A mock that answers from `responses`; `delay_s` delays a call (tests of ordering)."""
        return cls(responses, delay_s=delay_s)

    @classmethod
    def unavailable(cls) -> Self:
        """A mock that raises `LlmUnavailable` on every call."""
        return cls({}, unavailable=True)

    async def chat(self, request: LlmRequest, json_schema: dict[str, Any] | None) -> RawChat:
        """Answer from the script; `json_schema` is accepted and ignored."""
        self.calls.append(request)
        if self._unavailable:
            raise LlmUnavailable("mock backend is set to unavailable")
        item = self._next(request)
        if self._delay_s is not None:
            await asyncio.sleep(self._delay_s(request))
        if isinstance(item, LlmError):
            raise item
        reply = item if isinstance(item, MockReply) else MockReply(item)
        return RawChat(
            content=reply.content,
            done_reason=reply.done_reason,
            prompt_tokens=estimate_tokens(request.characters()),
            output_tokens=estimate_tokens(len(reply.content)),
            queue_ms=0,
            duration_ms=0,
        )

    def _next(self, request: LlmRequest) -> ScriptItem:
        name = request.prompt_name
        function = self._functions.get(name)
        if function is not None:
            return function(request)
        queue = self._queues.get(name)
        if queue is None:
            raise UnscriptedCall(f"no script for prompt {name!r}")
        if not queue:
            raise UnscriptedCall(f"the script of prompt {name!r} has run out")
        return queue.popleft()
