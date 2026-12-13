"""`guard_input`: the one gate every user text passes before the model (DESIGN 4.2, T-06 AC-12).

THIS IS THE SKELETON OF THE GUARD, not the finished one. It only checks the length of the
message. In this card `masked_message` is still the RAW text of an accepted message: the PII
masking, the removal of protected attributes, the injection marks and the CVs come with T-14 and
T-15, and until then nothing here may be taken for privacy protection. A rejected message is
never copied into the state: the reason is a fixed text that names the limit and quotes nothing.
"""

from typing import Any

from esco_hr_agent.domain import InputStatus
from esco_hr_agent.graph import messages
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.graph.nodes import Node
from esco_hr_agent.graph.state import AgentState
from esco_hr_agent.trace import traced

GUARD_INPUT = "guard_input"


def check_message(text: str, limit: int) -> InputStatus:
    """`rejected` for a message without words or longer than `limit`; nothing is cut off."""
    if not text.strip():
        return InputStatus(status="rejected", reason=messages.EMPTY_MESSAGE)
    if len(text) > limit:
        return InputStatus(status="rejected", reason=messages.message_too_long(limit))
    return InputStatus(status="ok")


def make_guard_input(deps: Deps) -> Node:
    """The node, with the raw store and the length limit of `deps`."""

    @traced(GUARD_INPUT)
    async def guard_input(state: AgentState) -> dict[str, Any]:
        text = deps.raw_store.get_text(state["request"].message_ref)
        status = check_message(text, deps.settings.max_message_chars)
        if status.status == "rejected":
            return {"input_status": status}
        return {"masked_message": text, "input_status": status}

    return guard_input
