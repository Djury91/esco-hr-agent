"""Full ESCO catalogue fetch for one pinned release (spike, throwaway).

Downloads every occupation and skill of ESCO ``v1.2.1`` through the public REST API and keeps
each response verbatim, one JSON file per concept, plus the search pages that enumerate them.
The processed ``hu``+``en`` snapshot is built from these raw files later; this script only
fetches and checks.

Method (option A of spike S1, see README for why not the scheme bulk endpoint):
1. Enumerate all URIs with ``/search`` (``full=false``, 500 per page). The search ``offset`` is
   a PAGE INDEX, not an item offset; we build the page requests ourselves and never follow the
   API's ``_links.next``, because those hrefs drop ``selectedVersion`` (found in this spike).
   Unique URIs must equal the reported total.
2. Fetch ``/resource/{kind}?uri=...`` once per concept. One response carries every release
   language (``preferredLabel``, ``alternativeLabel``, ``description`` keyed by language) and
   all links (essential / optional skills, ISCO group, broader concepts, skill type, reuse
   level), so ``hu`` and ``en`` need no separate requests.

Properties:
- ``selectedVersion`` is pinned on every request.
- Resumable: a concept whose file already exists and validates is skipped; files are written
  atomically (temp file + rename), so killing the process never leaves a half-written file.
- Polite: at most 6 requests in flight, timeouts, exponential back-off with jitter on
  timeouts / 429 / 5xx, a generic User-Agent without personal data.
- ``manifest.json``: release, API version, runs (start, end, requests, errors), counts per
  kind, SHA-256 of every raw file and a rolled-up hash.

Run from the repo root:
    uv run --no-project --with httpx python spikes/esco-fetch/fetch.py            # full fetch
    uv run --no-project --with httpx python spikes/esco-fetch/fetch.py --limit 20 \
        --out spikes/esco-fetch/out/smoke                                          # smoke run
    uv run --no-project --with httpx python spikes/esco-fetch/fetch.py --check     # validate
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import random
import re
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

BASE = "https://ec.europa.eu/esco/api"
RELEASE_NOTES = "https://ec.europa.eu/esco/api/doc/release_notes.html"
RELEASE = "v1.2.1"
LANGUAGES = ("hu", "en")
# The resource endpoint returns all languages; ``language`` only sets ``title`` / link titles.
REQUEST_LANGUAGE = "hu"
KINDS = ("occupation", "skill")
CLASS_NAME = {"occupation": "Occupation", "skill": "Skill"}
# Expected population of v1.2.1, measured in spike S1 (2026-12-11).
EXPECTED = {"occupation": 3039, "skill": 13939}
PAGE_SIZE = 500
MAX_CONCURRENCY = 6
MAX_ATTEMPTS = 6
BACKOFF_BASE_S = 2.0
BACKOFF_CAP_S = 60.0
PROGRESS_EVERY = 200
SEED = 20261211
USER_AGENT = "esco-catalogue-fetch/0.1 (python-httpx; research prototype)"
TIMEOUT = httpx.Timeout(connect=15.0, read=90.0, write=15.0, pool=None)
REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = REPO_ROOT / "data" / "raw" / "esco" / RELEASE
LOCAL_ID = re.compile(r"^[A-Za-z0-9._-]+$")


class FatalError(RuntimeError):
    """An error that retrying cannot fix (wrong release, unexpected payload)."""


# --------------------------------------------------------------------------------------------
# Files


def local_path(out: Path, kind: str, uri: str) -> Path:
    """Map a concept URI to its raw file: ``<out>/<kind>/<uuid>.json``."""
    local = uri.rstrip("/").rsplit("/", 1)[-1]
    if not LOCAL_ID.match(local) or f"/esco/{kind}/" not in uri:
        raise FatalError(f"unexpected {kind} URI shape: {uri}")
    return out / kind / f"{local}.json"


def page_path(out: Path, kind: str, page: int) -> Path:
    return out / "search" / kind / f"page-{page:04d}.json"


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def load_json(path: Path) -> Any | None:
    """Parsed JSON of a file, or None when it is missing or does not parse."""
    try:
        return json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None


def resource_ok(doc: Any, kind: str, uri: str) -> bool:
    return (
        isinstance(doc, dict)
        and doc.get("uri") == uri
        and doc.get("className") == CLASS_NAME[kind]
        and isinstance(doc.get("preferredLabel"), dict)
    )


def remove_stale_temp_files(out: Path) -> int:
    n = 0
    for tmp in out.rglob("*.tmp"):
        tmp.unlink()
        n += 1
    return n


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def raw_files(out: Path) -> list[Path]:
    files = [p for kind in KINDS for p in (out / kind).glob("*.json")]
    files += list((out / "search").rglob("page-*.json"))
    return sorted(files, key=lambda p: p.relative_to(out).as_posix())


# --------------------------------------------------------------------------------------------
# HTTP


@dataclass
class Stats:
    requests: int = 0
    errors: int = 0  # every failed attempt (non-200 or transport error), retried or not
    retries: int = 0
    bytes_body: int = 0
    bytes_wire: int = 0
    status: Counter[str] = field(default_factory=Counter)
    failed: list[dict[str, str]] = field(default_factory=list)  # gave up after retries


class Api:
    def __init__(self, http: httpx.AsyncClient, concurrency: int) -> None:
        self.http = http
        self.sem = asyncio.Semaphore(concurrency)
        self.stats = Stats()

    async def get(self, path: str, params: dict[str, Any]) -> bytes:
        """GET with the pinned release; returns the body of a 200 response.

        Retries timeouts, transport errors, 429 and 5xx with exponential back-off and jitter.
        Other 4xx and an "Invalid ESCO version" 500 are not retried.
        """
        params = {**params, "selectedVersion": RELEASE}
        last = ""
        for attempt in range(MAX_ATTEMPTS):
            retry_after: float | None = None
            async with self.sem:
                self.stats.requests += 1
                try:
                    r = await self.http.get(f"{BASE}{path}", params=params)
                except httpx.TransportError as exc:  # timeouts are TransportErrors too
                    self.stats.errors += 1
                    self.stats.status[type(exc).__name__] += 1
                    last = f"{type(exc).__name__}: {exc}"
                else:
                    self.stats.status[str(r.status_code)] += 1
                    self.stats.bytes_wire += r.num_bytes_downloaded
                    if r.status_code == 200:
                        self.stats.bytes_body += len(r.content)
                        return r.content
                    self.stats.errors += 1
                    last = f"HTTP {r.status_code}: {r.text[:200]}"
                    if "Invalid ESCO version" in r.text:
                        raise FatalError(f"release {RELEASE} rejected by the API: {last}")
                    if r.status_code != 429 and r.status_code < 500:
                        raise LookupError(last)
                    ra = r.headers.get("Retry-After", "")
                    retry_after = float(ra) if ra.isdigit() else None
            if attempt + 1 < MAX_ATTEMPTS:
                self.stats.retries += 1
                delay = min(BACKOFF_CAP_S, BACKOFF_BASE_S * 2**attempt) + random.random()
                await asyncio.sleep(max(delay, retry_after or 0.0))
        raise LookupError(f"gave up after {MAX_ATTEMPTS} attempts: {last}")


async def api_version(http: httpx.AsyncClient) -> str | None:
    """Current REST API version from the release notes (best effort, not part of the data)."""
    try:
        r = await http.get(RELEASE_NOTES, follow_redirects=True)
    except httpx.HTTPError:
        return None
    m = re.search(r"(?i)version\s*([0-9]+\.[0-9]+\.[0-9]+)", re.sub(r"<[^>]+>", " ", r.text))
    return m.group(1) if m else None


# --------------------------------------------------------------------------------------------
# Enumeration


def page_valid(doc: Any, total: int | None, expected_len: int | None) -> bool:
    if not isinstance(doc, dict) or "_embedded" not in doc:
        return False
    if total is not None and doc.get("total") != total:
        return False
    results = doc["_embedded"].get("results")
    return isinstance(results, list) and (expected_len is None or len(results) == expected_len)


async def get_page(api: Api, out: Path, kind: str, page: int, total: int | None) -> Any:
    expected_len = None
    if total is not None:
        expected_len = min(PAGE_SIZE, total - page * PAGE_SIZE)
    path = page_path(out, kind, page)
    doc = load_json(path)
    if page_valid(doc, total, expected_len):
        return doc
    params = {
        "type": kind,
        "language": REQUEST_LANGUAGE,
        "full": "false",
        "limit": PAGE_SIZE,
        # Trap (S1): ``offset`` is a page index, not an item offset.
        "offset": page,
    }
    body = await api.get("/search", params)
    doc = json.loads(body)
    if not page_valid(doc, total, expected_len):
        raise FatalError(f"{kind} search page {page}: unexpected shape or total")
    write_atomic(path, body)
    return doc


async def enumerate_kind(api: Api, out: Path, kind: str) -> tuple[int, list[str]]:
    first = await get_page(api, out, kind, 0, None)
    total = int(first["total"])
    n_pages = math.ceil(total / PAGE_SIZE)
    rest = await asyncio.gather(*(get_page(api, out, kind, p, total) for p in range(1, n_pages)))
    uris: list[str] = []
    for doc in [first, *rest]:
        for item in doc["_embedded"]["results"]:
            if item.get("className") != CLASS_NAME[kind]:
                raise FatalError(f"{kind} search returned a {item.get('className')}")
            uris.append(item["uri"])
    unique = sorted(set(uris))
    if len(unique) != total:
        raise FatalError(f"{kind}: {len(unique)} unique URIs enumerated, API reports {total}")
    return total, unique


# --------------------------------------------------------------------------------------------
# Resource fetch


@dataclass
class Progress:
    todo: int
    started: float = field(default_factory=time.perf_counter)
    fetched: int = 0
    failed: int = 0

    def line(self, api: Api) -> str:
        elapsed = time.perf_counter() - self.started
        rate = self.fetched / elapsed if elapsed > 0 else 0.0
        left = self.todo - self.fetched - self.failed
        eta = f"{left / rate / 60:.1f} min" if rate > 0 else "?"
        return (
            f"[{time.strftime('%H:%M:%S')}] {self.fetched + self.failed}/{self.todo} "
            f"(fetched {self.fetched}, failed {self.failed}) "
            f"{rate:.2f} concepts/s, requests {api.stats.requests}, errors {api.stats.errors}, "
            f"ETA {eta}"
        )


async def worker(
    api: Api, out: Path, queue: asyncio.Queue[tuple[str, str]], prog: Progress
) -> None:
    while True:
        try:
            kind, uri = queue.get_nowait()
        except asyncio.QueueEmpty:
            return
        try:
            body = await api.get(f"/resource/{kind}", {"uri": uri, "language": REQUEST_LANGUAGE})
            if not resource_ok(json.loads(body), kind, uri):
                raise LookupError("response does not describe the requested concept")
            write_atomic(local_path(out, kind, uri), body)
            prog.fetched += 1
        except (LookupError, ValueError) as exc:
            prog.failed += 1
            api.stats.failed.append({"kind": kind, "uri": uri, "error": str(exc)[:300]})
        done = prog.fetched + prog.failed
        if done % PROGRESS_EVERY == 0 or done == prog.todo:
            print(prog.line(api), flush=True)


def select(uris: list[str], limit: int | None) -> list[str]:
    """All URIs, or a seeded random sample whose smaller sizes are prefixes of larger ones."""
    if limit is None:
        return uris
    shuffled = list(uris)
    random.Random(SEED).shuffle(shuffled)
    return sorted(shuffled[:limit])


def write_manifest(
    out: Path, run: dict[str, Any], totals: dict[str, int], api_ver: str | None
) -> None:
    path = out / "manifest.json"
    old = load_json(path)
    runs = (old.get("runs") if isinstance(old, dict) else None) or []
    runs.append(run)
    files = {p.relative_to(out).as_posix(): sha256_file(p) for p in raw_files(out)}
    rollup = hashlib.sha256(
        "".join(f"{digest}  {name}\n" for name, digest in files.items()).encode()
    ).hexdigest()
    counts = {kind: len(list((out / kind).glob("*.json"))) for kind in KINDS}
    manifest = {
        "source": BASE,
        "release": RELEASE,
        "api_version": api_ver,
        "languages_kept_downstream": list(LANGUAGES),
        "request_language": REQUEST_LANGUAGE,
        "user_agent": USER_AGENT,
        "started_at": runs[0]["started_at"],
        "finished_at": run["finished_at"],
        "requests_total": sum(r["requests"] for r in runs),
        "errors_total": sum(r["errors"] for r in runs),
        "totals_reported": totals,
        "counts": counts,
        "complete": all(counts[k] == totals.get(k) for k in KINDS),
        "runs": runs,
        "rollup_sha256": rollup,
        "rollup_method": "sha256 over lines '<sha256>  <relative path>\\n' sorted by path",
        "files": files,
    }
    write_atomic(path, json.dumps(manifest, ensure_ascii=False, indent=1).encode("utf-8"))


def prepare(out: Path) -> int:
    """Create the folder, refuse a folder of another release, drop half-written files."""
    out.mkdir(parents=True, exist_ok=True)
    old = load_json(out / "manifest.json")
    if isinstance(old, dict) and old.get("release") != RELEASE:
        raise FatalError(f"{out} holds release {old.get('release')}, not {RELEASE}")
    return remove_stale_temp_files(out)


async def fetch(out: Path, limit: int | None, concurrency: int) -> int:
    stale = prepare(out)
    started_at = datetime.now(UTC).isoformat(timespec="seconds")
    t0 = time.perf_counter()
    limits = httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)
    async with httpx.AsyncClient(
        timeout=TIMEOUT, limits=limits, headers={"User-Agent": USER_AGENT}
    ) as http:
        api = Api(http, concurrency)
        api_ver = await api_version(http)
        totals: dict[str, int] = {}
        selected: dict[str, list[str]] = {}
        for kind in KINDS:
            totals[kind], uris = await enumerate_kind(api, out, kind)
            selected[kind] = select(uris, limit)
        t_enum = time.perf_counter() - t0

        queue: asyncio.Queue[tuple[str, str]] = asyncio.Queue()
        skipped = Counter[str]()
        todo = Counter[str]()
        for kind in KINDS:
            for uri in selected[kind]:
                if resource_ok(load_json(local_path(out, kind, uri)), kind, uri):
                    skipped[kind] += 1
                else:
                    todo[kind] += 1
                    queue.put_nowait((kind, uri))
        prog = Progress(todo=queue.qsize())
        print(
            f"release {RELEASE}, API {api_ver}; totals {totals}; enumeration {t_enum:.1f} s; "
            f"selected {sum(len(v) for v in selected.values())}, already on disk {dict(skipped)}, "
            f"to fetch {dict(todo)}; concurrency {concurrency}; stale temp files removed {stale}",
            flush=True,
        )
        t_res = time.perf_counter()
        try:
            await asyncio.gather(*(worker(api, out, queue, prog) for _ in range(concurrency)))
        finally:
            res_seconds = time.perf_counter() - t_res
            run = {
                "started_at": started_at,
                "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "limit": limit,
                "seed": SEED if limit is not None else None,
                "concurrency": concurrency,
                "selected": {k: len(v) for k, v in selected.items()},
                "skipped_existing": dict(skipped),
                "fetched": prog.fetched,
                "failed": api.stats.failed,
                "requests": api.stats.requests,
                "errors": api.stats.errors,
                "retries": api.stats.retries,
                "status_counts": dict(api.stats.status),
                "bytes_body": api.stats.bytes_body,
                "bytes_wire": api.stats.bytes_wire,
                "enumeration_seconds": round(t_enum, 1),
                "resource_seconds": round(res_seconds, 1),
            }
            write_manifest(out, run, totals, api_ver)

    report_run(out, run, totals)
    return 1 if api.stats.failed else 0


def report_run(out: Path, run: dict[str, Any], totals: dict[str, int]) -> None:
    """Print throughput and the extrapolation to the full release."""
    secs = run["resource_seconds"]
    fetched = run["fetched"]
    sizes = {kind: [p.stat().st_size for p in (out / kind).glob("*.json")] for kind in KINDS}
    mean = {k: (sum(v) / len(v) if v else 0.0) for k, v in sizes.items()}
    population = sum(totals.values())
    summary: dict[str, Any] = {
        "fetched_this_run": fetched,
        "resource_seconds": secs,
        "concepts_per_s": round(fetched / secs, 2) if secs else None,
        "requests_total_this_run": run["requests"],
        "errors_this_run": run["errors"],
        "failed_this_run": len(run["failed"]),
        "wire_bytes_per_body_byte": (
            round(run["bytes_wire"] / run["bytes_body"], 3) if run["bytes_body"] else None
        ),
        "on_disk_files": {k: len(v) for k, v in sizes.items()},
        "mean_raw_bytes_per_concept": {k: round(v) for k, v in mean.items()},
    }
    if fetched and secs:
        summary["extrapolated_full_fetch_minutes"] = round(population / (fetched / secs) / 60, 1)
    summary["extrapolated_full_raw_mb"] = round(sum(mean[k] * totals[k] for k in KINDS) / 1e6, 1)
    print(json.dumps(summary, indent=2), flush=True)


# --------------------------------------------------------------------------------------------
# Completeness check (offline)


def links(doc: dict[str, Any], name: str) -> list[dict[str, Any]]:
    value = (doc.get("_links") or {}).get(name) or []
    return value if isinstance(value, list) else [value]


def check(out: Path) -> int:
    results: list[tuple[str, bool, str]] = []

    def record(name: str, ok: bool, detail: str = "") -> None:
        results.append((name, ok, detail))

    # Enumeration: unique URIs per kind equal the reported total and the S1 expectation.
    enumerated: dict[str, set[str]] = {}
    for kind in KINDS:
        pages = sorted((out / "search" / kind).glob("page-*.json"))
        docs = [load_json(p) for p in pages]
        uris = {
            it["uri"]
            for d in docs
            if isinstance(d, dict)
            for it in d.get("_embedded", {}).get("results", [])
        }
        totals = {d.get("total") for d in docs if isinstance(d, dict)}
        enumerated[kind] = uris
        record(
            f"enumeration.{kind}",
            totals == {EXPECTED[kind]} and len(uris) == EXPECTED[kind],
            f"{len(pages)} pages, {len(uris)} unique URIs, reported total {sorted(totals)}, "
            f"expected {EXPECTED[kind]}",
        )

    # Raw resource files: parse, describe the right concept, cover the enumerated set.
    concepts: dict[str, dict[str, dict[str, Any]]] = {k: {} for k in KINDS}
    bad_files: list[str] = []
    for kind in KINDS:
        for p in sorted((out / kind).glob("*.json")):
            doc = load_json(p)
            uri = doc.get("uri") if isinstance(doc, dict) else None
            if not isinstance(uri, str) or not resource_ok(doc, kind, uri):
                bad_files.append(p.name)
                continue
            if local_path(out, kind, uri) != p:
                bad_files.append(p.name)
                continue
            concepts[kind][uri] = doc
    record("files.valid", not bad_files, f"{len(bad_files)} invalid: {bad_files[:5]}")
    for kind in KINDS:
        have = set(concepts[kind])
        missing = enumerated[kind] - have
        extra = have - enumerated[kind]
        record(
            f"count.{kind}",
            len(have) == EXPECTED[kind] and not missing and not extra,
            f"{len(have)} on disk, expected {EXPECTED[kind]}, missing {len(missing)}, "
            f"not enumerated {len(extra)}",
        )

    # Every concept has a hu and an en preferred label.
    for kind in KINDS:
        lacking = [
            u
            for u, d in concepts[kind].items()
            if not all((d.get("preferredLabel") or {}).get(lang, "").strip() for lang in LANGUAGES)
        ]
        record(
            f"labels.{kind}.preferred_hu_en",
            not lacking,
            f"{len(lacking)} of {len(concepts[kind])} lack hu or en: {lacking[:3]}",
        )

    # Referential integrity. Against the enumerated release (must hold even on a subset) and
    # against the fetched files (holds only when the fetch is complete).
    linked: set[str] = set()
    both = 0
    no_isco = []
    for uri, d in concepts["occupation"].items():
        ess = {x["uri"] for x in links(d, "hasEssentialSkill")}
        opt = {x["uri"] for x in links(d, "hasOptionalSkill")}
        both += len(ess & opt)
        linked |= ess | opt
        code = d.get("code") or ""
        if not re.match(r"^\d{4}(\.\d+)*$", code):
            no_isco.append(uri)
    dangling = linked - enumerated["skill"]
    record(
        "integrity.occupation_skills_in_release",
        not dangling,
        f"{len(linked)} distinct linked skills, {len(dangling)} not in the enumerated skill set",
    )
    unfetched = linked - set(concepts["skill"])
    record(
        "integrity.occupation_skills_fetched",
        not unfetched,
        f"{len(unfetched)} linked skills have no raw file",
    )
    record("occupation.isco_code", not no_isco, f"{len(no_isco)} without an ISCO-based code")
    broader_occ = {
        x["uri"] for d in concepts["occupation"].values() for x in links(d, "broaderOccupation")
    }
    broader_sk = {x["uri"] for d in concepts["skill"].values() for x in links(d, "broaderSkill")}
    record(
        "integrity.broader_in_release",
        broader_occ <= enumerated["occupation"] and broader_sk <= enumerated["skill"],
        f"broaderOccupation outside release {len(broader_occ - enumerated['occupation'])}, "
        f"broaderSkill outside release {len(broader_sk - enumerated['skill'])}",
    )

    # Raw files match the manifest.
    manifest = load_json(out / "manifest.json")
    if not isinstance(manifest, dict):
        record("manifest.sha256", False, "manifest.json missing or unreadable")
    else:
        files = manifest.get("files") or {}
        on_disk = {p.relative_to(out).as_posix(): p for p in raw_files(out)}
        mismatched = [n for n, p in on_disk.items() if files.get(n) != sha256_file(p)]
        unlisted = set(files) - set(on_disk)
        record(
            "manifest.sha256",
            manifest.get("release") == RELEASE and not mismatched and not unlisted,
            f"release {manifest.get('release')}, {len(on_disk)} files, "
            f"{len(mismatched)} hash mismatches, {len(unlisted)} listed but missing",
        )

    info = coverage_info(concepts, both)
    width = max(len(n) for n, _, _ in results)
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name:<{width}}  {detail}")
    print(json.dumps({"info": info}, ensure_ascii=False, indent=2))
    report = {
        "release": RELEASE,
        "checked_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in results],
        "info": info,
    }
    write_atomic(out / "check.json", json.dumps(report, ensure_ascii=False, indent=1).encode())
    return 0 if all(ok for _, ok, _ in results) else 1


def coverage_info(concepts: dict[str, dict[str, dict[str, Any]]], both: int) -> dict[str, Any]:
    """Coverage numbers that inform the design but do not fail the check."""
    info: dict[str, Any] = {"essential_and_optional_duplicates": both}
    for kind, docs in concepts.items():
        n = len(docs) or 1

        def share(pred: Any, docs: dict[str, dict[str, Any]] = docs, n: int = n) -> float:
            return round(sum(1 for d in docs.values() if pred(d)) / n, 3)

        key_counts = Counter(k for d in docs.values() for k in d)
        link_counts = Counter(k for d in docs.values() for k in (d.get("_links") or {}))
        k_info: dict[str, Any] = {
            "n": len(docs),
            "status_not_released": sum(1 for d in docs.values() if d.get("status") != "released"),
            "keys_seen": dict(sorted(key_counts.items())),
            "links_seen": dict(sorted(link_counts.items())),
        }
        for lang in LANGUAGES:
            k_info[f"{lang}_description_share"] = share(
                lambda d, lang=lang: (
                    ((d.get("description") or {}).get(lang) or {}).get("literal", "").strip()
                )
            )
            k_info[f"{lang}_alt_label_share"] = share(
                lambda d, lang=lang: (d.get("alternativeLabel") or {}).get(lang)
            )
            k_info[f"{lang}_hidden_label_share"] = share(
                lambda d, lang=lang: (d.get("hiddenLabel") or {}).get(lang)
            )
        if kind == "skill":
            k_info["skill_type"] = dict(
                Counter(
                    (links(d, "hasSkillType") or [{"uri": "(none)"}])[0]["uri"].rsplit("/", 1)[-1]
                    for d in docs.values()
                )
            )
            k_info["reuse_level"] = dict(
                Counter(
                    (links(d, "hasReuseLevel") or [{"uri": "(none)"}])[0]["uri"].rsplit("/", 1)[-1]
                    for d in docs.values()
                )
            )
        info[kind] = k_info
    return info


# --------------------------------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="raw output folder")
    ap.add_argument("--limit", type=int, help="fetch only N occupations and N skills (smoke)")
    ap.add_argument(
        "--concurrency",
        type=int,
        default=MAX_CONCURRENCY,
        choices=range(1, MAX_CONCURRENCY + 1),
        metavar=f"1..{MAX_CONCURRENCY}",
    )
    ap.add_argument("--check", action="store_true", help="validate completeness, no network")
    args = ap.parse_args()
    out: Path = args.out.resolve()
    if args.check:
        return check(out)
    try:
        return asyncio.run(fetch(out, args.limit, args.concurrency))
    except FatalError as exc:
        print(f"FATAL: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
