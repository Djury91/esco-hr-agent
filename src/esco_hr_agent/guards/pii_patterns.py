"""Personal values with a shape of their own (T-14): links, e-mails, numbers, addresses, dates.

Every rule is a bounded pattern or a small scan, so the time grows about linearly with the text.
Priorities decide an overlap: URL 9, e-mail 8, handles and labelled numbers 7, addresses and phones
with a prefix 6, dates and the other phones 5, the rest of a labelled field 4, ages 3.
"""

import re
from bisect import bisect_left
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Final

from esco_hr_agent.domain import PiiKind
from esco_hr_agent.guards.pii_text import BOL, LB, LB_SET, Span, fold

# --- URLs, social profiles, e-mail --------------------------------------------------------------

_URL_TRAIL: Final = ".,;:!?)]}>\"'"
_URL_BODY: Final = r"[^\s<>\"']"
_SITES: Final = (
    "linkedin|github|gitlab|facebook|instagram|twitter|xing|bitbucket|behance|tiktok|youtube"
)
_URL_RULES: Final = (
    (re.compile(rf"(?<!\w)(?:https?|ftp)://{_URL_BODY}+", re.IGNORECASE), 9),
    (re.compile(rf"(?<![\w.@/-])www\.[\w-]+\.{_URL_BODY}*", re.IGNORECASE), 9),
    (
        re.compile(
            rf"(?<![\w.@/-])(?:[a-z]{{2,3}}\.)?(?:{_SITES})\.(?:com|net|hu|me)(?![\w-])"
            rf"(?:/{_URL_BODY}*)?",
            re.IGNORECASE,
        ),
        9,
    ),
    # A bare domain ranks below an e-mail address: `anna@\nexample.hu` is one address. With a
    # capital first letter and no path it is the name of an employer (Booking.com).
    (
        re.compile(
            rf"(?<![\w.@/-])(?![A-ZÁÉÍÓÖŐÚÜŰ][\w.-]*(?![\w./-]))[^\W_]+(?:[.-][^\W_]+)*"
            rf"\.(?:hu|com|org|eu|dev|me|info|blog|online|github\.io)(?!\w|-[\w-]*\.)(?:/{_URL_BODY}*)?"
        ),
        7,
    ),
)
_WEBSITE: Final = re.compile(
    r"(?<!\w)(?:weboldal|honlap|website|web|portfólió|portfolio|blog)\w{0,4}[ \t]*[:=-][ \t]*"
    rf"(?P<h>[\w-]{{1,63}}(?:\.[\w-]{{1,63}}){{1,4}}(?:/{_URL_BODY}*)?)",
    re.IGNORECASE,
)
#: `LinkedIn: kovacs-anna-12`, `GitHub: annak`: one word alone in its field (see `_is_user_name`)
_PROFILE_FIELD: Final = re.compile(
    rf"(?<!\w)(?:{_SITES}|fb|insta)(?:[ \t-]{{1,3}}(?:profil|oldal)\w{{0,3}})?(?!\w)"
    rf"[ \t]*[:=|][ \t]*(?P<h>[\w./-]{{3,80}})"
    rf"(?=[ \t]*(?:[|·•,;{LB}]|\Z))",
    re.IGNORECASE,
)
_HANDLE_AT_LINE_START: Final = re.compile(rf"{BOL}[ \t>*•·-]*(?P<h>@[\w.]{{2,40}})(?![\w.]*@)")
_HANDLE_AFTER_LABEL: Final = re.compile(
    r"(?<!\w)(?:twitter|instagram|insta|tiktok|telegram|mastodon|facebook|github|gitlab|"
    r"linkedin|skype|discord)(?!\w)[ \t]*[:\-–|]?[ \t]*(?P<h>@[\w.]{2,40})",
    re.IGNORECASE,
)
_HANDLE_USERNAME: Final = re.compile(
    r"(?<!\w)(?:skype|discord|telegram|signal|icq)(?!\w)[ \t]*[:=][ \t]*(?P<h>@?[\w.-]{2,40})",
    re.IGNORECASE,
)
_MAX_LOCAL: Final = 128
_MAX_DOMAIN: Final = 255
_MAX_GAP: Final = 3
_WHITESPACE: Final = frozenset(" \t") | LB_SET


def _url_key(value: str) -> str:
    return re.sub(r"^(?:https?://|ftp://)?(?:www\.)?", "", value.casefold()).rstrip("/")


def _is_user_name(word: str) -> bool:
    """`annak`, `kovacs-anna-12`, `/in/anna`, but not `Actions`, `CI/CD` or `haladó`."""
    if not word.isascii():
        return False
    return word.islower() or re.search(r"[\d_]|\w[.-]\w", word) is not None


def _url_spans(view: str) -> Iterator[Span]:
    for rule, priority in _URL_RULES:
        for found in rule.finditer(view):
            end = found.end()
            while end > found.start() and view[end - 1] in _URL_TRAIL:
                end -= 1
            if end - found.start() >= 4:
                key = _url_key(view[found.start() : end])
                yield Span(found.start(), end, "URL", key, priority)
    for rule in (_HANDLE_AT_LINE_START, _HANDLE_AFTER_LABEL, _HANDLE_USERNAME):
        for found in rule.finditer(view):
            start, end = found.span("h")
            end = start + len(view[start:end].rstrip("."))
            yield Span(start, end, "URL", view[start:end].casefold(), 7)
    for found in _WEBSITE.finditer(view):
        start, end = found.span("h")
        end = start + len(view[start:end].rstrip(_URL_TRAIL))
        yield Span(start, end, "URL", _url_key(view[start:end]), 7)
    for found in _PROFILE_FIELD.finditer(view):
        start, end = found.span("h")
        end = start + len(view[start:end].rstrip("."))
        if _is_user_name(view[start:end]):
            yield Span(start, end, "URL", view[start:end].casefold(), 7)


def _is_local_char(char: str) -> bool:
    return char.isalnum() or char in "._+%'-"


def _is_domain_char(char: str) -> bool:
    return char.isalnum() or char in "-."


#: `anna@example.hu-ra`: the Hungarian ending after the address
_CASE_ENDING: Final = re.compile(r"(?<=\w)-[^\W\d_]{1,6}\Z")


def _valid_domain(domain: str) -> bool:
    labels = domain.split(".")
    return (
        len(labels) >= 2
        and all(label and not label.startswith("-") and not label.endswith("-") for label in labels)
        and labels[-1].isalpha()
        and len(labels[-1]) >= 2
    )


def _email_around(view: str, at: int) -> Span | None:
    """The address around the `@` at `at`; whitespace right next to the `@` is allowed (PDF)."""
    left = at
    while left > 0 and at - left < _MAX_GAP and view[left - 1] in _WHITESPACE:
        left -= 1
    start = left
    while start > 0 and left - start < _MAX_LOCAL and _is_local_char(view[start - 1]):
        start -= 1
    while start < left and view[start] in ".-'+%":
        start += 1
    right = at + 1
    while right < len(view) and right - at <= _MAX_GAP and view[right] in _WHITESPACE:
        right += 1
    end = right
    while end < len(view) and end - right < _MAX_DOMAIN and _is_domain_char(view[end]):
        end += 1
    domain = _CASE_ENDING.sub("", view[right:end].rstrip(".-"))
    if start == left or not _valid_domain(domain):
        return None
    end = right + len(domain)
    address = "".join(view[start:end].split()).casefold()
    return Span(start, end, "EMAIL", address, 8)


#: `anna [at] example.hu`, `anna(kukac)example(pont)hu`, `anna kukac example pont hu`
_WRITTEN_AT: Final = re.compile(
    r"[ \t]{0,2}(?:[\[({][ \t]?(?:at|kukac|@)[ \t]?[\])}]|[ \t]kukac[ \t])[ \t]{0,2}"
    r"(?P<d>[\w-]{1,63}(?:(?:\.|[ \t]{0,2}[\[({][ \t]?(?:dot|pont|\.)[ \t]?[\])}][ \t]{0,2}"
    r"|[ \t]pont[ \t])[\w-]{1,63}){1,4})",
    re.IGNORECASE,
)


def _written_email_spans(view: str) -> Iterator[Span]:
    """Addresses written for people, so that a robot does not find them."""
    for found in _WRITTEN_AT.finditer(view):
        start = found.start()
        while start > 0 and found.start() - start < _MAX_LOCAL and _is_local_char(view[start - 1]):
            start -= 1
        if start < found.start():
            domain = re.sub(r"[^\w-]*(?:(?:dot|pont)(?!\w)[^\w-]*|\.)", ".", found["d"])
            address = f"{view[start : found.start()]}@{domain}".casefold()
            yield Span(start, found.end(), "EMAIL", address, 8)


def _email_spans(view: str) -> Iterator[Span]:
    at = view.find("@")
    while at != -1:
        span = _email_around(view, at)
        if span is not None:
            yield span
        at = view.find("@", at + 1)


# --- numbers with a label: TAJ, tax number, identity card ---------------------------------------

#: between a label and its number: a few characters, at most one line break (a narrow PDF column)
_TO_NUMBER: Final = rf"[^\d{LB}]{{0,30}}(?:[{LB}]{{1,2}}[^\d{LB}]{{0,10}})?"
_TAJ_NUMBER: Final = r"(?P<v>(?<!\d)\d{3}[ \-]?\d{3}[ \-]?\d{3}(?!\d))"
_LABELLED_NUMBERS: Final = (
    (
        "TAJ",
        re.compile(
            rf"(?<!\w)(?:taj(?:szám\w{{0,4}})?|társadalombiztosítási)(?!\w){_TO_NUMBER}{_TAJ_NUMBER}",
            re.IGNORECASE,
        ),
    ),
    ("TAJ", re.compile(rf"{_TAJ_NUMBER}[ \t]*[(,–-]?[ \t]*taj(?!\w)", re.IGNORECASE)),
    (
        "ADÓ",
        re.compile(
            rf"(?<!\w)adó(?:azonosító|azon|jel|szám|kártya)\w{{0,8}}{_TO_NUMBER}"
            r"(?P<v>(?<!\d)8(?:[ \-]?\d){9}(?!\d))",
            re.IGNORECASE,
        ),
    ),
    # The tax number of a company or a sole trader has a shape nothing else has.
    ("ADÓ", re.compile(r"(?P<v>(?<![\w-])\d{8}-\d-\d{2}(?![\w-]))")),
    (
        "SZIG",
        re.compile(
            r"(?<!\w)(?:személyi|szig|személyazonosító|igazolvány)(?!\w)"
            rf"{_TO_NUMBER}(?P<v>(?<!\d)\d{{6}}[ \t]?[A-Za-z]{{2}}(?!\w)"
            r"|(?<!\w)[A-Za-z]{2}[ \t-]?\d{6}(?!\w))",
            re.IGNORECASE,
        ),
    ),
)
_ID_CARD_BARE: Final = re.compile(r"(?<![\w-])\d{6}[A-Z]{2}(?!\w)")
_PASSPORT: Final = re.compile(
    r"(?<!\w)(?:útlevél|passport|jogosítvány|vezetői[ \t]+engedély)"
    r"(?:[ \t]*-?(?:szám|száma|number|no\.?))?[ \t]*[:=-]?[ \t]*"
    r"(?P<v>[A-Z]{0,2}\d{6,9})(?!\w)",
    re.IGNORECASE,
)


def _number_spans(view: str) -> Iterator[Span]:
    kinds: dict[str, PiiKind] = {"TAJ": "TAJ", "ADÓ": "ADÓ", "SZIG": "SZIG"}
    for name, rule in _LABELLED_NUMBERS:
        for found in rule.finditer(view):
            start, end = found.span("v")
            yield Span(start, end, kinds[name], re.sub(r"\W", "", found["v"]).casefold(), 7)
    for found in _PASSPORT.finditer(view):
        start, end = found.span("v")
        yield Span(start, end, "SZIG", found["v"].casefold(), 7)
    for found in _ID_CARD_BARE.finditer(view):
        yield Span(found.start(), found.end(), "SZIG", found[0].casefold(), 7)


# --- addresses ----------------------------------------------------------------------------------

_GAP: Final = rf"(?:[ \t,;]|[{LB}]){{1,4}}"
_ADDRESS_WORD: Final = r"[^\W\d_][^\W_]*(?:-[^\W\d_][^\W_]*)*\.?"
#: words that mean a street even after a lower-case name, and the ones that need a capital there
_SURE_STREET: Final = (
    r"utca|u\.|utcája|körút|krt\.|sétány|sugárút|fasor|rakpart|dűlő|lakótelep|tér|köz"
)
_LOOSE_STREET: Final = (
    r"út|útja|sor|pf\.|postafiók|park|liget|telep|udvar|lépcső|negyed|puszta|tanya"
)
_STREET_TYPE: Final = rf"(?:{_SURE_STREET}|{_LOOSE_STREET})"
_HOUSE_NUMBER: Final = r"\d{1,4}(?:[-/][^\W_]{1,4})?[A-Za-z]?\.?"
_FLOOR: Final = (
    r"(?:,?[ \t]+(?:(?:\d{1,3}|[IVX]{1,5})\.?[ \t]*(?:em(?:elet)?\.?|/[ \t]*\d{1,3}\.?)"
    r"|fszt\.?|fsz\.?|földszint)(?:,?[ \t]+\d{1,3}\.?(?:[ \t]*ajtó)?)?)?"
)
_ADDRESS: Final = re.compile(
    rf"(?<![\d.,/])\d{{4}}(?!\d)(?:{_GAP}{_ADDRESS_WORD}){{0,6}}?"
    rf"{_GAP}{_STREET_TYPE}[ \t]*{_HOUSE_NUMBER}{_FLOOR}",
    re.IGNORECASE,
)
_CAPITALS: Final = "A-ZÁÉÍÓÖŐÚÜŰ"
_CAPITAL_WORD: Final = rf"[{_CAPITALS}][^\W\d_]{{0,30}}(?:-[^\W\d_]{{1,30}}){{0,2}}"
_STREET_NUMBER: Final = rf"(?!(?:19|20)\d\d(?!\d)){_HOUSE_NUMBER}{_FLOOR}"
#: the postcode and the town may also follow the street
_TOWN_AFTER: Final = (
    rf"(?:[ \t]*,?[ \t]*(?:[{LB}]{{1,2}}[ \t]*)?(?<!\d)\d{{4}}[ \t]+{_CAPITAL_WORD})?"
)
_STREETS: Final = (
    re.compile(
        rf"(?<![\w-]){_CAPITAL_WORD}\.?(?:[ \t]+(?:{_CAPITAL_WORD}|\d{{1,2}})\.?){{0,3}}"
        rf"[ \t]+(?i:{_STREET_TYPE})[ \t]*{_STREET_NUMBER}{_TOWN_AFTER}"
    ),
    re.compile(
        rf"(?<![\w-])[^\W\d_]{{2,30}}(?:-[^\W\d_]{{1,30}}){{0,2}}"
        rf"[ \t]+(?i:{_SURE_STREET})[ \t]*{_STREET_NUMBER}{_TOWN_AFTER}"
    ),
)
_ADDRESS_FIELD: Final = re.compile(
    r"(?<!\w)(?:lakcím|lakóhely|lakhely|tartózkodási[ \t]+hely|(?:értesítési|levelezési)[ \t]+cím|"
    rf"address)\w{{0,4}}[*_]*[ \t]*[:\uff1a][*_]*[ \t]*(?P<v>[^{LB}·|•]+)",
    re.IGNORECASE,
)
_BIRTHPLACE: Final = re.compile(
    r"(?<!\w)(?:született|születési|szül\.?|place[ \t]+of[ \t]+birth|birthplace)"
    r"(?:[ \t,./]*(?:hely\w{0,3}|idő\w{0,3}|dátum\w{0,2}|éve?(?!\w)|és(?!\w))){0,4}"
    rf"[*_]*[ \t]*[:\uff1a][*_]*[ \t]*(?P<v>[^\W\d_][^\d,;|·•(){LB}]{{0,60}})",
    re.IGNORECASE,
)
_NEXT_LABEL: Final = re.compile(r"[ \t,;]{1,5}[^\W\d_]{2,20}[ \t]?:")


def _is_year(number: str) -> bool:
    return number.startswith(("19", "20"))


def _address_spans(view: str) -> Iterator[Span]:
    exact: list[tuple[int, int]] = []
    for found in _ADDRESS.finditer(view):
        first_letter = re.search(r"[^\W\d_]", found[0])
        if _is_year(found[0][:4]) and first_letter is not None and first_letter[0].islower():
            continue  # "2019 óta a Fő utca 3": the street rule below takes the rest
        exact.append(found.span())
    exact += [found.span() for rule in _STREETS for found in rule.finditer(view)]
    exact.sort()
    for start, end in exact:
        yield Span(start, end, "CÍM", _alnum_key(view[start:end]), 6)
    for found in _ADDRESS_FIELD.finditer(view):
        start, end = found.span("v")
        following = _NEXT_LABEL.search(view, start, end)
        if following is not None:
            end = following.start()
        # The town in front of a known street belongs to the same address.
        inside = bisect_left(exact, (start, 0))
        known = inside < len(exact) and exact[inside][0] < end
        end = exact[inside][1] if known else start + len(view[start:end].rstrip())
        if end > start:
            yield Span(start, end, "CÍM", _alnum_key(view[start:end]), 6 if known else 4)
    for found in _BIRTHPLACE.finditer(view):
        start, end = found.span("v")
        end = start + len(re.sub(r"[\W_]+\Z", "", view[start:end]))
        yield Span(start, end, "CÍM", _alnum_key(view[start:end]), 4)


def _alnum_key(value: str) -> str:
    return re.sub(r"\W", "", fold(value))


# --- phone numbers ------------------------------------------------------------------------------

_PHONE_START: Final = re.compile(
    r"(?<![\w+/.\-])(?:(?P<plus>\+)|(?P<zero>00)(?=[1-9])|(?P<hu>06)(?=[\d \t.\-–/()]))"
)
_PHONE_SEPARATORS: Final = frozenset(" \t.-–/()")
_DIGITS: Final = frozenset("0123456789")
_MAX_SEPARATORS: Final = 2


@dataclass(frozen=True, slots=True)
class _PhoneLimits:
    """How many digits may follow the prefix (counted from where the scan starts)."""

    minimum: int
    maximum: int


def _phone_limits(view: str, start: int, local: bool) -> _PhoneLimits:
    if local or view.startswith("36", start):
        return _PhoneLimits(7, 9) if local else _PhoneLimits(9, 11)
    return _PhoneLimits(8, 15)


def _scan_digit_groups(view: str, start: int, limit: int) -> tuple[int, str]:
    """The end and the digits of the digit groups from `start`, at most `limit` digits."""
    digits: list[str] = []
    end = -1
    index = start
    separators = 0
    total = 0
    while index < len(view):
        char = view[index]
        if char in _DIGITS:
            run_end = index
            while run_end < len(view) and view[run_end] in _DIGITS:
                run_end += 1
            if total + run_end - index > limit:
                break
            digits.append(view[index:run_end])
            total += run_end - index
            end = index = run_end
            separators = 0
        elif char in _PHONE_SEPARATORS and separators < _MAX_SEPARATORS:
            separators += 1
            index += 1
        else:
            break
    return end, "".join(digits)


_PHONE_LABEL: Final = re.compile(
    r"(?<!\w)(?:telefonszám\w{0,3}|mobilszám\w{0,3}|tel(?:efon)?|mobile?|phone|fax|mob)(?!\w)"
    rf"\.?[ \t]*(?:\([^(){LB}]{{1,12}}\)|[^\W\d_]{{2,12}}(?=[ \t]*:))?"
    rf"[ \t]*(?:[:=–-][ \t]*(?:[{LB}]{{1,2}}[ \t]*)?)?"
    r"[+(]?(?!(?:19|20)\d\d(?!\d))\d",
    re.IGNORECASE,
)
#: the shape of a Hungarian mobile number: no amount of money has a last group of four digits,
#: and a number in one piece must not end like a round sum
_MOBILE: Final = re.compile(
    r"(?<![\w+/.,\-–])\(?(?:20|30|31|50|70)\)?(?:[ \t]{1,2}|[ \t]?[/.\-–][ \t]?)"
    r"\d{3}[ \t\-–.]?(?:\d{4}|\d{2}[ \t\-–.]?\d{2})(?!\d)"
    r"|(?<![\w+/.,\-–])(?:20|30|31|50|70)(?!\d{3}0000)\d{7}(?!\d)"
)
_LABELLED_LIMITS: Final = _PhoneLimits(8, 11)


def _phone_key(digits: str) -> str:
    """One key for the forms of one Hungarian number: `06 30…`, `+36 30…` and `30…`."""
    if digits.startswith("06"):
        return "36" + digits[2:]
    return digits if len(digits) > 9 else "36" + digits


def _unprefixed_phone_spans(view: str) -> Iterator[Span]:
    """Without a prefix: after a phone label, or in the shape of a mobile number."""
    for found in _PHONE_LABEL.finditer(view):
        start = found.end() - 1
        end, digits = _scan_digit_groups(view, start, _LABELLED_LIMITS.maximum)
        if end >= 0 and len(digits) >= _LABELLED_LIMITS.minimum:
            yield Span(start, end, "TEL", _phone_key(digits), 5)
    for found in _MOBILE.finditer(view):
        yield Span(found.start(), found.end(), "TEL", _phone_key(re.sub(r"\D", "", found[0])), 5)


def _phone_spans(view: str) -> Iterator[Span]:
    for found in _PHONE_START.finditer(view):
        local = found["hu"] is not None
        limits = _phone_limits(view, found.end(), local)
        end, digits = _scan_digit_groups(view, found.end(), limits.maximum)
        if end < 0 or len(digits) < limits.minimum:
            continue
        number = ("36" + digits) if local else digits
        yield Span(found.start(), end, "TEL", number, 6)


# --- dates and ages -----------------------------------------------------------------------------

_MONTHS: Final = {
    "januar": 1,
    "january": 1,
    "februar": 2,
    "february": 2,
    "marcius": 3,
    "march": 3,
    "aprilis": 4,
    "april": 4,
    "majus": 5,
    "may": 5,
    "junius": 6,
    "june": 6,
    "julius": 7,
    "july": 7,
    "augusztus": 8,
    "august": 8,
    "szeptember": 9,
    "september": 9,
    "oktober": 10,
    "october": 10,
    "november": 11,
    "december": 12,
}
_YEAR: Final = r"(?:19|20)\d{2}"
_NUMERIC_MONTH: Final = r"(?:0?[1-9]|1[0-2])"
_NUMERIC_DAY: Final = r"(?:0?[1-9]|[12]\d|3[01])"
_MONTH_WORD: Final = r"[^\W\d_]{1,10}"
_ROMAN_MONTHS: Final = (
    *("I", "II", "III", "IV", "V", "VI"),
    *("VII", "VIII", "IX", "X", "XI", "XII"),
)
_NOT_IN_NUMBER: Final = r"(?<![\d.\-/])"
_NUMERIC_DATES: Final = (
    re.compile(
        rf"{_NOT_IN_NUMBER}(?P<y>{_YEAR})[.\-/][ \t]?(?P<m>{_NUMERIC_MONTH})[.\-/][ \t]?"
        rf"(?P<d>{_NUMERIC_DAY})(?!\d)\.?"
    ),
    re.compile(
        rf"{_NOT_IN_NUMBER}(?P<d>{_NUMERIC_DAY})[.\-/][ \t]?(?P<m>{_NUMERIC_MONTH})[.\-/][ \t]?"
        rf"(?P<y>{_YEAR})(?!\d)\.?"
    ),
)
_NAMED_DATES: Final = (
    re.compile(
        rf"{_NOT_IN_NUMBER}(?P<y>{_YEAR})\.?[ \t]*(?P<m>{_MONTH_WORD})\.?[ \t]*"
        rf"(?P<d>{_NUMERIC_DAY})(?!\d)\.?"
    ),
    re.compile(
        rf"{_NOT_IN_NUMBER}(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\.?[ \t]+(?P<m>{_MONTH_WORD})\.?,?"
        rf"[ \t]+(?P<y>{_YEAR})(?!\d)"
    ),
    re.compile(
        rf"(?<!\w)(?P<m>{_MONTH_WORD})\.?[ \t]+(?P<d>{_NUMERIC_DAY})(?:st|nd|rd|th)?,?"
        rf"[ \t]+(?P<y>{_YEAR})(?!\d)"
    ),
)
_BIRTH_LABEL: Final = re.compile(
    r"(?<!\w)(?:szület\w{2,9}|szül(?!\w)\.?|date[ \t]+of[ \t]+birth|born)"
    rf"[^\d{LB}]{{0,40}}(?P<y>{_YEAR})(?!\d)(?:\.?[ \t]*(?P<m>{_MONTH_WORD})\.?)?",
    re.IGNORECASE,
)
#: "Született 88. április 17.": two digits are a year only after the label
_SHORT_BIRTH_DATE: Final = re.compile(
    rf"(?<!\w)(?:szület\w{{2,9}}|szül(?!\w)\.?)[^\d{LB}]{{0,40}}"
    rf"(?P<v>\d{{2}}\.[ \t]?(?:{_NUMERIC_MONTH}\.|{_MONTH_WORD})[ \t]?{_NUMERIC_DAY}(?!\d)\.?)",
    re.IGNORECASE,
)
#: the year in front: "1990-ben születtem", "1990-es születésű"
_BIRTH_YEAR_FIRST: Final = re.compile(
    rf"{_NOT_IN_NUMBER}(?P<y>{_YEAR})(?:-?(?:ben|ban|es|as|os|ös))?[ \t]"
    rf"[^\d{LB}]{{0,25}}?szület(?:t|és)",
    re.IGNORECASE,
)
_NUMBER_WORD: Final = (
    r"(?:húsz|(?:tizen|huszon|harminc|negyven|ötven|hatvan)"
    r"(?:egy|kettő|két|három|négy|öt|hat|hét|nyolc|kilenc)?)"
)
_AGE_WORD: Final = re.compile(
    rf"(?<![\w.,/-])(?P<n>\d{{1,2}}|{_NUMBER_WORD})[ \t-]*éves(?P<adverb>en)?(?!\w)", re.IGNORECASE
)
_AGE_LABEL: Final = re.compile(
    rf"(?<!\w)(?:életkor\w{{0,3}}[^\d{LB}]{{0,15}}|(?:kor(?:om|a|/nem)?|age)[ \t]*[:=][ \t]*)"
    r"(?P<n>\d{1,3})(?!\d)",
    re.IGNORECASE,
)
_AGE_ENGLISH: Final = re.compile(
    r"(?<![\w.,/-])(?P<n>\d{1,2})[ -]+years?[ -]+old(?!\w)|(?<!\w)aged[ \t]+(?P<m>\d{1,2})(?!\d)",
    re.IGNORECASE,
)
#: "10 éves ... tapasztalat" is experience. Only the noun says so: "45 éves tapasztalt szakács",
#: "35 éves projektvezető" and "40 éves munkanélküli" are people.
_EXPERIENCE: Final = re.compile(
    r"(?:(?:munka|szak)?tapasztalat|(?:szak)?gyakorlat|munkaviszon|jogviszon|munkakapcsolat"
    r"|kapcsolat|(?:szak|tovabb)?kepzes|szerzodes|idoszak|palyafutas|garancia|jotallas|kurzus"
    r"|tanfolyam|szolgalat|karrier|futamido|hagyomany)\w*"
    r"|(?:projekt|terv|program|ceg|vallalat|munka|mult|iskola)"
    r"(?:ja|je|jat|jet|unk|em|om|et|ot|at|tal|tel|gal|gel|mal|ra|re|ban|ben|val|vel|u|i|t)?"
)
_WORD_AFTER: Final = re.compile(r"[ \t]+(?P<w>[^\W\d_](?:[^\W\d_]|-){0,40})")
_MAX_ADJECTIVES: Final = 3
#: no applicant is younger: "2 éves képzés", "10 éves múlt"
_MIN_AGE: Final = 14
_ADJECTIVES: Final = frozenset(
    {"relevans", "folyamatos", "hatarozott", "onallo", "aktiv", "igazolt", "hasonlo", "nappali"}
)
_PERSON_WORDS: Final = frozenset({"ferfi", "noi"})


def is_experience(view: str, position: int) -> bool:
    """Whether an experience noun follows, with only adjectives (`-i`, `-ú`, `-ű`) before it."""
    for _ in range(_MAX_ADJECTIVES + 1):
        found = _WORD_AFTER.match(view, position)
        if found is None:
            return False
        word = fold(found["w"])
        if _EXPERIENCE.fullmatch(word):
            return True
        if word in _PERSON_WORDS or not (word.endswith(("i", "u")) or word in _ADJECTIVES):
            return False
        position = found.end()
    return False


def _month_number(word: str) -> int | None:
    if word in _ROMAN_MONTHS:
        return _ROMAN_MONTHS.index(word) + 1
    folded = fold(word.rstrip("."))
    if len(folded) < 3:
        return None
    for name, number in _MONTHS.items():
        if name.startswith(folded):
            return number
    return None


def _date_key(found: re.Match[str]) -> str | None:
    month = found["m"]
    number = int(month) if month.isdigit() else _month_number(month)
    if number is None:
        return None
    return f"{found['y']}-{number}-{int(found['d'])}"


def _date_spans(view: str) -> Iterator[Span]:
    for rule in (*_NUMERIC_DATES, *_NAMED_DATES):
        for found in rule.finditer(view):
            key = _date_key(found)
            if key is not None:
                yield Span(found.start(), found.end(), "SZÜLDÁT", key, 5)
    for found in _BIRTH_LABEL.finditer(view):
        month = found["m"]
        with_month = month is not None and _month_number(month) is not None
        end = found.end() if with_month else found.end("y")
        yield Span(found.start("y"), end, "SZÜLDÁT", _alnum_key(view[found.start("y") : end]), 5)
    for found in _SHORT_BIRTH_DATE.finditer(view):
        yield Span(*found.span("v"), "SZÜLDÁT", _alnum_key(found["v"]), 5)
    for found in _BIRTH_YEAR_FIRST.finditer(view):
        yield Span(*found.span("y"), "SZÜLDÁT", found["y"], 5)


def _age_spans(view: str) -> Iterator[Span]:
    for found in _AGE_WORD.finditer(view):
        if found["n"].isdigit() and int(found["n"]) < _MIN_AGE:
            continue
        if found["adverb"] is not None or not is_experience(view, found.end()):
            yield Span(*found.span("n"), "ÉLETKOR", found["n"].casefold(), 3)
    for found in _AGE_LABEL.finditer(view):
        yield Span(*found.span("n"), "ÉLETKOR", found["n"], 3)
    for found in _AGE_ENGLISH.finditer(view):
        group = "n" if found["n"] is not None else "m"
        yield Span(*found.span(group), "ÉLETKOR", found[group], 3)


def pattern_spans(view: str) -> Iterator[Span]:
    """Every candidate value except names; overlaps are resolved by the caller."""
    yield from _url_spans(view)
    yield from _email_spans(view)
    yield from _written_email_spans(view)
    yield from _number_spans(view)
    yield from _address_spans(view)
    yield from _phone_spans(view)
    yield from _unprefixed_phone_spans(view)
    yield from _date_spans(view)
    yield from _age_spans(view)
