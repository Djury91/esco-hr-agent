"""The main graph: nodes, edges and the compiled object (DESIGN 4.1, 4.3; T-06).

Six of the eight nodes are built. The routers already know the later ones (`prepare_interview`,
`approve_and_send`); their edges and nodes are added by the cards that build them, together with
the intents in `Deps.features`.
"""

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from esco_hr_agent.domain import CandidateTask
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.graph.nodes.assess import make_assess_candidate
from esco_hr_agent.graph.nodes.compose import make_compose_answer
from esco_hr_agent.graph.nodes.guard import GUARD_INPUT, make_guard_input
from esco_hr_agent.graph.nodes.plan import make_plan
from esco_hr_agent.graph.nodes.resolve import make_resolve_occupation
from esco_hr_agent.graph.nodes.select import make_select_occupation
from esco_hr_agent.graph.routers import (
    ASSESS_CANDIDATE,
    COMPOSE_ANSWER,
    PLAN,
    RESOLVE_OCCUPATION,
    SELECT_OCCUPATION,
    route_after_guard,
    route_after_plan,
    route_after_resolve,
    route_after_select,
)
from esco_hr_agent.graph.state import AgentState

MainGraph = CompiledStateGraph[AgentState, None, AgentState, AgentState]


def build_graph(deps: Deps, checkpointer: BaseCheckpointSaver[Any] | None) -> MainGraph:
    """Compile the main graph; the loop guard `recursion_limit` comes from the settings.

    Without a checkpointer the graph cannot pause for the user's choice.
    """
    graph = StateGraph(AgentState)
    graph.add_node(GUARD_INPUT, make_guard_input(deps))
    graph.add_node(PLAN, make_plan(deps))
    graph.add_node(RESOLVE_OCCUPATION, make_resolve_occupation(deps))
    graph.add_node(SELECT_OCCUPATION, make_select_occupation(deps))
    graph.add_node(ASSESS_CANDIDATE, make_assess_candidate(deps), input_schema=CandidateTask)
    graph.add_node(COMPOSE_ANSWER, make_compose_answer(deps))
    graph.add_edge(START, GUARD_INPUT)
    graph.add_conditional_edges(GUARD_INPUT, route_after_guard, [PLAN, COMPOSE_ANSWER])
    graph.add_conditional_edges(
        PLAN, route_after_plan, [RESOLVE_OCCUPATION, SELECT_OCCUPATION, COMPOSE_ANSWER]
    )
    graph.add_conditional_edges(
        RESOLVE_OCCUPATION, route_after_resolve, [SELECT_OCCUPATION, COMPOSE_ANSWER]
    )
    graph.add_conditional_edges(
        SELECT_OCCUPATION, route_after_select, [ASSESS_CANDIDATE, COMPOSE_ANSWER]
    )
    graph.add_edge(ASSESS_CANDIDATE, COMPOSE_ANSWER)
    graph.add_edge(COMPOSE_ANSWER, END)
    compiled = graph.compile(checkpointer=checkpointer)
    return compiled.with_config(recursion_limit=deps.settings.recursion_limit)
