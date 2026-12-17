"""AC-9 of T-07: one real call of the plan prompt (`plan.v2`, T-55) on the running Ollama."""

import pytest

from esco_hr_agent.config import Settings
from esco_hr_agent.graph.nodes.plan import PLAN_NUM_PREDICT, PlanProposal
from esco_hr_agent.llm.base import LlmRequest
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.llm.ollama import OllamaBackend
from esco_hr_agent.llm.prompts import load_prompt, tagged

pytestmark = pytest.mark.llm  # not `docker`: `poe test-manual` must not start the model


async def test_a_real_plan_call_gives_a_valid_answer() -> None:
    backend = OllamaBackend(Settings(llm_backend="ollama", app_mode="normal"))
    await backend.warm_up()
    assert backend.is_ready(), backend.not_ready_reason()
    request = LlmRequest(
        prompt_name="plan.v2",
        system=load_prompt("plan", 2).text,
        user=(
            f"{tagged('message', 'Szakácsot keresünk egy 40 fős étterembe.')}\n"
            f"{tagged('cv_ids', '')}"
        ),
        num_predict=PLAN_NUM_PREDICT,
    )

    result = await LLMClient(backend).generate_structured(request, PlanProposal)

    assert result.calls[0].prompt_tokens > 0
    assert result.calls[0].eval_duration > 0
