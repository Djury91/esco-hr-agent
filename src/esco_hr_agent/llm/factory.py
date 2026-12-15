"""Backend selection by `Settings.llm_backend` and `Settings.app_mode` (DESIGN 8, 13)."""

from esco_hr_agent.config import Settings
from esco_hr_agent.llm.base import LLMBackend
from esco_hr_agent.llm.demo_mock import DemoMockBackend
from esco_hr_agent.llm.mock import MockBackend
from esco_hr_agent.llm.ollama import OllamaBackend


def create_llm(settings: Settings) -> LLMBackend:
    """The backend for the settings. There is never a silent switch to a mock (DESIGN 13).

    The mock backend is chosen by `LLM_BACKEND=mock` alone: the scripted one in `test` mode, the
    rule-based demo one in `demo` and `loadtest` mode. `Settings` refuses `mock` in any other mode.
    """
    if settings.llm_backend == "mock":
        if settings.app_mode == "test":
            return MockBackend.from_responses({})
        return DemoMockBackend()
    return OllamaBackend(settings)
