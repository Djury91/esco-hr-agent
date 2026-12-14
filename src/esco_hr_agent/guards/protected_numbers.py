"""Numbers as the protected-attribute rules read them: digits and Hungarian or English words (T-15).

Only what an age needs: whether a token is a number at all, and whether it is a plausible age of
an applicant (`34`, `huszonhét`, `thirty`) and not a small count (`két gyermek`, `6 éves`).
"""

import re
from typing import Final

from esco_hr_agent.guards.protected_fields import NUM, Tok

_UNITS: Final = ("egy", "ket", "harom", "negy", "ot", "hat", "het", "nyolc", "kilenc")
_TENS: Final = ("tizen", "huszon", "harminc", "negyven", "otven", "hatvan", "hetven", "nyolcvan")
_ELEVEN_TO_THIRTEEN: Final = frozenset({"tizenegy", "tizenket", "tizenharom"})
SMALL_NUMERALS: Final = frozenset(
    {*_UNITS, "ketto", "tiz", "one", "two", "three", "four", "five", "six", "seven", "eight"}
    | {"nine", "ten", "eleven", "twelve", "thirteen"}
    | _ELEVEN_TO_THIRTEEN
)
BIG_NUMERALS: Final = frozenset(
    ({t + u for t in _TENS for u in _UNITS} - _ELEVEN_TO_THIRTEEN)
    | {"husz", "harminc", "negyven", "otven", "hatvan", "hetven", "nyolcvan", "kilencven"}
    | {"kilencvenegy", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"}
    | {"twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"}
)
MIN_AGE, MAX_AGE = 14, 110
#: `34`, `34-éves`, `34-year-old`: the number and the optional age suffix
DIGIT_AGE: Final = re.compile(r"(?P<n>\d{1,3})(?:-?(?P<eves>eves|evesen)|-years?-old)?")
_ACCUSATIVE: Final = re.compile(r"(?P<n>\d{1,3})-[aeo]?t")
_ACCUSATIVE_CUTS: Final = (0, 1, 2)


def adult(number: int) -> bool:
    """Whether `number` can be the age of someone who applies for a job."""
    return MIN_AGE <= number <= MAX_AGE


def big_numeral(folded: str) -> bool:
    """A numeral word of 14 or more, also with an accusative ending (`hatvanat`)."""
    return any(folded[: len(folded) - cut] in BIG_NUMERALS for cut in _ACCUSATIVE_CUTS)


def accusative_age(folded: str) -> bool:
    """`38-at`, `45-öt`: an age in digits with an accusative ending."""
    found = _ACCUSATIVE.fullmatch(folded)
    return found is not None and adult(int(found["n"]))


def is_numeral(token: Tok, *, only_ages: bool) -> bool:
    """A number token; with `only_ages` one that can be an applicant's age."""
    if token.kind == NUM:
        digits = DIGIT_AGE.fullmatch(token.folded)
        if digits is None or "-" in token.folded:
            return False
        return not only_ages or adult(int(digits["n"]))
    if only_ages:
        return big_numeral(token.folded)
    return token.folded in BIG_NUMERALS or token.folded in SMALL_NUMERALS
