# Spike S2: LangGraph semantics the design relies on

**Question.** Do fan-out, join, interrupt/resume and a node-invoked subgraph behave the way
`docs/DESIGN.md` assumes, in the version we pin?

**Run:** 2026-12-11, reference laptop, `langgraph==1.3.2` (latest on PyPI, released
2026-12-10), `langgraph-checkpoint==4.3.2`, Python 3.12, no LLM.
`uv run --no-project --with langgraph==1.3.2 python spikes/langgraph-semantics/check_semantics.py`

| # | Check | Result |
|---|---|---|
| 1 | `interrupt()` in a node pauses the run; payload comes back in `result["__interrupt__"]`; `get_state().next == ("select",)` | as expected |
| 2 | On `Command(resume=…)` the interrupted node **re-runs from its first line** (body executed 2×) | as expected: code before `interrupt()` must be cheap, deterministic and side-effect free |
| 3 | `Send` fan-out to one node ×3, merged by a custom reducer (dedupe by `cv_id`, sort by score desc then `cv_id`) | `[cv2 0.9, cv1 0.5, cv3 0.5]`: deterministic |
| 4 | Conditional edge from the fan-out node to the next node: next node runs **once**, not once per branch | ran once |
| 5 | Visited order | `resolve, select:b, assess×3, interview, compose` |
| 6 | Subgraph with a bounded retry loop (`attempts ≥ 2 → END`), invoked inside a node | stops after 2 attempts |
| 7 | `stream(..., subgraphs=True)`: a subgraph invoked inside a node function appears under the parent node's namespace | namespaces `(root)`, `resolve` |

**Consequences for the design**

- `select_occupation` and `approve_and_send` put `interrupt()` first and do the side effect
  (sending) only after it returns; the send tool is idempotent by draft hash anyway.
- The join after `assess_candidate` needs no extra node: the reducer merges, the next node runs
  once.
- The UI can show RAG-subgraph steps live through `subgraphs=True` streaming.

Re-run this spike whenever the LangGraph pin changes.
