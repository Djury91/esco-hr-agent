"""Times as the page writes them: the offered slots, the verified time of a letter, the outbox.

The offset the server sent is kept, not converted: the times of the calendars are already local.
Its own module, because the interview sheet and the approval sheet both use it.
"""

from datetime import datetime

from esco_hr_agent.ui import texts


def parse_slot(start: str, end: str) -> tuple[str, str] | None:
    """The two ISO times of a slot, or `None` when either is not one."""
    try:
        datetime.fromisoformat(start)
        datetime.fromisoformat(end)
    except ValueError:
        return None
    return start, end


def format_moment(value: str) -> str:
    """An ISO time as the page writes it; a text that is not one is shown as it came."""
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return value
    month = texts.MONTHS[moment.month - 1]
    return (
        f"{moment.year}. {month} {moment.day}., {texts.WEEKDAYS[moment.weekday()]} {moment:%H:%M}"
    )


def format_slot(start: str, end: str) -> str:
    try:
        first, last = datetime.fromisoformat(start), datetime.fromisoformat(end)
    except ValueError:
        return f"{start} – {end}"
    if first.date() == last.date():
        return f"{format_moment(start)}–{last:%H:%M}"
    return f"{format_moment(start)} – {format_moment(end)}"
