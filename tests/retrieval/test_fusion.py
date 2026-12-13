"""T-10 AC-6, AC-7, AC-8: the weighted reciprocal rank fusion."""

import os
import subprocess
import sys
from typing import cast

import pytest

from esco_hr_agent.config import FusionWeights, RagConstants, Settings
from esco_hr_agent.esco.models import Kind
from esco_hr_agent.retrieval.fusion import fuse, fusion_weights, weighted_rrf


def test_hand_computed_example_two_lists_three_documents() -> None:
    hits = weighted_rrf([["a", "b"], ["b", "c"]], weights=[1.0, 0.5], k=20)
    # a: 1/21; b: 1/22 + 0.5/21; c: 0.5/22
    assert [hit.uri for hit in hits] == ["b", "a", "c"]
    assert hits[0].score == pytest.approx(1 / 22 + 0.5 / 21, abs=1e-15)
    assert hits[1].score == pytest.approx(1 / 21, abs=1e-15)
    assert hits[2].score == pytest.approx(0.5 / 22, abs=1e-15)


def test_every_hit_keeps_its_rank_in_each_list() -> None:
    hits = weighted_rrf([["a", "b"], ["b", "c"], ["c"]], weights=[1.0, 1.0, 1.0], k=20)
    ranks = {hit.uri: hit.ranks for hit in hits}
    assert ranks == {"a": (1, None, None), "b": (2, 1, None), "c": (None, 2, 1)}


def test_equal_scores_are_ordered_by_uri() -> None:
    first = weighted_rrf([["b"], ["a"]], weights=[1.0, 1.0], k=20)
    assert [hit.uri for hit in first] == ["a", "b"]
    assert first[0].score == first[1].score
    second = weighted_rrf([["z", "y"], ["y", "z"], ["x"]], weights=[1.0, 1.0, 0.0], k=20)
    assert [hit.uri for hit in second] == ["y", "z"]


def test_only_the_first_depth_entries_of_a_list_count() -> None:
    long_list = [f"d{i:03d}" for i in range(150)]
    assert len(weighted_rrf([long_list], weights=[1.0], k=20)) == 100
    assert len(weighted_rrf([long_list], weights=[1.0], k=20, depth=101)) == 101
    last = weighted_rrf([long_list], weights=[1.0], k=20, depth=101)[-1]
    assert (last.uri, last.ranks) == ("d100", (101,))


def test_a_list_with_zero_weight_adds_no_document() -> None:
    hits = weighted_rrf([["a"], ["a", "only-here"]], weights=[1.0, 0.0], k=20)
    assert [(hit.uri, hit.ranks) for hit in hits] == [("a", (1, 1))]
    assert hits[0].score == pytest.approx(1 / 21, abs=1e-15)


def test_a_repeated_uri_in_one_list_counts_once_at_its_first_rank() -> None:
    hits = weighted_rrf([["a", "b", "a"]], weights=[1.0], k=20)
    assert {hit.uri: hit.ranks for hit in hits} == {"a": (1,), "b": (2,)}
    assert hits[0].score == pytest.approx(1 / 21, abs=1e-15)


def test_the_order_is_the_same_under_any_hash_seed() -> None:
    program = (
        "from esco_hr_agent.retrieval.fusion import weighted_rrf\n"
        "uris = [f'u{i:02d}' for i in range(40)]\n"
        "hits = weighted_rrf([uris[::2], uris[1::2], uris[::-1]], [0.5, 0.5, 1.0], 20)\n"
        "print(','.join(f'{h.uri}:{h.score!r}' for h in hits))\n"
    )
    outputs = {
        subprocess.run(
            [sys.executable, "-c", program],
            env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        for seed in ("1", "2", "3")
    }
    assert len(outputs) == 1


def test_the_constants_come_from_the_settings() -> None:
    rag = Settings().rag
    assert fusion_weights(rag, "occupation") == FusionWeights(bm25_hu=0.1, bm25_en=0.1, dense=1)
    assert fusion_weights(rag, "skill") == FusionWeights(bm25_hu=0.5, bm25_en=0.5, dense=1)
    assert (rag.rrf_k, rag.list_depth) == (20, 100)


def test_fuse_applies_the_weights_of_the_kind() -> None:
    rag = Settings().rag
    dense = ["y", "a", "b", "c", "d", "e", "f", "x"]
    occupation = fuse(["x"], ["x"], dense, "occupation", rag)
    # x: 0.1/21 + 0.1/21 + 1/28 = 0.0452 stays behind y (1/21) and a (1/22)
    assert [hit.uri for hit in occupation[:3]] == ["y", "a", "x"]
    assert occupation[2].score == pytest.approx(0.2 / 21 + 1 / 28, abs=1e-15)
    skill = fuse(["x"], ["x"], dense, "skill", rag)
    # x: 0.5/21 + 0.5/21 + 1/28 = 0.0833 now wins
    assert [hit.uri for hit in skill[:2]] == ["x", "y"]
    assert skill[0].score == pytest.approx(1 / 21 + 1 / 28, abs=1e-15)
    assert skill[0].ranks == (1, 1, 8)


def test_the_hungarian_and_the_english_list_have_their_own_weights() -> None:
    """The fitted pairs are equal (0.1/0.1, 0.5/0.5), so only unequal ones show a swap."""
    rag = RagConstants(occupation_fusion=FusionWeights(bm25_hu=0.25, bm25_en=0.5, dense=1.0))
    hits = {hit.uri: hit for hit in fuse(["hu"], ["en"], ["dense"], "occupation", rag)}
    assert hits["hu"].score == pytest.approx(0.25 / 21, abs=1e-15)
    assert hits["en"].score == pytest.approx(0.5 / 21, abs=1e-15)
    assert hits["dense"].score == pytest.approx(1 / 21, abs=1e-15)
    assert [hits[uri].ranks for uri in ("hu", "en", "dense")] == [
        (1, None, None),
        (None, 1, None),
        (None, None, 1),
    ]


def test_fuse_takes_k_and_depth_from_the_constants() -> None:
    rag = RagConstants(rrf_k=5, list_depth=1)
    hits = fuse(["a", "b"], [], [], "skill", rag)
    assert [hit.uri for hit in hits] == ["a"]
    assert hits[0].score == pytest.approx(0.5 / 6, abs=1e-15)


def test_empty_lists_give_an_empty_result() -> None:
    assert weighted_rrf([], [], k=20) == []
    assert weighted_rrf([[], []], [1.0, 1.0], k=20) == []
    assert fuse([], [], [], "occupation", Settings().rag) == []


def test_an_unknown_kind_is_an_error() -> None:
    with pytest.raises(ValueError, match="Ismeretlen fajta"):
        fuse([], [], [], cast(Kind, "job"), Settings().rag)
    with pytest.raises(ValueError, match="Ismeretlen fajta"):
        fusion_weights(Settings().rag, cast(Kind, "job"))


def test_inconsistent_arguments_are_errors() -> None:
    with pytest.raises(ValueError, match="egy súly"):
        weighted_rrf([["a"], ["b"]], weights=[1.0], k=20)
    with pytest.raises(ValueError, match="negatív"):
        weighted_rrf([["a"]], weights=[-1.0], k=20)
    with pytest.raises(ValueError, match="negatív"):
        weighted_rrf([["a"]], weights=[1.0], k=-1)
    with pytest.raises(ValueError, match="negatív"):
        weighted_rrf([["a"]], weights=[1.0], k=20, depth=-1)
