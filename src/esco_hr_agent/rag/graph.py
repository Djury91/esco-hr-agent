"""The wiring of the RAG subgraph (DESIGN 6.1): three nodes and two deterministic routers."""

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from esco_hr_agent.rag.nodes import RagNodes
from esco_hr_agent.rag.state import RagState

RagGraph = CompiledStateGraph[RagState, None, RagState, RagState]


def route_after_formulate(state: RagState) -> str:
    """Search, unless the query or the rewrite was unusable."""
    return END if state.get("gave_up", False) else "hybrid_retrieve"


def route_after_grade(state: RagState) -> str:
    """Rewrite and search again only after `insufficient`, and only below `max_attempts`."""
    retry = state["verdict"] == "insufficient" and state["attempts"] < state["max_attempts"]
    return "formulate_query" if retry else END


def build_rag_graph(nodes: RagNodes) -> RagGraph:
    """Compile the subgraph. `checkpointer=False`: it never inherits the checkpointer of a parent
    graph, so several searches inside one parent node cannot collide."""
    graph = StateGraph(RagState)
    graph.add_node("formulate_query", nodes.formulate_query)
    graph.add_node("hybrid_retrieve", nodes.hybrid_retrieve)
    graph.add_node("grade", nodes.grade_candidates)
    graph.add_edge(START, "formulate_query")
    graph.add_conditional_edges(
        "formulate_query", route_after_formulate, {"hybrid_retrieve": "hybrid_retrieve", END: END}
    )
    graph.add_edge("hybrid_retrieve", "grade")
    graph.add_conditional_edges(
        "grade", route_after_grade, {"formulate_query": "formulate_query", END: END}
    )
    return graph.compile(checkpointer=False)
