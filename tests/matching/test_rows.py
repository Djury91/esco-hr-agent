"""T-18 AC-3 to AC-6, AC-13: the three-state rows of one CV for one occupation.

The mentions are built by hand (the verdicts and candidates are the input of `build_rows`), so
each state rule is tested on its own. Cook skills: essential 0001-0006, optional 0007-0009;
0010 belongs to the waiter only; 0002 belongs to the cook and the waiter.
"""

from collections.abc import Sequence

import pytest
from support.esco import (
    COOK,
    COOK_ESSENTIAL,
    COOK_OPTIONAL,
    SKILL_FALLBACK,
    SKILL_FALLBACK_LABEL,
    WAITER,
)
from support.matching import (
    HEADER_LINE,
    INJECTION_LINE,
    NOT_IN_CATALOGUE,
    OTHER_CV_ID,
    SHARED,
    Origin,
    State,
    ambiguous_mention,
    cv,
    exact_mention,
    has,
    has_not,
    insufficient_mention,
    occupation_ref,
    skill,
)

from esco_hr_agent.domain import Confirmation, Mention, SkillRow
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.extraction.rows import InvalidConfirmation, build_rows

T = COOK_ESSENTIAL[0]  # the skill whose state the table cases look at
U = COOK_ESSENTIAL[1]
V = COOK_ESSENTIAL[2]
FOREIGN = skill(10)  # a skill of the waiter, not of the cook
COOK_ALL = (*COOK_ESSENTIAL, *COOK_OPTIONAL)


def rows_of(
    catalogue: Catalogue,
    mentions: Sequence[Mention] = (),
    confirmations: Sequence[Confirmation] = (),
    occupation: str = COOK,
) -> tuple[SkillRow, ...]:
    """`build_rows` for the test CV."""
    return build_rows(
        cv(),
        tuple(mentions),
        occupation_ref(catalogue, occupation),
        tuple(confirmations),
        catalogue,
    )


def row_of(rows: Sequence[SkillRow], uri: str) -> SkillRow:
    """The one row of `uri`."""
    (found,) = [row for row in rows if row.uri == uri]
    return found


# --- AC-3: one row per skill of the occupation --------------------------------------------------


def test_ac3_one_row_per_skill_essentials_first(esco_catalogue: Catalogue) -> None:
    rows = rows_of(esco_catalogue)

    assert [row.uri for row in rows] == list(COOK_ALL)
    assert [row.required for row in rows] == [True] * 6 + [False] * 3


def test_ac3_without_any_evidence_every_row_is_not_found(esco_catalogue: Catalogue) -> None:
    rows = rows_of(esco_catalogue)

    assert {(row.state, row.origin, row.evidence_lines) for row in rows} == {
        ("not_found", None, ())
    }


def test_ac3_catalogue_order_not_uri_order_not_state_order(esco_catalogue: Catalogue) -> None:
    # the waiter's essential skills are 0010 0011 0012 0002 0014 0016 0025, optional 0009 0007 0015
    waiter = occupation_ref(esco_catalogue, WAITER)
    mentions = [ambiguous_mention(4, skill(9)), exact_mention(5, skill(25))]  # states mixed up

    rows = rows_of(esco_catalogue, mentions, [has(skill(15), 6, occupation=WAITER)], WAITER)

    assert [row.uri for row in rows] == [*waiter.essential_skills, *waiter.optional_skills]
    assert [row.uri for row in rows][3] == SHARED  # not sorted by URI
    assert [row.required for row in rows] == [True] * 7 + [False] * 3


def test_ac3_name_and_language_of_each_row_come_from_the_catalogue(
    esco_catalogue: Catalogue,
) -> None:
    rows = rows_of(esco_catalogue)

    for row in rows:
        assert (row.label, row.lang) == esco_catalogue.display_name(row.uri)
    fallback = row_of(rows, SKILL_FALLBACK)  # no Hungarian text: the English label, marked "en"
    assert (fallback.label, fallback.lang) == (SKILL_FALLBACK_LABEL, "en")
    assert row_of(rows, T).lang == "hu"


def test_ac3_inputs_are_left_alone(esco_catalogue: Catalogue) -> None:
    masked = cv()
    lines_before = dict(masked.lines)
    mentions = (ambiguous_mention(5, U, T), exact_mention(3, V))
    decisions = (has(T, 4), has_not(U))

    build_rows(masked, mentions, occupation_ref(esco_catalogue, COOK), decisions, esco_catalogue)

    assert masked.lines == lines_before
    assert [m.line for m in mentions] == [5, 3]
    assert [c.skill_uri for c in decisions] == [T, U]


# --- AC-4: the state rules, one table -----------------------------------------------------------

Expected = tuple[State, Origin, tuple[int, ...]]

STATE_CASES = [
    pytest.param((), (), ("not_found", None, ()), id="no mention, no decision"),
    pytest.param((exact_mention(3, T),), (), ("confirmed", "exact", (3,)), id="exact"),
    pytest.param(
        (exact_mention(6, T), exact_mention(3, T), exact_mention(3, T)),
        (),
        ("confirmed", "exact", (3, 6)),
        id="exact evidence: ascending and without repeats",
    ),
    pytest.param(
        (exact_mention(3, T), ambiguous_mention(5, T)),
        (),
        ("confirmed", "exact", (3,)),
        id="exact beats an offer; the offer's line is not evidence",
    ),
    pytest.param(
        (ambiguous_mention(4, U, V, skill(4), skill(5), T),),
        (),
        ("pending", None, (4,)),
        id="offered as the fifth candidate",
    ),
    pytest.param(
        (ambiguous_mention(9, T), ambiguous_mention(4, U, T), ambiguous_mention(4, T)),
        (),
        ("pending", None, (4, 9)),
        id="pending evidence: every offering line, ascending, no repeats",
    ),
    pytest.param(
        (exact_mention(3, U, T),),
        (),
        ("not_found", None, ()),
        id="the other hits of an exact mention create no pending row",
    ),
    pytest.param(
        (exact_mention(3, U, T), ambiguous_mention(5, T)),
        (),
        ("pending", None, (5,)),
        id="an exact mention's other hit is not an offer: only the real offer counts",
    ),
    pytest.param(
        (insufficient_mention(3, T),),
        (),
        ("not_found", None, ()),
        id="an insufficient mention offers nothing, whatever it carries",
    ),
    pytest.param(
        (ambiguous_mention(4, T),),
        (has(T, 7),),
        ("confirmed", "user", (7,)),
        id="pending + has: the user's line, not the offered one",
    ),
    pytest.param((), (has(T, 7),), ("confirmed", "user", (7,)), id="not found + has"),
    pytest.param(
        (exact_mention(3, T),),
        (has(T, 9),),
        ("confirmed", "user", (9,)),
        id="exact + has: the human decision is the origin",
    ),
    pytest.param(
        (ambiguous_mention(4, T),), (has_not(T),), ("not_found", None, ()), id="pending + has_not"
    ),
    pytest.param(
        (exact_mention(3, T),),
        (has_not(T),),
        ("not_found", None, ()),
        id="exact + has_not: the human wins over the code",
    ),
    pytest.param((), (has_not(T),), ("not_found", None, ()), id="not found + has_not"),
    pytest.param(
        (),
        (has(T, 5), has(T, 8)),
        ("confirmed", "user", (8,)),
        id="the last of two has decisions counts",
    ),
    pytest.param(
        (exact_mention(3, T),),
        (has(T, 5), has_not(T)),
        ("not_found", None, ()),
        id="has, then has_not: the last counts",
    ),
    pytest.param(
        (ambiguous_mention(4, T),),
        (has_not(T), has(T, 5)),
        ("confirmed", "user", (5,)),
        id="has_not, then has: the last counts",
    ),
    pytest.param(
        (),
        (has(T, INJECTION_LINE),),
        ("confirmed", "user", (INJECTION_LINE,)),
        id="a line marked as an injection may be chosen (DESIGN 11.3)",
    ),
    pytest.param(
        (),
        (has(T, HEADER_LINE),),
        ("confirmed", "user", (HEADER_LINE,)),
        id="any existing line may be chosen",
    ),
    pytest.param(
        (ambiguous_mention(4, T),),
        (has_not(U), has(V, 5)),
        ("pending", None, (4,)),
        id="decisions on other skills do not touch this one",
    ),
]


@pytest.mark.parametrize(("mentions", "confirmations", "expected"), STATE_CASES)
def test_ac4_state_rule(
    esco_catalogue: Catalogue,
    mentions: tuple[Mention, ...],
    confirmations: tuple[Confirmation, ...],
    expected: Expected,
) -> None:
    row = row_of(rows_of(esco_catalogue, mentions, confirmations), T)

    assert (row.state, row.origin, row.evidence_lines) == expected


def test_ac4_an_exact_mention_gives_its_own_skill_only(esco_catalogue: Catalogue) -> None:
    rows = rows_of(esco_catalogue, [exact_mention(3, T, U, V, COOK_OPTIONAL[0])])

    assert {row.uri: row.state for row in rows if row.state != "not_found"} == {T: "confirmed"}


def test_ac4_an_ambiguous_mention_offers_every_candidate(esco_catalogue: Catalogue) -> None:
    rows = rows_of(esco_catalogue, [ambiguous_mention(4, U, COOK_OPTIONAL[1], V)])

    assert {
        row.uri: (row.state, row.evidence_lines) for row in rows if row.state != "not_found"
    } == {
        U: ("pending", (4,)),
        COOK_OPTIONAL[1]: ("pending", (4,)),
        V: ("pending", (4,)),
    }


def test_ac4_no_offered_candidate_is_dropped_however_long_the_list_is(
    esco_catalogue: Catalogue,
) -> None:
    # the search sets the length of the list; a second limit here would turn an offer into a gap
    rows = rows_of(esco_catalogue, [ambiguous_mention(4, *COOK_ALL)])

    assert {row.state for row in rows} == {"pending"}


def test_ac4_optional_skills_follow_the_same_rules(esco_catalogue: Catalogue) -> None:
    o1, o2, o3 = COOK_OPTIONAL
    rows = rows_of(
        esco_catalogue,
        [exact_mention(3, o1), ambiguous_mention(4, o2)],
        [has(o3, 6)],
    )

    assert [(row.state, row.origin, row.required) for row in rows[6:]] == [
        ("confirmed", "exact", False),
        ("pending", None, False),
        ("confirmed", "user", False),
    ]


def test_ac4_decision_for_another_cv_or_occupation_has_no_effect(
    esco_catalogue: Catalogue,
) -> None:
    # SHARED belongs to the cook and the waiter: these decisions are valid, but not for this pair
    mentions = [exact_mention(3, SHARED), ambiguous_mention(4, V)]
    other = [
        has_not(SHARED, cv_id=OTHER_CV_ID),  # another candidate's decision
        has_not(SHARED, occupation=WAITER),  # another occupation's decision
        has(V, 6, cv_id=OTHER_CV_ID),
        has(V, 6, occupation=WAITER),
    ]

    rows = rows_of(esco_catalogue, mentions, other)

    assert (row_of(rows, SHARED).state, row_of(rows, SHARED).origin) == ("confirmed", "exact")
    assert (row_of(rows, V).state, row_of(rows, V).evidence_lines) == ("pending", (4,))
    assert rows == rows_of(esco_catalogue, mentions)


def test_ac4_a_decision_that_matches_cv_and_occupation_does_count(
    esco_catalogue: Catalogue,
) -> None:
    # the same decisions, now for this CV and this occupation: the opposite outcome
    rows = rows_of(
        esco_catalogue,
        [exact_mention(3, SHARED), ambiguous_mention(4, V)],
        [has_not(SHARED), has(V, 6)],
    )

    assert row_of(rows, SHARED).state == "not_found"
    assert (row_of(rows, V).state, row_of(rows, V).evidence_lines) == ("confirmed", (6,))


# --- AC-5 (negative): nothing outside the occupation, nothing from an insufficient mention ------


def test_ac5_an_insufficient_mention_changes_nothing(esco_catalogue: Catalogue) -> None:
    base = [exact_mention(3, T), ambiguous_mention(4, U)]

    with_insufficient = rows_of(
        esco_catalogue, [*base, insufficient_mention(5), insufficient_mention(6, V, FOREIGN)]
    )

    assert with_insufficient == rows_of(esco_catalogue, base)


def test_ac5_a_skill_outside_the_occupation_never_becomes_a_row(esco_catalogue: Catalogue) -> None:
    mentions = [
        ambiguous_mention(4, FOREIGN, U, NOT_IN_CATALOGUE),  # offered, but not the cook's
        exact_mention(5, skill(11)),  # an exact hit that is not a cook skill
    ]

    rows = rows_of(esco_catalogue, mentions)

    assert [row.uri for row in rows] == list(COOK_ALL)
    assert row_of(rows, U).state == "pending"
    assert {row.state for row in rows if row.uri != U} == {"not_found"}


# --- AC-6 (negative): a has_not decision lasts ---------------------------------------------------


@pytest.mark.parametrize("offers", [1, 2, 5])
def test_ac6_has_not_stays_however_many_mentions_offer_the_skill_again(
    esco_catalogue: Catalogue, offers: int
) -> None:
    mentions = [ambiguous_mention(2 + number, T, U) for number in range(offers)]

    rows = rows_of(esco_catalogue, mentions, [has_not(T)])

    assert (row_of(rows, T).state, row_of(rows, T).evidence_lines) == ("not_found", ())
    assert row_of(rows, U).state == "pending"  # the other offered skill is not affected


def test_ac6_has_not_stays_when_a_later_mention_is_exact(esco_catalogue: Catalogue) -> None:
    rows = rows_of(esco_catalogue, [exact_mention(3, T), exact_mention(6, T)], [has_not(T)])

    assert row_of(rows, T).state == "not_found"


def test_ac6_the_decision_is_kept_by_cv_occupation_and_skill(esco_catalogue: Catalogue) -> None:
    decision = [has_not(SHARED)]
    mentions = [ambiguous_mention(4, SHARED)]

    cook_rows = rows_of(esco_catalogue, mentions, decision)
    waiter_rows = rows_of(esco_catalogue, mentions, decision, WAITER)  # decision was for the cook

    assert row_of(cook_rows, SHARED).state == "not_found"
    assert row_of(waiter_rows, SHARED).state == "pending"


# --- AC-13: a `has` decision must name a real line of a real skill of the occupation ------------


@pytest.mark.parametrize("line", [None, 99, 0, -1, 13])
def test_ac13_has_without_a_real_line_is_refused(
    esco_catalogue: Catalogue, line: int | None
) -> None:
    with pytest.raises(InvalidConfirmation):
        rows_of(esco_catalogue, [], [has(T, line)])


@pytest.mark.parametrize("skill_uri", [FOREIGN, NOT_IN_CATALOGUE, COOK])
def test_ac13_has_for_a_skill_that_is_not_the_occupations_is_refused(
    esco_catalogue: Catalogue, skill_uri: str
) -> None:
    with pytest.raises(InvalidConfirmation):
        rows_of(esco_catalogue, [], [has(skill_uri, 3)])


def test_ac13_one_bad_decision_refuses_the_whole_batch(esco_catalogue: Catalogue) -> None:
    with pytest.raises(InvalidConfirmation):
        rows_of(esco_catalogue, [], [has(T, 3), has(U, 99), has(V, 4)])


def test_ac13_has_not_needs_no_line(esco_catalogue: Catalogue) -> None:
    rows = rows_of(esco_catalogue, [exact_mention(3, T)], [has_not(T)])

    assert row_of(rows, T).state == "not_found"


def test_ac13_has_not_for_a_skill_that_is_not_the_occupations_has_no_effect(
    esco_catalogue: Catalogue,
) -> None:
    mentions = [exact_mention(3, T), ambiguous_mention(4, U)]

    rows = rows_of(esco_catalogue, mentions, [has_not(FOREIGN), has_not(NOT_IN_CATALOGUE)])

    assert rows == rows_of(esco_catalogue, mentions)


def test_ac13_a_decision_for_another_cv_is_not_checked_against_this_one(
    esco_catalogue: Catalogue,
) -> None:
    # line 99 does not exist in this CV, but the decision belongs to another candidate
    rows = rows_of(esco_catalogue, [], [has(T, 99, cv_id=OTHER_CV_ID)])

    assert rows == rows_of(esco_catalogue)
