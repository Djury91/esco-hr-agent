---
name: langgraph-patterns
description: The LangGraph conventions of this repo (state schema, node functions, conditional routing, Send fan-out, subgraphs, interrupts and checkpointing, streaming, testing with a fake model). Use when writing, reviewing or testing graph code.
---

# LangGraph patterns

> **Status:** conventions are fixed below. Verified code snippets are added in phase F1, once
> the LangGraph version is pinned (see `examples/`). Until then, verify every API against the
> installed package before using it.

## Conventions

- **State:** one typed state for the main graph, one for the RAG subgraph. Fields that several
  nodes append to (messages, trace events, citations) use an explicit reducer; every other
  field has exactly one writing node, documented in `docs/DESIGN.md`.
- **Nodes are pure functions of state:** they read state, call injected dependencies (LLM,
  retriever, tools) and **return a partial update**. Never mutate the incoming state.
- **Dependencies are injected** (built in one factory), so tests swap the LLM and the
  retriever for fakes without patching.
- **Routing functions are deterministic code** reading state fields (route labels, confidence,
  retry counters). The model may produce a label; the router validates it against an allowed
  set and falls back to a safe route.
- **Every loop has a limit** stored in state (e.g. `retrieval_attempts`) and a test proving the
  loop stops.
- **Trace:** each node appends one trace event: node name, start/end time, LLM calls, prompt
  and output tokens. The UI and the load-test analysis both read this.
- **Subgraph:** the RAG subgraph is compiled separately and has its own tests; the main graph
  calls it through a single node.
- **Human approval:** actions with side effects (sending an invitation) stop at an interrupt;
  they resume only with an explicit approval value. A checkpointer is required for this.
- **Check a resume value inside `interrupt()`**, with `response_schema=<Pydantic model>` (see
  `graph/nodes/select.py`). Never raise on a bad value after `interrupt()` returned: LangGraph
  1.3.3 has stored it by then and replays it on every later resume, also after a restart.
- **Fan-out:** per-candidate or per-subtask work uses parallel branches with a reducer that
  merges results deterministically (sorted by a stable key).

## Testing

- Unit-test each node with a hand-built state and fake dependencies.
- Test each routing function with a table of states → expected route.
- Test the compiled graph end to end with the mock LLM: the sequence of visited nodes (from
  the trace) is the main assertion, plus the final state fields.
- Test the interrupt: the run stops before the side effect, and resumes only with approval.
