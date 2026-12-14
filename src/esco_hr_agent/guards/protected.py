"""Remove the protected attributes of the applicant from a CV text (T-15, DESIGN 14.3).

Age, gender, origin, citizenship, health, marital status, children, religion, a photo and the
mother's name never enter matching (PRINCIPLES 6), so the code takes them out before anything
else is done with the text. The unit of removal is a line (`Label: value`) or a clause: the text
between two of `, ; : . ! ? | – (` and `)`; a modifier such as `34 éves` in "Egy 34 éves szakács
vagyok" goes alone. The separator that joined a removed clause goes with it, nothing else is
touched (no change of case, no new word) and the line breaks never change.

What is protected is decided by `protected_clause` (word lists and structures), what is a field
by `protected_fields`. This module cuts: it splits a line into clauses, asks for a verdict on
each, and deletes the removed ones with their joining separator.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Final, NamedTuple

from esco_hr_agent.guards.pii_text import LB, build_view
from esco_hr_agent.guards.protected_clause import (
    MODS_VERDICT,
    NO_VERDICT,
    PENDING_VERDICT,
    WHOLE_VERDICT,
    Verdict,
    is_verb,
    judge,
)
from esco_hr_agent.guards.protected_fields import (
    NUM,
    PUNCT,
    WORD,
    Field,
    Tok,
    find_fields,
    is_sentence_end,
    tokenize,
)
from esco_hr_agent.guards.protected_words import word_set


class Removal(NamedTuple):
    """The cleaned text and the number of removed pieces per attribute type."""

    text: str
    counts: dict[str, int]


_BULLETS: Final = "".join(chr(code) for code in (0x2022, 0xB7, 0x25AA, 0x25E6, 0x2023))
_DASHES: Final = "".join(chr(code) for code in (0x2013, 0x2014))
_PREFIX: Final = re.compile(rf"[\s\-*#>{_BULLETS}{_DASHES}]*(?:\d{{1,2}}[.)]\s+)?")
_LINE_BREAKS: Final = re.compile(f"([{LB}])")
_DELIMITERS: Final = frozenset(",;:!?|" + _DASHES + _BULLETS + chr(0x2026))
_MAX_DEPTH: Final = 3
_ONLY_AGE: Final = frozenset({"age"})
_RANKS: Final = ((".!?" + chr(0x2026), 5), (";|", 4), (":", 3), (_DASHES, 2), (",", 1))


@dataclass
class _Unit:
    """A clause, a field or a parenthesis group of one line: view positions and its fate."""

    start: int
    end: int
    verdict: Verdict
    removed: bool = False
    firm: bool = False
    group: bool = False
    cuts: list[tuple[int, int]] = field(default_factory=list)


class _Line:
    """One line in view positions: tokens, fields and the matching parentheses."""

    def __init__(self, text: str) -> None:
        self.text = text
        prefix = _PREFIX.match(text)
        self.tokens = tokenize(text, prefix.end() if prefix else 0)
        self.fields = {f.first: f for f in find_fields(self.tokens)}
        self.pairs = self._pairs()
        self.counts: dict[str, int] = {}

    def _pairs(self) -> dict[int, int]:
        """Index of an opening parenthesis -> its closing one (at most `_MAX_DEPTH` deep)."""
        pairs: dict[int, int] = {}
        stack: list[int] = []
        for index, token in enumerate(self.tokens):
            if token.text == "(":
                stack.append(index)
            elif token.text == ")" and stack:
                opened = stack.pop()
                if len(stack) < _MAX_DEPTH:
                    pairs[opened] = index
        return pairs

    def is_delimiter(self, index: int) -> bool:
        token = self.tokens[index]
        if token.kind != PUNCT:
            return False
        if token.text in _DELIMITERS or token.text in "()":
            return True
        if token.text == ".":
            return index + 1 == len(self.tokens) or is_sentence_end(self.tokens, index)
        return token.text == "-" and self.text[token.start - 1 : token.start] == " "

    def count(self, attrs: frozenset[str]) -> None:
        for attr in attrs:
            self.counts[attr] = self.counts.get(attr, 0) + 1

    # --- the units of a token range -----------------------------------------------------------

    def units(self, low: int, high: int, depth: int) -> list[_Unit]:
        """The units in order. Every branch moves `index` on, so the loop ends on any text."""
        found: list[_Unit] = []
        index = low
        while index < high:
            if index in self.fields:
                # a field can run past the end of its parenthesis: `(Kor: szül.))`
                last = min(self.fields[index].last, high)
                found.append(self._field_unit(self.fields[index]._replace(last=last)))
                index = last
            elif index in self.pairs and self.pairs[index] < high:
                found.append(self._group_unit(index, self.pairs[index], depth))
                index = self.pairs[index] + 1
            elif self.is_delimiter(index):
                index += 1
            else:
                end = self._run_end(index, high)
                found += self._clauses(index, end)
                index = end
        return found

    def _run_end(self, low: int, high: int) -> int:
        index = low
        while index < high and not (
            self.is_delimiter(index) or index in self.fields or index in self.pairs
        ):
            index += 1
        return index

    def _field_unit(self, found: Field) -> _Unit:
        first, last = self.tokens[found.first], self.tokens[found.last - 1]
        return _Unit(first.start, last.end, Verdict(WHOLE_VERDICT, found.attrs))

    def _group_unit(self, opened: int, closed: int, depth: int) -> _Unit:
        inner, emptied = self.plan(opened + 1, closed, depth + 1)
        unit = _Unit(self.tokens[opened].start, self.tokens[closed].end, NO_VERDICT, group=True)
        if emptied:
            unit.removed = True
        unit.cuts = inner
        return unit

    def _clauses(self, low: int, high: int) -> list[_Unit]:
        """Clause units of a run of words; two clauses joined by `és`/`de` are two units."""
        found: list[_Unit] = []
        for first, last in self._split_conjunctions(low, high):
            tokens = self.tokens[first:last]
            verdict = judge(self.text, tokens)
            found.append(_Unit(tokens[0].start, tokens[-1].end, verdict))
        return found

    def _split_conjunctions(self, low: int, high: int) -> list[tuple[int, int]]:
        conj = word_set("conj")
        spans: list[tuple[int, int]] = []
        start = low
        verbs = _running_count(self.tokens[low:high], is_verb)
        words = _running_count(self.tokens[low:high], lambda t: t.kind in (WORD, NUM))
        for index in range(low + 1, high - 1):
            token = self.tokens[index]
            if token.kind != WORD or token.folded not in conj:
                continue
            left, right = index - low, index + 1 - low
            has_verbs = verbs[left] > verbs[start - low] and verbs[high - low] > verbs[right]
            has_words = (
                words[left] - words[start - low] >= 2 and words[high - low] - words[right] >= 2
            )
            if has_verbs and has_words:
                spans.append((start, index))
                start = index + 1
        spans.append((start, high))
        return [(a, b) for a, b in spans if a < b]

    # --- deciding and cutting -----------------------------------------------------------------

    def plan(self, low: int, high: int, depth: int) -> tuple[list[tuple[int, int]], bool]:
        """The (start, end) cuts of a token range and whether nothing is left of it."""
        units = self.units(low, high, depth)
        if not units:
            return [], False
        self._decide(units)
        cuts = [cut for unit in units for cut in unit.cuts]
        cuts += self._separator_cuts(units)
        return cuts, all(unit.removed for unit in units)

    def _decide(self, units: list[_Unit]) -> None:
        for unit in units:
            kind = unit.verdict.kind
            if kind == WHOLE_VERDICT:
                unit.removed = unit.firm = True
                self.count(unit.verdict.attrs)
            elif kind == MODS_VERDICT:
                unit.cuts = self._widen(unit)
                self.count(unit.verdict.attrs)
        self._resolve_pending(units)
        for before, unit in pairwise(units):
            joined = not self.text[before.end : unit.start].strip()
            if unit.group and joined and before.removed:
                unit.removed = True

    def _resolve_pending(self, units: list[_Unit]) -> None:
        pending = [u.verdict.kind == PENDING_VERDICT for u in units]
        for order in (range(len(units)), range(len(units) - 1, -1, -1)):
            for index in order:
                near = [units[i] for i in (index - 1, index + 1) if 0 <= i < len(units)]
                if pending[index] and any(
                    unit.firm or _says_age_and_more(units[index], unit) for unit in near
                ):
                    units[index].removed = units[index].firm = True
                    pending[index] = False
                    self.count(units[index].verdict.attrs)

    def _widen(self, unit: _Unit) -> list[tuple[int, int]]:
        """The modifiers of a clause with the space after each (before it, at the clause end)."""
        cuts = []
        for start, end in unit.verdict.mods:
            after = end
            while after < unit.end and self.text[after] == " ":
                after += 1
            if after == end:
                while start > unit.start and self.text[start - 1] == " ":
                    start -= 1
            cuts.append((start, after))
        return cuts

    def _separator_cuts(self, units: list[_Unit]) -> list[tuple[int, int]]:
        cuts: list[tuple[int, int]] = []
        index = 0
        while index < len(units):
            if not units[index].removed:
                index += 1
                continue
            last = index
            while last + 1 < len(units) and units[last + 1].removed:
                last += 1
            cuts += self._run_cut(units, index, last)
            index = last + 1
        return cuts

    def _run_cut(self, units: list[_Unit], first: int, last: int) -> list[tuple[int, int]]:
        """Cut a run of removed units; a kept neighbour keeps the strongest joining separator."""
        has_before, has_after = first > 0, last + 1 < len(units)
        if has_before and has_after:
            return self._join(units, first - 1, last + 1)
        if has_before:
            return [(units[first - 1].end, units[last].end)]
        if has_after:
            return [(units[first].start, units[last + 1].start)]
        return [(units[first].start, units[last].end)]

    def _join(self, units: list[_Unit], before: int, after: int) -> list[tuple[int, int]]:
        gaps = [(units[i].end, units[i + 1].start) for i in range(before, after)]
        start, end = max(gaps, key=lambda gap: _rank(self.text[gap[0] : gap[1]]))
        return [(units[before].end, start), (end, units[after].start)]


def _says_age_and_more(one: _Unit, other: _Unit) -> bool:
    """`Female, 35`: a bare age beside another word that is only sometimes protected."""
    if not one.verdict.kind == other.verdict.kind == PENDING_VERDICT:
        return False
    return _ONLY_AGE in (one.verdict.attrs, other.verdict.attrs) and one != other


def _rank(separator: str) -> int:
    for chars, rank in _RANKS:
        if any(char in separator for char in chars):
            return rank
    return 0


def _running_count(tokens: list[Tok], test: Callable[[Tok], bool]) -> list[int]:
    """`result[i]` is how many of the first `i` tokens pass `test`."""
    counts = [0]
    for token in tokens:
        counts.append(counts[-1] + test(token))
    return counts


def _merged(cuts: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(cuts):
        if start >= end:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _cut(
    text: str, view_starts: list[int], view_ends: list[int], cuts: list[tuple[int, int]]
) -> str:
    """`text` without the cuts, which are in view positions."""
    pieces: list[str] = []
    position = 0
    for start, end in _merged(cuts):
        origin = max(view_starts[start], position)
        pieces.append(text[position:origin])
        position = max(view_ends[end - 1], origin)
    pieces.append(text[position:])
    return "".join(pieces)


def _clean_line(text: str, counts: dict[str, int]) -> str:
    if not any(char.isalpha() for char in text):
        return text
    view = build_view(text)
    line = _Line(view.text)
    cuts, emptied = line.plan(0, len(line.tokens), 0)
    for attr, number in line.counts.items():
        counts[attr] = counts.get(attr, 0) + number
    if emptied:
        return ""
    if not cuts:
        return text
    cleaned = _cut(text, view.starts, view.ends, cuts)
    return cleaned if any(char.isalnum() for char in cleaned) else ""


def remove_protected(text: str) -> Removal:
    """`text` without the applicant's protected attributes, and how many pieces went, by type."""
    counts: dict[str, int] = {}
    parts = _LINE_BREAKS.split(text)
    for index in range(0, len(parts), 2):
        parts[index] = _clean_line(parts[index], counts)
    return Removal("".join(parts), counts)
