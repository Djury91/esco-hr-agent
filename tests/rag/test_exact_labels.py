"""Which inputs give `exact`, which only `ambiguous`, seen through `search_esco` (T-04, AC-4, AC-5).

The catalogue is the T-02 mini catalogue. "pénztáros" is the primary label of the cashier and an
alternative label of the shop assistant; "vevők kiszolgálása" is an alternative label of two
skills; "felszolgáló" is an alternative label of the waiter only.
"""

import unicodedata

import pytest
from support import esco as fixture
from support.rag import STRONG, WEAK, found, hit, make_rig

from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.rag.state import RagResult
from esco_hr_agent.retrieval.base import RetrievalOutput

COOK, WAITER, DEVELOPER = fixture.COOK, fixture.WAITER, fixture.DEVELOPER
SHOP, CASHIER = fixture.SHOP_ASSISTANT, fixture.CASHIER
SERVE, INFORM = fixture.SKILL_SERVE_CUSTOMERS, fixture.SKILL_INFORM_CUSTOMERS
PLATE = fixture.COOK_OPTIONAL[0]  # "tálalás" / "plate food" are its alternative labels
PLAN_MENUS = fixture.COOK_OPTIONAL[1]
PREPARE = fixture.COOK_ESSENTIAL[0]


def uris(result: RagResult) -> list[str]:
    return [item.uri for item in result.hits]


# AC-4: occupation, primary label


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("szakács", COOK),
        ("  Szakács! ", COOK),
        ("„Pincér”", WAITER),
        ("cook", COOK),
        ("Software Developer", DEVELOPER),
        ("waiter/waitress", WAITER),
        (unicodedata.normalize("NFD", "SZAKÁCS"), COOK),
    ],
)
async def test_a_primary_label_gives_exact_and_the_concept_comes_first(
    esco_catalogue: Catalogue, query: str, expected: str
) -> None:
    others = [uri for uri in (DEVELOPER, SHOP, CASHIER, COOK, WAITER) if uri != expected][:2]
    rig = make_rig(esco_catalogue, default=found(others[0], expected, others[1], cos=STRONG))

    result = await rig.search(query, "occupation")

    assert result.verdict == "exact"
    assert uris(result) == [expected, *others]
    assert result.attempts == 1
    assert rig.backend.calls == []


async def test_exact_label_is_set_for_exact_only(esco_catalogue: Catalogue) -> None:
    rig = make_rig(esco_catalogue, default=found(COOK, WAITER))

    exact = await rig.search("Szakács", "occupation")
    ambiguous = await rig.search("felszolgáló", "occupation")
    unrelated = await rig.search("pékmester", "occupation")

    assert exact.verdict == "exact"
    assert exact.exact_label == "szakács"
    assert ambiguous.exact_label is None
    assert unrelated.exact_label is None


async def test_exact_still_runs_the_search_so_the_alternatives_can_be_shown(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(esco_catalogue, default=found(WAITER, DEVELOPER))

    result = await rig.search("szakács", "occupation")

    assert len(rig.retriever.calls) == 1
    assert uris(result) == [COOK, WAITER, DEVELOPER]


async def test_exact_does_not_depend_on_the_cosine_or_on_the_retriever_finding_it(
    esco_catalogue: Catalogue,
) -> None:
    weak = make_rig(esco_catalogue, default=found(DEVELOPER, cos=WEAK))
    nothing = make_rig(esco_catalogue, default=found())

    weak_result = await weak.search("szakács", "occupation")
    nothing_result = await nothing.search("szakács", "occupation")

    assert weak_result.verdict == nothing_result.verdict == "exact"
    assert uris(nothing_result) == [COOK]
    assert uris(weak_result)[0] == COOK


async def test_a_long_job_ad_is_matched_through_the_job_title(esco_catalogue: Catalogue) -> None:
    ad = "Keresünk egy tapasztalt szakácsot a belvárosi éttermünkbe, heti 40 órában."
    rig = make_rig(esco_catalogue, default=found(WAITER, COOK))

    with_title = await rig.search(ad, "occupation", exact_terms=("Szakács",))
    without_title = await rig.search(ad, "occupation")

    assert with_title.verdict == "exact"
    assert uris(with_title)[0] == COOK
    assert without_title.verdict == "ambiguous"
    assert without_title.exact_label is None


async def test_several_inputs_that_name_the_same_concept_are_exact(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(esco_catalogue, default=found(WAITER))

    result = await rig.search("szakács", "occupation", exact_terms=("cook", "Szakács.", "  ", "!!"))

    assert result.verdict == "exact"
    assert uris(result)[0] == COOK


async def test_two_inputs_that_name_two_different_concepts_are_not_exact(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(esco_catalogue, default=found(DEVELOPER, WAITER, COOK))

    result = await rig.search("szakács", "occupation", exact_terms=("pincér",))

    assert result.verdict == "ambiguous"
    assert result.exact_label is None
    assert uris(result)[:2] == [WAITER, COOK]
    assert rig.backend.calls == []


@pytest.mark.parametrize(
    ("query", "title", "first_two"),
    [("felszolgáló", "szakács", [COOK, WAITER]), ("szakács", "felszolgáló", [COOK, WAITER])],
)
async def test_a_primary_label_and_an_alternative_label_of_another_concept_are_not_exact(
    esco_catalogue: Catalogue, query: str, title: str, first_two: list[str]
) -> None:
    # the user wrote "felszolgáló", the model read the job title as "szakács": a person decides
    rig = make_rig(esco_catalogue, default=found(DEVELOPER, WAITER, COOK))

    result = await rig.search(query, "occupation", exact_terms=(title,))

    assert result.verdict == "ambiguous"
    assert result.exact_label is None
    assert uris(result) == [*first_two, DEVELOPER]


async def test_a_primary_and_an_alternative_label_of_the_same_concept_are_exact(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(esco_catalogue, default=found(DEVELOPER))

    result = await rig.search("felszolgáló", "occupation", exact_terms=("pincér",))

    assert result.verdict == "exact"
    assert uris(result) == [WAITER, DEVELOPER]


# AC-5: "pénztáros", the shared label


async def test_a_label_that_is_primary_for_one_and_alternative_for_another_is_exact_for_the_first(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(esco_catalogue, default=found(SHOP, CASHIER, COOK))

    result = await rig.search("Pénztáros", "occupation")

    assert result.verdict == "exact"
    assert result.exact_label == "pénztáros"
    assert uris(result) == [CASHIER, SHOP, COOK]


# AC-5: alternative label only


@pytest.mark.parametrize(
    ("query", "concept"),
    [
        ("felszolgáló", WAITER),
        ("Waitress", WAITER),
        ("kitchen cook", COOK),
        ("eladó", SHOP),
        ("programozó", DEVELOPER),
    ],
)
@pytest.mark.parametrize("cos", [WEAK, STRONG])
async def test_an_alternative_label_alone_is_ambiguous_with_the_concept_first(
    esco_catalogue: Catalogue, query: str, concept: str, cos: float
) -> None:
    others = [uri for uri in (COOK, WAITER, DEVELOPER, SHOP, CASHIER) if uri != concept]
    rig = make_rig(esco_catalogue, default=found(*others[:3], cos=cos))

    result = await rig.search(query, "occupation")

    assert result.verdict == "ambiguous"
    assert result.exact_label is None
    assert uris(result)[0] == concept
    assert uris(result)[1:] == others[:3]
    assert rig.backend.calls == []  # no rewrite, even with a weak cosine
    assert len(rig.retriever.calls) == 1
    assert result.attempts == 1


async def test_an_alternative_label_concept_that_the_retriever_found_moves_to_the_front(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(esco_catalogue, default=found(COOK, DEVELOPER, WAITER, SHOP))

    result = await rig.search("felszolgáló", "occupation")

    assert uris(result) == [WAITER, COOK, DEVELOPER, SHOP]


# AC-4: skills, any label


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("ételek elkészítése", PREPARE),  # Hungarian primary
        ("Prepare Dishes", PREPARE),  # English primary
        ("étel készítése", PREPARE),  # Hungarian alternative
        ("tálalás", PLATE),  # Hungarian alternative
        ("Plate food.", PLATE),  # English alternative
    ],
)
async def test_a_skill_matched_by_any_label_is_exact(
    esco_catalogue: Catalogue, query: str, expected: str
) -> None:
    rig = make_rig(esco_catalogue, default=found(PLAN_MENUS, expected, cos=WEAK))

    result = await rig.search(query, "skill")

    assert result.verdict == "exact"
    assert uris(result) == [expected, PLAN_MENUS]
    assert rig.backend.calls == []


async def test_a_skill_is_matched_by_its_english_term(esco_catalogue: Catalogue) -> None:
    rig = make_rig(esco_catalogue, default=found(PLAN_MENUS))

    only_english = await rig.search("valami ismeretlen", "skill", en_query="plate food")
    both = await rig.search("tálalás", "skill", en_query="plate food")

    assert only_english.verdict == "exact"
    assert uris(only_english)[0] == PLATE
    assert both.verdict == "exact"
    assert uris(both)[0] == PLATE


async def test_two_terms_of_a_skill_that_name_two_concepts_are_not_exact(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(esco_catalogue, default=found(PREPARE, PLATE, PLAN_MENUS))

    result = await rig.search("tálalás", "skill", en_query="plan menus")

    assert result.verdict == "ambiguous"
    assert set(uris(result)[:2]) == {PLATE, PLAN_MENUS}


async def test_a_label_of_two_skills_is_ambiguous_with_both_first(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(esco_catalogue, default=found(PREPARE, INFORM, SERVE, cos=WEAK))

    result = await rig.search(fixture.SKILL_SHARED_LABEL, "skill")

    assert result.verdict == "ambiguous"
    assert result.exact_label is None
    assert uris(result) == [INFORM, SERVE, PREPARE]


async def test_a_label_of_two_skills_is_exact_when_the_filter_leaves_one(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(esco_catalogue, default=found(PREPARE))
    shared = fixture.SKILL_SHARED_LABEL

    only_serve = await rig.search(shared, "skill", filter_uris=[SERVE, PREPARE])
    only_inform = await rig.search(shared, "skill", filter_uris=[INFORM, PREPARE])
    both = await rig.search(shared, "skill", filter_uris=[INFORM, SERVE, PREPARE])

    assert only_serve.verdict == only_inform.verdict == "exact"
    assert uris(only_serve)[0] == SERVE
    assert uris(only_inform)[0] == INFORM
    assert both.verdict == "ambiguous"


@pytest.mark.parametrize(
    "filter_uris",
    [
        list(fixture.COOK_ESSENTIAL),  # the skill exists but is not in the set
        [fixture.UNKNOWN_URI],  # a URI the catalogue does not know
        [],  # an empty set allows nothing; it is not "no filter"
    ],
)
async def test_a_label_match_outside_the_filter_counts_for_nothing(
    esco_catalogue: Catalogue, filter_uris: list[str]
) -> None:
    # the retriever found nothing; "tálalás" names a skill that the filter does not allow, so it
    # must not become exact and must not be added to the candidates either
    rig = make_rig(esco_catalogue, default=found())

    result = await rig.search("tálalás", "skill", filter_uris=filter_uris)

    assert result.verdict == "insufficient"
    assert result.hits == ()
    assert result.exact_label is None


async def test_a_match_outside_the_filter_is_not_moved_to_the_front(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(esco_catalogue, default=found(PREPARE, cos=STRONG))

    result = await rig.search("tálalás", "skill", filter_uris=list(fixture.COOK_ESSENTIAL))

    assert result.verdict == "ambiguous"
    assert uris(result) == [PREPARE]


async def test_an_empty_filter_reaches_the_retriever_as_an_empty_set_not_as_none(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(esco_catalogue, default=found())

    result = await rig.search("tálalás", "skill", filter_uris=[])
    unfiltered = await rig.search("tálalás", "skill")

    assert rig.retriever.calls[0][2] == frozenset()
    assert rig.retriever.calls[1][2] is None
    assert result.verdict == "insufficient"
    assert unfiltered.verdict == "exact"


async def test_the_filter_reaches_the_retriever_as_given(esco_catalogue: Catalogue) -> None:
    rig = make_rig(esco_catalogue, default=found(PREPARE))

    await rig.search("tálalás", "skill", filter_uris=[PREPARE, PLATE, PREPARE])

    variants, kind, allowed, limit = rig.retriever.calls[0]
    assert kind == "skill"
    assert allowed == frozenset({PREPARE, PLATE})
    assert limit >= 5
    assert variants.hu == "tálalás"


async def test_labels_are_looked_up_in_the_kind_that_was_asked_for(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(esco_catalogue, {"szakács": found(PREPARE), "tálalás": found(WAITER)})

    skill = await rig.search("szakács", "skill")  # a label of an occupation
    occupation = await rig.search("tálalás", "occupation")  # a label of a skill

    assert skill.verdict != "exact"
    assert occupation.verdict != "exact"
    assert COOK not in uris(skill)
    assert PLATE not in uris(occupation)


# AC-4: the filter changes the threshold, not the label rule


async def test_the_same_hits_pass_the_filtered_threshold_but_not_the_catalogue_one(
    esco_catalogue: Catalogue,
) -> None:
    out = RetrievalOutput(hits=(hit(PREPARE, 0.84), hit(PLAN_MENUS, 0.84)))
    rig = make_rig(esco_catalogue, default=out)

    unfiltered = await rig.search("zzz", "skill")
    filtered = await rig.search("zzz", "skill", filter_uris=[PREPARE, PLAN_MENUS])

    assert unfiltered.verdict == "insufficient"
    assert filtered.verdict == "ambiguous"
