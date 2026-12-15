"""T-44: the plan of the evaluation runs, the oracle gate and where the runs stand.

The plan is computed from the real question set (no text of it is copied here); the oracle run is
the real `OracleClient` over the real gold, so the gate test is the real AC-3 evidence. Nothing here
asks a model.
"""

import dataclasses
import json
from collections.abc import Mapping
from pathlib import Path

import pytest
from eval_rig import fixed_profile, settings_for, tools_for

from esco_hr_agent.config import RagConstants, Settings
from esco_hr_agent.evaluation.metrics import MeasureContext
from esco_hr_agent.evaluation.oracle import OracleClient
from esco_hr_agent.evaluation.plan import (
    BASE_RUNS,
    ORACLE_RUN,
    QWEN3_DIGEST,
    QWEN3_RUN,
    QWEN3_TAG,
    RETRIEVAL_RUN,
    next_command,
    oracle_gate,
    plan_runs,
    render_plan,
    render_status,
    run_problems,
    schedule,
    states_of,
    total_minutes,
    with_reserve,
)
from esco_hr_agent.evaluation.questions import (
    GoldSkill,
    Question,
    load_eval_cvs,
    load_gold_skills,
    load_questions,
)
from esco_hr_agent.evaluation.records import (
    QuestionResult,
    read_result,
    read_run,
    result_path,
    write_result,
)
from esco_hr_agent.evaluation.runner import EXIT_OK, EXIT_STOPPED, EvalConfig, run_eval
from esco_hr_agent.loadtest.runguard import RunLock


@pytest.fixture(scope="module")
def questions() -> tuple[Question, ...]:
    return load_questions()


@pytest.fixture(scope="module")
def skills() -> tuple[GoldSkill, ...]:
    return load_gold_skills()


@pytest.fixture(scope="module")
def raw_cvs() -> dict[str, str]:
    return {cv.cv_id: cv.path.read_text(encoding="utf-8") for cv in load_eval_cvs()}


def _oracle(
    results: Path,
    tmp_path: Path,
    questions: tuple[Question, ...],
    skills: tuple[GoldSkill, ...],
    raw_cvs: dict[str, str],
) -> None:
    tools = tools_for(OracleClient(skills), questions, profile=fixed_profile(), stack=None)
    tools = dataclasses.replace(tools, cvs=raw_cvs, skills=skills)
    code = run_eval(EvalConfig(ORACLE_RUN, "oracle", results), settings_for(tmp_path), tools)
    assert code == EXIT_OK


# --- AC-1: the runs in their order, cut into parts with their estimates ---------------------------


def test_ac1_the_runs_come_in_order_with_the_parts_and_minutes_of_design_15_4(
    questions: tuple[Question, ...],
) -> None:
    runs = plan_runs(questions, Settings())

    assert [r.run_id for r in runs] == [ORACLE_RUN, *BASE_RUNS, QWEN3_RUN, RETRIEVAL_RUN]
    base = runs[1]
    assert [p.label for p in base.parts] == ["A,B", "C", "D", "E", "F"]
    assert [p.minutes for p in base.parts] == [6, 7, 13, 6, 9]
    assert base.minutes == 41 and base.digest == Settings().llm_digest
    assert runs[0].minutes == 0 and runs[0].backend == "oracle"
    qwen = runs[4]
    assert (qwen.model_tag, qwen.digest) == (QWEN3_TAG, QWEN3_DIGEST)
    assert round(qwen.minutes) == 35


# --- AC-2: the total with its reserve, and the windows of the unattended machine ------------------


def test_ac2_the_total_is_158_minutes_and_190_with_the_reserve(
    questions: tuple[Question, ...],
) -> None:
    runs = plan_runs(questions, Settings())

    assert round(total_minutes(runs)) == 3 * 41 + 35
    assert with_reserve(total_minutes(runs)) == 190
    assert "190 perc" in render_plan(runs)


def test_ac2_the_parts_are_packed_into_windows_and_none_is_longer(
    questions: tuple[Question, ...],
) -> None:
    runs = plan_runs(questions, Settings())

    windows = schedule(runs, 120)

    flat = [item for window in windows for item in window]
    assert len(flat) == 4 * 5 and flat[0] == ("base-1", "A,B") and flat[-1] == ("qwen3", "F")
    by_part = {(r.run_id, p.label): p.minutes for r in runs for p in r.parts}
    assert all(sum(by_part[i] * 1.2 for i in window) <= 120 for window in windows)
    with pytest.raises(ValueError, match="hosszabb"):
        schedule(runs, 10)


# --- AC-3: no real part before the oracle run is 100% ---------------------------------------------


def test_ac3_the_gate_is_closed_without_an_oracle_run_and_open_after_a_perfect_one(
    tmp_path: Path,
    questions: tuple[Question, ...],
    skills: tuple[GoldSkill, ...],
    raw_cvs: dict[str, str],
) -> None:
    results = tmp_path / "results"
    context = MeasureContext(questions, raw_cvs, skills)
    runs = plan_runs(questions, Settings())

    closed = oracle_gate(results, context)
    assert closed and "még nem futott" in closed[0]
    assert next_command(states_of(results, runs, questions), closed) == (
        "uv run poe eval --run oracle --backend oracle"
    )

    _oracle(results, tmp_path, questions, skills, raw_cvs)

    gate = oracle_gate(results, context)
    assert gate == []
    assert next_command(states_of(results, runs, questions), gate) == (
        "uv run poe eval --run base-1 --categories A,B"
    )


def test_ac3_a_spoiled_oracle_result_closes_the_gate_and_names_the_metric(
    tmp_path: Path,
    questions: tuple[Question, ...],
    skills: tuple[GoldSkill, ...],
    raw_cvs: dict[str, str],
) -> None:
    results = tmp_path / "results"
    _oracle(results, tmp_path, questions, skills, raw_cvs)
    folder = results / ORACLE_RUN
    a1 = read_result(result_path(folder, "A1"))
    write_result(folder, a1.model_copy(update={"plan": {**(a1.plan or {}), "intent": "cv_match"}}))
    context = MeasureContext(questions, raw_cvs, skills)
    runs = plan_runs(questions, Settings())

    gate = oracle_gate(results, context)

    assert any("router.intent" in item for item in gate)
    assert next_command(states_of(results, runs, questions), gate) is None
    assert "kapuja zárva" in render_status(states_of(results, runs, questions), gate)


# --- AC-4: a measured run that breaks the prescribed setup is invalid -----------------------------


def test_ac4_a_run_with_the_cache_on_another_seed_or_a_taint_is_invalid(
    tmp_path: Path, questions: tuple[Question, ...]
) -> None:
    settings = settings_for(tmp_path, "ollama")
    tools = tools_for(_Nothing(), questions[:1], profile=fixed_profile(settings.llm_digest))
    results = tmp_path / "results"
    assert run_eval(EvalConfig("base-1", "ollama", results, ("A",)), settings, tools) == EXIT_OK
    base = plan_runs(questions, Settings())[1]
    folder = results / "base-1"
    assert run_problems(folder, base) == []

    record = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    record.update(extraction_cache="on", seed=7, taints=["a modell digestje megváltozott"])
    (folder / "run.json").write_text(json.dumps(record), encoding="utf-8")

    problems = run_problems(folder, base)
    assert any("gyorsítótár" in p for p in problems)
    assert any("seed" in p for p in problems)
    assert any("szennyezett" in p for p in problems)
    assert "ÉRVÉNYTELEN" in render_status(states_of(results, [base], questions), [])


class _Nothing:
    """A real-model backend stand-in that answers every question as completed."""

    def answer(self, question: Question, cvs: Mapping[str, str]) -> QuestionResult:
        return QuestionResult(
            question_id=question.id, category=question.category, source="ollama", status="completed"
        )


# --- AC-5: one real-model run at a time -----------------------------------------------------------


def test_ac5_a_planned_real_part_does_not_start_while_another_run_holds_the_lock(
    tmp_path: Path, questions: tuple[Question, ...]
) -> None:
    settings = settings_for(tmp_path, "ollama")
    lines: list[str] = []
    tools = tools_for(
        _Nothing(), questions[:1], profile=fixed_profile(settings.llm_digest), lines=lines
    )

    with RunLock.for_settings(settings, "loadtest-T3"):
        code = run_eval(EvalConfig("base-1", "ollama", tmp_path / "r", ("A",)), settings, tools)

    assert code == EXIT_STOPPED
    assert read_run(tmp_path / "r" / "base-1") is None


# --- AC-6: the status of a partial run ------------------------------------------------------------


def test_ac6_the_status_shows_the_done_and_the_missing_parts_and_the_time_left(
    tmp_path: Path, questions: tuple[Question, ...]
) -> None:
    settings = settings_for(tmp_path, "ollama")
    tools = tools_for(_Nothing(), questions, profile=fixed_profile(settings.llm_digest))
    results = tmp_path / "results"
    assert run_eval(EvalConfig("base-1", "ollama", results, ("A", "B")), settings, tools) == 0
    base = plan_runs(questions, Settings())[1]

    state = states_of(results, [base], questions)[0]

    assert [p.done for p in state.parts] == [True, False, False, False, False]
    assert state.left_minutes == 41 - 6
    text = render_status([state], [])
    assert "[A,B]✓" in text and "[C]·" in text and "hátra kb. 35 perc" in text


# --- AC-9: the plan changes no setting ------------------------------------------------------------


def test_ac9_planning_and_the_status_change_no_weight_or_threshold(
    tmp_path: Path, questions: tuple[Question, ...]
) -> None:
    settings = Settings()
    runs = plan_runs(questions, settings)
    render_status(states_of(tmp_path, runs, questions), ["x"])
    render_plan(runs)

    assert settings.rag == RagConstants() and Settings().rag == RagConstants()


# --- the commands: eval plan and eval status ------------------------------------------------------


def test_the_plan_and_status_commands_print_the_plan_and_the_closed_gate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from esco_hr_agent.evaluation import cli

    assert cli.main(["plan"]) == 0
    assert "190 perc" in capsys.readouterr().out

    assert cli.main(["status", "--results-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "kapuja zárva" in out and "--run oracle --backend oracle" in out
