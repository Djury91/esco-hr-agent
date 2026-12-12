"""Spike R1 report: fusion fit (Q25), Q29, reranker gain (ADR-009), grade thresholds (ADR-006).

Never runs a model: dense rankings come from cached vectors (E1 + ``embed_queries.py``), reranker
scores from ``rerank.py score`` caches, latencies from ``rerank.py latency``. A missing cache is
listed under ``pending`` instead of failing, so the script can be re-run after a background job.

Threshold fitting (ADR-006; objective stated before fitting). The grade step sees the top-1 score
s1 and the margin s1 - s2 of the final order: ``confident`` if s1 >= tau_high and margin >=
margin_min; ``ambiguous`` if s1 >= tau_low; else ``insufficient``. Per kind and per scorer, on
**dev only**, each set weighted equally (weights 1 / n_set):

1. (tau_high, margin_min): maximise the confident share subject to confident precision (top-1 is
   a gold URI) >= 0.90 with at least 15 dev queries in the band. Ties: higher precision, then the
   higher thresholds. No feasible point: no confident band (fail closed).
2. tau_low <= tau_high: the largest value that sends at most 10 % of the *useful* dev queries
   (gold in the top-5 of the final order, i.e. the options an ``ambiguous`` answer would show) to
   ``insufficient``.

Reported on the held-out half with bootstrap 95 % intervals; the swapped fold (fit on held-out,
report on dev, STATUS Q19) is shown as a stability check.

    uv run --no-project --python 3.12 --with numpy==2.5.5 --with bm25s==0.3.17 \
        --with PyStemmer==3.2.1 --with psutil==7.2.2 python spikes/reranker/evaluate.py
"""

from __future__ import annotations

import json
import sys
from typing import Any

import numpy as np
from common_r1 import (
    BOOT_SEED,
    GROUPS,
    INDEX_DIR,
    KIND_SETS,
    RERANK_DEPTH,
    SPIKE,
    e1,
    query_key,
    write_json,
)
from fit_fusion import DEPLOYED, MODELS, fusion_report
from retrieval import Data, first_rank, fused, load_data, per_query, select

PRECISION_TARGET = 0.90
MIN_SUPPORT = 15
USEFUL_LOSS_MAX = 0.10
ADR009_OCC_GAIN = 5.0  # hit@1 points
ADR009_OCC_SECONDS = 1.5  # per occupation query (30 pairs)
ADR009_SKILL_SECONDS = 0.1  # per skill mention (10 pairs)
# Quality is scored with compact documents only: full documents cost 2.4x the latency (README).
RERANK_RUNS = (
    "mminilm-fp32-compact",
    "mminilm-qint8-compact",
    "bge-reranker-int8-compact",
    "bge-reranker-fp32-compact",
)


# --------------------------------------------------------------------------- final orders


def base_order(data: Data, fitted: dict) -> dict[int, list[tuple[int, float]]]:
    return {i: fused(data, DEPLOYED, fitted[q["kind"]], i) for i, q in enumerate(data.queries)}


def load_rerank(run: str) -> dict[str, dict[str, Any]]:
    path = INDEX_DIR / "rerank" / run / "scores.jsonl"
    out: dict[str, dict[str, Any]] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            out[rec["key"]] = rec
    return out


def reranked_order(order: list[tuple[int, float]], rec: dict[str, Any]) -> list[tuple[int, float]]:
    """Candidates by reranker score (ties: fused order), then the rest of the fused list."""
    n = len(rec["docs"])
    if [d for d, _ in order[:n]] != rec["docs"]:
        raise SystemExit(f"{rec['key']}: rerank cache does not match the fitted fusion; re-score")
    pos = {d: i for i, d in enumerate(rec["docs"])}
    top = sorted(zip(rec["docs"], rec["scores"], strict=True), key=lambda x: (-x[1], pos[x[0]]))
    return top + order[n:]


# --------------------------------------------------------------------------- reranker gain


def rerank_report(data: Data, base: dict, runs: dict[str, dict]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for run, recs in runs.items():
        res: dict[str, Any] = {"scored_queries": len(recs), "groups": {}}
        for split in ("heldout", "dev"):
            for g, sets in GROUPS.items():
                idx = [i for i in select(data, split, sets) if query_key(data.queries[i]) in recs]
                if not idx:
                    continue
                rb = [first_rank([d for d, _ in base[i]], data.gold[i]) for i in idx]
                rr = [
                    first_rank(
                        [d for d, _ in reranked_order(base[i], recs[query_key(data.queries[i])])],
                        data.gold[i],
                    )
                    for i in idx
                ]
                pb, pr = per_query(rb), per_query(rr)
                res["groups"][f"{split}:{g}"] = {
                    "n": len(idx),
                    "fused": e1.summarise(rb),
                    "reranked": e1.summarise(rr),
                    "gain": {
                        m: e1.paired_diff_ci(pr[m], pb[m]) for m in ("hit@1", "hit@5", "mrr@10")
                    },
                    "recall@depth": round(
                        100
                        * float(
                            np.mean(
                                [
                                    r is not None and r <= RERANK_DEPTH[data.queries[i]["kind"]]
                                    for r, i in zip(rb, idx, strict=True)
                                ]
                            )
                        ),
                        1,
                    ),
                }
        out[run] = res
    return out


def latencies() -> dict[str, Any]:
    out = {}
    for p in sorted((INDEX_DIR / "latency").glob("*.json")):
        out[p.stem] = json.loads(p.read_text(encoding="utf-8"))
    return out


def adr009(rr: dict[str, Any], lat: dict[str, Any]) -> dict[str, Any]:
    """ADR-009 as written in spikes/README.md R1: occupations on if hit@1 gains >= 5 points at
    <= 1.5 s per query; skills on only if the per-mention cost is <= 0.1 s. The gain is the
    held-out paired difference over all occupation queries; the cost is the 4-thread latency
    (job ads for occupations, CV phrases for skills). p50 is the rule's number; p95 and the CI
    lower bound are reported for the cautious reading (STATUS Q14)."""
    out = {}
    measured = {k.split("-t4")[0] for k in lat}
    for run in sorted(set(rr) | measured):
        g = rr[run]["groups"].get("heldout:occ_all") if run in rr else None
        # The fastest measured batching of this run (b0 = one padded batch, b8 = sorted by 8).
        keys = [k for k in lat if k.startswith(run + "-t4")]
        lat_key = min(keys, key=lambda k: lat[k]["groups"]["occupation_ad"]["p50_s"], default=None)
        row: dict[str, Any] = {"latency_run": lat_key}
        if g:
            row["occ_hit@1_gain"] = g["gain"]["hit@1"]
        if lat_key:
            lg = lat[lat_key]["groups"]
            row["occ_ad_s_p50"] = lg["occupation_ad"]["p50_s"]
            row["occ_ad_s_p95"] = lg["occupation_ad"]["p95_s"]
            row["skill_cv_s_p50"] = lg["skill_cv"]["p50_s"]
            row["skill_cv_s_p95"] = lg["skill_cv"]["p95_s"]
        if lat_key:
            row["occupation_latency_ok"] = row["occ_ad_s_p50"] <= ADR009_OCC_SECONDS
            row["skill_on"] = row["skill_cv_s_p50"] <= ADR009_SKILL_SECONDS
        if g and lat_key:
            gain = g["gain"]["hit@1"]
            row["occupation_on"] = (
                gain["diff"] >= ADR009_OCC_GAIN and row["occ_ad_s_p50"] <= ADR009_OCC_SECONDS
            )
            row["occupation_on_cautious"] = (
                gain["lo"] >= ADR009_OCC_GAIN and row["occ_ad_s_p95"] <= ADR009_OCC_SECONDS
            )
        out[run] = row
    return out


# --------------------------------------------------------------------------- thresholds


def scorer_values(
    data: Data, base: dict, fitted: dict, scorer: str, recs: dict | None
) -> dict[int, tuple[float, float, int | None]]:
    """Per query: (s1, s1 - s2, first gold rank) of the scorer's final order."""
    out = {}
    for i, q in enumerate(data.queries):
        order = base[i]
        if scorer == "fused_rrf":
            mx = fitted[q["kind"]].max_score()
            s = [order[0][1] / mx, (order[1][1] if len(order) > 1 else 0.0) / mx]
        elif scorer == "dense_cos":
            cos = data.dense_scores(DEPLOYED, i)
            s = [float(cos[order[0][0]]), float(cos[order[1][0]])]
        else:
            key = query_key(q)
            if recs is None or key not in recs:
                continue
            order = reranked_order(order, recs[key])
            s = [order[0][1], order[1][1]]
        out[i] = (s[0], s[0] - s[1], first_rank([d for d, _ in order], data.gold[i]))
    return out


def weights(data: Data, idx: list[int]) -> np.ndarray:
    n = {
        s: sum(data.queries[i]["set"] == s for i in idx)
        for s in {data.queries[i]["set"] for i in idx}
    }
    return np.asarray([1.0 / n[data.queries[i]["set"]] for i in idx])


def fit_thresholds(data: Data, vals: dict, idx: list[int]) -> dict[str, Any]:
    idx = [i for i in idx if i in vals]
    s1 = np.asarray([vals[i][0] for i in idx])
    mg = np.asarray([vals[i][1] for i in idx])
    top1 = np.asarray([vals[i][2] == 1 for i in idx], dtype=float)
    useful = np.asarray([vals[i][2] is not None and vals[i][2] <= 5 for i in idx], dtype=float)
    w = weights(data, idx)
    th_cands = np.unique(np.percentile(s1, np.arange(0, 100, 1)))
    mg_cands = np.unique(np.r_[-np.inf, 0.0, np.percentile(mg, np.arange(0, 100, 5))])
    best: tuple | None = None
    for th in th_cands:
        for m in mg_cands:
            conf = (s1 >= th) & (mg >= m)
            if conf.sum() < MIN_SUPPORT:
                continue
            prec = float((w * conf * top1).sum() / (w * conf).sum())
            if prec < PRECISION_TARGET:
                continue
            cov = float((w * conf).sum() / w.sum())
            key = (cov, prec, th, m)
            if best is None or key > best:
                best = key
    tau_high, margin = (best[2], best[3]) if best else (float("inf"), float("inf"))
    low_cands = np.unique(np.r_[-np.inf, s1[s1 <= tau_high]])
    tau_low = -np.inf
    for t in low_cands:
        lost = float((w * useful * (s1 < t)).sum() / max((w * useful).sum(), 1e-12))
        if lost <= USEFUL_LOSS_MAX:
            tau_low = max(tau_low, float(t))
    return {
        "tau_high": float(tau_high),
        "margin": float(margin),
        "tau_low": float(tau_low),
        "feasible": best is not None,
        "dev_confident_share": round(100 * best[0], 1) if best else 0.0,
        "dev_confident_precision": round(100 * best[1], 1) if best else None,
    }


def band_stats(data: Data, vals: dict, idx: list[int], th: dict[str, Any]) -> dict[str, Any]:
    idx = [i for i in idx if i in vals]
    s1 = np.asarray([vals[i][0] for i in idx])
    mg = np.asarray([vals[i][1] for i in idx])
    top1 = np.asarray([vals[i][2] == 1 for i in idx], dtype=float)
    useful = np.asarray([vals[i][2] is not None and vals[i][2] <= 5 for i in idx], dtype=float)
    conf = (s1 >= th["tau_high"]) & (mg >= th["margin"])
    amb = ~conf & (s1 >= th["tau_low"])
    ins = ~conf & ~amb
    rng = np.random.default_rng(BOOT_SEED)
    boot = rng.integers(0, len(idx), size=(2000, len(idx)))

    def stat(num: np.ndarray, den: np.ndarray) -> dict[str, Any]:
        pt = float(num.sum() / den.sum()) if den.sum() else float("nan")
        bs = num[boot].sum(axis=1) / np.where(
            den[boot].sum(axis=1) == 0, np.nan, den[boot].sum(axis=1)
        )
        lo, hi = np.nanpercentile(bs, [2.5, 97.5]) if np.isfinite(bs).any() else (np.nan, np.nan)
        return {
            "value": round(100 * pt, 1),
            "ci": [round(100 * float(lo), 1), round(100 * float(hi), 1)],
            "n": int(den.sum()),
        }

    one = np.ones(len(idx))
    return {
        "n": len(idx),
        "baseline_top1_precision_all": stat(top1, one),
        "confident_share": stat(conf.astype(float), one),
        "confident_precision": stat(conf * top1, conf.astype(float)),
        "wrong_auto_accept_share": stat(conf * (1 - top1), one),
        "ambiguous_share": stat(amb.astype(float), one),
        "ambiguous_gold_in_top5": stat(amb * useful, amb.astype(float)),
        "insufficient_share": stat(ins.astype(float), one),
        "insufficient_gold_in_top5": stat(ins * useful, ins.astype(float)),
    }


def threshold_report(data: Data, base: dict, fitted: dict, runs: dict) -> dict[str, Any]:
    scorers: dict[str, dict | None] = {"fused_rrf": None, "dense_cos": None}
    for run, recs in runs.items():
        if run.startswith("mminilm"):  # thresholds only where every query is scored
            scorers[f"rerank:{run}"] = recs
    out: dict[str, Any] = {}
    for scorer, recs in scorers.items():
        vals = scorer_values(data, base, fitted, scorer, recs)
        res: dict[str, Any] = {}
        for kind, sets in KIND_SETS.items():
            dev, held = select(data, "dev", sets), select(data, "heldout", sets)
            if not all(i in vals for i in dev + held):
                res[kind] = {"pending": "not every query scored"}
                continue
            th = fit_thresholds(data, vals, dev)
            th_swap = fit_thresholds(data, vals, held)
            res[kind] = {
                "fit_on_dev": th,
                "heldout": band_stats(data, vals, held, th),
                "heldout_by_set": {
                    s: band_stats(data, vals, select(data, "heldout", [s]), th) for s in sets
                },
                "swap_fit_on_heldout": th_swap,
                "swap_report_on_dev": band_stats(data, vals, dev, th_swap),
            }
        out[scorer] = res
    return out


# --------------------------------------------------------------------------- main


def strip(rep: dict[str, Any]) -> dict[str, Any]:
    out = {"grid_points": rep["grid_points"], "q29": rep["q29"], "models": {}}
    for m, r in rep["models"].items():
        out["models"][m] = {k: v for k, v in r.items() if not k.startswith("_")}
    return out


def main() -> int:
    import psutil

    data = load_data(MODELS)
    frep = fusion_report(data)
    fitted = frep["models"][DEPLOYED]["_fitted"]
    base = base_order(data, fitted)
    runs, pending = {}, []
    for run in RERANK_RUNS:
        recs = load_rerank(run)
        if recs:
            runs[run] = recs
            if len(recs) < len(data.queries):
                pending.append(f"rerank {run}: {len(recs)}/{len(data.queries)} queries scored")
        else:
            pending.append(f"rerank {run}: no scores")
    rr = rerank_report(data, base, runs)
    lat = latencies()
    out = {
        "spike": "R1 reranker, fusion weights, grade thresholds",
        "release": "v1.2.1",
        "deployed_embedder": DEPLOYED + " (labels_desc, bench index: no hu alternative labels)",
        "hardware": e1.hardware_profile(),
        "split": e1.read_json(SPIKE / "benchmarks" / "split.json")["seed"],
        "fusion": strip(frep),
        "fitted_fusion_deployed": {k: f.name for k, f in fitted.items()},
        "rerank": rr,
        "latency": lat,
        "adr009": adr009(rr, lat),
        "thresholds": threshold_report(data, base, fitted, runs),
        "constants": {
            "precision_target": PRECISION_TARGET,
            "min_support": MIN_SUPPORT,
            "useful_loss_max": USEFUL_LOSS_MAX,
            "rerank_depth": RERANK_DEPTH,
        },
        "pending": pending,
        "evaluate_peak_mb": round(
            getattr(psutil.Process().memory_info(), "peak_wset", 0) / 2**20, 1
        ),
    }
    write_json(SPIKE / "results.json", out)
    print(json.dumps(out["adr009"], indent=1))
    for scorer, res in out["thresholds"].items():
        for kind, r in res.items():
            if "fit_on_dev" in r:
                h = r["heldout"]
                print(
                    f"{scorer:34s} {kind:10s} th={r['fit_on_dev']['tau_high']:.4f} "
                    f"m={r['fit_on_dev']['margin']:.4f} low={r['fit_on_dev']['tau_low']:.4f} | "
                    f"conf {h['confident_share']['value']} prec "
                    f"{h['confident_precision']['value']} {h['confident_precision']['ci']} | "
                    f"amb {h['ambiguous_share']['value']} | ins {h['insufficient_share']['value']}"
                )
    if pending:
        print("PENDING:", *pending, sep="\n  ")
    return 0


if __name__ == "__main__":
    sys.exit(main())
