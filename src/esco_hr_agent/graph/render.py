"""The sections of the answer, from domain objects (T-21, DESIGN 4.2, 11.3).

Everything here is a template: no model, no I/O beyond the names the catalogue gives. The gap and
the coverage are read from the stored assessment, never computed again. A URI reaches a section only
through `vetted_occupation` and `vetted_candidate`, which leave out what the catalogue does not
know; they report how many items they left out.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from esco_hr_agent.domain import (
    AnswerSection,
    CandidateAssessment,
    Citation,
    Comparison,
    Mention,
    OccupationRef,
    SkillRow,
)
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.graph import messages
from esco_hr_agent.tools.questions import template_question
from esco_hr_agent.tools.skill_gap import fully_read

_STATES = ("confirmed", "pending", "not_found")
_INDENT = "  "


# --- only what the catalogue knows ----------------------------------------------------------------


def _known(catalogue: Catalogue, uris: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(uri for uri in uris if catalogue.exists(uri))


def vetted_occupation(catalogue: Catalogue, occupation: OccupationRef) -> tuple[OccupationRef, int]:
    """The occupation without the skills the catalogue does not know, and how many were left out."""
    essential = _known(catalogue, occupation.essential_skills)
    optional = _known(catalogue, occupation.optional_skills)
    left_out = len(occupation.essential_skills) + len(occupation.optional_skills)
    left_out -= len(essential) + len(optional)
    vetted = occupation.model_copy(
        update={"essential_skills": essential, "optional_skills": optional}
    )
    return vetted, left_out


def vetted_candidate(
    catalogue: Catalogue, candidate: CandidateAssessment
) -> tuple[CandidateAssessment, int]:
    """The candidate without the rows of unknown skills; the stored gap stays as it is."""
    rows = tuple(row for row in candidate.rows if catalogue.exists(row.uri))
    return candidate.model_copy(update={"rows": rows}), len(candidate.rows) - len(rows)


# --- the counts: one source for every coverage sentence -------------------------------------------


def essential_counts(candidate: CandidateAssessment) -> tuple[int, int] | None:
    """The confirmed and all essential skills of a candidate; `None` while there is no number.

    They are read from the stored gap, never recomputed from the rows.
    """
    gap = candidate.gap
    if gap is None or gap.essential_coverage is None:
        return None
    matched = len(gap.essential_matched)
    return matched, matched + len(gap.essential_not_found)


# --- the occupation and its skills ----------------------------------------------------------------


def occupation_section(occupation: OccupationRef, description: str = "") -> AnswerSection:
    """The name (marked if it is English), the ISCO code, the ESCO URI and the description."""
    text = messages.occupation_lines(
        occupation.label,
        occupation.isco_code,
        occupation.uri,
        occupation.lang == "en",
        description,
    )
    return AnswerSection(title=messages.SECTION_OCCUPATION, text=text)


def skills_section(catalogue: Catalogue, title: str, uris: tuple[str, ...]) -> AnswerSection:
    """A table of skills by name and URI."""
    if not uris:
        return AnswerSection(title=title, text=messages.NO_SKILLS)
    lines = []
    for uri in uris:
        label, language = catalogue.display_name(uri)
        lines.append(messages.skill_line(label, uri, language == "en"))
    return AnswerSection(title=title, text="\n".join(lines))


# --- one candidate --------------------------------------------------------------------------------


def _row_line(row: SkillRow) -> str:
    if row.state == "confirmed":
        return messages.confirmed_row(row.label, row.uri, row.evidence_lines)
    if row.state == "pending":
        return messages.pending_row(row.label, row.uri, row.evidence_lines)
    return messages.not_found_row(row.label, row.uri)


def _row_lines(row: SkillRow, *, asks: bool) -> list[str]:
    """The line of a row; under a skill without evidence the question for the interview."""
    line = _row_line(row)
    if asks and row.state == "not_found":
        return [line, f"{_INDENT}{template_question(row.label)}"]
    return [line]


def _head_lines(candidate: CandidateAssessment, rows: Sequence[SkillRow]) -> list[str]:
    """The number once there is one, else the counts and the notes that change how rows read."""
    counts = essential_counts(candidate)
    if counts is not None:
        return [messages.coverage_sentence(*counts)]
    lines = [messages.skill_counts(*(sum(row.state == state for row in rows) for state in _STATES))]
    if any(row.state == "pending" for row in rows):
        lines.append(messages.PENDING_NOTE)
    if not fully_read(candidate):
        lines.append(messages.half_read_note(candidate.unread_lines))
    return lines


def candidate_section(
    candidate: CandidateAssessment, injection_lines: tuple[int, ...]
) -> AnswerSection:
    """The essential skills of one candidate; no recommendation, no judgement."""
    if candidate.status == "unreadable":
        return AnswerSection(title=candidate.alias, text=messages.CANDIDATE_UNREADABLE)
    if candidate.status == "llm_error":
        return AnswerSection(title=candidate.alias, text=messages.CANDIDATE_NOT_ASSESSED)
    rows = [row for row in candidate.rows if row.required]
    lines = _head_lines(candidate, rows)
    if injection_lines:
        lines.append(messages.injection_note(injection_lines))
    asks = essential_counts(candidate) is not None
    for row in rows:
        lines.extend(_row_lines(row, asks=asks))
    return AnswerSection(title=candidate.alias, text="\n".join(lines))


# --- the skills of a CV, without an occupation (T-34) ---------------------------------------------


@dataclass(frozen=True, slots=True)
class Suggestion:
    """An ESCO skill the code suggests for a CV: the lines that evidence it, and whether a label of
    the skill was matched exactly (`exact`) or the skill is only the best candidate."""

    uri: str
    label: str
    lang: str
    lines: tuple[int, ...]
    exact: bool


def is_skills_only(candidate: CandidateAssessment) -> bool:
    """Whether the candidate comes from a run without an occupation (`cv_skills`)."""
    return candidate.occupation_uri is None


def suggestions_of(candidate: CandidateAssessment) -> tuple[Suggestion, ...]:
    """The skills the mentions point to, each once, in the order of their first CV line.

    A mention with a verdict gives its first (best) candidate; the same skill found on several
    lines is one suggestion with all the lines. An `insufficient` mention gives none.
    """
    found: dict[str, Suggestion] = {}
    for mention in sorted(candidate.mentions, key=lambda item: item.line):
        if mention.verdict == "insufficient" or not mention.candidates:
            continue
        best, exact = mention.candidates[0], mention.verdict == "exact"
        before = found.get(best.uri)
        lines = (mention.line,) if before is None else tuple(sorted({*before.lines, mention.line}))
        exact = exact or (before is not None and before.exact)
        found[best.uri] = Suggestion(best.uri, best.label, best.lang, lines, exact)
    return tuple(found.values())


def unmatched_of(candidate: CandidateAssessment) -> tuple[Mention, ...]:
    """The mentions no ESCO skill matched, in CV line order."""
    return tuple(sorted(candidate.unmatched, key=lambda mention: mention.line))


def vetted_suggestions(
    catalogue: Catalogue, suggestions: Sequence[Suggestion]
) -> tuple[tuple[Suggestion, ...], int]:
    """The suggestions the catalogue knows, and how many were left out."""
    kept = tuple(item for item in suggestions if catalogue.exists(item.uri, "skill"))
    return kept, len(suggestions) - len(kept)


def cv_skills_section(
    candidate: CandidateAssessment,
    suggestions: Sequence[Suggestion],
    injection_lines: tuple[int, ...],
) -> AnswerSection:
    """The suggested skills of one CV, then the mentions that matched nothing; no coverage."""
    if candidate.status == "unreadable":
        return AnswerSection(title=candidate.alias, text=messages.CANDIDATE_UNREADABLE)
    if candidate.status == "llm_error":
        return AnswerSection(title=candidate.alias, text=messages.CANDIDATE_NOT_ASSESSED)
    lines: list[str] = []
    if candidate.unread_lines:
        lines.append(messages.skills_half_read_note(candidate.unread_lines))
    if injection_lines:
        lines.append(messages.injection_note(injection_lines))
    if suggestions:
        lines.append(messages.SUGGESTION_NOTE)
    lines.extend(
        messages.suggestion_row(item.label, item.uri, item.lines, item.lang == "en")
        for item in suggestions
    )
    unmatched = unmatched_of(candidate)
    if unmatched:
        lines.append(messages.UNMATCHED_HEAD)
        lines.extend(messages.unmatched_row(mention.line, mention.text) for mention in unmatched)
    if not suggestions and not unmatched:
        lines.append(messages.NO_SKILL_IN_CV)
    return AnswerSection(title=candidate.alias, text="\n".join(lines))


# --- the comparison -------------------------------------------------------------------------------


def _reason(candidate: CandidateAssessment) -> str | None:
    """Why the candidate has no number, or `None` if there is one."""
    if essential_counts(candidate) is not None:
        return None
    gap = candidate.gap
    if gap is None:
        return messages.reason_not_assessed(candidate.alias)
    if gap.essential_pending:
        return messages.reason_waiting(
            candidate.alias, len(gap.essential_pending), not fully_read(candidate)
        )
    if candidate.unread_lines:
        return messages.reason_half_read(candidate.alias)
    return messages.reason_no_skill(candidate.alias)


def comparison_section(
    candidates: Sequence[CandidateAssessment], comparison: Comparison | None
) -> AnswerSection:
    """The order of the candidates, or the sentence that says why there is none."""
    if comparison is None:
        reasons = [reason for reason in map(_reason, candidates) if reason is not None]
        text = messages.no_comparison(messages.REASON_SEPARATOR.join(reasons))
        return AnswerSection(title=messages.SECTION_COMPARISON, text=text)
    counts = {
        candidate.cv_id: found
        for candidate in candidates
        if (found := essential_counts(candidate)) is not None
    }
    lines = [
        messages.comparison_row(row.rank, row.alias, *counts[row.cv_id], row.tied)
        for row in comparison.rows
    ]
    text = "\n".join([*lines, messages.COMPARISON_NOTE])
    return AnswerSection(title=messages.SECTION_COMPARISON, text=text)


# --- the summary ----------------------------------------------------------------------------------


def summary_section(kept_text: str, notice: str, sources: Sequence[Citation]) -> AnswerSection:
    """The kept sentences, the list of what the numbers mean, and the notice about the rest."""
    parts = [kept_text] if kept_text else []
    if sources:
        listed = "\n".join(messages.source_line(c.number, c.text) for c in sources)
        parts.append(messages.titled(messages.SOURCES, listed))
    if notice:
        parts.append(notice)
    return AnswerSection(title=messages.SECTION_SUMMARY, text="\n".join(parts))


def unavailable_summary_section() -> AnswerSection:
    """The place of the summary when it could not be made."""
    return AnswerSection(title=messages.SECTION_SUMMARY, text=messages.SUMMARY_UNAVAILABLE)
