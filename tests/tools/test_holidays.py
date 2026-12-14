"""T-30 AC-5: the Hungarian public holidays, computed by code."""

from datetime import date

import pytest

from esco_hr_agent.tools.holidays_hu import easter_sunday, holidays_hu


@pytest.mark.parametrize(
    ("year", "easter"),
    [
        (2024, date(2024, 3, 31)),
        (2025, date(2025, 4, 20)),
        (2026, date(2026, 4, 5)),
        (2027, date(2027, 3, 28)),
        (2038, date(2038, 4, 25)),
    ],
)
def test_easter_sunday_matches_the_known_dates(year: int, easter: date) -> None:
    assert easter_sunday(year) == easter


def test_2026_has_the_fixed_and_the_easter_based_holidays() -> None:
    assert holidays_hu(2026) == {
        date(2026, 1, 1),
        date(2026, 3, 15),
        date(2026, 4, 3),  # Good Friday
        date(2026, 4, 6),  # Easter Monday
        date(2026, 5, 1),
        date(2026, 5, 25),  # Whit Monday
        date(2026, 8, 20),
        date(2026, 10, 23),
        date(2026, 11, 1),
        date(2026, 12, 24),
        date(2026, 12, 25),
        date(2026, 12, 26),
    }


def test_2027_easter_based_days_follow_the_date_of_easter() -> None:
    days = holidays_hu(2027)
    assert {date(2027, 3, 26), date(2027, 3, 29), date(2027, 5, 17)} <= days


def test_24_december_is_a_holiday_from_2026_on_and_not_before() -> None:
    assert date(2025, 12, 24) not in holidays_hu(2025)
    assert date(2026, 12, 24) in holidays_hu(2026)
    assert date(2027, 12, 24) in holidays_hu(2027)
    assert len(holidays_hu(2025)) == 11


def test_only_dates_of_the_given_year_are_returned() -> None:
    assert {day.year for day in holidays_hu(2027)} == {2027}
