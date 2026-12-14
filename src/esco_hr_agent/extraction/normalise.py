"""From extracted mentions to ESCO-searched mentions (T-18, DESIGN 8.1).

The model only named the skills; the verdict of each mention and its candidate list come from
`search_esco`, that is from code. A search failure is not swallowed: it is the caller's decision.

An exact label match confirms a skill without a human, and the model chose the matched term. So
the code also looks for the term in the cited line; without it the skill is only offered (Q105).
"""

import re
from collections.abc import Sequence
from typing import Final

from esco_hr_agent.domain import Mention, OccupationRef
from esco_hr_agent.extraction.schemas import ExtractedMention
from esco_hr_agent.guards.pii_text import fold
from esco_hr_agent.rag.search import SearchEsco

#: a word with the signs that are part of a name: `C++`, `C#`, also in `C#-ban` and `C++11`,
#: but not the plus between two words (`PHP+MySQL`)
_WORD: Final = re.compile(r"[^\W_]+(?:[+#]++(?![^\W\d_]))?")
_MIN_STEM: Final = 4
_SHORT_TERM: Final = 2
#: short words a term does not need: articles, conjunctions, prepositions, verb particles and
#: endings after a sign (`GDS-t`, `customer's`), as `fold` writes them
_HU_FUNCTION_WORDS: Final = frozenset({"a", "az", "es", "is", "ki", "be", "le", "el", "ra", "t"})
_EN_FUNCTION_WORDS: Final = frozenset(
    {"a", "an", "as", "at", "by", "in", "of", "on", "or", "s", "to", "up"}
)
_FUNCTION_WORDS: Final = _HU_FUNCTION_WORDS | _EN_FUNCTION_WORDS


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
    verdict, candidates = result.verdict, result.hits
    if verdict == "exact" and not (
        _names(item.text, item.hu_term) or _names(item.text, item.en_term)
    ):
        verdict, candidates = "ambiguous", candidates[:1]
    return Mention(
        line=item.line,
        text=item.text,
        hu_term=item.hu_term,
        en_term=item.en_term,
        verdict=verdict,
        candidates=candidates,
    )


def _names(line: str, term: str) -> bool:
    """Whether the line holds the words of the term, in any inflected form (STATUS Q105, Q110).

    A term of one or two words needs all of them: `Microsoft Office` does not name
    `Microsoft Excel`. A longer term needs at least half. A word of one or two characters that is
    not a function word is a name (`C#`, `R`, `3D`, `10`): it is needed whatever the length.
    """
    present = _WORD.findall(fold(line))
    words = _WORD.findall(fold(term))
    words = [word for word in words if word not in _FUNCTION_WORDS] or words
    if any(len(word) <= 2 and word not in present for word in words):
        return False
    longer = [word for word in words if len(word) > 2]
    found = sum(any(_same_stem(word, other) for other in present) for word in longer)
    needed = len(longer) if len(longer) <= _SHORT_TERM else (len(longer) + 1) // 2
    return bool(words) and found >= needed


def _same_stem(word: str, other: str) -> bool:
    """The same word, or the same first two thirds of `word`: `követése` and `követem`."""
    stem = word[: -(-2 * len(word) // 3)]
    return word == other or (len(stem) >= _MIN_STEM and other.startswith(stem))
