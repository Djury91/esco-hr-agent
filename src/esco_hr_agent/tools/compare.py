"""The comparison of candidates by essential coverage and nothing else (T-18, DESIGN 7, 11.3)."""

from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict

from esco_hr_agent.domain import Comparison, ComparisonRow, SkillGapResult


class CandidateGap(BaseModel):
    """One candidate and its gap; `gap` is `None` when the candidate was not assessed."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    cv_id: str
    alias: str
    gap: SkillGapResult | None


def compare_candidates(gaps: Sequence[CandidateGap]) -> Comparison | None:
    """Rank by essential coverage, highest first; equal coverage is a tie and keeps upload order.

    There is no comparison for fewer than two candidates or when any coverage is missing.
    """
    coverages = [_coverage(item) for item in gaps]
    if len(gaps) < 2 or any(value is None for value in coverages):
        return None
    scored = [
        (item, value) for item, value in zip(gaps, coverages, strict=True) if value is not None
    ]
    ordered = sorted(scored, key=lambda pair: -pair[1])
    return Comparison(rows=tuple(_row(item, value, scored) for item, value in ordered))


def _coverage(item: CandidateGap) -> float | None:
    return None if item.gap is None else item.gap.essential_coverage


def _row(
    item: CandidateGap, value: float, scored: Sequence[tuple[CandidateGap, float]]
) -> ComparisonRow:
    """The rank is one plus the number of better candidates, so ties share it and skip."""
    better = sum(1 for _, other in scored if other > value)
    equal = sum(1 for _, other in scored if other == value)
    return ComparisonRow(
        cv_id=item.cv_id, alias=item.alias, coverage=value, rank=better + 1, tied=equal > 1
    )
