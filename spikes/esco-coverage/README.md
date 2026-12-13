# Spike S1: ESCO release, Hungarian coverage, bulk access, licence

**Question.** Which ESCO release do we pin, how complete are the Hungarian (`hu`) texts, how do
we get the data without a fragile crawl, and what do the reuse terms require?

**Run:** 2026-12-11 15:47–15:49 CET, from the reference laptop (i7-1165G7, Windows 11, home
connection) against the public API `https://ec.europa.eu/esco/api` (API version 1.1.3).
`uv run --no-project --with httpx python spikes/esco-coverage/coverage.py`.
Raw per-item results: [`results.json`](results.json). Seed `20261211`, 6 parallel requests,
337 requests, **0 errors**.

## 1. Release to pin: `v1.2.1`

- The API release notes (v1.1.3, 2025-08-28) say the API serves the "third iteration of 1.2.1".
- The ESCO download page says "Current version: ESCO v1.2.1 (Last update 10/12/2025)".
  v1.2.1 is a minor release (translation and quality fixes, duplicate preferred/alternative
  labels removed in all 28 languages); the concept count is unchanged from v1.2.0.
- `selectedVersion=v1.2.1` and `v1.2.0` are accepted; `v1.2.2` and `v1.3.0` return HTTP 500
  "Invalid ESCO version". No newer release exists today.
- **Pinning is not optional, even for search.** The same search without `selectedVersion`
  reports **2 942 occupations / 13 485 skills**; with `v1.2.1` it reports **3 039 / 13 939**.
  The unversioned default is an older release.

**Decision input:** pin `ESCO_RELEASE=v1.2.1` and pass it on every request.

## 2. Population (whole release, via search, `full=false`)

| | Occupations | Skills |
|---|---:|---:|
| Total (`v1.2.1`) | 3 039 | 13 939 |
| Enumerated unique URIs | 3 039 | 13 939 |
| `hu` preferred label present | **3 039 (100 %)** | **13 939 (100 %)** |
| `hu` label identical to `en` label (case-insensitive) | 8 | 143 |
| Skill type | – | skill 10 715, knowledge 3 219, none 5 |

Enumeration took 35 requests (500 items per page) and 12 s.

## 3. Sample (150 + 150 random concepts, full resource each)

Shares with a 95 % Wilson interval.

| Field | Occupations (n = 150) | Skills (n = 150) |
|---|---|---|
| `hu` preferred label | 100 % [97.5–100] | 100 % [97.5–100] |
| `hu` ≥ 1 alternative label | **88.0 %** [81.8–92.3] | **14.7 %** [9.9–21.2] |
| `en` ≥ 1 alternative label | 100 % [97.5–100] | 100 % [97.5–100] |
| Mean alternative labels, `hu` / `en` | 3.96 / 9.66 | **0.31 / 6.07** |
| `hu` description present | 100 % [97.5–100] | 100 % [97.5–100] |
| `hu` description length, median chars | 310 | 140.5 |
| Essential / optional skill links, mean | 22.9 / 19.8 (min 5, max 63 / 0–108) | – |

All sampled concepts have status `released`.

**What this means for the design**

1. Hungarian labels and descriptions are complete: `hu` can be the primary corpus with no
   fallback for these fields.
2. **Hungarian synonyms for skills are sparse** (one in seven skills has any). A Hungarian-only
   lexical index would miss most paraphrases in CVs, while English has six synonyms per skill on
   average. Hungarian CVs also often use English terms. So each skill document indexes the
   `hu` labels **and** the `en` labels (marked `lang=en`), lexical search runs on both, and the
   dense model must be multilingual. This is the main input to ADR-004 and spike E1.
3. An occupation has ~43 linked skills on average. Restricting CV-skill normalisation to the
   target occupation's skills first is both cheaper and more precise than a global search.
4. The 143 skills whose `hu` label equals the `en` label are probably tool and technology names
   (not inspected one by one): harmless for retrieval, but the coverage report should list them.

## 4. Bulk access options

| Option | Requests | Measured / stated cost | Reproducible without a human? |
|---|---:|---|---|
| A. Search enumeration + one `/resource/{kind}?uri=` per concept | 35 + 16 978 | p50 0.80 s, p95 1.75 s per request; **≈ 41 min at 6 parallel** (extrapolated from 300 requests) | yes |
| B. Bulk by concept scheme (`/resource/occupation?isInScheme=…&limit=100`) | ≈ 37 + 140 | **30.5 s and 4.2 MB for 100 occupations**; `limit=500` did not finish in 120 s | yes, but see traps |
| C. Official dataset download (CSV per language, or RDF/TTL/JSON-LD all languages) | – | fast to parse; the download link is **sent by e-mail** after a form | **no** (manual step) |
| D. ESCO Local API (downloadable ZIP of the API) | – | not tried; adds a heavy service | yes, but out of proportion |

Traps found while testing (each one silently produces a wrong catalogue):

- In `/search`, **`offset` is a page index, not an item offset** (the API's own `next` link for
  `limit=2&offset=0` is `offset=1`). Item offsets return empty pages without an error. The first
  run of this spike fell into it; the script now asserts `unique URIs == total`.
- In the bulk endpoint (option B) the `next` link uses an *item* offset (`offset=100&limit=100`),
  the opposite convention, and `total` is **3 658**, not 3 039: 3 658 − 3 039 = **619**, exactly
  the number of ISCO-08 group concepts in the occupation scheme. Filter on
  `className == "Occupation"`.
- Responses carry all 28 languages (~42 kB per occupation). Keep only `hu`, `en` and metadata
  in the processed snapshot.

**Decision input (ADR-003):** ingestion uses option A (simple, verifiable, pinned), run once to
build a processed `hu`+`en` snapshot; the application and the reviewer start from the snapshot,
not from a 40-minute crawl. Option C is documented as a manual alternative, not implemented.

## 5. Terms of use (ESCO FAQ, checked 2026-12-11)

- Reuse rests on Commission Decision 2011/833/EU: ESCO "can be downloaded, used, reproduced and
  reused for any purpose" by any party, free of charge.
- Suggested attribution for a service: "This service uses the ESCO classification of the
  European Commission." (with a link to the ESCO portal); for a publication: "This publication
  uses the ESCO classification of the European Commission."
- "Any modified or adapted version of ESCO must be clearly indicated as such." Our snapshot is a
  filtered (`hu`+`en`) and restructured subset, so the README and the UI footer must say so.
- No rate limit is published. We stay at ≤ 6 parallel requests with retries and back-off.

Sources: ESCO download page (`esco.ec.europa.eu/en/use-esco/download`), ESCO FAQ
(`esco.ec.europa.eu/en/about-esco/faq`), API release notes
(`ec.europa.eu/esco/api/doc/release_notes.html`).
