"""Fit the RRF list weights on the dev split (STATUS Q25) and compare embedders (Q29); spike R1.

Grid (stated before fitting): k in {60, 20}; dense weight 1 with BM25-hu and BM25-en weights in
{0, 0.1, 0.25, 0.5, 0.75, 1, 1.5} each (so dense-only and 1:1 are both grid points), plus the
BM25-only extremes (dense weight 0; hu 1; en 0, 0.5 or 1). 104 points.

Objective (stated before fitting), per kind and per embedder, on **dev only**: the macro average
over the kind's sets (each set weighs the same, so the 30 dev job ads count as much as the 150 dev
synonyms) of hit@5; ties broken by macro MRR@10, then k = 60, then the smaller total BM25 weight.
Macro rather than micro because the synonym sets are a proxy built from ESCO itself, while the
job ads and CV phrases are the product's real query styles.

Writes ``data/index/r1/fusion_fit.json`` (fitted weights) and ``data/index/r1/candidates.json``
(the fitted e5-small fusion's top-30 occupation / top-10 skill candidates per query, for
``rerank.py``). ``evaluate.py`` recomputes the same fit (deterministic) for the report.

    uv run --no-project --python 3.12 --with numpy==2.5.5 --with bm25s==0.3.17 \
        --with PyStemmer==3.2.1 --with psutil==7.2.2 python spikes/reranker/fit_fusion.py
"""

from __future__ import annotations

import sys
from typing import Any

from common_r1 import GROUPS, INDEX_DIR, KIND_SETS, RERANK_DEPTH, e1, write_json
from retrieval import (
    BM25_HU,
    DENSE_ONLY,
    ONE_TO_ONE,
    Data,
    Fusion,
    first_rank,
    fused,
    load_data,
    macro,
    per_query,
    select,
)

MODELS = ("e5-small-fp32", "bge-m3-fp32")
DEPLOYED = "e5-small-fp32"
WEIGHTS = (0.0, 0.1, 0.25, 0.5, 0.75, 1.0, 1.5)
Q27_POINTS = 3.0


def grid() -> list[Fusion]:
    out = []
    for k in (60, 20):
        out += [Fusion(h, e, 1.0, k) for h in WEIGHTS for e in WEIGHTS]
        out += [Fusion(1.0, e, 0.0, k) for e in (0.0, 0.5, 1.0)]
    return out


def ranks_for(data: Data, model: str, f: Fusion, idx: list[int]) -> dict[int, int | None]:
    return {i: first_rank([d for d, _ in fused(data, model, f, i)], data.gold[i]) for i in idx}


def fit(data: Data, model: str, kind: str) -> tuple[Fusion, list[dict[str, Any]]]:
    idx = select(data, "dev", KIND_SETS[kind])
    rows = []
    for f in grid():
        m = macro(ranks_for(data, model, f, idx), data, idx, kind)
        rows.append({"fusion": f, **m})
    rows.sort(
        key=lambda r: (
            -round(r["hit@5"], 9),
            -round(r["mrr@10"], 9),
            r["fusion"].k != 60,
            r["fusion"].w_hu + r["fusion"].w_en,
        )
    )
    return rows[0]["fusion"], rows


def fit_shared(data: Data, model: str) -> Fusion:
    """One weight set for both kinds: mean of the two kinds' dev macro hit@5 (then MRR@10)."""
    scores: dict[Fusion, list[float]] = {}
    for kind in KIND_SETS:
        idx = select(data, "dev", KIND_SETS[kind])
        for f in grid():
            m = macro(ranks_for(data, model, f, idx), data, idx, kind)
            s = scores.setdefault(f, [0.0, 0.0])
            s[0] += m["hit@5"] / 2
            s[1] += m["mrr@10"] / 2
    return min(
        scores,
        key=lambda f: (
            -round(scores[f][0], 9),
            -round(scores[f][1], 9),
            f.k != 60,
            f.w_hu + f.w_en,
        ),
    )


def heldout_ranks(data: Data, model: str, by_kind: dict[str, Fusion]) -> dict[int, int | None]:
    idx = select(data, "heldout", [s for sets in KIND_SETS.values() for s in sets])
    return {
        i: first_rank(
            [d for d, _ in fused(data, model, by_kind[data.queries[i]["kind"]], i)], data.gold[i]
        )
        for i in idx
    }


def summarise_groups(data: Data, ranks: dict[int, int | None]) -> dict[str, Any]:
    out = {}
    for g, sets in GROUPS.items():
        r = [ranks[i] for i in select(data, "heldout", sets)]
        out[g] = e1.summarise(r)
    return out


def paired(data: Data, a: dict, b: dict, metrics=("hit@1", "hit@5", "mrr@10")) -> dict:
    out = {}
    for g, sets in GROUPS.items():
        idx = select(data, "heldout", sets)
        pa = per_query([a[i] for i in idx])
        pb = per_query([b[i] for i in idx])
        out[g] = {m: e1.paired_diff_ci(pa[m], pb[m]) for m in metrics}
    return out


def fusion_report(data: Data) -> dict[str, Any]:
    rep: dict[str, Any] = {"grid_points": len(grid()), "models": {}}
    for model in MODELS:
        fitted, top = {}, {}
        for kind in KIND_SETS:
            f, rows = fit(data, model, kind)
            fitted[kind] = f
            ref = {r["fusion"]: r for r in rows}
            top[kind] = {
                "chosen": f.name,
                "dev_macro": {m: round(100 * ref[f][m], 1) for m in ("hit@1", "hit@5", "mrr@10")},
                "dev_top10": [
                    {
                        "fusion": r["fusion"].name,
                        "hit@5": round(100 * r["hit@5"], 1),
                        "mrr@10": round(100 * r["mrr@10"], 1),
                    }
                    for r in rows[:10]
                ],
                "dev_reference": {
                    name: {m: round(100 * ref[x][m], 1) for m in ("hit@1", "hit@5", "mrr@10")}
                    for name, x in (
                        ("1:1", ONE_TO_ONE),
                        ("dense_only", DENSE_ONLY),
                        ("bm25_hu", BM25_HU),
                    )
                },
            }
        shared = fit_shared(data, model)
        configs = {
            "fitted_per_kind": fitted,
            "fitted_shared": {k: shared for k in KIND_SETS},
            "rrf_1to1": {k: ONE_TO_ONE for k in KIND_SETS},
            "dense_only": {k: DENSE_ONLY for k in KIND_SETS},
            "bm25_hu": {k: BM25_HU for k in KIND_SETS},
        }
        ranks = {name: heldout_ranks(data, model, c) for name, c in configs.items()}
        rep["models"][model] = {
            "fit": top,
            "shared": shared.name,
            "heldout": {name: summarise_groups(data, r) for name, r in ranks.items()},
            "fitted_minus": {
                other: paired(data, ranks["fitted_per_kind"], ranks[other])
                for other in ("rrf_1to1", "dense_only", "bm25_hu", "fitted_shared")
            },
            "_ranks": ranks,
            "_fitted": fitted,
        }
    rep["q29"] = q29(data, rep)
    return rep


def q29(data: Data, rep: dict[str, Any]) -> dict[str, Any]:
    """bge-m3 - e5-small (each with its own dev-fitted fusion) on the held-out half (Q29, Q27)."""
    a, b = rep["models"]["bge-m3-fp32"]["_ranks"], rep["models"][DEPLOYED]["_ranks"]
    out: dict[str, Any] = {}
    for name in ("fitted_per_kind", "dense_only", "rrf_1to1"):
        diff = paired(data, a[name], b[name])
        clear = {g: diff[g]["hit@5"]["lo"] > Q27_POINTS for g in ("q_occ", "q_skill")}
        clear_h1 = {g: diff[g]["hit@1"]["lo"] > Q27_POINTS for g in ("q_occ", "q_skill")}
        out[name] = {
            "diff_bge_minus_e5small": diff,
            "q27_hit@5_clears": clear | {"any": any(clear.values())},
            "hit@1_clears_3_points": clear_h1 | {"any": any(clear_h1.values())},
        }
    return out


def candidates(data: Data, fitted: dict[str, Fusion]) -> dict[str, Any]:
    out = {}
    for i, q in enumerate(data.queries):
        f = fitted[q["kind"]]
        top = fused(data, DEPLOYED, f, i)[: RERANK_DEPTH[q["kind"]]]
        dense = data.dense_scores(DEPLOYED, i)
        out[f"{q['set']}/{q['id']}"] = [
            {"doc": d, "fused": round(s, 8), "cos": round(float(dense[d]), 6)} for d, s in top
        ]
    return out


def main() -> int:
    data = load_data(MODELS)
    rep = fusion_report(data)
    fitted = rep["models"][DEPLOYED]["_fitted"]
    write_json(
        INDEX_DIR / "fusion_fit.json",
        {m: {k: vars(f) for k, f in rep["models"][m]["_fitted"].items()} for m in MODELS},
    )
    write_json(INDEX_DIR / "candidates.json", candidates(data, fitted))
    for model in MODELS:
        r = rep["models"][model]
        print(
            f"== {model}: occupation {r['fit']['occupation']['chosen']}, "
            f"skill {r['fit']['skill']['chosen']}, shared {r['shared']}"
        )
        for name, groups in r["heldout"].items():
            cells = "  ".join(
                f"{g} " + "/".join(f"{groups[g][m]:5.1f}" for m in ("hit@1", "hit@5", "mrr@10"))
                for g in ("q_occ", "q_occ_ad", "q_skill", "q_skill_cv2")
            )
            print(f"  {name:16s} {cells}")
    for name, v in rep["q29"].items():
        print("Q29", name, v["q27_hit@5_clears"], v["hit@1_clears_3_points"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
