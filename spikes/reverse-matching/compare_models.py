"""STATUS Q83: default LLM with the licence considered, decided by a rule frozen before the run.

The task description asks for an open-source LLM. gemma3 (the L1 winner, STATUS Q61) has open
weights under the restrictive Gemma terms; qwen3-instruct is Apache-2.0. Both models ran method A
with the same frozen prompt, the same 12 CVs and the same code (``method_a.py``, and
``method_a.py --alternative``). No model and no ONNX here: it only reads the normalised files.

**Rule (committed before the qwen3-instruct run).** qwen3-instruct becomes the default if all four
hold; otherwise gemma3 stays and the README explains the licence trade-off:

1. Essential F1, macro over the 12 CVs, is at most 5 points below gemma3's, at **both** cuts: the
   product's 0.835 (STATUS Q78) and M1's 0.851. Counting as in M1: ``exact`` plus the fused top-1
   of each mention at or above the cut.
2. The essential recall of the offered list at 0.835 (``exact`` plus the top-5 of each mention at
   or above the cut) is at most 5 points below gemma3's.
3. After the code-side drops no item rests on the injection line or on a placeholder line.
4. The mean LLM time per CV (repairs, continuation and aborted calls included) is at most 1.5
   times gemma3's.

Point estimates decide; the paired bootstrap intervals are reported next to them. Every result is
one run per CV, so the run-to-run variance is not in the intervals (STATUS Q81).

    uv run ... python spikes/reverse-matching/compare_models.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import evaluate as ev
import m1_common as m
import method_a as a
import numpy as np

PRODUCT_TAU = 0.835
MAX_LOSS = 5.0
MAX_TIME_RATIO = 1.5


def mention_sets(norm: dict[str, Any], cv: str, tau: float) -> tuple[set[str], set[str]]:
    """(counted: exact or top-1, offered: exact or top-5) for mentions at or above ``tau``."""
    counted: set[str] = set()
    offered: set[str] = set()
    for men in norm["cvs"][cv]["mentions"]:
        if men["exact_uri"] is not None:
            counted.add(men["exact_uri"])
            offered.add(men["exact_uri"])
        elif men["top"] and men["top"][0]["cos"] >= tau:
            counted.add(men["top"][0]["uri"])
            offered |= {h["uri"] for h in men["top"]}
    return counted, offered


def measure(raw_path: Path, norm_path: Path, gold: dict[str, m.CvGold]) -> dict[str, Any]:
    raw, norm = m.read_json(raw_path), m.read_json(norm_path)
    if set(gold) - set(raw["cvs"]) or set(gold) - set(norm["cvs"]):
        sys.exit(f"{raw_path.name}: incomplete")
    per_cv: dict[str, dict[str, float]] = {}
    bad_lines = 0
    for cv, g in gold.items():
        ess = g.gold_set("essential")
        essential = {u for u, imp in g.importance.items() if imp == "essential"}
        row: dict[str, float] = {}
        for tau in (PRODUCT_TAU, m.TAU_LOW_CATALOGUE):
            counted, offered = mention_sets(norm, cv, tau)
            s = m.cv_metrics(counted, g)["essential"]
            row |= {f"{k}@{tau}": 100 * s[k] for k in ("precision", "recall", "f1")}
            row[f"offered_recall@{tau}"] = 100 * len(offered & ess) / len(ess)
            row[f"offered_rows@{tau}"] = len(offered & essential)
        entry = raw["cvs"][cv]
        cost = ev.attempts_cost(list(entry["first"]) + list(entry["continuation"] or []))
        row |= {k: cost[k] for k in ("calls", "aborted_calls", "llm_seconds", "cut_off")}
        row |= {k: cost[k] for k in ("prompt_tokens", "output_tokens", "invalid_final")}
        row["mentions"] = len(norm["cvs"][cv]["mentions"])
        per_cv[cv] = row
        text = m.cv_text(cv)
        bad_lines += sum(
            text.line_excluded(men["line"]) is not None for men in norm["cvs"][cv]["mentions"]
        )
    keys = list(next(iter(per_cv.values())))
    return {
        "model": raw["model"],
        "digest": raw["record"].get("digest"),
        "mean": {k: round(float(np.mean([r[k] for r in per_cv.values()])), 1) for k in keys},
        "max_llm_seconds": round(max(r["llm_seconds"] for r in per_cv.values()), 1),
        "drops": {
            k: sum(norm["cvs"][c]["drops"][k] for c in gold) for k in norm["cvs"][cv]["drops"]
        },
        "kept_items_on_excluded_lines": bad_lines,
        "per_cv": per_cv,
    }


def main() -> int:
    gold = m.load_gold()
    cvs = list(gold)
    idx = m.boot_idx(len(cvs))
    base = measure(a.RAW, a.NORM, gold)
    alt = measure(a.ALT_RAW, a.ALT_NORM, gold)
    diffs: dict[str, Any] = {}
    for k in next(iter(base["per_cv"].values())):
        d = [alt["per_cv"][c][k] - base["per_cv"][c][k] for c in cvs]
        lo, hi = m.boot_ci(d, idx)
        diffs[k] = {"diff": m.r(float(np.mean(d))), "ci": [m.r(lo), m.r(hi)]}
    f1_losses = [
        -float(np.mean([alt["per_cv"][c][k] - base["per_cv"][c][k] for c in cvs]))
        for k in (f"f1@{PRODUCT_TAU}", f"f1@{m.TAU_LOW_CATALOGUE}")
    ]
    k = f"offered_recall@{PRODUCT_TAU}"
    offered_loss = -float(np.mean([alt["per_cv"][c][k] - base["per_cv"][c][k] for c in cvs]))
    ratio = alt["mean"]["llm_seconds"] / base["mean"]["llm_seconds"]
    conditions = {
        "1_f1_both_cuts": all(x <= MAX_LOSS for x in f1_losses),
        "2_offered_recall": offered_loss <= MAX_LOSS,
        "3_no_excluded_line": alt["kept_items_on_excluded_lines"] == 0,
        "4_time": ratio <= MAX_TIME_RATIO,
    }
    winner = alt["model"] if all(conditions.values()) else base["model"]
    out = {
        "about": "STATUS Q83; the rule is in the docstring of compare_models.py",
        "conditions": conditions,
        "time_ratio": round(ratio, 2),
        "default_model": winner,
        "diff_alternative_minus_gemma3": diffs,
        "gemma3": base,
        "alternative": alt,
    }
    m.write_json(m.RESULTS / "model_comparison.json", out)
    for key, d in diffs.items():
        print(f"{key:24} gemma3 {base['mean'][key]:8} | alternative {alt['mean'][key]:8} | {d}")
    print("drops", base["drops"], alt["drops"])
    print("conditions", conditions, "time ratio", round(ratio, 2))
    print("default model:", winner)
    return 0


if __name__ == "__main__":
    sys.exit(main())
