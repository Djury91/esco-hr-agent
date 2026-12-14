"""LLM protocol, request and result types, errors and the per-branch call log (DESIGN 8, 13).

A backend turns an `LlmRequest` into a `RawChat`; it never validates anything. The
`LLMClient` (`client.py`) adds validation, the single repair call and the call records.

Privacy (DESIGN 14.1): no exception message and no record in this module holds a prompt or a
model answer. Only the prompt *name*, field paths and kinds of error travel in them.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from pydantic.dataclasses import dataclass as pydantic_dataclass

CHARS_PER_TOKEN_X100 = 287
"""Characters per token times 100 (DESIGN 8.1: 2.87), kept as an integer to stay exact."""

Role = Literal["assistant", "user"]
CallOutcome = Literal["ok", "invalid", "unavailable"]


def estimate_tokens(characters: int) -> int:
    """Token estimate `ceil(characters / 2.87)`, exact (integer arithmetic)."""
    return -(-characters * 100 // CHARS_PER_TOKEN_X100)


@dataclass(frozen=True, slots=True)
class ChatTurn:
    """One follow-up message after the system and user messages (used by the repair call)."""

    role: Role
    content: str


@dataclass(frozen=True, slots=True)
class LlmRequest:
    """One model call. `history` carries the turns after `user`; it is empty for a first call.

    A backend builds its message list with `messages()`: system, user, then the history.
    """

    prompt_name: str
    system: str
    user: str
    num_predict: int
    history: tuple[ChatTurn, ...] = ()

    def messages(self) -> list[dict[str, str]]:
        """The chat messages in order, as `role` / `content` dicts."""
        first = [
            {"role": "system", "content": self.system},
            {"role": "user", "content": self.user},
        ]
        return first + [{"role": turn.role, "content": turn.content} for turn in self.history]

    def characters(self) -> int:
        """Total characters of all messages (input to the token estimate)."""
        return sum(len(message["content"]) for message in self.messages())


@pydantic_dataclass(frozen=True, slots=True)
class ServerError:
    """One HTTP 5xx answer of the model server (DESIGN 8.2): code, message, lost time."""

    code: int
    message: str
    lost_ms: int


@dataclass(frozen=True, slots=True)
class RawChat:
    """What a backend returns for one call; `content` is unvalidated model output."""

    content: str
    done_reason: str | None
    prompt_tokens: int
    output_tokens: int
    queue_ms: int
    duration_ms: int
    server_errors: tuple[ServerError, ...] = ()
    prompt_eval_duration: int = 0
    eval_duration: int = 0
    load_duration: int = 0


@pydantic_dataclass(frozen=True, slots=True)
class LlmCallRecord:
    """The trace entry of one call, failed calls included (no prompt, no answer text).

    `outcome` is `ok` (usable answer), `invalid` (answer rejected, a repair may follow) or
    `unavailable` (the backend raised `LlmUnavailable`; the tokens are 0, `duration_ms` is the
    lost time).

    The three durations are the counters of the model server in nanoseconds (prefill, decode and
    model load); they are 0 for the mock. The load test needs them for the prefill / decode ratio.
    """

    prompt_name: str
    prompt_tokens: int
    output_tokens: int
    queue_ms: int
    duration_ms: int
    repaired: bool
    server_errors: tuple[ServerError, ...]
    cache_hit: bool
    model: str
    digest: str
    outcome: CallOutcome = "ok"
    prompt_eval_duration: int = 0
    eval_duration: int = 0
    load_duration: int = 0


class LlmError(Exception):
    """Base of the errors of the LLM layer."""


class LlmUnavailable(LlmError):  # noqa: N818 - the name is fixed by DESIGN 13 and the cards
    """The model cannot be used: unreachable, timed out, or a second 5xx (DESIGN 8.2).

    A backend raises it with what it knows. `reason` is a short, prompt-free text. The client
    adds `calls`, the records of the calls made so far, before it re-raises.
    """

    def __init__(
        self,
        reason: str,
        *,
        server_errors: tuple[ServerError, ...] = (),
        elapsed_ms: int = 0,
        queue_ms: int = 0,
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.server_errors = server_errors
        self.elapsed_ms = elapsed_ms
        self.queue_ms = queue_ms
        self.calls: tuple[LlmCallRecord, ...] = ()


class LlmContextOverflow(LlmError):  # noqa: N818 - the name is fixed by the card T-07
    """Prompt and answer budget together do not fit the context window; nothing was sent."""

    def __init__(
        self, prompt_name: str, *, prompt_tokens: int, num_predict: int, num_ctx: int
    ) -> None:
        super().__init__(
            f"{prompt_name}: about {prompt_tokens} prompt tokens + {num_predict} output tokens "
            f"do not fit into num_ctx={num_ctx}"
        )
        self.prompt_name = prompt_name


class LlmInvalidOutput(LlmError):  # noqa: N818 - the name is fixed by the card
    """The answer was invalid twice (original and repair). Carries no prompt and no answer text.

    `path` is the field path of the first problem (`$` for the whole answer) and `kind` the
    kind of the error: `truncated`, `not_json` or a Pydantic error type such as `missing`.
    """

    def __init__(
        self, prompt_name: str, path: str, kind: str, calls: tuple[LlmCallRecord, ...]
    ) -> None:
        super().__init__(f"{prompt_name}: invalid output at {path} ({kind})")
        self.prompt_name = prompt_name
        self.path = path
        self.kind = kind
        self.calls = calls


class LLMBackend(Protocol):
    """A model backend. `model` and `digest` identify it in every call record."""

    @property
    def model(self) -> str: ...

    @property
    def digest(self) -> str: ...

    async def chat(self, request: LlmRequest, json_schema: dict[str, Any] | None) -> RawChat:
        """Run one call; raise `LlmUnavailable` when the model cannot be used."""
        ...


call_log: ContextVar[list[LlmCallRecord] | None] = ContextVar("llm_call_log", default=None)
"""The log of the current branch, or `None`. The default is not a shared list: a client call
outside `recording_calls` writes nowhere but into its own result."""


@contextmanager
def recording_calls() -> Iterator[list[LlmCallRecord]]:
    """Give the current context its own call log; the client appends every record to it.

    A task started with `asyncio.create_task` copies the context, so a branch that wraps its
    work in this manager gets a log of its own that no other branch writes to.
    `asyncio.to_thread` copies it too; a bare `threading.Thread` does not, so its calls are lost.

    The manager can be nested: on exit, also after an error, the records of the inner log are
    added to the outer one, so a node that calls a subgraph sees the calls of the subgraph.
    """
    outer = call_log.get()
    log: list[LlmCallRecord] = []
    token = call_log.set(log)
    try:
        yield log
    finally:
        call_log.reset(token)
        if outer is not None:
            outer.extend(log)
