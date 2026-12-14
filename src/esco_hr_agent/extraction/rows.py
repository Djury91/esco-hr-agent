"""The three-state skill rows of one CV for one occupation (T-18, ADR-013, DESIGN 5.1, 11.3).

Only an `exact` mention or a human `has` decision makes a row `confirmed`. A skill that a
mention merely offered stays `pending`, never a gap. The human decision beats the code, and
the last decision on a skill counts.
"""

from collections.abc import Iterable, Sequence
from typing import Literal

from esco_hr_agent.domain import Confirmation, MaskedCv, Mention, OccupationRef, SkillRow
from esco_hr_agent.esco.catalogue import Catalogue

State = Literal["confirmed", "pending", "not_found"]
Origin = Literal["exact", "user"] | None


class InvalidConfirmation(ValueError):  # noqa: N818 (name fixed by the task card, AC-13)
    """A `has` decision that names no real CV line or no skill of the occupation (API: 422)."""


def build_rows(
    cv: MaskedCv,
    mentions: Sequence[Mention],
    occupation: OccupationRef,
    confirmations: Sequence[Confirmation],
    catalogue: Catalogue,
) -> tuple[SkillRow, ...]:
    """One row per skill of the occupation: the essential ones first, in catalogue order."""
    decisions = _decisions(cv, occupation, confirmations)
    exact = _exact_lines(mentions)
    offered = _offered_lines(mentions)
    rows = [
        _row(uri, True, decisions, exact, offered, catalogue) for uri in occupation.essential_skills
    ]
    rows += [
        _row(uri, False, decisions, exact, offered, catalogue) for uri in occupation.optional_skills
    ]
    return tuple(rows)


def _decisions(
    cv: MaskedCv, occupation: OccupationRef, confirmations: Sequence[Confirmation]
) -> dict[str, Confirmation]:
    """The last decision per skill, after the ones of another CV or occupation are dropped."""
    own = [
        item
        for item in confirmations
        if item.cv_id == cv.cv_id and item.occupation_uri == occupation.uri
    ]
    known = {*occupation.essential_skills, *occupation.optional_skills}
    for item in own:
        if item.decision == "has":
            _check_has(item, cv, known)
    return {item.skill_uri: item for item in own}


def _check_has(item: Confirmation, cv: MaskedCv, known: set[str]) -> None:
    if item.skill_uri not in known:
        raise InvalidConfirmation("A megerősített készség nem tartozik a foglalkozáshoz.")
    if item.line is None or item.line not in cv.lines:
        raise InvalidConfirmation("A megerősítés nem valós önéletrajz-sorra hivatkozik.")


def _exact_lines(mentions: Iterable[Mention]) -> dict[str, set[int]]:
    """An exact mention gives its own skill only: the first candidate."""
    lines: dict[str, set[int]] = {}
    for mention in mentions:
        if mention.verdict == "exact" and mention.candidates:
            lines.setdefault(mention.candidates[0].uri, set()).add(mention.line)
    return lines


def _offered_lines(mentions: Iterable[Mention]) -> dict[str, set[int]]:
    """The lines of the ambiguous mentions that offered the skill.

    Every candidate counts: the search already limits the list, and a second limit here would
    turn an offered skill into a gap.
    """
    lines: dict[str, set[int]] = {}
    for mention in mentions:
        if mention.verdict == "ambiguous":
            for candidate in mention.candidates:
                lines.setdefault(candidate.uri, set()).add(mention.line)
    return lines


def _row(
    uri: str,
    required: bool,
    decisions: dict[str, Confirmation],
    exact: dict[str, set[int]],
    offered: dict[str, set[int]],
    catalogue: Catalogue,
) -> SkillRow:
    label, lang = catalogue.display_name(uri)
    state, origin, lines = _state(uri, decisions, exact, offered)
    return SkillRow(
        uri=uri,
        label=label,
        lang=lang,
        required=required,
        state=state,
        origin=origin,
        evidence_lines=tuple(sorted(lines)),
    )


def _state(
    uri: str,
    decisions: dict[str, Confirmation],
    exact: dict[str, set[int]],
    offered: dict[str, set[int]],
) -> tuple[State, Origin, set[int]]:
    """The state rule: the human decision first, then an exact mention, then an offer."""
    decision = decisions.get(uri)
    if decision is not None:
        if decision.decision == "has_not" or decision.line is None:
            return "not_found", None, set()
        return "confirmed", "user", {decision.line}
    if uri in exact:
        return "confirmed", "exact", exact[uri]
    if uri in offered:
        return "pending", None, offered[uri]
    return "not_found", None, set()
