# Spike E0: full ESCO v1.2.1 fetch (raw catalogue) and snapshot size

**Question.** How do we download the whole pinned ESCO release reliably (resumable, polite,
verifiable), how long does it take, how much disk does it need, and will the processed `hu`+`en`
snapshot fit the 20 MB limit of STATUS Q7?

**Scripts.** `fetch.py` (fetch + `--check`), `snapshot_size.py` (snapshot size estimate or
measurement). No project dependencies: `uv run --no-project --with httpx ...`.

**Smoke run:** 2026-12-11 19:53–19:56 CET, reference laptop (i7-1165G7, 4 cores / 8 threads,
16 GB RAM, Windows 11, no Docker, home connection), public API `https://ec.europa.eu/esco/api`,
API version 1.1.3, `selectedVersion=v1.2.1`, 6 parallel requests. The fetch is network-bound;
the connection matters more than the CPU.

## 1. Method: option A (search enumeration + one resource request per concept)

| | A. `/search` + `/resource/{kind}` per concept | B. Scheme bulk (`isInScheme`, `limit=100`) |
|---|---|---|
| Requests | 35 + 16 978 | ≈ 37 + ≈ 140 |
| Measured cost | S1: p50 0.80 s, 0 errors in 300; **this spike: 6.3–7.3 concepts/s, 0 errors in 317 requests** → 39–45 min | S1: 30.5 s and 4.2 MB per 100-occupation page; `limit=500` did not finish in 120 s |
| Best-case full time at 6 parallel | ≈ 42 min (measured rate) | ≈ 15 min (≈ 177 pages × 30.5 s / 6), not measured end to end |
| Resume granularity | one concept | 100 concepts (a retry re-downloads a 30 s page) |
| Completeness proof | unique URIs = reported total, then one file per URI | item-offset paging over a scheme that mixes 619 ISCO groups with occupations, with no documented stable sort: a shift between page requests silently drops or duplicates items |
| Payload verified to carry the skill links | yes (this spike) | no |

**Decision: A.** It is the ADR-003 decision and the evidence still supports it. B could save
roughly 25 minutes on a fetch that runs **once** (everything downstream starts from the
snapshot), but each page is a 30-second request close to timeout territory, its completeness
can only be detected, not guaranteed, and its payload was never verified. A is slower and
boring, and every step of it is checkable.

## 2. Smoke-run results

Four runs into `out/smoke/` (git-ignored), with a seeded sample whose smaller sizes are
prefixes of larger ones (`--limit 20`, then `60`, `100`, `150`), which also tests resuming.

| Run | New concepts | Requests | Errors | Seconds | Concepts/s |
|---|---:|---:|---:|---:|---:|
| `--limit 20` (incl. 35 enumeration pages, 11.8 s) | 40 | 75 | 0 | 6.3 | 6.35 |
| `--limit 60` (resume: 40 skipped, pages from disk) | 80 | 80 | 0 | 12.6 | 6.35 |
| `--limit 100` | 80 | 80 | 0 | 11.4 | 7.0 |
| `--limit 150` hard-killed after 18, then restarted | 82 | 82 | 0 | 11.2 | 7.33 |

- **Throughput:** 6.3–7.3 concepts/s (= requests/s, one request per concept) at 6 parallel;
  aggregate 282 concepts in 41.5 s = 6.8/s.
- **Raw size per concept** (verbatim JSON, all 28 languages): occupation **46.5 kB**, skill
  **15.7 kB** (mean of 150 each). On the wire (gzip) ≈ 8.5 kB per concept (wire/body ratio 0.29).
- **Search pages:** 35 pages, **37 MB** on disk (each result carries all 28 languages even with
  `full=false`), 11 s.
- **Resume:** the second run read the 35 pages from disk (enumeration 1.6 s, 0 requests) and
  fetched only the 80 missing concepts. After `Stop-Process -Force` on the Python process (no
  clean-up code ran) no partial file was left, and the restart fetched exactly the rest.

**Extrapolation to the full release** (3 039 + 13 939 = 16 978 concepts):

| | Estimate | Basis |
|---|---|---|
| Duration | **≈ 42 min** (39–45), plan for 60 min with retries | 6.3–7.3 concepts/s measured; S1 gave 41 min |
| Requests | ≈ 17 013 (35 + 16 978) plus retries | |
| Download (wire) | ≈ 160 MB | 8.5 kB × 16 978 + 11 MB pages |
| Raw on disk | **≈ 0.40 GB** (360 MB resources + 37 MB pages + ≈ 2 MB manifest), ≈ 0.45 GB with NTFS slack; 16 978 + 35 files | per-kind mean × population |

## 3. Processed snapshot size (STATUS Q7)

`snapshot_size.py` on the 150 + 150 sample (fields listed in its docstring: URI, status, hu/en
preferred / alternative / hidden labels, hu/en description, broader URIs; occupations also ESCO
code, ISCO group, essential and optional skill URIs with essential winning; skills also type and
reuse level). Deterministic JSONL, gzip level 9 with `mtime=0` (reproducible checksum).

| | Sample (300 records) | Full release, extrapolated (95 % bootstrap interval) |
|---|---:|---:|
| Mean record, occupation / skill | 4 690 B / 1 051 B | – |
| JSONL | 0.86 MB | **28.9 MB** [27.9–29.9] |
| JSONL.gz (ratio 0.305) | 0.26 MB | **8.8 MB** [8.5–9.1] |

So the gzip snapshot is expected at **≈ 9 MB, under the 20 MB limit**: per Q7 it goes into the
repo. The uncompressed JSONL (≈ 29 MB) must not be committed. The essential/optional skill URIs
dominate the occupation records (≈ 43 full URIs each). The real number comes from running the
same script on the full fetch.

Caveat: if ADR-008 ends up shipping pre-computed vectors with the snapshot, they do **not** fit
the 20 MB rule (16 978 × 384 × 4 B ≈ 26 MB for e5-small in fp32, before compression); vectors
would go to a release asset.

## 4. Traps (S1's, plus new ones found here)

From S1, all handled in `fetch.py`: `/search` `offset` is a page index (the script builds page
requests itself and asserts unique URIs = total); the unversioned default is an older release
(`selectedVersion` on every request; a 500 "Invalid ESCO version" stops the run instead of being
retried); bulk totals include ISCO groups (option B not used); responses carry 28 languages
(raw kept verbatim, the snapshot keeps `hu` and `en` only).

New:

1. **The API's own links drop the pin.** `_links.self` / `_links.next` of a `/search` response
   carry no `selectedVersion` (`.../search?type=occupation&limit=3&offset=6&full=false&viewObsolete=false&language=hu`).
   Following `next` would silently switch to the older default release. Never follow API links;
   build every request with the pin.
2. **No hidden labels through the API.** `hiddenLabel` appeared in 0 of 300 resources. The
   snapshot keeps the field (empty); the full `--check` lists every key seen, which settles it.
   Hidden labels would need the official dataset download (option C, manual).
3. **Killing `uv run` does not stop the fetch on Windows.** `timeout -s KILL` on `uv` left the
   child `python.exe` running to the end. Stop a run with Ctrl+C in its console, or stop the
   `python.exe` whose command line contains `esco-fetch/fetch.py`.
4. **A hard kill leaves the manifest one run behind** (it is written when a run ends). The next
   run rewrites it from the files on disk; until then `--check` reports hash mismatches (seen
   here: 18). The request and error counts of a hard-killed run are lost, so `requests_total`
   is a lower bound after a hard kill.
5. In the sample, no occupation lists a skill as both essential and optional (0 in 150; the
   v1.2.0 extraction had such duplicates). `--check` counts them on the full set; the snapshot
   rule (essential wins) stays either way.

## 5. `--check` (offline, exit code 0 only when everything passes)

Checks: enumeration (unique URIs = reported total = 3 039 / 13 939), every raw file parses and
describes the concept its name says, counts per kind, `hu`+`en` preferred label on every
concept, every linked skill URI exists in the enumerated release, every linked skill has a raw
file, every occupation has an ISCO-based code, broader occupation / skill URIs are in the
release, the manifest's SHA-256s match the files. It also prints coverage info (descriptions,
alternative and hidden labels per language, skill types, reuse levels, keys and links seen) and
writes `check.json`.

On the 150 + 150 smoke subset: all PASS except `count.occupation`, `count.skill` and
`integrity.occupation_skills_fetched` (3 599 linked skills not fetched), which a subset fails
by construction. Coverage matched S1: `hu` alternative labels on 85.3 % of occupations and
13.3 % of skills; `hu` and `en` descriptions 100 %; skill types 117 skill / 33 knowledge.

## 6. Full fetch (run by the orchestrator)

```bash
export PATH="/c/Users/demet/AppData/Local/Microsoft/WinGet/Links:$PATH" PYTHONIOENCODING=utf-8
uv run --no-project --with httpx python spikes/esco-fetch/fetch.py          # → data/raw/esco/v1.2.1/
uv run --no-project --with httpx python spikes/esco-fetch/fetch.py --check  # must exit 0
uv run --no-project python spikes/esco-fetch/snapshot_size.py \
    --raw data/raw/esco/v1.2.1 --out spikes/esco-fetch/out/snapshot          # real Q7 number
```

If the fetch exits with failed concepts (exit code 1, listed under `runs[-1].failed` in the
manifest), run the same command again: it fetches only what is missing.

## 7. Full-fetch result (2026-12-11, run by the orchestrator)

Reference laptop (i7-1165G7, 16 GB, Windows 11, no Docker, home connection), concurrency 6,
API 1.1.3, `selectedVersion=v1.2.1`. The M1 targeted fetch (concurrency 2) ran in parallel for
the first ~25 minutes, which explains the slower first half (≈ 4.5 concepts/s → ≈ 10/s after).

| | Result |
|---|---|
| Enumeration | 35 search pages, 13.4 s |
| Resources | 16 978 concepts in 1 696.7 s (**28.3 min**), 10.0 concepts/s overall |
| Requests / errors / failed | 17 013 / **0** / **0** |
| Raw on disk | 425 MB (`du -sh`), 17 013 files |
| `--check` | **all 12 checks PASS, exit 0** (3 039 occupations, 13 939 skills, 0 hash mismatches, every linked skill present) |
| `hu` alt-label share (full release) | occupations 87.0 %, skills 14.2 % (S1 sample: 88.0 % / 14.7 %) |
| `hiddenLabel` (full release) | **0 %** in both `hu` and `en` (STATUS Q17 confirmed) |
| Essential and optional at the same time | 0 occupation–skill pairs |

**Processed snapshot, measured on the full release** (not extrapolated):

| | Bytes | MB |
|---|---:|---:|
| JSONL | 28 136 622 | 28.1 |
| JSONL.gz (ratio 0.288, level 9, `mtime=0`) | 8 114 411 | **8.1** |

`gzip_sha256 = 346f8d6f579dd32175d2a1d8212e565072a7a703808b5aff6e6685f0d44dc2f7`, identical on two
consecutive runs (reproducible). Under the 20 MB limit: per Q7 the gzip snapshot goes into the
repo. It is committed by the F3 ingestion card in its final schema, not from this spike, so the
committed file and the ingestion code cannot drift apart.
