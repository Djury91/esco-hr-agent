"""Evaluation of spike M1 part 2: cross-fitting, metrics, bootstrap, decision, sensitivities.

Reads ``results/b_scores.json`` (method_b.py), ``results/a_raw.json`` + ``a_normalised.json``
(method_a.py) and ``results/c_raw.json`` (method_c.py); no model, no ONNX. Writes
``results/m1_results.json`` and prints the README tables.

Protocol (fixed before any method ran; spikes/README.md M1, STATUS Q14, Q19-Q21, Q50, Q58, Q68):

- **Cross-fitting (Q19):** fold 1 fits on ``gold.json`` split ``fit`` and reports on ``report``;
  fold 2 swaps them. Every reported number uses out-of-fold (OOF) predictions only.
- **B threshold:** the cosine cut that maximises the macro essential F1 on the fitting half
  (ties -> the higher cut). **C band [lo, hi):** score >= hi -> covered, lo <= score < hi -> the
  LLM answer, score < lo -> not covered; maximise macro essential F1 on the fitting half, ties ->
  fewer LLM calls, then the higher lo, then the higher hi. A has no fitted parameter.
- **A coverage (no human in M1):** a mention counts for its ``exact`` skill, or for the fused top-1
  of an ``ambiguous`` verdict; ``insufficient`` mentions count for nothing. Sensitivity:
  ``exact`` only (the product's pre-confirmation coverage), no tau cut, and an oracle reviewer.
- **Metrics:** per CV precision / recall / F1 (essential and all skills), macro-averaged over CVs;
  coverage = covered essential / all essential; bootstrap 95 % CI with CVs as clusters
  (10 000 resamples, seed 20261213), paired for differences.
- **Decision (spikes/README.md + Q14):** B replaces A if essential F1(B) - F1(A) >= -5 points and
  precision(B) - precision(A) >= -3 points, with the CI lower bounds (not only the point
  estimates) clearing both limits; otherwise C by the same rule; otherwise A stays.
- **Q68:** everything (fits included) re-run with the 19 judgment calls flipped; if the decision
  or the A/B/C ranking by essential F1 changes, the result is "not decided" and the cautious
  rule applies (B is not chosen; C only if it clears the rule under both label sets; else A).

    uv run ... python spikes/reverse-matching/evaluate.py
"""

from __future__ import annotations

import json
import math
import sys
from collections.abc import Sequence
from typing import Any

import m1_common as m
import numpy as np

SCOPES = ("essential", "all")
METRICS = ("precision", "recall", "f1")
F1_MARGIN, P_MARGIN = -5.0, -3.0  # points; the decision rule of spikes/README.md M1

Preds = dict[str, set[str]]
Scores = dict[str, dict[str, float]]


# --------------------------------------------------------------------------- inputs


def b_scores(b: dict[str, Any], variant: str) -> Scores:
    return {
        c: {u: v["score"] for u, v in d.items()}
        for c, d in b["variants"][variant]["scores"].items()
    }


def a_preds(norm: dict[str, Any], gold: dict[str, m.CvGold], mode: str) -> Preds:
    out: Preds = {}
    for cv_id in gold:
        pred: set[str] = set()
        for men in norm["cvs"][cv_id]["mentions"]:
            if mode == "first_call_only" and men["call"] != "first":
                continue  # Q58 effect: what A finds without the continuation call
            if men["verdict"] == "exact":
                pred.add(men["exact_uri"])
            elif mode == "exact_only":
                continue
            elif mode == "oracle":
                if men["verdict"] == "ambiguous":
                    pred |= {h["uri"] for h in men["top"] if gold[cv_id].covered[h["uri"]]}
            elif (mode == "no_tau" or men["verdict"] == "ambiguous") and men["top"]:
                pred.add(men["top"][0]["uri"])
        out[cv_id] = pred
    return out


def c_answers(c: dict[str, Any]) -> dict[tuple[str, str], bool]:
    return {tuple(k.split("|", 1)): bool(v["covered"]) for k, v in c["items"].items()}  # type: ignore[misc]


# --------------------------------------------------------------------------- fitting


def crossfit_b(scores: Scores, gold: dict[str, m.CvGold]) -> tuple[Preds, list[dict[str, Any]]]:
    preds: Preds = {}
    params = []
    for f in m.folds():
        t, fit_f1 = m.fit_threshold(scores, gold, f["fit"])
        params.append({"fold": f["name"], "theta": t, "fit_macro_ess_f1": fit_f1})
        for c in f["report"]:
            preds[c] = {u for u, s in scores[c].items() if s >= t}
    return preds, params


def band_pred(sc: dict[str, float], cv: str, llm: dict[tuple[str, str], bool], lo: float,
              hi: float) -> tuple[set[str], int]:  # fmt: skip
    pred, n = set(), 0
    for u, s in sc.items():
        if s >= hi:
            pred.add(u)
        elif s >= lo:
            n += 1
            if llm[(cv, u)]:
                pred.add(u)
    return pred, n


def fit_band(
    scores: Scores, llm: dict[tuple[str, str], bool], gold: dict[str, m.CvGold], cvs: list[str]
) -> tuple[float, float, float]:
    cands = sorted({s for c in cvs for s in scores[c].values()} | {math.inf})
    best: tuple[float, int, float, float] | None = None
    for i, lo in enumerate(cands):
        for hi in cands[i:]:
            f, n = 0.0, 0
            for c in cvs:
                p, k = band_pred(scores[c], c, llm, lo, hi)
                f += m.cv_metrics(p, gold[c])["essential"]["f1"]
                n += k
            f /= len(cvs)
            key = (round(f, 12), -n, lo, hi)
            if best is None or key > (round(best[0], 12), -best[1], best[2], best[3]):
                best = (f, n, lo, hi)
    assert best is not None
    return best[2], best[3], best[0]


def crossfit_c(
    scores: Scores, llm: dict[tuple[str, str], bool], gold: dict[str, m.CvGold]
) -> tuple[Preds, dict[str, int], list[dict[str, Any]]]:
    preds: Preds = {}
    n_llm: dict[str, int] = {}
    params = []
    for f in m.folds():
        lo, hi, fit_f1 = fit_band(scores, llm, gold, f["fit"])
        params.append({"fold": f["name"], "lo": lo, "hi": hi, "fit_macro_ess_f1": fit_f1})
        for c in f["report"]:
            preds[c], n_llm[c] = band_pred(scores[c], c, llm, lo, hi)
    return preds, n_llm, params


# --------------------------------------------------------------------------- metrics


def per_cv(preds: Preds, gold: dict[str, m.CvGold]) -> dict[str, dict[str, Any]]:
    return {c: m.cv_metrics(preds[c], gold[c]) for c in gold}


def summarise(pc: dict[str, dict[str, Any]], cvs: list[str], idx: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for scope in SCOPES:
        out[scope] = {}
        for met in METRICS:
            vals = [100 * pc[c][scope][met] for c in cvs]
            lo, hi = m.boot_ci(vals, idx)
            out[scope][met] = {"value": m.r(float(np.mean(vals))), "ci": [m.r(lo), m.r(hi)]}
    err = [100 * pc[c]["coverage_error"] for c in cvs]
    lo, hi = m.boot_ci([abs(e) for e in err], idx)
    out["coverage_mae"] = {"value": m.r(float(np.mean(np.abs(err)))), "ci": [m.r(lo), m.r(hi)]}
    lo, hi = m.boot_ci(err, idx)
    out["coverage_bias"] = {"value": m.r(float(np.mean(err))), "ci": [m.r(lo), m.r(hi)]}
    out["predicted_per_cv"] = m.r(float(np.mean([pc[c]["all"]["n_pred"] for c in cvs])))
    return out


def paired(x: dict[str, Any], a: dict[str, Any], cvs: list[str], idx: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for scope in SCOPES:
        out[scope] = {}
        for met in METRICS:
            d = [100 * (x[c][scope][met] - a[c][scope][met]) for c in cvs]
            lo, hi = m.boot_ci(d, idx)
            out[scope][met] = {"diff": m.r(float(np.mean(d))), "lo": m.r(lo), "hi": m.r(hi)}
    d = [100 * (abs(x[c]["coverage_error"]) - abs(a[c]["coverage_error"])) for c in cvs]
    lo, hi = m.boot_ci(d, idx)
    out["coverage_abs_error"] = {"diff": m.r(float(np.mean(d))), "lo": m.r(lo), "hi": m.r(hi)}
    return out


def rule(d: dict[str, Any]) -> dict[str, Any]:
    f1, p = d["essential"]["f1"], d["essential"]["precision"]
    return {
        "point": f1["diff"] >= F1_MARGIN and p["diff"] >= P_MARGIN,
        "cautious_q14": f1["lo"] >= F1_MARGIN and p["lo"] >= P_MARGIN,
        "f1_diff": f1,
        "precision_diff": p,
    }


def ranking(pc: dict[str, dict[str, Any]], gold: dict[str, m.CvGold]) -> dict[str, Any]:
    """OOF coverage order per occupation vs strong > partial > weak (DESIGN sort key)."""
    meta = m.gold_meta()
    fold_of = {c: f["name"] for f in m.folds() for c in f["report"]}
    out: dict[str, Any] = {"per_occupation": {}, "pairs_correct": 0, "pairs": 0}
    same_fold = [0, 0]
    for occ in meta["occupations"]:
        order = occ["ranking"]
        key = [
            (pc[c]["coverage_pred"], pc[c]["all"]["n_pred"] - pc[c]["essential"]["n_pred"])
            for c in order
        ]
        # essential coverage first (one skill >= 1/40 -> 250), optional count (<= 77) next
        flat = [k[0] * 10_000 + k[1] for k in key]
        tau = m.kendall_tau(flat, [0, 1, 2])
        out["per_occupation"][occ["slug"]] = {
            "kendall_tau": round(tau, 3),
            "coverage_pred": [m.r(100 * k[0]) for k in key],
        }
        for i in range(3):
            for j in range(i + 1, 3):
                ok = flat[i] > flat[j]
                out["pairs"] += 1
                out["pairs_correct"] += ok
                if fold_of[order[i]] == fold_of[order[j]]:
                    same_fold[0] += ok
                    same_fold[1] += 1
    out["mean_kendall_tau"] = round(
        float(np.mean([v["kendall_tau"] for v in out["per_occupation"].values()])), 3
    )
    out["same_fold_pairs_correct"] = f"{same_fold[0]}/{same_fold[1]}"
    return out


def per_fold(pc: dict[str, dict[str, Any]]) -> dict[str, Any]:
    out = {}
    for f in m.folds():
        cvs = f["report"]
        tp = sum(pc[c]["essential"]["tp"] for c in cvs)
        npred = sum(pc[c]["essential"]["n_pred"] for c in cvs)
        out[f["name"]] = {
            "report_cvs": cvs,
            "macro_ess_precision": m.r(100 * m.macro(pc, cvs, "essential", "precision")),
            "macro_ess_f1": m.r(100 * m.macro(pc, cvs, "essential", "f1")),
            "pooled_ess_precision": m.r(100 * tp / npred) if npred else None,
            "pooled_ess_tp_npred": [tp, npred],
        }
    return out


# --------------------------------------------------------------------------- one full run


def run_all(gold: dict[str, m.CvGold], inputs: dict[str, Any]) -> dict[str, Any]:
    cvs = list(gold)
    idx = m.boot_idx(len(cvs))
    b, norm, llm = inputs["b"], inputs["norm"], inputs["llm"]
    preds: dict[str, Preds] = {}
    params: dict[str, Any] = {}
    n_llm_c: dict[str, int] = {}
    preds["A"] = a_preds(norm, gold, "main")
    preds["B"], params["B"] = crossfit_b(b_scores(b, "main"), gold)
    if llm is not None:
        preds["C"], n_llm_c, params["C"] = crossfit_c(b_scores(b, "main"), llm, gold)
    # sensitivities and references
    for mode in ("exact_only", "no_tau", "oracle", "first_call_only"):
        preds[f"A_{mode}"] = a_preds(norm, gold, mode)
    for v in ("labels", "k1", "k5"):
        preds[f"B_{v}"], params[f"B_{v}"] = crossfit_b(b_scores(b, v), gold)
    sc = b_scores(b, "main")
    preds["B_catalogue_tau"] = {
        c: {u for u, s in sc[c].items() if s >= m.TAU_LOW_CATALOGUE} for c in cvs
    }
    if llm is not None:
        preds["C_all"] = {c: {u for u in sc[c] if llm[(c, u)]} for c in cvs}
    pcs = {k: per_cv(p, gold) for k, p in preds.items()}
    res: dict[str, Any] = {"params": params, "methods": {}, "diffs": {}, "rules": {}}
    for k, pc in pcs.items():
        res["methods"][k] = {
            "summary": summarise(pc, cvs, idx),
            "per_fold": per_fold(pc),
            "ranking": ranking(pc, gold),
            "per_cv": {
                c: {
                    s: {mm: m.r(100 * pc[c][s][mm]) for mm in METRICS}
                    | {
                        "tp": pc[c][s]["tp"],
                        "n_pred": pc[c][s]["n_pred"],
                        "n_gold": pc[c][s]["n_gold"],
                    }
                    for s in SCOPES
                }
                | {
                    "coverage_pred": m.r(100 * pc[c]["coverage_pred"]),
                    "coverage_gold": m.r(100 * pc[c]["coverage_gold"]),
                }
                for c in cvs
            },
        }
    if n_llm_c:
        res["methods"]["C"]["llm_calls_per_cv"] = n_llm_c
    # paired differences against A (and the A variants), Q21 labels-only against B
    for a_name in ("A", "A_exact_only", "A_no_tau"):
        for x in ("B", "C"):
            if x in pcs:
                d = paired(pcs[x], pcs[a_name], cvs, idx)
                res["diffs"][f"{x}-{a_name}"] = d
                res["rules"][f"{x}-{a_name}"] = rule(d)
    res["diffs"]["B_labels-B"] = paired(pcs["B_labels"], pcs["B"], cvs, idx)
    res["diffs"]["A-A_first_call_only"] = paired(pcs["A"], pcs["A_first_call_only"], cvs, idx)
    if "C" in pcs:
        res["diffs"]["C-B"] = paired(pcs["C"], pcs["B"], cvs, idx)
    ranks = sorted(
        (k for k in ("A", "B", "C") if k in pcs),
        key=lambda k: -res["methods"][k]["summary"]["essential"]["f1"]["value"],
    )
    res["ranking_by_ess_f1"] = ranks
    res["decision"] = decide(res["rules"], "A")
    res["decision_by_a_variant"] = {
        a: decide(res["rules"], a) for a in ("A", "A_exact_only", "A_no_tau")
    }
    res["_preds"] = preds
    return res


def decide(rules: dict[str, Any], a_name: str) -> dict[str, Any]:
    rb, rc = rules.get(f"B-{a_name}"), rules.get(f"C-{a_name}")
    cautious = "B" if rb and rb["cautious_q14"] else ("C" if rc and rc["cautious_q14"] else "A")
    point = "B" if rb and rb["point"] else ("C" if rc and rc["point"] else "A")
    return {"cautious_q14": cautious, "point_estimates_only": point}


# --------------------------------------------------------------------------- Q50, Q58, costs


def q50(b: dict[str, Any], gold: dict[str, m.CvGold]) -> dict[str, Any]:
    rows = []
    for c, g in gold.items():
        ev: dict[str, list[str]] = {}
        for u, e in g.evidence.items():
            if e and g.covered[u]:
                ev.setdefault(e, []).append(u)
        for unit in b["units"][c]:
            uris = ev.get(unit["text"], [])
            rows.append(
                {
                    "cv": c,
                    "s1": unit["top1_cos"],
                    "evidence": bool(uris),
                    "useful": any(u in unit["top5"] for u in uris),
                }
            )

    def stats(rs: list[dict[str, Any]], tau: float) -> dict[str, Any]:
        def share(sel: list[dict[str, Any]]) -> dict[str, Any]:
            n = len(sel)
            k = sum(r["s1"] < tau for r in sel)
            return {"insufficient": k, "n": n, "share": m.r(100 * k / n) if n else None}

        return {
            "useful": share([r for r in rs if r["useful"]]),
            "evidence": share([r for r in rs if r["evidence"]]),
            "non_evidence": share([r for r in rs if not r["evidence"]]),
            "all": share(rs),
        }

    rule_text = (
        "largest tau sending <= 10 % of the fitting half's useful sentences (gold evidence with "
        "a gold skill in the filtered fused top-5) to insufficient (R1 rule, exact order "
        "statistic)"
    )
    out: dict[str, Any] = {
        "rule": rule_text,
        "catalogue_tau_low": m.TAU_LOW_CATALOGUE,
        "folds": [],
    }
    for f in m.folds():
        fit = [r for r in rows if r["cv"] in f["fit"]]
        rep = [r for r in rows if r["cv"] in f["report"]]
        useful = sorted(r["s1"] for r in fit if r["useful"])
        k = math.floor(m.USEFUL_LOSS_MAX * len(useful))
        tau = useful[k]
        out["folds"].append(
            {
                "fold": f["name"],
                "tau_low_refit": round(tau, 4),
                "n_useful_fit": len(useful),
                "report_at_refit": stats(rep, tau),
                "report_at_catalogue": stats(rep, m.TAU_LOW_CATALOGUE),
            }
        )
    out["all_cvs_at_catalogue"] = stats(rows, m.TAU_LOW_CATALOGUE)
    s1 = [r["s1"] for r in rows]
    out["s1_percentiles"] = dict(
        zip(
            ("p5", "p25", "p50", "p75", "p95"),
            [round(float(x), 4) for x in np.percentile(s1, [5, 25, 50, 75, 95])],
            strict=True,
        )
    )
    return out


def attempts_cost(atts: Sequence[dict[str, Any]]) -> dict[str, float]:
    """Tokens of answered calls; calls and seconds also count calls aborted with an HTTP 5xx."""
    aborted = [e for a in atts if a["done_reason"] != "server_error" for e in a["server_errors"]]
    return {
        "calls": len(atts) + len(aborted),
        "aborted_calls": len(aborted),
        "prompt_tokens": sum(a["prompt_eval_count"] or 0 for a in atts),
        "output_tokens": sum(a["eval_count"] or 0 for a in atts),
        "llm_seconds": sum(a["wall_s"] for a in atts) + sum(e["wall_s"] for e in aborted),
        "cut_off": sum(a["done_reason"] == "length" for a in atts),
        "invalid_final": 0 if atts[-1].get("valid") else 1,
    }


def a_cost(raw: dict[str, Any], norm: dict[str, Any]) -> dict[str, Any]:
    per: dict[str, Any] = {}
    for c, e in raw["cvs"].items():
        atts = list(e["first"]) + list(e["continuation"] or [])
        cost = attempts_cost(atts)
        cost["continuation"] = bool(e["continuation"])
        cost["search_seconds"] = norm["cvs"][c].get("search_seconds")
        cost["mentions_kept"] = norm["cvs"][c]["n_raw_kept"]
        cost["drops"] = norm["cvs"][c]["drops"]
        per[c] = cost
    gold_cvs = [c for c in per if not c.startswith("q58")]
    agg = {
        k: m.r(float(np.mean([per[c][k] for c in gold_cvs])), 1)
        for k in ("calls", "prompt_tokens", "output_tokens", "llm_seconds", "mentions_kept")
    }
    agg["max_llm_seconds"] = m.r(max(per[c]["llm_seconds"] for c in gold_cvs))
    return {"per_cv": per, "mean_over_12_cvs": agg}


def c_cost(
    c: dict[str, Any], n_llm: dict[str, int], llm_keys: dict[str, list[str]]
) -> dict[str, Any]:
    items = c["items"]
    per_item = [attempts_cost(v["attempts"]) for v in items.values()]
    mean = {
        k: m.r(float(np.mean([p[k] for p in per_item])), 2)
        for k in ("calls", "prompt_tokens", "output_tokens", "llm_seconds")
    }
    per_cv = {}
    for cv, keys in llm_keys.items():
        costs = [attempts_cost(items[k]["attempts"]) for k in keys]
        per_cv[cv] = {
            "band_items": n_llm.get(cv, 0),
            "calls": sum(x["calls"] for x in costs),
            "prompt_tokens": sum(x["prompt_tokens"] for x in costs),
            "output_tokens": sum(x["output_tokens"] for x in costs),
            "llm_seconds": m.r(sum(x["llm_seconds"] for x in costs)),
        }
    invalid = sum(not v["valid"] for v in items.values())
    return {
        "per_item_mean": mean,
        "items_judged": len(items),
        "invalid_final": invalid,
        "per_cv_oof_band": per_cv,
        "mean_llm_seconds_per_cv": m.r(float(np.mean([v["llm_seconds"] for v in per_cv.values()]))),
        "mean_calls_per_cv": m.r(float(np.mean([v["calls"] for v in per_cv.values()]))),
    }


def q58(raw: dict[str, Any], norm: dict[str, Any]) -> dict[str, Any]:
    exp = m.read_json(m.SPIKE / "q58" / "expected_lines.json")
    skill_lines = set(exp["skill_lines"])
    out: dict[str, Any] = {"m1_cvs": {}, "dense_cv": {}}
    for c, e in raw["cvs"].items():
        trig = e["continuation_trigger"]
        first_items = (
            len(json.loads(e["first"][-1]["content"])["skills"])
            if e["first"][-1].get("valid")
            else 0
        )
        cont_items = (
            len(json.loads(e["continuation"][-1]["content"])["skills"])
            if e["continuation"] and e["continuation"][-1].get("valid")
            else 0
        )
        row = {
            "first_items": first_items,
            "triggered": trig["triggered"],
            "remaining_lines": len(trig["remaining_lines"]),
            "continuation_items": cont_items,
            "continuation_cost": attempts_cost(e["continuation"]) if e["continuation"] else None,
        }
        if c.startswith("q58"):
            kept = norm["cvs"][c]["mentions"]
            first_lines = {k["line"] for k in kept if k["call"] == "first"} & skill_lines
            all_lines = {k["line"] for k in kept} & skill_lines
            row |= {
                "skill_lines": len(skill_lines),
                "line_recall_first_call": m.r(100 * len(first_lines) / len(skill_lines)),
                "line_recall_with_continuation": m.r(100 * len(all_lines) / len(skill_lines)),
                "missed_skill_lines": sorted(skill_lines - all_lines),
                "first_call_cost": attempts_cost(e["first"]),
            }
            out["dense_cv"] = row
        else:
            out["m1_cvs"][c] = row
    trig = [r for r in out["m1_cvs"].values() if r["triggered"]]
    out["m1_triggered"] = f"{len(trig)}/{len(out['m1_cvs'])}"
    return out


def a_gain_from_continuation(norm: dict[str, Any], gold: dict[str, m.CvGold]) -> dict[str, Any]:
    """TP / FP of essential+optional skills contributed only by continuation mentions."""
    tp = fp = 0
    for c, g in gold.items():
        first, cont = set(), set()
        for men in norm["cvs"][c]["mentions"]:
            u = men["exact_uri"] if men["verdict"] == "exact" else (
                men["top"][0]["uri"] if men["verdict"] == "ambiguous" else None)  # fmt: skip
            if u is None:
                continue
            (first if men["call"] == "first" else cont).add(u)
        only = cont - first
        tp += sum(g.covered[u] for u in only)
        fp += sum(not g.covered[u] for u in only)
    return {"skills_only_from_continuation_tp": tp, "fp": fp}


def a_grade_stats(norm: dict[str, Any], gold: dict[str, m.CvGold]) -> dict[str, Any]:
    cnt = {"exact": 0, "ambiguous": 0, "insufficient": 0}
    top1_gold = {"exact": 0, "ambiguous": 0, "insufficient": 0}
    for c, g in gold.items():
        for men in norm["cvs"][c]["mentions"]:
            v = men["verdict"]
            cnt[v] += 1
            u = men["exact_uri"] if v == "exact" else (men["top"][0]["uri"] if men["top"] else None)
            top1_gold[v] += bool(u and g.covered[u])
    return {"verdicts": cnt, "top1_is_covered_gold": top1_gold}


def evidence_agreement(
    preds: Preds, gold: dict[str, m.CvGold], ev_of: dict[str, dict[str, set[str]]]
) -> dict[str, Any]:
    """Share of true-positive skills whose method evidence contains the gold evidence sentence."""
    ok = n = 0
    for c, g in gold.items():
        for u in preds[c]:
            if g.covered[u] and g.evidence[u]:
                n += 1
                ok += any(g.evidence[u] in s for s in ev_of[c].get(u, set()))
    return {"agree": ok, "tp": n, "share": m.r(100 * ok / n) if n else None}


# --------------------------------------------------------------------------- report


def fmt_ci(x: dict[str, Any]) -> str:
    return f"{x['value']} [{x['ci'][0]}, {x['ci'][1]}]"


def fmt_d(x: dict[str, Any]) -> str:
    return f"{x['diff']:+} [{x['lo']:+}, {x['hi']:+}]"


def print_tables(res: dict[str, Any], flip: dict[str, Any]) -> None:
    names = [k for k in res["methods"] if not k.startswith("_")]
    head = ["Method", "Ess. P", "Ess. R", "Ess. F1", "All P", "All R", "All F1"]
    head += ["Cov. MAE", "Cov. bias", "tau", "pairs"]
    print("\n| " + " | ".join(head) + " |")
    print("|" + "---|" * len(head))
    for k in names:
        s = res["methods"][k]["summary"]
        rk = res["methods"][k]["ranking"]
        cells = [k] + [fmt_ci(s[sc][mm]) for sc in SCOPES for mm in METRICS]
        cells += [fmt_ci(s["coverage_mae"]), fmt_ci(s["coverage_bias"])]
        cells += [str(rk["mean_kendall_tau"]), f"{rk['pairs_correct']}/{rk['pairs']}"]
        print("| " + " | ".join(cells) + " |")
    head = ["Diff", "Ess. F1", "Ess. P", "Ess. R", "All F1", "All P", "rule point", "rule Q14"]
    print("\n| " + " | ".join(head) + " |")
    print("|" + "---|" * len(head))
    for k, d in res["diffs"].items():
        rl = res["rules"].get(k, {})
        cells = [k] + [fmt_d(d["essential"][mm]) for mm in ("f1", "precision", "recall")]
        cells += [fmt_d(d["all"][mm]) for mm in ("f1", "precision")]
        cells += [str(rl.get("point", "")), str(rl.get("cautious_q14", ""))]
        print("| " + " | ".join(cells) + " |")
    print("\nparams", res["params"])
    print("decision", res["decision"], "by A variant", res["decision_by_a_variant"])
    print("ranking", res["ranking_by_ess_f1"], "flipped ranking", flip["ranking_by_ess_f1"])
    print("flipped decision", flip["decision"])


def main() -> int:
    b = m.read_json(m.RESULTS / "b_scores.json")
    raw = m.read_json(m.RESULTS / "a_raw.json")
    norm = m.read_json(m.RESULTS / "a_normalised.json")
    c_path = m.RESULTS / "c_raw.json"
    c = m.read_json(c_path) if c_path.exists() else None
    llm = c_answers(c) if c is not None else None
    if llm is not None:
        need = {(cv, u) for cv, d in b["variants"]["main"]["scores"].items() for u in d}
        if not need <= set(llm):
            sys.exit(f"method C incomplete: {len(need - set(llm))} pairs missing")
    gold = m.load_gold()
    inputs = {"b": b, "norm": norm, "llm": llm}
    main_res = run_all(gold, inputs)
    flip_res = run_all(m.load_gold(flipped=True), inputs)
    decided = (
        main_res["decision"]["cautious_q14"] == flip_res["decision"]["cautious_q14"]
        and main_res["ranking_by_ess_f1"] == flip_res["ranking_by_ess_f1"]
    )
    if decided:
        final = main_res["decision"]["cautious_q14"]
    else:
        c_both = all(
            r["rules"].get("C-A", {}).get("cautious_q14", False) for r in (main_res, flip_res)
        )
        final = "C" if c_both else "A"

    # evidence agreement (main methods)
    units_text = {cv: {u.idx: u.text for u in m.cv_text(cv).units} for cv in gold}
    ev_b = {
        cv: {u: {units_text[cv][v["sentences"][0]["unit"]]} for u, v in d.items()}
        for cv, d in b["variants"]["main"]["scores"].items()
    }
    ev_a: dict[str, dict[str, set[str]]] = {}
    for cv in gold:
        for men in norm["cvs"][cv]["mentions"]:
            for u in (
                [men["exact_uri"]]
                if men["verdict"] == "exact"
                else [h["uri"] for h in men["top"][:1]]
            ):
                ev_a.setdefault(cv, {}).setdefault(u, set()).add(men["evidence"])
    preds = main_res.pop("_preds")
    flip_res.pop("_preds")
    out: dict[str, Any] = {
        "about": "Spike M1 part 2 results (evaluate.py docstring: protocol). Values in points "
        "(0-100); CIs: bootstrap over CVs, 10 000 resamples, seed 20261213; all metrics "
        "out-of-fold (Q19).",
        "gold_sha256": m.e1.sha256_file(m.gold_lib.GOLD),
        "folds": m.folds(),
        "main": main_res,
        "q68_flipped": flip_res,
        "q68": {
            "decided": decided,
            "main_decision": main_res["decision"]["cautious_q14"],
            "flipped_decision": flip_res["decision"]["cautious_q14"],
            "main_ranking": main_res["ranking_by_ess_f1"],
            "flipped_ranking": flip_res["ranking_by_ess_f1"],
        },
        "final_decision": final,
        "q21_labels_only": {
            "diff_vs_production_docs": main_res["diffs"]["B_labels-B"],
            "warn_over_5_points": any(
                abs(main_res["diffs"]["B_labels-B"][s][mm]["diff"]) > 5
                for s in SCOPES
                for mm in METRICS
            ),
        },
        "q50": q50(b, gold),
        "q58": q58(raw, norm),
        "a_continuation_gain": a_gain_from_continuation(norm, gold),
        "a_grades": a_grade_stats(norm, gold),
        "evidence_agreement": {
            "A": evidence_agreement(preds["A"], gold, ev_a),
            "B": evidence_agreement(preds["B"], gold, ev_b),
        },
        "b_flagged_line_diagnostic": {
            k: v for k, v in b["units"].items() if k.endswith("#flagged")
        },
        "cost": {
            "A": a_cost(raw, norm),
            "B_seconds_per_cv": b["timing_per_cv"],
        },
        "hardware": {"llm_runs": raw.get("hardware"), "onnx_runs": b["hardware"]},
        "model": raw.get("record"),
        "ollama_options": raw.get("options"),
        "versions": b["versions"],
    }
    if c is not None:
        keys: dict[str, list[str]] = {}
        oof = main_res["params"]["C"]
        bsc = b_scores(b, "main")
        for f, p in zip(m.folds(), oof, strict=True):
            for cv in f["report"]:
                keys[cv] = [f"{cv}|{u}" for u, s in bsc[cv].items() if p["lo"] <= s < p["hi"]]
        out["cost"]["C"] = c_cost(c, main_res["methods"]["C"].get("llm_calls_per_cv", {}), keys)
        out["c_prompt_sha256"] = c.get("prompt_sha256")
        out["hardware"]["llm_run_c"] = c.get("hardware")  # after the reboot and pagefile change
    m.write_json(m.RESULTS / "m1_results.json", out)
    print_tables(main_res, flip_res)
    print("final decision:", final, "| Q68 decided:", decided)
    return 0


if __name__ == "__main__":
    sys.exit(main())
