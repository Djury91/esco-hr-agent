"""The numbers of a Hungarian sentence as comparable strings (T-20, DESIGN 8.3).

A number in a summary must stand in a cited fact. Both texts go through `numbers`, so `8` and
`nyolc`, `2,5` and `2.5`, `12 000` and `12000` are the same number. Digits with a letter in front of
them are a code (`B2`, `ISO9001`): it equals only itself and is no support for the bare digits.

A numeral word is read by a closed grammar. Some numerals are also the start of ordinary words
(`ötlet`, `hatás`, `kétség`, `százalék`, `hétfő`), so these accept only listed endings; a word that
starts with `három` or `tizenkettő` cannot be anything else. `egy` is an article, not a number.
When a word can be both (`hat`, `hét`), it is a number: a true sentence that is dropped costs less
than a false one that is kept.
"""

import re
import unicodedata
from functools import lru_cache
from typing import Final

_UNITS: Final = {
    "kettő": 2, "kette": 2, "két": 2, "három": 3, "harmad": 3, "hárma": 3, "négy": 4, "negyed": 4,
    "öt": 5, "hat": 6, "hét": 7, "heted": 7, "nyolc": 8, "kilenc": 9, "egy": 1,
}  # fmt: skip
_TENS: Final = {
    "tizen": 10, "huszon": 20, "harminc": 30, "negyven": 40, "ötven": 50, "hatvan": 60,
    "hetven": 70, "nyolcvan": 80, "kilencven": 90, "tíz": 10, "tized": 10, "húsz": 20, "huszad": 20,
}  # fmt: skip
_UNIT: Final = "|".join(_UNITS)
_BELOW_100: Final = (
    rf"(?:(?:tizen|huszon)(?:{_UNIT})"
    rf"|(?:harminc|negyven|ötven|hatvan|hetven|nyolcvan|kilencven)(?:{_UNIT})?"
    rf"|tized|tíz|huszad|húsz|{_UNIT})"
)
_BELOW_1000: Final = rf"(?:(?:{_UNIT})?száz{_BELOW_100}?|{_BELOW_100})"
_NUMERAL: Final = re.compile(
    rf"(?:(?P<thousands>{_BELOW_1000})?(?P<ezer>ezer)(?P<rest>{_BELOW_1000})?|(?P<plain>{_BELOW_1000}))"
    r"(?P<tail>\w*)"
)
_PIECES: Final = re.compile("száz|" + "|".join(_TENS) + "|" + _UNIT)

#: numerals that also start ordinary words: only these endings make a number of them
_AMBIGUOUS: Final = frozenset(
    {"kettő", "két", "négy", "negyed", "öt", "hat", "hét", "tíz", "húsz", "száz", "ezer"}
)
_CASES: Final = frozenset({
    "t", "et", "at", "öt", "ot", "ből", "ból", "ben", "ban", "be", "ba", "re", "ra", "nek",
    "nak", "hez", "hoz", "höz", "vel", "gyel", "tel", "tal", "zel", "szal", "zal", "rel", "en",
    "an", "on", "ön", "es", "as", "ös", "os", "ig", "től", "tól", "ről", "ról", "nél", "nál",
    "ért", "ként", "ik", "edik", "adik", "ödik", "odik", "szer", "szor", "ször", "szeres",
    "szoros", "szörös", "szeresen", "szeresére",
})  # fmt: skip
_HEADS: Final = re.compile(
    r"(?:éves|évi|évnyi|fős|tagú|napos|napi|órás|órányi|hetes|hónapos|perces|műszakos|nyelvű|féle"
    r"|személyes|oldalas|oldalú|fokozatú|irányú|kategóriás|gyermekes|gyerekes|szintű|szintes|részes"
    r"|lépcsős|emeletes|tonnás|kilós|méteres|ágyas|szobás|csillagos|tételes|pontos|milliós|ezres"
    r"|szeri|szerese)\w{0,6}"
)
#: `hatnak` is mostly a verb; `héten`, `hétig` are about weeks; `negyed` is a quarter
_NOT_AFTER: Final = {
    "hat": frozenset({"nak"}),
    "hét": frozenset({"en", "ig", "re", "ra", "ről", "től", "nek", "tel", "ben", "be"}),
}
_IRREGULAR: Final = {
    "kettes": 2, "ketten": 2, "második": 2, "harmadik": 3, "negyedik": 4, "hatodik": 6,
    "hetedik": 7, "tizedik": 10, "huszadik": 20, "századik": 100, "ezredik": 1000, "ezres": 1000,
    "ezren": 1000, "ezret": 1000,
}  # fmt: skip
#: parts of a whole: a fact must say the same part
_PARTS: Final = {"másfél": "1.5", "kétharmad": "2/3", "háromnegyed": "3/4", "egyharmad": "1/3"}
_HALF: Final = frozenset({"fele", "felét", "felében", "feléből", "felének", "felével", "felére"})
_MAX_WORD: Final = 60

_NUMBER: Final = re.compile(
    r"(?<![^\W\d_])(?P<code>[^\W\d_]{1,12}[0-9]+)"
    r"|(?<![0-9])(?P<grouped>[0-9]{1,3}(?:[ .][0-9]{3})+)(?![0-9])"
    r"|(?P<plain>[0-9]+(?:[.,][0-9]+)?)"
)
_WORD: Final = re.compile(r"[^\W\d_]+")


def _small_value(text: str) -> int:
    """`kétszázhuszonöt` -> 225: the value of a numeral below 1000."""
    total = 0
    for piece in _PIECES.findall(text):
        total = (total or 1) * 100 if piece == "száz" else total + (_TENS | _UNITS)[piece]
    return total


def _tail_fits(stem: str, tail: str) -> bool:
    if stem not in _AMBIGUOUS:
        return True
    if not tail:
        return stem != "negyed"
    if stem == "negyed" or tail in _NOT_AFTER.get(stem, ()):
        return False
    return tail in _CASES or _HEADS.fullmatch(tail) is not None


@lru_cache(maxsize=1 << 14)
def numeral(word: str) -> str | None:
    """The number (or the part of a whole) a lowercase word says: `nyolcéves` -> `8`, or None."""
    if len(word) > _MAX_WORD:
        return None
    if word in _HALF:
        return "1/2"
    for part, value in _PARTS.items():
        if word.startswith(part):
            return value
    if word in _IRREGULAR:
        return str(_IRREGULAR[word])
    found = _NUMERAL.fullmatch(word)
    if found is None:
        return None
    stem = word[: found.start("tail")]
    if stem == "egy" or not _tail_fits(stem, found["tail"]):
        return None
    if found["ezer"]:
        thousands = _small_value(found["thousands"]) if found["thousands"] else 1
        return str(thousands * 1000 + (_small_value(found["rest"]) if found["rest"] else 0))
    return str(_small_value(found["plain"]))


def _canonical(digits: str) -> str:
    """`2,50` -> `2.5`, `05` -> `5`."""
    whole, _, fraction = digits.replace(",", ".").partition(".")
    fraction = fraction.rstrip("0")
    return (whole.lstrip("0") or "0") + (f".{fraction}" if fraction else "")


def _ascii_digits(text: str) -> str:
    """Every decimal digit as 0-9, compatibility forms folded, invisible characters dropped."""
    folded = unicodedata.normalize("NFKC", text)
    if folded.isascii():
        return folded
    return "".join(
        str(unicodedata.decimal(char)) if char.isdecimal() else char
        for char in folded
        if unicodedata.category(char) != "Cf"
    )


def numbers(text: str) -> frozenset[str]:
    """Every number of `text`, written in digits, in words or as a part of a code."""
    clean = _ascii_digits(text).casefold()
    found: set[str] = set()
    for match in _NUMBER.finditer(clean):
        if match["code"]:
            found.add(match["code"])
        elif match["grouped"]:
            found.add(_canonical(re.sub(r"[ .]", "", match["grouped"])))
        else:
            found.add(_canonical(match["plain"]))
    for word in set(_WORD.findall(clean)):
        value = numeral(word)
        if value is not None:
            found.add(value)
    return frozenset(found)
