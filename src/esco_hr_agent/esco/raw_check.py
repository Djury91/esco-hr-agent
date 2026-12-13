"""Check a downloaded raw ESCO folder offline: enumeration, files, labels, links, hashes.

The check (T-08, DESIGN 10.2) reads the folder written by `esco.fetch` and writes nothing. The
snapshot build runs it before it normalises anything, so a damaged download never becomes data.
"""

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from esco_hr_agent.esco import fetch
from esco_hr_agent.esco.models import Kind

KINDS = fetch.KINDS
_CONCEPT_FILE = re.compile(rf"^{fetch.UUID_PATTERN}\.json$")
_PAGE_FILE = re.compile(r"^page-\d{4}\.json$")
_LINK_NAMES = ("hasEssentialSkill", "hasOptionalSkill")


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
    if not fetch.page_shape_ok(doc, number):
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
    return all(
        isinstance(labels.get(lang), str) and labels[lang].strip() for lang in fetch.LANGUAGES
    )


def _concept_info(out_dir: Path, path: Path, kind: Kind, body: bytes) -> _ConceptInfo | None:
    try:
        doc = json.loads(body)
        uri = doc.get("uri") if isinstance(doc, dict) else None
        if not isinstance(uri, str) or fetch.concept_path(out_dir, kind, uri) != path:
            return None
    except (ValueError, fetch.FetchError):
        return None
    if not fetch.concept_ok(doc, kind, uri):
        return None
    links = _skill_links(doc) if kind == "occupation" else frozenset()
    return None if links is None else _ConceptInfo(_labels_ok(doc), links)


def _scan_file(out_dir: Path, path: Path, scan: _Scan) -> None:
    name = fetch.relative_name(out_dir, path)
    body = path.read_bytes()
    scan.digests[name] = hashlib.sha256(body).hexdigest()
    parts = path.relative_to(out_dir).parts
    if len(parts) == 3 and parts[0] == fetch.SEARCH_DIR and parts[1] in KINDS:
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
    manifest = fetch.read_json(out_dir / fetch.MANIFEST_NAME)
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), dict):
        return CheckResult(
            "manifest.sha256", False, f"a {fetch.MANIFEST_NAME} hiányzik vagy olvashatatlan"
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


def run_checks(out_dir: Path, release: str = fetch.DEFAULT_RELEASE) -> list[CheckResult]:
    """Check a raw folder without network and without writing anything."""
    scan = _Scan()
    for path in fetch.raw_files(out_dir):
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


def check(out_dir: Path, release: str = fetch.DEFAULT_RELEASE) -> bool:
    """True only if every check passes."""
    return all(result.ok for result in run_checks(out_dir, release))
