"""T-40 AC-12: one question of category A against the real stack. Manual, slow, needs the model.

Marked `llm`: `uv run poe test-llm` runs it, `poe check` does not. It does not start the stack:
bring up the API with the real model (`compose.yaml` and `compose.dev.yaml`, `EXTRACTION_CACHE=off`)
and leave the machine idle; only one real-model run may go at a time. The test runs the first
question of category A through `run_eval` and checks that the raw result and `run.json` are
written, with the model digest of the stack and without the mark "NEM mérés".
"""

import os
from pathlib import Path

import pytest

from esco_hr_agent.config import Settings
from esco_hr_agent.evaluation import cli
from esco_hr_agent.evaluation.runner import EXIT_OK, EvalConfig, EvalTools, run_eval
from esco_hr_agent.ui.client import default_base_url
from esco_hr_agent.ui.errors import ApiError

pytestmark = pytest.mark.llm


def test_ac12_one_question_of_category_a_is_run_and_saved(tmp_path: Path) -> None:
    env = {**os.environ, **cli.STACK_ENV["ollama"], **cli.ALWAYS_ENV}
    settings = Settings.from_env(env)
    try:
        tools = cli.build_tools(settings, "ollama", default_base_url())
    except ApiError as error:
        pytest.skip(f"the stack is not up: {error.message}")
    first = next(q for q in tools.questions if q.category == "A")
    one = EvalTools(**{**tools.__dict__, "questions": (first,)})

    code = run_eval(EvalConfig("smoke", "ollama", tmp_path / "out", ("A",)), settings, one)

    assert code == EXIT_OK
    folder = tmp_path / "out" / "smoke"
    result = (folder / f"{first.id}.json").read_text(encoding="utf-8")
    assert '"status"' in result and '"llm_calls"' in result
    run = (folder / "run.json").read_text(encoding="utf-8")
    assert settings.llm_digest in run and "NEM mérés" not in run
