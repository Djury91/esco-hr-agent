"""The citation checker: only the sentences with a verifiable source survive (T-20, DESIGN 8.3).

The model writes a short summary from numbered facts and cites them as `[n]`. This module splits the
summary into sentences and keeps a sentence only when all five conditions hold: it has a citation,
every citation exists, every number in it stands in a cited fact, it is finished, and it says
nothing the system must not say (a rejection). Everything else is dropped with the reason.

A missed sentence boundary would let a claim without a source hide behind the citation of its
neighbour, so an uncertain place is a boundary. That can drop a true sentence; it cannot keep a
false one. The text is judged and shown without hidden characters (`guards/characters.py`).

What it does not see (measured in F4): a clause without a source inside a cited sentence, and a
judgement in words that are not on the list of forbidden phrases, which is a list and no more.

Every step looks at a bounded number of characters around a mark, so the cost grows linearly.
"""

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from itertools import accumulate
from typing import Final, NamedTuple

from esco_hr_agent.guards.characters import BLANK, latin_look_alikes, without_hidden
from esco_hr_agent.guards.summary_numbers import fractions, numbers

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
#: the full stop of these is never a boundary
_ABBREVIATIONS: Final = frozenset({"pl", "kb", "ún", "ill", "max", "min", "dr", "id", "ifj", "özv"})
#: the full stop of these is no boundary before a lowercase word (`kft`, `stb` have no vowel)
_SHORTENED: Final = frozenset({
    "okl", "prof", "old", "fej", "inc", "tel", "ford", "ált", "isk", "kir", "ker", "közp",
    "jan", "febr", "márc", "ápr", "máj", "jún", "júl", "aug", "szept", "okt", "nov", "dec",
})  # fmt: skip
_VOWELS: Final = frozenset("aáeéiíoóöőuúüű")
_MAX_WORD_READ: Final = 7
#: `vezető.Targoncát` and `vezető.A csapat` miss a space; `Node.Js`, `ASP.NET`, `B.Sc` are names
_NEXT_WORD: Final = re.compile(r"[^\W\d_]{1,5}")
_NAME_ENDINGS: Final = frozenset({"js", "net", "io", "ai", "hu", "eu", "com", "org", "html"})
_MIN_WORD: Final = 3
_LOOK_BACK: Final = 8
#: the number of a list item (`2. A jelölt ...`) is no sentence and no claim
_LIST_MARKER: Final = re.compile(r"\s*(?:[\-*•–>]\s+)?[0-9]{1,2}[.)]\s+")
#: full-width and small forms of the closing marks, and the space that is none
_PLAIN_MARKS: Final = str.maketrans(
    {0xFF0E: ".", 0x3002: ".", 0xFF61: ".", 0xFE52: ".", 0x2024: ".", 0xFF01: "!", 0xFE57: "!"}
    | {0xFF1F: "?", 0xFE56: "?", ord(BLANK): " "}
)


def _last_word(line: str, end: int) -> str:
    """The last letters before `end`, in lowercase: at most `_MAX_WORD_READ` of them."""
    start = end
    while start > 0 and end - start < _MAX_WORD_READ and line[start - 1].isalpha():
        start -= 1
    return line[start:end].casefold()


def _is_abbreviation(line: str, mark: re.Match[str]) -> bool:
    return mark[0] == "." and _last_word(line, mark.start()) in _ABBREVIATIONS


def _is_whole_word(word: str) -> bool:
    """Whether a full stop after `word` ends a sentence rather than an abbreviation."""
    return len(word) >= _MIN_WORD and word not in _SHORTENED and not _VOWELS.isdisjoint(word)


def _without_list_marker(line: str) -> str:
    """The line without its list number; `3. helyen végzett` is an ordinal and stays."""
    marker = _LIST_MARKER.match(line)
    if marker is None:
        return line
    opening = _OPENING.match(line, marker.end())
    first = line[opening.end() : opening.end() + 1] if opening else ""
    return line[marker.end() :] if first.isupper() else line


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
        word = _last_word(self.line, mark.start())
        if after == end and self.line[after] not in _SURE_OPENING:
            return self._misses_space(word, after)
        opening = _OPENING.match(self.line, after)
        at = opening.end() if opening else after
        if at >= len(self.line):
            return False
        first = self.line[at]
        if first.isupper() or first.isdigit() or self.line[after] == "[":
            return True
        return first.isalpha() and (mark[0] != "." or _is_whole_word(word))

    def _misses_space(self, word: str, after: int) -> bool:
        """`vezető.Targoncát`, `vezető.szakács`, `vezető.5 éve`; not `2.5`, `Node.js`, `B.Sc`."""
        if self.line[after].isdigit():
            return _is_whole_word(word)
        following = _NEXT_WORD.match(self.line, after)
        if following is None or following[0].casefold() in _NAME_ENDINGS:
            return False
        if following[0][0].isupper():
            return len(word) >= _MIN_WORD
        return len(following[0]) >= _MIN_WORD and _is_whole_word(word)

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
                again = _MARKS.match(self.line, end)  # `…, stb. [1].`
                end = self._skip_closing(again.end()) if again else end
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
    read = without_hidden(text).translate(_PLAIN_MARKS)
    return [
        sentence
        for line in read.splitlines()
        if line.strip()
        for sentence in _Line(_without_list_marker(line)).sentences()
    ]


def split_sentences(text: str) -> list[str]:
    """The sentences of `text` in order, without hidden characters, outer spaces and list numbers.

    A line break always ends a sentence.
    """
    return [sentence.text for sentence in _split(text)]


# --- the five conditions --------------------------------------------------------------------------

#: the phrases of DESIGN 8.3 and 14.3 on folded text (no accents, lowercase, single spaces)
_FORBIDDEN: Final = re.compile(
    r"(?:el|vissza)utasit"
    r"|alkalmatlan"
    r"|\bnem (?!csak |csupan )(?:\w+ ){0,4}"
    r"(?:javas(?:ol|l)|alkalmas|ajanl|megfelel|felel meg|erdemes|tanacsos|tesz eleget|hiv\w* be\b)"
    r"|\bne (?:hiv|vegy|alkalmazz|valassz)"
    r"|\bkizar(?!olag)|\bki (?:kell|kellene|lehet) zarni"
    r"|\bfelesleges (?:behiv|meghiv|felven)"
    r"|\breject|\bunsuitable|\bunfit\b|\bnot (?:\w+ ){0,2}(?:suitable|recommend)"
    r"|\bel (?:\w+ ){0,2}utasit(?!as)"
    r"|\butasit(?!as)\w* (?:\w+ ){0,2}el\b"
)
_MAX_CITATION_DIGITS: Final = 9


def _fold(text: str) -> str:
    """Lowercase, no accents, no invisible characters, every run of white space one space."""
    decomposed = unicodedata.normalize("NFKD", latin_look_alikes(without_hidden(text)))
    bare = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(bare.casefold().split())


def _cited(sentence: str) -> list[int | None]:
    """The cited fact numbers; None for a number too long to be one."""
    return [
        int(number) if len(number) <= _MAX_CITATION_DIGITS else None
        for found in _CITATION.finditer(sentence)
        for number in found[0][1:-1].replace(" ", "").split(",")
    ]


class _Support(NamedTuple):
    """What a fact holds for the sentences that cite it."""

    numbers: frozenset[str]
    fractions: frozenset[str]


class _Checker:
    """Judges sentences against one set of facts; the numbers of a fact are read once."""

    def __init__(self, facts: Mapping[int, str]) -> None:
        self._facts = facts
        self._support: dict[int, _Support] = {}

    def _read(self, number: int) -> _Support:
        if number not in self._support:
            fact = self._facts[number]
            self._support[number] = _Support(numbers(fact), fractions(fact))
        return self._support[number]

    def _is_supported(self, sentence: str, cited: set[int]) -> bool:
        """Every number stands in a cited fact; a fraction as the same pair, if they have one."""
        claim = _CITATION.sub(" ", sentence)
        facts = [self._read(number) for number in cited]
        pairs = frozenset[str]().union(*(fact.fractions for fact in facts))
        known = pairs.union(*(fact.numbers for fact in facts))
        return numbers(claim) <= known and (not pairs or fractions(claim) <= pairs)

    def reasons(self, sentence: _Sentence) -> tuple[DropReason, ...]:
        """Every reason to drop the sentence, in the order of `DropReason`; empty when it stays."""
        cited = _cited(sentence.text)
        known = {number for number in cited if number is not None and number in self._facts}
        failed = {
            DropReason.NO_CITATION: not cited,
            DropReason.UNKNOWN_CITATION: any(number not in known for number in cited),
            DropReason.UNSUPPORTED_NUMBER: not self._is_supported(sentence.text, known),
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


def cited_numbers(kept: Sequence[str]) -> tuple[int, ...]:
    """The fact numbers that kept sentences cite, once each, in ascending order."""
    numbers = {number for sentence in kept for number in _cited(sentence)}
    return tuple(sorted(number for number in numbers if number is not None))


def notice(kept: Sequence[str], dropped: Sequence[object]) -> str:
    """What the user reads about the dropped sentences; empty when there is nothing to say.

    Only the number of `dropped` is read, so a caller may pass the reasons alone.
    """
    if not kept:
        return NOTICE_NOTHING_KEPT
    if not dropped:
        return ""
    return (
        f"Az összefoglalóból {len(dropped)} mondatot kihagytam, mert nem volt mögötte "
        "ellenőrizhető forrás."
    )
