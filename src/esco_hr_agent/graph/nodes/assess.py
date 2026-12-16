"""`assess_candidate`: one CV against the chosen occupation, one `Send` branch each (T-19).

The node gets the `CandidateTask` of its own candidate and never the whole state (DESIGN 5.1).
The steps are plain code around two model-free helpers: the extraction (cached per session),
the ESCO search of every mention, the three-state rows and the gap. The coverage of a CV that was
not read to the end is `None` (`fully_read`), so a number never rests on a half-read CV.

A failure of one branch must not stop the others: any `Exception` ends in a candidate with the
status `llm_error`, no rows and no gap, and one non-fatal `ErrorEvent` with a fixed text. Only the
type of the exception goes to the log, never its text (it may hold a line of the CV).
"""

import logging
from collections.abc import Collection, Sequence
from typing import Any, Literal, Protocol

from esco_hr_agent.domain import CandidateAssessment, CandidateTask, ErrorEvent
from esco_hr_agent.esco.models import Kind
from esco_hr_agent.extraction.cache import session_scope
from esco_hr_agent.extraction.extract import extract, extract_cached
from esco_hr_agent.extraction.normalise import normalise_mentions
from esco_hr_agent.extraction.rows import build_rows
from esco_hr_agent.extraction.schemas import ExtractionResult
from esco_hr_agent.graph import messages
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.graph.routers import ASSESS_CANDIDATE
from esco_hr_agent.rag.search import SearchEsco
from esco_hr_agent.rag.state import RagResult, RagTrace
from esco_hr_agent.retrieval.base import ToolUnavailable
from esco_hr_agent.tools.skill_gap import fully_read, gap_of_rows
from esco_hr_agent.trace import traced

_log = logging.getLogger(__name__)


class CandidateNode(Protocol):
    """An async node of a `Send` branch: the task in, a partial update out."""

    async def __call__(self, state: CandidateTask) -> dict[str, Any]: ...


def _recording(search: SearchEsco, traces: list[RagTrace]) -> SearchEsco:
    """`search` that keeps the trace of every result in `traces`, in call order."""

    async def recorded(
        query: str,
        kind: Kind,
        filter_uris: Collection[str] | None = None,
        *,
        exact_terms: Sequence[str] = (),
        en_query: str | None = None,
        proposed_terms: Sequence[str] = (),
    ) -> RagResult:
        result = await search(
            query,
            kind,
            filter_uris,
            exact_terms=exact_terms,
            en_query=en_query,
            proposed_terms=proposed_terms,
        )
        traces.append(result.trace)
        return result

    return recorded


async def _extraction(deps: Deps, task: CandidateTask) -> ExtractionResult:
    """The extraction, cached in the scope of the session; without a session, never cached."""
    if not task.session_id:
        return await extract(task.cv, deps.llm)
    scope = session_scope(task.session_id)
    return await extract_cached(task.cv, deps.llm, deps.extraction_cache, scope=scope)


def _occupation_uri(task: CandidateTask) -> str | None:
    return None if task.occupation is None else task.occupation.uri


def _without_result(
    task: CandidateTask, status: Literal["unreadable", "llm_error"], result: ExtractionResult | None
) -> CandidateAssessment:
    """No rows and no gap: nothing can be said about this CV, and zero would be a statement."""
    return CandidateAssessment(
        cv_id=task.cv_id,
        alias=task.alias,
        status=status,
        unread_lines=() if result is None else result.unread_lines,
        drops={} if result is None else dict[str, int](result.drops.items()),
        occupation_uri=_occupation_uri(task),
    )


async def _assessment(
    deps: Deps, task: CandidateTask, result: ExtractionResult, traces: list[RagTrace]
) -> CandidateAssessment:
    """Search the mentions in ESCO, build the rows and the gap of a readable CV."""
    occupation = task.occupation
    search = _recording(deps.search, traces)
    mentions = await normalise_mentions(result.mentions, occupation, search)
    rows = (
        ()
        if occupation is None
        else build_rows(task.cv, mentions, occupation, task.confirmations, deps.catalogue)
    )
    gap = (
        None
        if occupation is None
        else gap_of_rows(occupation.uri, rows, deps.catalogue, complete=fully_read(result))
    )
    return CandidateAssessment(
        cv_id=task.cv_id,
        alias=task.alias,
        status=result.status,
        mentions=mentions,
        rows=rows,
        unmatched=tuple(mention for mention in mentions if mention.verdict == "insufficient"),
        unread_lines=result.unread_lines,
        drops=dict[str, int](result.drops.items()),
        gap=gap,
        occupation_uri=_occupation_uri(task),
    )


def _failure(error: Exception) -> ErrorEvent:
    """The error event of a failed branch; only the type of the exception is logged."""
    _log.warning("assess_candidate failed: %s", type(error).__name__)
    code = (
        messages.ERROR_SEARCH_UNAVAILABLE
        if isinstance(error, ToolUnavailable)
        else messages.ERROR_CANDIDATE_FAILED
    )
    return messages.note_error(code, ASSESS_CANDIDATE)


async def _assess(deps: Deps, task: CandidateTask, traces: list[RagTrace]) -> CandidateAssessment:
    result = await _extraction(deps, task)
    if result.status in ("unreadable", "llm_error"):
        return _without_result(task, result.status, result)
    return await _assessment(deps, task, result, traces)


def make_assess_candidate(deps: Deps) -> CandidateNode:
    """The node, with the model, the search, the catalogue and the extraction cache of `deps`."""

    @traced(ASSESS_CANDIDATE)
    async def assess_candidate(state: CandidateTask) -> dict[str, Any]:
        traces: list[RagTrace] = []
        try:
            assessment = await _assess(deps, state, traces)
        except Exception as error:
            failed = _without_result(state, "llm_error", None)
            return {"candidates": [failed], "rag_traces": traces, "errors": [_failure(error)]}
        return {"candidates": [assessment], "rag_traces": traces}

    return assess_candidate
