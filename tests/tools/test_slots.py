"""T-30 AC-1 to AC-7, AC-9, AC-11: the interview slot finder, a pure function over the calendars.

"Today" in these tests is Monday 2026-12-14, as in T-32 and T-33. The calendars here are built
in code so that every case shows its own busy times; the last tests use the shipped files.
"""

import ast
import inspect
from datetime import UTC, date, datetime, time, timedelta
from itertools import pairwise
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from esco_hr_agent.domain import Slot
from esco_hr_agent.tools import calendars as calendars_module
from esco_hr_agent.tools import holidays_hu as holidays_module
from esco_hr_agent.tools import slots as slots_module
from esco_hr_agent.tools.calendars import Calendar, DatedBand, WeeklyBand, load_calendar
from esco_hr_agent.tools.holidays_hu import holidays_hu
from esco_hr_agent.tools.slots import (
    DEFAULT_WINDOW_DAYS,
    DayConstraint,
    Window,
    default_window,
    find_interview_slots,
)

BUDAPEST = ZoneInfo("Europe/Budapest")
TODAY = datetime(2026, 12, 14, 9, 30, tzinfo=BUDAPEST)
NAMES = ("Interjúztató A", "Interjúztató B", "Interjúztató C")


def at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), BUDAPEST)


def window_of(first: date, days: int = 1) -> Window:
    return Window(start=at(first, 0), end=at(first + timedelta(days=days), 0))


def busy(day: date, start: str, end: str) -> DatedBand:
    return DatedBand(day, time.fromisoformat(start), time.fromisoformat(end))


def calendar(owner: str = NAMES[0], *bands: DatedBand) -> Calendar:
    return Calendar(owner=owner, dated=bands)


def free_calendars() -> list[Calendar]:
    return [Calendar(owner=name) for name in NAMES]


def starts(slots: list[Slot]) -> list[tuple[int, int, int, int]]:
    return [(s.start.month, s.start.day, s.start.hour, s.start.minute) for s in slots]


MON = date(2026, 12, 14)
TUE = date(2026, 12, 15)
WED = date(2026, 12, 16)
THU = date(2026, 12, 17)
SAT = date(2026, 12, 19)


# --- the window (AC-1, AC-11) ---------------------------------------------------------------


def test_a_naive_window_is_refused() -> None:
    with pytest.raises(ValidationError, match="timezone"):
        Window(start=datetime(2026, 12, 14, 8), end=datetime(2026, 12, 15, 8, tzinfo=BUDAPEST))
    with pytest.raises(ValidationError, match="timezone"):
        Window(start=at(MON, 8), end=datetime(2026, 12, 15, 8))


def test_a_window_must_end_after_it_starts() -> None:
    with pytest.raises(ValidationError, match="end"):
        Window(start=at(MON, 8), end=at(MON, 8))


def test_the_default_window_starts_on_the_next_day_at_midnight_for_14_days() -> None:
    window = default_window(TODAY)
    assert DEFAULT_WINDOW_DAYS == 14
    assert window.start == at(TUE, 0)
    assert window.end == at(date(2026, 12, 29), 0)


def test_the_default_window_uses_the_budapest_date_of_an_instant_in_another_zone() -> None:
    late_utc = datetime(2026, 12, 14, 23, 30, tzinfo=UTC)
    assert default_window(late_utc).start == at(WED, 0)


def test_the_default_window_counts_calendar_days_across_the_clock_change() -> None:
    window = default_window(datetime(2027, 3, 21, 12, tzinfo=BUDAPEST))
    assert window.start == at(date(2027, 3, 22), 0)
    assert window.end == at(date(2027, 4, 5), 0)
    assert window.start.utcoffset() == timedelta(hours=1)
    assert window.end.utcoffset() == timedelta(hours=2)


def test_the_default_window_refuses_a_naive_now() -> None:
    with pytest.raises(ValueError, match="timezone"):
        default_window(datetime(2026, 12, 14, 9, 30))


def test_nothing_is_proposed_before_the_window_start() -> None:
    window = Window(start=at(MON, 10, 7).astimezone(UTC), end=at(THU, 0))
    first = find_interview_slots(free_calendars(), window)[0]
    assert first.start == at(MON, 10, 7)


def test_a_slot_must_end_inside_the_window() -> None:
    window = Window(start=at(MON, 0), end=at(MON, 8, 59))
    assert find_interview_slots(free_calendars(), window) == []


def test_the_finder_does_not_read_the_system_clock() -> None:
    forbidden = {"now", "today", "utcnow", "time", "monotonic"}
    for module in (slots_module, calendars_module, holidays_module):
        tree = ast.parse(inspect.getsource(module))
        called = {
            node.func.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        }
        assert not called & forbidden, module.__name__


# --- the basics (AC-1, AC-2, AC-7) ------------------------------------------------------------


def test_free_calendars_give_three_slots_on_three_days_sorted_with_all_participants() -> None:
    slots = find_interview_slots(free_calendars(), window_of(MON, 14))
    assert starts(slots) == [(12, 14, 8, 0), (12, 15, 8, 0), (12, 16, 8, 0)]
    assert all(slot.participants == NAMES for slot in slots)
    assert [slot.end - slot.start for slot in slots] == [timedelta(hours=1)] * 3
    assert all(isinstance(slot, Slot) for slot in slots)


def test_no_calendars_is_an_error_not_a_free_day() -> None:
    with pytest.raises(ValueError, match="calendar"):
        find_interview_slots([], window_of(MON))


def test_the_working_day_starts_at_eight_and_ends_at_five() -> None:
    early = [calendar(NAMES[0], busy(MON, "08:00", "15:30"))]
    assert starts(find_interview_slots(early, window_of(MON))) == [(12, 14, 15, 45)]
    late = [calendar(NAMES[0], busy(MON, "08:00", "16:00"))]
    assert find_interview_slots(late, window_of(MON)) == []
    start_before_work = Window(start=at(MON, 7, 45), end=at(MON, 12))
    assert starts(find_interview_slots(free_calendars(), start_before_work)) == [
        (12, 14, 8, 0),
        (12, 14, 9, 0),
        (12, 14, 10, 0),
    ]


def test_a_slot_that_would_end_after_five_is_not_proposed() -> None:
    cals = [calendar(NAMES[0], busy(MON, "08:00", "15:46"))]
    assert find_interview_slots(cals, window_of(MON)) == []


def test_a_weekend_has_no_slot() -> None:
    assert find_interview_slots(free_calendars(), window_of(SAT, 2)) == []


def test_when_nobody_is_common_free_the_result_is_an_empty_list() -> None:
    cals = [calendar(NAMES[0], busy(MON, "08:00", "17:00")), Calendar(NAMES[1])]
    assert find_interview_slots(cals, window_of(MON)) == []


def test_a_window_of_only_holidays_and_weekends_is_empty_without_an_error() -> None:
    window = Window(start=at(date(2026, 12, 24), 0), end=at(date(2026, 12, 28), 0))
    assert find_interview_slots(free_calendars(), window) == []


# --- the buffer (AC-3) and the duration (AC-4) ------------------------------------------------


def test_a_gap_one_minute_too_short_for_duration_and_two_buffers_is_not_proposed() -> None:
    cals = [calendar(NAMES[0], busy(MON, "08:00", "10:00"), busy(MON, "11:29", "17:00"))]
    assert find_interview_slots(cals, window_of(MON)) == []


def test_a_gap_exactly_as_long_as_duration_and_two_buffers_is_proposed_after_the_first_buffer() -> (
    None
):
    cals = [calendar(NAMES[0], busy(MON, "08:00", "10:00"), busy(MON, "11:30", "17:00"))]
    slots = find_interview_slots(cals, window_of(MON))
    assert starts(slots) == [(12, 14, 10, 15)]
    assert slots[0].end == at(MON, 11, 15)


def test_the_buffer_is_kept_around_each_interviewers_busy_time() -> None:
    cals = [
        calendar(NAMES[0], busy(MON, "08:00", "10:00")),
        calendar(NAMES[1], busy(MON, "11:15", "17:00")),
    ]
    assert find_interview_slots(cals, window_of(MON)) == []
    cals = [
        calendar(NAMES[0], busy(MON, "08:00", "10:00")),
        calendar(NAMES[1], busy(MON, "11:30", "17:00")),
    ]
    assert starts(find_interview_slots(cals, window_of(MON))) == [(12, 14, 10, 15)]


def test_there_is_no_buffer_at_the_edges_of_the_working_day() -> None:
    assert starts(find_interview_slots(free_calendars(), window_of(MON)))[0] == (12, 14, 8, 0)
    cals = [calendar(NAMES[0], busy(MON, "08:00", "15:45"))]
    assert find_interview_slots(cals, window_of(MON))[0].end == at(MON, 17)
    cals = [calendar(NAMES[0], busy(MON, "08:00", "15:30"))]
    assert find_interview_slots(cals, window_of(MON))[0].start == at(MON, 15, 45)


def test_a_zero_buffer_allows_back_to_back_slots() -> None:
    cals = [calendar(NAMES[0], busy(MON, "08:00", "10:00"), busy(MON, "11:00", "17:00"))]
    slots = find_interview_slots(cals, window_of(MON), buffer_min=0)
    assert starts(slots) == [(12, 14, 10, 0)]


def test_overlapping_and_touching_busy_bands_are_merged() -> None:
    touching = [
        calendar(NAMES[0], busy(MON, "08:00", "10:00")),
        calendar(NAMES[1], busy(MON, "10:00", "12:00")),
    ]
    assert starts(find_interview_slots(touching, window_of(MON))[:1]) == [(12, 14, 12, 15)]
    nested = [calendar(NAMES[0], busy(MON, "09:00", "12:00"), busy(MON, "10:00", "11:00"))]
    assert starts(find_interview_slots(nested, window_of(MON))[:1]) == [(12, 14, 12, 15)]
    overlapping = [
        calendar(NAMES[0], busy(MON, "09:00", "10:30")),
        calendar(NAMES[1], busy(MON, "10:00", "11:30")),
    ]
    assert starts(find_interview_slots(overlapping, window_of(MON))[:1]) == [(12, 14, 11, 45)]


@pytest.mark.parametrize(
    ("duration", "expected"),
    [(30, [(12, 14, 10, 15), (12, 14, 10, 45)]), (60, [(12, 14, 10, 15)]), (90, [])],
)
def test_the_duration_decides_what_fits(duration: int, expected: list[tuple[int, ...]]) -> None:
    cals = [calendar(NAMES[0], busy(MON, "08:00", "10:00"), busy(MON, "11:30", "17:00"))]
    slots = find_interview_slots(cals, window_of(MON), duration_min=duration)
    assert starts(slots) == expected
    assert all(slot.end - slot.start == timedelta(minutes=duration) for slot in slots)


@pytest.mark.parametrize("duration", [0, -30])
def test_a_non_positive_duration_is_refused(duration: int) -> None:
    with pytest.raises(ValueError, match="duration"):
        find_interview_slots(free_calendars(), window_of(MON), duration_min=duration)


def test_a_negative_buffer_is_refused() -> None:
    with pytest.raises(ValueError, match="buffer"):
        find_interview_slots(free_calendars(), window_of(MON), buffer_min=-1)


# --- the holidays (AC-5) ----------------------------------------------------------------------


def test_24_december_2026_is_inside_the_default_window_and_gets_no_slot() -> None:
    window = default_window(TODAY)
    assert window.start <= at(date(2026, 12, 24), 12) < window.end
    only_christmas = Window(start=at(date(2026, 12, 24), 0), end=at(date(2026, 12, 26), 0))
    assert find_interview_slots(free_calendars(), only_christmas) == []
    before = Window(start=at(date(2026, 12, 23), 0), end=at(date(2026, 12, 24), 0))
    assert starts(find_interview_slots(free_calendars(), before)) == [
        (12, 23, 8, 0),
        (12, 23, 9, 0),
        (12, 23, 10, 0),
    ]


def test_24_december_before_2026_is_a_working_day() -> None:
    window = window_of(date(2025, 12, 24))
    assert starts(find_interview_slots(free_calendars(), window)) == [
        (12, 24, 8, 0),
        (12, 24, 9, 0),
        (12, 24, 10, 0),
    ]


def test_no_slot_falls_on_a_holiday_of_the_default_window() -> None:
    weekdays = [TUE, WED, THU, date(2026, 12, 18), date(2026, 12, 21), date(2026, 12, 22)]
    bands = tuple(busy(day, "08:00", "17:00") for day in [*weekdays, date(2026, 12, 23)])
    slots = find_interview_slots([Calendar(owner=NAMES[0], dated=bands)], default_window(TODAY))
    assert {slot.start.date() for slot in slots} == {date(2026, 12, 28)}
    assert all(slot.start.date() not in holidays_hu(2026) for slot in slots)


def test_extra_holidays_are_added_to_the_national_ones() -> None:
    window = Window(start=at(date(2026, 12, 24), 0), end=at(date(2026, 12, 31), 0))
    slots = find_interview_slots(free_calendars(), window, holidays=[date(2026, 12, 28)])
    assert [slot.start.day for slot in slots] == [29, 29, 30]
    without = find_interview_slots(free_calendars(), window)
    assert [slot.start.day for slot in without][:1] == [28]


def test_extra_holidays_never_replace_the_national_ones() -> None:
    window = Window(start=at(date(2026, 12, 24), 0), end=at(date(2026, 12, 26), 0))
    assert find_interview_slots(free_calendars(), window, holidays=[date(2026, 12, 1)]) == []


def test_a_busy_band_on_a_holiday_does_not_matter_and_the_days_around_it_work() -> None:
    good_friday, easter_monday = date(2027, 3, 26), date(2027, 3, 29)
    tuesday = date(2027, 3, 30)
    cals = [
        Calendar(
            owner=NAMES[0],
            weekly=(WeeklyBand(weekday=0, start=time(8), end=time(17)),),
            dated=(busy(good_friday, "09:00", "10:00"), busy(tuesday, "08:00", "17:00")),
        )
    ]
    window = Window(start=at(good_friday, 0), end=at(date(2027, 4, 3), 0))
    slots = find_interview_slots(cals, window)
    assert good_friday not in {s.start.date() for s in slots}
    assert easter_monday not in {s.start.date() for s in slots}
    assert starts(slots) == [(3, 31, 8, 0), (4, 1, 8, 0), (4, 2, 8, 0)]


# --- the clock change (March and October 2027) -------------------------------------------------


def test_a_busy_band_after_the_spring_change_keeps_its_local_time() -> None:
    tuesday = date(2027, 3, 30)
    cals = [calendar(NAMES[0], busy(tuesday, "09:00", "10:00"))]
    slot = find_interview_slots(cals, window_of(tuesday))[0]
    assert slot.start == at(tuesday, 10, 15)
    assert slot.start.utcoffset() == timedelta(hours=2)
    assert slot.start.astimezone(UTC).hour == 8
    assert slot.end - slot.start == timedelta(hours=1)


def test_the_spring_change_weekend_gives_no_slot_and_no_error() -> None:
    window = Window(start=at(date(2027, 3, 27), 0), end=at(date(2027, 3, 30), 0))
    assert find_interview_slots(free_calendars(), window) == []


def test_slots_before_and_after_the_autumn_change_have_their_own_offsets() -> None:
    window = Window(start=at(date(2027, 10, 29), 0), end=at(date(2027, 11, 4), 0))
    slots = find_interview_slots(free_calendars(), window)
    assert [slot.start.day for slot in slots] == [29, 2, 3]
    assert [slot.start.utcoffset() for slot in slots] == [
        timedelta(hours=2),
        timedelta(hours=1),
        timedelta(hours=1),
    ]
    assert {slot.start.hour for slot in slots} == {8}


def test_a_busy_band_in_the_autumn_change_week_is_respected() -> None:
    monday = date(2027, 10, 25)
    cals = [calendar(NAMES[0], busy(monday, "08:00", "12:00"))]
    slot = find_interview_slots(cals, window_of(monday))[0]
    assert slot.start == at(monday, 12, 15)


# --- the constraint (AC-6) --------------------------------------------------------------------


def test_tuesday_afternoon_gives_only_tuesday_afternoon_slots() -> None:
    constraint = DayConstraint(weekdays=frozenset({"tuesday"}), part="afternoon")
    slots = find_interview_slots(free_calendars(), window_of(MON, 14), constraint=constraint)
    assert len(slots) == 3
    assert {slot.start.weekday() for slot in slots} == {1}
    assert all(at(slot.start.date(), 12) <= slot.start for slot in slots)
    assert all(slot.end <= at(slot.end.date(), 17) for slot in slots)
    assert starts(slots) == [(12, 15, 12, 0), (12, 15, 13, 0), (12, 22, 12, 0)]


def test_a_slot_that_crosses_the_noon_boundary_is_proposed_in_neither_part() -> None:
    cals = [calendar(NAMES[0], busy(MON, "08:00", "11:00"))]
    morning = DayConstraint(weekdays=frozenset({"monday"}), part="morning")
    assert find_interview_slots(cals, window_of(MON), constraint=morning) == []
    afternoon = DayConstraint(weekdays=frozenset({"monday"}), part="afternoon")
    slots = find_interview_slots(cals, window_of(MON), constraint=afternoon)
    assert slots[0].start == at(MON, 12)


def test_the_morning_ends_at_noon() -> None:
    cals = [calendar(NAMES[0], busy(MON, "08:00", "10:46"))]
    morning = DayConstraint(weekdays=frozenset({"monday"}), part="morning")
    assert find_interview_slots(cals, window_of(MON), constraint=morning) == []
    cals = [calendar(NAMES[0], busy(MON, "08:00", "10:30"))]
    slots = find_interview_slots(cals, window_of(MON), constraint=morning)
    assert (slots[0].start, slots[0].end) == (at(MON, 10, 45), at(MON, 11, 45))


def test_several_weekdays_are_all_searched() -> None:
    constraint = DayConstraint(weekdays=frozenset({"tuesday", "thursday"}), part=None)
    slots = find_interview_slots(free_calendars(), window_of(MON, 14), constraint=constraint)
    assert starts(slots) == [(12, 15, 8, 0), (12, 17, 8, 0), (12, 22, 8, 0)]


def test_weekend_days_in_the_constraint_give_no_slot_and_no_error() -> None:
    weekend = DayConstraint(weekdays=frozenset({"saturday", "sunday"}))
    assert find_interview_slots(free_calendars(), window_of(MON, 14), constraint=weekend) == []
    mixed = DayConstraint(weekdays=frozenset({"saturday", "monday"}))
    slots = find_interview_slots(free_calendars(), window_of(MON, 14), constraint=mixed)
    assert {slot.start.weekday() for slot in slots} == {0}


def test_the_first_and_last_date_bound_the_search() -> None:
    constraint = DayConstraint(first=date(2026, 12, 22), last=date(2026, 12, 23))
    slots = find_interview_slots(free_calendars(), window_of(MON, 14), constraint=constraint)
    assert {slot.start.date() for slot in slots} == {date(2026, 12, 22), date(2026, 12, 23)}


def test_no_weekday_set_means_every_weekday() -> None:
    constraint = DayConstraint(part="morning")
    slots = find_interview_slots(free_calendars(), window_of(MON, 14), constraint=constraint)
    assert len(slots) == 3


def test_the_constraint_cannot_have_its_last_date_before_the_first() -> None:
    with pytest.raises(ValidationError, match="last"):
        DayConstraint(first=date(2026, 12, 23), last=date(2026, 12, 22))


def test_the_constraint_refuses_an_unknown_weekday() -> None:
    with pytest.raises(ValidationError):
        DayConstraint.model_validate({"weekdays": ["hétfő"]})


# --- the choice and its order (AC-9) ----------------------------------------------------------


def test_the_same_input_gives_the_same_slots() -> None:
    first = find_interview_slots(free_calendars(), window_of(MON, 14))
    again = find_interview_slots(free_calendars(), window_of(MON, 14))
    assert first == again


def test_the_first_gap_of_each_day_comes_before_later_slots_of_an_earlier_day() -> None:
    slots = find_interview_slots(free_calendars(), window_of(MON, 5))
    assert [slot.start.day for slot in slots] == [14, 15, 16]


def test_with_fewer_than_three_days_later_slots_fill_up_earliest_first() -> None:
    slots = find_interview_slots(free_calendars(), window_of(MON, 2))
    assert starts(slots) == [(12, 14, 8, 0), (12, 14, 9, 0), (12, 15, 8, 0)]
    one_day = find_interview_slots(free_calendars(), window_of(MON))
    assert starts(one_day) == [(12, 14, 8, 0), (12, 14, 9, 0), (12, 14, 10, 0)]


def test_extra_slots_do_not_overlap_each_other() -> None:
    slots = find_interview_slots(free_calendars(), window_of(MON), duration_min=90)
    for earlier, later in pairwise(slots):
        assert earlier.end <= later.start


def test_the_result_is_sorted_by_start_even_when_a_later_day_has_the_better_gap() -> None:
    cals = [calendar(NAMES[0], busy(MON, "08:00", "12:00"), busy(TUE, "08:00", "09:00"))]
    slots = find_interview_slots(cals, window_of(MON, 2))
    assert slots == sorted(slots, key=lambda slot: slot.start)
    assert starts(slots) == [(12, 14, 12, 15), (12, 14, 13, 15), (12, 15, 9, 15)]


# --- the shipped calendars (AC-10) ------------------------------------------------------------


@pytest.fixture
def shipped(repo_root: Path) -> list[Calendar]:
    folder = repo_root / "data" / "synthetic" / "calendars"
    return [load_calendar(folder / f"calendar-{letter}.yaml") for letter in "abc"]


def test_the_shipped_calendars_give_the_expected_slots_from_the_demo_day(
    shipped: list[Calendar],
) -> None:
    slots = find_interview_slots(shipped, default_window(TODAY))
    assert starts(slots) == [(12, 16, 12, 15), (12, 17, 12, 45), (12, 18, 11, 15)]
    assert all(slot.participants == NAMES for slot in slots)


def test_the_one_off_busy_bands_empty_the_day_they_fill(shipped: list[Calendar]) -> None:
    assert find_interview_slots(shipped, window_of(TUE)) == []


def test_every_week_of_2027_has_common_free_time_on_at_least_two_days(
    shipped: list[Calendar],
) -> None:
    holidays = holidays_hu(2026) | holidays_hu(2027)
    monday = date(2026, 12, 28)
    while monday < date(2027, 12, 28):
        weekdays = [monday + timedelta(days=offset) for offset in range(5)]
        holiday_count = sum(day in holidays for day in weekdays)
        assert holiday_count <= 1, f"week of {monday} has several holidays"
        free_days = [day for day in weekdays if find_interview_slots(shipped, window_of(day))]
        assert len(free_days) >= 2, f"week of {monday}"
        assert len(free_days) == 5 - holiday_count
        monday += timedelta(days=7)
