"""Characters that hide or imitate text: one definition for every guard (T-14, T-15, T-20).

A character nobody sees can split a word for the code and leave it whole for the model and for
the reader; a Cyrillic letter can read as a Latin one. The guards must therefore look at what is
*read*, not at what is stored. Three small functions say what that is: a hidden character is
nothing, a full-width or styled character is its plain form, a look-alike letter inside a Latin
word is the Latin letter (a word that is wholly in another alphabet is left alone).
"""

import re
import unicodedata
from functools import lru_cache
from typing import Final

#: hidden, though Unicode does not call them format characters: the grapheme joiner, the empty
#: Hangul and Khmer letters, and the variation selectors (the Mongolian ones too)
_ALSO_HIDDEN: Final = frozenset(
    {0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x180F, 0x3164, 0xFFA0}
    | {*range(0x180B, 0x180E), *range(0xFE00, 0xFE10), *range(0xE0100, 0xE01F0)}
)
#: looks like a space, though Unicode calls it a symbol (the empty Braille pattern)
BLANK: Final = chr(0x2800)
_STYLED: Final = ("<wide>", "<narrow>", "<font>")

#: Cyrillic and Greek letters that look like a Latin one
_LOOK_ALIKES: Final = str.maketrans(
    {
        0x0430: "a", 0x0435: "e", 0x043E: "o", 0x0440: "p", 0x0441: "c", 0x0443: "y", 0x0445: "x",
        0x0456: "i", 0x0458: "j", 0x0455: "s", 0x04BB: "h", 0x0501: "d", 0x051B: "q", 0x051D: "w",
        0x0410: "A", 0x0412: "B", 0x0415: "E", 0x041A: "K", 0x041C: "M", 0x041D: "H", 0x041E: "O",
        0x0420: "P", 0x0421: "C", 0x0422: "T", 0x0423: "Y", 0x0425: "X", 0x0406: "I", 0x0408: "J",
        0x0405: "S", 0x043A: "k", 0x043C: "m", 0x0442: "t", 0x0432: "b", 0x043D: "h",
        0x03B1: "a", 0x03BF: "o", 0x03C1: "p", 0x03BD: "v", 0x03B9: "i", 0x03BA: "k", 0x03C5: "u",
        0x0391: "A", 0x0392: "B", 0x0395: "E", 0x0396: "Z", 0x0397: "H", 0x0399: "I", 0x039A: "K",
        0x039C: "M", 0x039D: "N", 0x039F: "O", 0x03A1: "P", 0x03A4: "T", 0x03A5: "Y", 0x03A7: "X",
    }
)  # fmt: skip
_LOOK_ALIKE: Final = re.compile(f"[{''.join(map(chr, _LOOK_ALIKES))}]")
_WORD: Final = re.compile(r"[^\W\d_]+")
#: the letters Hungarian and English words are written with
_LATIN: Final = re.compile("[A-Za-z\u00c0-\u024f]")


@lru_cache(maxsize=1 << 14)
def is_hidden(char: str) -> bool:
    """Whether the character is never seen: format characters (Cf) and variation selectors."""
    return unicodedata.category(char) == "Cf" or ord(char) in _ALSO_HIDDEN


def without_hidden(text: str) -> str:
    """`text` as it is read: no hidden character, everything else untouched."""
    if text.isascii():
        return text
    return "".join(char for char in text if not is_hidden(char))


@lru_cache(maxsize=1 << 14)
def plain_form(char: str) -> str:
    """The plain form of a full-width, half-width or mathematical character, else itself."""
    if not unicodedata.decomposition(char).startswith(_STYLED):
        return char
    plain = unicodedata.normalize("NFKC", char)
    return plain if len(plain) == 1 else char


def _as_latin(word: re.Match[str]) -> str:
    return word[0].translate(_LOOK_ALIKES) if _LATIN.search(word[0]) else word[0]


def latin_look_alikes(text: str) -> str:
    """The text with the look-alike letters of its Latin words replaced; the length stays."""
    if text.isascii() or _LOOK_ALIKE.search(text) is None:
        return text
    return _WORD.sub(_as_latin, text)
