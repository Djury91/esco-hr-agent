"""The save of the skill decisions and the masked CV next to them (DESIGN 11.1, 11.3; T-24).

The checks come in the order of the other endpoints (the session 404, the readiness 503, the size
413, the shape 422), then the occupation and every item. Only a batch without a single problem is
written; the answer lists all the problems, each with a place and a kind, never a value.

The answer is computed from the stored mentions and all the decisions of the session, never from
the stored rows: a run that began before the save may store old rows later. The model is not
called. The masking, the catalogue and the store block, so they run in a worker thread; a session
that is erased meanwhile is a 404.
"""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import cache
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from esco_hr_agent.api.cv_store import CvStore, Session, StoredCv, UnknownSession
from esco_hr_agent.api.deps import (
    UNKNOWN_SESSION,
    LiveSession,
    ReadyDeps,
    Runtime,
    RuntimeDep,
    owned_cv,
    read_body,
)
from esco_hr_agent.api.errors import parsed_body
from esco_hr_agent.api.schemas import (
    ConfirmationItem,
    ConfirmationsBody,
    ConfirmationsView,
    ConfirmationWarning,
    MaskedCvView,
)
from esco_hr_agent.domain import CandidateAssessment, Confirmation, MaskedCv, OccupationRef
from esco_hr_agent.esco.catalogue import Catalogue, UnknownUri
from esco_hr_agent.extraction.rows import build_rows
from esco_hr_agent.graph.nodes.guard import masked_cv_or_none
from esco_hr_agent.graph.nodes.select import occupation_ref
from esco_hr_agent.tools.compare import CandidateGap, compare_candidates
from esco_hr_agent.tools.skill_gap import fully_read, gap_of_rows

router = APIRouter(prefix="/v1/sessions/{session_id}")
#: the statuses of an assessment that has mentions to count from
_READ = ("ok", "partial")
type _Masks = Callable[[str], MaskedCv | None]
OwnedCv = Annotated[StoredCv, Depends(owned_cv)]


@router.put("/confirmations")
async def put_confirmations(
    request: Request, session: LiveSession, runtime: RuntimeDep, deps: ReadyDeps
) -> ConfirmationsView:
    body = parsed_body(ConfirmationsBody, await read_body(request))
    try:
        return await asyncio.to_thread(_save, runtime, deps.catalogue, session.session_id, body)
    except UnknownSession:
        raise HTTPException(status_code=404, detail=UNKNOWN_SESSION) from None


@router.get("/cvs/{cv_id}/masked")
async def get_masked_cv(response: Response, cv: OwnedCv, runtime: RuntimeDep) -> MaskedCvView:
    response.headers["Cache-Control"] = "no-store"
    try:
        masked = await asyncio.to_thread(_masks(runtime), cv.cv_id)
    except UnknownSession:
        raise HTTPException(status_code=404, detail=UNKNOWN_SESSION) from None
    if masked is None:
        raise HTTPException(status_code=422, detail=[_problem(["cv_id"], "unreadable_cv")])
    return MaskedCvView.of(cv.alias, masked)


def _problem(loc: list[str | int], kind: str) -> dict[str, Any]:
    return {"loc": loc, "type": kind}


def _masks(runtime: Runtime) -> _Masks:
    """The masked CV by id as the guard sends it on (`None`: it would reject it), made once."""

    @cache
    def masked(cv_id: str) -> MaskedCv | None:
        try:
            raw = runtime.store.get_text(cv_id)
        except KeyError:  # the session was erased meanwhile
            raise UnknownSession from None
        return masked_cv_or_none(cv_id, raw, runtime.settings.max_cv_chars)

    return masked


# --- the save ----------------------------------------------------------------------------------


def _save(
    runtime: Runtime, catalogue: Catalogue, session_id: str, body: ConfirmationsBody
) -> ConfirmationsView:
    """Check the batch, merge it into the session and recompute (blocking)."""
    session = _current(runtime.store, session_id)
    occupation = _occupation_of(session, catalogue, body.occupation_uri)
    masks = _masks(runtime)
    found = _item_problems(_scope(session, occupation, masks), body.items)
    if found:
        raise HTTPException(status_code=422, detail=found)
    decisions = [_decision(occupation.uri, item) for item in body.items]
    merged = runtime.store.merge_confirmations(session_id, decisions)
    return _view(merged, occupation, masks, catalogue, _warnings(body.items, masks))


def _current(store: CvStore, session_id: str) -> Session:
    session = store.get_session(session_id)
    if session is None:
        raise UnknownSession
    return session


def _occupation_of(session: Session, catalogue: Catalogue, uri: str) -> OccupationRef:
    """The occupation of the request if it is the one of the session; else a 422."""
    if session.occupation_uri == uri:
        try:
            return occupation_ref(catalogue, uri)
        except UnknownUri:
            pass
    raise HTTPException(status_code=422, detail=[_problem(["occupation_uri"], "other_occupation")])


def _decision(occupation_uri: str, item: ConfirmationItem) -> Confirmation:
    return Confirmation(
        cv_id=item.cv_id,
        occupation_uri=occupation_uri,
        skill_uri=item.skill_uri,
        decision=item.decision,
        line=item.line,
    )


# --- the checks of the items -------------------------------------------------------------------


@dataclass(frozen=True)
class _Scope:
    """What an item may name: the CVs of the session, those read for the occupation, its skills."""

    own: frozenset[str]
    assessed: frozenset[str]
    skills: frozenset[str]
    masks: _Masks


def _scope(session: Session, occupation: OccupationRef, masks: _Masks) -> _Scope:
    assessed = {
        a.cv_id
        for a in session.assessments
        if a.occupation_uri == occupation.uri and a.status in _READ
    }
    return _Scope(
        own=frozenset(cv.cv_id for cv in session.cvs),
        assessed=frozenset(assessed),
        skills=frozenset((*occupation.essential_skills, *occupation.optional_skills)),
        masks=masks,
    )


def _item_problems(scope: _Scope, items: Sequence[ConfirmationItem]) -> list[dict[str, Any]]:
    """Every problem of every item, in the order of the items; none means the batch is good."""
    found: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for number, item in enumerate(items):
        found += _problems_of(scope, number, item)
        key = (item.cv_id, item.skill_uri)
        if key in seen:
            found.append(_problem(["items", number, "skill_uri"], "duplicate"))
        seen.add(key)
    return found


def _problems_of(scope: _Scope, number: int, item: ConfirmationItem) -> list[dict[str, Any]]:
    """A CV that is not usable is the only problem of its item: the rest cannot be checked."""
    if item.cv_id not in scope.own:  # another session's CV is not told from a missing one
        return [_problem(["items", number, "cv_id"], "unknown_cv")]
    masked = scope.masks(item.cv_id) if item.cv_id in scope.assessed else None
    if masked is None:
        return [_problem(["items", number, "cv_id"], "not_assessed")]
    found: list[dict[str, Any]] = []
    if item.skill_uri not in scope.skills:
        found.append(_problem(["items", number, "skill_uri"], "foreign_skill"))
    kind = _line_problem(item, masked)
    if kind is not None:
        found.append(_problem(["items", number, "line"], kind))
    return found


def _line_problem(item: ConfirmationItem, masked: MaskedCv) -> str | None:
    if item.line is None:
        return "line_required" if item.decision == "has" else None
    return None if item.line in masked.lines else "unknown_line"


def _warnings(items: Sequence[ConfirmationItem], masks: _Masks) -> list[ConfirmationWarning]:
    """A `has` on a line that the guard marked as an injection: allowed, but the user is told."""
    return [
        ConfirmationWarning(cv_id=item.cv_id, skill_uri=item.skill_uri, warning="injection_suspect")
        for item in items
        if item.decision == "has" and item.line in _injection_lines(masks, item.cv_id)
    ]


def _injection_lines(masks: _Masks, cv_id: str) -> tuple[int, ...]:
    masked = masks(cv_id)
    return () if masked is None else masked.injection_lines


# --- the answer --------------------------------------------------------------------------------


def _view(
    session: Session,
    occupation: OccupationRef,
    masks: _Masks,
    catalogue: Catalogue,
    warnings: list[ConfirmationWarning],
) -> ConfirmationsView:
    """Every CV assessed for the occupation, recomputed from its mentions and all the decisions."""
    listed = [
        _refreshed(assessment, occupation, session.confirmations, masks, catalogue)
        for assessment in session.assessments
        if assessment.occupation_uri == occupation.uri
    ]
    gaps = [CandidateGap(cv_id=c.cv_id, alias=c.alias, gap=c.gap) for c in listed]
    return ConfirmationsView.of(
        occupation.uri, listed, compare_candidates(gaps), warnings, catalogue
    )


def _refreshed(
    assessment: CandidateAssessment,
    occupation: OccupationRef,
    confirmations: Sequence[Confirmation],
    masks: _Masks,
    catalogue: Catalogue,
) -> CandidateAssessment:
    """The assessment with new rows and gap; a CV that was not read has none, and no number."""
    masked = masks(assessment.cv_id) if assessment.status in _READ else None
    if masked is None:
        return assessment.model_copy(update={"rows": (), "gap": None})
    rows = build_rows(masked, assessment.mentions, occupation, confirmations, catalogue)
    gap = gap_of_rows(occupation.uri, rows, catalogue, complete=fully_read(assessment))
    return assessment.model_copy(update={"rows": rows, "gap": gap})
