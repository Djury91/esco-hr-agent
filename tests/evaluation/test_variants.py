"""T-42 AC-4: the five retrieval variants, one variable at a time, from the deployed constants."""

import asyncio

import pytest
from retrieval_rig import mini_retrievers
from support.esco import COOK, mini_records

from esco_hr_agent.config import FusionWeights, RagConstants
from esco_hr_agent.evaluation.variants import (
    VARIANTS,
    UnstemmedBm25Index,
    Variant,
    setup_of,
)
from esco_hr_agent.retrieval.base import Hit, QueryVariants
from esco_hr_agent.retrieval.bm25 import Bm25Index

DEPLOYED = RagConstants()
OTHER = RagConstants(
    occupation_fusion=FusionWeights(bm25_hu=0.3, bm25_en=0.2, dense=2.0),
    skill_fusion=FusionWeights(bm25_hu=0.7, bm25_en=0.4, dense=3.0),
    rrf_k=33,
)


def triple(weights: FusionWeights) -> tuple[float, float, float]:
    return weights.bm25_hu, weights.bm25_en, weights.dense


def test_there_are_exactly_the_five_variants_of_the_card() -> None:
    assert set(VARIANTS) == {"bm25_only", "dense_only", "rrf_1_1", "weighted", "stemming_off"}
    assert len(VARIANTS) == 5


@pytest.mark.parametrize(
    ("variant", "occupation", "skill"),
    [
        ("weighted", (0.1, 0.1, 1.0), (0.5, 0.5, 1.0)),
        ("stemming_off", (0.1, 0.1, 1.0), (0.5, 0.5, 1.0)),
        ("bm25_only", (0.1, 0.1, 0.0), (0.5, 0.5, 0.0)),
        ("dense_only", (0.0, 0.0, 1.0), (0.0, 0.0, 1.0)),
        ("rrf_1_1", (1.0, 1.0, 1.0), (1.0, 1.0, 1.0)),
    ],
)
def test_the_deployed_weights_give_the_weights_of_the_card(
    variant: Variant, occupation: tuple[float, ...], skill: tuple[float, ...]
) -> None:
    rag = setup_of(variant, DEPLOYED).rag

    assert triple(rag.occupation_fusion) == occupation
    assert triple(rag.skill_fusion) == skill
    assert rag.rrf_k == 20


def test_weighted_is_the_deployed_configuration_itself() -> None:
    setup = setup_of("weighted", DEPLOYED)

    assert setup.rag == DEPLOYED
    assert setup.stem_hu is True


@pytest.mark.parametrize("variant", VARIANTS)
def test_a_variant_changes_one_variable_against_weighted(variant: Variant) -> None:
    base, changed = setup_of("weighted", OTHER), setup_of(variant, OTHER)

    constants = [
        name
        for name in RagConstants.model_fields
        if name not in {"occupation_fusion", "skill_fusion"}
    ]
    assert all(getattr(base.rag, name) == getattr(changed.rag, name) for name in constants)
    differing = {
        (kind, index)
        for kind in ("occupation_fusion", "skill_fusion")
        for index in range(3)
        if triple(getattr(base.rag, kind))[index] != triple(getattr(changed.rag, kind))[index]
    }
    lists_changed = {index for _, index in differing}
    allowed: dict[Variant, set[int]] = {
        "weighted": set(),
        "stemming_off": set(),
        "bm25_only": {2},
        "dense_only": {0, 1},
        "rrf_1_1": {0, 1},
    }
    assert lists_changed <= allowed[variant]
    assert (changed.stem_hu != base.stem_hu) == (variant == "stemming_off")
    if variant in {"weighted", "stemming_off"}:
        assert changed.rag == base.rag


def test_the_variants_are_derived_from_the_given_constants_never_from_chosen_ones() -> None:
    occupation = {v: triple(setup_of(v, OTHER).rag.occupation_fusion) for v in VARIANTS}
    skill = {v: triple(setup_of(v, OTHER).rag.skill_fusion) for v in VARIANTS}

    assert occupation["bm25_only"] == (0.3, 0.2, 0.0)
    assert occupation["dense_only"] == (0.0, 0.0, 2.0)
    assert occupation["rrf_1_1"] == (2.0, 2.0, 2.0)
    assert skill["bm25_only"] == (0.7, 0.4, 0.0)
    assert skill["dense_only"] == (0.0, 0.0, 3.0)
    assert skill["rrf_1_1"] == (3.0, 3.0, 3.0)
    assert setup_of("weighted", OTHER).rag.rrf_k == 33


def test_the_deployed_constants_are_not_touched() -> None:
    before = DEPLOYED.model_copy(deep=True)

    for variant in VARIANTS:
        setup_of(variant, DEPLOYED)

    assert before == DEPLOYED


def test_an_unknown_variant_is_refused() -> None:
    with pytest.raises(ValueError, match="Ismeretlen változat"):
        setup_of("fitted", DEPLOYED)  # type: ignore[arg-type]


# --- the stemming switch ------------------------------------------------------------------------

INFLECTED = "szakácsot"  # the accusative of the preferred Hungarian label "szakács"


def test_the_unstemmed_index_does_not_find_an_inflected_form_that_the_stemmed_one_finds() -> None:
    cooks = [record for record in mini_records() if record.kind == "occupation"]
    stemmed = Bm25Index.build(cooks, "hu")
    plain = UnstemmedBm25Index.from_records(cooks)

    assert COOK in [uri for uri, _ in stemmed.search(INFLECTED, 5)]
    assert plain.search(INFLECTED, 5) == []
    assert COOK in [uri for uri, _ in plain.search("szakács", 5)]
    assert plain.lang == "hu"
    assert plain.uris == stemmed.uris


def test_the_unstemmed_index_refuses_a_repeated_uri() -> None:
    cook = next(record for record in mini_records() if record.uri == COOK)

    with pytest.raises(ValueError, match="kétszer"):
        UnstemmedBm25Index.from_records([cook, cook])


def hits_of(variant: Variant, text: str, rag: RagConstants | None = None) -> tuple[Hit, ...]:
    retriever = mini_retrievers(rag)(variant)
    output = asyncio.run(
        retriever.retrieve(QueryVariants(raw=text, hu=text, en=text), "occupation", None, 10)
    )
    return output.hits


def test_stemming_off_loses_the_hungarian_rank_of_an_inflected_query() -> None:
    weighted = {hit.uri: hit for hit in hits_of("weighted", INFLECTED)}
    off = {hit.uri: hit for hit in hits_of("stemming_off", INFLECTED)}

    assert weighted[COOK].rank_bm25_hu == 1
    assert all(hit.rank_bm25_hu is None for hit in off.values())
    assert weighted[COOK].rank_bm25_en == off[COOK].rank_bm25_en


def test_stemming_off_leaves_the_english_index_as_it_is() -> None:
    weighted = {hit.uri: hit for hit in hits_of("weighted", "chef")}
    off = {hit.uri: hit for hit in hits_of("stemming_off", "chef")}

    assert weighted[COOK].rank_bm25_en == 1
    assert off[COOK].rank_bm25_en == 1
    assert off[COOK].rank_bm25_hu is None


def test_stemming_off_keeps_an_exact_form_findable() -> None:
    off = {hit.uri: hit for hit in hits_of("stemming_off", "szakács")}

    assert off[COOK].rank_bm25_hu == 1


# --- the fusion switch, through the real retriever ----------------------------------------------


def expected_score(hit: Hit, weights: tuple[float, float, float], k: int) -> float:
    ranks = (hit.rank_bm25_hu, hit.rank_bm25_en, hit.rank_dense)
    return sum(w / (k + r) for w, r in zip(weights, ranks, strict=True) if w and r is not None)


@pytest.mark.parametrize(
    ("variant", "weights"),
    [
        ("weighted", (0.1, 0.1, 1.0)),
        ("bm25_only", (0.1, 0.1, 0.0)),
        ("dense_only", (0.0, 0.0, 1.0)),
        ("rrf_1_1", (1.0, 1.0, 1.0)),
    ],
)
def test_the_retriever_of_a_variant_fuses_with_its_weights(
    variant: Variant, weights: tuple[float, float, float]
) -> None:
    hits = hits_of(variant, "szakács konyha étel")

    assert hits
    for hit in hits:
        assert hit.rrf_score == pytest.approx(expected_score(hit, weights, 20))


def test_bm25_only_has_no_hit_that_only_the_dense_list_found() -> None:
    hits = hits_of("bm25_only", "szakács")

    assert hits
    assert all(hit.rank_bm25_hu is not None or hit.rank_bm25_en is not None for hit in hits)


def test_dense_only_is_the_dense_order() -> None:
    hits = hits_of("dense_only", "szakács konyha")

    assert [hit.rank_dense for hit in hits] == sorted(
        hit.rank_dense for hit in hits if hit.rank_dense
    )
    assert len(hits) == 5
