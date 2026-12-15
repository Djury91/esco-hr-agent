"""T-41 AC-6 and AC-7: two runs per category, and the agreement of repeated runs."""

from typing import Any

import pytest
from eval_rig import job_question, match_question
from metric_rig import (
    S1,
    S2,
    asked,
    measure,
    result_of,
    run_record,
    skills_question,
)
from support.esco import COOK, WAITER

from esco_hr_agent.evaluation.compare import agreement, compare_runs
from esco_hr_agent.evaluation.metrics import NotAMeasurement, RunMetrics
from esco_hr_agent.evaluation.records import ConfirmationRecord

QUESTIONS = [
    job_question("A1"),
    job_question("A2"),
    match_question("D1", {"cv-a": (S1,), "cv-b": (S2,)}, [("cv-a",), ("cv-b",)]),
    skills_question(),
]


def _confirmation(correct: bool) -> ConfirmationRecord:
    matched = {"cv-a": [S1], "cv-b": [S2] if correct else []}
    return ConfirmationRecord(
        occupation_uri=COOK,
        items=[],
        gold_without_line=[],
        rejected=[],
        candidates=[
            {"cv_id": cv, "gap": {"essential_matched": uris}} for cv, uris in matched.items()
        ],
        comparison=[
            {"cv_id": "cv-a", "rank": 1, "tied": False},
            {"cv_id": "cv-b", "rank": 2, "tied": False},
        ],
        warnings=[],
    )


def _run(
    run_id: str,
    *,
    a1: bool,
    a2: bool,
    d: bool,
    extracted: int = 1,
    unread: int = 0,
    **changes: Any,
) -> RunMetrics:
    results = [
        result_of(
            QUESTIONS[0], clarification=asked([COOK] if a1 else [WAITER], COOK if a1 else None)
        ),
        result_of(
            QUESTIONS[1], clarification=asked([COOK] if a2 else [WAITER], COOK if a2 else None)
        ),
        result_of(QUESTIONS[2], confirmation=_confirmation(d)),
        result_of(
            QUESTIONS[3],
            candidates=[
                {
                    "cv_id": "x",
                    "suggested": [{"uri": u} for u in (S1, S2)[:extracted]],
                    "rows": [],
                    "unread_lines": list(range(unread)),
                }
            ],
        ),
    ]
    backend = changes.get("backend", "ollama")  # the runner records the run's backend
    results = [r.model_copy(update={"source": backend}) for r in results]
    return measure(QUESTIONS, results, run=run_record(run_id=run_id, **changes))


def _row(comparison, key: str, category: str):  # type: ignore[no-untyped-def]
    return next(r for r in comparison.rows if r.key == key and r.category == category)


# --- AC-6 ---------------------------------------------------------------------------------------


def test_ac6_every_metric_of_every_category_is_its_own_row_with_the_difference() -> None:
    base = _run("base-1", a1=True, a2=False, d=True)
    candidate = _run("cand", a1=True, a2=True, d=True)

    comparison = compare_runs(base, candidate)

    row = _row(comparison, "occupation.hit1", "A")
    assert (row.base.k, row.candidate.k, row.difference, row.direction) == (1, 2, 0.5, "better")
    assert _row(comparison, "coverage.exact", "D").direction == "same"
    categories = {(r.key, r.category) for r in comparison.rows}
    assert ("router.intent", "A") in categories and ("router.intent", "D") in categories
    assert comparison.verdict == "improvement"


def test_ac6_a_gain_and_a_loss_in_two_categories_is_a_regression() -> None:
    base = _run("base-1", a1=True, a2=False, d=True)
    candidate = _run("cand", a1=True, a2=True, d=False)

    comparison = compare_runs(base, candidate)

    assert _row(comparison, "occupation.hit1", "A").direction == "better"
    assert _row(comparison, "coverage.exact", "D").direction == "worse"
    assert comparison.verdict == "regression"


def test_ac6_a_loss_alone_is_a_regression_and_no_change_is_unchanged() -> None:
    base = _run("base-1", a1=True, a2=True, d=True)

    assert compare_runs(base, _run("c", a1=False, a2=True, d=True)).verdict == "regression"
    assert compare_runs(base, _run("c", a1=True, a2=True, d=True)).verdict == "unchanged"


def test_ac6_for_a_metric_where_less_is_better_a_rise_is_worse() -> None:
    base = _run("base-1", a1=True, a2=True, d=True, unread=0)
    candidate = _run("c", a1=True, a2=True, d=True, unread=3)

    row = _row(compare_runs(base, candidate), "extraction.unread_lines", "C")

    assert (row.base.value, row.candidate.value, row.direction) == (0, 3, "worse")


def test_ac6_a_metric_without_data_in_one_run_is_not_comparable() -> None:
    base = _run("base-1", a1=True, a2=True, d=True, extracted=0)
    candidate = _run("c", a1=True, a2=True, d=True, extracted=1)

    row = _row(compare_runs(base, candidate), "extraction.precision", "C")

    assert (row.difference, row.direction) == (None, "not_comparable")


def test_ac6_the_difference_is_significant_only_when_the_intervals_are_apart() -> None:
    few = _run("b", a1=True, a2=False, d=True)
    other = _run("c", a1=True, a2=True, d=True)

    assert not _row(compare_runs(few, other), "occupation.hit1", "A").significant


def test_ac6_two_runs_with_separate_intervals_are_flagged_significant() -> None:
    questions = [job_question(f"A{i}") for i in range(1, 5)]
    good = [result_of(q, clarification=asked([COOK], COOK)) for q in questions]
    bad = [result_of(q, clarification=asked([WAITER], None)) for q in questions]
    for_good = measure(questions, good, run=run_record(run_id="good"))
    for_bad = measure(questions, bad, run=run_record(run_id="bad"))

    row = _row(compare_runs(for_good, for_bad), "occupation.hit1", "A")

    assert row.significant is True  # 4/4 is [51,0; 100] and 0/4 is [0; 49,0]


def test_ac6_a_difference_in_the_setup_is_named() -> None:
    base = _run("base-1", a1=True, a2=True, d=True)
    candidate = _run("c", a1=True, a2=True, d=True, seed=7, pinned_digest="sha256:másik")

    differences = compare_runs(base, candidate).differences

    assert "seed: 42 -> 7" in differences
    assert any("digest" in item for item in differences)
    assert compare_runs(base, _run("c", a1=True, a2=True, d=True)).differences == []


def test_ac6_a_run_that_is_no_measurement_cannot_be_compared() -> None:
    good = _run("base-1", a1=True, a2=True, d=True)
    mock = _run("m", a1=True, a2=True, d=True, backend="mock")

    with pytest.raises(NotAMeasurement, match="NEM mérés"):
        compare_runs(good, mock)
    with pytest.raises(NotAMeasurement):
        compare_runs(mock, good)


# --- AC-7 ---------------------------------------------------------------------------------------


def test_ac7_three_runs_keep_their_three_values_per_question_and_say_same_or_different() -> None:
    runs = [
        _run("r1", a1=True, a2=True, d=True),
        _run("r2", a1=False, a2=True, d=True),
        _run("r3", a1=True, a2=True, d=True),
    ]

    rows = {(r.question_id, r.key): r for r in agreement(runs)}

    first = rows[("A1", "occupation.hit1")]
    assert [value.k for value in first.values if value is not None] == [1, 0, 1]
    assert first.same is False
    assert rows[("A2", "occupation.hit1")].same is True
    assert [v.n for v in rows[("A2", "occupation.hit1")].values if v is not None] == [1, 1, 1]


def test_ac7_a_question_that_is_missing_in_one_run_is_not_the_same() -> None:
    full = _run("r1", a1=True, a2=True, d=True)
    partial = measure(QUESTIONS[:1], [result_of(QUESTIONS[0], clarification=asked([COOK], COOK))])

    rows = {(r.question_id, r.key): r for r in agreement([full, partial])}

    row = rows[("A2", "occupation.hit1")]
    assert row.values[1] is None and row.same is False
    assert rows[("A1", "occupation.hit1")].same is True


def test_ac7_equal_totals_with_different_questions_still_differ() -> None:
    swapped_a = _run("r1", a1=True, a2=False, d=True)
    swapped_b = _run("r2", a1=False, a2=True, d=True)

    rows = {(r.question_id, r.key): r.same for r in agreement([swapped_a, swapped_b])}

    assert rows[("A1", "occupation.hit1")] is False and rows[("A2", "occupation.hit1")] is False
    assert swapped_a.metric("occupation.hit1", "A") == swapped_b.metric("occupation.hit1", "A")


def test_ac6_a_marked_baseline_is_refused_by_the_comparison_even_when_the_intervals_overlap() -> (
    None
):
    mock = _run("m", a1=True, a2=True, d=True, backend="mock")

    with pytest.raises(NotAMeasurement, match="m"):
        compare_runs(mock, mock)
