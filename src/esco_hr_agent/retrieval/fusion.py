"""Weighted reciprocal rank fusion of the three ranked lists (DESIGN 6.1, ADR-004).

`score(d) = sum_j w_j / (k + rank_j(d))` over the first `depth` entries of each list, ranks from
1. Equal scores are ordered by URI, so the result is the same on every run and machine. A list
with weight 0 adds no document and no score (its rank is still reported for the others).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from esco_hr_agent.config import FusionWeights, RagConstants
from esco_hr_agent.esco.models import Kind


@dataclass(frozen=True, slots=True)
class FusedHit:
    """One fused document; `ranks` holds its 1-based rank in each input list, or `None`."""

    uri: str
    score: float
    ranks: tuple[int | None, ...]


def weighted_rrf(
    lists: Sequence[Sequence[str]], weights: Sequence[float], k: int, depth: int = 100
) -> list[FusedHit]:
    """Fuse ranked URI lists (best first), one weight per list, best fused document first."""
    if len(lists) != len(weights):
        raise ValueError("Minden listához pontosan egy súly kell.")
    if k < 0 or depth < 0 or any(weight < 0 for weight in weights):
        raise ValueError("A k, a mélység és a súlyok nem lehetnek negatívak.")
    ranks: list[dict[str, int]] = [_ranks(ranked, depth) for ranked in lists]
    uris = {
        uri for per_list, weight in zip(ranks, weights, strict=True) if weight for uri in per_list
    }
    hits = [_fuse_one(uri, ranks, weights, k) for uri in uris]
    return sorted(hits, key=lambda hit: (-hit.score, hit.uri))


def fusion_weights(rag: RagConstants, kind: Kind) -> FusionWeights:
    """The fitted weights of a kind (BM25-hu, BM25-en, dense)."""
    if kind == "occupation":
        return rag.occupation_fusion
    if kind == "skill":
        return rag.skill_fusion
    raise ValueError(f"Ismeretlen fajta: {kind!r}; occupation | skill")


def fuse(
    bm25_hu: Sequence[str],
    bm25_en: Sequence[str],
    dense: Sequence[str],
    kind: Kind,
    rag: RagConstants,
) -> list[FusedHit]:
    """Fuse the three lists of one search; `ranks` of a hit is (BM25-hu, BM25-en, dense)."""
    weights = fusion_weights(rag, kind)
    return weighted_rrf(
        [bm25_hu, bm25_en, dense],
        [weights.bm25_hu, weights.bm25_en, weights.dense],
        rag.rrf_k,
        rag.list_depth,
    )


def _ranks(ranked: Sequence[str], depth: int) -> dict[str, int]:
    """URI -> 1-based rank inside the first `depth` entries; a repeated URI keeps its first rank."""
    result: dict[str, int] = {}
    for position, uri in enumerate(ranked[:depth], start=1):
        result.setdefault(uri, position)
    return result


def _fuse_one(
    uri: str, ranks: Sequence[dict[str, int]], weights: Sequence[float], k: int
) -> FusedHit:
    per_list = tuple(rank_of.get(uri) for rank_of in ranks)
    score = sum(
        weight / (k + rank)
        for weight, rank in zip(weights, per_list, strict=True)
        if weight and rank is not None
    )
    return FusedHit(uri, score, per_list)
