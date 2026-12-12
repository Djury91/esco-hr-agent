"""Agreement between the first labelling (gold.json) and the blind second labelling (STATUS Q18).

Reads ``second_labelling/items.json`` (R001..R141: CV id + skill URI + set) and
``second_labelling/answers.json`` (the second labeller's I/N answers, parsed from the sheet),
looks up the first label of each item in ``gold.json`` and reports:

- raw agreement and Cohen's kappa, overall and per set (``borderline``, ``full_cv``), with a
  95 % percentile bootstrap CI over items (seed fixed);
- the same with the items the second labeller marked unsure ('?') left out (sensitivity only);
- every disagreement, with the current gold label (``final``) and its evidence and note.

No label is changed here: reconciliation is a separate, reviewed edit of ``labels_src.json``
made before any matching method runs (STATUS Q18); after it, the changed labels are read back
to their first-labelling value from ``second_labelling/reconciliation.json``. Output: Markdown
on stdout and ``second_labelling/agreement.json``.

    python spikes/reverse-matching/agreement.py
"""

from __future__ import annotations

import json
import random
import sys
from typing import Any

import gold_lib as g

HERE = g.HERE / "second_labelling"
ITEMS = HERE / "items.json"
ANSWERS = HERE / "answers.json"
RECONCILIATION = HERE / "reconciliation.json"
OUT = HERE / "agreement.json"
BOOT_SEED = 20261213
BOOT_REPS = 10_000


def kappa(pairs: list[tuple[bool, bool]]) -> float | None:
    """Cohen's kappa of two binary raters; None when expected agreement is 1 (undefined)."""
    n = len(pairs)
    if n == 0:
        return None
    po = sum(a == b for a, b in pairs) / n
    p1 = sum(a for a, _ in pairs) / n
    p2 = sum(b for _, b in pairs) / n
    pe = p1 * p2 + (1 - p1) * (1 - p2)
    if pe >= 1:
        return None
    return (po - pe) / (1 - pe)


def boot_ci(pairs: list[tuple[bool, bool]]) -> tuple[float, float] | None:
    rng = random.Random(BOOT_SEED)
    vals = []
    for _ in range(BOOT_REPS):
        k = kappa([pairs[rng.randrange(len(pairs))] for _ in pairs])
        if k is not None:
            vals.append(k)
    if not vals:
        return None
    vals.sort()
    return vals[int(0.025 * len(vals))], vals[int(0.975 * len(vals)) - 1]


def summary(pairs: list[tuple[bool, bool]]) -> dict[str, Any]:
    k = kappa(pairs)
    ci = boot_ci(pairs)
    return {
        "n": len(pairs),
        "agree": sum(a == b for a, b in pairs),
        "first_yes_second_no": sum(a and not b for a, b in pairs),
        "first_no_second_yes": sum(b and not a for a, b in pairs),
        "kappa": None if k is None else round(k, 3),
        "kappa_ci95": None if ci is None else [round(ci[0], 3), round(ci[1], 3)],
    }


def fmt(s: dict[str, Any]) -> str:
    ci = s["kappa_ci95"]
    ci_s = f"[{ci[0]:.2f}, {ci[1]:.2f}]" if ci else "n/a"
    return (
        f"{s['n']} | {s['agree']} ({100 * s['agree'] / s['n']:.1f} %) | "
        f"{s['first_yes_second_no']} | {s['first_no_second_yes']} | {s['kappa']} | {ci_s}"
    )


def main() -> int:
    gold = g.load_json(g.GOLD)
    labels = {(cv["id"], lab["uri"]): lab for cv in gold["cvs"] for lab in cv["labels"]}
    # gold.json holds the reconciled labels; agreement is between the two labellings as they
    # were, so every reconciled label is turned back to its first-labelling value.
    first_before: dict[tuple[str, str], bool] = {}
    if RECONCILIATION.exists():
        for ch in g.load_json(RECONCILIATION)["changes"]:
            first_before[(ch["cv"], ch["uri"])] = ch["from"]
    items = g.load_json(ITEMS)["items"]
    answers = g.load_json(ANSWERS)["answers"]
    if {it["id"] for it in items} != set(answers):
        sys.exit("answers.json does not cover exactly the items of items.json")

    rows = []
    for it in items:
        lab = labels.get((it["cv"], it["uri"]))
        if lab is None:
            sys.exit(f"{it['id']}: no gold label for {it['cv']} / {it['uri']}")
        a = answers[it["id"]]
        rows.append(
            {
                **it,
                "first": first_before.get((it["cv"], it["uri"]), lab["covered"]),
                "second": a["answer"],
                "final": lab["covered"],
                "unsure": a["unsure"],
                "comment": a["comment"],
                "hu": lab["hu"],
                "importance": lab["importance"],
                "evidence": lab["evidence"],
                "evidence_type": lab["evidence_type"],
                "note": lab["note"],
            }
        )

    def pairs(sel: list[dict[str, Any]]) -> list[tuple[bool, bool]]:
        return [(r["first"], r["second"]) for r in sel]

    groups = {
        "all": rows,
        "borderline": [r for r in rows if r["set"] == "borderline"],
        "full_cv": [r for r in rows if r["set"] == "full_cv"],
    }
    res: dict[str, Any] = {"all_items": {}, "sure_items_only": {}}
    for name, sel in groups.items():
        res["all_items"][name] = summary(pairs(sel))
        res["sure_items_only"][name] = summary(pairs([r for r in sel if not r["unsure"]]))
    dis = [r for r in rows if r["first"] != r["second"]]
    res["disagreements"] = [
        {
            k: r[k]
            for k in (
                "id",
                "cv",
                "set",
                "hu",
                "importance",
                "first",
                "second",
                "final",
                "unsure",
                "comment",
                "evidence",
                "evidence_type",
                "note",
                "uri",
            )
        }
        for r in dis
    ]
    res["unsure_ids"] = [r["id"] for r in rows if r["unsure"]]
    res["bootstrap"] = {"seed": BOOT_SEED, "reps": BOOT_REPS, "method": "percentile, items"}
    OUT.write_text(
        json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )

    head = (
        "| Set | n | Agree | 1st yes, 2nd no | 1st no, 2nd yes | kappa | 95 % CI |\n"
        "|---|---|---|---|---|---|---|"
    )
    for title, key in (("All items", "all_items"), ("Without unsure answers", "sure_items_only")):
        print(f"\n### {title}\n\n{head}")
        for name in groups:
            print(f"| {name} | {fmt(res[key][name])} |")
    print(f"\nUnsure ('?'): {len(res['unsure_ids'])}: {', '.join(res['unsure_ids'])}")
    print(f"\n### Disagreements ({len(dis)})\n")
    for r in dis:
        yn = "I" if r["second"] else "N"
        print(
            f"- {r['id']} [{r['set']}] {r['cv']} / {r['hu']} ({r['importance']}): "
            f"1st={'I' if r['first'] else 'N'}, 2nd={yn}{'?' if r['unsure'] else ''}"
            f"{' comment: ' + r['comment'] if r['comment'] else ''}\n"
            f"  evidence ({r['evidence_type']}): {r['evidence']}\n  note: {r['note']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
