"""Tokens of one line and its `Label: value` fields (T-15).

A field is a protected label followed by a colon and a value ("Nem: nő", "Szül. idő: 1979.02.28",
"Gyermek(ek): 1 fő"). The label is found by looking back from a colon over a few words and
comparing them with the label lists of `data/protected_*.txt`; the value runs to the next field,
the next list separator or the end of the sentence. A value that is one thing (an age, a gender)
also ends at its first comma, any other before a comma that work follows: in `Kor: 34 év, Python`
the language is not part of the age. What comes after is judged as a clause of its own. Every step
looks at a bounded number of tokens, so a hostile line stays linear.
"""

import re
from bisect import bisect_right
from functools import cache
from itertools import takewhile
from typing import Final, NamedTuple

from esco_hr_agent.guards.pii_text import fold
from esco_hr_agent.guards.protected_words import lexicon, readings, word_set
from esco_hr_agent.guards.summary_numbers import numeral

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
#: attributes whose value is one thing; a health or children field can be a list of protected ones
_ONE_VALUE: Final = frozenset(
    {"age", "gender", "marital_status", "religion", "citizenship", "children"}
)
#: a date of birth can be followed by the place, so its field is not one thing
_BIRTH_LABELS: Final = ("szul", "birth", "born", "date", "dob")
_WORK: Final = re.compile(
    r"(?:tapasztalat|gyakorlat(?!i)|vegzettseg|szakkepz|jogositvany|experience|skills|qualif)\w*"
)
_WORK_REACH: Final = 12
_VALUE_REACH: Final = 3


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


def _work_follows(tokens: list[Tok], comma: int) -> bool:
    """Whether the item after the comma says work: `, 5 év raktári tapasztalat`."""
    for token in tokens[comma + 1 : comma + 1 + _WORK_REACH]:
        if token.text in (",", ";", "|", "."):
            return False
        if token.kind == WORD and _WORK.fullmatch(token.folded):
            return True
    return False


def _is_listed(token: Tok) -> bool:
    """Whether the word is, or starts, something protected (`nős`, `élettársi kapcsolat`)."""
    return token.kind == WORD and (bool(readings(token.text)) or token.folded in lexicon().phrases)


def _is_number(token: Tok) -> bool:
    return token.kind == NUM or numeral(token.text.casefold()) is not None


def _protected_item(tokens: list[Tok], comma: int) -> bool:
    """Whether the item after the comma is wholly protected: `, szerb`, `, born in Arad`."""
    item = tokens[comma + 1 : comma + 1 + _VALUE_REACH]
    if not item or item[0].folded.startswith(_BIRTH_LABELS):
        return bool(item)
    if item[0].folded in lexicon().phrases:
        return True
    words = [token for token in takewhile(lambda each: each.kind != PUNCT, item)]
    return bool(words) and all(map(_is_listed, words))


def _is_one_value(tokens: list[Tok], label: int, colon: int, attr: str) -> bool:
    """Whether the field holds one plain value: `34 év`, `nős`; not `Házastárs: Tóth Zoltán`."""
    if attr not in _ONE_VALUE or tokens[label].folded.startswith(_BIRTH_LABELS):
        return False
    value = tokens[colon + 1 : colon + 1 + _VALUE_REACH]
    if attr == "children":  # `Gyermekek száma: 2`, not their names and ages
        return len(value) > 1 and _is_number(value[0]) and value[1].text == ","
    return attr == "gender" or any(map(_is_number if attr == "age" else _is_listed, value))


def _ends_value(tokens: list[Tok], comma: int, colon: int, one_value: bool) -> bool:
    """Whether the value of the field is complete at this comma."""
    after = tokens[min(comma + 1, len(tokens) - 1)]
    if tokens[comma].end == after.start or _protected_item(tokens, comma):
        return False  # `34,5`; `magyar, szerb`
    started = any(token.kind != PUNCT for token in tokens[colon + 1 : comma][:_VALUE_REACH])
    return started and (one_value or _work_follows(tokens, comma))


def _value_end(
    tokens: list[Tok], colon: int, limit: int, colons: list[int], *, one_value: bool
) -> int:
    """The index after the last token of the value that starts after `colon`."""
    last, depth = colon + 1, 0
    for index in range(colon + 1, limit):
        token = tokens[index]
        if token.text in _LIST_BREAKS or is_sentence_end(tokens, index):
            break
        if token.text == "," and _next_label_comma(tokens, index, colons):
            break
        if token.text == "," and depth == 0 and _ends_value(tokens, index, colon, one_value):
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
        one_value = _is_one_value(tokens, first, colon, attr)
        last = _value_end(tokens, colon, limit, colons, one_value=one_value)
        if _is_sentence(tokens, first, colon, last):
            continue
        attrs = _birth_attrs(tokens, colon + 1, last) if attr == "birth" else frozenset({attr})
        fields.append(Field(first, last, attrs))
    return fields
