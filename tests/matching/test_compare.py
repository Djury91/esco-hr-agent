"""T-18 AC-11, AC-12: the comparison of candidates by essential coverage, nothing else.

No comparison exists with fewer than two candidates or while any candidate has no coverage
(DESIGN 11.3). Equal coverage is a tie: same rank, upload order kept, the next rank skips.
"""

from collections.abc import Sequence

import pytest
from support.matching import skill

from esco_hr_agent.domain import Comparison, ComparisonRow, SkillGapResult, candidate_alias
from esco_hr_agent.tools.compare import CandidateGap, compare_candidates


def candidate(position: int, coverage: float | None, **gap_fields: tuple[str, ...]) -> CandidateGap:
    """The candidate at upload position `position`; `cv_<position>` is its id."""
    return CandidateGap(
        cv_id=f"cv_{position}",
        alias=candidate_alias(position),
        gap=SkillGapResult(essential_coverage=coverage, **gap_fields),
    )


def upload(coverages: Sequence[float]) -> list[CandidateGap]:
    """Candidates in upload order with the given coverages."""
    return [candidate(position, value) for position, value in enumerate(coverages)]


def table(gaps: Sequence[CandidateGap]) -> Comparison:
    """The comparison, which must exist."""
    result = compare_candidates(gaps)
    assert result is not None
    return result


# --- AC-11: order, ties, ranks ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("coverages", "order", "ranks", "tied"),
    [
        pytest.param([0.4, 0.9, 0.6], [1, 2, 0], [1, 2, 3], [False] * 3, id="descending"),
        pytest.param([0.2, 0.5], [1, 0], [1, 2], [False, False], id="two candidates"),
        pytest.param([0.0, 1.0], [1, 0], [1, 2], [False, False], id="zero and full"),
        pytest.param([0.8, 0.8, 0.5], [0, 1, 2], [1, 1, 3], [True, True, False], id="1, 1, 3"),
        pytest.param([0.5, 0.8, 0.8], [1, 2, 0], [1, 1, 3], [True, True, False], id="tie on top"),
        pytest.param([0.8, 0.5, 0.5], [0, 1, 2], [1, 2, 2], [False, True, True], id="tie below"),
        pytest.param(
            [0.8, 0.5, 0.5, 0.2],
            [0, 1, 2, 3],
            [1, 2, 2, 4],
            [False, True, True, False],
            id="1, 2, 2, 4",
        ),
        pytest.param([0.3, 0.3, 0.3], [0, 1, 2], [1, 1, 1], [True] * 3, id="all tied"),
        pytest.param(
            [0.667, 0.667, 1.0, 0.667, 0.1],
            [2, 0, 1, 3, 4],
            [1, 2, 2, 2, 5],
            [False, True, True, True, False],
            id="three-way tie keeps the upload order",
        ),
    ],
)
def test_ac11_order_ranks_and_ties(
    coverages: list[float], order: list[int], ranks: list[int], tied: list[bool]
) -> None:
    result = table(upload(coverages))

    assert [row.cv_id for row in result.rows] == [f"cv_{position}" for position in order]
    assert [row.rank for row in result.rows] == ranks
    assert [row.tied for row in result.rows] == tied


def test_ac11_a_row_carries_the_candidate_and_its_coverage() -> None:
    result = table([candidate(0, 0.25), candidate(1, 0.75)])

    assert result.rows == (
        ComparisonRow(cv_id="cv_1", alias="B jelölt", coverage=0.75, rank=1, tied=False),
        ComparisonRow(cv_id="cv_0", alias="A jelölt", coverage=0.25, rank=2, tied=False),
    )


def test_ac11_accepts_a_tuple_as_well_as_a_list() -> None:
    gaps = tuple(upload([0.2, 0.9]))

    assert [row.cv_id for row in table(gaps).rows] == ["cv_1", "cv_0"]


def test_ac11_optional_skills_do_not_decide() -> None:
    plenty = tuple(skill(number) for number in (7, 8, 9))
    equal = [
        candidate(0, 0.5),
        candidate(1, 0.5, optional_matched=plenty),
    ]
    behind = [
        candidate(0, 0.5, optional_matched=plenty),
        candidate(1, 0.6),
    ]

    tied_rows = table(equal).rows
    ordered_rows = table(behind).rows

    assert [(row.cv_id, row.rank, row.tied) for row in tied_rows] == [
        ("cv_0", 1, True),
        ("cv_1", 1, True),
    ]
    assert [(row.cv_id, row.rank) for row in ordered_rows] == [("cv_1", 1), ("cv_0", 2)]
    assert [row.coverage for row in ordered_rows] == [0.6, 0.5]  # the essential coverage itself


# --- AC-11 (negative): no comparison ------------------------------------------------------------


def test_ac11_no_comparison_without_two_candidates() -> None:
    assert compare_candidates([]) is None
    assert compare_candidates(upload([0.9])) is None


def test_ac11_a_pending_essential_skill_of_any_candidate_means_no_comparison() -> None:
    waiting = CandidateGap(
        cv_id="cv_1",
        alias="B jelölt",
        gap=SkillGapResult(essential_pending=(skill(3),), essential_coverage=None),
    )

    assert compare_candidates([candidate(0, 0.9), waiting]) is None
    assert compare_candidates([candidate(0, 0.9), waiting, candidate(2, 0.5)]) is None
    assert compare_candidates([waiting, candidate(0, 0.9)]) is None


def test_ac11_a_missing_gap_means_no_comparison() -> None:
    nothing = CandidateGap(cv_id="cv_1", alias="B jelölt", gap=None)

    assert compare_candidates([candidate(0, 0.9), nothing]) is None
    assert compare_candidates([nothing, candidate(0, 0.9), candidate(2, 0.5)]) is None


def test_ac11_no_coverage_without_a_pending_skill_still_means_no_comparison() -> None:
    # an occupation without essential skills gives `None`, and nobody can be ranked on it
    assert compare_candidates([candidate(0, 0.9), candidate(1, None)]) is None


def test_ac11_a_coverage_of_zero_is_a_number_and_allows_the_comparison() -> None:
    result = table([candidate(0, 0.9), candidate(1, 0.0)])

    assert [(row.cv_id, row.coverage) for row in result.rows] == [("cv_0", 0.9), ("cv_1", 0.0)]


# --- AC-12 (negative): upload order stays, no extra score ---------------------------------------


def test_ac12_the_input_is_not_reordered_or_changed() -> None:
    gaps = upload([0.2, 0.9, 0.2, 0.5])
    snapshot = [(gap.cv_id, gap.alias, gap.gap) for gap in gaps]
    first = gaps[0]

    result = table(gaps)

    assert [(gap.cv_id, gap.alias, gap.gap) for gap in gaps] == snapshot
    assert gaps[0] is first
    assert [row.cv_id for row in result.rows] == ["cv_1", "cv_3", "cv_0", "cv_2"]


def test_ac12_the_same_input_gives_the_same_comparison() -> None:
    gaps = upload([0.5, 0.5, 0.9])

    assert table(gaps) == table(gaps)
    assert table(gaps) == table(list(gaps))


def test_ac12_there_is_no_score_but_the_essential_coverage() -> None:
    result = table(
        [
            candidate(0, 0.5, optional_matched=(skill(7),)),
            candidate(1, 0.5, optional_not_found=(skill(7),)),
        ]
    )

    assert set(Comparison.model_fields) == {"rows"}
    assert set(ComparisonRow.model_fields) == {"cv_id", "alias", "coverage", "rank", "tied"}
    assert [row.coverage for row in result.rows] == [0.5, 0.5]  # not mixed with optional skills
