# Spike L2: LLM speed on the reference CPU

**Question.** How fast do the three candidate 4B models prefill and decode Hungarian text on the
reference machine, how long do they take to load, how much RAM do they use, and do 8 threads or
two parallel decode streams help? The numbers seed DESIGN §9/§12, ADR-012's `calibrate` and the
ADR-007 decision rule (together with L1, [`../llm-hu-quality/`](../llm-hu-quality/)).

Protocol: [`../README.md`](../README.md), section L2. Run 2026-12-12, 15:28–17:55 UTC.

## Hardware and software profile (recorded in every `results/<model>.json` → `profile`)

| Item | Value |
|---|---|
| CPU | Intel Core i7-1165G7, 4 cores / 8 threads, 2.8 GHz base; AVX2, AVX-512 F/BW, AVX-512 VNNI (`/proc/cpuinfo` in the container) |
| RAM / OS | 16 GB; Windows 11 Pro 10.0.26300; on AC power |
| Docker | Docker Desktop, engine 27.2.0, WSL2 kernel 5.15.153.1; VM: 8 CPUs, 9.72 GiB (`.wslconfig` `memory=10GB`) |
| Container | `ollama/ollama:0.40.21` @ `sha256:8079c3b9ed3c128e1eb2f5f59157f5ad895b7050eb8a9fcd4c06f496b282c3fd` (5.14 GB unpacked); `--cpus 8`, no memory limit, port `127.0.0.1:11434` only; models in the **named volume** `esco-ollama-models` (ext4 inside the WSL2 disk, not a 9p bind mount); `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_KEEP_ALIVE=-1`, `OLLAMA_NUM_PARALLEL=1` (2 in the parallel part) |
| Backend | `libggml-cpu-icelake.so` (log: `AVX512 = 1, AVX512_VNNI = 1`), CPU only |
| Options | `num_ctx=4096`, `num_thread=4` (8 once), `temperature=0`, `seed=42`, `think=false` for thinking-capable models, `keep_alive=-1` |

`ollama/ollama:0.40.22` appeared on 2026-12-11; we kept the pinned 0.40.21.

## Models (tag, full digest, from `/api/tags` and `/api/show`)

| Tag | Full digest | File | Params | Runner | Notes |
|---|---|---:|---:|---|---|
| `qwen3.5:4b-q4_K_M` | `d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04` | 3.32 GB | 4.2 B | llamacpp | 2.65 GB text weights + 0.68 GB vision projector; thinking capable (off) |
| `gemma3:4b-it-q4_K_M` | `68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7` | 3.35 GB | 3.9 B | llamacpp | 2.50 GB text + 0.85 GB vision projector |
| `qwen3:4b-instruct-2507-q4_K_M` | `0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0` | 2.50 GB | 4.0 B | ggml | text only; Ollama lists `thinking`, sent `think=false` |
| `qwen3.5:2b-q4_K_M` | `1e2d21a4f03ab9e4a9c1976a4b7e88f21de61d65f2c5485d8fde8942be73f1e7` | 1.95 GB | 1.9 B | llamacpp | low-profile sibling (STATUS Q53), L2 single only; vision + thinking capable (off); pulled in 346 s |

## Method

`speed.py` per model (`/api/generate`, speeds from Ollama's own counters, not wall time):
first request after the pull (load time), warm-up, **prefill** on the same Hungarian text for
every model (ESCO v1.2.1 `hu` occupation descriptions, fixed seed, `fixtures/esco_hu_text.txt`)
cut at 820 / 3 300 / 6 600 characters, `num_predict=1`, 3 repeats with a unique first sentence
(no prompt cache), median of `prompt_eval_count / prompt_eval_duration`; **prefix cache**: two
calls sharing a ~800-token prefix; **decode**: `num_predict=256` on a prompt that never stops
early, 3 repeats (all reached 256 tokens); **8 threads**: each size once plus one decode;
**parallel**: page cache dropped in the WSL VM (`drop_caches`), container restarted with
`OLLAMA_NUM_PARALLEL=2`, cold load, one stream, two simultaneous streams ×2, and one decode
stream while another request prefills ~2k tokens. `report.py` prints the table below.

## Results (reference machine above; baseline = DESIGN §9 prior: prefill 40 tok/s, decode 9 tok/s)

| Model | Prompt tokens for the same text (256 / 1k / 2k bucket) | Prefill tok/s (median) | Decode tok/s (median of 3) | 8 threads: prefill 2k / decode | Load warm / cold | RAM after cold load (docker stats) / Ollama size |
|---|---|---|---|---|---|---|
| qwen3.5:4b | 308 / 1 113 / 2 138 | 29.5 / 29.6 / 30.0 | 7.74 | 31.3 (+4 %) / 6.81 (−12 %) | 37.0 s¹ / 15.2 s | 3.91 GiB / 3.42 GB |
| gemma3:4b | 296 / 1 097 / 2 129 | 36.7 / 36.0 / 35.6 | 8.81 | 37.0 (+4 %) / 7.94 (−10 %) | 8.8 s / 13.8 s | 4.06 GiB / 3.29 GB |
| qwen3:4b-instruct-2507 | 410 / 1 486 / 2 908 | 39.0 / 43.8 / 39.5 | 11.03 | 46.1 (+17 %) / 10.86 (−2 %) | –² / 19.5 s | 3.77 GiB / 3.88 GB |
| qwen3.5:2b (Q53) | 308 / 1 113 / 2 138 | 126.6 / 122.0 / 120.5 | 21.37 | 155.7 (+29 %) / 23.78 (+11 %) | 7.6 s / –⁴ | –⁴ / 1.63 GB |

| Model | Prefix cache: 1st → 2nd call (same 800-token prefix) | `NUM_PARALLEL=2`: one stream | two streams, each / aggregate | decode while another request prefills |
|---|---|---|---|---|
| qwen3.5:4b | 35.8 s → 17.4 s (−51 %) | 6.81 (−12 % vs 7.74) | 4.4–4.5 / 8.88 (+15 %) | 3.78 tok/s |
| gemma3:4b | 29.9 s → 15.9 s (−47 %) | 8.63 (−2 %) | 5.0–5.2 / 10.19 (+16 %) | 3.95 tok/s |
| qwen3:4b-instruct-2507 | 31.3 s → 7.6 s (−76 %) | 6.64 (−40 %)³ | 6.0–6.4 / 12.37 (+12 %) | 2.52 tok/s |

¹ The first load after the pull ran while two other models were still downloading (page cache
churn); the cold load after `drop_caches` (15.2 s) is the representative number.
² The model was already loaded when its clean single-stream run started; use the cold load.
³ Measured once; the direction is the same for all three models.
⁴ Q53 asked for L2 single only: no `drop_caches` cold load and no parallel part. The warm load
(7.6 s) came right after the pull; `docker stats` then showed 3.94 GiB, which includes page cache
of earlier models and is not comparable. The Ollama size is from `/api/ps` after the L1 runs.

**qwen3.5:2b vs qwen3.5:4b** (same tokenizer, same profile, same day class, Defender idle):
prefill **4.0×** faster (120.5 vs 30.0 tok/s at 2k), decode **2.8×** faster (21.4 vs 7.7 tok/s);
8 threads help it in both phases (+29 % / +11 %), unlike the 4B models. L1 quality of this model:
see the L1 README (it is not a full ADR-007 candidate: only the A and B cases ran).

**Tokenizer effect.** For the same Hungarian text qwen3-instruct needs **36 % more tokens**
than gemma3 (2 908 vs 2 129). Per wall-clock second of Hungarian prefill: gemma3 59.8 s,
qwen3.5 71.3 s, qwen3-instruct 73.6 s for the 6 600-character text. qwen3-instruct's faster
token rate is partly eaten by its tokenizer; decode (≈ 25 % faster than gemma3) is what makes
it the fastest model on our routes (route estimate in the L1 README).

**Run conditions and repeat.** Windows Defender (`MsMpEng`) used about one core during the first
qwen3-instruct single-stream run (prefill 20–30 tok/s, spread up to 25 %). That run is kept in
the results file as `single_run1_defender_active`; the table uses the repeat with Defender idle
(< 7 % CPU, checked before and during). qwen3.5 and gemma3 ran with a spread under 3 %.
No download ran during any L2 part.

## What this decides (input for ADR-007, ADR-012, DESIGN §9/§12)

- **`num_thread=4`** (physical cores): 8 threads gain 4–17 % prefill but lose 2–12 % decode,
  and decode dominates our calls.
- **`OLLAMA_NUM_PARALLEL=1`** for the `default` profile: two streams raise aggregate decode by
  only 12–16 % while every single request decodes 2–40 % slower and a concurrent long prefill
  halves the other stream's decode. Batching does not pay on 4 cores; requests should queue.
- **Prefix cache works** (−47 % to −76 % prefill time for a shared 800-token prefix):
  stable system prompts first (DESIGN §8, O2) are worth keeping. Ollama still reports the full
  `prompt_eval_count` for a cached prefix, so token counts in traces are not reduced by caching.
- **Calibration values** (per model): prefill ≈ 30 / 36 / 40 tok/s and decode ≈ 7.7 / 8.8 /
  11.0 tok/s for qwen3.5 / gemma3 / qwen3-instruct; the DESIGN §9 prior (40 / 9) was right for
  qwen3-instruct and optimistic for the other two. The ADR-012 formula with these speeds and the
  L1 token counts predicts the summed L1 call time within 3 % for qwen3.5 (L1 ran clean); see the
  L1 README.
- **Cold load 14–20 s** from the named volume: `ollama-init` should warm the model before
  `/ready` turns true.

## Files and commands

- `ollama_lib.py` (Docker, API, hardware profile), `speed.py` (parts `pull`, `single`,
  `parallel`, `rm`, `summary`), `pipeline.py` (resumable driver, writes `PROGRESS.md`),
  `report.py` (table), `fixtures/esco_hu_text.txt` (an extract of ESCO v1.2.1 Hungarian
  occupation descriptions; this spike uses the ESCO classification of the European Commission,
  reuse under Decision 2011/833/EU, see S1), `results/<model>.json` (raw counters and profile),
  `results/summary.json`.

```
export PATH="$HOME/AppData/Local/Microsoft/WinGet/Links:$PATH" PYTHONIOENCODING=utf-8
uv run --no-project --with httpx --with pydantic python spikes/llm-speed/pipeline.py status
uv run --no-project --with httpx --with pydantic python spikes/llm-speed/pipeline.py next
cd spikes/llm-speed && uv run --no-project --with httpx python report.py
```
