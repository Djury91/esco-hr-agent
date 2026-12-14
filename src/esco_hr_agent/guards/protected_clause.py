"""Does one clause say a protected thing about the applicant, and which words are it? (T-15)

A clause is judged by the closed word lists of `protected_words` and by structures that say the
words are about the applicant: a first-person possessive ("férjemmel"), a first-person verb
("elváltam"), the copula next to the words ("Házas vagyok", "I am married"), `-ként`, an
age ("34 éves"), a list item of nothing but such words ("Házas", "két gyermek"), a photo with an
attach word. The same words without such a structure are about the work and stay
("Cukorbetegek diétás étrendje", "Református Általános Iskola").

The result is a `Verdict`: the whole clause goes, only some words (a modifier such as `34 éves`
in "Egy 34 éves szakács vagyok", a circumstance such as `Gyermekem születése után` in front of what
the applicant did) go, or the clause is `pending` (a word that is only sometimes
protected, such as `nő`, that goes when its neighbour in a list does).
"""

import re
from collections.abc import Sequence
from functools import cache, cached_property
from typing import Final, NamedTuple

from esco_hr_agent.guards.protected_chunks import (
    COVERING,
    INFLECTED,
    MOD_ALWAYS,
    MOD_COPULA,
    MOD_YES,
    PREPOSITIONS,
    Chunk,
    ClauseWords,
)
from esco_hr_agent.guards.protected_fields import NUM, PUNCT, WORD, Tok
from esco_hr_agent.guards.protected_words import lexicon, starts_a_listed_word, word_set

NONE_VERDICT, WHOLE_VERDICT, PENDING_VERDICT, MODS_VERDICT = "none", "whole", "pending", "mods"


class Verdict(NamedTuple):
    """What to do with a clause: kind, attribute types, and the (start, end) of the modifiers."""

    kind: str
    attrs: frozenset[str] = frozenset()
    mods: tuple[tuple[int, int], ...] = ()


NO_VERDICT: Final = Verdict(NONE_VERDICT)

#: kinds that say which attribute a clause is about
_ATTRIBUTE: Final = COVERING | {"kent", "kent_marker", "place"}
_PRESENT: Final = _ATTRIBUTE | {"illness", "child"}
_SOFT: Final = frozenset({"amb", "strong"})
_ARTICLES: Final = frozenset({"a", "an", "the"})

_YEAR_STEMS: Final = ("evem", "eveim")
_HAVE: Final = frozenset({"have", "had", "i've", "has"})
_PAST_ENDINGS: Final = ("tam", "tem")
_VERB_ENDINGS: Final = ("tam", "tem", "om", "em", "öm")
_MAX_HAVE_GAP: Final = 3
#: `I have taught children`: a perfect tense, not having (`-ed` is checked by its ending)
_DONE: Final = frozenset({"taught", "been", "led", "run", "made", "seen", "had", "done", "kept"})
#: `Édesanyámat Kiss Máriának hívják`
_NAMED: Final = frozenset({"hivjak", "hivtak", "nevu", "neve", "name", "called"})
_FAMILY: Final = frozenset(
    {"family", "background", "community", "parents", "roots", "csalad", "csaladban", "csaladbol"}
    | {"szulok", "szuloktol", "kozossegbol", "kozossegben"}
)
#: `Keresztény könyvesboltban voltam eladó`: the word says where, not who
_PLACE_ENDINGS: Final = ("ban", "ben", "nal", "nel", "bol", "rol", "tol")
#: `Widowed since 2019`, `2015 óta házas`
_SINCE: Final = frozenset({"since", "ota"})
_AND: Final = frozenset({"and", "but"})
#: `gyesen lévő kolléga`: the word before says it of the noun after
_BEING: Final = frozenset({"levo", "elo", "cover"})
_HALF: Final = frozenset({"felig", "reszben", "half"})
_FAMILY_ATTRS: Final = frozenset({"origin", "religion"})
#: words that may stay alone before a removed chain without meaning anything ("Tíz éve")
_TIME_WORDS: Final = frozenset({"eve", "evek", "ota", "honapja", "honap", "mulva", "ev", "reg"})
#: `Gyermekeim mellett végeztem el …`: when it was, not what it was
_CIRCUMSTANCE: Final = frozenset({"mellett", "utan", "elott", "ota", "kozben", "alatt", "idejen"})
_EVENTS: Final = frozenset(
    {"szuletese", "nevelese", "gondozasa", "apolasa", "gondozas", "nevelo", "halala", "betegsege"}
)
_CIRCUMSTANCE_KINDS: Final = frozenset({"poss", "kin", "phrase", "whole"})
#: `After my daughter was born I …`, `While raising my two sons I …`
_ENGLISH_LEAD: Final = frozenset(
    {"after", "before", "since", "while", "when", "raising", "having", "caring", "for"}
)
_BORN: Final = ("was", "born")
_MIN_REST: Final = 2
_YEAR: Final = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")
_YEAR_REACH: Final = 40


@cache
def _mother_labels() -> dict[int, frozenset[tuple[str, ...]]]:
    """The word sequences of "Anyja neve" / "Mother's maiden name", by length."""
    by_length: dict[int, set[tuple[str, ...]]] = {}
    for words, attr in lexicon().labels.items():
        if attr == "mothers_name" and len(words) > 1:
            by_length.setdefault(len(words), set()).add(words)
    return {size: frozenset(found) for size, found in by_length.items()}


def is_verb(token: Tok) -> bool:
    """Whether a word looks like a first-person verb (used to tell two clauses from a list)."""
    return token.kind == WORD and (
        token.folded in word_set("copula")
        or token.folded == "i"
        or (len(token.folded) >= 5 and token.folded.endswith(_VERB_ENDINGS))
    )


class _Clause(ClauseWords):
    """One clause and what its chunks say about the applicant together."""

    # --- facts about the clause ---------------------------------------------------------------

    @cached_property
    def _evidence(self) -> bool:
        """The clause is in the first person: the copula, a `-tam/-tem/-om/-em` verb or `I`."""
        return self.first_person or self._acts

    @cached_property
    def _acts(self) -> bool:
        return (
            any(
                f in word_set("copula") or (len(f) >= 5 and f.endswith(_PAST_ENDINGS))
                for f in self.fold
            )
            or any(w.text.casefold() in word_set("firstverb") for w in self.words)
            or any(c.kind == "cond" for c in self.chunks)
        )

    @cached_property
    def _holds(self) -> bool:
        """The applicant has it: a verb of having (`rendelkezem`, `I hold`)."""
        return any(w.text.casefold() in word_set("holdverb") for w in self.words)

    def _present(self) -> set[str]:
        return {c.attr for c in self.chunks if c.kind in _PRESENT}

    def _attrs(self, chunks: Sequence[Chunk]) -> set[str]:
        """The attribute types of `chunks`; a nationality next to `állampolgár` is no origin."""
        marked = {c.attr for c in chunks if c.kind in ("marker", "suffix", "kent_marker")}
        attrs = {c.attr for c in chunks if c.kind in _ATTRIBUTE - {"weak", "place"}}
        if not marked:
            attrs |= {c.attr for c in chunks if c.kind in ("weak", "place")}
        return attrs

    # --- the clause says it whole -------------------------------------------------------------

    def _whole_attrs(self) -> set[str]:
        attrs = self._mothers_name() | self._born() | self._have() | self._decade()
        attrs |= self._from_family()
        present = self._present()
        for chunk in self.chunks:
            attrs |= self._chunk_whole(chunk, present)
        return attrs

    def _chunk_whole(self, chunk: Chunk, present: set[str]) -> set[str]:
        attr = {chunk.attr}
        match chunk.kind:
            case "poss" | "whole" | "verb" | "kent_marker":
                return attr
            case "life":
                return self._attrs([c for c in self.chunks if c.kind in COVERING]) or {"origin"}
            case "cond":
                return attr if chunk.attr in present else set()
            case "photo":
                return attr if self._attached else set()
            case "marker":
                return attr if self._holds else set()
            case "phrase" | "ambphrase":
                return attr if self._evidence and not self._describes(chunk) else set()
            case "kin":
                return self._about_relative(present)
            case "enverb":
                return attr if self._says_i else set()
            case "encond":
                return attr if self._says_i and chunk.attr in present else set()
        return set()

    def _about_relative(self, present: set[str]) -> set[str]:
        """A parent's origin or name ("A szüleim Erdélyből települtek át"), not a parent's shop."""
        if self._named:
            return {"mothers_name"}
        return set() if self._says_i or self._acts else present

    @cached_property
    def _named(self) -> bool:
        return not _NAMED.isdisjoint(self.fold)

    @cached_property
    def _says_i(self) -> bool:
        return "i" in self.fold

    def _describes(self, chunk: Chunk) -> bool:
        """The phrase says it of somebody else: "fogyatékkal élő fiatalok"."""
        after = self._at(chunk.last)
        if after in _BEING:
            return True
        if not after or chunk.mod == INFLECTED or after.endswith(("kent", *_PAST_ENDINGS)):
            return False
        written = self.words[chunk.last].text.casefold()
        return not (
            self.words[chunk.last].kind == NUM
            or self._neutral(chunk.last)
            or after in PREPOSITIONS
            or after in word_set("copula")
            or written in word_set("firstverb")
            or written in word_set("holdverb")
        )

    def _from_family(self) -> set[str]:
        """`I come from a Romani family`: an attribute word right before `family`."""
        if not self._evidence:
            return set()
        return {
            chunk.attr
            for chunk in self.chunks
            if chunk.attr in _FAMILY_ATTRS
            and chunk.kind in COVERING
            and self._at(chunk.last) in _FAMILY
        }

    @cached_property
    def _attached(self) -> bool:
        return any(starts_a_listed_word(f, "attach") for f in self.fold)

    def _mothers_name(self) -> set[str]:
        for size, labels in _mother_labels().items():
            for start in range(len(self.fold) - size + 1):
                if tuple(self.fold[start : start + size]) in labels:
                    return {"mothers_name"}
        return set()

    def _born(self) -> set[str]:
        for index, word in enumerate(self.fold):
            if word == "szulettem" or (word == "born" and self._at(index - 1) == "was"):
                dated = any(w.kind == NUM for w in self.words)
                return {"age"} if dated else {"origin"}
        return set()

    def _have(self) -> set[str]:
        """`I have two children`, `I have a chronic illness`."""
        for index, word in enumerate(self.fold):
            if word in _HAVE and (word == "i've" or self._at(index - 1) == "i"):
                for first in range(index + 1, index + _MAX_HAVE_GAP + 1):
                    if self._at(first) in PREPOSITIONS | _DONE or self._at(first).endswith("ed"):
                        break
                    for chunk in self.starts.get(first, ()):
                        if chunk.kind in ("child", "illness", "strong", "amb"):
                            return {chunk.attr}
        return set()

    def _after_age(self, index: int) -> bool:
        return self._is_numeral(index - 1, only_ages=True) or any(
            chunk.attr == "age" for chunk in self.ends.get(index, ())
        )

    def _decade(self) -> set[str]:
        """`A harmincas éveim közepén járok`: a decade word and `éveim`."""
        for index, word in enumerate(self.fold):
            if index and word.startswith(_YEAR_STEMS) and self._after_age(index):
                return {"age"}
        return set()

    # --- the copula next to protected words ---------------------------------------------------

    def _neutral(self, index: int) -> bool:
        return self.covered[index] or self.fold[index] in self.glue

    def _chain(self) -> Verdict | None:
        for index, hungarian in self.copulas:
            first = index
            while hungarian and first > 0 and self._neutral(first - 1):
                first -= 1
            last = index + 1
            if not hungarian and self._at(last) == "of":
                last += 1
            while last < len(self.words) and self._neutral(last):
                last += 1
            while not hungarian and last > index + 1 and self._at(last - 1) in _AND:
                last -= 1
            attrs = self._chain_attrs(first, index, last, hungarian)
            if attrs and self._at(last) in _AND and last + 1 < len(self.words):
                span = (self.words[0].start, self.words[last].end)
                return Verdict(MODS_VERDICT, frozenset(attrs), (span,))
            if attrs:
                return self._chain_verdict(first if hungarian else 0, attrs)
        return None

    def _chain_verdict(self, first: int, attrs: set[str]) -> Verdict:
        """The whole clause, or from `first` on when other content stands before the chain."""
        before = range(first)
        protected = any(chunk.kind in _PRESENT for i in before for chunk in self.starts.get(i, ()))
        if first and _YEAR.match(self.fold[first - 1]):
            return self._whole(attrs | {"age"})
        content = any(
            self.fold[i] not in self.glue | _TIME_WORDS and not self._is_numeral(i, only_ages=False)
            for i in before
        )
        if protected or not content:
            return self._whole(attrs)
        span = (self.words[first].start, self.words[-1].end)
        return Verdict(MODS_VERDICT, frozenset(attrs), (span,))

    def _whole(self, attrs: set[str]) -> Verdict:
        covering = [c for c in self.chunks if c.kind in _ATTRIBUTE]
        return Verdict(WHOLE_VERDICT, frozenset(attrs | self._attrs(covering)))

    def _chain_attrs(self, first: int, copula: int, last: int, hungarian: bool) -> set[str]:
        inside = [
            c for i in range(first, last) for c in self.starts.get(i, ()) if c.kind in COVERING
        ]
        before = any(c.first < copula for c in inside)
        after = [c for c in inside if c.first > copula]
        reaches_end = last == len(self.words) or (not hungarian and self.fold[last] in PREPOSITIONS)
        if before:
            return self._attrs(inside)
        return self._attrs(after) if after and reaches_end else set()

    # --- a list item of nothing but protected words -------------------------------------------

    def _elliptical(self) -> Verdict | None:
        covering = [c for c in self.chunks if c.kind in COVERING]
        if self._bare_age():
            return Verdict(PENDING_VERDICT, frozenset({"age"}))
        since = not _SINCE.isdisjoint(self.fold)
        if not covering or any(
            not (
                self._neutral(i)
                or self.fold[i] in word_set("copula")
                or (since and (self.fold[i] in _SINCE or self.words[i].kind == NUM))
            )
            for i in range(len(self.words))
        ):
            return None
        kinds = {c.kind for c in covering}
        attrs = frozenset(self._attrs(covering))
        with_partner = "weak" in kinds and kinds & {"marker", "suffix"}
        stands_alone = "strong" in kinds or with_partner or ("amb" in kinds and "suffix" in kinds)
        stands_alone = stands_alone or ("weak" in kinds and not _HALF.isdisjoint(self.fold))
        if stands_alone:
            return Verdict(WHOLE_VERDICT, attrs)
        if "amb" in kinds:
            return Verdict(PENDING_VERDICT, attrs)
        return None

    def _dated_leave(self) -> Verdict | None:
        """`2018-2021 szülési szabadság`: a listed phrase and nothing else, on a line with a year.

        Without a year it can be a topic of HR work ("szülési szabadság, táppénz").
        """
        phrases = [c for c in self.chunks if c.kind in ("phrase", "ambphrase")]
        if not phrases:
            return None
        named = {i for c in phrases for i in range(c.first, c.last)}
        rest = [i for i in range(len(self.words)) if i not in named and not self._neutral(i)]
        if any(self.words[i].kind != NUM and self.fold[i] not in word_set("month") for i in rest):
            return None
        low = max(0, self.words[0].start - _YEAR_REACH)
        if not _YEAR.search(self.text[low : self.words[-1].end + _YEAR_REACH]):
            return None
        return self._whole({c.attr for c in phrases})

    def _bare_age(self) -> bool:
        """A list item that is only a plausible age (`33` in `nő | 33 | házas`)."""
        return (
            len(self.words) == 1
            and self._is_numeral(0, only_ages=True)
            and self.words[0].text.isdigit()
        )

    # --- only some words ----------------------------------------------------------------------

    def _mods(self) -> Verdict | None:
        evidence = self._evidence
        picked = [
            c
            for c in self.chunks
            if c.kind == "kent"
            or c.mod == MOD_ALWAYS
            or (c.mod == MOD_YES and evidence and self._at(c.last) not in _BEING)
            or (c.mod == MOD_COPULA and self.copulas)
        ]
        picked += [
            c for c in (*self._before_noun(), *self._as_a(), *self._lead()) if c not in picked
        ]
        if not picked:
            return None
        spans = tuple((self.words[c.first].start, self.words[c.last - 1].end) for c in picked)
        return Verdict(MODS_VERDICT, frozenset(c.attr for c in picked), spans)

    def _as_a(self) -> list[Chunk]:
        """`As a woman in construction`: goes with its `as a`; `as a young company` stays."""
        found: list[Chunk] = []
        for index, word in enumerate(self.fold):
            if word not in ("as", "being") or self._at(index + 1) not in _ARTICLES:
                continue
            for chunk in self.starts.get(index + 2, ()):
                follows = self._at(chunk.last)
                if chunk.kind in _SOFT | {"phrase"} and (not follows or follows in PREPOSITIONS):
                    found.append(chunk._replace(first=index))
                    break
        return found

    def _lead(self) -> list[Chunk]:
        """`Single mum with ten years in catering`: the line starts with nothing else."""
        if "with" not in self.fold:
            return []
        end = self.fold.index("with")
        lead = [c for i in range(end) for c in self.starts.get(i, ()) if c.kind in _SOFT]
        if not any(c.kind == "strong" for c in lead) or not all(map(self._neutral, range(end))):
            return []
        return [c._replace(first=0, last=end + 1) for c in lead]

    def _before_noun(self) -> list[Chunk]:
        """`Idősebb munkavállaló vagyok`, `I am a female chef`: the word beside the head noun."""
        found: list[Chunk] = []
        for index, hungarian in self.copulas:
            if hungarian:
                head = index - 1
                inflected = self.fold[head].endswith(_PLACE_ENDINGS)
                if head >= 1 and not self._neutral(head) and not inflected:
                    found += [c for c in self.ends.get(head, ()) if c.kind in _SOFT | {"phrase"}]
                continue
            start = index + 1
            while start < len(self.words) and self.fold[start] in _ARTICLES:
                start += 1
            found += [
                c
                for c in self.starts.get(start, ())
                if c.kind in _SOFT and c.last < len(self.words) and not self._neutral(c.last)
            ]
        return found

    # --- a circumstance of the work -----------------------------------------------------------

    def _circumstances(self) -> list[Chunk]:
        """The protected pieces that only say when: `A két kisfiam nevelése közben`."""
        found: list[Chunk] = []
        for chunk in self.chunks:
            if chunk.kind not in _CIRCUMSTANCE_KINDS:
                continue
            first, last = chunk.first, chunk.last
            low = found[-1].last if found else 0
            if self._at(first - 1) in _ENGLISH_LEAD:
                while first > low and self._at(first - 1) in _ENGLISH_LEAD:
                    first -= 1
                last += len(_BORN) if tuple(self.fold[last : last + 2]) == _BORN else 0
            else:
                last += self._at(last) in _EVENTS
                if self._at(last) not in _CIRCUMSTANCE:
                    continue
                last += 1
                while first > low and (
                    self._neutral(first - 1) or self._is_numeral(first - 1, only_ages=False)
                ):
                    first -= 1
            found.append(chunk._replace(first=first, last=last))
        return found

    def _without_circumstances(self) -> Verdict | None:
        """Only the circumstances go, when what is left says work and nothing protected."""
        found = self._circumstances()
        if not found:
            return None
        gone = {index for chunk in found for index in range(chunk.first, chunk.last)}
        rest = [word for index, word in enumerate(self.words) if index not in gone]
        passed = self.glue | word_set("copula")
        if sum(word.folded not in passed for word in rest) < _MIN_REST:
            return None
        if _Clause(self.text, rest).judged().kind != NONE_VERDICT:
            return None
        spans = tuple((self.words[c.first].start, self.words[c.last - 1].end) for c in found)
        return Verdict(MODS_VERDICT, frozenset(c.attr for c in found), spans)

    def verdict(self) -> Verdict:
        """The verdict; a circumstance of the work goes alone."""
        return self._without_circumstances() or self.judged()

    def judged(self) -> Verdict:
        """The clause as a whole, in the order: said whole, copula, list item, modifiers."""
        if self._mothers_name():
            return Verdict(WHOLE_VERDICT, frozenset({"mothers_name"}))
        attrs = self._whole_attrs()
        if attrs:
            return self._whole(attrs)
        found = self._chain() or self._elliptical() or self._dated_leave() or self._mods()
        return found or NO_VERDICT


def judge(text: str, tokens: Sequence[Tok]) -> Verdict:
    """The verdict on one clause: `tokens` are its tokens in the positions of `text`."""
    if not any(t.kind != PUNCT for t in tokens):
        return NO_VERDICT
    return _Clause(text, tokens).verdict()
