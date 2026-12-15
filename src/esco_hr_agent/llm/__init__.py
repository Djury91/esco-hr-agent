"""The LLM layer: protocol, client, mock backend, prompt loader (DESIGN 8)."""

from esco_hr_agent.llm.base import (
    ChatTurn,
    LLMBackend,
    LlmCallRecord,
    LlmError,
    LlmInvalidOutput,
    LlmRequest,
    LlmUnavailable,
    RawChat,
    ServerError,
    call_log,
    estimate_tokens,
    recording_calls,
)
from esco_hr_agent.llm.client import LLMClient, StructuredResult
from esco_hr_agent.llm.demo_mock import DemoMockBackend
from esco_hr_agent.llm.factory import create_llm
from esco_hr_agent.llm.mock import MockBackend, MockReply, UnscriptedCall
from esco_hr_agent.llm.prompts import Prompt, PromptNotFound, load_prompt
from esco_hr_agent.llm.schema import RecursiveSchemaError, ollama_schema

__all__ = [
    "ChatTurn",
    "DemoMockBackend",
    "LLMBackend",
    "LLMClient",
    "LlmCallRecord",
    "LlmError",
    "LlmInvalidOutput",
    "LlmRequest",
    "LlmUnavailable",
    "MockBackend",
    "MockReply",
    "Prompt",
    "PromptNotFound",
    "RawChat",
    "RecursiveSchemaError",
    "ServerError",
    "StructuredResult",
    "UnscriptedCall",
    "call_log",
    "create_llm",
    "estimate_tokens",
    "load_prompt",
    "ollama_schema",
    "recording_calls",
]
