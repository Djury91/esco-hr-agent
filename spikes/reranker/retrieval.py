"""Retrieval library of spike R1 (throwaway): the three lists, weighted RRF with scores, metrics.

Everything here mirrors E1 (``spikes/embedding-retrieval/evaluate.py``) so that R1's numbers are
comparable with E1's: the ``bench`` index variant (no ``hu`` alternative labels; E1's leakage
rule), ``bm25_hu`` = BM25 on the Hungarian labels + description with the Snowball ``hungarian``
stemmer, ``bm25_en`` = BM25 on the English labels with the ``english`` stemmer, dense = exact
cosine over E1's cached ``labels_desc`` vectors, every list cut at the top-100.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from common_r1 import DEPTH, GROUPS, INDEX_DIR, KIND_SETS, e1, load_queries, query_key

Ranked = list[tuple[int, float]]  # (local document index, score), best first


def topk(scores: np.ndarray, k: int = DEPTH) -> Ranked:
    k = min(k, len(scores))
    part = np.argpartition(-scores, k - 1)[:k]
    order = sorted(part, key=lambda i: (-float(scores[i]), int(i)))
    return [(int(i), float(scores[i])) for i in order]


class Bm25:
    def __init__(self, texts: list[str], lang: str) -> None:
        import bm25s

        self.tok = e1.Tokenizer(lang, stem=True)
        self.model = bm25s.BM25()  # Lucene BM25, k1=1.5, b=0.75 (bm25s defaults, as E1)
        self.model.index([self.tok(t) or ["\x00"] for t in texts], show_progress=False)

    def rank(self, query: str) -> Ranked:
        toks = self.tok(query)
        if not toks:
            return []
        scores = self.model.get_scores(toks)
        return [(i, s) for i, s in topk(scores) if s > 0]


@dataclass
class Data:
    """Corpus, BM25 indexes, dense matrices and queries, loaded once."""

    kinds: dict[str, list[dict[str, Any]]]
    queries: list[dict[str, Any]]
    gold: list[set[int]]
    bm25: dict[str, list[Ranked]]  # list name -> per-query ranking
    dense: dict[str, list[Ranked]] = field(default_factory=dict)  # model -> per-query ranking
    mats: dict[str, np.ndarray] = field(default_factory=dict)  # model -> full doc matrix
    qvecs: dict[str, np.ndarray] = field(default_factory=dict)
    offsets: dict[str, tuple[int, int]] = field(default_factory=dict)

    def dense_scores(self, model: str, qi: int) -> np.ndarray:
        lo, hi = self.offsets[self.queries[qi]["kind"]]
        return self.mats[model][lo:hi] @ self.qvecs[model][qi]


def load_data(models: Sequence[str]) -> Data:
    kinds = e1.by_kind(e1.load_corpus())
    queries = load_queries()
    local = {k: {r["uri"]: i for i, r in enumerate(kinds[k])} for k in e1.KINDS}
    gold = [{local[q["kind"]][u] for u in q["gold"]} for q in queries]
    idx = {
        "bm25_hu": {
            k: Bm25([e1.bm25_fields(r, "hu", "bench", True) for r in kinds[k]], "hu")
            for k in e1.KINDS
        },
        "bm25_en": {
            k: Bm25([e1.bm25_fields(r, "en", "bench", False) for r in kinds[k]], "en")
            for k in e1.KINDS
        },
    }
    bm25 = {name: [ix[q["kind"]].rank(q["text"]) for q in queries] for name, ix in idx.items()}
    data = Data(kinds=kinds, queries=queries, gold=gold, bm25=bm25)
    start = 0
    for k in e1.KINDS:
        data.offsets[k] = (start, start + len(kinds[k]))
        start += len(kinds[k])
    keys = [query_key(q) for q in queries]
    for model in models:
        mat = load_dense_matrix(model, start)
        z = np.load(INDEX_DIR / model / "queries.npz")
        if [str(k) for k in z["keys"]] != keys:
            raise SystemExit(f"{model}: query cache is stale; re-run embed_queries.py")
        data.mats[model] = mat
        data.qvecs[model] = z["vec"]
        data.dense[model] = [topk(data.dense_scores(model, i)) for i in range(len(queries))]
    return data


def load_dense_matrix(model: str, n_docs: int) -> np.ndarray:
    d = e1.INDEX_DIR / model / "bench-labels_desc"
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    if not meta.get("complete"):
        raise SystemExit(f"{model}: E1 index incomplete")
    mat = np.zeros((n_docs, e1.MODELS[model].dim), dtype=np.float32)
    seen = 0
    for p in sorted(d.glob("chunk_*.npz")):
        if ".tmp" in p.name:
            continue
        z = np.load(p)
        mat[z["idx"]] = z["vec"]
        seen += len(z["idx"])
    if seen != n_docs:
        raise SystemExit(f"{model}: {seen} of {n_docs} vectors")
    return mat


# --------------------------------------------------------------------------- fusion


@dataclass(frozen=True)
class Fusion:
    """Weighted RRF over (BM25-hu, BM25-en, dense); weights may be 0 (list dropped)."""

    w_hu: float
    w_en: float
    w_dense: float
    k: int = 60

    @property
    def name(self) -> str:
        return f"rrf(hu={self.w_hu:g},en={self.w_en:g},dense={self.w_dense:g},k={self.k})"

    def max_score(self) -> float:
        return (self.w_hu + self.w_en + self.w_dense) / (self.k + 1)

    def fuse(self, lists: Sequence[Ranked]) -> Ranked:
        score: dict[int, float] = {}
        for w, ranked in zip((self.w_hu, self.w_en, self.w_dense), lists, strict=True):
            if w == 0:
                continue
            for i, (doc, _) in enumerate(ranked[:DEPTH]):
                score[doc] = score.get(doc, 0.0) + w / (self.k + i + 1)
        return sorted(score.items(), key=lambda kv: (-kv[1], kv[0]))


ONE_TO_ONE = Fusion(1.0, 1.0, 1.0, 60)  # E1 / DESIGN §6.1 hybrid (baseline)
DENSE_ONLY = Fusion(0.0, 0.0, 1.0, 60)
BM25_HU = Fusion(1.0, 0.0, 0.0, 60)  # E1 baseline


def fused(data: Data, model: str, f: Fusion, qi: int) -> Ranked:
    return f.fuse([data.bm25["bm25_hu"][qi], data.bm25["bm25_en"][qi], data.dense[model][qi]])


# --------------------------------------------------------------------------- metrics


def first_rank(ranked: Sequence[int], gold: set[int], k: int = DEPTH) -> int | None:
    for i, doc in enumerate(ranked[:k]):
        if doc in gold:
            return i + 1
    return None


def per_query(ranks: Sequence[int | None]) -> dict[str, list[float]]:
    return e1.per_query(ranks)


def select(data: Data, split: str | None, sets: Sequence[str]) -> list[int]:
    """Query indexes of the given sets (and split, unless None)."""
    return [
        i
        for i, q in enumerate(data.queries)
        if q["set"] in sets and (split is None or q["split"] == split)
    ]


def macro(ranks: dict[int, int | None], data: Data, idx: Sequence[int], kind: str) -> dict:
    """Macro average over the kind's sets (each set weighs the same) of hit@1/hit@5/MRR@10."""
    out = {"hit@1": 0.0, "hit@5": 0.0, "mrr@10": 0.0}
    sets = [s for s in KIND_SETS[kind] if any(data.queries[i]["set"] == s for i in idx)]
    for s in sets:
        r = [ranks[i] for i in idx if data.queries[i]["set"] == s]
        for m, vals in per_query(r).items():
            out[m] += sum(vals) / len(vals) / len(sets)
    return out


def group_ranks(ranks: dict[int, int | None], data: Data, split: str, group: str) -> list:
    return [ranks[i] for i in select(data, split, GROUPS[group])]
