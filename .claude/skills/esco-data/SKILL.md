---
name: esco-data
description: Facts and traps of the ESCO classification (occupations, skills, relations, languages) and the rules for downloading, parsing, chunking and citing it in this repo. Use whenever code or a design touches ESCO data, ingestion or retrieval over it.
---

# ESCO data

ESCO (European Skills, Competences, Qualifications and Occupations) is the EU's public,
multilingual classification. We use the **Hungarian (`hu`)** texts as the primary corpus, with
English as a marked fallback.

## The pinned release: v1.2.1 (full fetch of 2026-12-11, `spikes/esco-fetch/README.md`)

- **3 039 occupations, 13 939 skills**; every concept has a `hu` and an `en` preferred label and
  description. Hungarian alternative labels: 87% of the occupations, 14% of the skills.
- 17 013 requests, 0 errors, 28 minutes at 6 parallel requests; 425 MB raw.
- 223 Hungarian skill names contain a non-breaking hyphen (U+2011). Compare labels only through
  `normalise_label`, which folds hyphens and drops invisible characters. 11 Hungarian descriptions
  hold real line breaks, 3 English ones a literal `&gt;`.
- `hiddenLabel` is always empty; no skill is essential and optional for the same occupation.
- The `/search` `offset` is a **page index**. The API's own `_links` drop the version pin: never
  follow them, build every request with `selectedVersion=v1.2.1`.

## Measured facts (from an earlier extraction of release v1.2.0)

- The REST API (`https://ec.europa.eu/esco/api`) needs **no login and no key**; 8 parallel
  requests ran with 0 errors.
- One `/resource/occupation?uri=…` request returns **all release languages at once**
  (`preferredLabel`, `alternativeLabel`, `description` as language-keyed maps), plus
  `hasEssentialSkill` / `hasOptionalSkill` links and the ISCO code. No separate relation CSV
  and no per-language requests are needed.
- v1.2.0 full extraction: **3 039 occupations, 13 492 skills, 128 987 occupation–skill
  relations** (after de-duplication), 17 151 requests in about 20 minutes.

## Traps (each one silently produces an incomplete catalogue)

1. **Pin the release.** Always pass `selectedVersion=v1.2.1`. Without it, two runs
   can return two different corpora.
2. **The ISCO tree is not the full list.** Walking `taxonomy` → `narrowerConcept` →
   `narrowerOccupation` reached only ~58% of occupations in an earlier measurement. Also follow
   each occupation's **own** `narrowerOccupation` links recursively.
3. **Duplicate relations.** ESCO can list the same skill as essential **and** optional for one
   occupation. De-duplicate, and decide explicitly which wins (essential).
4. **Locale variants.** A native `en-us` key exists but carried almost no synonyms; `en` has
   them. Never let a sparse variant overwrite a rich one.
5. **Language coverage is not guaranteed per field.** Measure how many `hu` labels,
   alternative labels and descriptions exist before relying on them; fall back to `en` with a
   `lang` marker in the metadata, never silently.

## Rules in this repo

- Raw downloads go to `data/raw/esco/<release>/` (git-ignored) with a manifest: release,
  date, request count, SHA-256 per file. Ingestion is idempotent (content hash per record).
- Every chunk carries metadata: `uri`, `kind` (occupation / skill), `preferred_label`, `lang`,
  `isco_code` (occupations), `release`.
- **Citations are ESCO URIs.** Code validates that every URI in an answer exists in the
  ingested catalogue; an unknown URI is dropped and logged, never shown.
- Chunking: one occupation = one document (label, alternative labels, description), skills
  likewise; relations are structured data in the catalogue, not text to retrieve.
- Licence: ESCO is published by the European Commission and may be reused with attribution.
  Verify the exact current terms when writing the README and cite them there.
