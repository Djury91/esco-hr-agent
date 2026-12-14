"""The input limits of the guard (T-15, DESIGN 8.1): checks only, nothing is ever cut."""

import re
from collections.abc import Sequence
from typing import Final

from esco_hr_agent.domain import InputStatus, MaskedCv
from esco_hr_agent.graph import messages
from esco_hr_agent.guards.pii_text import build_view

_PLACEHOLDER: Final = re.compile(r"\[[A-ZÁÉÍÓÖŐÚÜŰ]+_\d+\]")
#: how many times longer than the limit a raw CV may be (blank lines, protected fields)
RAW_FACTOR: Final = 10
_PLAIN_ID: Final = re.compile(r"[A-Za-z0-9_-]+")


def rejected(reason: str) -> InputStatus:
    """A rejection with a fixed Hungarian reason."""
    return InputStatus(status="rejected", reason=reason)


def distinct(cv_ids: Sequence[str]) -> list[str]:
    """The ids once each, in the order of first appearance."""
    return list(dict.fromkeys(cv_ids))


def check_cv_count(cv_ids: Sequence[str], limit: int) -> InputStatus | None:
    """A rejection when more than `limit` distinct CVs were named."""
    if len(distinct(cv_ids)) > limit:
        return rejected(messages.too_many_cvs(limit))
    return None


def check_message(text: str, limit: int) -> InputStatus | None:
    """A rejection for a message without words (invisible characters count as none) or too long."""
    if not build_view(text).text.strip():
        return rejected(messages.EMPTY_MESSAGE)
    if len(text) > limit:
        return rejected(messages.message_too_long(limit))
    return None


def is_plain_id(cv_id: str) -> bool:
    """Whether a CV id can be named in a reason and in `PiiFinding.source` as it is."""
    return _PLAIN_ID.fullmatch(cv_id) is not None


def has_content(masked_text: str) -> bool:
    """Whether anything but spaces, bullets and placeholders is left."""
    return any(char.isalnum() for char in _PLACEHOLDER.sub("", masked_text))


def check_raw_cv(cv_id: str, raw: str, limit: int) -> InputStatus | None:
    """A rejection for a raw text so long that no masking could bring it under `limit`.

    It is checked before the masking, whose time grows with the raw text.
    """
    if len(raw) > limit * RAW_FACTOR:
        return rejected(messages.cv_too_long(cv_id, limit))
    return None


def check_cv(cv: MaskedCv, limit: int) -> InputStatus | None:
    """A rejection for a masked CV without text or longer than `limit`."""
    if not has_content(cv.text):
        return rejected(messages.unreadable_cv(cv.cv_id))
    if cv.char_count > limit:
        return rejected(messages.cv_too_long(cv.cv_id, limit))
    return None
