"""What a candidate stands at, the numbers of the answer and the comparison table (DESIGN 11.3).

The UI computes no coverage and no order: both come from the API, which leaves them out while a
required row waits for a decision or a CV was not read to the end. This module only decides what
the page *says* about a candidate (`standing`) and shows the API's comparison when every candidate
has a number. A number is shown only for a candidate that stands at `ready`, so a half-answer of a
broken server cannot put a percentage next to a row that still waits.

The one piece of arithmetic is `percent`: the share as a whole number, rounded half up from the
two counts the page shows, the way `graph/messages.py` writes it into the answer. A test holds the
two to the same result.
"""

from typing import Any, Literal

import streamlit as st

from esco_hr_agent.ui import texts
from esco_hr_agent.ui.payload import dict_of, dicts_of, int_of, list_of, text_of
from esco_hr_agent.ui.state import TableState

Standing = Literal["blocked", "waiting", "unread", "no_skill", "ready"]
#: the statuses of an assessment that has rows to count from
_READ = frozenset({"ok", "partial"})


def required_rows(candidate: dict[str, Any]) -> list[dict[str, Any]]:
    return [row for row in dicts_of(candidate.get("rows")) if row.get("required") is True]


def waiting_rows(candidate: dict[str, Any]) -> int:
    """The required rows the API still has as `pending`."""
    return sum(1 for row in required_rows(candidate) if row.get("state") == "pending")


def has_number(candidate: dict[str, Any]) -> bool:
    coverage = dict_of(candidate.get("gap")).get("essential_coverage")
    return isinstance(coverage, float | int) and not isinstance(coverage, bool)


def standing(candidate: dict[str, Any]) -> Standing:
    """Why a candidate has, or has not, a number. The order of the checks is the point: a waiting
    row is named first, and a number is believed only when nothing waits."""
    if text_of(candidate.get("status")) not in _READ:
        return "blocked"
    if waiting_rows(candidate):
        return "waiting"
    if has_number(candidate):
        return "ready"
    if text_of(candidate.get("status")) == "partial" or list_of(candidate.get("unread_lines")):
        return "unread"
    return "no_skill"


def coverage_counts(candidate: dict[str, Any]) -> tuple[int, int]:
    """The confirmed and all required skills, from the lists of the API's gap."""
    gap = dict_of(candidate.get("gap"))
    matched = len(list_of(gap.get("essential_matched")))
    total = matched + len(list_of(gap.get("essential_pending")))
    return matched, total + len(list_of(gap.get("essential_not_found")))


def optional_counts(candidate: dict[str, Any]) -> tuple[int, int]:
    gap = dict_of(candidate.get("gap"))
    matched = len(list_of(gap.get("optional_matched")))
    total = matched + len(list_of(gap.get("optional_pending")))
    return matched, total + len(list_of(gap.get("optional_not_found")))


def percent(matched: int, total: int) -> int:
    """The whole percent, half up, from the two counts and nothing else."""
    return (200 * matched + total) // (2 * total) if total else 0


def coverage_text(candidate: dict[str, Any]) -> str:
    matched, total = coverage_counts(candidate)
    return texts.coverage(matched, total, percent(matched, total))


def coverage_cell(candidate: dict[str, Any]) -> str:
    matched, total = coverage_counts(candidate)
    return f"{matched} / {total} ({percent(matched, total)}%)"


def blockers(candidates: list[dict[str, Any]]) -> list[str]:
    """One sentence for every candidate that keeps the comparison back, in upload order."""
    reasons = []
    for candidate in candidates:
        alias = text_of(candidate.get("alias"))
        kind = standing(candidate)
        if kind == "waiting":
            reasons.append(texts.waiting_block(alias, waiting_rows(candidate)))
        elif kind == "unread":
            reasons.append(texts.unread_block(alias))
        elif kind == "no_skill":
            reasons.append(texts.no_skill_block(alias))
        elif kind == "blocked":
            reasons.append(texts.blocked_block(alias))
    return reasons


def comparison_rows(table: TableState) -> list[dict[str, str]]:
    """The API's comparison as table rows, in the order and with the ranks it gave."""
    by_id = {text_of(candidate.get("cv_id")): candidate for candidate in table.candidates}
    rows = []
    for entry in table.comparison or []:
        candidate = by_id.get(text_of(entry.get("cv_id")), {})
        optional, optional_total = optional_counts(candidate)
        rank = f"{int_of(entry.get('rank'))}."
        values = (
            f"{rank} ({texts.TIE})" if entry.get("tied") is True else rank,
            text_of(entry.get("alias")),
            coverage_cell(candidate) if candidate else "",
            f"{optional} / {optional_total}",
        )
        rows.append(dict(zip(texts.COMPARISON_COLUMNS, values, strict=True)))
    return rows


def render(table: TableState) -> None:
    """The table, or the reason that there is none; nothing for a single candidate."""
    if len(table.candidates) < 2:
        return
    st.subheader(texts.COMPARISON_HEADER)
    reasons = blockers(table.candidates)
    for reason in reasons:
        st.text(reason)
    if reasons:
        return
    rows = comparison_rows(table)
    if not rows:
        st.text(texts.NO_COMPARISON)
        return
    st.dataframe(rows, hide_index=True, width="stretch")
    st.caption(texts.COMPARISON_NOTE)
