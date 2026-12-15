"""The main graph: nodes, edges and the compiled object (DESIGN 4.1, 4.3; T-06).

All eight nodes are built. The intents a build can carry out are in `Deps.features`; an intent
that is not there ends in the answer with a fatal "not available" error (`plan`).
"""

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from esco_hr_agent.domain import CandidateTask
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.graph.nodes.approve import make_approve_and_send
from esco_hr_agent.graph.nodes.assess import make_assess_candidate
from esco_hr_agent.graph.nodes.compose import make_compose_answer
from esco_hr_agent.graph.nodes.guard import GUARD_INPUT, make_guard_input
from esco_hr_agent.graph.nodes.plan import make_plan
from esco_hr_agent.graph.nodes.prepare import make_prepare_interview
from esco_hr_agent.graph.nodes.resolve import make_resolve_occupation
from esco_hr_agent.graph.nodes.select import make_select_occupation
from esco_hr_agent.graph.routers import (
    APPROVE_AND_SEND,
    ASSESS_CANDIDATE,
    COMPOSE_ANSWER,
    PLAN,
    PREPARE_INTERVIEW,
    RESOLVE_OCCUPATION,
    SELECT_OCCUPATION,
    route_after_approve,
    route_after_assess,
    route_after_guard,
    route_after_plan,
    route_after_prepare,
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
    graph.add_node(PREPARE_INTERVIEW, make_prepare_interview(deps))
    graph.add_node(APPROVE_AND_SEND, make_approve_and_send(deps))
    graph.add_node(COMPOSE_ANSWER, make_compose_answer(deps))
    graph.add_edge(START, GUARD_INPUT)
    graph.add_conditional_edges(GUARD_INPUT, route_after_guard, [PLAN, COMPOSE_ANSWER])
    graph.add_conditional_edges(
        PLAN,
        route_after_plan,
        [RESOLVE_OCCUPATION, SELECT_OCCUPATION, ASSESS_CANDIDATE, COMPOSE_ANSWER],
    )
    graph.add_conditional_edges(
        RESOLVE_OCCUPATION, route_after_resolve, [SELECT_OCCUPATION, COMPOSE_ANSWER]
    )
    graph.add_conditional_edges(
        SELECT_OCCUPATION,
        route_after_select,
        [ASSESS_CANDIDATE, PREPARE_INTERVIEW, COMPOSE_ANSWER],
    )
    graph.add_conditional_edges(
        ASSESS_CANDIDATE, route_after_assess, [PREPARE_INTERVIEW, COMPOSE_ANSWER]
    )
    graph.add_conditional_edges(
        PREPARE_INTERVIEW, route_after_prepare, [APPROVE_AND_SEND, COMPOSE_ANSWER]
    )
    graph.add_conditional_edges(APPROVE_AND_SEND, route_after_approve, [COMPOSE_ANSWER])
    graph.add_edge(COMPOSE_ANSWER, END)
    compiled = graph.compile(checkpointer=checkpointer)
    return compiled.with_config(recursion_limit=deps.settings.recursion_limit)
