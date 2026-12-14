"""The skill gap and the coverage of one candidate, computed by code (T-18, DESIGN 7, 11.3).

The guarantee lives here: a pending skill is never a gap, and there is no coverage number while
an essential skill is pending. Everything else (rows, graph, answer) goes through this module.
"""

from collections.abc import Collection, Sequence

from esco_hr_agent.domain import SkillGapResult, SkillRow
from esco_hr_agent.esco.catalogue import Catalogue

COVERAGE_PLACES = 3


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
    occupation_uri: str, rows: Sequence[SkillRow], catalogue: Catalogue
) -> SkillGapResult:
    """The gap of three-state rows: the one way the graph and the API compute coverage."""
    confirmed = [row.uri for row in rows if row.state == "confirmed"]
    pending = [row.uri for row in rows if row.state == "pending"]
    return skill_gap(occupation_uri, confirmed, pending, catalogue)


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
