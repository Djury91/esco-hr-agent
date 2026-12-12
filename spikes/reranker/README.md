# Spike R1: reranker, fusion weights and grade thresholds (CPU, ONNX, no Docker)

**Question.** (a) Which RRF list weights (BM25-hu, BM25-en, dense) should the RAG subgraph use
(STATUS Q25)? (b) Does a cross-encoder reranker pay for itself on CPU (ADR-009)? (c) Where should
the grade step's `tau_high`, `margin` and `tau_low` lie (ADR-006)? (d) With fitted weights, does
bge-m3 beat e5-small by a clear margin (STATUS Q29, rule Q27)?

**Status: final (2026-12-12),** except the bge-reranker-v2-m3 *quality* run (≈ 1–2 h; not needed
for the decision because it fails the latency limit by 6–10×; §4, §8).

**Verdict in one paragraph.** Fusion: the fitted weights are dense-heavy, k = 20 (occupation
`hu 0.1 / en 0.1 / dense 1`, skill `0.5 / 0.5 / 1`); they beat the 1:1 hybrid clearly (held-out
hit@5 +13.9 points on occupations, +7.0 on skills) but are only level with dense-only, and they
**lose 3.9 hit@1 points to dense-only on occupations** (CI excludes 0). Reranker: **off for
both kinds** under the ADR-009 rule. mMiniLM qint8 with compact documents is fast enough for
occupations (0.75 s p50 per 30 pairs) but gains nothing (held-out hit@1 −1.1 [−7.8, +6.1]);
bge-reranker-v2-m3 costs 9–15 s per occupation query. Thresholds: **no scorer reaches a
verifiable 90 % precision band** on held-out queries; the dense cosine gives a usable
`insufficient` cut-off, and no score-based `confident` band for occupations is supported. Q29:
the Q27 bar (hit@5 gain CI entirely above +3 on Q-occ or Q-skill) is **not cleared** by bge-m3
with fitted weights; on the new realistic sets (job ads, CV phrases) it is clearly better.

**Hardware profile of every number below:** reference laptop, Intel i7-1165G7 (4 cores /
8 threads, AVX-512 with VNNI), 16 GB RAM (15.7 GiB visible), Windows 11 Pro 10.0.26300, **no
Docker, no Ollama running**, AC power, Windows "Balanced" plan, Python 3.12.4, `onnxruntime`
1.32.0 (`CPUExecutionProvider`, `ORT_ENABLE_ALL`, `inter_op` = 1), `intra_op_num_threads` = 4
for every latency (8 for offline quality scoring). **Baselines:** `bm25_hu` (E1's) and the 1:1:1
RRF hybrid (k = 60) of the current DESIGN.

**Pinned versions** (`uv run --no-project --python 3.12 --with …`): `onnxruntime==1.32.0`,
`tokenizers==0.23.3`, `numpy==2.5.5`, `bm25s==0.3.17`, `PyStemmer==3.2.1`,
`huggingface_hub==2.7.0`, `psutil==7.2.2`. ESCO v1.2.1 (E1 snapshot). Embedder
`intfloat/multilingual-e5-small` @ `614241f6…` fp32 (`labels_desc`), and `BAAI/bge-m3` @
`5617a9f6…` for Q29 (both pinned in E1's README).

| Key | Repo @ revision | File | Bytes | SHA-256 | Licence |
|---|---|---|---:|---|---|
| `mminilm-fp32` | `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` @ `1427fd652930e4ba29e8149678df786c240d8825` | `onnx/model.onnx` | 470 883 696 | `3e9a03ed1e966f7c5288dd4230e3d6a9bf5e3a170a06f1f4241c5bca12c6487c` | Apache-2.0 |
| `mminilm-qint8` | same | `onnx/model_qint8_avx512_vnni.onnx` | 118 620 017 | `1825907d6c1a9001ff78124780bbde20a614a8c3df3b63409cf3c72c6fe5c8b4` | Apache-2.0 |
| (tokenizer) | same | `tokenizer.json` | 17 082 660 | `62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626` | |
| `bge-reranker-fp32` | `onnx-community/bge-reranker-v2-m3-ONNX` @ `6f5ff65298512715a1e669753bc754d2bc8f367b` | `onnx/model.onnx` + `onnx/model.onnx_data` | 656 891 + 2 271 088 656 | `faae32b124a9d54afb7e89b5e9896e03c18a9552d56d1d6b273a709a83012486`, `f009aa6c6cf21986fd7e0021fa66b20ccce27abc6900a57c7109c8496811bcbe` | Apache-2.0 (base `BAAI/bge-reranker-v2-m3` @ `953dc6f6…`; the conversion repo states no licence of its own) |
| `bge-reranker-int8` | same | `onnx/model_quantized.onnx` | 570 727 094 | `912fc1215c2dbff6499700534bd8d31253af01573861abbfc43afd1fab6cce5d` | same |
| (tokenizer) | same | `tokenizer.json` | 17 082 900 | `8bf8afbfd11306bd872018c53bfdf2e160a56f8edbcf49933324404791c148d3` | |

`download_models.py` fetches exactly these revisions, verifies every SHA-256 and writes
`data/models/r1-models.json` (all `ok`).

## 1. Method

### 1.1 Benchmarks and split (STATUS Q19, Q30)

| Set | n | dev | held-out | Query style | Source |
|---|---:|---:|---:|---|---|
| `q_occ` | 300 | 150 | 150 | one `hu` alternative label of an occupation (synonym title) | E1, read in place |
| `q_occ_ad` | 60 | 30 | 30 | 2–3 sentence Hungarian job-ad snippet; some name the role with a Hungarian synonym, some only describe it | **new (Q30)** |
| `q_skill_alt` | 100 | 50 | 50 | one `hu` alternative label of a skill | E1, read in place |
| `q_skill_cv` | 50 | 25 | 25 | hand-written CV-style phrase | E1, read in place |
| `q_skill_cv2` | 50 | 25 | 25 | 50 more CV-style phrases (IT, office, finance, logistics, hospitality, care, trades, teaching, marketing; 12 with English tool names such as Linux, Java, Selenium, PostgreSQL, Figma, Salesforce) | **new (Q30)** |

Groups in the tables: **Q-occ** = `q_occ`, **Q-skill** = `q_skill_alt` + `q_skill_cv` (E1's two
benchmarks), `occ_all` = `q_occ` + `q_occ_ad`, `skill_all` = all three skill sets.

- **Split:** per set, `random.Random(20261213 + set index)` shuffles the ids; the first half is
  `dev`, the rest `heldout` (`benchmarks/split.json`, with the SHA-256 of every set file so a
  later edit is detected). **Every fitted value (fusion weights, thresholds) uses dev only; every
  reported number is on held-out** unless a row says otherwise.
- **Index:** E1's `bench` variant for every set (no `hu` alternative labels, E1's leakage rule),
  so E1's cached document vectors are reused and the synonym sets stay leak-free.
- **Q30 checks** (`build_bench.py`, exit 0): all 175 gold URIs exist in v1.2.1 and are of the
  right kind; no query equals any `hu`/`en` preferred or alternative label of its kind; word
  Jaccard against the 324 M1 CV sentences ≤ 0.23 (limit 0.5) and no substring match; no
  near-duplicate inside a set or against E1's `q_skill_cv` (max Jaccard 0.29). 28 of 60 ads and
  30 of 50 phrases list more than one acceptable URI where ESCO has near-duplicates (e.g. *hotel
  receptionist* / *receptionist*); a hit is any of them. ESCO has no Linux concept: that phrase's
  gold is *use scripting programming* and *operating systems*.
- **Separation:** both Q30 files say in their header that they are R1 fitting material only and
  must never enter the F4 eval set. One author wrote and labelled them (no second labeller).

### 1.2 Retrieval lists and fusion fit (STATUS Q25)

The three lists are E1's, unchanged: `bm25_hu` (Hungarian labels + description, Snowball
`hungarian`), `bm25_en` (English labels, Snowball `english`), dense (exact cosine over E1's cached
`labels_desc` vectors; queries embedded one at a time by `embed_queries.py`; identical to E1's
cached query vectors, max absolute difference 0.0), each cut at the top-100. Fusion is weighted
RRF: score(d) = Σ_j w_j / (k + rank_j(d)).

**Grid and objective (fixed before fitting):** k ∈ {60, 20}; dense weight 1 with BM25-hu and
BM25-en weights in {0, 0.1, 0.25, 0.5, 0.75, 1, 1.5} each (dense-only and 1:1 are grid points),
plus BM25-only points (dense 0; hu 1; en 0, 0.5 or 1): 104 points. Per kind and per embedder, on
dev: maximise the **macro average over the kind's sets** of hit@5 (each set weighs the same),
ties by macro MRR@10, then k = 60, then the smaller total BM25 weight. hit@5 was chosen because
the subgraph shows the top candidates when the grade is `ambiguous`. A single weight set shared
by both kinds was fitted as well.

### 1.3 Reranker protocol (ADR-009)

- **Candidates:** the fitted e5-small fusion's top-30 (occupation) or top-10 (skill)
  (`data/index/r1/candidates.json`). Reranked list = candidates by reranker score (ties by fused
  rank), then the rest of the fused list. Gains are paired differences against the fused order.
- **Pairs:** (raw query, document). `full` = E1's dense `labels_desc` document (Hungarian label
  and description, English preferred and all English alternative labels); `compact` = "hu label
  (en label)" + Hungarian description. Truncation 512 tokens, `longest_first`.
- **Latency:** `rerank.py latency`: 20 held-out queries per group (job ads, synonym titles, CV
  phrases, skill synonyms; seeded sample; 5 for bge-reranker), 5 warm-ups, wall time of
  tokenisation + ONNX for all pairs of one query at 4 threads; p50 / p95; RSS after load and the
  process peak working set. Batching: `b0` = all pairs in one padded batch; `b8` = pairs sorted
  by length, batches of 8 (less padding).
- **Rule (spikes/README.md, as written):** on for occupations if hit@1 gains ≥ 5 points at
  ≤ 1.5 s per query; on for skills only if the per-mention cost is ≤ 0.1 s. Applied with the
  held-out paired hit@1 gain over `occ_all` and the p50 latency of job-ad queries (occupation)
  and CV phrases (skill); the cautious reading (STATUS Q14) also needs the CI lower bound ≥ 5 and
  p95 ≤ 1.5 s.
- **ONNX correctness without torch:** mMiniLM ranks a relevant Hungarian pair above an
  irrelevant one (fp32 6.11 vs −6.33; qint8 5.71 vs −6.62). bge-reranker-v2-m3 fp32 reproduces
  the model card's fp16 example scores (−5.650 / −8.184 / 5.265 vs −5.652 / −8.188 / 5.262); the
  int8 file deviates by up to 0.70 logits (−6.130 / −7.488 / 5.410) but keeps the order.

### 1.4 Grade thresholds (ADR-006)

The grade step sees the final order's top-1 score s1 and margin s1 − s2: `confident` if
s1 ≥ `tau_high` and margin ≥ `margin`; `ambiguous` if s1 ≥ `tau_low`; else `insufficient`.
Scorers:

- `fused_rrf`: the fitted fusion's RRF score divided by its maximum (Σ w / (k + 1)); rank-based,
  it measures agreement between the lists, not relevance.
- `dense_cos`: the e5-small cosine of the fused rank-1 and rank-2 documents.
- `rerank:<run>`: the cross-encoder logits of the reranked rank-1 and rank-2 documents.

**Objective (fixed before fitting), per kind and scorer, on dev, each set weighted equally:**
(1) (`tau_high`, `margin`) that maximise the `confident` share subject to `confident` precision
(top-1 is a gold URI) ≥ **0.90** with ≥ 15 dev queries in the band; no feasible point → no
`confident` band (fail closed). (2) `tau_low` ≤ `tau_high`: the largest value that sends at most
**10 %** of the *useful* dev queries (gold in the top-5, the options an `ambiguous` answer shows)
to `insufficient`. Candidates: the 0–99th percentiles of dev s1, the 0–95th percentiles of dev
margins, plus 0 and "no margin".

Why 0.90: a `confident` skill counts into a candidate's coverage and a `confident` occupation is
used without a clarification question, so a wrong one silently changes the answer. The baseline
is "accept every top-1" (precision = hit@1). Held-out bands are reported pooled over the sets of
the kind (not set-weighted), with bootstrap 95 % intervals (2000 resamples); the swapped fold
(fit on held-out, report on dev; STATUS Q19) is the stability check.

## 2. Results: fusion weights (Q25)

Fitted on dev (e5-small fp32): **occupation `rrf(hu=0.1, en=0.1, dense=1, k=20)`**, **skill
`rrf(hu=0.5, en=0.5, dense=1, k=20)`**; shared fit = the skill weights. Dev macro hit@5:
occupation 74.0 (dense-only 73.3, 1:1 57.3), skill 72.7 (dense-only 65.3, 1:1 66.0). Several grid
points tie within 0.3 points on dev, so the exact BM25 weights are not well determined; the
pattern (BM25 down-weighted to ≤ 0.5, k = 20) is.

**Held-out, e5-small fp32, hit@1 / hit@5 / MRR@10 (%):**

| Config | Q-occ (150) | job ads (30) | occ_all (180) | Q-skill (75) | CV2 (25) | skill_all (100) |
|---|---|---|---|---|---|---|
| **fitted per kind** | 54.0 / **76.7** / 64.3 | 33.3 / **70.0** / 48.1 | 50.6 / **75.6** / 61.6 | 53.3 / **78.7** / 64.3 | 36.0 / 48.0 / 41.0 | 49.0 / **71.0** / 58.5 |
| fitted shared | 44.7 / 76.0 / 58.1 | 30.0 / 66.7 / 46.7 | 42.2 / 74.4 / 56.2 | = per kind | = per kind | = per kind |
| dense-only | **58.0** / 75.3 / **66.1** | **36.7** / 66.7 / **48.9** | **54.4** / 73.9 / **63.3** | **54.7** / 77.3 / 63.5 | 32.0 / 44.0 / 38.4 | 49.0 / 69.0 / 57.2 |
| 1:1 RRF k=60 (DESIGN baseline) | 41.3 / 64.0 / 51.5 | 26.7 / 50.0 / 39.4 | 38.9 / 61.7 / 49.5 | 44.0 / 72.0 / 55.9 | 36.0 / 40.0 / 40.1 | 42.0 / 64.0 / 51.9 |
| `bm25_hu` | 29.3 / 38.0 / 33.3 | 13.3 / 36.7 / 19.7 | 26.7 / 37.8 / 31.0 | 25.3 / 45.3 / 33.9 | 28.0 / 40.0 / 32.8 | 26.0 / 44.0 / 33.6 |

**Paired differences, fitted per kind minus … (points, 95 % CI):**

| vs | Group | hit@1 | hit@5 | MRR@10 |
|---|---|---|---|---|
| 1:1 RRF | occ_all | +11.7 [+5.6, +18.3] | +13.9 [+8.3, +20.0] | +12.1 [+7.3, +17.0] |
| 1:1 RRF | skill_all | +7.0 [−1.0, +15.0] | +7.0 [+2.0, +12.0] | +6.5 [+2.0, +11.0] |
| dense-only | occ_all | **−3.9 [−7.2, −0.6]** | +1.7 [0.0, +3.9] | −1.7 [−3.7, +0.3] |
| dense-only | skill_all | 0.0 [−8.0, +9.0] | +2.0 [−3.0, +7.0] | +1.2 [−4.6, +7.0] |
| fitted shared | occ_all | +8.3 [+2.8, +13.9] | +1.1 [−1.1, +3.3] | +5.4 [+2.2, +8.9] |
| `bm25_hu` | occ_all | +23.9 [+16.7, +31.7] | +37.8 [+30.6, +45.0] | +30.6 [+23.9, +37.5] |
| `bm25_hu` | skill_all | +23.0 [+13.0, +34.0] | +27.0 [+18.0, +36.0] | +24.9 [+17.3, +33.0] |

Reading: the 1:1 hybrid of the current DESIGN is the worst non-BM25 option; BM25 at full weight
pulls good dense results down (E1 finding 8). Fitted weights recover the dense quality and add a
little on hit@5 (skills more than occupations). For occupations the fitted fusion trades hit@1
for hit@5 against dense-only; that matters only if an occupation is ever accepted without
showing alternatives (§5 says it should not be). Separate weights per kind help occupations'
hit@1 (+8.3 vs shared).

## 3. Results: bge-m3 vs e5-small with fitted weights (Q29)

bge-m3's own fit: occupation `rrf(0.1, 0.1, 1, k=60)`, skill `rrf(0.1, 0.75, 1, k=20)`. Paired
held-out difference **bge-m3 minus e5-small** (points, 95 % CI):

| Config | Group | hit@1 | hit@5 | MRR@10 |
|---|---|---|---|---|
| fitted per kind | **Q-occ** | −4.0 [−11.3, +3.3] | +2.7 [−1.3, +6.7] | −1.4 [−6.2, +3.3] |
| fitted per kind | job ads | +6.7 [−16.7, +26.7] | +20.0 [+3.3, +36.7] | +13.1 [−2.2, +28.3] |
| fitted per kind | occ_all | −2.2 [−9.4, +4.4] | +5.6 [+1.1, +10.0] | +1.0 [−3.5, +5.4] |
| fitted per kind | **Q-skill** | +6.7 [−4.0, +17.3] | +8.0 [0.0, +17.3] | +7.1 [−0.3, +14.1] |
| fitted per kind | CV2 | +8.0 [−8.0, +24.0] | +16.0 [−4.0, +36.0] | +11.1 [−2.4, +24.1] |
| fitted per kind | skill_all | +7.0 [−2.0, +16.0] | +10.0 [+2.0, +18.0] | +8.1 [+1.6, +14.7] |
| dense-only | Q-occ | +2.0 [−5.3, +8.7] | +4.7 [0.0, +9.3] | +2.9 [−1.8, +7.2] |
| dense-only | job ads | +20.0 [0.0, +40.0] | +26.7 [+6.7, +43.3] | +24.5 [+9.5, +38.1] |
| dense-only | occ_all | +5.0 [−1.7, +12.2] | +8.3 [+3.3, +13.3] | +6.5 [+2.3, +10.9] |
| dense-only | Q-skill | +8.0 [−4.0, +18.7] | +6.7 [−2.7, +16.0] | +8.5 [+0.7, +15.9] |
| dense-only | skill_all | +8.0 [−1.0, +18.0] | +11.0 [+2.0, +20.0] | +9.5 [+2.7, +16.5] |
| 1:1 RRF | Q-occ | +2.0 [−2.7, +6.0] | 0.0 [−3.3, +3.3] | +0.6 [−2.2, +3.2] |
| 1:1 RRF | Q-skill | +10.7 [+2.7, +18.7] | +5.3 [0.0, +12.0] | +8.0 [+3.4, +12.8] |

**Q27 as written** (hit@5 gain CI entirely above +3 on Q-occ or Q-skill): **not cleared** under
any fusion; hit@1 does not clear +3 either. Reported plainly, not decided here: on the new
realistic sets the gain is large (job ads hit@5 90.0 vs 70.0 with fitted weights; dense-only
93.3 vs 66.7) and on `occ_all` dense-only the lower bound is +3.3, just above the bar, but those
sets are not the ones Q27 names and have 25–30 held-out queries. Cost (E1 §3): bge-m3 index
build 85 min at 8 threads vs 8 min; query embedding p50 68 ms vs 6.2 ms at 4 threads (this run;
bge-m3 was measured while a download ran, so its p95 of 201 ms may be inflated); RSS 1.57 GB vs
0.88 GB.

## 4. Results: rerankers (ADR-009)

**Latency at 4 threads, compact vs full documents, per query (p50 / p95, s):**

| Run | Batching | Job ad, 30 pairs | Title, 30 pairs | CV phrase, 10 pairs | Skill synonym, 10 pairs | Tokens / job ad | RSS after load | Peak |
|---|---|---|---|---|---|---:|---:|---:|
| mMiniLM fp32, full | b0 | 5.68 / 6.35 | 3.75 / 5.84 | 0.74 / 1.24 | 0.53 / 0.90 | 7 332 | 0.80 GB | 2.48 GB |
| mMiniLM fp32, compact | b0 | 2.36 / 2.69 | 2.21 / 2.74 | 0.35 / 0.62 | 0.31 / 0.44 | 3 880 | 0.79 GB | 1.59 GB |
| mMiniLM fp32, compact | b8 | 1.44 / 1.66 | 1.23 / 1.60 | 0.26 / 0.38 | 0.26 / 0.36 | 3 880 | 0.79 GB | 1.15 GB |
| mMiniLM qint8, full | b8 | 1.75 / 2.13 | 1.32 / 1.63 | 0.28 / 0.60 | 0.24 / 0.38 | 7 332 | 0.47 GB | 0.66 GB |
| mMiniLM qint8, compact | b0 | 1.30 / 1.57 | 1.22 / 1.68 | 0.16 / 0.38 | 0.17 / 0.25 | 3 880 | 0.46 GB | 1.26 GB |
| **mMiniLM qint8, compact** | **b8** | **0.75 / 0.93** | 0.66 / 0.94 | **0.14 / 0.21** | 0.12 / 0.19 | 3 880 | 0.46 GB | 0.58 GB |
| bge-reranker int8, compact (n = 5) | b8 | 8.92 / 15.23 | 6.36 / 7.17 | 1.48 / 1.66 | 1.01 / 1.39 | 3 977 | 0.89 GB | 1.22 GB |
| bge-reranker fp32, compact (n = 5) | b8 | 14.86 / 17.28 | 14.91 / 18.44 | 3.29 / 4.01 | 2.89 / 3.22 | 3 977 | 1.50 GB | 1.87 GB |

The spikes/README estimate (mMiniLM "30 pairs ≈ 1 s") holds only with qint8, compact documents
and length-sorted batches; full documents with English alternative labels double the tokens.

**Quality, held-out, gain over the fitted fusion order (points, 95 % CI), compact documents:**

| Run | Group | Gold in candidates | Fused h@1 / h@5 / MRR | Reranked h@1 / h@5 / MRR | Δ hit@1 | Δ MRR@10 |
|---|---|---:|---|---|---|---|
| mMiniLM fp32 | occ_all (180) | 86.1 % | 50.6 / 75.6 / 61.6 | 51.7 / 74.4 / 61.3 | +1.1 [−5.6, +7.8] | −0.3 [−5.1, +4.4] |
| mMiniLM fp32 | Q-occ | 85.3 % | 54.0 / 76.7 / 64.3 | 54.0 / 72.7 / 62.2 | 0.0 [−8.0, +7.3] | −2.1 [−7.3, +2.9] |
| mMiniLM fp32 | job ads | 90.0 % | 33.3 / 70.0 / 48.1 | 40.0 / 83.3 / 56.4 | +6.7 [−13.3, +23.3] | +8.3 [−5.6, +22.5] |
| mMiniLM fp32 | skill_all (100) | 77.0 % | 49.0 / 71.0 / 58.5 | 50.0 / 70.0 / 58.2 | +1.0 [−9.0, +11.0] | −0.2 [−6.6, +6.0] |
| mMiniLM qint8 | occ_all | 86.1 % | 50.6 / 75.6 / 61.6 | 49.4 / 75.6 / 60.0 | −1.1 [−7.8, +6.1] | −1.6 [−6.3, +3.0] |
| mMiniLM qint8 | job ads | 90.0 % | 33.3 / 70.0 / 48.1 | 33.3 / 80.0 / 52.3 | 0.0 [−16.7, +16.7] | +4.2 [−8.3, +16.4] |
| mMiniLM qint8 | skill_all | 77.0 % | 49.0 / 71.0 / 58.5 | 50.0 / 72.0 / 58.2 | +1.0 [−8.0, +10.0] | −0.2 [−6.4, +6.0] |

On dev the same rerankers gain +2.8 / +4.4 hit@1 on `occ_all` (CIs include 0) and the job-ad
gain flips sign (−10.0 / −6.7): no consistent effect. CV-style skill phrases get worse in both
folds (held-out `q_skill_cv` −8.0 / −12.0 hit@1).

**ADR-009 rule:**

| Run | Occ. hit@1 gain | Occ. p50 ≤ 1.5 s | Occupation on | Skill p50 ≤ 0.1 s | Skill on |
|---|---|---|---|---|---|
| mMiniLM fp32 compact | +1.1 [−5.6, +7.8] | 1.44 s yes (p95 1.66 no) | **no** | 0.26 s no | **no** |
| mMiniLM qint8 compact | −1.1 [−7.8, +6.1] | 0.75 s yes | **no** | 0.14 s no | **no** |
| bge-reranker int8 / fp32 | not scored | 8.9 / 14.9 s no | **no** | 1.5 / 3.3 s no | **no** |

**Verdict: reranker off for occupations and skills.** The gain is not there for the cheap model,
and the strong model is 6–10× over the latency limit before its quality matters.

## 5. Results: grade thresholds (ADR-006)

Fitted on dev, reported on held-out (e5-small fitted fusion; pooled over the kind's sets; %):

| Scorer | Kind | Fit (`tau_high` / `margin` / `tau_low`) | Confident share | Confident precision | Ambiguous share (gold in top-5) | Insufficient share (gold in top-5) | Swap fold: confident precision |
|---|---|---|---|---|---|---|---|
| baseline: accept every top-1 | occ / skill | – | 100 | 50.6 [42.8, 57.8] / 49.0 [39.0, 59.0] | – | – | – |
| `fused_rrf` | occupation | infeasible / – / 0.833 | 0 | – | 100 (75.6) | 0 | infeasible |
| `fused_rrf` | skill | 0.750 / 0.083 / 0.500 | 15.0 | 66.7 [41.7, 90.9] | 85.0 (70.6) | 0 | infeasible |
| `dense_cos` | occupation | infeasible / – / 0.856 | 0 | – | 85.6 (79.9) | 14.4 (50.0) | 67.2 [55.4, 78.7] |
| `dense_cos` | skill | 0.879 / 0.014 / 0.851 | 22.0 | 81.8 [64.3, 95.7] | 59.0 (79.7) | 19.0 (21.1) | infeasible |
| rerank mMiniLM fp32 | occupation | 7.98 / 3.79 / −2.58 | 9.4 | 100 [100, 100] (n = 17) | 85.0 (71.2) | 5.6 (80.0) | 72.1 [60.3, 83.0] |
| rerank mMiniLM fp32 | skill | 4.08 / 1.53 / −5.43 | 25.0 | 80.0 [63.6, 94.1] | 69.0 (66.7) | 6.0 (16.7) | 92.3 [80.0, 100] |
| rerank mMiniLM qint8 | occupation | 7.51 / 4.15 / −2.87 | 8.3 | 100 [100, 100] (n = 15) | 86.1 (73.5) | 5.6 (70.0) | 73.3 [61.7, 84.3] |
| rerank mMiniLM qint8 | skill | 4.02 / 1.57 / −5.16 | 25.0 | 80.0 [63.6, 94.1] | 67.0 (68.7) | 8.0 (37.5) | 84.0 [68.0, 96.2] |

Per set (held-out, `dense_cos` skill): skill synonyms 40 % confident at 85.0 % [68.2, 100];
CV phrases 4 % confident (1 of 25 each, one wrong, one right). Almost every `confident` skill comes
from short label-like queries, not from CV prose.

Reading:

1. **The 0.90 precision target does not transfer from dev to held-out** for any scorer except
   the reranker occupation band, and that band covers ≤ 9.4 % of queries and falls to 72 % in the
   swapped fold. With 15–25 queries in the band the interval is ±15–25 points, so a 90 %
   guarantee cannot be verified with this data. The cautious decision (STATUS Q14): **no
   score-based `confident` band is supported**; where one is used, its measured precision is
   ≈ 80 %, not 90 %.
2. **RRF scores cannot express "no evidence".** `fused_rrf` puts 0 % of queries in
   `insufficient`; its `tau_low` is degenerate. **`dense_cos` gives a working `insufficient`
   cut-off:** on held-out skills, queries below 0.851 have gold in the top-5 in 21 % of cases vs
   80 % above it; for occupations (0.856) the split is 50 % vs 80 %, weaker.
3. The reranker logit is the best-separated scorer (largest share at a given precision), but it
   is off (§4), so it is not available to the grade step.

## 6. Proposed decisions (for the orchestrator; not applied here)

- **ADR-004 / DESIGN §6 fusion:** replace 1:1:1 RRF (k = 60) by fitted weighted RRF per kind:
  occupation `hu 0.1, en 0.1, dense 1, k = 20`; skill `hu 0.5, en 0.5, dense 1, k = 20`; fitted
  on R1 dev, constants in config with this spike as source. BM25 stays (it carries skill hit@5
  and English tool names); the Hungarian stemmer decision is unchanged.
- **ADR-009:** reranker **off** for both kinds; no reranker model in the image. Revisit only with
  a reranker trained for short label matching, using `rerank.py` as the harness.
- **ADR-006 / DESIGN §6 grade:** grade on the **dense cosine of the fused top-1** (not on the RRF
  score). `tau_low` = 0.856 (occupation), 0.851 (skill) → below it `insufficient` ("nem találtam
  megbízható ESCO-egyezést"). **Occupations: no score-based `confident` band** — always show the
  top-3 to 5 fused candidates for the user to pick (no LLM call), unless a deterministic exact
  match fixes it (normalised query or LLM-extracted title equals one occupation's `hu`/`en`
  preferred or alternative label). **Skills:** `confident` by exact label match, or by
  `dense_cos` ≥ 0.879 with margin ≥ 0.014 labelled in the UI as automatic with measured ≈ 80 %
  precision (not 90 %) and always shown with its evidence; the M1 spike re-fits this on CV
  sentences, which is the actual use.
- **ADR-008 / Q29:** e5-small stays under Q27 as written; record the realistic-set gains of
  bge-m3 as the main upgrade path.

## 7. Caveats

1. **Bench index without `hu` alternative labels** for every set, including the Q30 sets; the
   production index has them, so the Q30 numbers are slightly pessimistic, and the exact-label
   route of §6 cannot be measured here (all queries are non-labels by construction).
2. **Single author** wrote and labelled the 110 Q30 queries; several golds per item (28 + 30
   items) make hits easier than single-gold sets.
3. **Small held-out sets** (25–30 for the Q30 sets, 15–25 queries in a `confident` band): wide
   CIs; the job-ad numbers are indicative.
4. **Filtered skill search** (searching only the target occupation's skills, `filter_uris`) is not
   simulated; it would raise skill precision and change the thresholds. M1 covers that case.
5. **No CPU contention:** latency was measured without Ollama running; in the API the reranker
   would share 4 cores with the LLM.
6. **Fitted objective:** hit@5 was the fusion objective; it costs hit@1 on occupations vs
   dense-only (§2).
7. **Thresholds are fitted set-weighted on dev but reported pooled on held-out** (the per-set
   rows in `results.json` show the composition); the pooled figure leans toward `q_occ` and
   `q_skill_alt`, the largest sets.
8. **Wall time of the mMiniLM fp32 quality run (41 min) is not a speed number:** the laptop
   entered sleep for 35 min during it. Scores are per query and unaffected; every latency number
   comes from the separate `latency` runs.
9. bge-reranker quality was not scored (§8); its latency sample is 5 queries per group.

## 8. Pending (optional, not needed for the decision)

```bash
# ≈ 1 h at 8 threads (int8), resumable; run alone. Only informative: the run fails ADR-009 latency.
$R1 python spikes/reranker/rerank.py score --model bge-reranker-int8 --doc compact --threads 8
$R1 python spikes/reranker/evaluate.py
```

## 9. Reproduce (repo root, Git Bash; no project dependencies; one CPU-heavy command at a time)

```bash
export PATH="/c/Users/demet/AppData/Local/Microsoft/WinGet/Links:$PATH" PYTHONIOENCODING=utf-8
R1="uv run --no-project --python 3.12 --with onnxruntime==1.32.0 --with tokenizers==0.23.3 \
  --with numpy==2.5.5 --with psutil==7.2.2 --with PyStemmer==3.2.1 --with bm25s==0.3.17 \
  --with huggingface_hub==2.7.0"
$R1 python spikes/reranker/download_models.py                 # pinned revisions, sha256 (~3.5 GB)
$R1 python spikes/reranker/build_bench.py                     # Q30 checks + split (exit 0 = OK)
$R1 python spikes/reranker/embed_queries.py --model e5-small-fp32
$R1 python spikes/reranker/embed_queries.py --model bge-m3-fp32
$R1 python spikes/reranker/fit_fusion.py                      # ~20 s; writes candidates.json
$R1 python spikes/reranker/rerank.py check   --model mminilm-fp32
$R1 python spikes/reranker/rerank.py latency --model mminilm-qint8 --doc compact --batch 8 --n 20
$R1 python spikes/reranker/rerank.py score   --model mminilm-qint8 --doc compact --threads 8  # ~5 min
$R1 python spikes/reranker/rerank.py score   --model mminilm-fp32  --doc compact --threads 8  # ~7 min
$R1 python spikes/reranker/evaluate.py                        # ~20 s; results.json + tables
```

Other latency rows: `--model mminilm-fp32|mminilm-qint8|bge-reranker-fp32|bge-reranker-int8`,
`--doc full|compact`, `--batch 0|8`, `--n 5` for bge. Prerequisites: E1's cached document vectors
(`data/index/e1/<model>/bench-labels_desc/`) and model files
(`spikes/embedding-retrieval/download_models.py`). `rerank.py score` is resumable (one JSON line
per query in `data/index/r1/rerank/<model>-<doc>/scores.jsonl`); `--max-seconds N` stops cleanly
after a query. Stop a running job by ending the `python.exe` whose command line contains
`rerank.py` (killing `uv` does not stop the child on Windows, E0 trap 3).

Files: `common_r1.py` (paths, sets, pinned rerankers), `retrieval.py` (lists, weighted RRF,
metrics), `fit_fusion.py` (grid fit, Q29), `rerank.py` (ONNX cross-encoder: check, score,
latency), `evaluate.py` (reranker gain, ADR-009 rule, thresholds, `results.json`),
`benchmarks/` (Q30 sets and the split). Raw caches and latency JSONs are in `data/index/r1/`
(git-ignored).
