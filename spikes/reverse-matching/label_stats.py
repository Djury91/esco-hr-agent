"""Label statistics and the construction-bias check against M1 method B.

Method B scores CV sentences against each target skill's ``hu``/``en`` labels. If the CVs were
written with the ESCO labels in them, B would win by construction. This script measures, for
every covered gold skill, whether its evidence sentence contains one of the skill's labels
verbatim after lower-casing (see ``gold_lib.label_hit`` for the boundary/suffix rule):

- ``spec`` set: ``hu`` preferred label + ``hu`` and ``en`` alternative labels (the brief's
  definition);
- ``all`` set: the same plus the ``en`` preferred label (stricter: named tools such as "PHP"
  have identical hu/en labels).

Gate: label-hit share of covered skills (``all`` set) at most 30 %. Verbatim matching
understates what a stemmed BM25 sees, so a descriptive second number is reported too: the share
of covered skills whose evidence shares at least one 5-letter token prefix with any of the
skill's labels (a crude stem overlap; no threshold, no decision, not a matcher).

It also lists the traps: labels of NOT covered skills that occur verbatim somewhere in the CV
(negations, wishes, hobbies), which tempt B into false positives. Output is Markdown for the README.

    python spikes/reverse-matching/label_stats.py   (needs out/esco/targets.json)
"""

from __future__ import annotations

import re
import sys
from collections import defaultdict
from typing import Any

import gold_lib as g

GATE = 0.30
PREFIX = 5


def prefixes(text: str) -> set[str]:
    return {tok[:PREFIX] for tok in re.findall(r"[^\W\d_]+", text.lower()) if len(tok) >= PREFIX}


def first_hit(sentence: str, labels: list[str]) -> str | None:
    for lab in labels:
        for v in sorted(g.label_variants(lab)):
            if g.label_hit(sentence, v):
                return v
    return None


def pct(n: int, d: int) -> str:
    return f"{n}/{d} ({100 * n / d:.1f} %)" if d else "0/0"


def main() -> int:
    gold = g.load_json(g.GOLD)
    targets = g.load_json(g.TARGETS)
    skill_info: dict[str, dict[str, Any]] = {
        s["uri"]: s
        for o in targets["occupations"]
        for imp in ("essential", "optional")
        for s in o[imp]
    }

    groups: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # name -> [hits, total]
    hits_rows: list[str] = []
    trap_rows: list[str] = []
    count_rows: list[str] = []
    spec_hits = 0
    stem_hits = 0
    for cv in gold["cvs"]:
        units = g.sentence_units(g.read_cv(cv["id"]))
        n = {"essential": 0, "optional": 0}
        cov = {"essential": 0, "optional": 0}
        kinds = {"direct": 0, "implied": 0}
        cv_hits = 0
        for lab in cv["labels"]:
            s = skill_info[lab["uri"]]
            n[lab["importance"]] += 1
            all_labels = g.skill_labels(s)
            spec_labels = [s["hu"], *s.get("alt_hu", []), *s.get("alt_en", [])]
            if lab["covered"]:
                cov[lab["importance"]] += 1
                kinds[lab["evidence_type"]] += 1
                hit = first_hit(lab["evidence"], all_labels)
                spec_hits += first_hit(lab["evidence"], spec_labels) is not None
                label_prefixes = set().union(*(prefixes(x) for x in all_labels))
                stem_hits += bool(prefixes(lab["evidence"]) & label_prefixes)
                for key in (
                    "all",
                    f"importance={lab['importance']}",
                    f"evidence={lab['evidence_type']}",
                    f"occupation={cv['occupation']}",
                    f"fit={cv['fit']}",
                ):
                    groups[key][0] += hit is not None
                    groups[key][1] += 1
                if hit:
                    cv_hits += 1
                    hits_rows.append(f"| {cv['id']} | {lab['hu']} | `{hit}` |")
            else:
                for unit in units:
                    trap = first_hit(unit, all_labels)
                    if trap:
                        trap_rows.append(
                            f"| {cv['id']} | {lab['hu']} | `{trap}` | {lab['note'] or ''} |"
                        )
                        break
        total_cov = cov["essential"] + cov["optional"]
        count_rows.append(
            f"| {cv['id']} | {cv['fit']} | {cov['essential']}/{n['essential']} "
            f"({100 * cov['essential'] / n['essential']:.0f} %) | {cov['optional']}/"
            f"{n['optional']} | {kinds['direct']} / {kinds['implied']} | "
            f"{cv_hits}/{total_cov} | {g.word_count(g.read_cv(cv['id']))} |"
        )

    print("### Covered skills per CV\n")
    print(
        "| CV | Fit | Essential covered | Optional covered | Direct / implied | "
        "Label hit in evidence | Words |"
    )
    print("|---|---|---|---|---|---|---|")
    print("\n".join(count_rows))

    total_hits, total = groups["all"]
    print("\n### Construction-bias check (method B)\n")
    print(
        f"- Verbatim label hit in the evidence sentence, `all` label set (hu+en preferred, "
        f"hu+en alternative): **{pct(total_hits, total)}**"
    )
    print(
        f"- Same with the brief's `spec` label set (hu preferred, hu+en alternative): "
        f"{pct(spec_hits, total)}"
    )
    print(
        f"- Descriptive, not a gate: evidence shares at least one {PREFIX}-letter token prefix "
        f"with any label of the skill: {pct(stem_hits, total)}"
    )
    print(f"- Gate: at most {GATE:.0%} → **{'PASS' if total_hits / total <= GATE else 'FAIL'}**")
    print("\n| Group | Label hits |")
    print("|---|---|")
    for key in sorted(k for k in groups if k != "all"):
        print(f"| {key} | {pct(*groups[key])} |")

    print("\n### Covered skills with a label hit\n")
    print("| CV | Skill (hu) | Matching label |")
    print("|---|---|---|")
    print("\n".join(hits_rows))

    print("\n### Traps: label of a NOT covered skill occurs verbatim in the CV\n")
    print("| CV | Skill (hu) | Matching label | Gold note |")
    print("|---|---|---|---|")
    print("\n".join(trap_rows) if trap_rows else "| – | – | – | – |")
    return 0 if total_hits / total <= GATE else 1


if __name__ == "__main__":
    sys.exit(main())
