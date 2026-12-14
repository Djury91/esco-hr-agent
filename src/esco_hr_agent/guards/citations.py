"""The citation checker: only the sentences with a verifiable source survive (T-20, DESIGN 8.3).

The model writes a short summary from numbered facts and cites them as `[n]`. This module splits the
summary into sentences and keeps a sentence only when all five conditions hold: it has a citation,
every citation exists, every number in it stands in a cited fact, it is finished, and it says
nothing the system must not say (a rejection). Everything else is dropped with the reason.

A missed sentence boundary would let a claim without a source hide behind the citation of its
neighbour, so an uncertain place is a boundary. That can drop a true sentence; it cannot keep a
false one. What it does not see: a clause without a source inside a cited sentence (measured in F4).

Every step looks at a bounded number of characters around a mark, so the cost grows linearly.
"""

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from itertools import accumulate
from typing import Final, NamedTuple

from esco_hr_agent.guards.summary_numbers import numbers

NOTICE_NOTHING_KEPT: Final = (
    "Az összefoglalót nem tudtam forrással alátámasztani, ezért csak a táblázatot mutatom."
)


class DropReason(StrEnum):
    """Why a sentence was dropped, in the order in which the reasons are reported."""

    NO_CITATION = "no_citation"
    UNKNOWN_CITATION = "unknown_citation"
    UNSUPPORTED_NUMBER = "unsupported_number"
    TRUNCATED = "truncated"
    FORBIDDEN_PHRASE = "forbidden_phrase"


@dataclass(frozen=True, slots=True)
class Drop:
    """A dropped sentence; its text is for the developer trace only, never for the user."""

    sentence: str
    reason: DropReason
    all_reasons: tuple[DropReason, ...]


@dataclass(frozen=True, slots=True)
class CheckResult:
    """The kept and the dropped sentences in text order, and the text the user may see."""

    kept: list[str]
    dropped: list[Drop]
    kept_text: str


class _Sentence(NamedTuple):
    text: str
    finished: bool


# --- splitting ------------------------------------------------------------------------------------

_CITE: Final = r"\[[0-9]+(?:, ?[0-9]+)*\]"
_CITATION: Final = re.compile(_CITE)
_CITATIONS: Final = re.compile(rf"{_CITE}(?:,?\s*{_CITE})*")
_MARKS: Final = re.compile(r"[.!?…]+")
_SPACE: Final = re.compile(r"\s*")
_QUOTE: Final = chr(0x2019)
_OPENING: Final = re.compile(rf"[„“\"'{_QUOTE}»«(\[*_–—\-•>#`\s]*")
#: opening marks that cannot be closing ones: they show a boundary even without a space before them
_SURE_OPENING: Final = frozenset("„([–—•#")
_CLOSING: Final = frozenset(")”“\"»«*_'`" + _QUOTE)
_ABBREVIATIONS: Final = frozenset({"pl", "kb", "ún", "ill", "max", "min"})
_MAX_ABBREVIATION: Final = 3
#: `vezető.Targoncát` and `vezető.A csapat` miss a space; `Node.Js`, `ASP.NET`, `B.Sc` are names
_NEXT_WORD: Final = re.compile(r"[^\W\d_]{1,4}")
_NAME_ENDINGS: Final = frozenset({"js", "net", "io", "ai", "hu", "com"})
_MIN_WORD_BEFORE: Final = 3
_LOOK_BACK: Final = 8


def _last_word(line: str, end: int) -> str:
    """The last letters before `end`, at most one more than the longest abbreviation."""
    start = end
    while start > 0 and end - start <= _MAX_ABBREVIATION and line[start - 1].isalpha():
        start -= 1
    return line[start:end].casefold()


def _is_abbreviation(line: str, mark: re.Match[str]) -> bool:
    return mark[0] == "." and _last_word(line, mark.start()) in _ABBREVIATIONS


def _follows_citation(line: str, at: int) -> bool:
    """Whether only closing marks and spaces stand between a `]` and the position `at`."""
    for index in range(at - 1, max(-1, at - 1 - _LOOK_BACK), -1):
        if line[index] == "]":
            return True
        if line[index] not in _CLOSING and not line[index].isspace():
            return False
    return False


def _open_brackets(line: str) -> list[int]:
    """`result[i]`: how many `[` are open before position `i`."""
    steps = ((char == "[") - (char == "]") for char in line)
    return list(accumulate(steps, lambda depth, step: max(0, depth + step), initial=0))


class _Line:
    """One line of the summary, cut at its sentence boundaries."""

    def __init__(self, line: str) -> None:
        self.line = line
        self.depth = _open_brackets(line)

    def _skip_closing(self, at: int) -> int:
        while at < len(self.line) and (
            self.line[at] in _CLOSING or (self.line[at] == "]" and self.depth[at] > 0)
        ):
            at += 1
        return at

    def _skip_space(self, at: int) -> int:
        found = _SPACE.match(self.line, at)
        return found.end() if found else at

    def _starts_sentence(self, mark: re.Match[str], end: int, after: int) -> bool:
        """Whether a new sentence starts at `after`, when no citation decides it."""
        if _is_abbreviation(self.line, mark):
            return False
        first = self.line[after]
        touching = after == end
        if touching and first not in _SURE_OPENING:
            # no space: `2.5`, `Node.js`, `vezető.Targoncát`
            following = _NEXT_WORD.match(self.line, after)
            return (
                first.isupper()
                and following is not None
                and following[0].casefold() not in _NAME_ENDINGS
                and len(_last_word(self.line, mark.start())) >= _MIN_WORD_BEFORE
            )
        opening = _OPENING.match(self.line, after)
        at = opening.end() if opening else after
        if at >= len(self.line):
            return False
        return self.line[at].isupper() or self.line[at].isdigit() or first == "["

    def sentences(self) -> list[_Sentence]:
        """The sentences; only the last one can be unfinished."""
        found: list[_Sentence] = []
        start, size, finished = 0, len(self.line), False
        for mark in _MARKS.finditer(self.line):
            if mark.start() < start:
                continue
            end = self._skip_closing(mark.end())
            cited = _follows_citation(self.line, mark.start())
            sources = _CITATIONS.match(self.line, self._skip_space(end))
            if sources is not None:
                end, cited = self._skip_closing(sources.end()), True
            after = self._skip_space(end)
            if after >= size:
                finished = cited or not _is_abbreviation(self.line, mark)
                break
            if cited or self._starts_sentence(mark, end, after):
                found.append(_Sentence(self.line[start:end].strip(), True))
                start = end
        found.append(_Sentence(self.line[start:].strip(), finished))
        return [sentence for sentence in found if sentence.text]


def _split(text: str) -> list[_Sentence]:
    return [
        sentence
        for line in text.splitlines()
        if line.strip()
        for sentence in _Line(line).sentences()
    ]


def split_sentences(text: str) -> list[str]:
    """The sentences of `text`, stripped, in order; a line break always ends a sentence."""
    return [sentence.text for sentence in _split(text)]


# --- the five conditions --------------------------------------------------------------------------

#: the phrases of DESIGN 8.3 and 14.3 on folded text (no accents, lowercase, single spaces)
_FORBIDDEN: Final = re.compile(
    r"(?:el|vissza)utasit"
    r"|alkalmatlan"
    r"|\bnem (?:(?:is|lenne|volna|volt|tunik|igazan|feltetlenul|eleg|teljesen|kifejezetten) ){0,2}"
    r"(?:javas(?:ol|l)|alkalmas|ajanl|megfelel|felel meg|erdemes)"
    r"|\bne (?:hivja|vegye|alkalmazza|valassza)"
    r"|\bel (?:\w+ ){0,2}utasit(?!as)"
    r"|\butasit(?!as)\w* (?:\w+ ){0,2}el\b"
)
_MAX_CITATION_DIGITS: Final = 9


def _fold(text: str) -> str:
    """Lowercase, no accents, no invisible characters, every run of white space one space."""
    decomposed = unicodedata.normalize("NFKD", text)
    bare = "".join(
        char
        for char in decomposed
        if not unicodedata.combining(char) and unicodedata.category(char) != "Cf"
    )
    return " ".join(bare.casefold().split())


def _cited(sentence: str) -> list[int | None]:
    """The cited fact numbers; None for a number too long to be one."""
    return [
        int(number) if len(number) <= _MAX_CITATION_DIGITS else None
        for found in _CITATION.finditer(sentence)
        for number in found[0][1:-1].replace(" ", "").split(",")
    ]


class _Checker:
    """Judges sentences against one set of facts; the numbers of a fact are read once."""

    def __init__(self, facts: Mapping[int, str]) -> None:
        self._facts = facts
        self._numbers: dict[int, frozenset[str]] = {}

    def _supports(self, number: int) -> frozenset[str]:
        if number not in self._numbers:
            self._numbers[number] = numbers(self._facts[number])
        return self._numbers[number]

    def reasons(self, sentence: _Sentence) -> tuple[DropReason, ...]:
        """Every reason to drop the sentence, in the order of `DropReason`; empty when it stays."""
        cited = _cited(sentence.text)
        known = {number for number in cited if number is not None and number in self._facts}
        claimed = numbers(_CITATION.sub(" ", sentence.text))
        supported = frozenset[str]().union(*(self._supports(number) for number in known))
        failed = {
            DropReason.NO_CITATION: not cited,
            DropReason.UNKNOWN_CITATION: any(number not in known for number in cited),
            DropReason.UNSUPPORTED_NUMBER: not claimed <= supported,
            DropReason.TRUNCATED: not sentence.finished,
            DropReason.FORBIDDEN_PHRASE: _FORBIDDEN.search(_fold(sentence.text)) is not None,
        }
        return tuple(reason for reason in DropReason if failed[reason])


def check_summary(text: str, facts: Mapping[int, str]) -> CheckResult:
    """Keep the sentences of `text` that `facts` (number -> fact, as in the prompt) support."""
    checker = _Checker(facts)
    kept: list[str] = []
    dropped: list[Drop] = []
    for sentence in _split(text):
        reasons = checker.reasons(sentence)
        if reasons:
            dropped.append(Drop(sentence.text, reasons[0], reasons))
        else:
            kept.append(sentence.text)
    return CheckResult(kept, dropped, " ".join(kept))


def notice(kept: Sequence[str], dropped: Sequence[Drop]) -> str:
    """What the user reads about the dropped sentences; empty when there is nothing to say."""
    if not kept:
        return NOTICE_NOTHING_KEPT
    if not dropped:
        return ""
    return (
        f"Az összefoglalóból {len(dropped)} mondatot kihagytam, mert nem volt mögötte "
        "ellenőrizhető forrás."
    )
