"""Helpers for tests that need an LLM: a scripted client and a request builder."""

from collections.abc import Mapping
from typing import NamedTuple

from esco_hr_agent.llm.base import LlmRequest
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.llm.mock import MockBackend, Script


class ScriptedLlm(NamedTuple):
    """A client on a scripted mock; read `backend.calls` to see what the mock was asked."""

    client: LLMClient
    backend: MockBackend


def scripted_client(responses: Mapping[str, Script]) -> ScriptedLlm:
    """A `LLMClient` on a `MockBackend` that answers from `responses` (see `mock.py`)."""
    backend = MockBackend.from_responses(responses)
    return ScriptedLlm(LLMClient(backend), backend)


def make_request(
    prompt_name: str = "plan.v1",
    *,
    system: str = "system text",
    user: str = "user text",
    num_predict: int = 100,
) -> LlmRequest:
    """A first-call request with defaults."""
    return LlmRequest(prompt_name, system, user, num_predict)
