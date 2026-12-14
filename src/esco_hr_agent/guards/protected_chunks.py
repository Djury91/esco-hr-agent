"""The protected pieces (chunks) among the words of one clause (T-15).

`ClauseWords` holds the words of a clause, their readings in the word lists and the chunks found in
them: an age ("34 éves", "I turned 40"), children with a number ("két gyermek", "no kids"), a
listed phrase, `my ...`, or a single listed word. What a chunk means for the clause as a whole is
decided in `protected_clause`.
"""

from collections.abc import Sequence
from typing import Final, NamedTuple

from esco_hr_agent.guards.pii_patterns import is_experience
from esco_hr_agent.guards.protected_fields import PUNCT, WORD, Tok
from esco_hr_agent.guards.protected_numbers import (
    DIGIT_AGE,
    accusative_age,
    adult,
    big_numeral,
    is_numeral,
)
from esco_hr_agent.guards.protected_words import (
    ADVERB,
    AMB,
    AMBPHRASE,
    CHILD,
    COND,
    ENCOND,
    ENVERB,
    ILLNESS,
    KENT,
    KENT_MARKER,
    KIN,
    LIFE,
    MARKER,
    PHOTO,
    PHRASE,
    PLACE,
    POSS,
    STATE,
    SUFFIX,
    VERB,
    WEAK,
    WHOLE,
    Phrase,
    Reading,
    lexicon,
    phrase_fits,
    readings,
    starts_a_listed_word,
    word_set,
)


class Chunk(NamedTuple):
    """Words `first` to `last` (exclusive) of a clause that are one protected thing."""

    first: int
    last: int
    kind: str
    attr: str
    mod: str = ""


#: kinds that make a word part of an all-protected list item
COVERING: Final = frozenset({"strong", "amb", "weak", "marker", "suffix"})
MOD_YES, MOD_ALWAYS, MOD_COPULA, INFLECTED = "yes", "always", "copula", "inflected"

_CHILDREN_ADJECTIVES: Final = frozenset({"gyerekes", "gyermekes"})
_AGE_VERBS: Final = frozenset({"turned", "turn", "turning", "betoltottem", "betoltom", "multam"})
#: `töltöm be a 38-at`: the same verb with its prefix behind it
_SPLIT_AGE_VERBS: Final = frozenset({"toltom", "toltottem"})
#: `50 felett vagyok`, `40 körül járok`
_ABOUT_AGE: Final = frozenset({"felett", "folott", "korul", "alatt", "koruli", "fele"})
#: `Jövőre leszek harminc`
_BECOMING: Final = frozenset({"lettem", "leszek"})
_AGE_WALK: Final = "jarok"
_WITHOUT: Final = frozenset({"no", "without", "nincs", "nincsen"})
#: `három gyerek mellett tanultam`: the children as a circumstance of the work
_BESIDE: Final = frozenset({"mellett", "utan", "anyjakent", "apjakent", "szulojekent"})
#: `gyes után`, `GYED alatt`
_AROUND: Final = frozenset({"mellett", "utan", "alatt", "ota"})
#: `two grown-up sons`, `két kiskorú gyermek`
_CHILD_ADJECTIVES: Final = frozenset(
    {"grown-up", "adult", "small", "young", "little", "teenage", "school-age", "kiskoru", "kicsi"}
    | {"kis", "pici", "nagy", "felnott", "iskolas", "ovodas", "kamasz"}
)
_PLURAL: Final = ("ok", "ek", "ak")
PREPOSITIONS: Final = frozenset(
    {"in", "with", "of", "from", "at", "for", "on", "to", "since", "by", "as", "and", "but"}
    | {"who", "which", "after", "during", "because", "while", "when"}
)
_FIRST_PERSON: Final = frozenset({"i", "my", "i'm", "i've", "me"})

_PHRASE_KINDS: Final = {PHRASE: "phrase", AMBPHRASE: "ambphrase", WHOLE: "whole"}
_ROLE_KINDS: Final = {
    STATE: "strong",
    AMB: "amb",
    WEAK: "weak",
    MARKER: "marker",
    SUFFIX: "suffix",
    CHILD: "child",
    ILLNESS: "illness",
    PHOTO: "photo",
    VERB: "verb",
    LIFE: "life",
    COND: "cond",
    ENCOND: "encond",
    ENVERB: "enverb",
    POSS: "poss",
    KENT: "kent",
    KENT_MARKER: "kent_marker",
    PLACE: "place",
    KIN: "kin",
    ADVERB: "adverb",
    PHRASE: "phrase",
    AMBPHRASE: "ambphrase",
}


_WORD_MODS: Final = {ADVERB: MOD_YES, PHRASE: INFLECTED, AMBPHRASE: INFLECTED}


def _kind_of(reading: Reading) -> str | None:
    return _ROLE_KINDS.get(reading.role)


def _mod(always: bool) -> str:
    return MOD_ALWAYS if always else MOD_YES


def _my_phrases(word: str) -> tuple[Phrase, ...]:
    """The `my ...` phrases that start with `word` or with its singular (`daughters`)."""
    table = lexicon().my
    return (*table.get(word, ()), *table.get(word.rstrip("s"), ()))


class ClauseWords:
    """The words of one clause, their readings and the protected chunks found in them."""

    def __init__(self, text: str, tokens: Sequence[Tok]) -> None:
        self.text = text
        self.words = [t for t in tokens if t.kind != PUNCT]
        self.fold = [w.folded for w in self.words]
        self.reads = [readings(w.text) if w.kind == WORD else () for w in self.words]
        self.first_person = any(f in _FIRST_PERSON for f in self.fold)
        self.copulas = self._find_copulas()
        self.chunks = self._find_chunks()
        self.starts: dict[int, list[Chunk]] = {}
        self.ends: dict[int, list[Chunk]] = {}
        for chunk in self.chunks:
            self.starts.setdefault(chunk.first, []).append(chunk)
            self.ends.setdefault(chunk.last, []).append(chunk)
        self.glue = word_set("glue")
        self.covered = self._covered()

    # --- finding the chunks -------------------------------------------------------------------

    def _find_chunks(self) -> list[Chunk]:
        found: list[Chunk] = []
        index = 0
        while index < len(self.words):
            span = (
                self._age_at(index)
                or self._children_at(index)
                or self._phrase_at(index)
                or self._my_at(index)
                or self._age_verb_at(index)
                or self._age_phase_at(index)
            )
            if span:
                found.append(span)
                index = span.last
                continue
            found += self._word_chunks(index)
            index += 1
        return found

    def _is_numeral(self, index: int, *, only_ages: bool) -> bool:
        return index < len(self.words) and is_numeral(self.words[index], only_ages=only_ages)

    def _at(self, index: int) -> str:
        return self.fold[index] if 0 <= index < len(self.fold) else ""

    def _age_at(self, index: int) -> Chunk | None:
        word = self.words[index]
        compact = DIGIT_AGE.fullmatch(word.folded)
        if compact and (compact["eves"] or "year" in word.folded) and adult(int(compact["n"])):
            return Chunk(index, index + 1, "strong", "age", _mod(compact["eves"] == "evesen"))
        if (
            word.folded.endswith("eves")
            and big_numeral(word.folded[:-4])
            and not is_experience(self.text, word.end)
        ):
            return Chunk(index, index + 1, "strong", "age", MOD_YES)
        said = word.folded in ("aged", "age") or (
            word.folded == "at" and self._at(index + 2) == "i"
        )
        if said and self._is_numeral(index + 1, only_ages=True):
            return Chunk(index, index + 2, "strong", "age", MOD_YES)
        if self._is_numeral(index, only_ages=True):
            return self._numbered_age(index)
        return None

    def _age_verb_at(self, index: int) -> Chunk | None:
        """`I turned 40`, `Betöltöttem a hatvanat`, `töltöm be a 38-at`: verb and number."""
        split = self.fold[index] in _SPLIT_AGE_VERBS and self._at(index + 1) == "be"
        if not split and self.fold[index] not in _AGE_VERBS:
            return None
        for ahead in range(index + 1, min(index + 4, len(self.words))):
            if self._is_numeral(ahead, only_ages=True) or accusative_age(self.fold[ahead]):
                return Chunk(index, ahead + 1, "whole", "age")
        return None

    def _age_phase_at(self, index: int) -> Chunk | None:
        """`Idős koromban`, `Fiatal koromban`: a life stage and `koromban`."""
        if self._at(index + 1).startswith("korom") and any(
            r.role in (STATE, AMB) and r.attr == "age" for r in self.reads[index]
        ):
            return Chunk(index, index + 2, "strong", "age", MOD_ALWAYS)
        return None

    def _numbered_age(self, index: int) -> Chunk | None:
        after, later = self._at(index + 1), self._at(index + 2)
        before = self._at(index - 1)
        if before in word_set("encopula") and (not after or after in PREPOSITIONS):
            return Chunk(index, index + 1, "strong", "age")
        if before in _BECOMING and not after:
            return Chunk(index, index + 1, "strong", "age")
        if after == "evesen":
            return Chunk(index, index + 2, "strong", "age", MOD_ALWAYS)
        if after == "eves" and later.startswith("korom"):
            return Chunk(index, index + 3, "strong", "age", MOD_ALWAYS)
        if after == "eves" and not is_experience(self.text, self.words[index + 1].end):
            return Chunk(index, index + 2, "strong", "age", MOD_YES)
        if after in ("year", "years") and later == "old":
            return Chunk(index, index + 3, "strong", "age", MOD_YES)
        if after in _ABOUT_AGE and later == _AGE_WALK:
            return Chunk(index, index + 3, "whole", "age")
        if after in _ABOUT_AGE and self.copulas:
            return Chunk(index, index + 2, "strong", "age")
        return None

    def _is_child(self, index: int) -> bool:
        return index < len(self.words) and (
            self.fold[index] in _CHILDREN_ADJECTIVES
            or any(r.role == CHILD for r in self.reads[index])
        )

    def _children_at(self, index: int) -> Chunk | None:
        """A number (or `no`) and a child word: `két gyermek`, `no kids`; `father of two`."""
        counted = self._is_numeral(index, only_ages=False) or self.fold[index] in _WITHOUT
        if counted and self._at(index + 1) in _CHILD_ADJECTIVES and self._is_child(index + 2):
            return Chunk(index, index + 3, "strong", "children")
        if counted and self._is_child(index + 1):
            beside = self._at(index + 2)
            if beside in _BESIDE:
                mod = MOD_ALWAYS if beside.endswith("kent") else MOD_YES
                return Chunk(index, index + 3, "strong", "children", mod)
            return Chunk(index, index + 2, "strong", "children")
        if (
            self._at(index + 1) == "of"
            and self._is_numeral(index + 2, only_ages=False)
            and any(r.role == AMB and r.attr == "children" for r in self.reads[index])
        ):
            return Chunk(index, index + 3, "whole", "children")
        return None

    def _phrase_at(self, index: int) -> Chunk | None:
        for phrase in lexicon().phrases.get(self.fold[index], ()):
            if not phrase_fits(phrase, self.fold, index):
                continue
            kind = _PHRASE_KINDS.get(phrase.reading.role, phrase.reading.role)
            last = index + len(phrase.words)
            if kind != "whole" and self._is_mine(last - 1):
                kind = "poss"
            ending = self.fold[last - 1][len(phrase.words[-1]) :]
            inflected = INFLECTED if ending and not ending.startswith(_PLURAL) else ""
            return Chunk(index, last, kind, phrase.reading.attr, inflected)
        return None

    def _is_mine(self, index: int) -> bool:
        """The last word of a phrase is a possessive (`tartózkodási engedélyem`)."""
        before = self._at(index - 1)
        return any(r.role == POSS and r.needs == before for r in self.reads[index])

    def _my_at(self, index: int) -> Chunk | None:
        """`my wife`, `my two daughters`: `my` and a listed noun within three words."""
        if self.fold[index] != "my":
            return None
        for ahead in range(index + 1, min(index + 4, len(self.fold))):
            for phrase in _my_phrases(self.fold[ahead]):
                if phrase_fits(phrase, self.fold, ahead):
                    return Chunk(index, ahead + len(phrase.words), "whole", phrase.reading.attr)
        return None

    def _word_chunks(self, index: int) -> list[Chunk]:
        blocked = self._blocked(index)
        found: list[Chunk] = []
        for reading in self.reads[index]:
            kind = _kind_of(reading)
            if kind is None or (blocked and kind in COVERING | {"kent", "kent_marker"}):
                continue
            if kind in ("poss", "kin") and reading.needs and self._at(index - 1) != reading.needs:
                continue
            mod = MOD_COPULA if reading.role == STATE and "-" not in self.fold[index] else ""
            mod = _WORD_MODS.get(reading.role, mod)
            after = self._at(index + 1)
            if after == "letemre" and reading.role in (STATE, AMB):
                found.append(Chunk(index, index + 2, kind, reading.attr, MOD_ALWAYS))
                continue
            if after in _AROUND and reading.role == STATE and reading.attr == "children":
                found.append(Chunk(index, index + 2, kind, reading.attr, MOD_YES))
                continue
            if after == "elo" and reading.role == ILLNESS:
                found.append(Chunk(index, index + 2, "phrase", reading.attr))
                continue
            found.append(Chunk(index, index + 1, kind, reading.attr, mod))
        return found

    def _blocked(self, index: int) -> bool:
        """An institution's name (`Református Általános Iskola`) or a figure of speech."""
        for step in (1, 2):
            if starts_a_listed_word(self._at(index + step), "institution"):
                return True
        if self.fold[index] == "married" and self._at(index + 1) == "to":
            return any(self._at(index + k) in word_set("idiom") for k in (2, 3))
        return False

    def _covered(self) -> list[bool]:
        covered = [False] * len(self.words)
        for chunk in self.chunks:
            if chunk.kind in COVERING:
                covered[chunk.first : chunk.last] = [True] * (chunk.last - chunk.first)
        return covered

    def _find_copulas(self) -> list[tuple[int, bool]]:
        """Indexes of the copula words and whether they are Hungarian (so words may precede)."""
        found: list[tuple[int, bool]] = []
        for index, word in enumerate(self.fold):
            if word in word_set("copula"):
                found.append((index, True))
            elif word in word_set("encopula") and (word == "i'm" or self._at(index - 1) == "i"):
                found.append((index, False))
        return found
