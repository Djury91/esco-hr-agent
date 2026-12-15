"""Two runs side by side, per category, and the agreement of repeated runs (T-41, DESIGN 15.3).

A gain in one category that hides a loss in another is a regression, not a net improvement
(DESIGN 15.3, step 5): the verdict is `regression` as soon as one metric got worse. The three base
runs are not averaged: every question keeps its three values and is marked the same or different
(DESIGN 15.3, step 2), because the output of the model is not repeatable (STATUS Q81).
"""

from collections.abc import Sequence
from typing import Final, Literal

from pydantic import BaseModel

from esco_hr_agent.evaluation.metrics import Metric, NotAMeasurement, RunMetrics
from esco_hr_agent.evaluation.wilson import Tally

Direction = Literal["better", "worse", "same", "not_comparable"]
Verdict = Literal["regression", "improvement", "unchanged"]

_EPSILON: Final = 1e-9


class ComparisonRow(BaseModel):
    """One metric of one category in the two runs, the difference and whether it is a gain."""

    key: str
    category: str
    label: str
    base: Metric
    candidate: Metric
    difference: float | None
    direction: Direction
    significant: bool


class Comparison(BaseModel):
    base_run: str
    candidate_run: str
    rows: list[ComparisonRow]
    verdict: Verdict
    differences: list[str]


class AgreementRow(BaseModel):
    """One check of one question in every run: the values, apart, and whether they are equal."""

    question_id: str
    key: str
    values: list[Tally | None]
    same: bool


def _direction(base: Metric, candidate: Metric) -> tuple[float | None, Direction]:
    if base.value is None or candidate.value is None:
        return None, "not_comparable"
    difference = candidate.value - base.value
    if abs(difference) < _EPSILON:
        return difference, "same"
    gain = difference > 0 if base.higher_is_better else difference < 0
    return difference, "better" if gain else "worse"


def _apart(a: tuple[float, float] | None, b: tuple[float, float] | None) -> bool:
    """The two Wilson intervals do not overlap."""
    return a is not None and b is not None and (a[1] < b[0] or b[1] < a[0])


def _row(base: Metric, candidate: Metric) -> ComparisonRow:
    difference, direction = _direction(base, candidate)
    return ComparisonRow(
        key=base.key,
        category=base.category,
        label=base.label,
        base=base,
        candidate=candidate,
        difference=difference,
        direction=direction,
        significant=_apart(base.interval, candidate.interval),
    )


def _verdict(rows: Sequence[ComparisonRow]) -> Verdict:
    if any(row.direction == "worse" for row in rows):
        return "regression"
    return "improvement" if any(row.direction == "better" for row in rows) else "unchanged"


def _setup_differences(base: RunMetrics, candidate: RunMetrics) -> list[str]:
    """What differs between the two runs besides the change under test, one sentence each."""
    checks = {
        "seed": (base.seed, candidate.seed),
        "temperature": (base.temperature, candidate.temperature),
        "kinyerési gyorsítótár": (base.extraction_cache, candidate.extraction_cache),
        "megerősítési szabály": (base.confirmation_policy, candidate.confirmation_policy),
        "hardverprofil": (base.hardware_profile, candidate.hardware_profile),
        "modell digest": (base.pinned_digest, candidate.pinned_digest),
    }
    return [
        f"{name}: {a} -> {b}" if name != "hardverprofil" else "a hardverprofil eltér"
        for name, (a, b) in checks.items()
        if a != b
    ]


def compare_runs(base: RunMetrics, candidate: RunMetrics) -> Comparison:
    """Per metric and category: both values, the difference and the direction; and the verdict."""
    for run in (base, candidate):
        if run.not_a_measurement:
            raise NotAMeasurement(f"a(z) {run.run_id} futás {run.marking}: nem hasonlítható össze")
        if run.taints:
            raise NotAMeasurement(
                f"a(z) {run.run_id} futás szennyezett ({', '.join(run.taints)}): "
                "nem hasonlítható össze"
            )
    other = {(m.key, m.category): m for m in candidate.metrics}
    mine = {(m.key, m.category) for m in base.metrics}
    rows = [
        _row(metric, other.get((metric.key, metric.category)) or _absent(metric))
        for metric in base.metrics
    ]
    only_base = [
        f"{m.key} [{m.category}]" for m in base.metrics if (m.key, m.category) not in other
    ]
    only_candidate = [
        f"{m.key} [{m.category}]" for m in candidate.metrics if (m.key, m.category) not in mine
    ]
    differences = _setup_differences(base, candidate)
    if only_base:
        differences.append(f"csak az alapfutásban van mérőszám: {', '.join(only_base)}")
    if only_candidate:
        differences.append(
            f"csak a(z) {candidate.run_id} futásban van: {', '.join(only_candidate)}"
        )
    return Comparison(
        base_run=base.run_id,
        candidate_run=candidate.run_id,
        rows=rows,
        verdict=_verdict(rows),
        differences=differences,
    )


def _absent(metric: Metric) -> Metric:
    """The metric as the candidate has it when the candidate has none: no data, no value."""
    return metric.model_copy(
        update={"k": 0.0, "n": 0, "value": None, "interval": None, "status": "no_data"}
    )


def agreement(runs: Sequence[RunMetrics]) -> list[AgreementRow]:
    """Every question and check over the runs: the values of each run, and whether all agree."""
    tallies = [
        {(s.question_id, key): t for s in run.scores for key, t in s.tallies.items()}
        for run in runs
    ]
    names = sorted({name for run in tallies for name in run})
    rows: list[AgreementRow] = []
    for name in names:
        values = [run.get(name) for run in tallies]
        same = all(value is not None and value == values[0] for value in values)
        rows.append(AgreementRow(question_id=name[0], key=name[1], values=values, same=same))
    return rows
