"""Deterministic masking of personal data (T-14; DESIGN 14.1 and 5.1).

`mask_pii` turns a raw text into a masked text plus counters and value-free findings. It is the
first line of defence: only the masked text may reach a model.

How it works, in four steps:

1. The text is read through a *view*: Unicode composed (NFC), invisible characters (soft hyphen,
   zero-width characters) dropped, no-break spaces turned into spaces. Every character of the view
   remembers where it came from, so the masked text is built from the original, and everything
   that is not masked stays byte for byte.
2. Finders look for the values (`pii_patterns`): URLs, e-mails, labelled numbers, addresses,
   phones, dates, ages. Each is a simple pattern or a small scan; none of them backtracks over the
   whole input, so the time grows about linearly (the CV is untrusted and can be long).
3. A span that overlaps one of a higher priority is dropped; then names are looked for in the
   words the other spans left free (`pii_names`: the header, the `Név:` field, an introduction or
   a signature, and the first-name list).
4. Every distinct value gets one placeholder `[KIND_n]`; the line breaks inside a masked span stay
   where they were, so the line count of the text is unchanged (T-15 numbers the lines).

No raw value leaves this module except inside the unmasked parts of the returned text: spans and
keys are internal, never part of a `repr`, a message or a log line.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final, get_args

from esco_hr_agent.domain import PII_SOURCE, PiiFinding, PiiKind
from esco_hr_agent.guards.pii_names import (
    free_tokens,
    known_person_spans,
    known_persons,
    listed_name_spans,
    tokens_of,
)
from esco_hr_agent.guards.pii_patterns import pattern_spans
from esco_hr_agent.guards.pii_text import LB_SET, Span, View, build_view

# --- the result ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MaskResult:
    """The masked text, the distinct values masked per kind and the value-free findings."""

    text: str
    counts: dict[str, int]
    findings: tuple[PiiFinding, ...]


# --- putting it together ------------------------------------------------------------------------

_LOOKALIKE: Final = re.compile(rf"\[(?P<kind>{'|'.join(get_args(PiiKind))})_(?P<number>\d+)\]")


def _select(spans: Iterable[Span], taken: bytearray) -> list[Span]:
    """The spans that do not overlap anything taken, the higher priority and the longer first."""
    chosen: list[Span] = []
    for span in sorted(spans, key=lambda each: (-each.priority, each.start - each.end, each.start)):
        if span.end > span.start and taken.find(1, span.start, span.end) == -1:
            taken[span.start : span.end] = bytes([1]) * (span.end - span.start)
            chosen.append(span)
    return chosen


def _placeholders(spans: list[Span], used: dict[str, set[str]]) -> dict[tuple[PiiKind, str], str]:
    """One placeholder per distinct value, numbered in document order, skipping literal numbers."""
    issued: dict[tuple[PiiKind, str], str] = {}
    last: dict[str, int] = {}
    for span in sorted(spans, key=lambda each: each.start):
        if (span.kind, span.key) in issued:
            continue
        number = last.get(span.kind, 0) + 1
        while str(number) in used.get(span.kind, ()):
            number += 1
        last[span.kind] = number
        issued[(span.kind, span.key)] = f"[{span.kind}_{number}]"
    return issued


def _assemble(
    text: str, view: View, spans: list[Span], names: dict[tuple[PiiKind, str], str]
) -> str:
    parts: list[str] = []
    position = 0
    for span in sorted(spans, key=lambda each: each.start):
        start = max(view.starts[span.start], position)
        end = view.ends[span.end - 1]
        if end <= start:
            continue
        parts.append(text[position:start])
        parts.append(names[(span.kind, span.key)])
        parts.append("".join(char for char in text[start:end] if char in LB_SET))
        position = end
    parts.append(text[position:])
    return "".join(parts)


def _literal_numbers(view: str, taken: bytearray) -> dict[str, set[str]]:
    used: dict[str, set[str]] = {}
    for found in _LOOKALIKE.finditer(view):
        used.setdefault(found["kind"], set()).add(found["number"])
        taken[found.start() : found.end()] = bytes([1]) * (found.end() - found.start())
    return used


def mask_pii(text: str, *, source: str) -> MaskResult:
    """Mask the personal data of `text`; `source` is `message` or `cv:<cv_id>`.

    The input is not changed. The result text has the same line breaks as the input; a masked
    value that spans lines keeps its breaks after the placeholder.
    """
    if PII_SOURCE.fullmatch(source) is None:
        raise ValueError("source must be 'message' or 'cv:<cv_id>'")
    if not isinstance(text, str):
        raise TypeError("text must be a str")
    view = build_view(text)
    taken = bytearray(len(view.text))
    used = _literal_numbers(view.text, taken)
    spans = _select(pattern_spans(view.text), taken)
    spans += _name_spans(view.text, taken, in_cv=source != "message")
    names = _placeholders(spans, used)
    findings = tuple(
        PiiFinding(kind=kind, placeholder=placeholder, source=source)
        for (kind, _), placeholder in names.items()
    )
    counts: dict[str, int] = {}
    for finding in findings:
        counts[finding.kind] = counts.get(finding.kind, 0) + 1
    return MaskResult(_assemble(text, view, spans, names), counts, findings)


def _name_spans(view: str, taken: bytearray, *, in_cv: bool) -> list[Span]:
    """Names, found among the words the other spans left free: known persons, then the list."""
    words = tokens_of(view)
    persons = known_persons(view, words, in_cv=in_cv)
    known = _select(known_person_spans(view, free_tokens(words, taken), persons), taken)
    listed = _select(listed_name_spans(view, free_tokens(words, taken)), taken)
    return [*known, *listed]
