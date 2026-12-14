"""`guard_input`: the one gate every user text passes before the model (DESIGN 4.2, T-15).

In this order, and the first failure is the only reason given: the number of CVs, the message
(empty, too long), then every CV in the order of the request (unknown, unreadable, too long). A
rejection carries a fixed Hungarian reason that quotes no input. What is accepted leaves masked:
the message with the PII masked (T-14) and without hidden characters, every CV with the protected
attributes removed first and the PII masked after, in numbered lines, with injection lines and
headers marked. No model, no catalogue, no search: the guard is plain code.
"""

from typing import Any

from esco_hr_agent.domain import InputStatus, MaskedCv, PiiFinding
from esco_hr_agent.graph import messages
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.graph.nodes import Node
from esco_hr_agent.graph.state import AgentState
from esco_hr_agent.guards.characters import without_hidden
from esco_hr_agent.guards.cv_lines import build_masked_cv
from esco_hr_agent.guards.limits import (
    check_cv,
    check_cv_count,
    check_message,
    check_raw_cv,
    distinct,
    is_plain_id,
    rejected,
)
from esco_hr_agent.guards.pii import mask_pii
from esco_hr_agent.guards.protected import remove_protected
from esco_hr_agent.trace import traced

GUARD_INPUT = "guard_input"


class _RejectionError(Exception):
    """Raised by the helpers to stop at the first reason."""

    def __init__(self, status: InputStatus) -> None:
        super().__init__(status.reason)
        self.status = status


def _read(deps: Deps, ref: str) -> str:
    """The raw text, or a rejection for a reference the store does not know."""
    try:
        return deps.raw_store.get_text(ref)
    except KeyError:
        raise _RejectionError(rejected(messages.REJECTED)) from None


def _masked(cv_id: str, raw: str, limit: int) -> tuple[MaskedCv, list[PiiFinding]]:
    """One raw CV, masked and checked; protected attributes go before the masking, so the numbering
    of the placeholders is the same for two CVs that differ only in those attributes."""
    status = check_raw_cv(cv_id, raw, limit)
    if status is not None:
        raise _RejectionError(status)
    cleaned, _ = remove_protected(raw)
    result = mask_pii(cleaned, source=f"cv:{cv_id}")
    cv = build_masked_cv(cv_id, result.text, dict(result.counts))
    status = check_cv(cv, limit)
    if status is not None:
        raise _RejectionError(status)
    return cv, list(result.findings)


def masked_cv_or_none(cv_id: str, raw: str, limit: int) -> MaskedCv | None:
    """The CV as the guard sends it on, or `None` when the guard would reject it.

    The API uses it at the upload to look the CV up in the extraction cache by the very text the
    model would get.
    """
    try:
        return _masked(cv_id, raw, limit)[0]
    except _RejectionError:
        return None


def _mask_cv(deps: Deps, cv_id: str) -> tuple[MaskedCv, list[PiiFinding]]:
    """One CV of the request, read from the raw store, masked and checked."""
    if not is_plain_id(cv_id):
        raise _RejectionError(rejected(messages.UNKNOWN_CV_ID))
    try:
        raw = deps.raw_store.get_text(cv_id)
    except KeyError:
        raise _RejectionError(rejected(messages.unknown_cv(cv_id))) from None
    return _masked(cv_id, raw, deps.settings.max_cv_chars)


def _guard(request_message: str, cv_ids: list[str], deps: Deps) -> dict[str, Any]:
    status = check_cv_count(cv_ids, deps.settings.max_cvs)
    if status is not None:
        raise _RejectionError(status)
    message = _read(deps, request_message)
    status = check_message(message, deps.settings.max_message_chars)
    if status is not None:
        raise _RejectionError(status)
    masked = mask_pii(message, source="message")
    findings = list(masked.findings)
    cvs: dict[str, MaskedCv] = {}
    for cv_id in cv_ids:
        cvs[cv_id], found = _mask_cv(deps, cv_id)
        findings += found
    return {
        "masked_message": without_hidden(masked.text),
        "masked_cvs": cvs,
        "pii_report": findings,
        "input_status": InputStatus(status="ok"),
    }


def make_guard_input(deps: Deps) -> Node:
    """The node, with the raw store and the limits of `deps`."""

    @traced(GUARD_INPUT)
    async def guard_input(state: AgentState) -> dict[str, Any]:
        request = state["request"]
        try:
            update = _guard(request.message_ref, distinct(request.cv_ids), deps)
        except _RejectionError as stop:
            return {"input_status": stop.status}
        return update

    return guard_input
