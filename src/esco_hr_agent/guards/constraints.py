"""The interview wishes, read from the user's message by code (T-32, DESIGN 8.4).

The `plan` model may propose a weekday, a part of the day and a week. The code does not take
them: it reads the message with a closed list of Hungarian words and trusts only what it finds. A
word the model found and the message does not have falls out; a word in the message wins over the
model. The result says what was understood, with dates, so that the user can check it.

When the code is not sure it uses less, and says so. A negated day is never a wanted day, and an
empty list of days after an exclusion is named, because the slot finder reads it as "every day".

A word counts only as a whole, in a form of a closed list, on folded text (accents and case
removed): "Szombathely" is no "szombat". The message is untrusted data. It is cut into tokens in
one pass and read token by token, so the time grows linearly and nothing backtracks. The message
is never quoted: the confirmation and the reasons are fixed texts and dates.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Final, Literal, NamedTuple, get_args

from pydantic import BaseModel

from esco_hr_agent.domain import Intent, SchedulingConstraints
from esco_hr_agent.guards.forbidden import tokens
from esco_hr_agent.tools.calendars import DAY_NAMES
from esco_hr_agent.tools.slots import DayConstraint, Part, Weekday

Week = Literal["this_week", "next_week"]

_DAYS: Final[tuple[Weekday, ...]] = get_args(Weekday)
_WORKDAYS: Final = frozenset(_DAYS[:5])
_MONTH_NAMES: Final = (
    "január",
    "február",
    "március",
    "április",
    "május",
    "június",
    "július",
    "augusztus",
    "szeptember",
    "október",
    "november",
    "december",
)
_PART_NAMES: Final[dict[Part, str]] = {"morning": "délelőtt", "afternoon": "délután"}
_WEEK_NAMES: Final[dict[Week, str]] = {"this_week": "ezen a héten", "next_week": "jövő hét"}
_DAYS_IN_WEEK: Final = 7

#: what is recognised and cannot be used, in the order the user is told
_NEGATION: Final = "tagadás"
_AROUND_A_DAY: Final = "valamelyik nap előtt vagy után"
_PIECE_OF_WEEK: Final = "a hét eleje, közepe vagy vége"
_PART_OF_WHICH_DAY: Final = "napszak naponként"
_UNUSED_ORDER: Final = (
    "dátum",
    "óra",
    "holnap",
    "hétvége",
    "de.",
    "este",
    _PART_OF_WHICH_DAY,
    _AROUND_A_DAY,
    _PIECE_OF_WEEK,
    "két hét múlva",
    "hónap",
    _NEGATION,
)
#: how a name is written in the confirmation, where the name alone would not be plain
_SHOWN: Final = {
    _NEGATION: "hogy mikor nem jó",
    _PART_OF_WHICH_DAY: "melyik naphoz melyik napszak tartozik",
    "holnap": "a mai vagy a holnapi nap",
}
_DATE: Final = "#date"
_HOUR: Final = "#hour"
#: "de." may be the morning, "de" is also the word "but": it is said, not guessed
_DE: Final = "#de"
_MARKER_NAMES: Final = {_DATE: "dátum", _HOUR: "óra", _DE: "de."}


# --- the dictionary -----------------------------------------------------------------------------


_Kind = Literal["plain", "from", "to"]
_KINDS: Final[dict[str, _Kind]] = {"tol": "from", "ig": "to"}


class _DayForm(NamedTuple):
    weekday: Weekday
    kind: _Kind


#: (stem, endings) of the folded name of each day; `tol` begins a range, `ig` ends one
_DAY_STEMS: Final[dict[Weekday, tuple[str, str]]] = {
    "monday": ("hetfo", " n re i ig tol t hoz vel rol nek je"),
    "tuesday": ("kedd", " en re i ig tol et hez el rol nek je"),
    "wednesday": ("szerda", " n ra i ig tol t hoz val rol nak ja"),
    "thursday": ("csutortok", " on re i ig tol et hoz kel rol nek je"),
    "friday": ("pentek", " en re i ig tol et hez kel rol nek je"),
    "saturday": ("szombat", " on ra i ig tol ot hoz tal rol nak ja"),
    "sunday": ("vasarnap", " on ra i ig tol ot hoz pal rol nak ja"),
}
#: the usual short names that are no other word ("vas", "sze" and the single letters are)
_SHORT_DAYS: Final[dict[str, Weekday]] = {
    "hetf": "monday",
    "csut": "thursday",
    "pent": "friday",
    "szomb": "saturday",
}


def _day_forms() -> dict[str, _DayForm]:
    forms = {short: _DayForm(weekday, "plain") for short, weekday in _SHORT_DAYS.items()}
    for weekday, (stem, endings) in _DAY_STEMS.items():
        for ending in endings.split(" "):
            forms[stem + ending] = _DayForm(weekday, _KINDS.get(ending, "plain"))
    return forms


_DAY_FORMS: Final = _day_forms()
_RANGE_DASHES: Final = frozenset({"-", "–", "—"})
_RANGE_REACH: Final = 2
_WEEK_WORDS: Final = frozenset({"het", "heten", "hetre", "heti", "hetben", "hetet"})
_ON_THE_WEEK: Final = frozenset({"heten", "hetre"})
#: "jövő héten hétfőn nem": the week is the frame of the sentence, "jövő hét hétfő" is one date
_FRAME: Final = _ON_THE_WEEK | {"jovoheten", "jovohetre"}
_THIS_WEEK_LEADS: Final = (("ezen", "a"), ("ebben", "a"), ("ez", "a"))
_NEXT: Final = frozenset({"jovo", "kovetkezo"})
_NEXT_WEEK_IN_ONE: Final = frozenset({"jovohet", "jovoheten", "jovohetre", "jovoheti"})
_PAST: Final = frozenset({"mult", "elozo", "elmult"})
_PARTS: Final[dict[str, Part]] = {
    "delutan": "afternoon",
    "delutani": "afternoon",
    "delutanra": "afternoon",
    "du": "afternoon",
    "delelott": "morning",
    "delelotti": "morning",
    "delelottre": "morning",
    "reggel": "morning",
    "reggelre": "morning",
}
#: a word that names a day of the calendar the search cannot use
_TOMORROW: Final = frozenset({"ma", "holnap", "holnapra", "holnaputan", "holnaputanra", "holnapi"})
_WEEKEND: Final = frozenset(
    {"hetvege", "hetvegen", "hetvegere", "hetvegei", "hetvegeig", "hetvegetol"}
)
_EVENING: Final = frozenset({"este", "estere", "esti", "estig"})
_AROUND: Final = frozenset({"elott", "utan"})
#: an hour written as a word
_HOURS: Final = frozenset(
    {"egykor", "kettokor", "haromkor", "negykor", "otkor", "hatkor", "hetkor", "nyolckor"}
    | {"kilenckor", "tizkor", "tizenegykor", "tizenkettokor", "delben", "delre"}
)
_PIECES: Final = frozenset({"elejen", "elejere", "kozepen", "kozepere", "vegen", "vegere"})
_UNUSED_WORDS: Final = {
    **_MARKER_NAMES,
    **dict.fromkeys(_TOMORROW, "holnap"),
    **dict.fromkeys(_WEEKEND, "hétvége"),
    **dict.fromkeys(_EVENING, "este"),
    **dict.fromkeys(_HOURS, "óra"),
    "honapban": "hónap",
}
_COUNTS: Final = frozenset({"egy", "1", "ket", "2", "harom", "3", "negy", "4"})
_MONTH_STEMS: Final = (
    "januar februar marcius aprilis majus junius julius augusztus szeptember oktober november"
    " december"
)
_MONTHS: Final = frozenset(
    stem + ending for stem in _MONTH_STEMS.split() for ending in ("", "ban", "ben", "i")
)
_HOUR_WORDS: Final = frozenset({"ora", "orakor", "orara", "oraig", "orat", "oratol", "orai"})
#: a word that may follow a bare hour (`kedden 10 körül`); any other word makes it a count
_AFTER_AN_HOUR: Final = frozenset(
    {"vagy", "es", "korul", "tajban", "utan", "elott", "jo", "lenne", "megfelel", "is"}
)
#: "a kedd rossz", "a péntek zsúfolt": they say no by themselves, and "nem rossz" is a yes
_BAD: Final = frozenset(
    {"rossz", "rosszul", "nehez", "nehezen", "nehezkes", "problemas", "zsufolt", "tele"}
)
_EXCEPT: Final = frozenset({"kiveve", "kivetelevel"})
_NEGATORS: Final = frozenset(
    {"nem", "ne", "se", "sem", "nincs", "nincsen", "nincsenek"}
    | _EXCEPT
    | _BAD
    | {"foglalt", "elfoglalt", "lehetetlen", "kizart", "szabin", "szabadsag", "szabadsagon"}
    | {"szabadsagra", "szabadsagot"}
)
_NOT_ONLY: Final = frozenset({"csak", "csupan", "kizarolag"})
#: "a kedd nem gond", "nem lenne baj": the day is welcome
_ACCEPTING: Final = _BAD | {
    *("gond", "gondot", "problema", "problemat", "baj", "akadaly", "szamit", "zavar")
}
_BEFORE_ACCEPTING: Final = frozenset({"lenne", "lesz", "volna", "okoz", "is"})
_CLAUSE_END: Final = frozenset(",.;!?:()\n") | {"hanem", "de", "inkabb", "viszont", "azonban"}
_ARTICLES: Final = frozenset({"a", "az"})
_JOINING: Final = frozenset({"es", "meg", "s", "illetve"})
#: words that say nothing: a clause of days and these is a bare list item
_FILLERS: Final = _ARTICLES | _JOINING | {
    *("vagy", "ez", "azt", "ezt", "is", "csak", "mondjuk", "esetleg", "talan", "akar", "sajnos"),
    *("nap", "napon", "napot", "napra"),
}  # fmt: skip
#: the words of a bare verdict: "nem jó", "nem érek rá", "nincs időm"
_VERDICT: Final = frozenset({
    *("jo", "jok", "alkalmas", "megfelelo", "megfelel", "lehet", "lesz", "lenne", "van"),
    *("erek", "er", "erunk", "ra", "tudok", "tudunk", "tudom", "mehet", "megy", "idom", "idonk"),
    *("nekem", "nekunk", "neki", "biztosan", "olyankor", "akkor", "vagyok", "vagyunk", "igen"),
})  # fmt: skip


# --- numbers: dates and hours, which are recognised and not used ----------------------------------

_DATE_SEPARATORS: Final = frozenset({".", "-", "/"})
_LAST_HOUR: Final = 24
_MAX_SHORT_NUMBER: Final = 2
_YEAR_DIGITS: Final = 4
_LAST_MONTH: Final = 12
_LAST_CLOCK: Final = 2400
#: "22-én" is a date, "10-kor" an hour, "10-re" and "25-ig" could be either
_SUFFIX_KIND: Final = {"kor": _HOUR, "en": _DATE, "an": _DATE}
_EITHER_SUFFIX: Final = frozenset({"ra", "re", "ig", "tol"})


def _is_number(words: Sequence[str], at: int) -> bool:
    return at < len(words) and words[at].isascii() and words[at].isdigit()


def _is_date_part(words: Sequence[str], at: int) -> bool:
    """A day, a month or a year: one or two digits, or four."""
    if not _is_number(words, at):
        return False
    return len(words[at]) <= _MAX_SHORT_NUMBER or len(words[at]) == _YEAR_DIGITS


def _is_word(words: Sequence[str], at: int) -> bool:
    return at < len(words) and words[at][:1].isalpha()


def _is_hour(words: Sequence[str], at: int) -> bool:
    short = _is_number(words, at) and len(words[at]) <= _MAX_SHORT_NUMBER
    return short and int(words[at]) <= _LAST_HOUR


def _at(words: Sequence[str], at: int) -> str:
    return words[at] if at < len(words) else ""


def _after_month(words: Sequence[str], at: int) -> int:
    """How many tokens of `december 22-én` follow the month name."""
    if not _is_number(words, at):
        return 0
    return 3 if _at(words, at + 1) == "-" and _is_word(words, at + 2) else 1


def _with_suffix(words: Sequence[str], at: int) -> int:
    """The `-kor` after `10:30`: 2 tokens, or none."""
    return 2 if _at(words, at) == "-" and _is_word(words, at + 1) else 0


def _hour_or_date(words: Sequence[str], at: int) -> tuple[str, int] | None:
    """`10:30`, `10 órakor`, `10-kor`, `22-én`: the marker and the tokens it replaces."""
    sign = _at(words, at + 1)
    if _at(words, at + 3) == "kozott" and _is_hour(words, at) and _is_hour(words, at + 2):
        return _HOUR, 4
    if sign == ":" and _is_number(words, at + 2):
        return _HOUR, 3 + _with_suffix(words, at + 3)
    if sign in _HOUR_WORDS:
        return _HOUR, 2
    if sign == "-" and _is_word(words, at + 2):
        return _suffixed(words, at)
    if sign == "." and _is_number(words, at + 2) and words[at + 3 : at + 5] == ["-", "kor"]:
        return _HOUR, 5
    return None


def _suffixed(words: Sequence[str], at: int) -> tuple[str, int] | None:
    suffix = words[at + 2]
    if suffix in _SUFFIX_KIND:
        return _SUFFIX_KIND[suffix], 3
    if suffix in _EITHER_SUFFIX:
        return (_HOUR if _is_hour(words, at) else _DATE), 3
    return None


def _bare_hour(words: Sequence[str], at: int) -> int:
    """The length of the hour in `kedden 10`, `délután 3`, `kedden 14.30` or `kedd 1530`, or 0."""
    before = words[at - 1] if at > 0 else ""
    if before not in _DAY_FORMS and before not in _PARTS:
        return 0
    clock = len(words[at]) == _YEAR_DIGITS and int(words[at]) <= _LAST_CLOCK
    if not clock and not _is_hour(words, at):
        return 0
    minutes = _at(words, at + 1) == "." and _is_number(words, at + 2)
    length = 3 if minutes else 1
    counted = _is_word(words, at + length) and words[at + length] not in _AFTER_AN_HOUR
    return 0 if counted else length


def _numeric_date(words: Sequence[str], at: int) -> int:
    """The length of `2026-12-22`, `2026. 12. 22.` or `12.22.`; 0 if there is none."""
    sign = _at(words, at + 1)
    if sign not in _DATE_SEPARATORS or not _is_date_part(words, at):
        return 0
    if not _is_date_part(words, at + 2):
        return 0
    if _at(words, at + 3) != sign and int(words[at]) > _LAST_MONTH:  # `14.30.` is an hour
        return 0
    if _at(words, at + 3) == sign and _is_date_part(words, at + 4):
        return 5
    return 4 if sign == "." and _at(words, at + 3) == "." else 0


def _marker(words: Sequence[str], at: int) -> tuple[str, int] | None:
    """A date or an hour at `at`: its marker and the number of tokens it takes."""
    if words[at] in _MONTHS:
        return _DATE, 1 + _after_month(words, at + 1)
    if words[at] == "de" and _at(words, at + 1) == ".":
        return _DE, 2
    if not _is_number(words, at):
        return None
    found = _hour_or_date(words, at)
    if found is not None:
        return found
    length = _numeric_date(words, at)
    if length:
        return _DATE, length
    length = _bare_hour(words, at)
    return (_HOUR, length) if length else None


def _marked(words: Sequence[str]) -> list[str]:
    """The tokens with every date and hour replaced by one marker (which no word can equal)."""
    marked: list[str] = []
    at = 0
    while at < len(words):
        found = _marker(words, at)
        marked.append(found[0] if found else words[at])
        at += found[1] if found else 1
    return marked


# --- one clause ---------------------------------------------------------------------------------


@dataclass(slots=True)
class _Clause:
    """What one clause says; `days` already holds the ends and the middle of a range.

    `beyond` are the days that an open "szerdáig" or "szerdától" covers besides its own day: they
    count when the clause excludes, and as working days when it asks. `unsure` is "nem tudom kedden
    vagy szerdán": neither a wish nor an exclusion. The rest is for `_spread_negation`: where the
    days and the first "no" stand, and what other words there are. `front` is what stood before a
    "nem hétfőn" or a "kivéve": "jövő héten kivéve hétfőn" still asks for next week.
    """

    days: list[Weekday] = field(default_factory=list)
    beyond: list[Weekday] = field(default_factory=list)
    weeks: set[Week] = field(default_factory=set)
    parts: set[Part] = field(default_factory=set)
    unused: set[str] = field(default_factory=set)
    negated: bool = False
    unsure: bool = False
    gap: frozenset[str] = frozenset()
    no_at: int = -1
    first_day: int = -1
    last_day: int = -1
    last_word: int = -1
    verdict: bool = False
    content: bool = False
    joined: frozenset[str] = frozenset()
    only: bool = False
    contrast: bool = False
    front_weeks: frozenset[Week] = frozenset()
    front_parts: frozenset[Part] = frozenset()

    def note_days(self, first: int, last: int) -> None:
        if self.first_day < 0:
            self.first_day = first
        self.last_day = last

    @property
    def bare(self) -> bool:
        """Nothing but days (with their week or part): an item of a list."""
        return bool(self.days) and not (
            self.negated or self.unsure or self.verdict or self.content or self.unused
        )

    @property
    def only_no(self) -> bool:
        """A "nem jó" alone: its day is in the clause before it."""
        said = self.days or self.weeks or self.parts or self.unused or self.content
        return self.negated and not said


_Handler = Callable[[Sequence[str], int, _Clause], int]


def _between(first: Weekday, last: Weekday) -> list[Weekday]:
    """The days from `first` to `last`; backwards across a weekend only the two ends."""
    low, high = _DAYS.index(first), _DAYS.index(last)
    return list(_DAYS[low : high + 1]) if low <= high else [first, last]


def _range_end(clause: Sequence[str], at: int, form: _DayForm) -> int:
    """The position of the day that ends a range begun at `at`, or -1."""
    if form.kind == "from":
        for end in range(at + 1, min(at + 1 + _RANGE_REACH, len(clause))):
            found = _DAY_FORMS.get(clause[end])
            if found is not None and found.kind == "to":
                return end
    elif _at(clause, at + 1) in _RANGE_DASHES and _at(clause, at + 2) in _DAY_FORMS:
        return at + 2
    return -1


def _day(clause: Sequence[str], at: int, found: _Clause) -> int:
    form = _DAY_FORMS.get(clause[at])
    if form is None:
        return 0
    if _at(clause, at + 1) in _AROUND:
        found.unused.add(_AROUND_A_DAY)
        return 2
    end = _range_end(clause, at, form)
    found.note_days(at, max(at, end))
    if end < 0:
        found.days.append(form.weekday)
        found.beyond.extend(_beyond(form))
        return 1
    found.days.extend(_between(form.weekday, _DAY_FORMS[clause[end]].weekday))
    return end - at + 1


def _beyond(form: _DayForm) -> tuple[Weekday, ...]:
    """The days before "szerdáig" or after "szerdától"; none for a plain form."""
    position = _DAYS.index(form.weekday)
    if form.kind == "to":
        return _DAYS[:position]
    return _DAYS[position + 1 :] if form.kind == "from" else ()


def _past(clause: Sequence[str], at: int, found: _Clause) -> int:
    """`múlt kedden`, `múlt héten`, `múlt hét kedden`: the past is not a wish."""
    if clause[at] not in _PAST:
        return 0
    if _at(clause, at + 1) in _WEEK_WORDS:
        return 3 if _at(clause, at + 2) in _DAY_FORMS else 2
    return 2 if _at(clause, at + 1) in _DAY_FORMS else 1


def _next(clause: Sequence[str], at: int, found: _Clause) -> int:
    """`jövő hét`, `jövőhét`, `jövő kedden`: next week."""
    if clause[at] in _NEXT_WEEK_IN_ONE:
        found.weeks.add("next_week")
        return 1
    if clause[at] not in _NEXT:
        return 0
    following = _at(clause, at + 1)
    if following in _WEEK_WORDS:
        found.weeks.add("next_week")
        return 2
    if following in _DAY_FORMS:
        found.weeks.add("next_week")
    return 1


def _this_week(clause: Sequence[str], at: int, found: _Clause) -> int:
    """`ezen a héten`, `e héten`, `a héten`."""
    if clause[at] not in _WEEK_WORDS:
        return 0
    lead = tuple(clause[max(0, at - 2) : at])
    on_the_week = lead[-1:] == ("a",) and clause[at] in _ON_THE_WEEK
    if lead[-1:] == ("e",) or lead in _THIS_WEEK_LEADS or on_the_week:
        found.weeks.add("this_week")
    return 1


def _weeks_ahead(clause: Sequence[str], at: int, found: _Clause) -> int:
    """`két hét múlva` is a time the search cannot use."""
    counted = clause[at] == "het" and at > 0 and clause[at - 1] in _COUNTS
    if counted and _at(clause, at + 1) == "mulva":
        found.unused.add("két hét múlva")
        return 1
    return 0


def _piece_of_week(clause: Sequence[str], at: int, found: _Clause) -> int:
    """`a hét elején`, `jövő hét végén`; also `jövő hónap`."""
    before = clause[at - 1] if at > 0 else ""
    if clause[at] in _PIECES and before == "het":
        found.unused.add(_PIECE_OF_WEEK)
        return 1
    if clause[at] == "honap" and before in _NEXT:
        found.unused.add("hónap")
        return 1
    return 0


def _part(clause: Sequence[str], at: int, found: _Clause) -> int:
    part = _PARTS.get(clause[at])
    if part is None:
        return 0
    found.parts.add(part)
    return 1


def _unused(clause: Sequence[str], at: int, found: _Clause) -> int:
    name = _UNUSED_WORDS.get(clause[at])
    if name is None:
        return 0
    found.unused.add(name)
    return 1


def _compared(clause: Sequence[str], at: int, _found: _Clause) -> int:
    """`inkább csütörtök, mint kedd`: the day after "mint" is neither asked nor excluded."""
    day = _after_article(clause, at + 1)
    return day - at + 1 if clause[at] == "mint" and _at(clause, day) in _DAY_FORMS else 0


def _after_article(clause: Sequence[str], at: int) -> int:
    return at + 1 if _at(clause, at) in _ARTICLES else at


def _negator(clause: Sequence[str], at: int, found: _Clause) -> int:
    word = clause[at]
    if word not in _NEGATORS:
        return 0
    following = _at(clause, at + 1)
    if at == 0 and word == "nem" and following == "tudom":
        found.unsure = True
        return 1
    accepted = _accepted(clause, at + 1)
    if accepted:
        found.verdict = True
        return accepted - at
    if word == "nem" and following in _NOT_ONLY:
        return 1
    if not found.negated:
        _first_no(clause, at, found)
    return 1


def _first_no(clause: Sequence[str], at: int, found: _Clause) -> None:
    found.negated, found.no_at = True, at
    day_next = _at(clause, _after_article(clause, at + 1)) in _DAY_FORMS
    found.contrast = clause[at] in ("nem", "ne") and day_next
    if not found.days and (found.contrast or clause[at] in _EXCEPT):
        found.front_weeks, found.front_parts = frozenset(found.weeks), frozenset(found.parts)
    elif found.days and not _FRAME.isdisjoint(clause[: found.first_day]):
        found.front_weeks = frozenset(found.weeks)


def _accepted(clause: Sequence[str], at: int) -> int:
    """The position after the words that make a "nem" a yes (`nem gond`, `nem lenne baj`), or 0."""
    if _at(clause, at) in _BEFORE_ACCEPTING:
        at += 1
    return at + 1 if _at(clause, at) in _ACCEPTING else 0


_HANDLERS: Final[tuple[_Handler, ...]] = (
    _past,
    _compared,
    _next,
    _day,
    _weeks_ahead,
    _this_week,
    _piece_of_week,
    _part,
    _unused,
    _negator,
)


def _read_clause(clause: Sequence[str], gap: frozenset[str]) -> _Clause:
    found = _Clause(
        gap=gap, joined=frozenset(clause) & (_JOINING | {"vagy"}), only="csak" in clause
    )
    at = 0
    while at < len(clause):
        used = 0
        for handler in _HANDLERS:
            used = handler(clause, at, found)
            if used:
                break
        if not used and clause[at] not in _FILLERS:
            found.last_word = at
            found.verdict |= clause[at] in _VERDICT
            found.content |= clause[at] not in _VERDICT
        at += used or 1
    return found


def _clauses(words: Iterable[str]) -> list[_Clause]:
    """The clauses of the message, each with the marks and words between it and the next one."""
    cut: list[tuple[list[str], set[str]]] = [([], set())]
    for token in words:
        clause, gap = cut[-1]
        if token in _CLAUSE_END:
            gap.add(token)
        elif gap:
            cut.append(([token], set()))
        else:
            clause.append(token)
    return [_read_clause(clause, frozenset(gap)) for clause, gap in cut if clause]


# --- where a negation reaches -------------------------------------------------------------------


_COMMA: Final = frozenset({","})


def _spread_negation(clauses: list[_Clause]) -> None:
    """Carry a "no" to the days of the neighbouring clauses that it is about.

    A comma does not end a list: "hétfőn, kedden nem jó" and "nem érek rá hétfőn, kedden" exclude
    both days, and in "kedden inkább nem" the "no" stands alone after its day. "Nem kedden,
    szerdán" is a contrast, so Wednesday is a wish.
    """
    for at, clause in enumerate(clauses):
        if not clause.negated:
            continue
        if clause.only_no:
            if "?" in clause.gap:  # "kedd jó, nem?" asks for a yes
                continue
            if at > 0:
                clauses[at - 1].negated = True
                _spread_back(clauses, at - 1)
        elif clause.days and clause.no_at > clause.last_day:
            _spread_back(clauses, at)
        elif clause.days and clause.last_word < clause.last_day:
            _spread_on(clauses, at)


def _spread_back(clauses: list[_Clause], at: int) -> None:
    """`hétfőn, kedden nem jó`; a list closed by "és" or "vagy", or before a "csak", is another."""
    while at > 0 and clauses[at - 1].bare and not clauses[at].only:
        before = clauses[at - 1]
        if before.gap != _COMMA or before.joined or len(before.days) > 1:
            return
        before.negated = True
        at -= 1


def _spread_on(clauses: list[_Clause], at: int) -> None:
    """`nem érek rá hétfőn, kedden és szerdán`; the "és" closes the list."""
    contrast = clauses[at].contrast
    while clauses[at].gap == _COMMA and at + 1 < len(clauses) and clauses[at + 1].bare:
        at += 1
        if contrast:  # "nem hétfőn, kedden és szerdán" can mean both, so it is said
            clauses[at].unsure = bool(clauses[at].joined & _JOINING)
            return
        clauses[at].negated = True
        if clauses[at].joined:
            return


# --- the whole message --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Reading:
    days: tuple[Weekday, ...]
    part: Part | None
    week: Week | None
    not_used: tuple[str, ...]


def _only[T](values: set[T]) -> T | None:
    """The one value, or None if there is none or there are two (the message is not clear)."""
    return next(iter(values)) if len(values) == 1 else None


def _read(message: str) -> _Reading:
    wanted: set[Weekday] = set()
    excluded: set[Weekday] = set()
    weeks: set[Week] = set()
    parts: set[Part] = set()
    unused: set[str] = set()
    frames: set[Week] = set()
    clauses = _clauses(_marked(tokens(message)))
    _spread_negation(clauses)
    for clause in clauses:
        unused |= clause.unused
        if clause.unsure:
            if clause.days or clause.weeks or clause.parts:
                unused.add(_NEGATION)
            continue
        if not clause.negated:
            wanted.update(clause.days, _WORKDAYS.intersection(clause.beyond))
            weeks |= clause.weeks
            parts |= clause.parts
            continue
        excluded.update(clause.days, clause.beyond)
        frames |= clause.front_weeks
        parts |= clause.front_parts
        if clause.weeks - clause.front_weeks or clause.parts - clause.front_parts:
            unused.add(_NEGATION)
    if weeks and frames - weeks:
        unused.add(_NEGATION)
    weeks = weeks or frames
    if excluded & _WORKDAYS and not wanted:
        wanted = set(_WORKDAYS)
    days = tuple(day for day in _DAYS if day in wanted and day not in excluded)
    if wanted and not days:
        unused.add(_NEGATION)
    if len(days) > 1 and len(parts) > 1:
        unused.add(_PART_OF_WHICH_DAY)
    ordered = tuple(name for name in _UNUSED_ORDER if name in unused)
    return _Reading(days, _only(parts), _only(weeks), ordered)


# --- the confirmation ---------------------------------------------------------------------------


def hungarian_date(day: date) -> str:
    """`2026. december 22.`"""
    return f"{day.year}. {_MONTH_NAMES[day.month - 1]} {day.day}."


def _week_start(today: date, week: Week) -> date:
    monday = today - timedelta(days=today.weekday())
    return monday + timedelta(days=_DAYS_IN_WEEK if week == "next_week" else 0)


def _joined(items: Sequence[str]) -> str:
    if len(items) == 1:
        return items[0]
    return f"{', '.join(items[:-1])} vagy {items[-1]}"


def _where(days: Sequence[Weekday], week: Week | None, today: date) -> str:
    if week is None:
        return " (a következő két hétben)."
    monday = _week_start(today, week)
    if not days:
        sunday = monday + timedelta(days=_DAYS_IN_WEEK - 1)
        return f" ({hungarian_date(monday)} – {hungarian_date(sunday)})."
    dates = [hungarian_date(monday + timedelta(days=_DAYS.index(day))) for day in days]
    return f", {_joined(dates)}"


def _understood(reading: _Reading, today: date) -> str | None:
    if not (reading.days or reading.part or reading.week):
        return None
    names = [DAY_NAMES[_DAYS.index(day)] for day in reading.days]
    pieces = [
        _WEEK_NAMES[reading.week] if reading.week else "",
        _joined(names) if names else "",
        _PART_NAMES[reading.part] if reading.part else "",
    ]
    head = " ".join(piece for piece in pieces if piece)
    return f"Így értettem: {head}{_where(reading.days, reading.week, today)}"


def _confirmation(reading: _Reading, today: date) -> str | None:
    sentences = [_understood(reading, today)]
    if reading.not_used:
        shown = ", ".join(_SHOWN.get(name, name) for name in reading.not_used)
        sentences.append(f"Ezt nem tudtam figyelembe venni: {shown.removesuffix('.')}.")
    text = " ".join(sentence for sentence in sentences if sentence)
    return text or None


def _mismatch(proposed: SchedulingConstraints | None, reading: _Reading) -> tuple[str, ...]:
    """The fields where the model proposed a value and the message says something else."""
    if proposed is None:
        return ()
    differs = {
        "weekday": proposed.weekday is not None and reading.days != (proposed.weekday,),
        "part_of_day": proposed.part_of_day is not None and proposed.part_of_day != reading.part,
        "week": proposed.week is not None and proposed.week != reading.week,
    }
    return tuple(name for name, different in differs.items() if different)


class ResolvedConstraints(BaseModel, frozen=True, extra="forbid", hide_input_in_errors=True):
    """The wishes of the user as the code read them; empty values mean "not asked"."""

    days: tuple[Weekday, ...] = ()
    part: Part | None = None
    week: Week | None = None
    confirmation_text: str | None = None
    mismatch: tuple[str, ...] = ()
    not_used: tuple[str, ...] = ()

    def day_constraint(self, today: date) -> DayConstraint | None:
        """The type of the slot finder; `None` when there is no wish at all."""
        if not (self.days or self.part or self.week):
            return None
        first = last = None
        if self.week is not None:
            first = _week_start(today, self.week)
            last = first + timedelta(days=_DAYS_IN_WEEK - 1)
        return DayConstraint(weekdays=frozenset(self.days), part=self.part, first=first, last=last)


def resolve_constraints(
    message: str, proposed: SchedulingConstraints | None, today: date, *, intent: Intent
) -> ResolvedConstraints | None:
    """The wishes of the message; `None` unless the intent is `interview_prep` (STATUS Q56).

    `proposed` (the model's guess) is only compared: a value the message does not have is dropped,
    and the field is named in `mismatch`. A button has no proposal; the text is read all the same.
    """
    if intent != "interview_prep":
        return None
    reading = _read(message)
    return ResolvedConstraints(
        days=reading.days,
        part=reading.part,
        week=reading.week,
        confirmation_text=_confirmation(reading, today),
        mismatch=_mismatch(proposed, reading),
        not_used=reading.not_used,
    )
