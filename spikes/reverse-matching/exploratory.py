"""POST HOC analyses of spike M1 part 2: written AFTER the results of ``evaluate.py`` were seen.

They explain the result and feed the follow-up; they never enter the M1 decision, whose protocol
was fixed beforehand. All fitted values are still cross-fitted (fit on one half, report on the
other). Writes ``results/exploratory.json``.

1. A with a fitted cut. B and C have fitted cuts, A kept the catalogue ``tau_low`` (0.851), which
   rejected 171 of its 265 mentions. Here A gets (a) the cut that maximises the macro essential F1
   of the fitting half (B's objective) and (b) the Q50 ``tau_low`` refitted on CV sentences.
2. Reviewer ceiling: the recall a perfect human reviewer could reach from each method's offers.
3. Auto-accept band for B (STATUS Q32, R1 rule): the largest share with precision >= 90 % and at
   least 15 skills on the fitting half, then its precision on the other half.

    uv run ... python spikes/reverse-matching/exploratory.py
"""

from __future__ import annotations

import sys
from typing import Any

import evaluate as ev
import m1_common as m

PRECISION_TARGET, MIN_SUPPORT = 0.90, 15  # spikes/reranker/results.json -> constants


def a_scores(norm: dict[str, Any], gold: dict[str, m.CvGold]) -> ev.Scores:
    """Best cosine per skill over the mentions whose fused top-1 it is; exact match -> 1.0."""
    out: ev.Scores = {}
    for cv in gold:
        sc: dict[str, float] = {}
        for men in norm["cvs"][cv]["mentions"]:
            if men["verdict"] == "exact":
                sc[men["exact_uri"]] = 1.0
            elif men["top"]:
                top = men["top"][0]
                sc[top["uri"]] = max(sc.get(top["uri"], 0.0), top["cos"])
        out[cv] = sc
    return out


def ceiling(offers: ev.Preds, gold: dict[str, m.CvGold]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for scope in ev.SCOPES:
        rec = [len(offers[c] & g.gold_set(scope)) / len(g.gold_set(scope)) for c, g in gold.items()]
        out[f"{scope}_recall_ceiling"] = m.r(100 * sum(rec) / len(rec))
    out["offered_skills_per_cv"] = m.r(sum(len(offers[c]) for c in gold) / len(gold))
    return out


def band(scores: ev.Scores, gold: dict[str, m.CvGold]) -> list[dict[str, Any]]:
    out = []
    for f in m.folds():
        pairs = {
            h: [(s, gold[c].covered[u]) for c in f[h] for u, s in scores[c].items()]
            for h in ("fit", "report")
        }
        feasible = []
        for t in sorted({s for s, _ in pairs["fit"]}):
            sel = [ok for s, ok in pairs["fit"] if s >= t]
            if len(sel) >= MIN_SUPPORT and sum(sel) / len(sel) >= PRECISION_TARGET:
                feasible.append(t)
        row: dict[str, Any] = {"fold": f["name"], "tau": min(feasible) if feasible else None}
        if feasible:
            sel = [ok for s, ok in pairs["report"] if s >= min(feasible)]
            row |= {"report_n": len(sel), "report_correct": sum(sel)}
        else:
            ranked = sorted(pairs["fit"], reverse=True)[:MIN_SUPPORT]
            row["fit_precision_of_top_15"] = m.r(100 * sum(ok for _, ok in ranked) / MIN_SUPPORT)
        out.append(row)
    return out


def main() -> int:
    b = m.read_json(m.RESULTS / "b_scores.json")
    norm = m.read_json(m.RESULTS / "a_normalised.json")
    llm = ev.c_answers(m.read_json(m.RESULTS / "c_raw.json"))
    bsc = ev.b_scores(b, "main")
    out: dict[str, Any] = {"about": "POST HOC; not part of the M1 decision (see exploratory.py)"}
    for version in ("main", "flipped"):
        gold = m.load_gold(flipped=version == "flipped")
        cvs, idx = list(gold), m.boot_idx(len(gold))
        asc = a_scores(norm, gold)
        fitted, params = ev.crossfit_b(asc, gold)
        q50 = {f["fold"]: f["tau_low_refit"] for f in ev.q50(b, m.load_gold())["folds"]}
        sent = {
            c: {u for u, s in asc[c].items() if s >= q50[f["name"]]}
            for f in m.folds()
            for c in f["report"]
        }
        pb = ev.per_cv(ev.crossfit_b(bsc, gold)[0], gold)
        pc = ev.per_cv(ev.crossfit_c(bsc, llm, gold)[0], gold)
        res: dict[str, Any] = {"a_fitted_params": params, "a_q50_taus": q50}
        for name, preds in (("A_fitted_cut", fitted), ("A_q50_tau", sent)):
            pa = ev.per_cv(preds, gold)
            res[name] = {
                "summary": ev.summarise(pa, cvs, idx),
                "ranking": ev.ranking(pa, gold),
            }
            for x, px in (("B", pb), ("C", pc)):
                d = ev.paired(px, pa, cvs, idx)
                res[f"{x}-{name}"] = {"diff": d["essential"], "rule": ev.rule(d)}
        out[version] = res
        if version == "main":
            offers = {
                "A_tau_0.851_top5": lambda men: men["verdict"] != "insufficient",
                "A_no_cut_top5": lambda men: True,
            }
            out["reviewer_ceiling"] = {
                k: ceiling(
                    {
                        c: {
                            h["uri"]
                            for men in norm["cvs"][c]["mentions"]
                            if keep(men)
                            for h in men["top"]
                        }
                        for c in gold
                    },
                    gold,
                )
                for k, keep in offers.items()
            }
            out["reviewer_ceiling"]["B_all_top3_proposals"] = ceiling(
                {c: set(bsc[c]) for c in gold}, gold
            )
            out["b_auto_accept_band"] = band(bsc, gold)
    m.write_json(m.RESULTS / "exploratory.json", out)
    for version in ("main", "flipped"):
        r = out[version]
        print(
            version, "A taus", [round(p["theta"], 4) for p in r["a_fitted_params"]], r["a_q50_taus"]
        )
        for name in ("A_fitted_cut", "A_q50_tau"):
            s = r[name]["summary"]
            print(" ", name, {k: ev.fmt_ci(v) for k, v in s["essential"].items()}, "all F1",
                  ev.fmt_ci(s["all"]["f1"]), "MAE", ev.fmt_ci(s["coverage_mae"]),
                  "pairs", r[name]["ranking"]["pairs_correct"])  # fmt: skip
            for x in ("B", "C"):
                d = r[f"{x}-{name}"]
                print("   ", x, "- A: F1", ev.fmt_d(d["diff"]["f1"]), "P",
                      ev.fmt_d(d["diff"]["precision"]), "point", d["rule"]["point"],
                      "Q14", d["rule"]["cautious_q14"])  # fmt: skip
    print("ceilings", out["reviewer_ceiling"])
    print("B band", out["b_auto_accept_band"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
