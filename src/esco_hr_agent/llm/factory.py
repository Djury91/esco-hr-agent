"""Backend selection by `Settings.llm_backend` (DESIGN 8, 13)."""

from esco_hr_agent.config import Settings
from esco_hr_agent.llm.base import LLMBackend
from esco_hr_agent.llm.mock import MockBackend
from esco_hr_agent.llm.ollama import OllamaBackend


def create_llm(settings: Settings) -> LLMBackend:
    """The backend for the settings. There is never a silent switch to the mock (DESIGN 13)."""
    if settings.llm_backend == "mock":
        return MockBackend.from_responses({})
    return OllamaBackend(settings)
