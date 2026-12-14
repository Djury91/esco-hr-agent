"""The numbered facts of the summary and the check of what the model wrote from them (T-21).

`build_facts` is the one place where the facts are made, in code, from the state and the
catalogue: nothing of the user's message or of a CV is in them. The model gets the numbers and the
texts, never a URI; a fact keeps its URI here so that the answer can name its source.

`vet_summary` keeps the sentences that the facts support (`guards/citations.py`) and adds the two
rules of the card: a sentence with a link is dropped, and so is the last sentence of a reply that
was cut off at the token limit, even if it looks whole. A dropped sentence is only counted: its
text is not kept, so it cannot reach the answer, the state or a log.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import islice
from typing import Final

from esco_hr_agent.domain import CandidateAssessment, OccupationRef
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.graph import messages
from esco_hr_agent.graph.state import AgentState
from esco_hr_agent.guards.citations import (
    DropReason,
    check_summary,
    cited_numbers,
    notice,
    split_sentences,
)
from esco_hr_agent.llm.prompts import tagged

MAX_FACTS: Final = 12
URI_IN_SUMMARY: Final = "uri_in_summary"
_DESCRIPTION_LIMIT: Final = 300
_MISSING_LISTED: Final = 3
_LINK_MARKS: Final = ("://", "www.")


@dataclass(frozen=True, slots=True)
class Fact:
    """One numbered fact: the text the model reads and the ESCO item it is about, if any."""

    text: str
    uri: str | None = None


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


# --- the facts ------------------------------------------------------------------------------------


def description_of(catalogue: Catalogue, uri: str) -> str:
    """The description of an occupation on one line; Hungarian, else English, else empty."""
    description = catalogue.get_occupation(uri).description
    return " ".join((description.hu or description.en or "").split())


def _first_sentences(text: str, limit: int) -> str:
    """Whole sentences from the start of `text` while they fit in `limit` characters.

    The first one stays even if it is longer (79 of 3039 occupations, 611 characters at most):
    without it the model has nothing to say what the occupation does and makes it up.
    """
    chosen: list[str] = []
    length = 0
    for sentence in split_sentences(text):
        grown = length + len(sentence) + (1 if chosen else 0)
        if chosen and grown > limit:
            break
        chosen.append(sentence)
        length = grown
    return " ".join(chosen)


def _profile_facts(catalogue: Catalogue, occupation: OccupationRef) -> list[Fact]:
    """The occupation, its description, the two counts, then the essential skills one by one."""
    uri = occupation.uri
    facts = [Fact(messages.fact_occupation(occupation.label, occupation.isco_code), uri)]
    description = _first_sentences(description_of(catalogue, uri), _DESCRIPTION_LIMIT)
    if description:
        facts.append(Fact(messages.fact_description(description), uri))
    facts.append(Fact(messages.fact_essential_count(len(occupation.essential_skills)), uri))
    facts.append(Fact(messages.fact_optional_count(len(occupation.optional_skills)), uri))
    facts.extend(
        Fact(messages.fact_essential_skill(catalogue.display_name(skill)[0]), skill)
        for skill in occupation.essential_skills
    )
    return facts


def _match_facts(
    occupation: OccupationRef, candidates: Sequence[CandidateAssessment]
) -> list[Fact]:
    """The occupation, then for each candidate with a number: coverage and skills without proof."""
    facts = [Fact(messages.fact_occupation(occupation.label, ""), occupation.uri)]
    for candidate in candidates:
        counts = essential_counts(candidate)
        if counts is None:
            continue
        facts.append(Fact(messages.fact_coverage(candidate.alias, *counts)))
        unproven = [
            row.label for row in candidate.rows if row.required and row.state == "not_found"
        ]
        if unproven:
            labels = ", ".join(unproven[:_MISSING_LISTED])
            facts.append(Fact(messages.fact_not_found(candidate.alias, labels)))
    return facts


def build_facts(state: AgentState, catalogue: Catalogue) -> dict[int, Fact]:
    """The facts of the run as `{number: fact}`, at most `MAX_FACTS`; empty when there is none."""
    plan, occupation = state.get("plan"), state.get("selected_occupation")
    facts: list[Fact] = []
    if plan is not None and occupation is not None:
        if plan.intent == "job_profile":
            facts = _profile_facts(catalogue, occupation)
        elif plan.intent == "cv_match":
            facts = _match_facts(occupation, state.get("candidates", []))
    return dict(enumerate(islice(facts, MAX_FACTS), start=1))


def shown_texts(facts: Mapping[int, Fact]) -> dict[int, str]:
    """The texts as the model reads them: `tagged` may change characters, and the checker must
    get exactly the changed text."""
    return {
        number: tagged("fact", fact.text).removeprefix("<fact>").removesuffix("</fact>")
        for number, fact in facts.items()
    }


# --- the check of the summary ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Vetted:
    """What stays of a summary: the kept sentences, the numbers they cite, and why others went."""

    kept_text: str
    cited: tuple[int, ...]
    dropped: tuple[str, ...]
    notice: str


def _has_link(sentence: str) -> bool:
    folded = sentence.casefold()
    return any(mark in folded for mark in _LINK_MARKS)


def vet_summary(text: str, truncated: bool, facts: Mapping[int, str]) -> Vetted:
    """Keep the sentences of `text` that the shown `facts` support; count and name the others."""
    sentences = split_sentences(text)
    reasons: list[str] = []
    if truncated and sentences:
        reasons.append(DropReason.TRUNCATED.value)
        sentences = sentences[:-1]
    reasons.extend(URI_IN_SUMMARY for sentence in sentences if _has_link(sentence))
    plain = [sentence for sentence in sentences if not _has_link(sentence)]
    checked = check_summary("\n".join(plain), facts)
    reasons.extend(drop.reason.value for drop in checked.dropped)
    return Vetted(
        kept_text=checked.kept_text,
        cited=cited_numbers(checked.kept),
        dropped=tuple(reasons),
        notice=notice(checked.kept, reasons),
    )
