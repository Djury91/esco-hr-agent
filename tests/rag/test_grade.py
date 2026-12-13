"""The pure `grade` function and the choice of `tau_low` (T-04, AC-3 to AC-5, AC-10)."""

from collections.abc import Sequence

import pytest

from esco_hr_agent.config import RagConstants
from esco_hr_agent.esco.models import Kind
from esco_hr_agent.rag.nodes import Grade, grade, tau_low_for
from esco_hr_agent.retrieval.base import Hit

OCCUPATION_TAU = 0.856
SKILL_TAU = 0.851
FILTERED_SKILL_TAU = 0.835


def h(uri: str, cos: float | None = 0.99) -> Hit:
    return Hit(uri=uri, rrf_score=0.5, dense_cos=cos)


def uris(hits: Sequence[Hit]) -> list[str]:
    return [item.uri for item in hits]


def run(
    hits: Sequence[Hit],
    *,
    kind: Kind = "occupation",
    preferred: frozenset[str] = frozenset(),
    labelled: frozenset[str] = frozenset(),
    tau_low: float = OCCUPATION_TAU,
    offered: int = 5,
) -> Grade:
    return grade(
        kind=kind,
        hits=hits,
        preferred=preferred,
        labelled=labelled,
        tau_low=tau_low,
        offered=offered,
    )


# AC-3: tau_low per search mode


def test_tau_low_follows_the_search_mode() -> None:
    rag = RagConstants()

    assert tau_low_for("occupation", False, rag) == OCCUPATION_TAU
    assert tau_low_for("skill", False, rag) == SKILL_TAU
    assert tau_low_for("skill", True, rag) == FILTERED_SKILL_TAU


def test_a_filter_changes_the_threshold_of_skills_only() -> None:
    assert tau_low_for("occupation", True, RagConstants()) == OCCUPATION_TAU


def test_tau_low_is_read_from_the_constants_not_hard_coded() -> None:
    rag = RagConstants(tau_low_occupation=0.11, tau_low_skill=0.22, tau_low_skill_filtered=0.33)

    assert tau_low_for("occupation", False, rag) == 0.11
    assert tau_low_for("skill", False, rag) == 0.22
    assert tau_low_for("skill", True, rag) == 0.33


@pytest.mark.parametrize(
    ("kind", "tau", "above", "below"),
    [
        ("occupation", OCCUPATION_TAU, 0.857, 0.855),
        ("skill", SKILL_TAU, 0.852, 0.850),
        ("skill", FILTERED_SKILL_TAU, 0.836, 0.834),
    ],
)
def test_the_first_hit_is_judged_on_both_sides_of_tau_low(
    kind: Kind, tau: float, above: float, below: float
) -> None:
    assert run([h("a", above)], kind=kind, tau_low=tau).verdict == "ambiguous"
    assert run([h("a", below)], kind=kind, tau_low=tau).verdict == "insufficient"


@pytest.mark.parametrize("tau", [OCCUPATION_TAU, SKILL_TAU, FILTERED_SKILL_TAU])
def test_a_cosine_equal_to_tau_low_is_not_insufficient(tau: float) -> None:
    assert run([h("a", tau)], tau_low=tau).verdict == "ambiguous"


def test_extreme_cosines() -> None:
    assert run([h("a", 1.0)]).verdict == "ambiguous"
    assert run([h("a", -0.3)]).verdict == "insufficient"
    assert run([h("a", 0.0)]).verdict == "insufficient"


def test_only_the_first_fused_hit_decides_not_the_best_cosine() -> None:
    weak_first = run([h("a", 0.5), h("b", 0.99), h("c", 0.99)])
    strong_first = run([h("a", 0.9), h("b", 0.1), h("c", 0.1)])

    assert weak_first.verdict == "insufficient"
    assert strong_first.verdict == "ambiguous"


def test_ambiguous_offers_the_first_five_in_the_fused_order() -> None:
    graded = run([h(f"u{n}", 0.9 - n * 0.01) for n in range(8)])

    assert graded.verdict == "ambiguous"
    assert uris(graded.hits) == ["u0", "u1", "u2", "u3", "u4"]
    assert graded.exact_uri is None


def test_the_number_of_offered_candidates_is_a_parameter() -> None:
    graded = run([h(f"u{n}") for n in range(8)], offered=3)

    assert uris(graded.hits) == ["u0", "u1", "u2"]


def test_fewer_hits_than_offered_are_all_returned_unchanged() -> None:
    hits = [h("a"), h("b")]

    graded = run(hits)

    assert graded.hits == tuple(hits)


def test_no_hit_and_no_label_match_is_insufficient() -> None:
    graded = run([])

    assert graded == Grade("insufficient", (), None)


def test_an_insufficient_grade_offers_nothing() -> None:
    assert run([h("a", 0.5), h("b", 0.5)]) == Grade("insufficient", (), None)


def test_a_first_hit_without_cosine_and_without_label_match_is_insufficient() -> None:
    # the dense list is missing (degraded): fail closed until T-35 changes this
    graded = run([h("a", None), h("b", 0.99)])

    assert graded.verdict == "insufficient"


def test_grade_does_not_change_its_input() -> None:
    hits = [h("a", 0.9), h("b", 0.8), h("c", 0.7)]
    before = list(hits)

    run(hits, preferred=frozenset({"c"}), labelled=frozenset({"c", "z"}))

    assert hits == before


# AC-4: exact


def test_a_single_primary_label_match_is_exact_and_goes_first() -> None:
    graded = run(
        [h("a"), h("b"), h("c"), h("d")],
        preferred=frozenset({"c"}),
        labelled=frozenset({"c"}),
    )

    assert graded.verdict == "exact"
    assert graded.exact_uri == "c"
    assert uris(graded.hits) == ["c", "a", "b", "d"]


def test_an_exact_concept_is_listed_once_and_the_list_stays_within_the_offered_count() -> None:
    hits = [h(f"u{n}") for n in range(8)]

    graded = run(hits, preferred=frozenset({"u6"}), labelled=frozenset({"u6"}))

    assert uris(graded.hits) == ["u6", "u0", "u1", "u2", "u3"]


def test_an_exact_concept_missing_from_the_list_is_added_with_no_cosine() -> None:
    graded = run(
        [h("a"), h("b"), h("c"), h("d"), h("e")],
        preferred=frozenset({"z"}),
        labelled=frozenset({"z"}),
    )

    assert graded.verdict == "exact"
    assert graded.exact_uri == "z"
    assert graded.hits[0] == Hit("z", 0.0, None)
    assert uris(graded.hits) == ["z", "a", "b", "c", "d"]


def test_exact_does_not_need_the_threshold_or_any_hit() -> None:
    weak = run([h("a", 0.1)], preferred=frozenset({"a"}), labelled=frozenset({"a"}))
    empty = run([], preferred=frozenset({"z"}), labelled=frozenset({"z"}))
    no_cosine = run([h("a", None)], preferred=frozenset({"a"}), labelled=frozenset({"a"}))

    assert weak.verdict == empty.verdict == no_cosine.verdict == "exact"
    assert uris(empty.hits) == ["z"]


def test_an_exact_hit_that_is_in_the_list_keeps_the_retrievers_cosine() -> None:
    graded = run([h("a", 0.9), h("b", 0.7)], preferred=frozenset({"b"}), labelled=frozenset({"b"}))

    assert graded.hits[0] == h("b", 0.7)


def test_an_occupation_named_by_another_input_prevents_exact() -> None:
    # One input is the primary label of p, another input only an alternative label of q.
    # (A single text that is both, like "pénztáros", names only p: see test_exact_labels.)
    graded = run(
        [h("a"), h("q"), h("p")],
        kind="occupation",
        preferred=frozenset({"p"}),
        labelled=frozenset({"p", "q"}),
    )

    assert graded.verdict == "ambiguous"
    assert graded.exact_uri is None
    assert uris(graded.hits) == ["p", "q", "a"]


def test_a_skill_matched_by_any_label_is_exact() -> None:
    graded = run(
        [h("a"), h("s")],
        kind="skill",
        preferred=frozenset(),
        labelled=frozenset({"s"}),
        tau_low=SKILL_TAU,
    )

    assert graded.verdict == "exact"
    assert graded.exact_uri == "s"
    assert graded.hits[0].uri == "s"


def test_the_same_alternative_label_alone_is_not_exact_for_an_occupation() -> None:
    graded = run(
        [h("a"), h("s")],
        kind="occupation",
        preferred=frozenset(),
        labelled=frozenset({"s"}),
    )

    assert graded.verdict == "ambiguous"
    assert graded.exact_uri is None


# AC-5: ambiguous label matches


def test_a_skill_label_of_two_concepts_is_ambiguous_with_both_first() -> None:
    graded = run(
        [h("a"), h("x"), h("b"), h("y")],
        kind="skill",
        preferred=frozenset(),
        labelled=frozenset({"x", "y"}),
        tau_low=SKILL_TAU,
    )

    assert graded.verdict == "ambiguous"
    assert graded.exact_uri is None
    assert uris(graded.hits) == ["x", "y", "a", "b"]


def test_a_skill_with_one_primary_but_two_matching_concepts_is_ambiguous() -> None:
    graded = run(
        [h("a"), h("x"), h("y")],
        kind="skill",
        preferred=frozenset({"x"}),
        labelled=frozenset({"x", "y"}),
        tau_low=SKILL_TAU,
    )

    assert graded.verdict == "ambiguous"
    assert graded.exact_uri is None


def test_two_primary_labels_of_two_concepts_are_ambiguous_in_the_fused_order() -> None:
    graded = run(
        [h("a"), h("y"), h("b"), h("x")],
        preferred=frozenset({"x", "y"}),
        labelled=frozenset({"x", "y"}),
    )

    assert graded.verdict == "ambiguous"
    assert graded.exact_uri is None
    assert uris(graded.hits) == ["y", "x", "a", "b"]


def test_an_alternative_label_only_is_ambiguous_with_the_concept_first() -> None:
    graded = run(
        [h("a"), h("b"), h("w")],
        preferred=frozenset(),
        labelled=frozenset({"w"}),
    )

    assert graded.verdict == "ambiguous"
    assert graded.exact_uri is None
    assert uris(graded.hits) == ["w", "a", "b"]


@pytest.mark.parametrize("first_cos", [0.1, -0.2, None, 0.5, OCCUPATION_TAU - 0.001])
def test_a_label_match_is_ambiguous_whatever_the_cosine_is(first_cos: float | None) -> None:
    graded = run(
        [h("a", first_cos), h("w", first_cos)],
        preferred=frozenset(),
        labelled=frozenset({"w"}),
    )

    assert graded.verdict == "ambiguous"
    assert graded.hits[0].uri == "w"


def test_an_alternative_label_concept_missing_from_the_list_is_added_first() -> None:
    graded = run(
        [h("a", 0.1), h("b", 0.1)],
        preferred=frozenset(),
        labelled=frozenset({"w"}),
    )

    assert graded.verdict == "ambiguous"
    assert graded.hits[0] == Hit("w", 0.0, None)
    assert uris(graded.hits) == ["w", "a", "b"]


def test_matching_concepts_are_ordered_primary_first_then_fused_order_then_uri() -> None:
    # p1 is in the list, p2 and p3 are not; q is an alternative-label match that is in the
    # list, even before p1
    graded = run(
        [h("a"), h("q"), h("b"), h("p1"), h("c")],
        preferred=frozenset({"p1", "p3", "p2"}),
        labelled=frozenset({"p1", "p2", "p3", "q"}),
    )

    assert graded.verdict == "ambiguous"
    assert uris(graded.hits) == ["p1", "p2", "p3", "q", "a"]


def test_matching_concepts_that_are_not_in_the_list_are_ordered_by_uri() -> None:
    graded = run(
        [h("a")],
        preferred=frozenset({"zz", "bb", "mm"}),
        labelled=frozenset({"zz", "bb", "mm"}),
    )

    assert uris(graded.hits) == ["bb", "mm", "zz", "a"]


def test_the_other_hits_keep_their_fused_order_behind_the_matching_ones() -> None:
    graded = run(
        [h("a"), h("b"), h("w"), h("c"), h("d"), h("e")],
        preferred=frozenset(),
        labelled=frozenset({"w"}),
    )

    assert uris(graded.hits) == ["w", "a", "b", "c", "d"]


def test_label_matched_concepts_are_never_listed_twice() -> None:
    graded = run(
        [h("x"), h("a"), h("y")],
        kind="skill",
        labelled=frozenset({"x", "y"}),
        tau_low=SKILL_TAU,
    )

    assert uris(graded.hits) == ["x", "y", "a"]
    assert len(set(uris(graded.hits))) == len(graded.hits)
