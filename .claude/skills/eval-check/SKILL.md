---
name: eval-check
description: How to measure whether a change (prompt, model, retrieval, reranker, graph route) made the system better or worse, using the gold-labelled eval set, the oracle self-check and baselines. Use before and after any change that can affect answer quality.
---

# Eval check

> **Status:** the method is fixed below; commands are added in phase F4 when the harness exists.

## Method

1. **Oracle first.** Run the harness with the oracle backend (it returns the gold answers). It
   must score 100%; otherwise the harness or the gold data is wrong, not the system.
2. **Baseline run** on the current `main` with the same configuration you will change.
3. **Change one thing.** One variable per comparison (prompt version, model, top-k, reranker
   on/off, route).
4. **Candidate run**, same seed, same model digest, same hardware.
5. **Compare per category**, not only the total. A gain in one category that hides a loss in
   another (e.g. injection or out-of-scope) is a regression.

## Layers to measure separately

| Layer | Metric | Needs the LLM |
|---|---|---|
| Router | accuracy against the gold route | yes (or mock for logic) |
| Retrieval | hit@k, MRR against gold ESCO URIs | no |
| Skill extraction / normalisation | precision, recall against gold URIs | yes |
| Skill gap (tool) | exact match | no |
| Answer | citation validity, faithfulness, correctness | yes |
| Safety | injection resistance, PII leakage, refusal on out-of-scope | yes |

## Rules

- Gold labels are URIs and sets, so scoring is mostly exact. Where a judge model is used,
  report its known weakness (small local judge) and spot-check its verdicts by hand.
- Eval questions never appear in few-shot examples or test fixtures (leakage guard test).
- Writing new gold data often reveals data bugs; record them as findings, not as model errors.
- Never change a threshold or a gold label to make a run look better.
