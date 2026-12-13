"""Download one pinned ESCO release from the public REST API, and check the download offline.

The fetcher (DESIGN 10.2, step 1; ADR-003) enumerates every occupation and skill URI with
`/search` and then requests each concept once from `/resource/<kind>`. One resource response
carries every release language and all links, so `hu` and `en` need no separate requests. The
raw layout is the one of spike E0 (`spikes/esco-fetch`):

    <out_dir>/search/<kind>/page-NNNN.json     the enumeration pages, verbatim
    <out_dir>/<kind>/<uuid>.json               one raw document per concept, verbatim
    <out_dir>/manifest.json                    release, runs with their errors, SHA-256 per file

Traps measured against the real API, each with a test:

- `selectedVersion` is sent on every request; without it the API answers from an older release.
- The `offset` of `/search` is a page index, and the `_links.next` / `self` hrefs of a page drop
  `selectedVersion`. The fetcher builds every request itself and never follows an API link.
- The unique enumerated URIs must equal the total the API reports, otherwise the run stops.
- A file is trusted on resume only if it parses and describes the concept it is named after.
- Files are written under a temporary name and renamed, so a kill leaves no half file.

Stopping a run on Windows: `uv run` does not stop its child process, so interrupt with Ctrl+C in
the console that runs it.
"""

import asyncio
import hashlib
import json
import math
import os
import random
import re
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Coroutine, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple, cast, get_args

import httpx

from esco_hr_agent.esco.models import Kind

BASE_URL = "https://ec.europa.eu/esco/api"
DEFAULT_RELEASE = "v1.2.1"
KINDS: tuple[Kind, ...] = get_args(Kind)
PAGE_SIZE = 500
MAX_CONCURRENCY = 6
MAX_ATTEMPTS = 6
BACKOFF_BASE_S = 2.0
BACKOFF_CAP_S = 60.0
PROGRESS_EVERY = 200
# Sanity bound on a reported total (v1.2.1 has 13 939 skills); a larger one is a broken response.
MAX_REPORTED_TOTAL = 100_000
SAMPLE_SEED = 20261211
REQUEST_LANGUAGE = "hu"
USER_AGENT = "esco-catalogue-fetch/0.1 (python-httpx; research prototype)"
TIMEOUT = httpx.Timeout(connect=15.0, read=90.0, write=15.0, pool=None)
MANIFEST_NAME = "manifest.json"
SEARCH_DIR = "search"
LANGUAGES = ("hu", "en")

_CLASS_NAME: dict[Kind, str] = {"occupation": "Occupation", "skill": "Skill"}
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_CONCEPT_URI = re.compile(rf"^http://data\.europa\.eu/esco/(occupation|skill)/({_UUID})$")
_CONCEPT_FILE = re.compile(rf"^{_UUID}\.json$")
_PAGE_FILE = re.compile(r"^page-\d{4}\.json$")
_RELEASE = re.compile(r"^v\d+(\.\d+)*$")
_LINK_NAMES = ("hasEssentialSkill", "hasOptionalSkill")

Sleep = Callable[[float], Awaitable[None]]


class FetchError(Exception):
    """The run cannot continue or the download cannot be trusted."""


class ConceptRequestError(Exception):
    """One request failed for good (after its retries): the concept goes to the failed list."""


@dataclass(frozen=True)
class FailedConcept:
    kind: Kind
    uri: str
    error: str


@dataclass(frozen=True)
class Progress:
    """A snapshot for the progress callback: concepts done of `todo` in this run."""

    todo: int
    fetched: int
    failed: int
    requests: int
    errors: int
    elapsed_s: float


@dataclass(frozen=True)
class FetchReport:
    totals: dict[Kind, int]
    selected: dict[Kind, int]
    skipped: dict[Kind, int]
    fetched: int
    failed: list[FailedConcept]
    requests: int
    errors: int
    retries: int
    stale_temp_files_removed: int
    seconds: float

    @property
    def ok(self) -> bool:
        return not self.failed


# Files -----------------------------------------------------------------------------------------


def concept_path(out_dir: Path, kind: Kind, uri: str) -> Path:
    """The raw file of a concept URI; refuses a URI that is not an ESCO concept of this kind.

    The UUID in the URI comes from the API and becomes part of a path, so only the exact shape
    `http://data.europa.eu/esco/<kind>/<uuid>` is accepted.
    """
    match = _CONCEPT_URI.fullmatch(uri)
    if match is None or match.group(1) != kind:
        raise FetchError(f"Váratlan {kind} URI: {uri!r}")
    return out_dir / kind / f"{match.group(2)}.json"


def page_path(out_dir: Path, kind: Kind, page: int) -> Path:
    return out_dir / SEARCH_DIR / kind / f"page-{page:04d}.json"


def write_atomic(path: Path, data: bytes) -> None:
    """Write through a temporary file and a rename: the final name never holds a partial file.

    A file system error stops the run (`FetchError`): repeating the same write would not help.
    """
    temporary = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_bytes(data)
        os.replace(temporary, path)
    except OSError as exc:
        raise FetchError(f"Nem írható: {path.name}: {exc.strerror or exc}") from None


def _parsed(body: bytes) -> Any:
    """The parsed JSON, or None when it does not parse (no raw document is a bare `null`)."""
    try:
        return json.loads(body)
    except ValueError:
        return None


def read_json(path: Path) -> Any:
    """The parsed JSON of a file, or None when it is missing or does not parse."""
    try:
        return _parsed(path.read_bytes())
    except OSError:
        return None


def concept_ok(doc: Any, kind: Kind, uri: str) -> bool:
    """True if the document is a resource response describing exactly this concept."""
    return (
        isinstance(doc, dict)
        and doc.get("uri") == uri
        and doc.get("className") == _CLASS_NAME[kind]
        and isinstance(doc.get("preferredLabel"), dict)
    )


def raw_files(out_dir: Path) -> list[Path]:
    """Every file under the raw folders, of any name, sorted by relative path."""
    roots = [out_dir / name for name in (*KINDS, SEARCH_DIR)]
    files = [p for root in roots for p in root.rglob("*") if p.is_file()]
    return sorted(files, key=lambda p: p.relative_to(out_dir).as_posix())


def remove_stale_temp_files(out_dir: Path) -> int:
    """Drop what a killed run of ours left behind, and nothing else.

    Only the places and names `write_atomic` uses are looked at: `out_dir` may be a mistyped path
    to a folder with somebody else's temporary files.
    """
    stale = [out_dir / f"{MANIFEST_NAME}.tmp"]
    for kind in KINDS:
        stale += (out_dir / kind).glob("*.json.tmp")
        stale += (out_dir / SEARCH_DIR / kind).glob("*.json.tmp")
    found = [path for path in stale if path.is_file()]
    for path in found:
        path.unlink()
    return len(found)


def _relative(out_dir: Path, path: Path) -> str:
    return path.relative_to(out_dir).as_posix()


# HTTP ------------------------------------------------------------------------------------------


@dataclass
class _Stats:
    requests: int = 0
    errors: int = 0  # every failed attempt, retried or not
    retries: int = 0
    bytes_body: int = 0
    status: Counter[str] = field(default_factory=Counter)


class _Retry(NamedTuple):
    reason: str
    retry_after: float | None


class _Api:
    """GET requests with the pinned release, bounded parallelism and bounded retries."""

    def __init__(
        self, http: httpx.AsyncClient, release: str, concurrency: int, sleep: Sleep
    ) -> None:
        self.stats = _Stats()
        self._http = http
        self._release = release
        self._slots = asyncio.Semaphore(concurrency)
        self._sleep = sleep
        self._jitter = random.Random(SAMPLE_SEED)

    async def get(self, path: str, params: dict[str, Any]) -> bytes:
        """The body of a 200 response. Timeouts, transport errors, 429 and 5xx are retried with
        exponential back-off; "Invalid ESCO version" stops the run; other 4xx fail the request.
        """
        query = {**params, "selectedVersion": self._release}
        reason = ""
        for attempt in range(MAX_ATTEMPTS):
            outcome = await self._attempt(path, query)
            if isinstance(outcome, bytes):
                return outcome
            reason = outcome.reason
            if attempt + 1 < MAX_ATTEMPTS:
                self.stats.retries += 1
                await self._sleep(self._delay(attempt, outcome.retry_after))
        raise ConceptRequestError(f"{MAX_ATTEMPTS} kísérlet után sem sikerült: {reason}")

    async def _attempt(self, path: str, query: dict[str, Any]) -> bytes | _Retry:
        async with self._slots:
            self.stats.requests += 1
            try:
                response = await self._http.get(
                    f"{BASE_URL}{path}", params=query, headers={"User-Agent": USER_AGENT}
                )
            except httpx.RequestError as exc:  # timeouts are request errors too
                self.stats.errors += 1
                self.stats.status[type(exc).__name__] += 1
                return _Retry(f"{type(exc).__name__}: {exc}", None)
        self.stats.status[str(response.status_code)] += 1
        if response.status_code == 200:
            self.stats.bytes_body += len(response.content)
            return response.content
        self.stats.errors += 1
        reason = f"HTTP {response.status_code}: {response.text[:200]}"
        if "Invalid ESCO version" in response.text:
            raise FetchError(f"Az API elutasította a(z) {self._release} kiadást: {reason}")
        if response.status_code != 429 and response.status_code < 500:
            raise ConceptRequestError(reason)
        header = response.headers.get("Retry-After", "")
        return _Retry(reason, float(header) if header.isdigit() else None)

    def _delay(self, attempt: int, retry_after: float | None) -> float:
        backoff = BACKOFF_BASE_S * 2.0**attempt + self._jitter.random()
        return min(BACKOFF_CAP_S, max(backoff, retry_after or 0.0))


async def _run_all[T](jobs: Iterable[Coroutine[Any, Any, T]]) -> list[T]:
    """Run the jobs together; the first `FetchError` cancels the others and is re-raised."""
    try:
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(job) for job in jobs]
    except* FetchError as stopped:
        raise stopped.exceptions[0] from None
    return [task.result() for task in tasks]


# Enumeration -----------------------------------------------------------------------------------


def _page_shape_ok(doc: Any, page: int) -> bool:
    if not isinstance(doc, dict):
        return False
    total = doc.get("total")
    results = (doc.get("_embedded") or {}).get("results")
    is_count = isinstance(total, int) and not isinstance(total, bool)
    return is_count and doc.get("offset") == page and isinstance(results, list)


def _cached_page_ok(doc: Any, page: int, page_size: int, total: int | None) -> bool:
    """A page on disk is trusted only if it has the length its own total demands."""
    if not _page_shape_ok(doc, page):
        return False
    if total is not None and doc["total"] != total:
        return False
    expected = min(page_size, int(doc["total"]) - page * page_size)
    return len(doc["_embedded"]["results"]) == expected


async def _get_page(
    api: _Api, out_dir: Path, kind: Kind, page: int, page_size: int, total: int | None
) -> dict[str, Any]:
    path = page_path(out_dir, kind, page)
    cached = read_json(path)
    if _cached_page_ok(cached, page, page_size, total):
        return cast(dict[str, Any], cached)
    # The offset is a page index, not an item offset (spike S1).
    params = {
        "type": kind,
        "language": REQUEST_LANGUAGE,
        "full": "false",
        "limit": page_size,
        "offset": page,
    }
    try:
        body = await api.get("/search", params)
    except ConceptRequestError as exc:
        raise FetchError(f"A(z) {kind} {page}. keresési oldala nem tölthető le: {exc}") from None
    doc = _parsed(body)
    if not _page_shape_ok(doc, page) or (total is not None and doc["total"] != total):
        raise FetchError(f"A(z) {kind} {page}. keresési oldalának alakja vagy összege váratlan")
    write_atomic(path, body)
    return cast(dict[str, Any], doc)


async def _enumerate_kind(
    api: _Api, out_dir: Path, kind: Kind, page_size: int
) -> tuple[int, list[str]]:
    """The reported total and the sorted unique URIs; they must agree or the run stops."""
    first = await _get_page(api, out_dir, kind, 0, page_size, None)
    total = int(first["total"])
    if not 1 <= total <= MAX_REPORTED_TOTAL:
        raise FetchError(f"A(z) {kind} jelentett összege nem elfogadható: {total}")
    rest = await _run_all(
        _get_page(api, out_dir, kind, page, page_size, total)
        for page in range(1, math.ceil(total / page_size))
    )
    uris: set[str] = set()
    for doc in [first, *rest]:
        for item in doc["_embedded"]["results"]:
            if not isinstance(item, dict) or item.get("className") != _CLASS_NAME[kind]:
                raise FetchError(f"A(z) {kind} keresés nem {_CLASS_NAME[kind]} elemet adott")
            concept_path(out_dir, kind, str(item.get("uri")))
            uris.add(item["uri"])
    if len(uris) != total:
        raise FetchError(
            f"{kind}: {len(uris)} egyedi URI-t gyűjtöttem, az API {total} elemet jelent"
        )
    return total, sorted(uris)


def _sample(uris: list[str], limit: int | None) -> list[str]:
    """All URIs, or a seeded sample whose smaller sizes are prefixes of the larger ones."""
    if limit is None:
        return uris
    shuffled = list(uris)
    random.Random(SAMPLE_SEED).shuffle(shuffled)
    return sorted(shuffled[:limit])


# Resources -------------------------------------------------------------------------------------


@dataclass
class _Tally:
    todo: int
    on_progress: Callable[[Progress], None] | None
    api: _Api
    started: float = field(default_factory=time.perf_counter)
    fetched: int = 0
    failed: list[FailedConcept] = field(default_factory=list)

    def done(self) -> None:
        finished = self.fetched + len(self.failed)
        if self.on_progress is not None and (
            finished % PROGRESS_EVERY == 0 or finished == self.todo
        ):
            self.on_progress(
                Progress(
                    todo=self.todo,
                    fetched=self.fetched,
                    failed=len(self.failed),
                    requests=self.api.stats.requests,
                    errors=self.api.stats.errors,
                    elapsed_s=time.perf_counter() - self.started,
                )
            )


async def _fetch_concept(api: _Api, out_dir: Path, kind: Kind, uri: str) -> None:
    body = await api.get(f"/resource/{kind}", {"uri": uri, "language": REQUEST_LANGUAGE})
    if not concept_ok(json.loads(body), kind, uri):
        raise ConceptRequestError("A válasz nem a kért fogalmat írja le")
    write_atomic(concept_path(out_dir, kind, uri), body)


async def _worker(
    api: _Api, out_dir: Path, queue: asyncio.Queue[tuple[Kind, str]], tally: _Tally
) -> None:
    while True:
        try:
            kind, uri = queue.get_nowait()
        except asyncio.QueueEmpty:
            return
        try:
            await _fetch_concept(api, out_dir, kind, uri)
            tally.fetched += 1
        except (ConceptRequestError, ValueError) as exc:
            tally.failed.append(FailedConcept(kind, uri, str(exc)[:300]))
        tally.done()


def _plan(
    out_dir: Path, selected: dict[Kind, list[str]]
) -> tuple[asyncio.Queue[tuple[Kind, str]], dict[Kind, int]]:
    """Queue the concepts whose file is missing, cut off or about another concept."""
    queue: asyncio.Queue[tuple[Kind, str]] = asyncio.Queue()
    skipped: dict[Kind, int] = dict.fromkeys(KINDS, 0)
    for kind, uris in selected.items():
        for uri in uris:
            if concept_ok(read_json(concept_path(out_dir, kind, uri)), kind, uri):
                skipped[kind] += 1
            else:
                queue.put_nowait((kind, uri))
    return queue, skipped


# Manifest --------------------------------------------------------------------------------------


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_manifest(
    out_dir: Path, release: str, run: dict[str, Any], totals: dict[Kind, int]
) -> None:
    old = read_json(out_dir / MANIFEST_NAME)
    old = old if isinstance(old, dict) else {}
    runs = [*(old.get("runs") or []), run]
    files = {_relative(out_dir, p): _sha256(p) for p in raw_files(out_dir)}
    counts = {kind: len(list((out_dir / kind).glob("*.json"))) for kind in KINDS}
    reported = totals or old.get("totals_reported") or {}
    rollup = "".join(f"{digest}  {name}\n" for name, digest in files.items())
    manifest = {
        "source": BASE_URL,
        "release": release,
        "request_language": REQUEST_LANGUAGE,
        "user_agent": USER_AGENT,
        "started_at": runs[0]["started_at"],
        "finished_at": run["finished_at"],
        "requests_total": sum(r["requests"] for r in runs),
        "errors_total": sum(r["errors"] for r in runs),
        "totals_reported": reported,
        "counts": counts,
        "complete": bool(reported) and all(counts[k] == reported.get(k) for k in KINDS),
        "runs": runs,
        "rollup_sha256": hashlib.sha256(rollup.encode()).hexdigest(),
        "rollup_method": "sha256 over '<sha256>  <relative path>' lines sorted by path",
        "files": files,
    }
    write_atomic(
        out_dir / MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=1).encode("utf-8")
    )


# The run ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Job:
    out_dir: Path
    release: str
    concurrency: int
    limit: int | None
    page_size: int
    sleep: Sleep
    on_progress: Callable[[Progress], None] | None


def _prepare(out_dir: Path, release: str) -> int:
    """Create the folder, refuse one of another release, drop half-written files."""
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = read_json(out_dir / MANIFEST_NAME)
    if isinstance(manifest, dict) and manifest.get("release") != release:
        raise FetchError(
            f"A mappa a(z) {manifest.get('release')} kiadást tartalmazza, nem a(z) {release}"
        )
    return remove_stale_temp_files(out_dir)


def is_release(text: str) -> bool:
    """True for a release name such as `v1.2.1`."""
    return _RELEASE.fullmatch(text) is not None


def _validate(release: str, concurrency: int, limit: int | None) -> None:
    if not is_release(release):
        raise ValueError(f"release must look like v1.2.1, got {release!r}")
    if not 1 <= concurrency <= MAX_CONCURRENCY:
        raise ValueError(f"concurrency must be 1..{MAX_CONCURRENCY}, got {concurrency}")
    if limit is not None and limit < 1:
        raise ValueError(f"limit must be at least 1, got {limit}")


async def fetch_release(
    out_dir: Path,
    release: str = DEFAULT_RELEASE,
    concurrency: int = MAX_CONCURRENCY,
    limit: int | None = None,
    *,
    page_size: int = PAGE_SIZE,
    client: httpx.AsyncClient | None = None,
    sleep: Sleep = asyncio.sleep,
    on_progress: Callable[[Progress], None] | None = None,
) -> FetchReport:
    """Download `release` into `out_dir`; resumable, and safe to run again on the same folder.

    `limit` takes a seeded sample of that many occupations and skills (a smoke run). `client`
    and `sleep` exist so that tests can serve the API from memory and skip the back-off waits;
    a client passed in is left open. Raises `FetchError` when the run must stop; concepts that
    could not be fetched are in the report and the manifest instead.
    """
    _validate(release, concurrency, limit)
    job = _Job(out_dir, release, concurrency, limit, page_size, sleep, on_progress)
    if client is not None:
        return await _fetch(client, job)
    limits = httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)
    async with httpx.AsyncClient(timeout=TIMEOUT, limits=limits) as owned:
        return await _fetch(owned, job)


async def _fetch(http: httpx.AsyncClient, job: _Job) -> FetchReport:
    stale = _prepare(job.out_dir, job.release)
    started_at = datetime.now(UTC).isoformat(timespec="seconds")
    started = time.perf_counter()
    api = _Api(http, job.release, job.concurrency, job.sleep)
    totals: dict[Kind, int] = {}
    selected: dict[Kind, list[str]] = {}
    skipped: dict[Kind, int] = dict.fromkeys(KINDS, 0)
    tally = _Tally(0, job.on_progress, api)
    fatal: str | None = None
    try:
        for kind in KINDS:
            totals[kind], uris = await _enumerate_kind(api, job.out_dir, kind, job.page_size)
            selected[kind] = _sample(uris, job.limit)
        queue, skipped = _plan(job.out_dir, selected)
        tally = _Tally(queue.qsize(), job.on_progress, api)
        await _run_all(_worker(api, job.out_dir, queue, tally) for _ in range(job.concurrency))
    except FetchError as exc:
        fatal = str(exc)
        raise
    finally:
        seconds = time.perf_counter() - started
        run = _run_record(job, api, tally, selected, skipped, started_at, seconds, fatal)
        _write_manifest(job.out_dir, job.release, run, totals)
    return FetchReport(
        totals=totals,
        selected={kind: len(uris) for kind, uris in selected.items()},
        skipped=skipped,
        fetched=tally.fetched,
        failed=tally.failed,
        requests=api.stats.requests,
        errors=api.stats.errors,
        retries=api.stats.retries,
        stale_temp_files_removed=stale,
        seconds=seconds,
    )


def _run_record(
    job: _Job,
    api: _Api,
    tally: _Tally,
    selected: dict[Kind, list[str]],
    skipped: dict[Kind, int],
    started_at: str,
    seconds: float,
    fatal: str | None,
) -> dict[str, Any]:
    return {
        "started_at": started_at,
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "limit": job.limit,
        "seed": SAMPLE_SEED if job.limit is not None else None,
        "concurrency": job.concurrency,
        "selected": {kind: len(uris) for kind, uris in selected.items()},
        "skipped_existing": skipped,
        "fetched": tally.fetched,
        "failed": [{"kind": f.kind, "uri": f.uri, "error": f.error} for f in tally.failed],
        "requests": api.stats.requests,
        "errors": api.stats.errors,
        "retries": api.stats.retries,
        "status_counts": dict(api.stats.status),
        "bytes_body": api.stats.bytes_body,
        "seconds": round(seconds, 1),
        "fatal": fatal,
    }


# Offline check ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class _PageInfo:
    number: int
    total: int
    uris: list[str]


@dataclass(frozen=True)
class _ConceptInfo:
    labels_ok: bool
    skill_links: frozenset[str]


@dataclass
class _Scan:
    digests: dict[str, str] = field(default_factory=dict)
    invalid: list[str] = field(default_factory=list)
    pages: dict[Kind, list[_PageInfo]] = field(default_factory=lambda: {k: [] for k in KINDS})
    concepts: dict[Kind, dict[str, _ConceptInfo]] = field(
        default_factory=lambda: {k: {} for k in KINDS}
    )


def _page_info(body: bytes, number: int) -> _PageInfo | None:
    try:
        doc = json.loads(body)
    except ValueError:
        return None
    if not _page_shape_ok(doc, number):
        return None
    results = doc["_embedded"]["results"]
    if not all(isinstance(r, dict) and isinstance(r.get("uri"), str) for r in results):
        return None
    return _PageInfo(number, doc["total"], [r["uri"] for r in results])


def _skill_links(doc: dict[str, Any]) -> frozenset[str] | None:
    """The linked skill URIs of an occupation, or None if a link entry is malformed."""
    found: set[str] = set()
    links = doc.get("_links") or {}
    for name in _LINK_NAMES:
        entries = links.get(name) or []
        if not isinstance(entries, list) or not all(
            isinstance(e, dict) and isinstance(e.get("uri"), str) for e in entries
        ):
            return None
        found.update(e["uri"] for e in entries)
    return frozenset(found)


def _labels_ok(doc: dict[str, Any]) -> bool:
    labels = doc["preferredLabel"]
    return all(isinstance(labels.get(lang), str) and labels[lang].strip() for lang in LANGUAGES)


def _concept_info(out_dir: Path, path: Path, kind: Kind, body: bytes) -> _ConceptInfo | None:
    try:
        doc = json.loads(body)
        uri = doc.get("uri") if isinstance(doc, dict) else None
        if not isinstance(uri, str) or concept_path(out_dir, kind, uri) != path:
            return None
    except (ValueError, FetchError):
        return None
    if not concept_ok(doc, kind, uri):
        return None
    links = _skill_links(doc) if kind == "occupation" else frozenset()
    return None if links is None else _ConceptInfo(_labels_ok(doc), links)


def _scan_file(out_dir: Path, path: Path, scan: _Scan) -> None:
    name = _relative(out_dir, path)
    body = path.read_bytes()
    scan.digests[name] = hashlib.sha256(body).hexdigest()
    parts = path.relative_to(out_dir).parts
    if len(parts) == 3 and parts[0] == SEARCH_DIR and parts[1] in KINDS:
        if _PAGE_FILE.fullmatch(parts[2]):
            page = _page_info(body, int(parts[2][5:9]))
            if page is not None:
                scan.pages[parts[1]].append(page)
                return
    elif len(parts) == 2 and parts[0] in KINDS and _CONCEPT_FILE.fullmatch(parts[1]):
        kind = parts[0]
        info = _concept_info(out_dir, path, kind, body)
        if info is not None:
            scan.concepts[kind][json.loads(body)["uri"]] = info
            return
    scan.invalid.append(name)


def _enumerated(scan: _Scan, kind: Kind) -> set[str]:
    return {uri for page in scan.pages[kind] for uri in page.uris}


def _check_enumeration(scan: _Scan, kind: Kind) -> CheckResult:
    pages = sorted(scan.pages[kind], key=lambda p: p.number)
    totals = {p.total for p in pages}
    unique = _enumerated(scan, kind)
    ok = (
        bool(pages)
        and [p.number for p in pages] == list(range(len(pages)))
        and len(totals) == 1
        and len(unique) == next(iter(totals))
    )
    detail = f"{len(pages)} oldal, {len(unique)} egyedi URI, jelentett összeg {sorted(totals)}"
    return CheckResult(f"enumeration.{kind}", ok, detail)


def _check_concepts(scan: _Scan, kind: Kind) -> CheckResult:
    have, listed = set(scan.concepts[kind]), _enumerated(scan, kind)
    missing, extra = listed - have, have - listed
    detail = f"{len(have)} fájl, hiányzik {len(missing)}, nincs a felsorolásban {len(extra)}"
    return CheckResult(f"concepts.{kind}", not missing and not extra, detail)


def _check_labels(scan: _Scan, kind: Kind) -> CheckResult:
    lacking = sorted(u for u, c in scan.concepts[kind].items() if not c.labels_ok)
    detail = f"{len(lacking)} fogalomnak nincs magyar vagy angol elsődleges címkéje: {lacking[:3]}"
    return CheckResult(f"labels.{kind}", not lacking, detail)


def _check_links(scan: _Scan) -> list[CheckResult]:
    linked = {s for c in scan.concepts["occupation"].values() for s in c.skill_links}
    unknown = linked - _enumerated(scan, "skill")
    unfetched = linked - set(scan.concepts["skill"])
    return [
        CheckResult(
            "links.exist_in_release",
            not unknown,
            f"{len(linked)} kapcsolt készség, ebből {len(unknown)} nincs a kiadásban",
        ),
        CheckResult(
            "links.have_files",
            not unfetched,
            f"{len(unfetched)} kapcsolt készségnek nincs nyers fájlja",
        ),
    ]


def _check_manifest(out_dir: Path, scan: _Scan, release: str) -> CheckResult:
    manifest = read_json(out_dir / MANIFEST_NAME)
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), dict):
        return CheckResult(
            "manifest.sha256", False, f"a {MANIFEST_NAME} hiányzik vagy olvashatatlan"
        )
    listed: dict[str, Any] = manifest["files"]
    changed = sorted(n for n, digest in scan.digests.items() if n in listed and listed[n] != digest)
    unlisted = sorted(set(scan.digests) - set(listed))
    missing = sorted(set(listed) - set(scan.digests))
    ok = manifest.get("release") == release and not (changed or unlisted or missing)
    detail = (
        f"kiadás {manifest.get('release')}, {len(scan.digests)} fájl, {len(changed)} eltérő hash "
        f"{changed[:3]}, {len(unlisted)} nem szereplő {unlisted[:3]}, {len(missing)} hiányzó "
        f"{missing[:3]}"
    )
    return CheckResult("manifest.sha256", ok, detail)


def run_checks(out_dir: Path, release: str = DEFAULT_RELEASE) -> list[CheckResult]:
    """Check a raw folder without network and without writing anything."""
    scan = _Scan()
    for path in raw_files(out_dir):
        _scan_file(out_dir, path, scan)
    results = [_check_enumeration(scan, kind) for kind in KINDS]
    results.append(
        CheckResult(
            "files.valid", not scan.invalid, f"{len(scan.invalid)} érvénytelen: {scan.invalid[:5]}"
        )
    )
    results += [_check_concepts(scan, kind) for kind in KINDS]
    results += [_check_labels(scan, kind) for kind in KINDS]
    results += _check_links(scan)
    results.append(_check_manifest(out_dir, scan, release))
    return results


def check(out_dir: Path, release: str = DEFAULT_RELEASE) -> bool:
    """True only if every check passes."""
    return all(result.ok for result in run_checks(out_dir, release))
