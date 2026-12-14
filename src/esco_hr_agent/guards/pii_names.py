"""Personal names (T-14): who the text is about, and other people by the first-name list.

Two sources, in this order:

1. *Known persons*: the header, the `Név:` field, an introduction ("Kovács Anna vagyok"), a
   signature, and in a CV the first line. Every word of a known person is masked everywhere.
2. *Listed names*: a run of capitalised words around a given name of the list.

The words are compared folded (no case, no accent) and with the Hungarian suffixes cut off.
Everything is a lookup per word, so the time is linear and no number of fake `Név:` fields pushes
the real one out.
"""

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from itertools import islice
from typing import Final

from esco_hr_agent.guards.pii_text import BOL, LB, Span, fold

# --- words --------------------------------------------------------------------------------------

_WORD: Final = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
_MAX_WORD: Final = 40


@dataclass(frozen=True, slots=True, repr=False)
class Token:
    """One word of the view: its place, its folded form and whether it starts with a capital."""

    start: int
    end: int
    fold: str
    capital: bool

    @property
    def is_initial(self) -> bool:
        return self.end - self.start == 1


def tokens_of(view: str) -> list[Token]:
    """The words of the text; an initial (`P.`) counts as a capitalised word."""
    result: list[Token] = []
    for found in _WORD.finditer(view):
        start, end = found.span()
        if end - start > _MAX_WORD:
            result.append(Token(start, end, "", False))
        else:
            capital = found[0][0].isupper() and (end - start > 1 or view[end : end + 1] == ".")
            result.append(Token(start, end, fold(found[0]), capital))
    return result


def free_tokens(tokens: list[Token], taken: bytearray) -> list[Token]:
    """The words that no masked span touches."""
    return [token for token in tokens if taken.find(1, token.start, token.end) == -1]


def _adjacent(view: str, left: Token, right: Token) -> bool:
    gap = view[left.end : right.start]
    if left.is_initial and gap.startswith("."):
        return not gap[1:].strip(" \t")
    return bool(gap) and not gap.strip(" \t")


# --- word lists ---------------------------------------------------------------------------------

_TITLES: Final = re.compile(r"dr|drne|prof|id|ifj|ozv|mr|mrs|ms|phd")
_ORGANISATION: Final = re.compile(
    r"kft|zrt|bt|nyrt|kkt|rt|ltd|inc|gmbh|llc"
    r"|(?:egyetem|foiskola|gimnazium|\w*iskola|szakgimnazium|korhaz|alapitvany|egyesulet)\w*"
)
#: the labels and section titles that stand where a name could
_SECTION: Final = re.compile(
    r"oneletrajz\w*|bemutatkoz\w*|tapasztalat\w*|cv|curriculum|vitae|resume|szakmai|profil|profile"
    r"|keszseg\w*|kepesseg\w*|kepzettseg\w*|vegzettseg\w*|tanulmanyok|nyelvtudas|nyelvek|kapcsolat"
    r"|kapcsolattarto|elerhetoseg\w*|adatok|szemelyes|munkahely\w*|palyazat|motivacios|level"
    r"|referencia|referenciak|ajanlas|telefon|mobil|email|lakcim|cim|nev|pozicio|munkakor|szuletett"
    r"|summary|experience|education|skills|languages|contact|about|objective|projects?|projekt\w*"
    r"|tisztelt|kedves|certificates?|tanusitvany\w*|position|phone|address|allas|allashirdetes|hirdetes"
)
#: the last word of a job title; the end decides, so `Csapatvezető` and `Webfejlesztő` match too
_JOB: Final = re.compile(
    r"(?:munkatars|kollega|vezeto|menedzser|manager|mernok|technikus|asszisztens|szakerto|tanacsado"
    r"|fejleszto|kezelo|szerelo|elado|konyvelo|raktaros|targoncas|gepesz|hegeszto|operator|seged"
    r"|koordinator|referens|ugyintezo|adminisztrator|titkar|titkarno|pincer|szakacs|cukrasz|apolo"
    r"|orvos|tanar|oktato|edzo|sofor|futar|takarito|festo|burkolo|asztalos|lakatos|komuves|munkas"
    r"|programozo|tesztelo|elemzo|analyst|developer|engineer|consultant|designer|specialist"
    r"|specialista|director|igazgato|administrator|architect|recepcios|ertekesito|beszerzo"
    r"|logisztikus|diszpecser|gondnok|karbantarto|kertesz|fodrasz|kozmetikus|masszor|gyakornok"
    r"|rendszergazda|helyettes|felugyelo|ellenor|kepviselo|tervezo|szervezo|jogasz|penztaros"
    r"|csomagolo|osszeszerelo|forgacsolo|esztergalyos|varrono|hentes|barista|kisegito|szakember"
    r"|tester)|sef|pek|or|boltos|pultos|senior|junior"
)
_SUFFIX: Final = re.compile(
    r"[tneai]|nak|nek|[vj]al|[vj]el|ra|re|ba|be|ban|ben|rol|bol|tol|hoz|hez|nal|nel|ert|ig|ne|kent"
    r"|[eao]k|ja|je|jat|jet|[aeou]t|(?:ek|ak)(?:kel|kal|hez|hoz|re|ra|nek|nak|et|at|t"
    r"|nal|nel|ba|be|ban|ben|bol|rol|tol|ert|ig|e|ei)"
    r"|ne(?:nak|nek|val|vel|hez|re|t)|(?<=x)sz[ae]l"
)
#: `-val`, `-vel` after a consonant: Péterrel, Tamással, Balázzsal, Györggyel
_WITH: Final = re.compile(
    r"(?P<stem>\w+?)(?P<double>ccs|ggy|lly|nny|ssz|tty|zzs|([bcdfghjklmnprstvwxz])\3)[ae]l"
)
_MAX_SUFFIX: Final = 6
#: suffixes with a front vowel, and a stem they cannot follow: its last vowel is `a` or `á`. Not
#: here: `-é`, `-ét` and `-ék…` (the family of), which follow any name: `Tamásé`, `Tamásékkal`
_FRONT_SUFFIX: Final = re.compile(r"nek|[vj]el|\w+el|re|be|ben|hez|nel|je|jet")
_BACK_STEM: Final = re.compile(r"\w*a[^\Waeiou]*")


def _lines(name: str) -> Iterator[str]:
    path = files("esco_hr_agent.guards").joinpath("data", name)
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            yield line.strip()


@cache
def _given_names() -> frozenset[str]:
    return frozenset(map(fold, _lines("first_names_hu.txt")))


@cache
def _ambiguous_names() -> frozenset[str]:
    return frozenset(map(fold, _lines("ambiguous_first_names_hu.txt")))


@cache
def _family_names() -> dict[str, bool]:
    """The folded family name and whether it proves a person without a given name."""
    return {
        fold(line.rstrip("?")): not line.endswith("?") for line in _lines("family_names_hu.txt")
    }


def _stems(word: str) -> Iterator[tuple[str, str]]:
    """The folded word itself, then the word without each Hungarian suffix it may end with."""
    yield word, ""
    for length in range(1, min(_MAX_SUFFIX, len(word) - 1) + 1):
        if _SUFFIX.fullmatch(word, len(word) - length):
            yield word[:-length], word[-length:]
    found = _WITH.fullmatch(word)
    if found is not None:
        yield found["stem"] + found["double"][1:], found["double"] + "al"


def _clashes(stem: str, suffix: str) -> bool:
    """Against the vowel harmony: `Lara` gives `Larával`, so `Laravel` is another word."""
    return bool(_FRONT_SUFFIX.fullmatch(suffix) and _BACK_STEM.fullmatch(stem))


def _known_stem(word: str, names: frozenset[str], *, short: bool = False) -> str | None:
    """The listed name in `word`. A short name needs a long suffix, as `Edén` is not `Ede`,
    unless the caller allows a `short` one because it has another sign of a person."""
    for part in word.split("-"):
        for stem, suffix in _stems(part):
            if stem not in names or _clashes(stem, suffix):
                continue
            if short or not suffix or len(stem) >= 4 or len(suffix) >= 3:
                return stem
    return None


def _family(word: str) -> bool | None:
    """None: not a listed family name; else whether it proves a person on its own."""
    found = [
        _family_names()[stem]
        for part in word.split("-")
        for stem, _ in _stems(part)
        if stem in _family_names()
    ]
    return max(found) if found else None


def _given_positions(words: list[Token]) -> list[int]:
    """Where the given names are; one that may be another word counts only beside a family name."""
    result = []
    for index, word in enumerate(words):
        if _known_stem(word.fold, _given_names()) is not None:
            result.append(index)
        elif (
            _known_stem(word.fold, _ambiguous_names()) is not None
            or _known_stem(word.fold, _given_names(), short=True) is not None
        ):
            beside = words[max(0, index - 1) : index] + words[index + 1 : index + 2]
            if any(_family(near.fold) is not None for near in beside):
                result.append(index)
    return result


def _runs(
    view: str, tokens: list[Token], breaks: Callable[[Token], bool]
) -> Iterator[tuple[int, int]]:
    """Index ranges of consecutive capitalised words joined by plain spaces."""
    start: int | None = None
    for index, token in enumerate(tokens):
        fits = token.capital and bool(token.fold) and not breaks(token)
        if fits and start is not None and _adjacent(view, tokens[index - 1], token):
            continue
        if start is not None:
            yield start, index
        start = index if fits else None
    if start is not None:
        yield start, len(tokens)


def _is_title(token: Token) -> bool:
    return _TITLES.fullmatch(token.fold) is not None


def _breaks(token: Token) -> bool:
    return _is_title(token) or _SECTION.fullmatch(token.fold) is not None


# --- known persons ------------------------------------------------------------------------------

#: the folded words of one person
Person = frozenset[str]

_MAX_NAME_WORDS: Final = 5
_MAX_SHARED: Final = 50
_FIRST_LINES: Final = 4
_HEADER: Final = re.compile(rf"{BOL}[ \t]{{0,3}}#[ \t]+(?P<t>[^{LB}]*)")
_AFTER_NAME: Final = re.compile(r"[ \t*_.]*(?:\Z|[,;:|·•–—(/-])")
_LINE: Final = re.compile(rf"[^{LB}]+")
_NAME_FIELD: Final = re.compile(
    rf"{BOL}[ \t>*_|-]*(?:(?:teljes|születési|leánykori|viselt)[ \t]+név"
    r"|(?:vezeték|kereszt|utó)?név|családi?[ \t]?név|anyja[ \t]+(?:leánykori[ \t]+)?neve"
    r"|(?:full|first|last)[ \t]+name|name)"
    rf"[*_]*[ \t]*(?P<sep>[:\uff1a=]|\||[-–](?=[ \t])|(?=[{LB}]))[*_]*[ \t]*"
    rf"(?P<break>[{LB}]{{1,4}}[ \t]*)?(?P<v>(?:[^\W\d_]|[ '.-]){{1,120}})",
    re.IGNORECASE,
)
_NAME_IS: Final = re.compile(r"(?<!\w)(?:nevem|my[ \t]+name[ \t]+is)[ \t]*:?[ \t]+", re.IGNORECASE)
#: other labels of the applicant; what follows must look like a name
_APPLICANT: Final = re.compile(
    r"(?<!\w)(?:(?:jelentkező|pályázó|jelölt|munkavállaló|kapcsolattartó)(?:[ \t]+neve)?"
    r"|bemutatkozom)[ \t]*:?[ \t]+",
    re.IGNORECASE,
)
_I_AM: Final = re.compile(r"(?<=\w)[ \t]{1,5}(?:vagyok|a[ \t]+nevem)(?!\w)", re.IGNORECASE)
_CALLED: Final = re.compile(r"(?<=\w)[ \t]{1,5}hívnak(?!\w)", re.IGNORECASE)
_SIGNATURE: Final = re.compile(
    r"(?<!\w)(?:üdvözlettel|tisztelettel|köszönettel|üdv|regards|sincerely)"
    rf"[ \t]*[,:;.]?[ \t]*(?:[{LB}]{{1,4}}[ \t]*)?",
    re.IGNORECASE,
)


def _parts(words: Iterable[Token]) -> Person:
    return frozenset(
        part
        for word in words
        if not _is_title(word)
        for part in (word.fold, *word.fold.split("-"))
        if len(part) >= 2
    )


def _as_name(words: list[Token], *, trusted: bool) -> list[Token] | None:
    """The words of a run that are a name, without a job title at the end; None if it is no name.

    `trusted`: the place says it is a name (a CV's header, an introduction), so an unlisted one
    counts too. Elsewhere (the title of a job advert) a listed name has to prove it.
    """
    if len(words) > _MAX_NAME_WORDS or any(_ORGANISATION.fullmatch(w.fold) for w in words):
        return None
    core = list(words)
    while core and _JOB.fullmatch(_last_part(core[-1].fold)):
        core.pop()
    if _given_positions(words):
        return core if len(core) >= 2 else words if len(words) >= 2 else None
    proven = any(_family(word.fold) for word in core)
    if len(core) < 2 or not (proven or (trusted and len(core) == len(words))):
        return None
    return core


def _last_part(word: str) -> str:
    """The end of a compound that `_JOB` knows, else the word: `csapatvezeto` gives `vezeto`."""
    for start in range(len(word) - 4):
        if _JOB.fullmatch(word, start):
            return word[start:]
    return word


def _names_between(
    view: str, tokens: list[Token], first: int, last: int, *, trusted: bool
) -> Person | None:
    line = [token for token in tokens if first <= token.start and token.end <= last]
    for begin, end in _runs(view, line, _breaks):
        name = _as_name(line[begin:end], trusted=trusted)
        if name is not None:
            return _parts(name)
    return None


def _first_line_person(view: str, tokens: list[Token]) -> Person | None:
    """The name that starts the first line of a CV; titles (`Önéletrajz`) before it are skipped.

    After the name the line ends, or a separator or a title follows: `Kovács Anna – szakács`,
    `Kovács Anna önéletrajza`. A sentence that starts with two capitals is not a name.
    """
    filled = (found for found in _LINE.finditer(view) if found[0].strip())
    for found in islice(filled, _FIRST_LINES):
        first, last = found.span()
        line = [token for token in tokens if first <= token.start and token.end <= last]
        words = line[next((i for i, word in enumerate(line) if not _breaks(word)), len(line)) :]
        if not words:
            continue
        run = next(_runs(view, words, _breaks), (0, 0))
        if run[0] != 0 or run[1] == 0:
            return None
        rest = view[words[run[1] - 1].end : last]
        titled = run[1] < len(words) and _SECTION.fullmatch(words[run[1]].fold) is not None
        if not titled and _AFTER_NAME.match(rest) is None:
            return None
        name = _as_name(words[: run[1]], trusted=True)
        return _parts(name) if name is not None else None
    return None


def _field_value(view: str, found: re.Match[str]) -> Person | None:
    """The name in a `Név:` field. Without a colon on the line it must look like a name."""
    start, end = found.span("v")
    words = tokens_of(view[start:end])
    if view[end : end + 1] == ":" and words:
        words.pop()  # the label of the next field on the same line
    for index, word in enumerate(words):
        dot = view[start + word.end : start + word.end + 1] == "."
        if dot and not word.is_initial and not _is_title(word):
            words = words[: index + 1]  # the end of a sentence
            break
    words = [word for word in words if not _is_title(word)]
    if not words:
        return None
    if words[0].capital:
        size = next((i for i, word in enumerate(words) if not word.capital), len(words))
        words = words[:size]
    if found["sep"] not in {":", "\uff1a", "="} or found["break"] is not None:
        if not words[0].capital or any(_SECTION.fullmatch(word.fold) for word in words):
            return None
        name = _as_name(words, trusted=True)
        return _parts(name) if name is not None else None
    return _parts(words[:_MAX_NAME_WORDS]) or None


def _introduced(view: str, tokens: list[Token]) -> Iterator[Person]:
    """`A nevem Kovács Anna`, `Kovács Anna vagyok`, `Annának hívnak`, and the signature."""
    starts = {token.start: index for index, token in enumerate(tokens)}
    ends = {token.end: index for index, token in enumerate(tokens)}

    def forward(index: int | None) -> list[Token]:
        words: list[Token] = []
        while index is not None and index < len(tokens) and len(words) < _MAX_NAME_WORDS:
            token = tokens[index]
            if not token.capital or (words and not _adjacent(view, words[-1], token)):
                break
            if not _is_title(token):
                words.append(token)
            index += 1
        return words

    def backward(index: int | None) -> list[Token]:
        words: list[Token] = []
        while index is not None and index >= 0 and len(words) < _MAX_NAME_WORDS:
            token = tokens[index]
            if not token.capital or (words and not _adjacent(view, token, words[0])):
                break
            words.insert(0, token)
            index -= 1
        return words

    for found in _NAME_IS.finditer(view):
        words = forward(starts.get(found.end()))
        if words:
            yield _parts(words)
    for found in _APPLICANT.finditer(view):
        name = _as_name(forward(starts.get(found.end())), trusted=True)
        if name is not None:
            yield _parts(name)
    for found in _I_AM.finditer(view):
        name = _as_name(backward(ends.get(found.start())), trusted=True)
        if name is not None:
            yield _parts(name)
    for found in _CALLED.finditer(view):
        words = backward(ends.get(found.start()))
        if words:
            last = next((s for s, suffix in _stems(words[-1].fold) if len(suffix) == 3), None)
            yield _parts(words) | ({last} if last else set())
    for found in _SIGNATURE.finditer(view):
        words = forward(starts.get(found.end()))
        if len(words) == 1 and not _breaks(words[0]) and not _JOB.fullmatch(words[0].fold):
            rest = view[words[0].end : words[0].end + 2].strip(" \t.")
            if not rest or re.match(rf"[{LB}]", rest):
                yield _parts(words)
        name = _as_name(words, trusted=True)
        if name is not None:
            yield _parts(name)


def known_persons(view: str, tokens: list[Token], *, in_cv: bool) -> list[Person]:
    """The persons the text itself names, each once, in the order of the sources."""
    header = _HEADER.search(view)
    persons: list[Person | None] = []
    if header is not None:
        persons.append(_names_between(view, tokens, *header.span("t"), trusted=in_cv))
    if in_cv and not any(persons):
        persons.append(_first_line_person(view, tokens))
    persons += [_field_value(view, found) for found in _NAME_FIELD.finditer(view)]
    persons += _introduced(view, tokens)
    return list(dict.fromkeys(person for person in persons if person))


def known_person_spans(view: str, tokens: list[Token], persons: list[Person]) -> Iterator[Span]:
    """Every word of a known person: a lone one only when capitalised, a run of two in any case."""
    if not persons:
        return
    owners: dict[str, set[int]] = {}
    for number, person in enumerate(persons):
        for part in person:
            numbers = owners.setdefault(part, set())
            if len(numbers) < _MAX_SHARED:
                numbers.add(number)
    seen: dict[str, frozenset[int]] = {}

    def owners_of(word: str) -> frozenset[int]:
        if word not in seen:
            stems = {stem for part in (word, *word.split("-")) for stem, _ in _stems(part)}
            seen[word] = frozenset().union(*(owners.get(stem, ()) for stem in stems))
        return seen[word]

    mine = [owners_of(token.fold) if token.fold else frozenset[int]() for token in tokens]
    group: list[Token] = []
    who: frozenset[int] = frozenset()
    for index, token in enumerate(tokens):
        if group and _adjacent(view, group[-1], token):
            if mine[index] & who:
                group.append(token)
                who &= mine[index]
                continue
            # A capitalised word between two words of the person: a second family name, an initial.
            following = index + 1
            if (
                token.capital
                and not mine[index]
                and following < len(tokens)
                and mine[following] & who
                and _adjacent(view, token, tokens[following])
            ):
                group.append(token)
                continue
        yield from _group_span(group, who)
        group, who = ([token], mine[index]) if mine[index] else ([], frozenset())
    yield from _group_span(group, who)


def _group_span(group: list[Token], who: frozenset[int]) -> Iterator[Span]:
    if len(group) >= 2 or (group and group[0].capital and len(group[0].fold) >= 3):
        yield Span(group[0].start, group[-1].end, "NÉV", f"person {min(who)}", 2)


# --- other people, by the first-name list -------------------------------------------------------

_WINDOW: Final = 2


def _shielded(segment: list[Token], givens: list[int]) -> set[int]:
    """The pair that gives an organisation its name: `Nagy Péter Zrt.`, `Péter Nagy Kft.`"""
    last = len(segment) - 1
    if last in givens:
        return {last - 1, last}
    if last - 1 in givens and _family(segment[last].fold) is not None:
        return {last - 1, last}
    return set()


def _segment_spans(segment: list[Token], *, organisation: bool) -> Iterator[Span]:
    """Blocks of the run around listed first names: two words to each side, merged."""
    givens = _given_positions(segment)
    exempt = _shielded(segment, givens) if organisation else set()
    covered = [False] * (len(segment) + 1)
    for index in givens:
        if index not in exempt:
            for near in range(max(0, index - _WINDOW), min(len(segment), index + _WINDOW + 1)):
                covered[near] = near not in exempt
    block: int | None = None
    for index, flag in enumerate(covered):
        if flag and block is None:
            block = index
        elif not flag and block is not None:
            if index - block >= 2:
                words = segment[block:index]
                yield Span(words[0].start, words[-1].end, "NÉV", _list_key(words), 1)
            block = None


def _list_key(words: list[Token]) -> str:
    """One key for `Szabó Péter`, `Péter Szabó` and `Szabó Péterrel`."""
    stems = []
    for word in words:
        stem = _known_stem(word.fold, _given_names() | _ambiguous_names())
        if stem is None:
            stem = _known_stem(word.fold, frozenset(_family_names()))
        stems.append(stem or word.fold)
    return " ".join(sorted(stems))


def listed_name_spans(view: str, tokens: list[Token]) -> Iterator[Span]:
    """Names by the first-name list; a pair directly before an organisation word is a company."""
    for first, last in _runs(view, tokens, _breaks):
        run = tokens[first:last]
        follows = last < len(tokens) and _adjacent(view, run[-1], tokens[last])
        organisation = follows and _ORGANISATION.fullmatch(tokens[last].fold) is not None
        segment: list[Token] = []
        for token in run:
            if _ORGANISATION.fullmatch(token.fold):
                yield from _segment_spans(segment, organisation=True)
                segment = []
            else:
                segment.append(token)
        yield from _segment_spans(segment, organisation=organisation)
