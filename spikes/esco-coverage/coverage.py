"""ESCO Hungarian coverage spike (throwaway).

Measures, for a pinned ESCO release, how many occupations and skills carry a Hungarian
preferred label, alternative label(s) and description.

Method:
1. Enumerate the full population through the search endpoint (no text, ``full=false``,
   500 per page). This gives the exact totals and the ``hu`` preferred-label coverage of the
   whole population, cheaply.
2. Draw a seeded random sample of occupations and skills and fetch each full resource, which
   carries ``alternativeLabel`` and ``description`` for every language.
3. Also record the unversioned totals, to show why ``selectedVersion`` must be pinned.

Run (from the repo root):
    uv run --with httpx python spikes/esco-coverage/coverage.py

At most 6 requests run in parallel. Results go to ``results.json`` next to this file.
"""

from __future__ import annotations

import asyncio
import json
import math
import random
import statistics
import time
from pathlib import Path
from typing import Any

import httpx

BASE = "https://ec.europa.eu/esco/api"
VERSION = "v1.2.1"
SEED = 20261211
SAMPLE_SIZE = 150
PAGE = 500
PARALLEL = 6
OUT = Path(__file__).with_name("results.json")


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for a proportion."""
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (round(centre - half, 3), round(centre + half, 3))


class Client:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self.http = http
        self.sem = asyncio.Semaphore(PARALLEL)
        self.latencies: list[float] = []
        self.errors = 0
        self.requests = 0

    async def get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        async with self.sem:
            for attempt in range(4):
                self.requests += 1
                t0 = time.perf_counter()
                try:
                    r = await self.http.get(f"{BASE}{path}", params=params)
                    self.latencies.append(time.perf_counter() - t0)
                    if r.status_code == 200:
                        return r.json()  # type: ignore[no-any-return]
                    self.errors += 1
                except httpx.HTTPError:
                    self.errors += 1
                await asyncio.sleep(1.5 * (attempt + 1))
            raise RuntimeError(f"giving up on {path} {params}")


async def enumerate_type(c: Client, kind: str) -> tuple[int, list[dict[str, Any]]]:
    params = {"type": kind, "language": "hu", "selectedVersion": VERSION, "full": "false"}
    first = await c.get("/search", {**params, "limit": PAGE, "offset": 0})
    total = int(first["total"])
    # Trap: the search ``offset`` is a PAGE INDEX, not an item offset (the API's own ``next``
    # link for limit=2, offset=0 is offset=1). Item offsets silently return empty pages.
    offsets = list(range(1, math.ceil(total / PAGE)))
    pages = await asyncio.gather(
        *(c.get("/search", {**params, "limit": PAGE, "offset": o}) for o in offsets)
    )
    items: list[dict[str, Any]] = []
    for page in [first, *pages]:
        items.extend(page["_embedded"]["results"])
    unique = len({it["uri"] for it in items})
    if unique != total:
        raise RuntimeError(f"{kind}: enumerated {unique} unique URIs, API reports {total}")
    return total, items


def population_stats(total: int, items: list[dict[str, Any]]) -> dict[str, Any]:
    uris = {it["uri"] for it in items}
    hu = sum(1 for it in items if (it.get("preferredLabel") or {}).get("hu"))
    en = sum(1 for it in items if (it.get("preferredLabel") or {}).get("en"))
    same = sum(
        1
        for it in items
        if (lbl := it.get("preferredLabel") or {}).get("hu")
        and lbl.get("hu", "").strip().lower() == lbl.get("en", "").strip().lower()
    )
    types: dict[str, int] = {}
    for it in items:
        for t in it.get("hasSkillType") or ["(none)"]:
            key = t.rsplit("/", 1)[-1]
            types[key] = types.get(key, 0) + 1
    return {
        "total_reported": total,
        "items_returned": len(items),
        "unique_uris": len(uris),
        "hu_preferred_label": hu,
        "hu_preferred_label_share": round(hu / len(items), 4),
        "en_preferred_label": en,
        "hu_label_identical_to_en": same,
        "skill_types": types if any(k != "(none)" for k in types) else None,
    }


async def fetch_resource(c: Client, kind: str, uri: str) -> dict[str, Any]:
    d = await c.get(f"/resource/{kind}", {"uri": uri, "selectedVersion": VERSION, "language": "hu"})
    alt = d.get("alternativeLabel") or {}
    desc = d.get("description") or {}
    links = d.get("_links") or {}

    def has_desc(lang: str) -> bool:
        v = desc.get(lang)
        return bool(v and (v.get("literal") or "").strip())

    rec: dict[str, Any] = {
        "uri": uri,
        "hu_pref": bool((d.get("preferredLabel") or {}).get("hu")),
        "hu_alt_n": len(alt.get("hu") or []),
        "en_alt_n": len(alt.get("en") or []),
        "hu_desc": has_desc("hu"),
        "en_desc": has_desc("en"),
        "hu_desc_chars": len((desc.get("hu") or {}).get("literal") or ""),
        "status": d.get("status"),
    }
    if kind == "occupation":
        rec["isco_code"] = d.get("code")
        rec["essential_n"] = len(links.get("hasEssentialSkill") or [])
        rec["optional_n"] = len(links.get("hasOptionalSkill") or [])
    else:
        rec["skill_type"] = [
            x.get("uri", "").rsplit("/", 1)[-1] for x in (links.get("hasSkillType") or [])
        ]
    return rec


def sample_stats(recs: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(recs)

    def share(key: str, pred: Any) -> dict[str, Any]:
        k = sum(1 for r in recs if pred(r[key]))
        return {"count": k, "n": n, "share": round(k / n, 3), "ci95": wilson(k, n)}

    out: dict[str, Any] = {
        "n": n,
        "hu_preferred_label": share("hu_pref", bool),
        "hu_alternative_label_ge1": share("hu_alt_n", lambda v: v >= 1),
        "en_alternative_label_ge1": share("en_alt_n", lambda v: v >= 1),
        "hu_description": share("hu_desc", bool),
        "en_description": share("en_desc", bool),
        "hu_alt_labels_mean": round(statistics.mean(r["hu_alt_n"] for r in recs), 2),
        "en_alt_labels_mean": round(statistics.mean(r["en_alt_n"] for r in recs), 2),
        "hu_desc_chars_median": statistics.median(r["hu_desc_chars"] for r in recs),
    }
    if "essential_n" in recs[0]:
        out["essential_skills_mean"] = round(statistics.mean(r["essential_n"] for r in recs), 1)
        out["optional_skills_mean"] = round(statistics.mean(r["optional_n"] for r in recs), 1)
    return out


async def main() -> None:
    t_start = time.perf_counter()
    async with httpx.AsyncClient(
        timeout=60, headers={"User-Agent": "esco-coverage-spike/0.1"}
    ) as http:
        c = Client(http)

        unversioned = {}
        for kind in ("occupation", "skill"):
            d = await c.get(
                "/search", {"type": kind, "language": "hu", "limit": 1, "full": "false"}
            )
            unversioned[kind] = d["total"]

        occ_total, occ_items = await enumerate_type(c, "occupation")
        sk_total, sk_items = await enumerate_type(c, "skill")
        t_enum = time.perf_counter() - t_start

        rng = random.Random(SEED)
        occ_sample = rng.sample(sorted({i["uri"] for i in occ_items}), SAMPLE_SIZE)
        sk_sample = rng.sample(sorted({i["uri"] for i in sk_items}), SAMPLE_SIZE)

        n_before = c.requests
        lat_before = len(c.latencies)
        t0 = time.perf_counter()
        occ_recs = await asyncio.gather(*(fetch_resource(c, "occupation", u) for u in occ_sample))
        sk_recs = await asyncio.gather(*(fetch_resource(c, "skill", u) for u in sk_sample))
        t_res = time.perf_counter() - t0
        res_lat = sorted(c.latencies[lat_before:])

    resource_requests = c.requests - n_before
    per_req_wall = t_res / resource_requests
    full_crawl_requests = occ_total + sk_total
    result = {
        "esco_version": VERSION,
        "seed": SEED,
        "parallel": PARALLEL,
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "unversioned_search_totals": unversioned,
        "population": {
            "occupation": population_stats(occ_total, occ_items),
            "skill": population_stats(sk_total, sk_items),
        },
        "sample": {
            "occupation": sample_stats(list(occ_recs)),
            "skill": sample_stats(list(sk_recs)),
        },
        "http": {
            "requests_total": c.requests,
            "errors_total": c.errors,
            "enumeration_seconds": round(t_enum, 1),
            "resource_requests": resource_requests,
            "resource_seconds": round(t_res, 1),
            "resource_latency_p50_s": round(res_lat[len(res_lat) // 2], 3),
            "resource_latency_p95_s": round(res_lat[int(len(res_lat) * 0.95)], 3),
            "estimated_full_crawl_requests": full_crawl_requests,
            "estimated_full_crawl_minutes_at_6_parallel": round(
                full_crawl_requests * per_req_wall / 60, 1
            ),
        },
        "samples_raw": {"occupation": list(occ_recs), "skill": list(sk_recs)},
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {k: v for k, v in result.items() if k != "samples_raw"}
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
