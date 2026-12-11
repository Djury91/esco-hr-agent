---
name: load-testing
description: How the load test, the hardware calibration and the hardware profile work, so that latency numbers are reproducible and interpretable on other machines. Use when running, changing or reporting the load test or any latency measurement.
---

# Load testing

> **Status:** the method is fixed below; scripts and commands are added in phase F4.

## Separate work from speed

- **Work metrics** are the same on every machine: LLM calls, prompt tokens and output tokens
  per request, retrieval and rerank calls per request. Report them per route.
- **Speed metrics** depend on the hardware: prefill tokens/s, decode tokens/s, embedding and
  rerank throughput. The calibration step measures them.
- Expected latency ≈ Σ over LLM calls (prompt_tokens / prefill_tps + output_tokens /
  decode_tps) + retrieval + overhead. Report the prediction next to the measurement.

## Hardware profile (recorded with every run)

CPU model, physical and logical cores, RAM, AVX2 / AVX-512, Docker memory limit, OS, model tag
and digest, quantisation, `num_ctx`, `num_thread`, Ollama parallelism setting, commit SHA.

## Run matrix

- Backends: **mock LLM** (isolates retrieval, graph and API overhead; the full 200 queries) and
  **real LLM** (50 queries by default; print the estimated duration before starting).
- Concurrency: 1, 2, 4 (8 only with the mock).
- Cache: off and on, when a cache exists.

## Report

p50 / p95 / p99 latency, throughput, error rate, time to first token, per-node time share
from the trace, prefill vs decode split, queueing under concurrency. Name the bottleneck with
evidence and give one or two optimisations with their expected effect, then measure them if
time allows. Always state the reference machine and how to translate the numbers with
`calibrate`.
