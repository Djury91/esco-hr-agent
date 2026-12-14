"""A masked CV as numbered lines, and the prompt text made of them (T-15, DESIGN 14.2).

The code numbers the lines; the model only cites a number. So a line must never pass as a number
itself: one that starts with `7|` is listed as an injection line and left out of the prompt.
"""

import hashlib
import re
import unicodedata
from collections.abc import Iterable
from typing import Final

from esco_hr_agent.domain import MaskedCv
from esco_hr_agent.guards.injection import injection_flags
from esco_hr_agent.guards.pii_text import build_view

#: normalised section titles of a CV (lowercase, no punctuation or accents)
_HEADER_NAMES: Final = frozenset(
    {
        "tapasztalat",
        "munkatapasztalat",
        "szakmai tapasztalat",
        "tanulmanyok",
        "iskolai vegzettseg",
        "vegzettseg",
        "kepzettseg",
        "nyelvek",
        "nyelvtudas",
        "keszsegek",
        "kompetenciak",
        "szakmai keszsegek",
        "egyeb",
        "egyeb informaciok",
        "tovabbi informaciok",
        "kurzusok",
        "tanfolyamok",
        "tanusitvanyok",
        "bemutatkozas",
        "elerhetosegek",
        "kapcsolat",
        "ajanlok",
        "erdeklodesi kor",
        "hobbi",
        "projektek",
        "experience",
        "work experience",
        "education",
        "skills",
        "languages",
        "other",
        "summary",
        "contact",
        "references",
    }
)
_FAKE_NUMBER: Final = re.compile(r"\s*\d+\|")
_PUNCTUATION: Final = re.compile(r"[^\w\s]|_")


def _plain(line: str) -> str:
    """Lowercase, no accents, no punctuation, single spaces."""
    decomposed = unicodedata.normalize("NFKD", line.casefold())
    bare = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(_PUNCTUATION.sub(" ", bare).split())


def is_header(line: str) -> bool:
    """A `#` line, or a line that is nothing but a section title ("Nyelvek:")."""
    stripped = line.strip()
    return stripped.startswith("#") or _plain(stripped) in _HEADER_NAMES


def _is_marked(line: str) -> bool:
    return bool(injection_flags(line)) or _FAKE_NUMBER.match(build_view(line).text) is not None


def split_lines(text: str) -> dict[int, str]:
    """The non-blank lines of `text` (every `splitlines` break counts), numbered from 1."""
    kept = (line for line in text.splitlines() if line.strip())
    return dict(enumerate(kept, 1))


def build_masked_cv(cv_id: str, text: str, pii_counts: dict[str, int]) -> MaskedCv:
    """The `MaskedCv` of an already masked text."""
    lines = split_lines(text)
    joined = "\n".join(lines[number] for number in sorted(lines))
    return MaskedCv(
        cv_id=cv_id,
        lines=lines,
        sha256=hashlib.sha256(joined.encode("utf-8")).hexdigest(),
        injection_lines=tuple(n for n, line in lines.items() if _is_marked(line)),
        header_lines=tuple(n for n, line in lines.items() if is_header(line)),
        pii_counts=pii_counts,
        char_count=len(joined),
    )


def numbered_lines(cv: MaskedCv, numbers: Iterable[int]) -> str:
    """`N| text` for the given line numbers, in the given order; numbers are the CV's own."""
    return "\n".join(f"{n}| {cv.lines[n]}" for n in numbers)


def numbered_prompt_text(cv: MaskedCv) -> str:
    """`N| text` for every line that is not an injection line; numbers are the CV's own."""
    skipped = set(cv.injection_lines)
    return numbered_lines(cv, (n for n in sorted(cv.lines) if n not in skipped))
