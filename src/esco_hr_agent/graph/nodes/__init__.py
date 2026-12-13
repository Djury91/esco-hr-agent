"""The nodes of the main graph. Each module builds its node from `Deps` (`make_<node>`).

A node reads the state, calls what it was given and returns a partial update; `traced` adds the
one trace event. The routes between the nodes are in `graph/routers.py`, the texts in
`graph/messages.py`.
"""

from typing import Any, Protocol

from esco_hr_agent.graph.state import AgentState


class Node(Protocol):
    """An async node: the state in, a partial update out (the parameter name is LangGraph's)."""

    async def __call__(self, state: AgentState) -> dict[str, Any]: ...
