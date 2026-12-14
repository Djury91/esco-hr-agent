# Spike P1: does the summary of T-21 survive its own checker?

Question: how many sentences that `gemma3:4b-it-q4_K_M` writes for `summary.v1` are kept by the
citation checker (T-20, T-21), and are the kept ones true?

Measured on 2026-12-14 on the reference machine (`spikes/README.md`): Ollama 0.40.21 in Docker,
model digest `68ceab7e468a`, 4 threads, `num_ctx` 4096, temperature 0, seed 42. Facts, request and
checker are the product's own code on the real ESCO v1.2.1 catalogue. The candidates are invented;
no CV is used. The prompts were tuned on five occupations and checked on five others (held-out).

| Prompt | Case | Tuned on | Held-out | Mean time |
|---|---|---|---|---|
| `p1` (Q106, the first prompt) | job profile | 6 of 15 sentences kept | 8 of 14 | 29 s |
| `p3` (one sentence = one fact, longer example) | job profile | **24 of 24** | **23 of 23** | 23 s |
| `p3`, five occupations with a long description | job profile | – | 23 of 23 | 29 s |
| `p1` | `cv_match` | 12 of 18 | – | 32 s |
| `p2` (like `p3`, with a rule for candidates) | `cv_match` | 15 of 17 | 12 of 12 | 29 s |

**The times are too good.** The requests of a run share their system prompt, so the server reuses
its prefill. In the product another prompt runs in between. From the token counts (P1 means:
617 in / 174 out for `p1`, 772 / 123 for `p3`) and the speeds of L2 both prompts take 35–37 s; the
first call of the `p3` run took 31 s. `p3` is better, not faster.

Decision (STATUS Q107, Q108): `p3` is the prompt of the product, and the model writes nothing about
candidates.

## What the numbers do not show

**A kept sentence can be false.** The checker compares the numbers of a sentence with the cited
facts; it does not read who the number belongs to. With `p2`, 6 of the 27 kept `cv_match` sentences
are false or name the wrong candidate (read by one person), for example:

- "Az 15 jelölt 60%-a rendelkezik a 25 kötelező készségre vonatkozó megerősített bizonyítékokkal
  [2]." There were two candidates; one of them had 15 of 25 skills.
- "A Z jelölt 23-at, a B jelölt 10-et, a C jelölt 16-ot és a D jelölt 10-et találta meg a CV-ben
  [2, 4, 6, 8]." B had 23 and A had 5. There is no Z: the name comes from the example in the prompt.

In a job profile all numbers belong to one occupation, so they cannot be swapped between people.
The weakest profile was `könyvelő`: the first sentence of its description is over 300 characters,
so the description was in no fact and the model built one from skill names. 79 of 3039 occupations
were affected; `build_facts` now always keeps the first sentence. Measured after the fix on five such
occupations (`--long`): the first statement comes from the real description, also for `könyvelő`.

## Limits

Fifteen occupations and seven invented groups of candidates, one model, one run each. Whether a kept
sentence is true was judged by one reader. F4 measures it on the eval set.

The Hungarian is understandable but not always good: "Szintén kötelező a kiszámítása az adónak",
"a beteg állapotok diagnosztizálására … törekszenek". The model joins several skills into one
sentence more often than the prompt allows; the checker accepts it while every number is cited.

## Run it again

`uv run python spikes/summary-prompt/run.py p3` re-checks the stored replies (no model needed);
`--ask 400` asks the model for cases that are not stored yet, `--long` takes the long descriptions.
Raw replies: `results/`. The `cv_match` replies can only be re-checked: the code that made facts
about candidates is gone (it is in commit `be88ead`).
