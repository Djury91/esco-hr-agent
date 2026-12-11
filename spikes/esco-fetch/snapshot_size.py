"""Estimate (or measure) the size of the processed ESCO hu+en snapshot (spike, throwaway).

Builds the snapshot records from the raw files written by ``fetch.py`` with only the fields
the application needs, writes them as deterministic JSONL and gzip-compressed JSONL, and
reports the sizes. On a partial (smoke) fetch it extrapolates to the full release from the
per-kind mean record size and the measured gzip ratio, with a bootstrap 95 % interval. On a
complete fetch the "measured" numbers are the real answer for STATUS Q7 (< 20 MB: in the repo,
else a release asset).

Record fields (the draft of the F3 normaliser's output, not its final schema):
- both kinds: ``kind``, ``uri``, ``status``, ``preferred_label``, ``alt_labels``,
  ``hidden_labels``, ``description`` (each ``{"hu": ..., "en": ...}``; a missing language is
  ``null`` / ``[]``, never filled from the other language here), ``broader`` (URIs);
- occupation: ``code`` (ESCO code), ``isco_group`` (4-digit ISCO-08 unit group),
  ``essential_skills``, ``optional_skills`` (URIs; a skill listed as both stays essential only);
- skill: ``skill_type``, ``reuse_level``.
Only the ``en`` key is used for English (never ``en-us``, which is sparse).

Run from the repo root (no third-party packages needed):
    uv run --no-project python spikes/esco-fetch/snapshot_size.py \
        --raw spikes/esco-fetch/out/smoke --out spikes/esco-fetch/out/snapshot
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import random
import sys
from pathlib import Path
from typing import Any

RELEASE = "v1.2.1"
LANGUAGES = ("hu", "en")
KINDS = ("occupation", "skill")
POPULATION = {"occupation": 3039, "skill": 13939}  # spike S1
SEED = 20261211
BOOTSTRAP = 2000
REPO_LIMIT_MB = 20.0  # STATUS Q7


def link_uris(doc: dict[str, Any], *names: str) -> list[str]:
    out: list[str] = []
    for name in names:
        value = (doc.get("_links") or {}).get(name) or []
        for item in value if isinstance(value, list) else [value]:
            out.append(item["uri"])
    return sorted(set(out))


def labels(doc: dict[str, Any], key: str) -> dict[str, list[str]]:
    src = doc.get(key) or {}
    return {lang: sorted(set(src.get(lang) or [])) for lang in LANGUAGES}


def record(kind: str, doc: dict[str, Any]) -> dict[str, Any]:
    pref = doc.get("preferredLabel") or {}
    desc = doc.get("description") or {}
    rec: dict[str, Any] = {
        "kind": kind,
        "uri": doc["uri"],
        "status": doc.get("status"),
        "preferred_label": {lang: pref.get(lang) or None for lang in LANGUAGES},
        "alt_labels": labels(doc, "alternativeLabel"),
        "hidden_labels": labels(doc, "hiddenLabel"),
        "description": {
            lang: ((desc.get(lang) or {}).get("literal") or "").strip() or None
            for lang in LANGUAGES
        },
    }
    if kind == "occupation":
        code = doc.get("code") or ""
        essential = link_uris(doc, "hasEssentialSkill")
        rec["code"] = code
        rec["isco_group"] = code.split(".")[0] or None
        rec["broader"] = link_uris(doc, "broaderOccupation", "broaderIscoGroup")
        rec["essential_skills"] = essential
        rec["optional_skills"] = sorted(set(link_uris(doc, "hasOptionalSkill")) - set(essential))
    else:
        types = link_uris(doc, "hasSkillType")
        reuse = link_uris(doc, "hasReuseLevel")
        rec["skill_type"] = types[0].rsplit("/", 1)[-1] if types else None
        rec["reuse_level"] = reuse[0].rsplit("/", 1)[-1] if reuse else None
        rec["broader"] = link_uris(doc, "broaderSkill", "broaderHierarchyConcept")
    return rec


def gzip_bytes(data: bytes) -> bytes:
    """Deterministic gzip (no file name, mtime 0) so the checksum is reproducible."""
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", compresslevel=9, fileobj=buf, mtime=0) as gz:
        gz.write(data)
    return buf.getvalue()


def bootstrap_total(sizes: dict[str, list[int]]) -> tuple[float, float]:
    """95 % interval of the extrapolated full-release JSONL size (bytes)."""
    rng = random.Random(SEED)
    totals = []
    for _ in range(BOOTSTRAP):
        t = 0.0
        for kind, s in sizes.items():
            resample = [s[rng.randrange(len(s))] for _ in s]
            t += sum(resample) / len(resample) * POPULATION[kind]
        totals.append(t)
    totals.sort()
    return totals[int(0.025 * BOOTSTRAP)], totals[int(0.975 * BOOTSTRAP)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--raw", type=Path, required=True, help="raw folder written by fetch.py")
    ap.add_argument("--out", type=Path, required=True, help="where to write the snapshot")
    args = ap.parse_args()

    lines: list[bytes] = []
    sizes: dict[str, list[int]] = {k: [] for k in KINDS}
    for kind in KINDS:
        for path in sorted((args.raw / kind).glob("*.json")):
            rec = record(kind, json.loads(path.read_bytes()))
            line = json.dumps(rec, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
            lines.append(line)
            sizes[kind].append(len(line))
    if not all(sizes.values()):
        print("need at least one raw occupation and one raw skill", file=sys.stderr)
        return 1

    jsonl = b"".join(lines)
    gz = gzip_bytes(jsonl)
    args.out.mkdir(parents=True, exist_ok=True)
    name = f"esco-{RELEASE}-hu-en.jsonl"
    (args.out / name).write_bytes(jsonl)
    (args.out / f"{name}.gz").write_bytes(gz)

    ratio = len(gz) / len(jsonl)
    mean = {k: sum(v) / len(v) for k, v in sizes.items()}
    est_jsonl = sum(mean[k] * POPULATION[k] for k in KINDS)
    lo, hi = bootstrap_total(sizes)
    complete = all(len(sizes[k]) == POPULATION[k] for k in KINDS)
    report = {
        "release": RELEASE,
        "records": {k: len(v) for k, v in sizes.items()},
        "complete_release": complete,
        "measured": {
            "jsonl_bytes": len(jsonl),
            "gzip_bytes": len(gz),
            "gzip_ratio": round(ratio, 3),
            "gzip_sha256": hashlib.sha256(gz).hexdigest(),
        },
        "mean_record_bytes": {k: round(v) for k, v in mean.items()},
        "max_record_bytes": {k: max(v) for k, v in sizes.items()},
        "extrapolated_full_release": {
            "jsonl_mb": round(est_jsonl / 1e6, 1),
            "jsonl_mb_95ci": [round(lo / 1e6, 1), round(hi / 1e6, 1)],
            "gzip_mb": round(est_jsonl * ratio / 1e6, 1),
            "gzip_mb_95ci": [round(lo * ratio / 1e6, 1), round(hi * ratio / 1e6, 1)],
            "method": "per-kind mean record size x S1 population; gzip ratio of this sample; "
            "bootstrap over records for the interval (the ratio is taken as fixed)",
        },
        "repo_limit_mb": REPO_LIMIT_MB,
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
