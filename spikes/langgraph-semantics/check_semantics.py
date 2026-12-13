"""LangGraph semantics spike (throwaway): verify the behaviours the design relies on.

Checks, against the pinned LangGraph version:
1. ``Send`` fan-out to one worker node N times, merged by a custom reducer; the node after the
   join (reached through a conditional edge from the worker) runs exactly ONCE.
2. ``interrupt()`` inside a node pauses the run (needs a checkpointer); ``Command(resume=...)``
   resumes it, and the node RE-EXECUTES from its first line (so work before the interrupt must
   be cheap and deterministic).
3. A separately compiled subgraph invoked from inside a node function works, and its updates
   appear in ``stream(..., subgraphs=True)``.

Run (from the repo root):
    uv run --no-project --with langgraph==1.3.2 python spikes/langgraph-semantics/check_semantics.py
"""

from __future__ import annotations

import operator
from importlib.metadata import version
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send, interrupt

CALLS: dict[str, int] = {"after_join": 0, "select_pre_interrupt": 0, "rag": 0}


def merge_sorted(left: list[dict[str, Any]], right: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged = {d["cv_id"]: d for d in [*left, *right]}
    return sorted(merged.values(), key=lambda d: (-d["score"], d["cv_id"]))


# --- RAG subgraph -----------------------------------------------------------------------------
class RagState(TypedDict, total=False):
    query: str
    attempts: int
    hits: list[str]


def rag_retrieve(state: RagState) -> dict[str, Any]:
    CALLS["rag"] += 1
    attempts = state.get("attempts", 0) + 1
    hits = [f"uri-for-{state['query']}"] if attempts >= 2 else []
    return {"attempts": attempts, "hits": hits}


def rag_route(state: RagState) -> str:
    return END if state["hits"] or state["attempts"] >= 2 else "retrieve"


rag_builder = StateGraph(RagState)
rag_builder.add_node("retrieve", rag_retrieve)
rag_builder.add_edge(START, "retrieve")
rag_builder.add_conditional_edges("retrieve", rag_route, ["retrieve", END])
RAG = rag_builder.compile()


# --- Main graph -------------------------------------------------------------------------------
class MainState(TypedDict, total=False):
    cv_ids: list[str]
    intent: str
    occupation_hits: list[str]
    selected: str
    candidates: Annotated[list[dict[str, Any]], merge_sorted]
    trace: Annotated[list[str], operator.add]


def resolve(state: MainState) -> dict[str, Any]:
    out = RAG.invoke({"query": "szakacs", "attempts": 0})
    return {"occupation_hits": out["hits"], "trace": ["resolve"]}


def select(state: MainState) -> dict[str, Any]:
    CALLS["select_pre_interrupt"] += 1
    choice = interrupt({"question": "Melyik?", "options": ["a", "b"]})
    return {"selected": choice, "trace": [f"select:{choice}"]}


def fan_out(state: MainState) -> list[Send]:
    return [Send("assess", {"cv_id": c}) for c in state["cv_ids"]]


def assess(payload: dict[str, Any]) -> dict[str, Any]:
    score = {"cv1": 0.5, "cv2": 0.9, "cv3": 0.5}[payload["cv_id"]]
    return {"candidates": [{"cv_id": payload["cv_id"], "score": score}], "trace": ["assess"]}


def after_assess(state: MainState) -> str:
    return "interview" if state.get("intent") == "interview" else "compose"


def interview(state: MainState) -> dict[str, Any]:
    CALLS["after_join"] += 1
    return {"trace": ["interview"]}


def compose(state: MainState) -> dict[str, Any]:
    return {"trace": ["compose"]}


b = StateGraph(MainState)
b.add_node("resolve", resolve)
b.add_node("select", select)
b.add_node("assess", assess)
b.add_node("interview", interview)
b.add_node("compose", compose)
b.add_edge(START, "resolve")
b.add_edge("resolve", "select")
b.add_conditional_edges("select", fan_out, ["assess"])
b.add_conditional_edges("assess", after_assess, ["interview", "compose"])
b.add_edge("interview", "compose")
b.add_edge("compose", END)
graph = b.compile(checkpointer=InMemorySaver())


def main() -> None:
    print(
        "langgraph", version("langgraph"), "| langgraph-checkpoint", version("langgraph-checkpoint")
    )
    cfg = {"configurable": {"thread_id": "t1"}}
    first = graph.invoke({"cv_ids": ["cv1", "cv2", "cv3"], "intent": "interview"}, cfg)
    pending = first.get("__interrupt__")
    print(
        "1) paused at interrupt:",
        bool(pending),
        "| payload:",
        pending[0].value if pending else None,
    )
    snap = graph.get_state(cfg)
    print("   next nodes while paused:", snap.next)
    final = graph.invoke(Command(resume="b"), cfg)
    print("2) select body executions (expect 2 = re-run on resume):", CALLS["select_pre_interrupt"])
    print("3) candidates merged + sorted:", final["candidates"])
    print("4) node after join ran (expect 1):", CALLS["after_join"])
    print("5) trace:", final["trace"])
    print("6) RAG subgraph retrieve calls (expect 2, retry loop bounded):", CALLS["rag"])
    print("   occupation_hits:", final["occupation_hits"])

    # Streaming with subgraphs=True: does a subgraph invoked inside a node show up?
    g2 = b.compile(checkpointer=InMemorySaver())
    cfg2 = {"configurable": {"thread_id": "t2"}}
    namespaces = set()
    for ns, _chunk in g2.stream({"cv_ids": ["cv1"], "intent": "match"}, cfg2, subgraphs=True):
        namespaces.add(ns[0].split(":")[0] if ns else "(root)")
    print("7) stream namespaces seen (subgraph inside node shows as its parent node):", namespaces)


if __name__ == "__main__":
    main()
