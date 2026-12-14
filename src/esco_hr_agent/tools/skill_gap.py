"""The skill gap and the coverage of one candidate, computed by code (T-18, DESIGN 7, 11.3).

The guarantee lives here: a pending skill is never a gap, and there is no coverage number while
an essential skill is pending or a part of the CV is unread. Everything else (rows, graph,
answer) goes through this module.
"""

from collections.abc import Collection, Sequence
from typing import Protocol

from esco_hr_agent.domain import SkillGapResult, SkillRow
from esco_hr_agent.esco.catalogue import Catalogue

COVERAGE_PLACES = 3


class Reading(Protocol):
    """How far a CV was read: an `ExtractionResult` or a `CandidateAssessment`."""

    @property
    def status(self) -> str: ...
    @property
    def unread_lines(self) -> tuple[int, ...]: ...
    @property
    def mentions(self) -> Sequence[object]: ...


def fully_read(reading: Reading) -> bool:
    """Whether a missing skill says something about the CV (STATUS Q103).

    It does not if a call failed, if lines are left unread, or if the model found not one skill.
    """
    return reading.status == "ok" and not reading.unread_lines and bool(reading.mentions)


def skill_gap(
    occupation_uri: str,
    confirmed_uris: Collection[str],
    pending_uris: Collection[str],
    catalogue: Catalogue,
) -> SkillGapResult:
    """Sort the skills of the occupation into matched, pending and not found.

    A URI both confirmed and pending counts as confirmed. URIs that are not skills of the
    occupation are left out of the lists and named in `unknown_skills`. An unknown occupation
    raises `UnknownUri`.
    """
    links = catalogue.skills_of(occupation_uri)
    confirmed = frozenset(confirmed_uris)
    pending = frozenset(pending_uris) - confirmed
    known = {*links.essential, *links.optional}
    essential = _split(links.essential, confirmed, pending)
    optional = _split(links.optional, confirmed, pending)
    return SkillGapResult(
        essential_matched=essential[0],
        essential_pending=essential[1],
        essential_not_found=essential[2],
        optional_matched=optional[0],
        optional_pending=optional[1],
        optional_not_found=optional[2],
        unknown_skills=tuple(sorted((confirmed | pending) - known)),
        essential_coverage=_coverage(links.essential, essential[0], essential[1]),
    )


def gap_of_rows(
    occupation_uri: str, rows: Sequence[SkillRow], catalogue: Catalogue, *, complete: bool
) -> SkillGapResult:
    """The gap of three-state rows: the one way the graph and the API compute coverage.

    `complete` is `fully_read(...)` of the CV; without it the lists stay, but there is no number.
    """
    confirmed = [row.uri for row in rows if row.state == "confirmed"]
    pending = [row.uri for row in rows if row.state == "pending"]
    gap = skill_gap(occupation_uri, confirmed, pending, catalogue)
    return gap if complete else gap.model_copy(update={"essential_coverage": None})


def _split(
    skills: Sequence[str], confirmed: frozenset[str], pending: frozenset[str]
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """Matched, pending and not found skills, each in the order of `skills`."""
    matched = tuple(uri for uri in skills if uri in confirmed)
    waiting = tuple(uri for uri in skills if uri in pending)
    missing = tuple(uri for uri in skills if uri not in confirmed and uri not in pending)
    return matched, waiting, missing


def _coverage(
    essential: Sequence[str], matched: Sequence[str], pending: Sequence[str]
) -> float | None:
    """The share of confirmed essential skills; `None` if one is pending or none exists."""
    if pending or not essential:
        return None
    return round(len(matched) / len(essential), COVERAGE_PLACES)
