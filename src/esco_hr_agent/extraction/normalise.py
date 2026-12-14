"""From extracted mentions to ESCO-searched mentions (T-18, DESIGN 8.1).

The model only named the skills; the verdict of each mention and its candidate list come from
`search_esco`, that is from code. A search failure is not swallowed: it is the caller's decision.
"""

from collections.abc import Sequence

from esco_hr_agent.domain import Mention, OccupationRef
from esco_hr_agent.extraction.schemas import ExtractedMention
from esco_hr_agent.rag.search import SearchEsco


async def normalise_mentions(
    mentions: Sequence[ExtractedMention], occupation: OccupationRef | None, search: SearchEsco
) -> tuple[Mention, ...]:
    """Search every mention in ESCO, in input order, one search each.

    With an occupation the search is limited to its essential and optional skills (a lower
    `tau_low` applies); without one the whole skill catalogue is searched.
    """
    allowed = (
        None if occupation is None else (*occupation.essential_skills, *occupation.optional_skills)
    )
    return tuple([await _normalised(item, allowed, search) for item in mentions])


async def _normalised(
    item: ExtractedMention, allowed: Sequence[str] | None, search: SearchEsco
) -> Mention:
    result = await search(
        item.hu_term,
        "skill",
        allowed,
        exact_terms=(item.hu_term, item.en_term),
        en_query=item.en_term,
    )
    return Mention(
        line=item.line,
        text=item.text,
        hu_term=item.hu_term,
        en_term=item.en_term,
        verdict=result.verdict,
        candidates=result.hits,
    )
