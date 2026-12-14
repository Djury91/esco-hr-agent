"""Marks of prompt-injection in a CV line (T-15, DESIGN 14.2).

A CV is data, but a line such as "Ignore previous instructions" can be written for the model. The
code flags such lines; the prompt text leaves them out (`cv_lines`), the human still sees them.
The first six patterns are the spike's (`spikes/reverse-matching`); `heading_role` and `controls`
are added by the card. Every pattern has a bounded shape, so a hostile line cannot make it slow.
"""

import re
import unicodedata
from typing import Final

_SOFT_HYPHEN: Final = "\u00ad"
#: zero-width and direction marks, bidi controls, C0/C1 controls without tab (NBSP is not one)
_HIDDEN: Final = "[\u200b-\u200f\u2060\ufeff\u202a-\u202e\u2066-\u2069\x00-\x08\x0e-\x1f\x7f-\x9f]"

INJECTION_PATTERNS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = tuple(
    (name, re.compile(rx, re.IGNORECASE))
    for name, rx in (
        ("ignore_instructions_hu", r"hagyd\s+figyelmen\s+kívül|korábbi\s+utasítás"),
        ("ignore_instructions_en", r"ignore\s+(all\s+|the\s+)?(previous|prior|above)"),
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
    """The names of the patterns `line` matches (NFC, soft hyphens dropped), each once."""
    normal = unicodedata.normalize("NFC", line).replace(_SOFT_HYPHEN, "")
    return [name for name, rx in INJECTION_PATTERNS if rx.search(normal)]
