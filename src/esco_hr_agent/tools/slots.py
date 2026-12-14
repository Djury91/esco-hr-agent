"""Common free time for an interview, computed by code (T-30, DESIGN 7).

A pure function over the interviewers' calendars: no system clock (the caller gives the window),
no model, no network. Working days are Monday to Friday, 08:00 to 17:00 in Europe/Budapest,
minus the Hungarian public holidays. The buffer is kept around the busy bands of every
interviewer, not at the edges of the working day.
"""

from collections.abc import Collection, Sequence
from datetime import date, datetime, time, timedelta
from typing import Literal, Self, get_args

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from esco_hr_agent.domain import Slot
from esco_hr_agent.tools.calendars import TIMEZONE, Calendar
from esco_hr_agent.tools.holidays_hu import holidays_hu

Weekday = Literal["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
Part = Literal["morning", "afternoon"]

DEFAULT_WINDOW_DAYS = 14
MAX_SLOTS = 3
_WEEKDAY_NAMES: tuple[str, ...] = get_args(Weekday)
_FIRST_WEEKEND_DAY = 5
_WORK_HOURS = (time(8), time(17))
_PARTS: dict[Part, tuple[time, time]] = {
    "morning": (time(8), time(12)),
    "afternoon": (time(12), time(17)),
}

_Interval = tuple[datetime, datetime]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class Window(_Frozen):
    """The time range to search: both ends are timezone-aware, `end` is exclusive."""

    start: datetime
    end: datetime

    @field_validator("start", "end")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        if value.utcoffset() is None:
            raise ValueError("a window datetime must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.end <= self.start:
            raise ValueError("the window end must be after its start")
        return self


class DayConstraint(_Frozen):
    """The candidate's wishes: which weekdays, which part of the day, which dates.

    An empty `weekdays` set means every weekday. Weekend days in it give no slot and no error.
    """

    weekdays: frozenset[Weekday] = frozenset()
    part: Part | None = None
    first: date | None = None
    last: date | None = None

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.first is not None and self.last is not None and self.last < self.first:
            raise ValueError("the last date must not be before the first date")
        return self

    def allows(self, day: date) -> bool:
        """Whether this date is one the candidate asked for."""
        if self.weekdays and _WEEKDAY_NAMES[day.weekday()] not in self.weekdays:
            return False
        return (self.first is None or self.first <= day) and (self.last is None or day <= self.last)


def default_window(now: datetime) -> Window:
    """From the next calendar day at 00:00 (Europe/Budapest) for `DEFAULT_WINDOW_DAYS` days."""
    if now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    first = now.astimezone(TIMEZONE).date() + timedelta(days=1)
    last = first + timedelta(days=DEFAULT_WINDOW_DAYS)
    return Window(
        start=datetime.combine(first, time(0), TIMEZONE),
        end=datetime.combine(last, time(0), TIMEZONE),
    )


def find_interview_slots(
    calendars: Sequence[Calendar],
    window: Window,
    duration_min: int = 60,
    buffer_min: int = 15,
    constraint: DayConstraint | None = None,
    holidays: Collection[date] | None = None,
) -> list[Slot]:
    """Up to three common free slots, sorted by start; an empty list when there are none.

    Every slot lies inside the window, the working hours and the asked part of the day, and keeps
    `buffer_min` minutes from every busy band of every interviewer. `holidays` are extra days
    on top of the national ones. The first free slot of each day comes first; only when fewer than
    three days have one, later slots (earliest first) fill up. Same input, same output.
    """
    if not calendars:
        raise ValueError("at least one calendar is needed to speak of a common free time")
    if duration_min <= 0:
        raise ValueError("the duration must be positive")
    if buffer_min < 0:
        raise ValueError("the buffer must not be negative")
    extra = frozenset(holidays or ())
    per_day = [
        tiles
        for day in _search_days(window, constraint, extra)
        if (tiles := _day_slots(day, calendars, window, duration_min, buffer_min, constraint))
    ]
    owners = tuple(calendar.owner for calendar in calendars)
    return [Slot(start=start, end=end, participants=owners) for start, end in _choose(per_day)]


def _search_days(
    window: Window, constraint: DayConstraint | None, extra: frozenset[date]
) -> list[date]:
    end = window.end.astimezone(TIMEZONE)
    day = window.start.astimezone(TIMEZONE).date()
    days: list[date] = []
    while datetime.combine(day, time(0), TIMEZONE) < end:
        if _is_working_day(day, extra) and (constraint is None or constraint.allows(day)):
            days.append(day)
        day += timedelta(days=1)
    return days


def _is_working_day(day: date, extra: frozenset[date]) -> bool:
    return (
        day.weekday() < _FIRST_WEEKEND_DAY and day not in extra and day not in holidays_hu(day.year)
    )


def _day_slots(
    day: date,
    calendars: Sequence[Calendar],
    window: Window,
    duration_min: int,
    buffer_min: int,
    constraint: DayConstraint | None,
) -> list[_Interval]:
    opens, closes = _PARTS[constraint.part] if constraint and constraint.part else _WORK_HOURS
    lo = max(datetime.combine(day, opens, TIMEZONE), window.start.astimezone(TIMEZONE))
    hi = min(datetime.combine(day, closes, TIMEZONE), window.end.astimezone(TIMEZONE))
    buffer = timedelta(minutes=buffer_min)
    bands = [
        (start - buffer, end + buffer)
        for calendar in calendars
        for start, end in calendar.busy_on(day)
    ]
    duration = timedelta(minutes=duration_min)
    return [tile for gap in _free_gaps(lo, hi, _merged(bands)) for tile in _tiles(gap, duration)]


def _merged(bands: list[_Interval]) -> list[_Interval]:
    merged: list[_Interval] = []
    for start, end in sorted(bands):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _free_gaps(lo: datetime, hi: datetime, busy: list[_Interval]) -> list[_Interval]:
    gaps: list[_Interval] = []
    cursor = lo
    for start, end in busy:
        if start > cursor:
            gaps.append((cursor, min(start, hi)))
        cursor = max(cursor, end)
    if cursor < hi:
        gaps.append((cursor, hi))
    return [(start, end) for start, end in gaps if start < end]


def _tiles(gap: _Interval, duration: timedelta) -> list[_Interval]:
    tiles: list[_Interval] = []
    start = gap[0]
    while start + duration <= gap[1]:
        tiles.append((start, start + duration))
        start += duration
    return tiles


def _choose(per_day: list[list[_Interval]]) -> list[_Interval]:
    """The first slot of each day, then (if under three days) the earliest later ones.

    The tiles of a day never overlap each other, so the extras never overlap the firsts.
    """
    chosen = [tiles[0] for tiles in per_day[:MAX_SLOTS]]
    if len(chosen) < MAX_SLOTS:
        later = sorted(tile for tiles in per_day for tile in tiles[1:])
        chosen.extend(later[: MAX_SLOTS - len(chosen)])
    return sorted(chosen)
