"""What the masking rules share (T-14): the normalised view of a text, spans and folded words."""

import unicodedata
from dataclasses import dataclass
from typing import Final

from esco_hr_agent.domain import PiiKind
from esco_hr_agent.guards.characters import BLANK, is_hidden, latin_look_alikes, plain_form

#: the line breaks of `str.splitlines`, as the inside of a character class and as a set
LB: Final = r"\n\r\x0b\x0c\x1c-\x1e\x85\u2028\u2029"
LB_SET: Final = frozenset("\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029")
#: the start of a line, for any of these breaks
BOL: Final = rf"(?<![^{LB}])"

_SPACE_LIKE: Final = frozenset("\u00a0\u202f\u2007\u2009\u3000\u2002\u2003\u2008\u200a" + BLANK)
_HYPHEN_LIKE: Final = frozenset("\u2010\u2011")


@dataclass(frozen=True, slots=True, repr=False)
class Span:
    """One value to mask, in view positions. `key` makes equal values share a placeholder."""

    start: int
    end: int
    kind: PiiKind
    key: str
    priority: int


@dataclass(frozen=True, slots=True, repr=False)
class View:
    """The normalised text and, for every character, the range of the original it came from."""

    text: str
    starts: list[int]
    ends: list[int]


def _flush(group: list[str], first: int, last: int, view: list[str], where: View) -> None:
    if not group:
        return
    composed = unicodedata.normalize("NFC", "".join(group))
    if composed in _SPACE_LIKE:
        composed = " "
    elif composed in _HYPHEN_LIKE:
        composed = "-"
    for char in composed:
        view.append(plain_form(char))
        where.starts.append(first)
        where.ends.append(last)


def build_view(text: str) -> View:
    """Composed (NFC), without hidden characters, with plain spaces, hyphens and letters."""
    where = View("", [], [])
    chars: list[str] = []
    group: list[str] = []
    first = last = 0
    for index, char in enumerate(text):
        if is_hidden(char):
            if group:
                last = index + 1
            continue
        if group and unicodedata.combining(char):
            group.append(char)
            last = index + 1
            continue
        _flush(group, first, last, chars, where)
        group, first, last = [char], index, index + 1
    _flush(group, first, last, chars, where)
    return View(latin_look_alikes("".join(chars)), where.starts, where.ends)


def fold(word: str) -> str:
    """Case and accent blind form: `Annának` and `ANNANAK` are the same word."""
    decomposed = unicodedata.normalize("NFKD", word.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))
