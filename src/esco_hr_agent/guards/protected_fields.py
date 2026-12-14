"""Tokens of one line and its `Label: value` fields (T-15).

A field is a protected label followed by a colon and a value ("Nem: nő", "Szül. idő: 1979.02.28",
"Gyermek(ek): 1 fő"). The label is found by looking back from a colon over a few words and
comparing them with the label lists of `data/protected_*.txt`; the value runs to the next field,
the next list separator or the end of the sentence. Every step looks at a bounded number of
tokens, so a hostile line stays linear.
"""

import re
from bisect import bisect_right
from functools import cache
from typing import Final, NamedTuple

from esco_hr_agent.guards.pii_text import fold
from esco_hr_agent.guards.protected_words import lexicon, word_set

WORD, NUM, PUNCT = "word", "num", "punct"
_APOSTROPHES: Final = "'" + chr(0x2019)
_TOKEN: Final = re.compile(rf"[^\W_]+(?:[{_APOSTROPHES}\-][^\W_]+)*|[^\w\s]|_")
_SKIPPED_IN_LABEL: Final = frozenset("().,/")
_LIST_BREAKS: Final = frozenset("|;" + chr(0x2022) + chr(0xB7) + chr(0x25AA))
_MAX_LOOKBACK: Final = 14
_NEXT_LABEL_REACH: Final = 6
_ORDINAL_DIGITS: Final = 2
_NO: Final = "nem"
_BORN: Final = "szul"
_MAX_GENDER_WORDS: Final = 3


class Tok(NamedTuple):
    """One word, number or punctuation mark, in view positions."""

    start: int
    end: int
    text: str
    folded: str
    kind: str


class Field(NamedTuple):
    """Tokens `first` to `last` (exclusive) form a protected field; `attrs` are its types."""

    first: int
    last: int
    attrs: frozenset[str]


def tokenize(text: str, offset: int = 0) -> list[Tok]:
    """The tokens of `text` from `offset` on; `'` and `-` inside a word do not split it."""
    tokens: list[Tok] = []
    for found in _TOKEN.finditer(text, offset):
        piece = found[0]
        kind = NUM if piece[0].isdigit() else WORD if piece[0].isalnum() else PUNCT
        folded = fold(piece.replace(chr(0x2019), "'")) if kind != PUNCT else piece
        tokens.append(Tok(found.start(), found.end(), piece, folded, kind))
    return tokens


def _label_before(tokens: list[Tok], colon: int, sentences: bool) -> tuple[int, str] | None:
    """The protected label that ends right before the colon at `colon`: (first token, type)."""
    words: list[int] = []
    slash: int | None = None
    comma: int | None = None
    index = colon - 1
    while index >= 0 and colon - index <= _MAX_LOOKBACK:
        token = tokens[index]
        if token.kind == WORD:
            words.append(index)
            if len(words) > lexicon().longest_label:
                return None
        elif token.text not in _SKIPPED_IN_LABEL or (sentences and is_sentence_end(tokens, index)):
            break
        elif token.text == "/" and slash is None:
            slash = len(words)
        elif token.text == "," and comma is None:
            comma = len(words)
        index -= 1
    if not words:
        return None
    ordered = [tokens[i].folded for i in reversed(words)]
    attr = lexicon().labels.get(tuple(ordered))
    if attr is None and slash is not None:
        attr = lexicon().labels.get(tuple(ordered[len(ordered) - slash :]))
    if attr is None and comma:
        # `férfi, Kor: 33`: the words before the comma are the value of the field before
        attr, words = lexicon().labels.get(tuple(ordered[len(ordered) - comma :])), words[:comma]
    return None if attr is None else (words[-1], attr)


@cache
def _born_words() -> frozenset[str]:
    """The words that continue the label after `szül.` (`idő`, `hely`, ...)."""
    return frozenset(words[1] for words in lexicon().labels if words[0] == _BORN and words[1:])


def _dotted_labels(tokens: list[Tok]) -> list[int]:
    """The full stop of `szül. Eger, 1981.`: the abbreviation is a label without a colon."""
    return [
        i
        for i in range(1, len(tokens) - 1)
        if tokens[i].text == "."
        and tokens[i - 1].folded == _BORN
        and tokens[i + 1].kind != PUNCT
        and tokens[i + 1].folded not in _born_words()
    ]


def is_sentence_end(tokens: list[Tok], index: int) -> bool:
    """A full stop that ends a sentence: no lowercase word follows and it is no abbreviation."""
    if tokens[index].text != "." or index + 1 >= len(tokens) or index == 0:
        return False
    after, before = tokens[index + 1], tokens[index - 1]
    if after.kind == PUNCT and after.text != "(":
        return False
    if after.kind == WORD and (not after.text[0].isupper() or after.folded in word_set("month")):
        return False
    if before.kind == NUM and before.text.isdigit():
        return after.kind == WORD and len(before.text) > _ORDINAL_DIGITS
    return len(before.text) > 1


def _next_label_comma(tokens: list[Tok], index: int, colons: list[int]) -> bool:
    """A comma that is followed by the label of the next field (`, Születési hely: Szeged`)."""
    after = bisect_right(colons, index)
    if after >= len(colons) or colons[after] - index > _NEXT_LABEL_REACH:
        return False
    return all(tokens[i].kind == WORD for i in range(index + 1, colons[after]))


def _value_end(tokens: list[Tok], colon: int, limit: int, colons: list[int]) -> int:
    """The index after the last token of the value that starts after `colon`."""
    last, depth = colon + 1, 0
    for index in range(colon + 1, limit):
        token = tokens[index]
        if token.text in _LIST_BREAKS or is_sentence_end(tokens, index):
            break
        if token.text == "," and _next_label_comma(tokens, index, colons):
            break
        depth += (token.text == "(") - (token.text == ")")
        if depth < 0:
            break
        if token.kind != PUNCT or token.text == ")":
            last = index + 1
    return last


def _birth_attrs(tokens: list[Tok], first: int, last: int) -> frozenset[str]:
    """`Született:` says the date (age), the place (origin) or both, by what the value holds."""
    months = word_set("month")
    attrs: set[str] = set()
    for token in tokens[first:last]:
        if token.kind == NUM:
            attrs.add("age")
        elif token.kind == WORD and token.folded not in months:
            attrs.add("origin")
    return frozenset(attrs or {"age"})


def _is_sentence(tokens: list[Tok], first: int, colon: int, last: int) -> bool:
    """`Nem: ez nem volt a feladatom része`: the word "no" and a sentence, not the gender field."""
    if tokens[first].folded != _NO or first + 1 != colon:
        return False
    return sum(token.kind == WORD for token in tokens[colon + 1 : last]) > _MAX_GENDER_WORDS


def find_fields(tokens: list[Tok]) -> list[Field]:
    """The protected fields of a line, in order, none overlapping."""
    colons = [i for i, token in enumerate(tokens) if token.text == ":"]
    colons = sorted([*colons, *_dotted_labels(tokens)])
    found = [
        (hit, colon)
        for colon in colons
        if (hit := _label_before(tokens, colon, False) or _label_before(tokens, colon, True))
    ]
    fields: list[Field] = []
    for number, ((first, attr), colon) in enumerate(found):
        limit = found[number + 1][0][0] if number + 1 < len(found) else len(tokens)
        last = _value_end(tokens, colon, limit, colons)
        if _is_sentence(tokens, first, colon, last):
            continue
        attrs = _birth_attrs(tokens, colon + 1, last) if attr == "birth" else frozenset({attr})
        fields.append(Field(first, last, attrs))
    return fields
