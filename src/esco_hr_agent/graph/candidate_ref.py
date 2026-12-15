"""Which candidate does the message name? (T-33, Q118, DESIGN 4.3) A closed word list, read by code.

One interview is about one candidate. With several CVs the user names the one: "a B jelölttel",
"a második önéletrajz", "a 2. jelölt", "cv-2", also inflected, without accents and in capitals.
The model's own `target_candidate` is never trusted.

The function sees the masked message and nothing else, so it does not know how many CVs exist: it
returns the 1-based positions of the named candidates, each once, in the order of the message.
Words that only look like a name give nothing ("B kategóriás jogosítvány", "a 2. emeleten").

Every name of a list counts ("a B és C jelölttel" is two names, so the user is asked), and a name
that is ruled out does not ("ne a B jelölttel", "a B jelölt helyett a C jelölttel").

The letter A (and E) is also a Hungarian word ("A jelölttel beszélnék"), so a capital A or E counts
as a letter only after "az", in a list, or in the middle of a sentence of a message that is not all
in capitals. At the start of a sentence it counts for nothing and the user is asked, which is
cheaper than an interview with the wrong person.

The text is read in one pass, so a very long message costs time in proportion to its length.
"""

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from typing import Final, Literal

_ORDINALS: Final = {"elso": 1, "masodik": 2, "harmadik": 3, "negyedik": 4, "otodik": 5}
_LETTERS: Final = {"a": 1, "b": 2, "c": 3, "d": 4, "e": 5}
#: these letters are also words ("the", "this"); see the module text
_WORD_LETTERS: Final = frozenset("ae")
_NOUNS: Final = ("jelolt", "oneletrajz")
_ARTICLES: Final = frozenset({"a", "az"})
_JOINERS: Final = frozenset({"es", "vagy", "illetve", "valamint"})
_JOINING_SIGNS: Final = frozenset({",", "/", "-", "–", "&", "+"})
#: before a name: "ne a B jelölttel", "kivéve a 2. jelöltet"
_RULED_OUT_BEFORE: Final = frozenset({"ne", "nem", "kiveve"})
#: after a name: "a B jelölt helyett"
_RULED_OUT_AFTER: Final = frozenset({"helyett", "kivetelevel", "nelkul", "kivul"})
_SENTENCE_END: Final = frozenset(".!?:;\n\r")
#: a number is read up to three digits, so a long digit string cannot become a huge integer
_TOKEN: Final = re.compile(
    r"cv-(?P<cv>[1-9][0-9]{0,2})(?![^\W_])"
    r"|(?P<num>[1-9][0-9]{0,2})\.(?=[\s,])"
    r"|(?P<word>[^\W_]+)",
    re.IGNORECASE,
)
_BARE_NUMBER: Final = re.compile(r"[1-9][0-9]{0,2}")


@dataclass(frozen=True, slots=True)
class _Token:
    """A word of the message: as written, in lower case, its number and the text before it."""

    text: str
    low: str
    gap: str
    kind: Literal["cv", "number", "word"]
    number: int = 0

    def is_noun(self) -> bool:
        return self.kind == "word" and self.low.startswith(_NOUNS)

    def is_joined_by_sign(self) -> bool:
        return self.gap.strip() in _JOINING_SIGNS

    def starts_sentence(self) -> bool:
        return any(char in _SENTENCE_END for char in self.gap)


@lru_cache(maxsize=1 << 12)
def _unaccented(char: str) -> str:
    """The character without its accent; the case is kept."""
    return unicodedata.normalize("NFD", char)[0]


def _tokens(message: str) -> list[_Token]:
    """The words of the message without accents; the first one counts as after a line break."""
    text = "".join(map(_unaccented, unicodedata.normalize("NFC", message)))
    tokens: list[_Token] = []
    end = 0
    for match in _TOKEN.finditer(text):
        gap = text[end : match.start()] if tokens else "\n"
        end = match.end()
        written = match.group()
        if match["cv"] is not None:
            tokens.append(_Token(written, written.lower(), gap, "cv", int(match["cv"])))
        elif match["num"] is not None:
            tokens.append(_Token(written, written.lower(), gap, "number", int(match["num"])))
        else:
            tokens.append(_Token(written, written.lower(), gap, "word"))
    return tokens


class _Reader:
    """One pass over the words. `_names` are the names that wait for their noun: "B és C …"."""

    def __init__(self, tokens: list[_Token]) -> None:
        self._tokens = tokens
        self._shouting = not any(char.islower() for token in tokens for char in token.text)
        self._found: dict[int, None] = {}
        self._names: list[int] = []
        self._joined = False  # "B és": the list goes on
        self._ruled_out = False  # "ne a": the next name is not the candidate

    def read(self) -> tuple[int, ...]:
        for index, token in enumerate(self._tokens):
            if self._names and token.is_joined_by_sign():
                self._joined = True
            self._step(index, token)
        return tuple(self._found)

    def _step(self, index: int, token: _Token) -> None:
        if token.kind == "cv":
            self._start_list(token)
            self._names.append(token.number)
            self._close(index)
        elif token.is_noun():
            if not self._joined and token.gap.isspace():
                self._close(index)
            self._reset()
        elif position := self._position(index, token):
            self._start_list(token)
            self._names.append(position)
            self._joined = False
        elif self._names and token.low in _JOINERS:
            self._joined = True
        elif token.low in _ARTICLES and token.gap.isspace() and (self._joined or not self._names):
            pass  # "ne a B", "B vagy a C": the article belongs to the next name
        else:
            self._reset()
            self._ruled_out = token.low in _RULED_OUT_BEFORE

    def _start_list(self, token: _Token) -> None:
        """Begin a new list unless this name goes on with the last one."""
        if not self._joined:
            self._names = []
            self._ruled_out = self._ruled_out and token.gap.isspace()

    def _close(self, index: int) -> None:
        """The noun (or the label) at `index` ends the list: its names are found or ruled out."""
        after = self._next(index)
        out = after is not None and after.low in _RULED_OUT_AFTER and after.gap.isspace()
        if not (out or self._ruled_out):
            self._found.update(dict.fromkeys(self._names))
        self._reset()

    def _reset(self) -> None:
        self._names = []
        self._joined = self._ruled_out = False

    def _next(self, index: int) -> _Token | None:
        return self._tokens[index + 1] if index + 1 < len(self._tokens) else None

    def _position(self, index: int, token: _Token) -> int:
        """The position the token stands for if a noun follows the list, else `0`."""
        if token.kind == "number":
            return token.number
        after = self._next(index)
        goes_on = after is not None and (after.low in _JOINERS or after.is_joined_by_sign())
        if _BARE_NUMBER.fullmatch(token.low):
            return int(token.low) if goes_on else 0
        if token.low not in _WORD_LETTERS:
            return _LETTERS.get(token.low, 0) or _ORDINALS.get(token.low, 0)
        ends_list = self._joined and after is not None and after.is_noun()
        if goes_on or ends_list or self._is_capital_letter(index, token):
            return _LETTERS[token.low]
        return 0

    def _is_capital_letter(self, index: int, token: _Token) -> bool:
        """Whether a lone A or E is a letter and not the word at the start of a sentence."""
        if not token.text.isupper() or token.starts_sentence():
            return False
        return not self._shouting or self._tokens[index - 1].low == "az"


def candidate_positions(message: str) -> tuple[int, ...]:
    """The 1-based positions of the candidates the message names, once each, in message order."""
    return _Reader(_tokens(message)).read()
