"""The numbers of a Hungarian sentence as comparable strings (T-20, DESIGN 8.3).

A number in a summary must stand in a cited fact. Both texts go through `numbers`, so `8` and
`nyolc`, `2,5` and `2.5`, `12 000` and `12000` are the same number. Digits with a letter in front of
them are a code (`B2`, `ISO9001`): it equals only itself and is no support for the bare digits.

A numeral word is read by a closed grammar. Some numerals are also the start of ordinary words
(`ötlet`, `hatás`, `kétség`, `százalék`, `hétfő`), so these accept only listed endings; a word that
starts with `három` or `tizenkettő` cannot be anything else. `egy` is an article, except before a
unit of time (`egy éve`). When a word can be both (`hat`, `hét`), it is a number: a true sentence
that is dropped costs less than a false one that is kept. The unit is not compared (`5 év` supports
`5 hónap`): that is measured in F4.
"""

import re
import unicodedata
from decimal import Decimal
from functools import lru_cache
from typing import Final

from esco_hr_agent.guards.characters import latin_look_alikes, without_hidden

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
_HALF: Final = re.compile(r"fél(?:év\w*|órás|napos|millió\w*)?|fel(?:e|ét|ében|éből|ének|ével|ére)")
#: `harmada`, `negyedét`: the part, not the ordinal (`harmadik`)
_PART: Final = re.compile(
    r"(?P<n>harmad|negyed|ötöd|hatod|heted|nyolcad|kilenced|tized)(?:a|e|á\w{1,3}|é\w{1,3})"
)
_PART_OF: Final = {
    "harmad": 3, "negyed": 4, "ötöd": 5, "hatod": 6, "heted": 7, "nyolcad": 8, "kilenced": 9,
    "tized": 10,
}  # fmt: skip
_SCALES: Final = {"ezer": 1000, "millió": 10**6, "milliárd": 10**9}
_SCALED_WORD: Final = re.compile(r"(?P<times>\w{0,40}?)(?P<scale>millió|milliárd)\w{0,12}")
_COUNTS: Final = {"nulla": "0", "tucat": "12", "tucatnyi": "12"}
_MAX_WORD: Final = 60

#: `egy éve` is an amount of time, `egy raktár` is not an amount
_ONE: Final = re.compile(
    r"\begy(?=\s?(?:év(?:e|ig|et|es|en|re|ben|vel|nyi|i)?|hónap\w{0,4}"
    r"|nap(?:ja|ig|os|ot|pal|nyi|ra)?|hét|hete|hétig|hetet|hetes|héttel)\b)"
)
_PLACEHOLDER: Final = re.compile(r"\[[^\W\d_]{1,12}_[0-9]{1,6}\]")
#: Roman numerals: of I, V and X, or a year; `CV`, `DC` and `MI` are words
_ROMAN: Final = re.compile(
    r"\b(?=[IVX]{2,8}\b|M[MDCLXVI]{3,14}\b)"
    r"M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})(?<=[MDCLXVI])\b"
)
_ROMAN_DIGITS: Final = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
_NUMBER: Final = re.compile(
    r"(?<![^\W\d_])(?P<code>[^\W\d_]{1,12}[0-9]+)"
    r"|(?<![0-9])(?P<grouped>[0-9]{1,3}(?:[ .][0-9]{3})+)(?![0-9])"
    r"|(?P<plain>[0-9]+(?:[.,][0-9]+)?)"
)
_SCALED: Final = re.compile(
    r"(?<![\w.,])(?P<times>[0-9]{1,9}(?:[.,][0-9]{1,6})?)\s{0,3}(?P<scale>ezer|millió|milliárd)\w{0,12}"
)
#: a scale word that no number stands before: `milliós`, `ezer`
_BARE_SCALE: Final = re.compile(r"\b(?P<scale>ezer\b|millió|milliárd)\w{0,12}")
_WORD: Final = re.compile(r"[^\W\d_]+")
_FRACTION: Final = re.compile(r"(?<![0-9/])([0-9]{1,4})\s?/\s?([0-9]{1,4})(?![0-9/])")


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


def _times(number: str, scale: str) -> str:
    """`2.5` and `millió` -> `2500000`."""
    return _canonical(format(Decimal(number.replace(",", ".")) * _SCALES[scale], "f"))


def _part(word: str) -> str | None:
    """A part of a whole: `felét` -> `0.5`, `harmada` -> `1/3`, `kétharmadát` -> `2/3`."""
    if _HALF.fullmatch(word):
        return "0.5"
    for part, value in _PARTS.items():
        if word.startswith(part):
            return value
    found = _PART.fullmatch(word)
    return f"1/{_PART_OF[found['n']]}" if found else None


@lru_cache(maxsize=1 << 14)
def numeral(word: str) -> str | None:
    """The number (or the part of a whole) a lowercase word says: `nyolcéves` -> `8`, or None."""
    if len(word) > _MAX_WORD:
        return None
    if word in _IRREGULAR:
        return str(_IRREGULAR[word])
    if word in _COUNTS:
        return _COUNTS[word]
    scaled = _SCALED_WORD.fullmatch(word)
    if scaled:
        times = (numeral(scaled["times"]) if scaled["times"] else None) or "1"
        return _times("1" if "/" in times else times, scaled["scale"])
    part = _part(word)
    if part is not None:
        return part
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


def _plain_text(text: str) -> str:
    """What is read: no hidden characters, plain letters, every decimal digit as 0-9."""
    folded = unicodedata.normalize("NFKC", without_hidden(text))
    if folded.isascii():
        return folded
    return latin_look_alikes(
        "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in folded)
    )


def _roman(digits: str) -> str:
    """`XV` -> `15`; the pattern has checked the form."""
    values = [_ROMAN_DIGITS[digit] for digit in digits]
    later = [*values[1:], 0]
    return str(sum(v if v >= after else -v for v, after in zip(values, later, strict=True)))


def fractions(text: str) -> frozenset[str]:
    """The fractions written in digits, as ordered pairs: `2 / 4` -> `2/4`."""
    clean = _PLACEHOLDER.sub(" ", _plain_text(text)).replace("\u2044", "/")
    return frozenset(
        f"{_canonical(one)}/{_canonical(other)}" for one, other in _FRACTION.findall(clean)
    )


def numbers(text: str) -> frozenset[str]:
    """Every number of `text`, written in digits, in words or as a part of a code."""
    found: set[str] = set()

    def in_digits(match: re.Match[str]) -> str:
        """A numeral word as digits between spaces; a part of a whole is noted and goes."""
        value = None if _BARE_SCALE.fullmatch(match[0]) else numeral(match[0])
        if value is None:
            return match[0]
        if "/" in value:
            found.add(value)
            return " "
        return f"  {value}  "

    def scaled(match: re.Match[str]) -> str:
        found.add(_times(match.groupdict().get("times") or "1", match["scale"]))
        return "  "

    clean = _PLACEHOLDER.sub(" ", _plain_text(text))
    clean = _ROMAN.sub(lambda match: f"  {_roman(match[0])}  ", clean).casefold()
    clean = _SCALED.sub(scaled, _ONE.sub("  1  ", clean))
    clean = _BARE_SCALE.sub(scaled, _SCALED.sub(scaled, _WORD.sub(in_digits, clean)))
    for match in _NUMBER.finditer(clean):
        if match["code"]:
            found.add(match["code"])
        elif match["grouped"]:
            found.add(_canonical(re.sub(r"[ .]", "", match["grouped"])))
        else:
            found.add(_canonical(match["plain"]))
    return frozenset(found)
