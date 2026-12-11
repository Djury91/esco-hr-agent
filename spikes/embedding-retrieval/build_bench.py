"""Build and check the E1 benchmarks (spike, throwaway).

- ``benchmarks/q_occ.json``: 300 occupations (seeded sample) among those with an eligible ``hu``
  alternative label; the query is one such label; gold is the occupation URI.
- ``benchmarks/q_skill_alt.json``: the same for 100 skills.
- ``benchmarks/q_skill_cv.json``: 50 hand-written CV-style phrases (written by hand, checked
  here: gold URIs exist and are skills; no phrase overlaps the M1 dev-set CVs).

Leakage rule: every index of the benchmark is built without ``hu`` alternative labels
(``common.dense_text`` / ``bm25_fields`` with ``variant="bench"``), so the query text is not in
the index. An alternative label is *eligible* only if, case-folded, it differs from its own
``hu`` preferred label and from every ``hu`` preferred or alternative label of any other concept
of the same kind (otherwise the gold would be ambiguous or the query would be in the index).

    uv run --no-project --python 3.12 python spikes/embedding-retrieval/build_bench.py
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from typing import Any

from common import BENCH_DIR, ROOT, SEED, by_kind, load_corpus, norm, read_json, seeded, write_json

SIZES = {"occupation": 300, "skill": 100}
M1_CVS = ROOT / "spikes/reverse-matching/cvs"
MAX_JACCARD = 0.5  # a CV phrase sharing half its words with an M1 sentence counts as overlap


def eligible_alts(recs: list[dict[str, Any]]) -> dict[str, list[str]]:
    owners: Counter[str] = Counter()
    for r in recs:
        names = {norm(r["preferred_label"]["hu"] or "")} | {norm(a) for a in r["alt_labels"]["hu"]}
        owners.update(n for n in names if n)
    out: dict[str, list[str]] = {}
    for r in recs:
        pref = norm(r["preferred_label"]["hu"] or "")
        alts = []
        for a in r["alt_labels"]["hu"]:
            n = norm(a)
            # owners[n] == 1: only this concept carries the name (as pref or alt).
            if n and n != pref and owners[n] == 1:
                alts.append(a)
        if alts:
            out[r["uri"]] = sorted(set(alts))
    return out


def sample_kind(kind: str, recs: list[dict[str, Any]]) -> dict[str, Any]:
    elig = eligible_alts(recs)
    rng = seeded(SEED + (0 if kind == "occupation" else 1))
    uris = rng.sample(sorted(elig), SIZES[kind])
    by_uri = {r["uri"]: r for r in recs}
    items = []
    for i, uri in enumerate(uris):
        rec = by_uri[uri]
        query = rng.choice(elig[uri])
        en_names = {norm(rec["preferred_label"]["en"] or "")} | {
            norm(a) for a in rec["alt_labels"]["en"]
        }
        items.append(
            {
                "id": f"{kind[:3]}{i + 1:03d}",
                "text": query,
                "gold": [uri],
                "gold_label": f"{rec['preferred_label']['hu']} / {rec['preferred_label']['en']}",
                "query_equals_en_label": norm(query) in en_names,
            }
        )
    with_alt = sum(bool(r["alt_labels"]["hu"]) for r in recs)
    return {
        "description": (
            f"E1 Q-{kind[:3]}: {SIZES[kind]} {kind}s sampled (seed {SEED}) among those with an "
            "eligible hu alternative label; query = one such label; the benchmark index has no "
            "hu alternative labels. Built from ESCO v1.2.1 by build_bench.py."
        ),
        "release": "v1.2.1",
        "population": len(recs),
        "with_hu_alt": with_alt,
        "with_eligible_hu_alt": len(elig),
        "items": items,
    }


def m1_sentences() -> list[str]:
    out = []
    for path in sorted(M1_CVS.glob("*.md")):
        for line in path.read_text(encoding="utf-8").splitlines():
            for sent in re.split(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÖŐÚÜŰ])", line.strip("-*# ").strip()):
                if len(sent.split()) >= 3:
                    out.append(sent)
    return out


def words(text: str) -> set[str]:
    return set(re.findall(r"\w\w+", text.casefold()))


def check_cv(kinds: dict[str, list[dict[str, Any]]]) -> list[str]:
    doc = read_json(BENCH_DIR / "q_skill_cv.json")
    skill_uris = {r["uri"] for r in kinds["skill"]}
    labels = {
        norm(r["preferred_label"][lang] or "") for r in kinds["skill"] for lang in ("hu", "en")
    }
    m1 = m1_sentences()
    errors: list[str] = []
    worst = (0.0, "", "")
    if len(doc["items"]) != 50:
        errors.append(f"expected 50 CV phrases, got {len(doc['items'])}")
    for it in doc["items"]:
        for uri in it["gold"]:
            if uri not in skill_uris:
                errors.append(f"{it['id']}: unknown skill URI {uri}")
        if norm(it["text"]) in labels:
            errors.append(f"{it['id']}: phrase equals an ESCO label (trivial)")
        w = words(it["text"])
        for sent in m1:
            s = words(sent)
            jac = len(w & s) / len(w | s)
            if jac > worst[0]:
                worst = (jac, it["id"], sent)
            if norm(it["text"]) in norm(sent) or jac >= MAX_JACCARD:
                errors.append(f"{it['id']}: overlaps M1 sentence {sent!r} (Jaccard {jac:.2f})")
    print(
        f"q_skill_cv: {len(doc['items'])} phrases, {sum(len(i['gold']) for i in doc['items'])} "
        f"gold URIs; M1 sentences compared: {len(m1)}; max word Jaccard {worst[0]:.2f} "
        f"({worst[1]} vs {worst[2]!r})"
    )
    return errors


def main() -> int:
    kinds = by_kind(load_corpus())
    for kind, name in (("occupation", "q_occ"), ("skill", "q_skill_alt")):
        bench = sample_kind(kind, kinds[kind])
        write_json(BENCH_DIR / f"{name}.json", bench)
        n_en = sum(i["query_equals_en_label"] for i in bench["items"])
        print(
            f"{name}: {len(bench['items'])} queries; {kind}s {bench['population']}, with hu alt "
            f"{bench['with_hu_alt']}, eligible {bench['with_eligible_hu_alt']}; "
            f"query equals an en label of the gold: {n_en}"
        )
    errors = check_cv(kinds)
    for e in errors:
        print("FAIL", e)
    print("OK" if not errors else f"{len(errors)} problem(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
