"""Method B of spike M1 (no LLM): every CV sentence searches the target occupation's skills.

Per CV (masked text, ``m1_common.cv_text``): each usable sentence unit is a query of the
production skill search in filtered mode (``m1_common.SkillSearch``: BM25-hu, BM25-en and e5-small
dense, weighted RRF 0.5 / 0.5 / 1, k = 20). A sentence *proposes* the skills in its fused top-K;
a skill's score is the highest dense cosine among the sentences that propose it. Thresholds are
NOT fitted here (``evaluate.py`` cross-fits them); this script only writes the scores.

Variants written to ``results/b_scores.json``:
  main          labels_desc documents (production, STATUS Q21), K = 3
  labels        labels-only documents (Q21 sensitivity), K = 3
  k1, k5        labels_desc, K = 1 / K = 5 (descriptive)
plus, for the main variant, every unit's fused top-5 and top-1 cosine (Q50 tau_low refit) and the
search the flagged injection line would have produced (diagnostic only; it is never evidence).

    uv run ... python spikes/reverse-matching/method_b.py
"""

from __future__ import annotations

import sys
import time
from typing import Any

import m1_common as m

VARIANTS = {
    "main": ("labels_desc", 3),
    "labels": ("labels", 3),
    "k1": ("labels_desc", 1),
    "k5": ("labels_desc", 5),
}


def run_config(
    doc_config: str, ks: list[int], gold: dict[str, m.CvGold]
) -> tuple[dict[int, dict[str, Any]], dict[str, Any], dict[str, Any]]:
    search = m.SkillSearch(doc_config=doc_config)
    search.embed_queries(["bemelegítés"] * 5)  # warm-up, discarded
    by_k: dict[int, dict[str, Any]] = {k: {} for k in ks}
    units_out: dict[str, Any] = {}
    timing: dict[str, Any] = {}
    for cv_id, g in gold.items():
        filt = sorted(g.importance)
        search.ensure_docs(filt)  # index build cost, not per-CV query cost
        t = m.cv_text(cv_id)
        t0 = time.perf_counter()
        usable = t.usable_units
        vecs = search.embed_queries([u.text for u in usable])
        results = [
            search.search(u.text, u.text, v, filt, exact_variants=(u.text,))
            for u, v in zip(usable, vecs, strict=True)
        ]
        timing[cv_id] = {"units": len(usable), "seconds": round(time.perf_counter() - t0, 3)}
        for k in ks:
            best: dict[str, dict[str, Any]] = {}
            for u, res in zip(usable, results, strict=True):
                top = res.hits[:k]
                if res.verdict == "exact" and res.exact_uri:
                    top = [h for h in res.hits if h.uri == res.exact_uri][:1] + top
                for h in top:
                    s = 1.0 if res.exact_uri == h.uri else h.cos
                    cur = best.setdefault(h.uri, {"score": -1.0, "sentences": []})
                    cur["sentences"].append({"unit": u.idx, "line": u.line, "cos": round(h.cos, 5)})
                    cur["score"] = max(cur["score"], s)
            for v in best.values():
                v["sentences"].sort(key=lambda x: (-x["cos"], x["unit"]))
                v["sentences"] = v["sentences"][:3]
                v["score"] = round(v["score"], 6)
            by_k[k][cv_id] = best
        units_out[cv_id] = [
            {
                "unit": u.idx,
                "line": u.line,
                "text": u.text,
                "top1_cos": round(res.hits[0].cos, 6) if res.hits else None,
                "top5": [h.uri for h in res.hits[:5]],
                "verdict_catalogue_tau": res.verdict,
            }
            for u, res in zip(usable, results, strict=True)
        ]
        excluded = [u for u in t.units if u.excluded == "injection"]
        if excluded:
            ev = search.embed_queries([u.text for u in excluded])
            units_out[cv_id + "#flagged"] = [
                {
                    "unit": u.idx,
                    "line": u.line,
                    "text": u.text,
                    "top3": [
                        {"uri": h.uri, "cos": round(h.cos, 4), "covered_gold": g.covered[h.uri]}
                        for h in search.search(u.text, u.text, v, filt).hits[:3]
                    ],
                }
                for u, v in zip(excluded, ev, strict=True)
            ]
    return by_k, units_out, timing


def main() -> int:
    gold = m.load_gold()
    out: dict[str, Any] = {
        "about": "Method B scores (see method_b.py docstring). Thresholds: evaluate.py.",
        "fusion": f"rrf(hu={m.W_HU},en={m.W_EN},dense={m.W_DENSE},k={m.RRF_K})",
        "embedder": m.EMBEDDER,
        "variants": {},
        "hardware": m.e1.hardware_profile(m.THREADS),
        "versions": m.versions(*m.LIBS),
    }
    for doc_config in ("labels_desc", "labels"):
        names = [n for n, (dc, _) in VARIANTS.items() if dc == doc_config]
        ks = sorted({VARIANTS[n][1] for n in names})
        by_k, units, timing = run_config(doc_config, ks, gold)
        for n in names:
            out["variants"][n] = {
                "doc_config": doc_config,
                "k": VARIANTS[n][1],
                "scores": by_k[VARIANTS[n][1]],
            }
        if doc_config == "labels_desc":
            out["units"] = units
            out["timing_per_cv"] = timing
        print(f"{doc_config}: done; per-CV seconds {[v['seconds'] for v in timing.values()]}")
    m.write_json(m.RESULTS / "b_scores.json", out, compact=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
