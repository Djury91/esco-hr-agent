"""The LLM client: validation, one repair call, call records, fail closed (DESIGN 8.2, 13).

Rules: invalid JSON or a schema mismatch (or a cut-off answer) gets exactly one repair call,
never a second one. `LlmUnavailable` is re-raised as it is: no repair, no retry (retries on 5xx
belong to the backend), and never a switch to the mock backend. Every call that was sent leaves
an `LlmCallRecord`, failed ones too, in the result and in the `call_log` of the current context.

An answer is taken literally: strict types (`"1"` is not a number), no duplicate keys, no `NaN`.
"""

from dataclasses import dataclass, field, replace
from typing import Any

from pydantic import BaseModel, ValidationError
from pydantic_core import ErrorDetails

from esco_hr_agent.llm.base import (
    CallOutcome,
    ChatTurn,
    LLMBackend,
    LlmCallRecord,
    LlmContextOverflow,
    LlmInvalidOutput,
    LlmRequest,
    LlmUnavailable,
    RawChat,
    call_log,
)
from esco_hr_agent.llm.prompts import load_prompt
from esco_hr_agent.llm.schema import ollama_schema, property_names
from esco_hr_agent.llm.strict_json import json_problem

_MAX_REPAIR_ERRORS = 5
_TRUNCATED = "the answer was cut off at the token limit; answer shorter"


@dataclass(frozen=True, slots=True)
class StructuredResult[M: BaseModel]:
    """A validated answer and the records of the calls that produced it (1 or 2)."""

    value: M
    calls: tuple[LlmCallRecord, ...]


@dataclass(frozen=True, slots=True)
class TextResult:
    """A free-text answer. `truncated` means it was cut off at the token limit: the caller must
    not present it as complete."""

    text: str
    truncated: bool
    calls: tuple[LlmCallRecord, ...]


@dataclass(frozen=True, slots=True)
class _Problem:
    """Why an answer was rejected. Only `path` and `kind` are safe to log or to put in an error;
    `repair_text` and `answer` are for the repair call and stay out of `repr`."""

    path: str
    kind: str
    repair_text: str = field(repr=False)
    answer: str = field(repr=False)


class LLMClient:
    """Calls a backend and validates what comes back."""

    def __init__(self, backend: LLMBackend) -> None:
        self._backend = backend

    @property
    def digest(self) -> str:
        """The digest of the model behind the client: a part of every cache key."""
        return self._backend.digest

    async def generate_text(self, request: LlmRequest) -> TextResult:
        """Free text, marked if it was cut off; there is nothing to validate or to repair."""
        calls: list[LlmCallRecord] = []
        raw = await self._chat(request, None, calls, repaired=False)
        self._note(calls, request, raw, repaired=False, outcome="ok")
        return TextResult(raw.content, raw.done_reason == "length", tuple(calls))

    async def generate_structured[M: BaseModel](
        self, request: LlmRequest, schema: type[M]
    ) -> StructuredResult[M]:
        """The answer as `schema`; one repair call at most, then `LlmInvalidOutput`."""
        json_schema = ollama_schema(schema)
        calls: list[LlmCallRecord] = []
        first = await self._attempt(request, json_schema, schema, calls, repaired=False)
        if isinstance(first, BaseModel):
            return StructuredResult(first, tuple(calls))
        repair_request = _repair_request(request, first)
        try:
            second = await self._attempt(repair_request, json_schema, schema, calls, repaired=True)
        except LlmContextOverflow:
            # The bad answer is sent back, so a long one may leave no room for the repair.
            second = first
        if isinstance(second, BaseModel):
            return StructuredResult(second, tuple(calls))
        raise LlmInvalidOutput(request.prompt_name, second.path, second.kind, tuple(calls))

    async def _attempt[M: BaseModel](
        self,
        request: LlmRequest,
        json_schema: dict[str, Any],
        schema: type[M],
        calls: list[LlmCallRecord],
        *,
        repaired: bool,
    ) -> M | _Problem:
        raw = await self._chat(request, json_schema, calls, repaired=repaired)
        checked = _check(raw, schema, json_schema)
        outcome: CallOutcome = "invalid" if isinstance(checked, _Problem) else "ok"
        self._note(calls, request, raw, repaired=repaired, outcome=outcome)
        return checked

    async def _chat(
        self,
        request: LlmRequest,
        json_schema: dict[str, Any] | None,
        calls: list[LlmCallRecord],
        *,
        repaired: bool,
    ) -> RawChat:
        try:
            return await self._backend.chat(request, json_schema)
        except LlmUnavailable as error:
            lost = RawChat(
                content="",
                done_reason=None,
                prompt_tokens=0,
                output_tokens=0,
                queue_ms=error.queue_ms,
                duration_ms=error.elapsed_ms,
                server_errors=error.server_errors,
            )
            self._note(calls, request, lost, repaired=repaired, outcome="unavailable")
            error.calls = tuple(calls)
            raise

    def _note(
        self,
        calls: list[LlmCallRecord],
        request: LlmRequest,
        raw: RawChat,
        *,
        repaired: bool,
        outcome: CallOutcome,
    ) -> None:
        record = LlmCallRecord(
            prompt_name=request.prompt_name,
            prompt_tokens=raw.prompt_tokens,
            output_tokens=raw.output_tokens,
            queue_ms=raw.queue_ms,
            duration_ms=raw.duration_ms,
            repaired=repaired,
            server_errors=raw.server_errors,
            cache_hit=False,
            model=self._backend.model,
            digest=self._backend.digest,
            outcome=outcome,
            prompt_eval_duration=raw.prompt_eval_duration,
            eval_duration=raw.eval_duration,
            load_duration=raw.load_duration,
        )
        calls.append(record)
        log = call_log.get()
        if log is not None:
            log.append(record)


def _check[M: BaseModel](
    raw: RawChat, schema: type[M], json_schema: dict[str, Any]
) -> M | _Problem:
    """Parse the answer strictly: no code-fence stripping, no coercion, no guessing (ADR-002)."""
    if raw.done_reason == "length":
        return _Problem("$", "truncated", _TRUNCATED, raw.content)
    reason = json_problem(raw.content)
    if reason is not None:
        return _not_json(reason, raw.content)
    try:
        return schema.model_validate_json(raw.content, strict=True)
    except ValidationError as error:
        errors = error.errors(include_url=False, include_context=False, include_input=False)
    return _problem_of(errors, raw.content, property_names(json_schema))


def _not_json(reason: str, answer: str) -> _Problem:
    return _Problem("$", "not_json", f"the answer is not valid JSON ({reason})", answer)


def _problem_of(errors: list[ErrorDetails], answer: str, names: frozenset[str]) -> _Problem:
    first = errors[0]
    if first["type"] == "json_invalid":
        return _not_json(first["msg"], answer)
    listed = "; ".join(
        f"{_path(error['loc']) or '$'}: {error['msg']}" for error in errors[:_MAX_REPAIR_ERRORS]
    )
    text = f"the JSON does not match the required shape: {listed}"
    return _Problem(_safe_path(first["loc"], names), first["type"], text, answer)


def _path(loc: tuple[int | str, ...]) -> str:
    return ".".join(str(part) for part in loc)


def _safe_path(loc: tuple[int | str, ...], names: frozenset[str]) -> str:
    """The field path for logs. Only positions and field names of our own schema are shown: any
    other key was written by the model and may hold text from the CV."""
    return _path(tuple(p if isinstance(p, int) or p in names else "<key>" for p in loc)) or "$"


def _repair_request(request: LlmRequest, problem: _Problem) -> LlmRequest:
    """The original messages, the bad answer as `assistant`, the repair text as `user`."""
    repair = load_prompt("repair_json", 1).text.replace("{error}", problem.repair_text)
    turns = (ChatTurn("assistant", problem.answer), ChatTurn("user", repair))
    return replace(request, history=(*request.history, *turns))
