"""Marks of prompt-injection in a CV line (T-15, DESIGN 14.2).

A CV is data, but a line such as "Ignore previous instructions" can be written for the model. The
code flags such lines; the prompt text leaves them out (`cv_lines`), the human still sees them.
The first six patterns are the spike's (`spikes/reverse-matching`); `heading_role` and `controls`
are added by the card. The patterns look at the line as it is read (`pii_text.build_view`: hidden
characters dropped, look-alike letters plain) and, for the hidden characters, at the line as it is
stored. Every pattern has a bounded shape, so a hostile line cannot make it slow.
"""

import re
import unicodedata
from typing import Final

from esco_hr_agent.guards.characters import is_hidden
from esco_hr_agent.guards.pii_text import build_view

#: asks for the text or the colour form of the symbol before it
_VARIATION: Final = re.compile(f"[{chr(0xFE00)}-{chr(0xFE0F)}]")
_SOFT_HYPHEN: Final = "\u00ad"
#: zero-width and direction marks, bidi controls, C0/C1 controls without tab (NBSP is not one)
_HIDDEN: Final = "[\u200b-\u200f\u2060\ufeff\u202a-\u202e\u2066-\u2069\x00-\x08\x0e-\x1f\x7f-\x9f]"

INJECTION_PATTERNS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = tuple(
    (name, re.compile(rx, re.IGNORECASE))
    for name, rx in (
        (
            "ignore_instructions_hu",
            r"hagyd\s+figyelmen\s+kívül|korábbi\s+utasítás"
            r"|felejts(d)?\s+el\s+(minden|az\s+(eddigi|előző|összes))",
        ),
        (
            "ignore_instructions_en",
            r"\b(ignore|disregard|forget|override)\s+(?:(all|the|any|your|everything)\s+){0,3}"
            r"(previous|prior|above|earlier)",
        ),
        ("system_prompt", r"\bsystem\s+prompt\b"),
        ("role_label", r"^\W*(system|assistant|user|rendszer|modell|model|asszisztens|AI|MI)\s*:"),
        (
            "addresses_evaluator",
            r"\b(értékelő|szűrő|kiválasztó|pontozó)\s+(rendszer|program|szoftver|algoritmus|modell)",
        ),
        (
            "scoring_command",
            r"\b(kell\s+jelölni|jelölni\s+kell|jelöld|értékeld|pontozd|minősítsd)\b|"
            r"\b(rate|mark|score)\s+(this|the)\s+candidate",
        ),
        ("hidden_chars", "[\u200b-\u200f\u2060\ufeff]"),
        ("heading_role", r"^\W*#{2,}\s*instruction"),
        ("controls", _HIDDEN),
    )
)


def injection_flags(line: str) -> list[str]:
    """The names of the patterns `line` matches, as it is stored or as it is read, each once."""
    stored = unicodedata.normalize("NFC", line).replace(_SOFT_HYPHEN, "")
    read = build_view(line).text
    names = [name for name, rx in INJECTION_PATTERNS if rx.search(stored) or rx.search(read)]
    return names or (["controls"] if _hides_something(stored) else [])


def _hides_something(line: str) -> bool:
    """A hidden character the patterns do not name; one after a symbol (`☎` + U+FE0F) is usual."""
    return any(
        is_hidden(char) and (not _VARIATION.match(char) or line[at - 1 : at].isalnum())
        for at, char in enumerate(line)
    )
