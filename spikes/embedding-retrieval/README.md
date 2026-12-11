# Spike E1: embedding and lexical retrieval over ESCO v1.2.1 (CPU, ONNX, no Docker)

**Question.** Which retrieval configuration (BM25 variants, a multilingual dense model, RRF
hybrid) finds the right ESCO occupation or skill for a Hungarian query, at what CPU cost on the
reference laptop? It feeds ADR-008 (embedding model), ADR-004 (is Hungarian stemming worth it),
STATUS Q21 (which skill document M1's method B uses) and R1 (the hybrid it reranks).

**Status: partial (2026-12-11).** Done: benchmarks, all BM25 variants, e5-small (fp32 and qint8,
both document configurations for fp32), hybrids, and the **speed and memory of all five model
variants**. Pending: the quality runs of `e5-base` and `bge-m3` (full index builds of ≈ 20–24 and
≈ 80–100 minutes at 8 threads; commands in §5). The ADR-008 verdict in §4 is **provisional** until
they ran.

**Approved setup (STATUS Q23):** no Docker; every model runs as ONNX through `onnxruntime` in
Python (no torch, no Ollama, no `trust_remote_code`). Model files and the Hugging Face cache are on
E: (`data/models/`, git-ignored); embeddings are cached in `data/index/e1/` (git-ignored).

**Hardware profile of every number below:** reference laptop, Intel i7-1165G7 (4 cores /
8 threads, AVX-512 with VNNI), 16 GB RAM (15.7 GiB visible), Windows 11 Pro 10.0.26300, **no
Docker**, on AC power, Windows "Balanced" power plan, Python 3.12.4, `onnxruntime` 1.32.0
(`CPUExecutionProvider`), `intra_op_num_threads` = 4 unless a row says 8, `inter_op` = 1, graph
optimisation `ORT_ENABLE_ALL`. Nothing else CPU-heavy ran during the speed samples. **Baseline:**
`bm25_hu` (BM25 on the Hungarian fields with the Snowball `hungarian` stemmer).

**Pinned versions** (`uv run --no-project --with …`): `onnxruntime==1.32.0`,
`tokenizers==0.23.3`, `numpy==2.5.5`, `bm25s==0.3.17`, `PyStemmer==3.2.1`,
`huggingface_hub==2.7.0`, `psutil==7.2.2`.

| Key | Repo @ revision (commit) | File | Bytes | SHA-256 | Licence |
|---|---|---|---:|---|---|
| `e5-small-fp32` | `intfloat/multilingual-e5-small` @ `614241f622f53c4eeff9890bdc4f31cfecc418b3` | `onnx/model.onnx` | 470 268 510 | `ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665` | MIT |
| `e5-small-qint8` | same | `onnx/model_qint8_avx512_vnni.onnx` | 118 346 824 | `dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88` | MIT |
| (tokenizer) | same | `onnx/tokenizer.json` | 17 082 730 | `0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39` | |
| `e5-base-fp32` | `intfloat/multilingual-e5-base` @ `d128750597153bb5987e10b1c3493a34e5a4502a` | `onnx/model.onnx` | 1 110 059 084 | `84a4d426f7e87a6bf5bf195f0bae2c4a7d15f675b23ca96f42fab8326d7a77aa` | MIT |
| `e5-base-qint8` | same | `onnx/model_qint8_avx512_vnni.onnx` | 278 686 411 | `2523551878658b305550d8759443822dbfda9ed9c8012ef2c354ba2c5b9de503` | MIT |
| (tokenizer) | same | `onnx/tokenizer.json` | 17 082 660 | `62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626` | |
| `bge-m3-fp32` | `BAAI/bge-m3` @ `5617a9f61b028005a4858fdac845db406aefb181` | `onnx/model.onnx` + `onnx/model.onnx_data` + `onnx/Constant_7_attr__value` | 724 923 + 2 266 820 608 + 65 552 | `f84251230831afb359ab26d9fd37d5936d4d9bb5d1d5410e66442f630f24435b`, `1eebfb28493f67bba03ce0ef64bfdc7fc5a3bd9d7493f818bb1d78cd798416b4`, `cdf16f72c5d07b36484056e601ed9687f78477e5d85cee85a34f2406b7fb5906` | MIT |
| (tokenizer) | same | `onnx/tokenizer.json` | 17 082 821 | `6710678b12670bc442b99edc952c4d996ae309a7020c1fa0096dd245c2faf790` | |

All five are official ONNX exports in the model repos (no own export). `download_models.py`
verifies every SHA-256 and writes `data/models/e1-models.json`; 4.1 GB on E:. bge-m3's CLS
vector from `token_embeddings[:, 0]` equals its exported `sentence_embedding` output (cosine 1.0,
checked).

## 1. Method

### 1.1 Corpus and benchmarks

Corpus: the processed `hu`+`en` snapshot of E0 (`spikes/esco-fetch/out/snapshot/`, built from the
verified raw fetch in `data/raw/esco/v1.2.1/`); `common.load_corpus` checks its gzip SHA-256
(`346f8d6f…`, E0 §7) and the counts 3 039 occupations / 13 939 skills. Nothing in `data/raw/` is
read or written by this spike.

| Benchmark | n | Query | Gold | Index searched |
|---|---:|---|---|---|
| Q-occ | 300 | one `hu` alternative label of the occupation | the occupation URI | 3 039 occupations |
| Q-skill-alt | 100 | one `hu` alternative label of the skill | the skill URI | 13 939 skills |
| Q-skill-cv | 50 | hand-written Hungarian CV-style phrase | 1–5 acceptable skill URIs (92 in total) | 13 939 skills |
| **Q-skill** | 150 | Q-skill-alt + Q-skill-cv | | |

- **Leakage rule.** Every benchmark index is built **without `hu` alternative labels** (variant
  `bench`), so no query text is in the index. An alternative label is *eligible* as a query only
  if, case-folded, it differs from its own `hu` preferred label and from every `hu` label of any
  other concept of the same kind (no ambiguous gold). Eligible: 2 413 of 3 039 occupations, 1 949
  of 13 939 skills. 3 Q-occ queries happen to equal an English label of their gold (kept: Hungarian
  job titles do borrow English ones).
- **Sampling:** `random.Random(20261211)` for occupations, `20261212` for skills
  (`build_bench.py`); the sampled sets are committed in `benchmarks/`, so a re-run cannot drift.
- **Q-skill-cv** (`benchmarks/q_skill_cv.json`) was written by hand for E1 only: 50 phrases as an
  applicant writes them, covering IT, office, languages, management, sales, logistics, hospitality,
  care, trades, finance and marketing; 18 contain English terms or acronyms (Docker, AWS,
  Python, SQL, Git, React, Scrum, Power BI, MS Office, PowerPoint, B2, SEO, Google Analytics, Photoshop, MIG/MAG,
  CNC, HACCP…). Several gold URIs are allowed where ESCO has near-duplicates (e.g. `angol nyelv` /
  `beszéli az angol nyelvet`); a hit is any of them, the first is the primary. `build_bench.py`
  checks that every URI is an existing skill, that no phrase equals an ESCO label, and that no
  phrase overlaps a sentence of the M1 dev-set CVs (`spikes/reverse-matching/cvs/`, 324 sentences;
  max word Jaccard 0.30, limit 0.50). **This set never enters the F4 eval set** and is not an M1
  input. ESCO has no Docker concept, so the Docker phrase's gold is `felhőalapú technológiák`,
  `felhőalapú erőforrást telepít` and `DevOps` (it also names AWS).

### 1.2 Documents (decided here; DESIGN §6.3 order)

| Index | Fields | Notes |
|---|---|---|
| Dense `labels` | `hu` preferred label; `hu` alternative labels (prod only) ⏎ `en` preferred label; `en` alternative labels | labels joined with `; ` |
| Dense `labels_desc` | as `labels`, with the `hu` description after the `hu` labels | the DESIGN §6.3 document |
| BM25-hu | `hu` labels + `hu` description, Snowball `hungarian` | `bm25_hu_labels`: labels only; `bm25_hu_nostem`: no stemmer |
| BM25-en | `en` preferred + alternative labels, Snowball `english` | `bm25_en_desc`: + `en` description |

Skill type and relations are metadata, not text. e5 models get the `passage: ` / `query: `
prefixes; bge-m3 gets none (dense CLS vector). Truncation at 512 tokens (1 document of 16 978
in `labels`, 2 in `labels_desc`: occupations with very long English synonym lists).
Mean sizes (snapshot): occupations 10.0 `en` / 3.9 `hu` alternative labels and a 39-word `hu`
description; skills 6.2 `en` / 0.3 `hu` alternative labels and a 20-word description.

### 1.3 Configurations

- BM25 (`bm25s` Lucene BM25, k1 = 1.5, b = 0.75; tokens: lower-case `\w{2,}`, a short stop-word
  list, PyStemmer Snowball): `bm25_hu` (**baseline**), `bm25_hu_nostem`, `bm25_hu_labels`,
  `bm25_en`, `bm25_en_desc`, `bm25_huen` = RRF(`bm25_hu`, `bm25_en`).
- Dense, per model and document configuration: exact cosine search (NumPy dot product over
  L2-normalised vectors; Qdrant would return the same top-k).
- Hybrid = RRF(`bm25_hu`, `bm25_en`, dense), k = 60, on the top-100 of each list (the DESIGN §6.1
  `hybrid_retrieve`); `hybrid_hu` = RRF(`bm25_hu`, dense) as an ablation.

### 1.4 Metrics and measurement

hit@1, hit@5, MRR@10 in percent, each with a bootstrap 95 % interval over queries (2 000
resamples, seed fixed); paired bootstrap differences against the BM25-hu baseline and against
the best hybrid (decision rule). Index build: `embed.py sample` sorts the 16 978 **prod**
documents (with `hu` alternative labels: what the application would index) by token length
exactly as the build does, cuts the batches of 32 into 16 equal strata, times one random batch per
stratum after a warm-up batch, and estimates the build as Σ (batch time × batches in the stratum);
validated against full builds in §3. Query latency: each benchmark query embedded alone (batch 1) after 5 warm-ups,
plus BM25 (hu + en), dense search and fusion, timed per query in `evaluate.py`; p50/p95. Peak
RAM: the process peak working set (`psutil`, `peak_wset`).

## 2. Results: retrieval quality

Percent, bootstrap 95 % interval in brackets; Δ is the paired difference to `bm25_hu`.
`hybrid` = RRF(`bm25_hu`, `bm25_en`, dense) is the DESIGN §6.1 retriever; `hybrid_hu` drops
`bm25_en`; **`hybrid_w2` (dense weight 2) is exploratory only**: its weight was chosen after
seeing the results, so its numbers are optimistic and it is not part of the decision rule.

### 2.1 Summary (hit@5)

| Config | Q-occ | Q-skill | Q-skill-alt | Q-skill-cv |
|---|---:|---:|---:|---:|
| `bm25_hu` (baseline) | 38.3 [33–44] | 50.7 [43–59] | 56.0 [46–66] | 40.0 [26–54] |
| `bm25_huen` | 39.3 [34–45] | 52.0 [44–60] | 55.0 [45–65] | 46.0 [32–60] |
| dense e5-small fp32, `labels` | 64.3 [59–69] | 67.3 [59–75] | 77.0 [68–85] | 48.0 [34–62] |
| dense e5-small fp32, `labels_desc` | **72.7** [68–77] | 74.7 [67–81] | **82.0** [74–89] | 60.0 [46–74] |
| dense e5-small qint8, `labels_desc` | **72.7** [68–77] | 72.7 [65–80] | 80.0 [72–87] | 58.0 [44–72] |
| hybrid e5-small fp32, `labels` | 60.3 [55–66] | 73.3 [66–81] | 76.0 [67–84] | 68.0 [56–80] |
| hybrid e5-small fp32, `labels_desc` | 62.7 [57–68] | 73.3 [66–80] | 77.0 [68–85] | 66.0 [52–78] |
| hybrid e5-small qint8, `labels_desc` | 61.7 [56–67] | **74.7** [67–81] | 77.0 [68–85] | **70.0** [56–82] |

### 2.2 Findings

1. **Dense beats lexical by a wide margin.** e5-small (`labels_desc`) vs BM25-hu, hit@5:
   Q-occ **+34.3** [+28.7, +39.7], Q-skill **+24.0** [+15.3, +32.7]. Expected for Q-occ by
   construction (a Hungarian synonym is lexically far from the indexed labels), but it also holds
   on the hand-written CV phrases (+20.0 [+2.0, +38.0]).
2. **Descriptions help the dense index (STATUS Q21).** `labels_desc` − `labels`, dense e5-small,
   hit@5: Q-occ **+8.3** [+4.0, +13.0], Q-skill **+7.3** [+1.3, +14.0], Q-skill-cv +12.0
   [−2.0, +26.0]. Inside the hybrid the effect shrinks to Q-occ +2.3 [−1.0, +6.0] and Q-skill
   0.0 [−4.7, +4.7]. Cost: 1.65× the build time (§3). **Decision: the dense document is
   `labels_desc` (DESIGN §6.3 as written).** For M1's sensitivity check (Q21) the expected gap
   between the two document variants is ≤ 2–3 points inside a hybrid and ≈ 7–8 points for dense
   alone.
3. **Equal-weight RRF hurts occupations.** Hybrid − dense (fp32, `labels_desc`): Q-occ hit@5
   **−10.0** [−14.7, −5.7], hit@1 −10.7 [−16.0, −5.3]; Q-skill −1.3 [−8.0, +5.3]; Q-skill-cv
   +6.0 [−10.0, +22.0]. With `labels` documents the hybrid's CV gain is clear (+20.0 [+6.0,
   +34.0]). Two weak lexical lists outvote one strong dense list in RRF when BM25 misses (Q-occ
   BM25 hit@5 is 38 %). The penalty is partly an artefact of Q-occ (single synonym titles, which
   BM25 cannot match by construction; real job ads contain exact terms), but it is a real risk:
   the per-phrase table (`results.json` → `q_skill_cv_ranks`) shows dense rank 1 → hybrid rank 9
   (`Toboroztam és interjúztattam…`) and similar drops. The opposite also happens: named tools
   and acronyms (`Python`, `Scrum`, `HACCP`, `gépi tanulás`) are found by BM25 (hu or en) at
   rank 1–2 where dense ranks them 17–77, and the hybrid rescues them. **So both lists are needed, but their
   weights must be fitted, not fixed at 1:1** (proposal in §4).
4. **Hungarian stemming is worth keeping (ADR-004).** `bm25_hu` − `bm25_hu_nostem`: Q-skill
   hit@5 +6.0 [0.0, +12.0], Q-skill-cv +8.0 [−2.0, +20.0], Q-occ +1.3 [−1.7, +4.0].
5. **BM25-en is useless alone for Hungarian queries** (hit@5 3.7 / 7.3) **but helps the CV
   phrases in fusion**: `hybrid` − `hybrid_hu` on Q-skill-cv +6 points (both document configs),
   from English tool names. Hungarian suffixes on English terms (`Gitben`, `PowerPointban`) defeat
   the English stemmer; the Hungarian stemmer catches some of them.
6. **qint8 costs no measurable quality.** e5-small qint8 − fp32 (`labels_desc`): dense hit@5
   Q-occ 0.0, Q-skill −2.0; hybrid Q-occ −1.0 [−2.7, +0.7], Q-skill +1.4.
7. **Misses that no configuration fixes** (all ranks > 10 or absent): `Gitben verzióztuk` (ESCO
   has Git only as an English alternative label of *tools for software configuration
   management*), `munkabeosztást készítettem` (→ *plan shifts of employees*), driving licences
   (`C+E kategóriás jogosítvány`, `B kategóriás jogosítvány`), Hungarian compounds
   (`targoncavezetői engedéllyel` → *operate forklift*, dense rank 46; the stemmer does not split
   compounds), `konnektorokat … kötöttem be` (rank 20). These are candidates for the query
   rewrite (`formulate_query`, `en_term`) rather than for a bigger embedder; whether a bigger
   model fixes them is what the pending runs show.

### 2.3 Full tables

**q_occ** (n = 300)

| Config | hit@1 | hit@5 | MRR@10 | Δ hit@5 vs BM25-hu [95 % CI] |
|---|---:|---:|---:|---:|
| `bm25_hu` | 29.3 [25–34] | 38.3 [33–44] | 33.4 [29–38] | baseline |
| `bm25_hu_nostem` | 26.3 [22–31] | 37.0 [32–43] | 30.8 [26–36] | -1.3 [-4.0, +1.7] |
| `bm25_hu_labels` | 25.7 [21–31] | 37.3 [32–43] | 30.9 [26–36] | -1.0 [-4.0, +2.0] |
| `bm25_en` | 2.0 [1–4] | 3.7 [2–6] | 2.7 [1–5] | -34.7 [-40.7, -29.0] |
| `bm25_en_desc` | 1.7 [0–3] | 4.0 [2–6] | 2.5 [1–4] | -34.3 [-40.3, -28.7] |
| `bm25_huen` | 30.3 [26–35] | 39.3 [34–45] | 34.6 [30–40] | +1.0 [-0.7, +2.7] |
| `dense:e5-small-fp32:labels` | 45.0 [40–50] | 64.3 [59–69] | 53.2 [48–58] | +26.0 [+19.7, +32.0] |
| `hybrid:e5-small-fp32:labels` | 37.0 [32–42] | 60.3 [55–66] | 46.5 [42–51] | +22.0 [+17.0, +26.7] |
| `hybrid_hu:e5-small-fp32:labels` | 37.0 [32–42] | 60.0 [55–65] | 46.5 [42–52] | +21.7 [+17.0, +26.3] |
| `hybrid_w2:e5-small-fp32:labels` | 39.0 [34–45] | 62.7 [57–68] | 48.8 [44–54] | +24.3 [+19.0, +29.7] |
| `dense:e5-small-fp32:labels_desc` | 52.7 [47–58] | 72.7 [68–77] | 61.8 [57–66] | +34.3 [+28.7, +39.7] |
| `hybrid:e5-small-fp32:labels_desc` | 42.0 [37–47] | 62.7 [57–68] | 51.3 [46–56] | +24.3 [+19.3, +29.0] |
| `hybrid_hu:e5-small-fp32:labels_desc` | 41.7 [36–47] | 62.7 [57–68] | 51.0 [46–56] | +24.3 [+19.3, +29.0] |
| `hybrid_w2:e5-small-fp32:labels_desc` | 42.3 [37–48] | 66.7 [61–72] | 53.1 [48–58] | +28.3 [+23.0, +33.3] |
| `dense:e5-small-qint8:labels_desc` | 52.7 [47–58] | 72.7 [68–77] | 61.4 [56–66] | +34.3 [+29.0, +39.7] |
| `hybrid:e5-small-qint8:labels_desc` | 40.7 [35–46] | 61.7 [56–67] | 50.3 [45–55] | +23.3 [+18.3, +28.0] |
| `hybrid_hu:e5-small-qint8:labels_desc` | 40.3 [35–46] | 61.7 [56–67] | 49.9 [45–55] | +23.3 [+18.7, +28.0] |
| `hybrid_w2:e5-small-qint8:labels_desc` | 42.0 [36–47] | 66.0 [61–71] | 52.5 [48–57] | +27.7 [+22.7, +32.3] |

**q_skill** (n = 150)

| Config | hit@1 | hit@5 | MRR@10 | Δ hit@5 vs BM25-hu [95 % CI] |
|---|---:|---:|---:|---:|
| `bm25_hu` | 30.0 [23–37] | 50.7 [43–59] | 38.6 [32–45] | baseline |
| `bm25_hu_nostem` | 26.7 [20–33] | 44.7 [37–53] | 33.9 [27–40] | -6.0 [-12.0, +0.0] |
| `bm25_hu_labels` | 34.7 [27–42] | 50.7 [42–59] | 41.4 [34–48] | +0.0 [-7.3, +7.3] |
| `bm25_en` | 3.3 [1–7] | 7.3 [3–11] | 5.1 [2–8] | -43.3 [-51.3, -34.7] |
| `bm25_en_desc` | 2.7 [1–5] | 8.7 [5–13] | 5.5 [3–9] | -42.0 [-50.7, -32.7] |
| `bm25_huen` | 29.3 [22–37] | 52.0 [44–60] | 38.6 [32–46] | +1.3 [-1.3, +4.0] |
| `dense:e5-small-fp32:labels` | 46.7 [38–55] | 67.3 [59–75] | 54.9 [48–62] | +16.7 [+8.7, +25.3] |
| `hybrid:e5-small-fp32:labels` | 45.3 [37–53] | 73.3 [66–81] | 56.6 [50–63] | +22.7 [+16.0, +30.0] |
| `hybrid_hu:e5-small-fp32:labels` | 43.3 [35–51] | 71.3 [63–79] | 55.1 [48–62] | +20.7 [+13.3, +28.7] |
| `hybrid_w2:e5-small-fp32:labels` | 45.3 [37–53] | 74.0 [67–81] | 57.7 [51–64] | +23.3 [+16.7, +30.7] |
| `dense:e5-small-fp32:labels_desc` | 50.7 [43–59] | 74.7 [67–81] | 61.0 [54–68] | +24.0 [+15.3, +32.7] |
| `hybrid:e5-small-fp32:labels_desc` | 45.3 [37–53] | 73.3 [66–80] | 57.1 [50–64] | +22.7 [+16.0, +30.0] |
| `hybrid_hu:e5-small-fp32:labels_desc` | 44.0 [37–53] | 71.3 [64–78] | 56.0 [50–63] | +20.7 [+14.0, +28.0] |
| `hybrid_w2:e5-small-fp32:labels_desc` | 48.0 [40–55] | 78.0 [71–85] | 59.8 [53–66] | +27.3 [+20.0, +34.7] |
| `dense:e5-small-qint8:labels_desc` | 52.0 [44–60] | 72.7 [65–80] | 60.5 [54–68] | +22.0 [+14.0, +30.7] |
| `hybrid:e5-small-qint8:labels_desc` | 48.0 [40–56] | 74.7 [67–81] | 58.1 [51–65] | +24.0 [+17.3, +31.3] |
| `hybrid_hu:e5-small-qint8:labels_desc` | 46.7 [39–55] | 72.7 [65–79] | 57.1 [50–64] | +22.0 [+15.3, +29.3] |
| `hybrid_w2:e5-small-qint8:labels_desc` | 51.3 [44–59] | 77.3 [71–83] | 61.1 [55–68] | +26.7 [+20.0, +34.0] |

**q_skill_alt** (n = 100)

| Config | hit@1 | hit@5 | MRR@10 | Δ hit@5 vs BM25-hu [95 % CI] |
|---|---:|---:|---:|---:|
| `bm25_hu` | 36.0 [27–45] | 56.0 [46–66] | 43.4 [35–52] | baseline |
| `bm25_hu_nostem` | 32.0 [23–41] | 51.0 [41–60] | 39.8 [31–48] | -5.0 [-12.0, +2.0] |
| `bm25_hu_labels` | 38.0 [29–48] | 52.0 [42–61] | 44.5 [36–54] | -4.0 [-12.0, +4.0] |
| `bm25_en` | 0.0 [0–0] | 3.0 [0–6] | 1.2 [0–2] | -53.0 [-63.0, -43.0] |
| `bm25_en_desc` | 0.0 [0–0] | 4.0 [1–8] | 1.8 [0–4] | -52.0 [-62.0, -42.0] |
| `bm25_huen` | 33.0 [24–42] | 55.0 [45–65] | 41.2 [32–50] | -1.0 [-3.0, +0.0] |
| `dense:e5-small-fp32:labels` | 58.0 [48–67] | 77.0 [68–85] | 66.2 [58–74] | +21.0 [+12.0, +30.0] |
| `hybrid:e5-small-fp32:labels` | 51.0 [41–60] | 76.0 [67–84] | 60.7 [52–68] | +20.0 [+12.0, +28.0] |
| `hybrid_hu:e5-small-fp32:labels` | 53.0 [43–63] | 76.0 [67–84] | 62.2 [54–70] | +20.0 [+12.0, +28.0] |
| `hybrid_w2:e5-small-fp32:labels` | 52.0 [42–61] | 78.0 [69–86] | 63.0 [54–71] | +22.0 [+14.0, +30.0] |
| `dense:e5-small-fp32:labels_desc` | 64.0 [54–73] | 82.0 [74–89] | 71.9 [64–80] | +26.0 [+17.0, +35.0] |
| `hybrid:e5-small-fp32:labels_desc` | 51.0 [41–60] | 77.0 [68–85] | 62.0 [54–70] | +21.0 [+13.0, +29.0] |
| `hybrid_hu:e5-small-fp32:labels_desc` | 53.0 [43–63] | 77.0 [68–85] | 63.4 [55–72] | +21.0 [+13.0, +29.0] |
| `hybrid_w2:e5-small-fp32:labels_desc` | 55.0 [45–65] | 81.0 [73–88] | 65.6 [57–73] | +25.0 [+17.0, +33.0] |
| `dense:e5-small-qint8:labels_desc` | 65.0 [55–74] | 80.0 [72–87] | 72.1 [64–80] | +24.0 [+15.0, +33.0] |
| `hybrid:e5-small-qint8:labels_desc` | 53.0 [43–62] | 77.0 [68–85] | 62.5 [54–70] | +21.0 [+13.0, +29.0] |
| `hybrid_hu:e5-small-qint8:labels_desc` | 55.0 [45–65] | 77.0 [68–85] | 64.0 [56–72] | +21.0 [+13.0, +29.0] |
| `hybrid_w2:e5-small-qint8:labels_desc` | 57.0 [47–66] | 81.0 [73–88] | 66.2 [58–74] | +25.0 [+17.0, +33.0] |

**q_skill_cv** (n = 50)

| Config | hit@1 | hit@5 | MRR@10 | Δ hit@5 vs BM25-hu [95 % CI] |
|---|---:|---:|---:|---:|
| `bm25_hu` | 18.0 [8–28] | 40.0 [26–54] | 29.0 [19–40] | baseline |
| `bm25_hu_nostem` | 16.0 [6–26] | 32.0 [20–46] | 22.2 [12–33] | -8.0 [-20.0, +2.0] |
| `bm25_hu_labels` | 28.0 [16–40] | 48.0 [34–62] | 35.2 [23–48] | +8.0 [-6.0, +22.0] |
| `bm25_en` | 10.0 [2–18] | 16.0 [6–26] | 13.0 [5–22] | -24.0 [-38.0, -10.0] |
| `bm25_en_desc` | 8.0 [2–16] | 18.0 [8–28] | 12.9 [5–21] | -22.0 [-38.0, -8.0] |
| `bm25_huen` | 22.0 [10–34] | 46.0 [32–60] | 33.4 [22–45] | +6.0 [+0.0, +14.0] |
| `dense:e5-small-fp32:labels` | 24.0 [14–36] | 48.0 [34–62] | 32.2 [22–43] | +8.0 [-10.0, +26.0] |
| `hybrid:e5-small-fp32:labels` | 34.0 [20–48] | 68.0 [56–80] | 48.5 [37–60] | +28.0 [+14.0, +42.0] |
| `hybrid_hu:e5-small-fp32:labels` | 24.0 [12–36] | 62.0 [48–76] | 41.0 [30–52] | +22.0 [+6.0, +38.0] |
| `hybrid_w2:e5-small-fp32:labels` | 32.0 [20–46] | 66.0 [54–78] | 47.2 [36–59] | +26.0 [+12.0, +40.0] |
| `dense:e5-small-fp32:labels_desc` | 24.0 [12–36] | 60.0 [46–74] | 39.1 [29–50] | +20.0 [+2.0, +38.0] |
| `hybrid:e5-small-fp32:labels_desc` | 34.0 [22–48] | 66.0 [52–78] | 47.5 [36–59] | +26.0 [+12.0, +40.0] |
| `hybrid_hu:e5-small-fp32:labels_desc` | 26.0 [14–38] | 60.0 [46–74] | 41.1 [31–52] | +20.0 [+6.0, +34.0] |
| `hybrid_w2:e5-small-fp32:labels_desc` | 34.0 [22–48] | 72.0 [60–84] | 48.2 [37–59] | +32.0 [+18.0, +46.0] |
| `dense:e5-small-qint8:labels_desc` | 26.0 [14–38] | 58.0 [44–72] | 37.5 [27–49] | +18.0 [+0.0, +36.0] |
| `hybrid:e5-small-qint8:labels_desc` | 38.0 [24–52] | 70.0 [56–82] | 49.3 [37–61] | +30.0 [+18.0, +42.0] |
| `hybrid_hu:e5-small-qint8:labels_desc` | 30.0 [18–42] | 64.0 [50–76] | 43.1 [32–54] | +24.0 [+10.0, +38.0] |
| `hybrid_w2:e5-small-qint8:labels_desc` | 40.0 [26–54] | 70.0 [58–82] | 50.8 [39–63] | +30.0 [+18.0, +42.0] |

**Retrieval latency per query** (BM25 hu+en, dense search, query embedding, fusion; 450 queries, 4 threads; repeated runs differ by ≤ 0.4 ms)

| Config | p50 ms | p95 ms |
|---|---:|---:|
| `bm25_hu` | 0.1 | 0.4 |
| `bm25_hu_nostem` | 0.1 | 0.3 |
| `bm25_hu_labels` | 0.1 | 0.2 |
| `bm25_en` | 0.0 | 0.1 |
| `bm25_en_desc` | 0.0 | 0.2 |
| `bm25_huen` | 0.1 | 0.5 |
| `dense:e5-small-fp32:labels` | 10.1 | 16.4 |
| `hybrid:e5-small-fp32:labels` | 10.4 | 16.9 |
| `dense:e5-small-fp32:labels_desc` | 10.1 | 16.5 |
| `hybrid:e5-small-fp32:labels_desc` | 10.4 | 16.9 |
| `dense:e5-small-qint8:labels_desc` | 5.4 | 11.9 |
| `hybrid:e5-small-qint8:labels_desc` | 5.8 | 12.5 |

**Embedding speed and memory**

| Model | Run | Docs | docs/s | tokens/s | mean tokens | full build (min) | load s | RSS after load MB | peak MB |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| e5-small-fp32 | speed-bench-labels-t4 | 512 | 35.82 | 2215.9 | 61.9 | 7.9 | 1.27 | 858.4 | 1221.6 |
| e5-small-fp32 | speed-bench-labels_desc-t4 | 512 | 21.98 | 2399.9 | 109.2 | 12.9 | 1.26 | 879.1 | 1424.7 |
| e5-small-fp32 | speed-prod-labels-t4 | 512 | 31.07 | 2136.9 | 68.8 | 9.1 | 4.92 | 860.7 | 1303.2 |
| e5-small-fp32 | speed-prod-labels_desc-t4 | 512 | 18.82 | 2183.8 | 116.1 | 15.0 | 5.58 | 879.5 | 1581.1 |
| e5-small-fp32 | speed-prod-labels_desc-t8 | 512 | 34.73 | 4030.2 | 116.1 | 8.1 | 4.41 | 880.3 | 1582.7 |
| e5-small-fp32 | queries-t4 (batch 1, p50 / p95 ms: 9.5 / 15.9) | 450 | – | – | – | – | 11.98 | 765.6 | 1129.2 |
| e5-small-fp32 | index-bench-labels (full) | 16978 | 43.31 | – | 61.9 | 6.5 | – | – | 1630.8 |
| e5-small-fp32 | index-bench-labels_desc (full) | 16978 | 23.96 | – | 109.2 | 11.8 | – | – | 1657.0 |
| e5-small-qint8 | speed-bench-labels_desc-t4 | 512 | 39.42 | 4303.2 | 109.2 | 7.2 | 0.26 | 549.1 | 1033.5 |
| e5-small-qint8 | speed-prod-labels-t4 | 512 | 59.57 | 4097.1 | 68.8 | 4.8 | 0.37 | 532.5 | 970.5 |
| e5-small-qint8 | speed-prod-labels_desc-t4 | 512 | 35.87 | 4162.7 | 116.1 | 7.9 | 2.92 | 550.4 | 1251.1 |
| e5-small-qint8 | speed-prod-labels_desc-t8 | 512 | 51.19 | 5941.2 | 116.1 | 5.5 | 3.87 | 550.7 | 1248.0 |
| e5-small-qint8 | queries-t4 (batch 1, p50 / p95 ms: 4.8 / 10.9) | 450 | – | – | – | – | 3.06 | 436.1 | 521.2 |
| e5-small-qint8 | index-bench-labels_desc (full) | 16978 | 43.33 | – | 109.2 | 6.5 | – | – | 1328.9 |
| e5-base-fp32 | speed-prod-labels-t4 | 512 | 9.24 | 635.3 | 68.8 | 30.6 | 26.52 | 1470.2 | 2200.5 |
| e5-base-fp32 | speed-prod-labels_desc-t4 | 512 | 6.16 | 715.3 | 116.1 | 45.9 | 26.65 | 1489.1 | 2449.6 |
| e5-base-fp32 | speed-prod-labels_desc-t8 | 512 | 11.29 | 1310.1 | 116.1 | 25.1 | 24.22 | 1490.0 | 2450.1 |
| e5-base-fp32 | queries-t4 (batch 1, p50 / p95 ms: 24.3 / 44.5) | 450 | – | – | – | – | 26.61 | 1375.7 | 2105.6 |
| e5-base-qint8 | speed-prod-labels-t4 | 512 | 23.64 | 1626.3 | 68.8 | 12.0 | 0.53 | 690.9 | 1303.2 |
| e5-base-qint8 | speed-prod-labels_desc-t4 | 512 | 14.3 | 1659.1 | 116.1 | 19.8 | 6.85 | 708.7 | 1645.8 |
| e5-base-qint8 | speed-prod-labels_desc-t8 | 512 | 23.8 | 2762.0 | 116.1 | 11.9 | 6.83 | 709.7 | 1649.2 |
| e5-base-qint8 | queries-t4 (batch 1, p50 / p95 ms: 9.9 / 18.0) | 450 | – | – | – | – | 6.78 | 595.3 | 766.5 |
| bge-m3-fp32 | speed-prod-labels-t4 | 512 | 2.83 | 188.9 | 66.8 | 100.1 | 2.39 | 1564.8 | 2370.5 |
| bge-m3-fp32 | speed-prod-labels_desc-t4 | 512 | 1.7 | 193.4 | 114.1 | 166.9 | 1.9 | 1573.0 | 2943.4 |
| bge-m3-fp32 | speed-prod-labels_desc-t8 | 512 | 2.7 | 308.1 | 114.1 | 104.7 | 2.62 | 1574.1 | 2943.9 |
| bge-m3-fp32 | queries-t4 (batch 1, p50 / p95 ms: 58.0 / 109.2) | 450 | – | – | – | – | 2.42 | 1475.4 | 1493.0 |


BM25 index build: ≤ 1.4 s per variant for both kinds together; `evaluate.py` peak RAM 217 MB
(all BM25 indexes and two e5-small matrices). Dense search itself (NumPy, 13 939 × 384) is
0.2–0.5 ms per query; the query latency is dominated by embedding the query.

## 3. Results: CPU cost (index build, query, memory)

Full-build times are **estimated** from a stratified sample of the build's own length-sorted
batches (16 × 32 documents, `embed.py sample`) on the **prod** documents (with `hu` alternative
labels, 116 tokens on average for `labels_desc`). Validation against the three full builds that
ran (bench documents): the estimate was **9–21 % above** the measured time (12.9 vs 11.8 min,
7.9 vs 6.5, 7.2 vs 6.5), i.e. conservative. An earlier estimator that batched random documents
overestimated by 37 % (padding) and was replaced. Repeatability: e5-small fp32 `labels_desc` at
4 threads gave 14.8 and 15.0 min; at 8 threads 8.4 and 8.1 min.

| Model | Disk | Full build, `labels_desc`, 4 thr | 8 thr | `labels`, 4 thr | Query p50 / p95 (batch 1, 4 thr) | RSS after load | Peak (build) |
|---|---:|---:|---:|---:|---:|---:|---:|
| e5-small fp32 | 470 MB | **15.0 min** (measured full build on bench docs: 11.8) | 8.1 min | 9.1 min | 9.5 / 15.9 ms | 0.88 GB | 1.6 GB |
| e5-small qint8 | 118 MB | **7.9 min** (measured: 6.5) | 5.5 min | 4.8 min | 4.8 / 10.9 ms | 0.55 GB | 1.3 GB |
| e5-base fp32 | 1.1 GB | 45.9 min | 25.1 min | 30.6 min | 24.3 / 44.5 ms | 1.49 GB | 2.4 GB |
| e5-base qint8 | 279 MB | 19.8 min | 11.9 min | 12.0 min | 9.9 / 18.0 ms | 0.71 GB | 1.6 GB |
| bge-m3 fp32 | 2.3 GB | **166.9 min** | 104.7 min | 100.1 min | 58.0 / 109.2 ms | 1.57 GB | 2.9 GB |

- **Threads:** 8 threads (all logical cores) were **1.4–1.85× faster** than 4 on this CPU for
  batch-32 builds, repeatably. At query time the API shares the CPU with Ollama, so 4 stays the
  default there; an ingestion run can use 8 when nothing else runs.
- **Load time** varies with the OS file cache: e5-small fp32 1.2–12 s, e5-base fp32 ≈ 25 s
  (graph optimisation of the 1.1 GB model), the rest ≤ 7 s.
- The ADR-008 desk estimates were right in order of magnitude for e5-small (5–15 min) and
  bge-m3 (1–3 h); e5-base is at the slow end of its 20–60 min range.

## 4. ADR-008 decision rule: provisional verdict

Rule: *the smallest model whose hybrid hit@5 is within 3 points of the best hybrid on both
Q-occ and Q-skill, and whose full index builds in ≤ 15 min on the reference machine; if none
builds in time, ship pre-computed vectors.* "Full index" = the 16 978 prod documents, 4 threads
(the setting DESIGN uses for the shared CPU), from the stratified estimate.

| Variant | Hybrid hit@5 Q-occ | Q-skill | Gap to best (occ / skill) | Build, 4 thr | ≤ 15 min | Eligible now |
|---|---:|---:|---:|---:|:---:|:---:|
| e5-small qint8, `labels_desc` | 61.7 | 74.7 | 1.0 / 0.0 | 7.9 min | yes | yes |
| e5-small fp32, `labels_desc` | 62.7 | 73.3 | 0.0 / 1.4 | 15.0 min | yes (borderline) | yes |
| e5-small fp32, `labels` | 60.3 | 73.3 | 2.4 / 1.4 | 9.1 min | yes | yes |
| e5-base fp32 / qint8 | pending | pending | – | 45.9 / 19.8 min | **no** | no |
| bge-m3 fp32 | pending | pending | – | 166.9 min | **no** | no |

What is already decided by the measurements:

- **The time limit alone excludes e5-base and bge-m3** at 4 threads in every variant (only
  e5-base qint8 at 8 threads, 11.9 min, would pass). Their quality runs cannot make them the
  winner; they decide only between **(a) e5-small** (if its hybrid is within 3 points of theirs)
  and **(b) the fallback**: ship pre-computed vectors of the better model as a release asset
  (STATUS Q16) and pay its query-time cost in the API process (bge-m3: 58 / 109 ms per query and
  ≈ 1.6 GB RSS; e5-base fp32: 24 / 45 ms, 1.5 GB; e5-small fp32: 9.5 / 16 ms, 0.9 GB).
- **Provisional winner: `intfloat/multilingual-e5-small`**, revision `614241f6…`, dense
  documents `labels_desc`. fp32 is the portable default (15.0 min estimated at 4 threads, which
  sits exactly on the limit, 11.8 min measured on the slightly shorter bench documents, 8.1 min at
  8 threads). qint8 for CPUs with AVX-512 VNNI (7.9 min, no measurable quality loss). On x86 CPUs
  *without* VNNI, ONNX Runtime's U8S8 kernels can saturate and lose accuracy
  ([ONNX Runtime quantization docs](https://onnxruntime.ai/docs/performance/model-optimizations/quantization.html):
  "This is not needed on machines supporting VNNI"), so qint8 must stay a `HW_PROFILE` option
  gated on the CPU flag, as ADR-008 already says. This was not measured here (the reference CPU
  has VNNI).
- **Still open:** whether e5-base or bge-m3 beats the e5-small hybrid by more than 3 points.
  If it does, the rule's fallback applies (case b), and the user decides whether the gain is
  worth shipping vectors and the slower, heavier query path.

Consequences to carry into ADR-008, ADR-004 and DESIGN §6 when the verdict is final (proposals,
not yet applied there):

1. **Fit the fusion, do not fix it at 1:1.** Equal-weight RRF lost 10 hit@5 points on Q-occ
   against dense alone. R1 already fits the grade thresholds on a dev split; it should fit the
   RRF list weights there as well (dense-only included as a candidate), and report them on the
   held-out half. Never fit them on the F4 eval set.
2. **Ingestion embeds with 8 threads** (1.4–1.85× faster; at ingest time nothing else runs); query
   time stays at 4.
3. **The dense skill document is `labels_desc`** (Q21); BM25-hu keeps the description too (no
   significant difference to labels-only: Q-skill 0.0 [−7.3, +7.3]); stemming stays on.

## 5. Pending runs (for the orchestrator)

Run one at a time, in the background, with nothing else CPU-heavy running (no LLM spike at the
same time). The query embeddings and all speed samples of these models are already cached, so
only the document index is missing. Use 8 threads: these builds only feed the quality numbers;
the decision uses the 4-thread estimate above, and the thread count does not change the
vectors beyond float rounding.

```bash
export PATH="/c/Users/demet/AppData/Local/Microsoft/WinGet/Links:$PATH" PYTHONIOENCODING=utf-8
E1="uv run --no-project --python 3.12 --with onnxruntime==1.32.0 --with tokenizers==0.23.3 \
  --with numpy==2.5.5 --with psutil==7.2.2 --with PyStemmer==3.2.1 --with bm25s==0.3.17"
# 1. e5-base fp32: ≈ 20–24 min at 8 threads, peak RAM ≈ 2.5 GB, cache 52 MB
$E1 python -u spikes/embedding-retrieval/embed.py index --model e5-base-fp32 --config labels_desc --threads 8
# 2. bge-m3 fp32: ≈ 80–100 min at 8 threads, peak RAM ≈ 3 GB, cache 70 MB
$E1 python -u spikes/embedding-retrieval/embed.py index --model bge-m3-fp32 --config labels_desc --threads 8
# 3. metrics, verdict and tables from the caches (≈ 30 s, no embedding)
$E1 python spikes/embedding-retrieval/evaluate.py
$E1 python spikes/embedding-retrieval/report.py
```

Each `index` run is resumable: if it stops (Ctrl+C, reboot), the same command continues from the
last finished chunk of 1 024 documents; exit code 0 = complete, 3 = stopped early. Durations are
the bench-document share (≈ 94 % of the prod tokens) of the 8-thread estimates, minus the
estimator's observed 9–21 % excess. Disk: < 0.2 GB in `data/index/e1/` in total.

Conditional follow-ups (only if the pending runs change the picture):

- e5-base or bge-m3 hybrid > 3 points better: run the same model with `--config labels`
  (bge-m3 ≈ 60 min at 8 threads) for the Q21 comparison on that model, and e5-base qint8
  `labels_desc` (≈ 11 min at 8 threads) to see whether a quantised e5-base fits the limit with
  8-thread ingestion.
- After the runs, `evaluate.py` rewrites `results.json` and the verdict (`decision_adr008`,
  `status` becomes `final`); §1–§4 of this README then need the new rows and the final verdict.

## 6. Weak points and caveats

- **Small, synthetic-by-construction benchmarks.** Q-occ and Q-skill-alt use ESCO's own synonyms
  as queries: one short title or phrase, never a job ad. That favours dense retrieval and
  penalises BM25 (the synonym is not in the index by the leakage rule), so the size of the
  hybrid penalty on occupations is probably overstated for real queries. Q-skill-cv is realistic
  but has n = 50 (intervals ±13–14 points): it can show large effects only.
- **One author.** The 50 CV phrases and their gold URIs were written by one person (this agent)
  without a second labeller; some gold sets admit near-duplicates, others may miss one. The
  per-phrase ranks in `results.json` make every judgement inspectable.
- **The 15-minute limit is met by a hair** for e5-small fp32 at 4 threads (15.0 estimated, 11.8
  measured on bench documents). A slower reviewer laptop will exceed it; 8-thread ingestion or
  qint8 (with the VNNI gate) gives a 2× margin.
- **The hybrid as specified is not the best retriever measured** (dense alone wins on Q-occ, and
  the exploratory dense-weighted fusion wins on Q-skill). The decision rule still compares
  hybrids, as ADR-008 says; the fusion weights belong to R1 (§4, consequence 1).
- **Exact search.** Dense ranking uses exact NumPy cosine; Qdrant's HNSW is approximate. At
  17 k points with default parameters the recall loss should be negligible, but it is not
  measured here.
- **Speed on Windows without Docker.** In the product the embedder runs in a Linux container
  under WSL2; ORT thread scheduling and the memory limit differ. The `calibrate` step (DESIGN
  §16.3) should re-measure docs/s inside the container.

## Reproduce (repo root, Git Bash; no project dependencies)

```bash
export PATH="/c/Users/demet/AppData/Local/Microsoft/WinGet/Links:$PATH" PYTHONIOENCODING=utf-8
E1="uv run --no-project --python 3.12 --with onnxruntime==1.32.0 --with tokenizers==0.23.3 \
  --with numpy==2.5.5 --with psutil==7.2.2 --with PyStemmer==3.2.1 --with bm25s==0.3.17 \
  --with huggingface_hub==2.7.0"
$E1 python spikes/embedding-retrieval/download_models.py            # pinned revisions, sha256
$E1 python spikes/embedding-retrieval/build_bench.py                # benchmarks (exit 0 = checks pass)
$E1 python spikes/embedding-retrieval/embed.py index   --model e5-small-fp32 --config labels_desc
$E1 python spikes/embedding-retrieval/embed.py queries --model e5-small-fp32
$E1 python spikes/embedding-retrieval/embed.py sample  --model e5-small-fp32 --config labels_desc --variant prod
$E1 python spikes/embedding-retrieval/evaluate.py                   # → results.json (no embedding)
$E1 python spikes/embedding-retrieval/report.py                     # Markdown tables
```

`embed.py index` is resumable (chunks of 1 024 documents in `data/index/e1/<model>/bench-<config>/`);
`--max-seconds N` stops cleanly after a chunk. Stop a running build with Ctrl+C or by ending the
`python.exe` whose command line contains `embed.py` (killing `uv` does not stop the child on
Windows, see E0 trap 3); at most the current chunk is lost.
