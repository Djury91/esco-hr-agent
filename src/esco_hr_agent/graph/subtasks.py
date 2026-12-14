"""The subtasks of a request, in execution order (DESIGN 4.2, T-06 AC-16).

`build_subtasks` is a pure function of the intent, the number of CVs and whether the occupation
is already known. The list follows the routes of `graph/routers.py`: a job profile always
searches; a CV request without a CV goes straight to the answer. A missing job (no title and no
session occupation) is handled by the caller before it calls this function. The steps that
are one node each are named in `NODE_SUBTASK`, so a test can compare the list with a real trace.
"""

from collections.abc import Callable, Mapping

from esco_hr_agent.domain import Intent, candidate_alias
from esco_hr_agent.graph import messages
from esco_hr_agent.graph.routers import (
    APPROVE_AND_SEND,
    COMPOSE_ANSWER,
    PREPARE_INTERVIEW,
    RESOLVE_OCCUPATION,
)

NODE_SUBTASK: Mapping[str, str] = {
    RESOLVE_OCCUPATION: messages.SUBTASK_SEARCH,
    PREPARE_INTERVIEW: messages.SUBTASK_INTERVIEW,
    APPROVE_AND_SEND: messages.SUBTASK_APPROVAL,
    COMPOSE_ANSWER: messages.SUBTASK_ANSWER,
}
"""The subtask of each node that is exactly one step; the candidates' steps vary by alias."""

_SEARCH = NODE_SUBTASK[RESOLVE_OCCUPATION]
_INTERVIEW = NODE_SUBTASK[PREPARE_INTERVIEW]
_APPROVAL = NODE_SUBTASK[APPROVE_AND_SEND]
_ANSWER = NODE_SUBTASK[COMPOSE_ANSWER]


def build_subtasks(
    intent: Intent, cv_count: int, has_occupation: bool, target_position: int = 0
) -> tuple[str, ...]:
    """The steps of the request, last the answer.

    `has_occupation` means the occupation of an earlier turn is used and nothing is searched; a
    job profile ignores it, because it always searches. `cv_count` is the number of distinct
    CVs; more than five raises `ValueError` (there is no alias for a sixth candidate), except for
    an interview. An interview is about one candidate (Q118): with any CV it rates and approves
    the one at `target_position` (0-based, among the uploads); without a CV it has nobody to write
    to and no approval step.
    """
    search = () if has_occupation else (_SEARCH,)
    if intent == "out_of_scope":
        return (_ANSWER,)
    if intent == "job_profile":
        return (_SEARCH, _ANSWER)
    if intent == "cv_skills":
        return (*_per_candidate(cv_count, messages.subtask_extract), _ANSWER)
    if intent == "cv_match":
        if cv_count == 0:
            return (_ANSWER,)
        return (*search, *_per_candidate(cv_count, messages.subtask_assess), _ANSWER)
    if cv_count == 0:
        return (*search, _INTERVIEW, _ANSWER)
    assess = messages.subtask_assess(candidate_alias(target_position))
    return (*search, assess, _INTERVIEW, _APPROVAL, _ANSWER)


def _per_candidate(cv_count: int, step: Callable[[str], str]) -> tuple[str, ...]:
    return tuple(step(candidate_alias(position)) for position in range(cv_count))
