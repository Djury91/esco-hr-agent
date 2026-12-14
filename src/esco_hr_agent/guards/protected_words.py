"""The closed word lists of the protected attributes and how one word is looked up (T-15).

The lists are data (`data/protected_*.txt`, sections in brackets, see their headers); the
structures that say "this is about the applicant" are code (`protected_clause`,
`protected_fields`). Everything is compared without case and accents (`fold`), so `HÁZAS`, `Házas`
and `hazas` are one word.

A word is looked up by plain dictionary access only (the text is untrusted, so there is no
pattern that can backtrack): as it is; with `-ként` ("nőként"); with a case ending of a noun
("állampolgársággal", "asztmában"); as a first-person possessive in any case ("férjemmel",
"gyermekeimről"); as a country or region with a case ending ("Szíriából").
"""

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache, lru_cache
from importlib.resources import files
from itertools import product
from typing import Final, NamedTuple

from esco_hr_agent.guards.pii_text import fold

MAX_WORD: Final = 40

# The roles a word (or a phrase) can have. The attribute type goes with it in a `Reading`.
STATE, AMB, WEAK = "state", "amb", "weak"
MARKER, SUFFIX = "marker", "suffix"
CHILD, ILLNESS, PHOTO = "child", "illness", "photo"
VERB, LIFE, COND = "verb", "life", "cond"
ENVERB, ENCOND = "enverb", "encond"
PHRASE, AMBPHRASE, WHOLE = "phrase", "ambphrase", "whole"
POSS, KENT, KENT_MARKER, PLACE = "poss", "kent", "kent_marker", "place"
ADVERB = "adverb"
KIN = "kin"
MY = "my"


class Reading(NamedTuple):
    """One thing a word can be: a role, the attribute type and (rarely) the word before it."""

    role: str
    attr: str
    needs: str = ""


class Phrase(NamedTuple):
    """Folded words in a row; the last one may carry a case ending."""

    words: tuple[str, ...]
    reading: Reading


_HEADER: Final = re.compile(r"\[(?P<role>[a-z]+)(?:\s+(?P<attr>[a-z_]+))?\]")
_WORD_SETS: Final = (
    "glue",
    "copula",
    "encopula",
    "month",
    "institution",
    "attach",
    "conj",
    "firstverb",
    "holdverb",
    "idiom",
)
#: roles whose word is also looked up with a case ending
_CASED: Final = (MARKER, SUFFIX, ILLNESS, CHILD, PHOTO)
#: A first-person verb folds to the same letters as a plural noun (`tanulok` / `tanulók`), so
#: these are matched with their accents.
_ACCENTED_ROLES: Final = (VERB, LIFE, COND, ENVERB, ENCOND)
_ACCENTED_SETS: Final = ("firstverb", "holdverb")
_PHRASE_ROLES: Final = {"phrase": PHRASE, "ambphrase": AMBPHRASE, "whole": WHOLE}


def _data_lines() -> Iterator[tuple[str, str, str]]:
    """Every entry of every data file as (section, attribute type, entry)."""
    folder = files("esco_hr_agent.guards").joinpath("data")
    for path in sorted(folder.iterdir(), key=lambda each: each.name):
        if not (path.name.startswith("protected_") and path.name.endswith(".txt")):
            continue
        section, attr = "", ""
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            header = _HEADER.fullmatch(line)
            if header is not None:
                section, attr = header["role"], header["attr"] or ""
            else:
                yield section, attr, line


def fold_words(entry: str) -> tuple[str, ...]:
    """The folded words of an entry; `/` and spaces separate words."""
    return tuple(fold(word) for word in re.split(r"[\s/]+", entry) if word)


# --- labels (`Label: value`) --------------------------------------------------------------------

_SLOT: Final = re.compile(r"\((?P<options>[^()]*)\)(?P<optional>\?)?|(?P<word>[^\s()]+)")


def expand_label(entry: str) -> Iterator[tuple[str, ...]]:
    """`(a|b) c (d)?` -> every folded word sequence it stands for."""
    slots: list[list[tuple[str, ...]]] = []
    for found in _SLOT.finditer(entry):
        if found["word"] is not None:
            slots.append([fold_words(found["word"])])
            continue
        options = [fold_words(option) for option in found["options"].split("|")]
        slots.append([*options, ()] if found["optional"] else options)
    for combination in product(*slots):
        yield tuple(word for part in combination for word in part)


# --- first-person possessives -------------------------------------------------------------------

_VOWELS: Final = frozenset("aeiou")
#: "my" and "our" after a vowel (`baba`) and after a consonant (`lány`)
_OPEN_ENDINGS: Final = (("m", "im"), ("nk", "ink"))
_CLOSED_ENDINGS: Final = (("om", "em", "am", "aim", "eim", "oim"), ("unk", "aink", "eink"))
_POSS_CASES: Final = frozenset(
    {"", "t", "et", "at", "ot", "nak", "nek", "mal", "mel", "ba", "be", "ban", "ben", "on", "en"}
    | {"bol", "rol", "tol", "hoz", "hez", "ra", "re", "ig", "ert", "nal", "nel", "kent", "e"}
    | {"hol", "ul", "ol"}
)
_NOUN_CASES: Final = frozenset(
    {"", "t", "et", "at", "ot", "nak", "nek", "val", "vel", "ra", "re", "ba", "be", "ban", "ben"}
    | {"on", "en", "n", "bol", "rol", "tol", "hoz", "hez", "ig", "ert", "nal", "nel", "kent"}
    | {"ok", "ek", "k", "ak"}
)
_PLACE_CASES: Final = _NOUN_CASES | {"i", "ai"}
#: what a couple says in the plural: `kisbabánk`; `gyógyszereink` is the stock of a pharmacy
_SHARED: Final = frozenset({"children", "marital_status"})
_MAX_ENDING: Final = 7
_PHRASE_ENDING: Final = 4
_COMPOUND_LENGTHS: Final = tuple(range(7, 16))
_MIN_COMPOUND_HEAD: Final = 3


def possessive_stems(lemma: str, *, ours: bool = False) -> tuple[str, ...]:
    """The folded first-person possessive stems of a folded noun: `ferj` -> `ferjem`, `ferjeim`.

    With `ours` also the plural owner (`kisbabánk`, `lányaink`).

    Vowel harmony is not modelled: every vowel variant is generated, because a made-up form that
    nobody writes costs nothing and a missed real one is a leak.
    """
    mine, our = _OPEN_ENDINGS if lemma[-1] in _VOWELS else _CLOSED_ENDINGS
    return tuple(lemma + ending for ending in (*mine, *(our if ours else ())))


def _case_fits(stem: str, ending: str, cases: frozenset[str]) -> bool:
    """`ending` is a case ending of `stem`; `-val`/`-vel` doubles a final consonant (`gel`)."""
    if ending in cases:
        return True
    return len(ending) == 3 and ending[0] == stem[-1] and ending[1:] in ("al", "el")


# --- the lexicon --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Lexicon:
    """Everything the data files say, built once."""

    exact: dict[str, tuple[Reading, ...]]
    cased: dict[str, tuple[Reading, ...]]
    poss: dict[str, tuple[Reading, ...]]
    compound: dict[str, tuple[Reading, ...]]
    places: dict[str, Reading]
    phrases: dict[str, tuple[Phrase, ...]]
    my: dict[str, tuple[Phrase, ...]]
    labels: dict[tuple[str, ...], str]
    sets: dict[str, frozenset[str]]
    longest_label: int


def _add(table: dict[str, list[Reading]], key: str, reading: Reading) -> None:
    if reading not in table.setdefault(key, []):
        table[key].append(reading)


def _freeze[V](table: dict[str, list[V]]) -> dict[str, tuple[V, ...]]:
    return {key: tuple(values) for key, values in table.items()}


def _add_possessive(
    table: dict[str, list[Reading]], entry: str, attr: str, role: str = POSS
) -> None:
    """`lemma`, `lemma: stem, stem` (irregular) or `prefix lemma` (the prefix must come before)."""
    head, _, irregular = entry.partition(":")
    *prefix, lemma = fold_words(head)
    stems = tuple(fold(stem.strip()) for stem in irregular.split(",") if stem.strip())
    for stem in stems or possessive_stems(lemma, ours=attr in _SHARED):
        _add(table, stem, Reading(role, attr, prefix[-1] if prefix else ""))


class _Builder:
    """Collects the tables while the data files are read."""

    def __init__(self) -> None:
        self.exact: dict[str, list[Reading]] = {}
        self.cased: dict[str, list[Reading]] = {}
        self.poss: dict[str, list[Reading]] = {}
        self.compound: dict[str, list[Reading]] = {}
        self.places: dict[str, Reading] = {}
        self.phrases: dict[str, list[Phrase]] = {}
        self.my: dict[str, list[Phrase]] = {}
        self.labels: dict[tuple[str, ...], str] = {}
        self.sets: dict[str, set[str]] = {name: set() for name in _WORD_SETS}

    def add(self, section: str, attr: str, entry: str) -> None:
        """File one entry of a data file under its section."""
        if section in self.sets:
            self.sets[section].add(entry.casefold() if section in _ACCENTED_SETS else fold(entry))
        elif section == "label":
            for words in expand_label(entry):
                self.labels[words] = attr
        elif section == PLACE:
            self.places[fold(entry)] = Reading(PLACE, attr)
        elif section == MY:
            words = fold_words(entry)
            self.my.setdefault(words[0], []).append(Phrase(words, Reading(WHOLE, attr)))
        elif section == KIN:
            _add_possessive(self.poss, entry, attr, KIN)
        elif section == POSS:
            _add_possessive(self.poss, entry, attr)
            self._add_compound(entry, attr)
        else:
            self._add_word(section, attr, entry)

    def _add_compound(self, entry: str, attr: str) -> None:
        """Health words are also found at the end of a compound (`lisztallergiám`)."""
        if attr == "health":
            _add_possessive(self.compound, entry, attr)

    def _add_word(self, section: str, attr: str, entry: str) -> None:
        words = fold_words(entry)
        if len(words) > 1:
            role = _PHRASE_ROLES.get(section, section if section in (VERB, LIFE) else PHRASE)
            self.phrases.setdefault(words[0], []).append(Phrase(words, Reading(role, attr)))
            return
        raw = unicodedata.normalize("NFC", entry.casefold()) if section in _ACCENTED_ROLES else ""
        _add(self.exact, words[0], Reading(section, attr, raw))
        if section in _CASED:
            _add(self.cased, words[0], Reading(section, attr))
        if section == ILLNESS:
            _add_possessive(self.poss, entry, attr)
            self._add_compound(entry, attr)


@cache
def lexicon() -> Lexicon:
    """Read `data/protected_*.txt` into one `Lexicon`."""
    build = _Builder()
    for section, attr, entry in _data_lines():
        build.add(section, attr, entry)
    return Lexicon(
        _freeze(build.exact),
        _freeze(build.cased),
        _freeze(build.poss),
        _freeze(build.compound),
        build.places,
        {
            word: tuple(sorted(found, key=lambda phrase: -len(phrase.words)))
            for word, found in build.phrases.items()
        },
        _freeze(build.my),
        build.labels,
        {name: frozenset(words) for name, words in build.sets.items()},
        max(len(words) for words in build.labels),
    )


# --- looking a word up --------------------------------------------------------------------------

#: a folded word that the accent tells from an ordinary word (`nő` is a woman, `no` is not)
_ACCENT_REQUIRED: Final = {"no": "nő"}
#: `ADHD-m` is the applicant's own illness, `ADHD-s` says it of a person
_ACRONYM_ROLES: Final = {"m": POSS, "em": POSS, "s": AMB, "es": AMB}
#: `várandósan is dolgoztam`, `özvegyen`; not `vakon gépelek`
_ADVERB_ENDINGS: Final = ("an", "en", "on")
_MIN_ADVERB: Final = 6
_SHORT_ENDINGS: Final = frozenset({"en", "on", "ben", "ban", "re", "ra", "t", "et", "at", "ot"})


def _by_ending(
    word: str, table: dict[str, tuple[Reading, ...]], cases: frozenset[str]
) -> Iterator[Reading]:
    """The readings of `word` as a listed stem plus a case ending."""
    for cut in range(min(_MAX_ENDING, len(word) - 2)):
        stem = word[: len(word) - cut]
        found = table.get(stem)
        if found is not None and _case_fits(stem, word[len(stem) :], cases):
            yield from found


def _compound_ending(word: str, lex: Lexicon) -> Iterator[Reading]:
    """A health word with a first-person ending at the end of a longer word."""
    for cut in range(_MAX_ENDING):
        end = len(word) - cut
        for length in _COMPOUND_LENGTHS:
            if end - length < _MIN_COMPOUND_HEAD:
                break
            stem = word[end - length : end]
            found = lex.compound.get(stem)
            if found is not None and _case_fits(stem, word[end:], _POSS_CASES):
                yield from found


def _accent_ok(word: str, folded: str) -> bool:
    needed = _ACCENT_REQUIRED.get(folded)
    return needed is None or word.casefold() == needed


def _kent_readings(folded: str, exact: dict[str, tuple[Reading, ...]]) -> Iterator[Reading]:
    for reading in exact.get(folded[:-4], ()):
        if reading.role in (STATE, AMB, WEAK):
            yield Reading(KENT, reading.attr)
        elif reading.role in (MARKER, SUFFIX):
            yield Reading(KENT_MARKER, reading.attr)


@lru_cache(maxsize=1 << 16)
def readings(word: str) -> tuple[Reading, ...]:
    """Every reading of one word of the text (case and accents as written)."""
    folded = fold(word)
    if len(folded) > MAX_WORD or len(folded) < 2:
        return ()
    lex = lexicon()
    found: list[Reading] = []
    written = unicodedata.normalize("NFC", word.casefold())
    if _accent_ok(word, folded):
        found += (r for r in lex.exact.get(folded, ()) if not r.needs or r.needs == written)
    head, dash, tail = folded.partition("-")
    if dash and tail in _SHORT_ENDINGS:
        found += (r for r in lex.exact.get(head, ()) if r.role in (STATE, AMB))
    if dash and tail in _NOUN_CASES:
        found += (Reading(PHRASE, r.attr) for r in lex.exact.get(head, ()) if r.attr == "children")
    if folded.endswith(_ADVERB_ENDINGS) and len(folded) >= _MIN_ADVERB:
        found += (
            Reading(ADVERB, r.attr)
            for r in lex.exact.get(folded[:-2], ())
            if r.role in (STATE, AMB)
        )
    if dash and tail in _ACRONYM_ROLES:
        found += (
            Reading(_ACRONYM_ROLES[tail], r.attr)
            for r in lex.exact.get(head, ())
            if r.role == ILLNESS
        )
    if folded.endswith("kent") and len(folded) > 5 and _accent_ok(word[:-4], folded[:-4]):
        found += _kent_readings(folded, lex.exact)
    found += _by_ending(folded, lex.cased, _NOUN_CASES)
    found += _by_ending(folded, lex.poss, _POSS_CASES)
    found += _compound_ending(folded, lex)
    for cut in range(min(_MAX_ENDING, len(folded) - 2)):
        stem = folded[: len(folded) - cut]
        place = lex.places.get(stem)
        if place is not None and _case_fits(stem, folded[len(stem) :], _PLACE_CASES):
            found.append(place)
            break
    return tuple(dict.fromkeys(found))


def word_set(name: str) -> frozenset[str]:
    """One of the plain word lists of `protected_common.txt` (folded)."""
    return lexicon().sets[name]


def starts_a_listed_word(folded: str, name: str) -> bool:
    """Whether a folded word begins with an entry of the list `name` (`iskolában` / `iskola`)."""
    return any(folded.startswith(entry) for entry in word_set(name))


def phrase_fits(phrase: Phrase, words: list[str], at: int) -> bool:
    """`phrase` stands in the folded `words` from index `at` (the last word may carry a suffix)."""
    count = len(phrase.words)
    if at + count > len(words):
        return False
    if words[at : at + count - 1] != list(phrase.words[:-1]):
        return False
    last, stem = words[at + count - 1], phrase.words[-1]
    root = stem[:-1] if len(stem) > 5 else stem
    return last.startswith(root) and len(last) - len(root) <= _PHRASE_ENDING
