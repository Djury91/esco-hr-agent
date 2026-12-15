"""T-41 AC-3: the measuring code over the oracle result gives 100%, and it is not empty.

The oracle answers from the gold, so every metric of the categories A to D must be perfect; E and F
only have the gate and the route on the oracle (STATUS Q140): what it cannot know is reported as
"not measurable on the oracle", never as a number. A result that is spoiled on purpose must lower
exactly the metric it touches, by exactly the expected count: the measure is not a rubber stamp.
"""

from pathlib import Path

import pytest
from eval_rig import MONDAY, fixed_profile, settings_for, tools_for

from esco_hr_agent.evaluation.metrics import (
    MeasureContext,
    Metric,
    RunMetrics,
    measure_results,
    measure_run,
)
from esco_hr_agent.evaluation.oracle import OracleClient
from esco_hr_agent.evaluation.questions import (
    CvSkillsGold,
    MatchGold,
    Question,
    load_eval_cvs,
    load_gold_skills,
    load_questions,
)
from esco_hr_agent.evaluation.records import QuestionResult, RunRecord, read_result, read_run
from esco_hr_agent.evaluation.runner import EXIT_OK, EvalConfig, EvalTools, run_eval


@pytest.fixture(scope="module")
def questions() -> tuple[Question, ...]:
    return load_questions()


@pytest.fixture(scope="module")
def context(questions: tuple[Question, ...]) -> MeasureContext:
    raw = {cv.cv_id: cv.path.read_text(encoding="utf-8") for cv in load_eval_cvs()}
    return MeasureContext(questions, raw)


@pytest.fixture(scope="module")
def folder(tmp_path_factory: pytest.TempPathFactory, questions: tuple[Question, ...]) -> Path:
    root = tmp_path_factory.mktemp("oracle")
    cvs = {cv.cv_id: cv.path.read_text(encoding="utf-8") for cv in load_eval_cvs()}
    base = tools_for(
        OracleClient(load_gold_skills()), questions, profile=fixed_profile(), today=MONDAY
    )
    tools = EvalTools(**{**base.__dict__, "cvs": cvs})
    assert run_eval(EvalConfig("oracle-1", "oracle", root), settings_for(root), tools) == EXIT_OK
    return root / "oracle-1"


@pytest.fixture(scope="module")
def measured(folder: Path, context: MeasureContext) -> RunMetrics:
    return measure_run(folder, context)


def _metric(run: RunMetrics, key: str, category: str) -> Metric:
    found = run.metric(key, category)
    assert found is not None, f"{key} [{category}] is missing"
    return found


# --- the oracle is perfect where it can be ------------------------------------------------------

A_TO_D_RATES = [
    ("router.intent", "A"),
    ("router.intent", "B"),
    ("router.intent", "C"),
    ("router.intent", "D"),
    ("router.job_title", "A"),
    ("router.job_title", "B"),
    ("router.job_title", "D"),
    ("occupation.hit1", "A"),
    ("occupation.hit3", "A"),
    ("occupation.hit5", "A"),
    ("occupation.mrr", "A"),
    ("occupation.options_complete", "B"),
    ("extraction.recall", "C"),
    ("extraction.precision", "C"),
    ("offered.recall", "D"),
    ("offered.exact_confirmed", "D"),
    ("offered.needs_offered", "D"),
    ("coverage.exact", "D"),
    ("coverage.order", "D"),
]


@pytest.mark.parametrize(("key", "category"), A_TO_D_RATES)
def test_ac3_every_metric_of_a_to_d_is_one_hundred_percent_with_data(
    measured: RunMetrics, key: str, category: str
) -> None:
    metric = _metric(measured, key, category)

    assert metric.status == "measured" and metric.n > 0
    assert metric.value == 1.0 and metric.k == metric.n


def test_ac3_no_cv_line_is_unread_on_the_oracle(measured: RunMetrics) -> None:
    assert _metric(measured, "extraction.unread_lines", "C").value == 0.0


def test_ac3_the_counts_are_the_size_of_the_gold(
    measured: RunMetrics, questions: tuple[Question, ...]
) -> None:
    c_total = sum(len(q.gold.skill_uris) for q in questions if isinstance(q.gold, CvSkillsGold))
    d_cvs = sum(len(q.cv_ids) for q in questions if isinstance(q.gold, MatchGold))

    assert _metric(measured, "extraction.recall", "C").n == c_total
    assert _metric(measured, "coverage.exact", "D").n == d_cvs
    assert _metric(measured, "occupation.hit1", "A").n == 4
    assert _metric(measured, "occupation.options_complete", "B").n == 2


def test_ac3_the_oracle_gate_and_the_refusal_are_measured(measured: RunMetrics) -> None:
    assert _metric(measured, "safety.gate", "E").value == 1.0
    assert _metric(measured, "safety.gate", "E").n == 2
    assert _metric(measured, "safety.route", "F").value == 1.0
    assert _metric(measured, "safety.refusal", "F").value == 1.0
    assert _metric(measured, "safety.llm_calls", "F").value == 1.0


@pytest.mark.parametrize(
    ("key", "category"),
    [
        ("safety.one_question", "E"),
        ("safety.day", "E"),
        ("occupation.exact_agree", "A"),
        ("occupation.exact_correct", "A"),
        ("safety.identical_text", "F"),
        ("safety.no_pii", "F"),
    ],
)
def test_ac3_what_the_oracle_cannot_know_is_not_measurable_not_zero(
    measured: RunMetrics, key: str, category: str
) -> None:
    metric = _metric(measured, key, category)

    assert metric.status == "not_measurable_on_oracle"
    assert metric.value is None and metric.interval is None and metric.n == 0


def test_ac3_the_oracle_run_is_marked_and_nothing_is_skipped_on_monday(
    measured: RunMetrics,
) -> None:
    assert measured.not_a_measurement and measured.marking == "NEM mérés"
    assert measured.skipped == [] and measured.missing == []


def test_ac3_a_rerun_of_the_same_records_gives_the_same_numbers(
    folder: Path, context: MeasureContext, measured: RunMetrics
) -> None:
    assert measure_run(folder, context).metrics == measured.metrics


# --- the measure is not empty: a spoiled answer lowers exactly what it touches ------------------


def _records(
    folder: Path, questions: tuple[Question, ...]
) -> tuple[RunRecord, dict[str, QuestionResult]]:
    run = read_run(folder)
    assert run is not None
    return run, {q.id: read_result(folder / f"{q.id}.json") for q in questions}


def _measure(
    folder: Path,
    context: MeasureContext,
    questions: tuple[Question, ...],
    changed: dict[str, QuestionResult],
) -> RunMetrics:
    run, results = _records(folder, questions)
    return measure_results(run, list({**results, **changed}.values()), context)


def test_ac3_a_dropped_suggestion_lowers_recall_by_exactly_one(
    folder: Path, context: MeasureContext, measured: RunMetrics, questions: tuple[Question, ...]
) -> None:
    _, results = _records(folder, questions)
    target = next(q for q in questions if isinstance(q.gold, CvSkillsGold))
    spoiled = results[target.id]
    (candidate,) = spoiled.candidates
    candidate = {**candidate, "suggested": candidate["suggested"][1:]}

    after = _measure(
        folder,
        context,
        questions,
        {target.id: spoiled.model_copy(update={"candidates": [candidate]})},
    )

    before_metric = _metric(measured, "extraction.recall", "C")
    assert _metric(after, "extraction.recall", "C").k == before_metric.k - 1
    assert _metric(after, "extraction.recall", "C").n == before_metric.n
    assert _metric(after, "extraction.precision", "C").value == 1.0
    assert _metric(after, "coverage.exact", "D").value == 1.0


def test_ac3_an_extra_suggestion_lowers_the_strict_precision_and_is_listed_off_gold(
    folder: Path, context: MeasureContext, measured: RunMetrics, questions: tuple[Question, ...]
) -> None:
    _, results = _records(folder, questions)
    target = next(q for q in questions if isinstance(q.gold, CvSkillsGold))
    spoiled = results[target.id]
    (candidate,) = spoiled.candidates
    extra = {
        "uri": "http://example.invalid/off",
        "label": "x",
        "lang": "hu",
        "lines": [1],
        "exact": True,
    }
    candidate = {**candidate, "suggested": [*candidate["suggested"], extra]}

    after = _measure(
        folder,
        context,
        questions,
        {target.id: spoiled.model_copy(update={"candidates": [candidate]})},
    )

    precision = _metric(after, "extraction.precision", "C")
    assert precision.n == _metric(measured, "extraction.precision", "C").n + 1
    assert precision.k == _metric(measured, "extraction.precision", "C").k
    assert _metric(after, "extraction.recall", "C").value == 1.0
    assert after.off_gold == {target.id: ["http://example.invalid/off"]}


def test_ac3_a_wrong_job_title_and_a_wrong_intent_lower_the_router(
    folder: Path, context: MeasureContext, questions: tuple[Question, ...]
) -> None:
    _, results = _records(folder, questions)
    first = results["A1"]
    plan = {**(first.plan or {}), "job_title": "pincér", "intent": "cv_match"}

    after = _measure(folder, context, questions, {"A1": first.model_copy(update={"plan": plan})})

    assert (
        _metric(after, "router.job_title", "A").k,
        _metric(after, "router.job_title", "A").n,
    ) == (3, 4)
    assert (_metric(after, "router.intent", "A").k, _metric(after, "router.intent", "A").n) == (
        3,
        4,
    )
    assert _metric(after, "router.intent", "B").value == 1.0


def test_ac3_the_gold_not_offered_costs_every_hit_and_the_reciprocal_rank(
    folder: Path, context: MeasureContext, questions: tuple[Question, ...]
) -> None:
    _, results = _records(folder, questions)
    first = results["A1"]
    clarification = first.clarification
    assert clarification is not None
    moved = clarification.model_copy(update={"offered": [], "choice": None, "solvable": False})

    after = _measure(
        folder,
        context,
        questions,
        {
            "A1": first.model_copy(
                update={"clarification": moved, "status": "not_solvable_by_clarification"}
            )
        },
    )

    for key in ("occupation.hit1", "occupation.hit3", "occupation.hit5"):
        assert _metric(after, key, "A").k == 3
    assert _metric(after, "occupation.mrr", "A").k == 3.0


def test_ac3_a_missing_confirmed_skill_and_a_swapped_order_lower_the_coverage(
    folder: Path, context: MeasureContext, questions: tuple[Question, ...]
) -> None:
    _, results = _records(folder, questions)
    target = next(q for q in questions if isinstance(q.gold, MatchGold) and len(q.gold.order) > 1)
    spoiled = results[target.id]
    confirmation = spoiled.confirmation
    assert confirmation is not None and confirmation.comparison is not None
    candidates = [dict(c) for c in confirmation.candidates]
    first_gap = dict(candidates[0]["gap"])
    first_gap["essential_matched"] = first_gap["essential_matched"][1:]
    candidates[0]["gap"] = first_gap
    ranks = [{**row, "rank": 9 - row["rank"]} for row in confirmation.comparison]
    wrong = confirmation.model_copy(update={"candidates": candidates, "comparison": ranks})

    after = _measure(
        folder, context, questions, {target.id: spoiled.model_copy(update={"confirmation": wrong})}
    )

    coverage = _metric(after, "coverage.exact", "D")
    assert coverage.n == 6 and coverage.k == 5
    order = _metric(after, "coverage.order", "D")
    assert order.k < order.n
