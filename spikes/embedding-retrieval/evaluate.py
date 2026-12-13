"""Evaluate BM25 variants, dense models (from cached embeddings) and RRF hybrids (spike E1).

Never embeds anything: dense configurations are read from ``data/index/e1/<model>/`` (written
by ``embed.py index`` and ``embed.py queries``). A configuration whose cache is missing or
incomplete is listed under ``pending`` in ``results.json`` instead of failing the run, so the
script can be re-run after a long background build.

Benchmarks: Q-occ (300), Q-skill = Q-skill-alt (100) + Q-skill-cv (50); see build_bench.py.
Occupation queries search the occupation index only, skill queries the skill index only.
Metrics: hit@1, hit@5, MRR@10 (percent) with bootstrap 95 % intervals (2 000 resamples, seed
fixed); paired bootstrap differences against the BM25-hu baseline and the best hybrid.

    uv run --no-project --python 3.12 --with numpy==2.5.5 --with bm25s==0.3.17 \
        --with PyStemmer==3.2.1 --with psutil==7.2.2 \
        python spikes/embedding-retrieval/evaluate.py
"""

from __future__ import annotations

import json
import sys
import time
from typing import Any

import numpy as np
from common import (
    BENCH_DIR,
    INDEX_DIR,
    KINDS,
    MODELS,
    SPIKE,
    Tokenizer,
    bm25_fields,
    by_kind,
    first_rank,
    hardware_profile,
    load_corpus,
    paired_diff_ci,
    per_query,
    percentile,
    rrf,
    summarise,
    write_json,
)

DEPTH = 100
BENCH_FILES = ("q_occ", "q_skill_alt", "q_skill_cv")
BENCHMARKS = {  # reported benchmark -> source files
    "q_occ": ("q_occ",),
    "q_skill": ("q_skill_alt", "q_skill_cv"),
    "q_skill_alt": ("q_skill_alt",),
    "q_skill_cv": ("q_skill_cv",),
}
BASELINE = "bm25_hu"
DENSE_ORDER = ["e5-small-fp32", "e5-small-qint8", "e5-base-fp32", "e5-base-qint8", "bge-m3-fp32"]
BUILD_LIMIT_MIN = 15.0  # ADR-008
WITHIN_POINTS = 3.0  # ADR-008


def load_queries() -> list[dict[str, Any]]:
    out = []
    for name in BENCH_FILES:
        bench = json.loads((BENCH_DIR / f"{name}.json").read_text(encoding="utf-8"))
        kind = "occupation" if name == "q_occ" else "skill"
        for it in bench["items"]:
            out.append({"file": name, "kind": kind, "text": it["text"], "gold": it["gold"]})
    return out


def topk(scores: np.ndarray, k: int = DEPTH) -> list[int]:
    k = min(k, len(scores))
    part = np.argpartition(-scores, k - 1)[:k]
    # stable tie-break by document index
    return [int(i) for i in sorted(part, key=lambda i: (-float(scores[i]), int(i)))]


class Bm25:
    def __init__(self, texts: list[str], lang: str, stem: bool) -> None:
        import bm25s

        self.tok = Tokenizer(lang, stem)
        self.model = bm25s.BM25()  # Lucene variant, k1=1.5, b=0.75 (bm25s defaults)
        self.model.index([self.tok(t) or ["\x00"] for t in texts], show_progress=False)
        self.n = len(texts)

    def rank(self, query: str) -> list[int]:
        toks = self.tok(query)
        if not toks:
            return []
        scores = self.model.get_scores(toks)
        if not np.any(scores > 0):
            return []
        return [i for i in topk(scores) if scores[i] > 0]


def bm25_runs(kinds: dict[str, list[dict[str, Any]]], queries: list[dict[str, Any]]) -> Any:
    specs = {
        "bm25_hu": ("hu", True, True),
        "bm25_hu_nostem": ("hu", False, True),
        "bm25_hu_labels": ("hu", True, False),
        "bm25_en": ("en", True, False),
        "bm25_en_desc": ("en", True, True),
    }
    rankings: dict[str, list[list[int]]] = {name: [] for name in specs}
    times: dict[str, list[float]] = {name: [] for name in specs}
    build_s: dict[str, float] = {}
    for name, (lang, stem, desc) in specs.items():
        t0 = time.perf_counter()
        idx = {
            k: Bm25([bm25_fields(r, lang, "bench", desc) for r in kinds[k]], lang, stem)
            for k in KINDS
        }
        build_s[name] = round(time.perf_counter() - t0, 2)
        for q in queries:
            t1 = time.perf_counter()
            rankings[name].append(idx[q["kind"]].rank(q["text"]))
            times[name].append(time.perf_counter() - t1)
    return rankings, times, build_s


def load_dense(model: str, config: str, n_docs: int) -> np.ndarray | None:
    d = INDEX_DIR / model / f"bench-{config}"
    meta_path = d / "meta.json"
    if not meta_path.exists():
        return None
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if not meta.get("complete"):
        return None
    mat = np.zeros((n_docs, MODELS[model].dim), dtype=np.float32)
    seen = 0
    for p in sorted(d.glob("chunk_*.npz")):
        if ".tmp" in p.name:
            continue
        z = np.load(p)
        mat[z["idx"]] = z["vec"]
        seen += len(z["idx"])
    if seen != n_docs:
        return None
    return mat


def dense_runs(
    model: str, mat: np.ndarray, queries: list[dict[str, Any]], offsets: dict[str, tuple[int, int]]
) -> tuple[list[list[int]], list[float], np.ndarray] | None:
    qpath = INDEX_DIR / model / "queries.npz"
    if not qpath.exists():
        return None
    z = np.load(qpath)
    if list(z["texts"]) != [q["text"] for q in queries]:
        print(f"{model}: cached query texts differ from the benchmarks; re-run embed queries")
        return None
    out, times = [], []
    for q, v in zip(queries, z["vec"], strict=True):
        lo, hi = offsets[q["kind"]]
        t0 = time.perf_counter()
        scores = mat[lo:hi] @ v
        ranked = topk(scores)
        times.append(time.perf_counter() - t0)
        out.append(ranked)
    return out, times, z["latency_s"]


def evaluate(
    rankings: list[list[int]], queries: list[dict[str, Any]], gold: list[set[int]]
) -> tuple[dict[str, Any], dict[str, list[int | None]]]:
    ranks_by: dict[str, list[int | None]] = {}
    res = {}
    for bench, files in BENCHMARKS.items():
        ranks = [
            first_rank(r, g)
            for r, g, q in zip(rankings, gold, queries, strict=True)
            if q["file"] in files
        ]
        ranks_by[bench] = ranks
        res[bench] = summarise(ranks)
    return res, ranks_by


def speed_info(model: str) -> dict[str, Any]:
    base = INDEX_DIR / model
    info: dict[str, Any] = {}
    for p in sorted(base.glob("speed-*.json")):
        info[p.stem] = json.loads(p.read_text(encoding="utf-8"))
    for p in sorted(base.glob("queries-t*.json")):
        info[p.stem] = json.loads(p.read_text(encoding="utf-8"))
    for d in sorted(base.glob("bench-*")):
        mp = d / "meta.json"
        if mp.exists():
            m = json.loads(mp.read_text(encoding="utf-8"))
            info[f"index-{d.name}"] = {
                k: m.get(k)
                for k in (
                    "complete",
                    "docs",
                    "docs_per_s",
                    "embed_seconds_total",
                    "tokens_mean",
                    "truncated_docs",
                )
            } | {"peak_mb": max((r.get("peak_mb", 0) for r in m["runs"]), default=None)}
    return info


def main() -> int:
    import psutil

    kinds = by_kind(load_corpus())
    offsets: dict[str, tuple[int, int]] = {}
    start = 0
    for k in KINDS:
        offsets[k] = (start, start + len(kinds[k]))
        start += len(kinds[k])
    n_docs = start
    local = {k: {r["uri"]: i for i, r in enumerate(kinds[k])} for k in KINDS}
    queries = load_queries()
    gold = [{local[q["kind"]][u] for u in q["gold"]} for q in queries]

    rankings, times, build_s = bm25_runs(kinds, queries)
    rankings["bm25_huen"] = [
        rrf([a, b]) for a, b in zip(rankings["bm25_hu"], rankings["bm25_en"], strict=True)
    ]
    times["bm25_huen"] = [a + b for a, b in zip(times["bm25_hu"], times["bm25_en"], strict=True)]

    pending: list[str] = []
    dense_meta: dict[str, Any] = {}
    for model in DENSE_ORDER:
        for config in ("labels", "labels_desc"):
            name = f"{model}:{config}"
            mat = load_dense(model, config, n_docs)
            if mat is None:
                pending.append(f"dense {name} (no complete cache)")
                continue
            got = dense_runs(model, mat, queries, offsets)
            if got is None:
                pending.append(f"dense {name} (no query embeddings)")
                continue
            r, t, emb_lat = got
            rankings[f"dense:{name}"] = r
            times[f"dense:{name}"] = [a + b for a, b in zip(t, emb_lat, strict=True)]
            hybrid, hybrid2, hybrid_w = [], [], []
            fuse_t = []
            for h, e, d in zip(rankings["bm25_hu"], rankings["bm25_en"], r, strict=True):
                t0 = time.perf_counter()
                hybrid.append(rrf([h, e, d]))
                fuse_t.append(time.perf_counter() - t0)
                hybrid2.append(rrf([h, d]))
                hybrid_w.append(rrf([h, e, d], weights=(1.0, 1.0, 2.0)))
            rankings[f"hybrid:{name}"] = hybrid
            rankings[f"hybrid_hu:{name}"] = hybrid2
            # Exploratory only (weights chosen after seeing results; not in the decision rule).
            rankings[f"hybrid_w2:{name}"] = hybrid_w
            times[f"hybrid:{name}"] = [
                a + b + c + d + f
                for a, b, c, d, f in zip(
                    times["bm25_hu"], times["bm25_en"], t, emb_lat, fuse_t, strict=True
                )
            ]
            dense_meta[name] = {
                "dense_search_p50_ms": round(1000 * percentile(t, 50), 2),
                "query_embed_p50_ms": round(1000 * percentile(emb_lat, 50), 1),
                "query_embed_p95_ms": round(1000 * percentile(emb_lat, 95), 1),
            }

    configs: dict[str, Any] = {}
    ranks_all: dict[str, dict[str, list[int | None]]] = {}
    for name, r in rankings.items():
        res, ranks_all[name] = evaluate(r, queries, gold)
        if name in times:
            res["latency_ms"] = {
                "p50": round(1000 * percentile(times[name], 50), 2),
                "p95": round(1000 * percentile(times[name], 95), 2),
            }
        configs[name] = res

    # Paired differences (hit@5 and MRR@10, points) vs the baseline.
    for name in configs:
        if name == BASELINE:
            continue
        configs[name]["vs_baseline"] = {
            bench: {
                m: paired_diff_ci(
                    per_query(ranks_all[name][bench])[m], per_query(ranks_all[BASELINE][bench])[m]
                )
                for m in ("hit@5", "mrr@10")
            }
            for bench in BENCHMARKS
        }
    # Fusion vs dense alone: does adding the BM25 lists help or hurt? (hybrid - dense)
    for name in configs:
        if name.startswith(("hybrid:", "hybrid_hu:", "hybrid_w2:")):
            dense = "dense:" + name.split(":", 1)[1]
            configs[name]["vs_dense"] = {
                bench: {
                    m: paired_diff_ci(
                        per_query(ranks_all[name][bench])[m], per_query(ranks_all[dense][bench])[m]
                    )
                    for m in ("hit@1", "hit@5", "mrr@10")
                }
                for bench in BENCHMARKS
            }

    # Document configuration effect (labels_desc - labels) per model, dense and hybrid (Q21).
    doc_effect: dict[str, Any] = {}
    for name in configs:
        if name.endswith(":labels_desc") and name.replace(":labels_desc", ":labels") in configs:
            other = name.replace(":labels_desc", ":labels")
            doc_effect[name] = {
                bench: {
                    m: paired_diff_ci(
                        per_query(ranks_all[name][bench])[m], per_query(ranks_all[other][bench])[m]
                    )
                    for m in ("hit@1", "hit@5", "mrr@10")
                }
                for bench in BENCHMARKS
            }

    larger = larger_vs_small(configs, ranks_all)
    verdict = decision(configs, ranks_all)
    verdict["q27_larger_model_check"] = {
        name: {"vs": v["vs"], "q27": v["q27"]} for name, v in larger.items()
    }
    out = {
        "spike": "E1 embedding-retrieval",
        "release": "v1.2.1",
        "benchmarks": {b: sum(q["file"] in f for q in queries) for b, f in BENCHMARKS.items()},
        "hardware": hardware_profile(),
        "bm25_build_s_both_kinds": build_s,
        "bm25": "bm25s 0.3.17 Lucene BM25 k1=1.5 b=0.75; tokens: lower-case \\w{2,}, short "
        "stop-word list, Snowball stemmer (PyStemmer 3.2.1); fusion RRF k=60 on top-100 lists",
        "configs": configs,
        "dense_latency": dense_meta,
        "speed": {m: speed_info(m) for m in DENSE_ORDER if (INDEX_DIR / m).exists()},
        "doc_config_effect_labels_desc_minus_labels": doc_effect,
        "larger_vs_e5_small_fp32": larger,
        "decision_adr008": verdict,
        "pending": pending,
        # First gold rank (None = not in the top-100) per Q-skill-cv phrase, for error analysis.
        "q_skill_cv_ranks": {
            "ids": [f"cv{i + 1:02d}" for i in range(len(ranks_all[BASELINE]["q_skill_cv"]))],
            **{name: r["q_skill_cv"] for name, r in ranks_all.items()},
        },
        "evaluate_peak_mb": round(
            getattr(psutil.Process().memory_info(), "peak_wset", 0) / 2**20, 1
        ),
    }
    write_json(SPIKE / "results.json", out)
    print_table(configs)
    print(json.dumps(verdict, indent=2, ensure_ascii=False))
    if pending:
        print("PENDING:", *pending, sep="\n  ")
    return 0


def full_build_minutes(model: str, config: str, threads: int = 4) -> float | None:
    """Full prod-index build time on the reference machine (stratified speed sample)."""
    p = INDEX_DIR / model / f"speed-prod-{config}-t{threads}.json"
    if not p.exists():
        return None
    return float(json.loads(p.read_text(encoding="utf-8"))["full_build_min_by_tokens"])


REQUIRED_MODELS = ("e5-small-fp32", "e5-base-fp32", "bge-m3-fp32")  # the three ADR-008 models


def decision(configs: dict[str, Any], ranks_all: dict[str, Any]) -> dict[str, Any]:
    """ADR-008: the smallest model whose hybrid hit@5 is within 3 points of the best hybrid on
    both Q-occ and Q-skill and whose full index builds in <= 15 min. STATUS Q26: ingestion uses
    8 threads, so the limit is checked on the 8-thread estimate (the 4-thread one, which is
    slower, where no 8-thread sample exists); the 4-thread estimate is reported next to it.

    Among eligible configurations of the smallest model, the one with the higher
    hit@5 sum (Q-occ + Q-skill) is reported; fp32 vs qint8 and labels vs labels_desc are
    serving and document choices of the same model, reported side by side.
    """
    hybrids = [n for n in configs if n.startswith("hybrid:")]
    if not hybrids:
        return {"status": "no hybrid configuration available"}
    best = {b: max(hybrids, key=lambda n: configs[n][b]["hit@5"]) for b in ("q_occ", "q_skill")}
    rows = []
    for n in hybrids:
        _, model, config = n.split(":")
        row: dict[str, Any] = {"config": n, "params_m": MODELS[model].params_m}
        ok = True
        for b in ("q_occ", "q_skill"):
            gap = configs[best[b]][b]["hit@5"] - configs[n][b]["hit@5"]
            diff = paired_diff_ci(
                per_query(ranks_all[n][b])["hit@5"], per_query(ranks_all[best[b]][b])["hit@5"]
            )
            row[f"{b}_hit@5"] = configs[n][b]["hit@5"]
            row[f"{b}_gap_to_best"] = round(gap, 1)
            row[f"{b}_paired_diff_ci"] = diff
            ok &= gap <= WITHIN_POINTS
        t4 = full_build_minutes(model, config)
        t8 = full_build_minutes(model, config, 8)
        mins = t8 if t8 is not None else t4
        row["full_build_min_t4"] = t4
        row["full_build_min_t8"] = t8
        row["within_3_points"] = ok
        row["build_ok"] = mins is not None and mins <= BUILD_LIMIT_MIN
        row["eligible"] = ok and row["build_ok"]
        rows.append(row)
    rows.sort(key=lambda r: (r["params_m"], -(r["q_occ_hit@5"] + r["q_skill_hit@5"])))
    winner = next((r["config"] for r in rows if r["eligible"]), None)
    # Q26: fp32 is the deployed default; qint8 is only a HW_PROFILE option behind a VNNI check.
    deployed = winner
    if winner and "-qint8:" in winner:
        fp32 = winner.replace("-qint8:", "-fp32:")
        if any(r["config"] == fp32 and r["eligible"] for r in rows):
            deployed = fp32
    measured = {n.split(":")[1] for n in hybrids}
    pending = [m for m in REQUIRED_MODELS if m not in measured]
    return {
        "rule": "smallest model with hybrid hit@5 within 3 points of the best hybrid on Q-occ "
        "and Q-skill, full index <= 15 min (stratified speed sample, prod documents, 8 threads "
        "per STATUS Q26)",
        "status": "provisional" if pending else "final",
        "models_without_quality_run": pending,
        "best_hybrid": best,
        "candidates": rows,
        "winner": winner,
        "deployed_choice_q26": deployed,
    }


SMALL = "e5-small-fp32"
LARGER = ("e5-base-fp32", "bge-m3-fp32")
Q27_POINTS = 3.0


def larger_vs_small(configs: dict[str, Any], ranks_all: dict[str, Any]) -> dict[str, Any]:
    """Paired differences (larger - e5-small fp32) for the same retriever and documents.

    STATUS Q27: a larger model is preferred only on a clear gain, i.e. the paired 95 % interval
    of the hit@5 gain lies entirely above 3 points on Q-occ or on Q-skill (the two ADR-008
    benchmarks). With STATUS Q25 dense-only is a candidate retriever, so the check is applied
    to dense-only as well as to the hybrid.
    """
    out: dict[str, Any] = {}
    for kind in ("dense", "hybrid"):
        for model in LARGER:
            for config in ("labels_desc", "labels"):
                name, ref = f"{kind}:{model}:{config}", f"{kind}:{SMALL}:{config}"
                if name not in configs or ref not in configs:
                    continue
                diffs = {
                    bench: {
                        m: paired_diff_ci(
                            per_query(ranks_all[name][bench])[m],
                            per_query(ranks_all[ref][bench])[m],
                        )
                        for m in ("hit@1", "hit@5", "mrr@10")
                    }
                    for bench in BENCHMARKS
                }
                clear = {b: diffs[b]["hit@5"]["lo"] > Q27_POINTS for b in ("q_occ", "q_skill")}
                out[name] = {
                    "vs": ref,
                    "diff": diffs,
                    "q27": clear | {"clears_bar": any(clear.values())},
                }
    return out


def print_table(configs: dict[str, Any]) -> None:
    cols = ("q_occ", "q_skill", "q_skill_alt", "q_skill_cv")
    print(f"{'config':44s}" + "".join(f"{c:>22s}" for c in cols))
    for name, res in configs.items():
        cells = "".join(
            f"{res[c]['hit@1']:6.1f}{res[c]['hit@5']:6.1f}{res[c]['mrr@10']:6.1f}    " for c in cols
        )
        print(f"{name:44s}{cells}")


if __name__ == "__main__":
    sys.exit(main())
