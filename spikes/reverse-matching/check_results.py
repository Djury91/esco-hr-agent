"""Independent check of ``results/m1_results.json`` against the raw files (spike M1 part 2).

Written before the first end-to-end run of ``evaluate.py``. It shares no scoring code with it:
predictions, counts, macro averages, fold assignment, thresholds and the Q68 flips are recomputed
here from ``gold.json``, ``b_scores.json``, ``a_normalised.json`` and ``c_raw.json``.
Exit code 0 only if every check passes.

    uv run --no-project python spikes/reverse-matching/check_results.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
RES = HERE / "results"
INF = float("inf")


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


FAILED: list[str] = []
N_CHECKS = 0


def check(ok: bool, what: str) -> None:
    global N_CHECKS
    N_CHECKS += 1
    if not ok:
        FAILED.append(what)


def f1_of(pred: set[str], gold: set[str]) -> tuple[float, float, float]:
    tp = len(pred & gold)
    p = 100.0 if not pred else 100 * tp / len(pred)
    r = 100 * tp / len(gold)
    return p, r, (0.0 if tp == 0 else 2 * p * r / (p + r))


def flips() -> dict[tuple[str, str], bool]:
    sl = HERE / "second_labelling"
    items = {i["id"]: (i["cv"], i["uri"]) for i in load(sl / "items.json")["items"]}
    calls = load(sl / "reconciliation.json")["judgment_calls"]
    return {items[rid]: True for ids in calls.values() for rid in ids}


def main() -> int:
    gold_raw = load(HERE / "gold.json")
    out = load(RES / "m1_results.json")
    b = load(RES / "b_scores.json")["variants"]["main"]["scores"]
    norm = load(RES / "a_normalised.json")["cvs"]
    c_items = load(RES / "c_raw.json")["items"]
    split = gold_raw["split"]
    half = {c: "fit" for c in split["fit"]} | {c: "report" for c in split["report"]}
    check(len(half) == 12, "12 CVs in the split")
    flip = flips()
    check(len(flip) == 19, "19 judgment calls")

    for version, section in (("main", "main"), ("flipped", "q68_flipped")):
        res = out[section]
        gold: dict[str, dict[str, set[str]]] = {}
        scope: dict[str, dict[str, set[str]]] = {}
        changed = 0
        for cv in gold_raw["cvs"]:
            cov: dict[str, set[str]] = {"essential": set(), "all": set()}
            sc: dict[str, set[str]] = {"essential": set(), "all": set()}
            for lab in cv["labels"]:
                value = bool(lab["covered"])
                if version == "flipped" and (cv["id"], lab["uri"]) in flip:
                    value, changed = not value, changed + 1
                for s in ("all", lab["importance"]):
                    if s in sc:
                        sc[s].add(lab["uri"])
                        if value:
                            cov[s].add(lab["uri"])
            gold[cv["id"]], scope[cv["id"]] = cov, sc
            if version == "main":
                check(len(cov["essential"]) == cv["covered_essential"], f"{cv['id']} essential")
                n_all = cv["covered_essential"] + cv["covered_optional"]
                check(len(cov["all"]) == n_all, f"{cv['id']} all")
        check(changed == (19 if version == "flipped" else 0), f"{version}: flips touched")

        # Out-of-fold parameters: fold1 fits on split.fit and reports on split.report.
        def fitted(params: list[dict[str, Any]], cv: str) -> dict[str, Any]:
            fold = "fold1" if half[cv] == "report" else "fold2"
            return next(p for p in params if p["fold"] == fold)

        pred: dict[str, dict[str, set[str]]] = {"A": {}, "B": {}, "C": {}}
        for cv in gold:
            a: set[str] = set()
            for men in norm[cv]["mentions"]:
                if men["verdict"] == "exact":
                    a.add(men["exact_uri"])
                elif men["verdict"] == "ambiguous":
                    a.add(men["top"][0]["uri"])
            theta = fitted(res["params"]["B"], cv)["theta"]
            band = fitted(res["params"]["C"], cv)
            lo = INF if band["lo"] is None else band["lo"]
            hi = INF if band["hi"] is None else band["hi"]
            scores = {u: v["score"] for u, v in b[cv].items()}
            pred["A"][cv] = a
            pred["B"][cv] = {u for u, x in scores.items() if x >= theta}
            pred["C"][cv] = {
                u
                for u, x in scores.items()
                if x >= hi or (x >= lo and c_items[f"{cv}|{u}"]["covered"])
            }

        for meth, preds in pred.items():
            rep = res["methods"][meth]
            for s in ("essential", "all"):
                tot = [0.0, 0.0, 0.0]
                for cv, p in preds.items():
                    inside, g = p & scope[cv][s], gold[cv][s]
                    row = rep["per_cv"][cv][s]
                    tag = f"{version} {meth} {cv} {s}"
                    check(row["tp"] == len(inside & g), f"{tag}: tp")
                    check(row["n_pred"] == len(inside), f"{tag}: n_pred")
                    check(row["n_gold"] == len(g), f"{tag}: n_gold")
                    vals = f1_of(inside, g)
                    tot = [t + v for t, v in zip(tot, vals, strict=True)]
                for name, t in zip(("precision", "recall", "f1"), tot, strict=True):
                    check(
                        abs(rep["summary"][s][name]["value"] - t / len(preds)) <= 0.051,
                        f"{version} {meth} {s} macro {name}",
                    )

        # The reported B threshold is the optimum of the OTHER half (recomputed exhaustively).
        for p in res["params"]["B"]:
            cvs = split["fit"] if p["fold"] == "fold1" else split["report"]
            best = max(
                sum(
                    f1_of(
                        {u for u, v in b[c].items() if v["score"] >= t} & scope[c]["essential"],
                        gold[c]["essential"],
                    )[2]
                    for c in cvs
                )
                / len(cvs)
                for t in {v["score"] for c in cvs for v in b[c].values()}
            )
            check(abs(100 * p["fit_macro_ess_f1"] - best) < 1e-6, f"{version} {p['fold']} theta")

        # The frozen rule, re-applied to the reported differences.
        winner = "A"
        for meth in ("C", "B"):
            d = res["diffs"][f"{meth}-A"]["essential"]
            if d["f1"]["lo"] >= -5 and d["precision"]["lo"] >= -3:
                winner = meth
        check(res["decision"]["cautious_q14"] == winner, f"{version}: decision")

    print(f"{N_CHECKS} checks, {len(FAILED)} failed")
    for f in FAILED:
        print("FAILED", f)
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
