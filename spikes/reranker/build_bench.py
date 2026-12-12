"""Check the R1 benchmark sets and write the seeded dev / held-out split (spike R1, throwaway).

Sets (see ``common_r1.SETS``): E1's ``q_occ`` (300), ``q_skill_alt`` (100) and ``q_skill_cv``
(50), read in place from ``spikes/embedding-retrieval/benchmarks/``, plus the two STATUS Q30 sets
written for R1 in ``benchmarks/``: ``q_occ_ad.json`` (60 job-ad snippets) and
``q_skill_cv2.json`` (50 more CV-style phrases).

Checks on the Q30 sets (exit 1 on any failure):

- every gold URI exists in the v1.2.1 snapshot and is of the right kind;
- no query equals (case-folded) any ``hu`` or ``en`` preferred or alternative label of a concept
  of that kind (a query must not be a label lookup);
- no query overlaps a sentence of the M1 CVs (``spikes/reverse-matching/cvs``): word Jaccard
  < 0.5 and not a substring (the E1 rule);
- no Q-skill-cv2 phrase duplicates an E1 Q-skill-cv phrase (word Jaccard < 0.5), and no two
  items inside a set are near-duplicates.

Split (STATUS Q19): per set, ``random.Random(SPLIT_SEED + i)`` shuffles the item ids; the first
half (rounded down) is ``dev``, the rest ``heldout``. Fusion weights, thresholds and every other
fitted value use ``dev`` only; every reported number is on ``heldout``. The SHA-256 of every set
file is stored, so a later edit is detected (``common_r1.load_queries``).

    uv run --no-project --python 3.12 --with numpy==2.5.5 python spikes/reranker/build_bench.py
"""

from __future__ import annotations

import random
import re
import sys
from typing import Any

from common_r1 import BENCH_DIR, SETS, SPLIT_SEED, e1, read_json, sha256_text, write_json

M1_CVS = e1.ROOT / "spikes/reverse-matching/cvs"
MAX_JACCARD = 0.5
Q30_SETS = ("q_occ_ad", "q_skill_cv2")


def words(text: str) -> set[str]:
    return set(re.findall(r"\w\w+", text.casefold()))


def jaccard(a: str, b: str) -> float:
    wa, wb = words(a), words(b)
    return len(wa & wb) / len(wa | wb) if wa | wb else 0.0


def m1_sentences() -> list[str]:
    out = []
    for path in sorted(M1_CVS.glob("*.md")):
        for line in path.read_text(encoding="utf-8").splitlines():
            for sent in re.split(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÖŐÚÜŰ])", line.strip("-*# ").strip()):
                if len(sent.split()) >= 3:
                    out.append(sent)
    return out


def check_q30(kinds: dict[str, list[dict[str, Any]]]) -> tuple[list[str], dict[str, Any]]:
    errors: list[str] = []
    stats: dict[str, Any] = {}
    m1 = m1_sentences()
    e1_cv = [it["text"] for it in read_json(SETS["q_skill_cv"][0])["items"]]
    for name in Q30_SETS:
        path, kind = SETS[name]
        items = read_json(path)["items"]
        uris = {r["uri"]: r for r in kinds[kind]}
        labels: set[str] = set()
        for r in kinds[kind]:
            for lang in ("hu", "en"):
                labels.add(e1.norm(r["preferred_label"][lang] or ""))
                labels.update(e1.norm(a) for a in r["alt_labels"][lang])
        worst_m1 = (0.0, "", "")
        worst_dup = (0.0, "", "")
        ids = set()
        for it in items:
            if it["id"] in ids:
                errors.append(f"{name}: duplicate id {it['id']}")
            ids.add(it["id"])
            if not it["gold"]:
                errors.append(f"{name}/{it['id']}: no gold URI")
            for u in it["gold"]:
                if u not in uris:
                    errors.append(f"{name}/{it['id']}: {u} is not a {kind} in v1.2.1")
            if e1.norm(it["text"]) in labels:
                errors.append(f"{name}/{it['id']}: query equals an ESCO {kind} label")
            for sent in m1:
                jac = jaccard(it["text"], sent)
                if jac > worst_m1[0]:
                    worst_m1 = (jac, it["id"], sent)
                if e1.norm(it["text"]) in e1.norm(sent) or jac >= MAX_JACCARD:
                    errors.append(f"{name}/{it['id']}: overlaps M1 sentence {sent!r} ({jac:.2f})")
            others = [o["text"] for o in items if o["id"] != it["id"]]
            if name == "q_skill_cv2":
                others += e1_cv
            for o in others:
                jac = jaccard(it["text"], o)
                if jac > worst_dup[0]:
                    worst_dup = (jac, it["id"], o)
                if jac >= MAX_JACCARD:
                    errors.append(f"{name}/{it['id']}: near-duplicate of {o!r} ({jac:.2f})")
        stats[name] = {
            "items": len(items),
            "gold_uris": sum(len(it["gold"]) for it in items),
            "items_with_several_gold": sum(len(it["gold"]) > 1 for it in items),
            "mean_words": round(sum(len(it["text"].split()) for it in items) / len(items), 1),
            "m1_sentences_compared": len(m1),
            "max_jaccard_vs_m1": [round(worst_m1[0], 2), worst_m1[1], worst_m1[2]],
            "max_jaccard_duplicate": [round(worst_dup[0], 2), worst_dup[1], worst_dup[2]],
        }
    return errors, stats


def make_split() -> dict[str, Any]:
    split: dict[str, Any] = {
        "seed": SPLIT_SEED,
        "rule": "per set: random.Random(seed + set index) shuffles the ids; first floor(n/2) "
        "are dev, the rest heldout. Fit on dev only; report on heldout. Never the F4 eval set.",
        "files": {},
        "dev": {},
        "heldout": {},
    }
    for i, (name, (path, kind)) in enumerate(SETS.items()):
        ids = [it["id"] for it in read_json(path)["items"]]
        order = list(ids)
        random.Random(SPLIT_SEED + i).shuffle(order)
        half = len(order) // 2
        split["files"][name] = {
            "path": path.relative_to(e1.ROOT).as_posix(),
            "kind": kind,
            "sha256": sha256_text(path),
            "n": len(ids),
        }
        split["dev"][name] = sorted(order[:half])
        split["heldout"][name] = sorted(order[half:])
    return split


def main() -> int:
    kinds = e1.by_kind(e1.load_corpus())
    errors, stats = check_q30(kinds)
    for name, s in stats.items():
        print(name, s)
    for e in errors:
        print("FAIL", e)
    if errors:
        print(f"{len(errors)} problem(s)")
        return 1
    split = make_split()
    split["q30_checks"] = stats
    write_json(BENCH_DIR / "split.json", split)
    for name in SETS:
        print(f"{name}: dev {len(split['dev'][name])}, heldout {len(split['heldout'][name])}")
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
