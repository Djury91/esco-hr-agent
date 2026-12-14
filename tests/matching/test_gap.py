"""T-18 AC-7 to AC-10, AC-14: the skill gap and the coverage are computed by code.

The central guarantee: a coverage number exists only when no essential skill is pending, and a
pending skill is never a gap. The last test runs the whole chain (mentions, rows, gap,
confirmations, gap again) with the real search over a scripted retriever.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from support.esco import COOK, COOK_ESSENTIAL, COOK_OPTIONAL, WAITER
from support.matching import (
    BIG8,
    NO_ESSENTIAL,
    NOT_IN_CATALOGUE,
    SHARED,
    State,
    cv,
    exact_mention,
    extended_catalogue,
    has,
    has_not,
    occupation_ref,
    skill,
)
from support.rag import STRONG, WEAK, found, make_rig

from esco_hr_agent.domain import CandidateAssessment, SkillGapResult, SkillRow
from esco_hr_agent.esco.catalogue import Catalogue, UnknownUri
from esco_hr_agent.extraction.normalise import normalise_mentions
from esco_hr_agent.extraction.rows import build_rows
from esco_hr_agent.extraction.schemas import (
    ExtractedMention,
    ExtractionResult,
    ExtractionStatus,
)
from esco_hr_agent.tools.compare import CandidateGap, compare_candidates
from esco_hr_agent.tools.skill_gap import fully_read, gap_of_rows, skill_gap

FOREIGN = skill(10)  # a waiter skill, not a cook skill


@pytest.fixture
def wide(tmp_path: Path) -> Iterator[Catalogue]:
    """The mini catalogue plus an occupation with 8 essential skills and one with none."""
    with extended_catalogue(tmp_path) as catalogue:
        yield catalogue


def buckets(result: SkillGapResult) -> dict[str, frozenset[str]]:
    """The six lists as sets; each list must also hold no URI twice."""
    out: dict[str, frozenset[str]] = {}
    for name in (
        "essential_matched",
        "essential_pending",
        "essential_not_found",
        "optional_matched",
        "optional_pending",
        "optional_not_found",
        "unknown_skills",
    ):
        values: tuple[str, ...] = getattr(result, name)
        assert len(values) == len(set(values)), f"{name} lists a URI twice"
        out[name] = frozenset(values)
    return out


# --- AC-7: the lists and the coverage, by hand --------------------------------------------------


@pytest.mark.parametrize(
    ("occupation", "confirmed", "expected"),
    [
        pytest.param(COOK, 0, 0.0, id="cook 0/6"),
        pytest.param(COOK, 1, 0.167, id="cook 1/6 is rounded, not cut"),
        pytest.param(COOK, 2, 0.333, id="cook 2/6"),
        pytest.param(COOK, 3, 0.5, id="cook 3/6"),
        pytest.param(COOK, 4, 0.667, id="cook 4/6 (2/3) is rounded up"),
        pytest.param(COOK, 5, 0.833, id="cook 5/6"),
        pytest.param(COOK, 6, 1.0, id="cook 6/6"),
        pytest.param(BIG8, 3, 0.375, id="3/8 by hand"),
        pytest.param(WAITER, 1, 0.143, id="waiter 1/7 is rounded up from 0.1428"),
        pytest.param(WAITER, 4, 0.571, id="waiter 4/7 is not rounded up to 0.572"),
    ],
)
def test_ac7_coverage_is_matched_over_all_essential_rounded_to_three_places(
    wide: Catalogue, occupation: str, confirmed: int, expected: float
) -> None:
    essential = occupation_ref(wide, occupation).essential_skills

    result = skill_gap(occupation, set(essential[:confirmed]), set(), wide)

    assert result.essential_coverage == expected
    assert len(result.essential_matched) == confirmed
    assert len(result.essential_not_found) == len(essential) - confirmed
    assert result.essential_pending == ()


def test_ac7_every_skill_is_in_exactly_one_list(wide: Catalogue) -> None:
    ess, opt = COOK_ESSENTIAL, COOK_OPTIONAL

    result = skill_gap(COOK, {ess[0], ess[1], opt[0]}, {ess[2], opt[1]}, wide)

    got = buckets(result)
    assert got["essential_matched"] == {ess[0], ess[1]}
    assert got["essential_pending"] == {ess[2]}
    assert got["essential_not_found"] == set(ess[3:])
    assert got["optional_matched"] == {opt[0]}
    assert got["optional_pending"] == {opt[1]}
    assert got["optional_not_found"] == {opt[2]}
    assert got["unknown_skills"] == frozenset()


def test_ac7_nothing_confirmed_nothing_pending_is_all_not_found_and_zero(wide: Catalogue) -> None:
    result = skill_gap(COOK, set(), set(), wide)

    assert isinstance(result, SkillGapResult)
    got = buckets(result)
    assert got["essential_not_found"] == set(COOK_ESSENTIAL)
    assert got["optional_not_found"] == set(COOK_OPTIONAL)
    assert result.essential_coverage == 0.0  # a number: nothing is pending, so it is known


def test_ac7_optional_skills_do_not_change_the_coverage(wide: Catalogue) -> None:
    few = skill_gap(COOK, set(COOK_ESSENTIAL[:3]), set(), wide)
    many = skill_gap(COOK, {*COOK_ESSENTIAL[:3], *COOK_OPTIONAL}, set(), wide)

    assert few.essential_coverage == many.essential_coverage == 0.5
    assert len(many.optional_matched) == 3


def test_ac7_every_list_follows_the_catalogue_order(wide: Catalogue) -> None:
    # the waiter's skills are not in the order of their URIs, so a sorted list would differ
    waiter = occupation_ref(wide, WAITER)
    essential, optional = waiter.essential_skills, waiter.optional_skills
    assert list(essential) != sorted(essential) and list(optional) != sorted(optional)

    matched = skill_gap(WAITER, {*essential, *optional}, set(), wide)
    pending = skill_gap(WAITER, set(), {*essential, *optional}, wide)
    missing = skill_gap(WAITER, set(), set(), wide)

    assert (matched.essential_matched, matched.optional_matched) == (essential, optional)
    assert (pending.essential_pending, pending.optional_pending) == (essential, optional)
    assert (missing.essential_not_found, missing.optional_not_found) == (essential, optional)


def test_ac9_unknown_skills_are_in_uri_order(wide: Catalogue) -> None:
    foreign = [skill(number) for number in (12, 10, 14, 11)]

    result = skill_gap(COOK, set(foreign[:2]), set(foreign[2:]), wide)

    assert result.unknown_skills == tuple(sorted(foreign))


def test_ac7_the_inputs_are_not_changed(wide: Catalogue) -> None:
    confirmed = {COOK_ESSENTIAL[0], FOREIGN}
    pending = {COOK_ESSENTIAL[1], FOREIGN}

    skill_gap(COOK, confirmed, pending, wide)

    assert confirmed == {COOK_ESSENTIAL[0], FOREIGN}
    assert pending == {COOK_ESSENTIAL[1], FOREIGN}


# --- AC-8 (negative, guarantee): no number while an essential skill is pending ------------------


def test_ac8_one_pending_essential_skill_means_no_coverage_even_if_all_others_are_confirmed(
    wide: Catalogue,
) -> None:
    result = skill_gap(COOK, set(COOK_ESSENTIAL[:5]), {COOK_ESSENTIAL[5]}, wide)

    assert result.essential_coverage is None
    assert result.essential_pending == (COOK_ESSENTIAL[5],)
    assert len(result.essential_matched) == 5


@pytest.mark.parametrize("pending_count", [1, 3, 6])
def test_ac8_a_pending_skill_is_never_a_gap(wide: Catalogue, pending_count: int) -> None:
    pending = set(COOK_ESSENTIAL[:pending_count])

    result = skill_gap(COOK, set(), pending, wide)

    got = buckets(result)
    assert result.essential_coverage is None
    assert got["essential_pending"] == pending
    assert got["essential_not_found"] == set(COOK_ESSENTIAL) - pending
    assert not got["essential_not_found"] & pending


def test_ac8_pending_optional_skills_do_not_block_the_coverage(wide: Catalogue) -> None:
    result = skill_gap(COOK, set(COOK_ESSENTIAL[:2]), set(COOK_OPTIONAL), wide)

    got = buckets(result)
    assert result.essential_coverage == 0.333
    assert got["optional_pending"] == set(COOK_OPTIONAL)
    assert got["optional_not_found"] == frozenset()  # pending is not "not found" here either


def test_ac8_a_uri_that_is_confirmed_and_pending_counts_as_confirmed(wide: Catalogue) -> None:
    both = set(COOK_ESSENTIAL[:2])

    result = skill_gap(COOK, both, both, wide)

    got = buckets(result)
    assert got["essential_matched"] == both
    assert got["essential_pending"] == frozenset()
    assert result.essential_coverage == 0.333  # nothing pending: the number exists


def test_ac8_an_unknown_pending_uri_does_not_block_the_coverage(wide: Catalogue) -> None:
    result = skill_gap(COOK, set(COOK_ESSENTIAL), {FOREIGN, NOT_IN_CATALOGUE}, wide)

    assert result.essential_pending == ()
    assert result.essential_coverage == 1.0


# --- AC-9 (negative): unknown occupation, foreign skills ----------------------------------------


@pytest.mark.parametrize(
    "occupation_uri",
    [
        pytest.param("http://data.europa.eu/esco/occupation/nincs-ilyen", id="not in catalogue"),
        pytest.param(COOK_ESSENTIAL[0], id="a skill URI is no occupation"),
        pytest.param("", id="empty"),
    ],
)
def test_ac9_unknown_occupation_is_an_error(wide: Catalogue, occupation_uri: str) -> None:
    with pytest.raises(UnknownUri):
        skill_gap(occupation_uri, set(), set(), wide)


def test_ac9_foreign_and_missing_skill_uris_are_left_out_and_named(wide: Catalogue) -> None:
    confirmed = {COOK_ESSENTIAL[0], FOREIGN, NOT_IN_CATALOGUE, COOK}  # COOK is an occupation
    pending = {COOK_ESSENTIAL[1], skill(11), FOREIGN}

    result = skill_gap(COOK, confirmed, pending, wide)

    got = buckets(result)
    assert got["unknown_skills"] == {FOREIGN, NOT_IN_CATALOGUE, COOK, skill(11)}
    assert got["essential_matched"] == {COOK_ESSENTIAL[0]}
    assert got["essential_pending"] == {COOK_ESSENTIAL[1]}
    assert got["optional_matched"] | got["optional_pending"] == frozenset()
    assert result.essential_coverage is None  # the one real pending skill


def test_ac9_foreign_uris_never_raise_the_coverage(wide: Catalogue) -> None:
    result = skill_gap(COOK, {*COOK_ESSENTIAL[:3], FOREIGN, skill(11), skill(12)}, set(), wide)

    assert result.essential_coverage == 0.5  # 3/6, not 6/6
    assert len(result.unknown_skills) == 3


def test_ac9_a_skill_of_another_occupation_is_unknown_only_for_this_one(wide: Catalogue) -> None:
    # SHARED belongs to the cook and the waiter, FOREIGN only to the waiter
    cook = skill_gap(COOK, {SHARED, FOREIGN}, set(), wide)
    waiter = skill_gap(WAITER, {SHARED, FOREIGN}, set(), wide)

    assert buckets(cook)["essential_matched"] == {SHARED}
    assert buckets(cook)["unknown_skills"] == {FOREIGN}
    assert buckets(waiter)["essential_matched"] == {SHARED, FOREIGN}
    assert waiter.unknown_skills == ()


# --- AC-10: an occupation without essential skills ----------------------------------------------


@pytest.mark.parametrize(
    ("confirmed", "pending"),
    [
        pytest.param(set(), set(), id="nothing"),
        pytest.param({skill(1)}, set(), id="an optional skill confirmed"),
        pytest.param(set(), {skill(2)}, id="an optional skill pending"),
        pytest.param({skill(1), skill(2)}, set(), id="all optional skills confirmed"),
    ],
)
def test_ac10_no_essential_skill_means_no_coverage_and_no_division(
    wide: Catalogue, confirmed: set[str], pending: set[str]
) -> None:
    result = skill_gap(NO_ESSENTIAL, confirmed, pending, wide)

    assert result.essential_coverage is None
    assert result.essential_matched == result.essential_pending == result.essential_not_found == ()
    got = buckets(result)
    assert got["optional_matched"] == confirmed
    assert got["optional_pending"] == pending - confirmed


# --- AC-14: the gap of the rows -----------------------------------------------------------------


def row(uri: str, state: State) -> SkillRow:
    """A row as `build_rows` makes it; the gap may look at the URI and the state only."""
    return SkillRow(uri=uri, label="címke", lang="hu", required=True, state=state)


def test_ac14_each_state_goes_to_its_own_list(wide: Catalogue) -> None:
    states: tuple[State, ...] = ("confirmed", "pending", "not_found") * 3
    rows = [row(uri, s) for uri, s in zip((*COOK_ESSENTIAL, *COOK_OPTIONAL), states, strict=True)]

    result = gap_of_rows(COOK, rows, wide, complete=True)

    ess, opt = COOK_ESSENTIAL, COOK_OPTIONAL
    assert result.essential_matched == (ess[0], ess[3])
    assert result.essential_pending == (ess[1], ess[4])
    assert result.essential_not_found == (ess[2], ess[5])
    assert (result.optional_matched, result.optional_pending, result.optional_not_found) == (
        (opt[0],),
        (opt[1],),
        (opt[2],),
    )
    assert result.unknown_skills == ()
    assert result.essential_coverage is None


def test_ac14_a_not_found_row_is_not_pending(wide: Catalogue) -> None:
    states: tuple[State, ...] = ("confirmed", "confirmed", *(("not_found",) * 4))
    rows = [row(uri, s) for uri, s in zip(COOK_ESSENTIAL, states, strict=True)]

    assert gap_of_rows(COOK, rows, wide, complete=True).essential_coverage == 0.333


def test_ac14_one_pending_row_means_no_coverage(wide: Catalogue) -> None:
    states: tuple[State, ...] = (*(("confirmed",) * 5), "pending")
    rows = [row(uri, s) for uri, s in zip(COOK_ESSENTIAL, states, strict=True)]

    assert gap_of_rows(COOK, rows, wide, complete=True).essential_coverage is None


def test_ac14_a_half_read_cv_has_no_coverage_but_keeps_its_lists(wide: Catalogue) -> None:
    """STATUS Q103: a skill on an unread line would look like a gap."""
    states: tuple[State, ...] = ("confirmed", "confirmed", *(("not_found",) * 4))
    rows = [row(uri, s) for uri, s in zip(COOK_ESSENTIAL, states, strict=True)]

    whole = gap_of_rows(COOK, rows, wide, complete=True)
    half = gap_of_rows(COOK, rows, wide, complete=False)

    assert (whole.essential_coverage, half.essential_coverage) == (0.333, None)
    assert half.model_copy(update={"essential_coverage": 0.333}) == whole


MENTION = ExtractedMention(line=3, text="a", hu_term="b", en_term="c")


@pytest.mark.parametrize(
    ("status", "unread", "mentions", "expected"),
    [
        pytest.param("ok", (), (MENTION,), True, id="read to the end"),
        pytest.param("ok", (9, 12), (MENTION,), False, id="lines left after the last call"),
        pytest.param("partial", (9,), (MENTION,), False, id="a continuation failed"),
        pytest.param("partial", (), (MENTION,), False, id="a failure alone is enough"),
        pytest.param("ok", (), (), False, id="not one skill in the whole CV"),
        pytest.param("llm_error", (), (), False, id="the model failed"),
        pytest.param("unreadable", (), (), False, id="nothing to read"),
    ],
)
def test_ac14_when_a_cv_counts_as_fully_read(
    status: ExtractionStatus,
    unread: tuple[int, ...],
    mentions: tuple[ExtractedMention, ...],
    expected: bool,
) -> None:
    extraction = ExtractionResult(
        status=status, mentions=mentions, unread_lines=unread, drops={}, calls=()
    )
    assessment = CandidateAssessment(
        cv_id="cv_a",
        alias="A jelölt",
        status=status,
        mentions=tuple(exact_mention(m.line, COOK_ESSENTIAL[0]) for m in mentions),
        unread_lines=unread,
    )

    assert fully_read(extraction) is expected
    assert fully_read(assessment) is expected  # T-24 recomputes from the stored assessment


# --- the chain ----------------------------------------------------------------------------------


async def test_chain_mentions_rows_gap_decisions_gap(esco_catalogue: Catalogue) -> None:
    s1, s2, s3, s4, s5, s6 = COOK_ESSENTIAL
    occupation = occupation_ref(esco_catalogue, COOK)
    masked = cv()
    extracted = [
        ExtractedMention(
            line=3, text="Receptek követése", hu_term="Receptek követése", en_term="follow recipes"
        ),
        ExtractedMention(line=4, text="b", hu_term="konyhai gépek", en_term="kitchen machines"),
        ExtractedMention(line=5, text="c", hu_term="ez semmi", en_term="nothing"),
    ]
    rig = make_rig(
        esco_catalogue,
        {
            "receptek követése": found(s5, s4, cos=STRONG),
            "konyhai gépek": found(s3, s6, cos=0.9),
            "ez semmi": found(s1, cos=WEAK),
        },
    )

    mentions = await normalise_mentions(extracted, occupation, rig.search)
    first_rows = build_rows(masked, mentions, occupation, (), esco_catalogue)

    assert [m.verdict for m in mentions] == ["exact", "ambiguous", "insufficient"]
    by_uri = {row.uri: row for row in first_rows}
    assert by_uri[s4].state == "confirmed" and by_uri[s4].origin == "exact"
    assert by_uri[s5].state == "not_found"  # the exact mention's other hit
    assert {by_uri[s3].state, by_uri[s6].state} == {"pending"}
    assert by_uri[s1].state == "not_found"  # only an insufficient mention named it

    before = gap_of_rows(COOK, first_rows, esco_catalogue, complete=True)
    assert before.essential_coverage is None  # two essential skills wait for a decision
    assert set(before.essential_pending) == {s3, s6}
    assert set(before.essential_not_found) == {s1, s2, s5}  # a pending skill is no gap

    decisions = (has(s3, 4), has_not(s6))
    second_rows = build_rows(masked, mentions, occupation, decisions, esco_catalogue)
    after = gap_of_rows(COOK, second_rows, esco_catalogue, complete=True)

    assert after.essential_pending == ()
    assert set(after.essential_matched) == {s4, s3}
    assert set(after.essential_not_found) == {s1, s2, s5, s6}
    assert after.essential_coverage == 0.333
    # the comparison needs a number from each candidate: now it exists
    other = SkillGapResult(essential_coverage=0.5)
    table = compare_candidates(
        [
            CandidateGap(cv_id="cv_a", alias="A jelölt", gap=after),
            CandidateGap(cv_id="cv_b", alias="B jelölt", gap=other),
        ]
    )
    assert table is not None
    assert [(row.cv_id, row.rank) for row in table.rows] == [("cv_b", 1), ("cv_a", 2)]
