"""The Hungarian public holidays of a year, computed by code (T-30 AC-5, DESIGN 7).

Fixed days, Good Friday, Easter Monday and Whit Monday. 24 December is a holiday from 2026 on
(2026. évi LXXII. törvény, https://njt.jog.gov.hu/jogszabaly/2026-72-00-00). Known limit: the
moved rest days and working days of the yearly decree are not modelled; the caller adds such
dates on top (never instead) through the `holidays` argument of `find_interview_slots`.
"""

from datetime import date, timedelta
from functools import cache

_FIXED = ((1, 1), (3, 15), (5, 1), (8, 20), (10, 23), (11, 1), (12, 25), (12, 26))
_CHRISTMAS_EVE_FROM = 2026
_GOOD_FRIDAY = -2
_EASTER_MONDAY = 1
_WHIT_MONDAY = 50


def easter_sunday(year: int) -> date:
    """The date of Easter Sunday in the Gregorian calendar (Meeus/Jones/Butcher algorithm)."""
    cycle = year % 19
    century, rest = divmod(year, 100)
    century_quarter, century_rest = divmod(century, 4)
    moon_shift = (century + 8) // 25
    solar_shift = (century - moon_shift + 1) // 3
    epact = (19 * cycle + century - century_quarter - solar_shift + 15) % 30
    rest_quarter, rest_rest = divmod(rest, 4)
    weekday_shift = (32 + 2 * century_rest + 2 * rest_quarter - epact - rest_rest) % 7
    correction = (cycle + 11 * epact + 22 * weekday_shift) // 451
    total = epact + weekday_shift - 7 * correction + 114
    month, day = divmod(total, 31)
    return date(year, month, day + 1)


@cache
def holidays_hu(year: int) -> frozenset[date]:
    """The public holidays of `year`."""
    easter = easter_sunday(year)
    days = {date(year, month, day) for month, day in _FIXED}
    days.update(
        easter + timedelta(days=shift) for shift in (_GOOD_FRIDAY, _EASTER_MONDAY, _WHIT_MONDAY)
    )
    if year >= _CHRISTMAS_EVE_FROM:
        days.add(date(year, 12, 24))
    return frozenset(days)
