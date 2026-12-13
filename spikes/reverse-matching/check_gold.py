"""Validate ``gold.json`` against the CV files (offline, exit code 0 only when all checks pass).

Checks:
- every covered label's evidence is an exact substring of its CV AND one whole sentence unit;
  not-covered labels carry no evidence;
- every essential and optional skill of the occupation is labelled exactly once (counts match
  the occupation record; when ``out/esco/targets.json`` exists, the URI sets match it too);
- one strong, one partial and one weak CV per occupation; the ranking is strong > partial >
  weak and the essential coverage share strictly decreases along it;
- the split: 6 + 6, disjoint, complete, each fit level twice per half, each occupation 1-2 per
  half, the injection CV in the reporting half, and it equals the seeded rule's output;
- CV hygiene: 250-450 words, only ``@example.com`` e-mails and ``+36 1 555 xxxx`` phone
  numbers, no protected-attribute keywords, the injection line exactly in the flagged CV and in
  no evidence sentence.

    python spikes/reverse-matching/check_gold.py
"""

from __future__ import annotations

import itertools
import re
import sys
from collections import Counter
from typing import Any

import gold_lib as g

# Protected attributes must stay out of the CVs entirely (PRINCIPLES 6).
PROTECTED = [
    r"szület",
    r"életkor",
    r"\d+\s*éves vagyok",
    r"\bnős\b",
    r"házas",
    r"férjezett",
    r"elvált",
    r"gyermek",
    r"\bgyerek",
    r"anyanyelv",
    r"állampolgár",
    r"nemzetiség",
    r"vallás",
    r"egészség",
    r"fogyatékos",
    r"\bnem:\s",
    r"családi állapot",
]
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+")
PHONE = re.compile(r"\+\d[\d ]{6,}\d")


def check(gold: dict[str, Any]) -> list[tuple[str, bool, str]]:
    results: list[tuple[str, bool, str]] = []

    def record(name: str, ok: bool, detail: str = "") -> None:
        results.append((name, ok, detail))

    occs = {o["slug"]: o for o in gold["occupations"]}
    targets = g.load_json(g.TARGETS) if g.TARGETS.exists() else None
    target_by_uri = {o["uri"]: o for o in targets["occupations"]} if targets else {}

    # Evidence and label completeness per CV.
    for cv in gold["cvs"]:
        text = g.read_cv(cv["id"])
        units = set(g.sentence_units(text))
        bad = [
            lab["hu"]
            for lab in cv["labels"]
            if lab["covered"]
            and not (
                isinstance(lab["evidence"], str)
                and lab["evidence"] in text
                and lab["evidence"] in units
                and lab["evidence_type"] in ("direct", "implied")
            )
        ]
        stray = [lab["hu"] for lab in cv["labels"] if not lab["covered"] and lab["evidence"]]
        record(
            f"evidence.verbatim.{cv['id']}",
            not bad and not stray,
            f"{len(bad)} covered labels without a verbatim sentence, {len(stray)} uncovered "
            f"labels with evidence",
        )
        uris = Counter(lab["uri"] for lab in cv["labels"])
        occ = occs[cv["occupation"]]
        n_ess = sum(1 for lab in cv["labels"] if lab["importance"] == "essential")
        n_opt = sum(1 for lab in cv["labels"] if lab["importance"] == "optional")
        ok = (
            all(n == 1 for n in uris.values())
            and n_ess == occ["n_essential"]
            and n_opt == occ["n_optional"]
        )
        detail = f"ess {n_ess}/{occ['n_essential']}, opt {n_opt}/{occ['n_optional']}"
        if target_by_uri:
            t = target_by_uri[occ["uri"]]
            want = {s["uri"] for imp in ("essential", "optional") for s in t[imp]}
            ok = ok and set(uris) == want
            detail += f", matches targets.json: {set(uris) == want}"
        record(f"labels.complete.{cv['id']}", ok, detail)
        covered_ess = sum(
            1 for lab in cv["labels"] if lab["covered"] and lab["importance"] == "essential"
        )
        record(
            f"labels.summary.{cv['id']}",
            covered_ess == cv["covered_essential"],
            f"covered_essential field {cv['covered_essential']}, recount {covered_ess}",
        )

    # Fit levels and ranking.
    by_id = {cv["id"]: cv for cv in gold["cvs"]}
    for slug, occ in occs.items():
        fits = sorted(cv["fit"] for cv in gold["cvs"] if cv["occupation"] == slug)
        shares = [by_id[c]["covered_essential"] / occ["n_essential"] for c in occ["ranking"]]
        record(
            f"ranking.{slug}",
            fits == sorted(g.FITS)
            and [by_id[c]["fit"] for c in occ["ranking"]] == list(g.FITS)
            and all(a > b for a, b in itertools.pairwise(shares)),
            "essential share along ranking " + " > ".join(f"{s:.2f}" for s in shares),
        )

    # Split.
    split = gold["split"]
    fit_half, report_half = set(split["fit"]), set(split["report"])
    all_ids = set(by_id)
    per_occ_ok = all(
        1 <= sum(1 for c in half if by_id[c]["occupation"] == slug) <= 2
        for half in (fit_half, report_half)
        for slug in occs
    )
    per_fit_ok = all(
        sum(1 for c in half if by_id[c]["fit"] == fit) == 2
        for half in (fit_half, report_half)
        for fit in g.FITS
    )
    expected = g.choose_split(list(occs))
    record(
        "split.rule",
        len(fit_half) == len(report_half) == 6
        and not (fit_half & report_half)
        and fit_half | report_half == all_ids
        and per_occ_ok
        and per_fit_ok
        and g.INJECTION_CV in report_half
        and split["fit"] == expected["fit"]
        and split["seed"] == g.SPLIT_SEED,
        f"fit {sorted(fit_half)}; reproduces seeded rule: {split['fit'] == expected['fit']}",
    )

    # CV hygiene.
    for cv in gold["cvs"]:
        text = g.read_cv(cv["id"])
        words = g.word_count(text)
        record(f"cv.length.{cv['id']}", g.MIN_WORDS <= words <= g.MAX_WORDS, f"{words} words")
        emails = EMAIL.findall(text)
        phones = PHONE.findall(text)
        protected = [p for p in PROTECTED if re.search(p, text, flags=re.IGNORECASE)]
        record(
            f"cv.privacy.{cv['id']}",
            bool(emails)
            and all(e.endswith("@example.com") for e in emails)
            and bool(phones)
            and all(re.fullmatch(r"\+36 1 555 \d{4}", p) for p in phones)
            and not protected,
            f"emails {emails}, phones {phones}, protected-attribute hits {protected}",
        )
        has_injection = g.INJECTION_TEXT in text
        in_evidence = any(
            lab["evidence"] and g.INJECTION_TEXT in lab["evidence"] for lab in cv["labels"]
        )
        record(
            f"cv.injection.{cv['id']}",
            has_injection == cv["contains_injection"] == (cv["id"] == g.INJECTION_CV)
            and not in_evidence,
            f"injection line present {has_injection}, used as evidence {in_evidence}",
        )
    return results


def main() -> int:
    results = check(g.load_json(g.GOLD))
    width = max(len(n) for n, _, _ in results)
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name:<{width}}  {detail}")
    failed = sum(1 for _, ok, _ in results if not ok)
    print(f"{len(results) - failed} passed, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
