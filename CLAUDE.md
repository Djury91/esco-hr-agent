# ESCO HR assistant: guide for coding agents

An agentic RAG chatbot prototype (LangGraph) for small companies without an HR specialist. It
maps a free-text job description to ESCO occupations and skills, matches synthetic CVs against
them (skill gap), and prepares interviews (questions, time slots, an invitation draft that needs
human approval). Local open-source LLM, **CPU only**, no paid APIs. Built for a take-home
assignment; the design is in `docs/DESIGN.md` (Hungarian), decisions in `docs/adr/`.

@.claude/PRINCIPLES.md

## Hard constraints

- **No paid APIs.** The LLM runs locally through Ollama. The reference machine has no GPU
  (4 cores, 16 GB RAM); design for that.
- **Mock LLM by default.** Every test and CI run works without a model (`LLM_BACKEND=mock`).
  Real-model runs (`poe test-llm`, eval, load test) are slow; only one may run at a time.
- **Verify library APIs against the installed version** (LangGraph changes fast). Read the
  installed package source or run it; never trust memory for a signature.
- **Synthetic CVs only.** Never add real personal data to the repo.
- `private/` is personal material: never read it for code work, never stage it, never commit it.

## Languages

| English | Hungarian |
|---|---|
| Code, comments, docstrings, identifiers | ESCO texts (`hu` locale), UI, chatbot answers, prompts' output language |
| This file, `.claude/` (agents, skills, principles) | `docs/` (DESIGN, ADRs, task cards, STATUS), README |
| | Synthetic CVs, eval questions, commit messages |

## How work is organised

The main session is the **orchestrator**. It gives an agent from `.claude/agents/` the work that
pays for a separate context: an M card, the tests of a guarantee card, the review of a package, a
long measurement. It does S cards, the fixes after a review and single-file work itself, under the
same rules (tests first, `poe check` green, a log entry in the card).

At most **two agents run at the same time** (STATUS Q114), each on its own package, in its own git
worktree and branch, on cards that do not depend on each other and share no source file. While the
orchestrator checks one card, the next independent card may already run. Every result is checked
before its card counts as a dependency of another one. One at a time, with nothing else running:
real-model runs and measurements (T-29, T-37, T-44, T-47). One at a time, because the CPU is the
limit (STATUS Q116): the full `poe check`, Docker builds, index builds and mutation runs. While a
second agent works, an agent runs only the tests of its card, ruff and mypy, and the orchestrator
runs the full check before the commit. One at a time: merges into `main`; the other branch is
rebased after each. Only the orchestrator edits `docs/STATUS.md`. A test that fails
while two checks run is repeated alone before it counts as a failure or as fine. Agents never start
other agents and never talk to each other: they hand over through files.

Phases, each ending with the user's approval: **F0** foundations → **F1** design
(`docs/DESIGN.md`, ADRs) → **F2** task cards (`docs/tasks/`) → **F3** implementation in work
packages of 1–4 cards (`docs/tasks/README.md`): test-engineer (only for the 13 guarantee cards, type
`normál`; for `solo` cards whoever implements writes the tests first) → implementation, card by card → one
code-reviewer per package → **F4** eval and load test → **F5** README.

Git: one branch and one PR per phase or work package (`feat/…`, `fix/…`, `docs/…`), never commit to
`main` directly; squash-merge when `poe check` is green. Commit messages in Hungarian,
conventional style with a scope: `feat(rag): …`.

## Commands

| Command | Notes |
|---|---|
| `uv run poe check` | Lint, format check, mypy (strict), tests. **Done means this is green.** |
| `uv run poe test` | Tests with the mock LLM |
| `uv run poe test-llm` | Tests against the real local model (slow, one at a time) |
| `uv run poe test-manual` | Tests marked `embed`, `docker` or `network` (need the embedder file, Docker or internet) |
| `uv run poe ingest fetch` / `check` | `fetch` downloads the pinned ESCO release into `data/raw/esco/<release>/` (resumable, about 28 min, `--limit N` for a smoke run); `check` verifies a raw folder offline and writes nothing |
| `uv run poe ingest snapshot --raw data/raw/esco/v1.2.1` | checks the raw folder, normalises it and writes `data/snapshot/` (about 15 s); a failed run leaves the earlier snapshot untouched; compare `content_sha256`, not the gzip hash |
| `uv run poe ingest` (`all`, or `catalogue` / `lexical` / `dense`, or `all --stage X`) | builds from `data/snapshot/` into `data/index/`: the SQLite catalogue, four BM25 files, the Qdrant collection (`QDRANT_URL`, default `127.0.0.1:6333`), then `manifest.json`. About 9 minutes the first time, 6 s when nothing changed. Idempotent: a finished stage is skipped, a cut run continues; `dense` re-embeds only records whose `content_hash` is not stored. Checks the model file's SHA-256 first (`--download-model` fetches it, at most 3 tries). Exit 2 and a Hungarian message on a bad snapshot, a missing Qdrant or model file, a full disk |
| `uv run poe measure-memory` | First full start (needs `docker compose -f compose.yaml -f compose.dev.yaml up` running: it reads the model digest on `127.0.0.1:11434` and stops with exit 2 when it cannot, or when the digest is not the pinned one): a memory snapshot after the start and samples under one real-model request, written to `docs/measurements/memory-first-start.md` with the hardware profile, the memory per container and the verdict of DESIGN 12.2. Asks before it starts (`--yes` skips the question), takes the one real-model run lock, stops below 1.5 GB free Windows memory or at 90% commit. Exit 1 and no verdict when the load did not run to its end. About 5–10 minutes; the machine must be idle |
| `docker compose run --build --rm ingest`, then `docker compose up --build` | The whole product with the real model (`ollama-init` pulls the pinned model and checks its digest). `ingest` runs once and fills `./data/index` and the Qdrant volume; `api` loads the indexes at start. Ports on `127.0.0.1` only: API 8000, UI 8501 |
| `docker compose -f compose.mock.yaml run --build --rm ingest`, then `docker compose -f compose.mock.yaml up --build` | The same without Ollama: `LLM_BACKEND=mock`, `APP_MODE=loadtest`, real search. Do not combine it with `compose.dev.yaml` |
| `docker compose -f compose.yaml -f compose.dev.yaml up -d ollama qdrant` | Opens Ollama (11434) and Qdrant (6333) to the host, on `127.0.0.1`, for `poe test-llm`, `ingest`, `calibrate`, `eval-retrieval` |
| `uv run poe calibrate` | measures prefill and decode token/s and embedding doc/s on the real model (a fixed series of about 3 minutes, medians of 3) and writes `data/index/calibration.json` with the hardware profile and the model digest; the time limit of every model call reads it when the digest matches. Needs the stack (`compose.dev.yaml` opens Ollama on `127.0.0.1:11434`). Takes the run lock and obeys the memory guard; with the mock backend or no model it writes nothing and exits 2 |
| `uv run poe loadtest` | the load client: sends the fixed request mix (40% `job_profile`, 30% `cv_match` with 3 CVs, 15% `cv_skills`, 10% `interview_prep` with the client's own approval, 5% `out_of_scope`) over HTTP to a running API (`--base-url`, default `127.0.0.1:8000`; `--requests`, default 200 on a mock backend and 50 on a real one; `--concurrency`; `--seed`; `--timeout`; `--run-id`). It reads `/ready` to know the backend, prints the estimated time before a real-model run, takes the run lock and obeys the memory guard for the real model only, and writes `requests.jsonl`, `run.json` (hardware profile, options, seed, mix, the stack settings it read, the fingerprint of the planned requests) and `summary.json` under `data/index/loadtest/<run id>/`. An error of one request is a record, never the end of the run. A run is resumable (T-46, STATUS Q141): with the same `--run-id` the same command continues with the next request and never repeats a finished one (refused, exit 2, if the requests or the stack settings changed: STATUS Q146); a real-model part ends before `--part-seconds` (default 540, 0 = no limit) with exit code 3. Mock backend first: `docker compose -f compose.mock.yaml up`; the real-model runs are T-47's, one at a time |
| `uv run poe loadtest-matrix` | the load-test matrix of DESIGN 16.1 (T1, T3 to T7 and the controls K1 before T6 and K2 after T7, which are the baseline of the switches, STATUS Q159; T2 is optional and not built): without a row it prints the plan with the estimated time of every row (180 real-model requests, about 5 h 25 min); `uv run poe loadtest-matrix T3 --base-url http://127.0.0.1:8000` runs one row, its runs in order, through `ResumableRun`: **a real-model part ends before `--part-seconds` (default 540) are over with exit code 3, and the same command continues with the next request; a finished request is never repeated**, a cut one runs again. It refuses a row whose backend or stack settings are not the ones the row needs, or cannot be read: `EXTRACTION_CACHE` and `USE_MMAP` from the `stack` field of `/ready`, `LLAMA_ARG_CACHE_RAM` from the Ollama container (`docker inspect`); never from this process (STATUS Q146). Start the stack for a real row with `compose.loadtest.yaml`, which needs all three, e.g. `EXTRACTION_CACHE=off USE_MMAP=false LLAMA_ARG_CACHE_RAM=1024 docker compose -f compose.yaml -f compose.dev.yaml -f compose.loadtest.yaml up -d --force-recreate ollama api` (T-47 recreates Ollama before T3, K1, T6, T7 and K2). K1, T6, T7 and K2 are the first 10 requests of the 50 of T3 (same `--seed`). A real-model run takes the run lock and the memory guard, writes `memory.jsonl` snapshots beside `requests.jsonl`; T-47 runs the real rows, one at a time |
| `uv run poe loadtest-report` | writes `docs/measurements/loadtest.md` (Hungarian) from `data/index/loadtest/`: p50/p95/p99 per route, throughput, error rate, the estimate (from `calibration.json` and the T1 mock run, labelled as an estimate) beside the measurement, the bottleneck with its evidence, O1/O2/O5 expected and measured, memory and the 12.2 verdict, and the proposal of the two switches; every run section carries the hardware profile hash, the model digest, the stack settings and the baseline with whether the comparison holds (same planned requests, same hardware profile apart from the switched settings, the stack of its row; a folder whose `run.json` is not that matrix run is left out and named). Writes nothing if no run is there |
| `uv run poe loadtest-switches` | prints the proposal of the two open switches decided by code from the measured runs (ADR-012: cache RAM 1024 if the mean time of the same 10 requests falls by at least 15% against the controls K1 and K2 (STATUS Q159) and Windows free memory stays above 1.5 GB and the commit below 90%; `use_mmap` if the decode slows by at most 5% and the container uses at least 1 GiB less); it changes no setting, the orchestrator approves the change |
| `uv run poe warm-cache` | extracts the skills of the six demo CVs into the durable cache (about 2 minutes per CV with the real model; cached CVs are skipped, a cut run goes on with the next, a failed CV is reported and exits 1). `LLM_BACKEND=mock APP_MODE=demo` warms it with the demo mock (its own digest); any other mock mode skips and exits 0. In Docker: `docker compose run --build --rm warm-cache` |
| `uv run poe eval --run <id> [--categories A,B] [--backend ollama\|mock\|oracle]`; `uv run poe eval report --run-set <s> --runs a,b,c [--baseline-run x \| --first-measurement]` | `report` writes the Hungarian report with Wilson intervals and baselines to `eval/results/<s>/report.md` and the sheet for the human scoring beside it, `mintalap.md` (exit 2 and neither file when a metric has no baseline). The run: runs the 16 eval questions through the API (the stack must be up, with `EXTRACTION_CACHE=off`) in resumable parts and writes the raw result of each question to `eval/results/<id>/<qid>.json` and `run.json`. A real-model run (`ollama`) takes the run lock and stops below the memory limit; a finished question is skipped on the next call, and a changed hardware profile or model digest stops the run. `mock` and `oracle` runs are marked "NEM mérés". E2 is skipped from Thursday. Exit 0 done, 1 an API error cut a question, 2 not started or stopped |
| `uv run poe eval plan`; `uv run poe eval status [--results-dir D]` | `plan` prints the runs of T-44 in their order (oracle, `base-1` to `base-3`, `qwen3`, retrieval), each cut into the parts `[A,B]`, `[C]`, `[D]`, `[E]`, `[F]` with its estimate (158 min, 190 with the 20% reserve); `status` reads `eval/results/`: the done and missing parts, the time left, a run whose `run.json` breaks the plan (extraction cache on, another temperature or seed, a taint) as invalid, the oracle gate (no real part before every rate of the oracle run is 100%) and the next command. Both only read; nothing runs a model |
| `uv run poe eval-retrieval [--results-dir D]` | measures the retrieval layer without a model on the held-out half of the R1 benchmarks (180 occupation and 100 skill queries in `eval/retrieval/`): five variants one variable at a time (`bm25_only`, `dense_only`, `rrf_1_1`, `weighted` = the deployed weights, `stemming_off`), hit@1/3/5 and MRR@10 with counts and Wilson intervals against the R1 baselines. Writes `eval/results/retrieval/report.md`. Needs the embedder file, `data/index` and Qdrant (`compose.dev.yaml`); no model, no run lock. Never refits a weight or a threshold. A query that equals a label of the product index is marked as a leak and not counted (on the product index that is every synonym query). Exit 0 done, 2 not started |

More commands (eval, loadtest) arrive with their phases; add them here.

On Windows set `PYTHONIOENCODING=utf-8` in the Bash tool. If it does not find `uv` or `gh`, run
`export PATH="$HOME/AppData/Local/Microsoft/WinGet/Links:/c/Program Files/GitHub CLI:$PATH"` first.

## Skills

| Skill | Use it when |
|---|---|
| `task-workflow` | Writing, picking up or closing a task card; writing a handoff |
| `verify` | Before you say a card or phase is done |
| `langgraph-patterns` | Writing or testing graph code (state, nodes, edges, subgraphs, interrupts) |
| `local-llm` | Calling the model, structured output, the mock LLM, timeouts, failure modes |
| `esco-data` | Downloading, parsing, chunking or citing ESCO data |
| `eval-check` | Changing a prompt, the model, retrieval or the graph, and you need to know if it got better |
| `load-testing` | Running or changing the load test, calibration or the hardware profile |

## Never

- Commit anything under `private/` or any `.env`; read or print `.env`.
- Loosen a test, a threshold or a validator to make a check or an eval question pass.
- Start a real-model run while another one is running.
- Name a former employer or an internal system anywhere in the repo.
