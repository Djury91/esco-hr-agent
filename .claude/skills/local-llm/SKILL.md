---
name: local-llm
description: How this repo calls the local LLM through Ollama on CPU, gets structured output, uses the mock LLM, and fails closed (timeouts, unavailable model, malformed output). Use whenever code calls a model or an embedding model, or a test needs a fake one.
---

# Local LLM

> **Status:** rules are fixed below. The pinned model tags, digests and verified client
> snippets are added in phase F1 after the model spikes.

## Rules

- **One interface, several backends.** Code depends on a small `LLM` protocol (e.g.
  `generate_structured(prompt, schema) -> model`, `generate_text(prompt) -> str`), never on a
  vendor client directly. Backends: `ollama` (real) and `mock` (deterministic, scripted per
  test). Selected by `LLM_BACKEND`.
- **Structured output first.** Every decision the graph takes from the model (route label,
  extracted skills, plan) comes back as JSON validated by a Pydantic schema. Small models are
  unreliable at native tool calling; we do not depend on it.
- **Validate, then fall back.** Malformed or schema-invalid output gets at most one repair
  attempt, then the node takes its safe fallback route and records why in the trace.
- **Fail closed.** If the model is unreachable or times out, the user sees an honest
  "temporarily unavailable" message. Never return invented text, and never let the mock
  backend run outside tests and demo mode.
- **Determinism:** temperature 0 and a fixed seed for everything evaluated. Record the model
  tag and digest with every eval and load-test run.
- **Budget the context.** CPU prefill is slow: keep prompts short, pass only the top
  reranked chunks, and cap `num_ctx`. Count prompt and output tokens per call in the trace.
- **Prompts are versioned files** (`prompts/<name>.v1.md`). Change a prompt by adding a new
  version; eval runs record which version ran.
- **Hungarian output:** prompts state the answer language explicitly. Hungarian quality is a
  measured model-selection criterion, not an assumption.

## CPU facts to remember

- Decode speed is bound by memory bandwidth: every generated token reads all the weights.
- Prefill (reading the prompt) is compute-bound and often dominates in RAG, because the
  retrieved context is long.
- Requests to one Ollama instance queue; concurrency raises latency, not throughput.
