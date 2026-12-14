"""T-30 AC-8 and AC-10: the calendar loader, its errors and the three synthetic calendars."""

import unicodedata
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from esco_hr_agent.tools.calendars import (
    Calendar,
    CalendarError,
    DatedBand,
    WeeklyBand,
    load_calendar,
)
from esco_hr_agent.tools.holidays_hu import holidays_hu
from esco_hr_agent.tools.slots import Window, find_interview_slots

BUDAPEST = ZoneInfo("Europe/Budapest")
GOOD = """\
# egy kitalalt naptar
owner: Interjúztató X
weekly:
  - hétfő 09:00–10:30
  - péntek 13:00-14:00
dates:
  - 2026-12-16 10:00–11:00
"""


def write(tmp_path: Path, text: str, name: str = "calendar-x.yaml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_a_good_calendar_loads(tmp_path: Path) -> None:
    calendar = load_calendar(write(tmp_path, GOOD))
    assert calendar.owner == "Interjúztató X"
    assert calendar.weekly == (
        WeeklyBand(weekday=0, start=time(9, 0), end=time(10, 30)),
        WeeklyBand(weekday=4, start=time(13, 0), end=time(14, 0)),
    )
    assert calendar.dated == (DatedBand(day=date(2026, 12, 16), start=time(10), end=time(11)),)


def test_weekly_bands_repeat_and_dated_bands_stay_on_their_day(tmp_path: Path) -> None:
    calendar = load_calendar(write(tmp_path, GOOD))
    monday = (
        datetime(2026, 12, 14, 9, tzinfo=BUDAPEST),
        datetime(2026, 12, 14, 10, 30, tzinfo=BUDAPEST),
    )
    assert calendar.busy_on(date(2026, 12, 14)) == (monday,)
    assert calendar.busy_on(date(2026, 12, 21))[0][0].day == 21
    assert calendar.busy_on(date(2026, 12, 15)) == ()
    wednesday = calendar.busy_on(date(2026, 12, 16))
    assert wednesday == (
        (datetime(2026, 12, 16, 10, tzinfo=BUDAPEST), datetime(2026, 12, 16, 11, tzinfo=BUDAPEST)),
    )
    assert calendar.busy_on(date(2026, 12, 23)) == ()


def test_busy_times_carry_the_offset_of_their_day() -> None:
    calendar = Calendar(
        owner="Interjúztató X",
        weekly=(WeeklyBand(weekday=1, start=time(9), end=time(10)),),
        dated=(),
    )
    winter = calendar.busy_on(date(2027, 3, 23))[0][0]
    summer = calendar.busy_on(date(2027, 3, 30))[0][0]
    assert (winter.hour, summer.hour) == (9, 9)
    assert (winter.utcoffset(), summer.utcoffset()) == (timedelta(hours=1), timedelta(hours=2))


@pytest.mark.parametrize(
    ("text", "line", "fragment"),
    [
        ("owner: X\nweekly:\n  - hétfő 25:00–26:00\n", 3, "time"),
        ("owner: X\nweekly:\n  - hétfő 9:00–10:00\n", 3, "time"),
        ("owner: X\nweekly:\n  - hétfő 10:00–09:00\n", 3, "end"),
        ("owner: X\nweekly:\n  - hétfő 10:00–10:00\n", 3, "end"),
        ("owner: X\nweekly:\n  - kedd 10:00–11:00\n  - hetfo 10:00–11:00\n", 4, "day"),
        ("owner: X\ndates:\n  - 2026-13-01 10:00–11:00\n", 3, "date"),
        ("owner: X\ndates:\n  - 2026-12-16 11:00–10:00\n", 3, "end"),
        ("owner: X\nweekly:\n  - hétfő 09:00–10:00\n  - 12\n", 4, "band"),
        ("owner: X\nweeky: []\n", 2, "key"),
        ("weekly: []\n", 1, "owner"),
        ("", 1, "owner"),
        ("owner: ''\n", 1, "owner"),
        ("owner: X\nweekly: []\nowner: Y\n", 3, "duplicate"),
        ("owner: X\nweekly: hétfő 09:00–10:00\n", 2, "list"),
        ("- owner\n- X\n", 1, "mapping"),
        ("owner: [X\n", 2, "YAML"),
        ("owner: X\nweekly:\n  - hétfő 09:00–10:00\n   - bad\n", 3, "band"),
        ("owner: X\nweekly:\n  - hétfő 0९:00–10:00\n", 3, "time"),
        ("owner: X\ndates:\n  - \uff12026-12-16 10:00–11:00\n", 3, "date"),
    ],
)
def test_a_broken_calendar_raises_with_its_name_and_line(
    tmp_path: Path, text: str, line: int, fragment: str
) -> None:
    path = write(tmp_path, text, name="calendar-broken.yaml")
    with pytest.raises(CalendarError) as caught:
        load_calendar(path)
    assert caught.value.calendar == "calendar-broken.yaml"
    assert caught.value.line == line
    assert fragment in str(caught.value)
    assert "calendar-broken.yaml" in str(caught.value)


def test_an_error_does_not_show_other_lines_of_the_file(tmp_path: Path) -> None:
    text = "owner: SECRET-OWNER\nweekly:\n  - hétfő 10:00–09:00\ndates:\n  - SECRET-DATE\n"
    with pytest.raises(CalendarError) as caught:
        load_calendar(write(tmp_path, text))
    assert "SECRET" not in str(caught.value)


def test_a_yaml_tag_that_builds_objects_is_refused_not_run(tmp_path: Path) -> None:
    text = "owner: !!python/object/apply:os.getcwd []\n"
    with pytest.raises(CalendarError):
        load_calendar(write(tmp_path, text))


def test_a_file_that_is_not_utf8_is_a_calendar_error(tmp_path: Path) -> None:
    path = tmp_path / "calendar-bytes.yaml"
    path.write_bytes(b"owner: \xff\xfe\n")
    with pytest.raises(CalendarError):
        load_calendar(path)


def test_a_band_with_end_before_start_cannot_be_built_directly() -> None:
    with pytest.raises(ValueError, match="end"):
        WeeklyBand(weekday=0, start=time(10), end=time(9))


@pytest.mark.parametrize("letter", ["A", "B", "C"])
def test_the_synthetic_calendars_load(repo_root: Path, letter: str) -> None:
    path = repo_root / "data" / "synthetic" / "calendars" / f"calendar-{letter.lower()}.yaml"
    calendar = load_calendar(path)
    assert calendar.owner == f"Interjúztató {letter}"
    assert calendar.weekly


def test_a_day_name_typed_with_combining_accents_is_that_day(tmp_path: Path) -> None:
    decomposed = unicodedata.normalize("NFD", "hétfő")
    assert decomposed != "hétfő"
    calendar = load_calendar(write(tmp_path, f"owner: X\nweekly:\n  - {decomposed} 09:00–10:00\n"))
    assert calendar.weekly == (WeeklyBand(weekday=0, start=time(9), end=time(10)),)


def test_ac10_every_week_has_common_free_time_on_at_least_two_days(repo_root: Path) -> None:
    """Without the holidays: those belong to the search, not to the calendars."""
    folder = repo_root / "data" / "synthetic" / "calendars"
    calendars = [load_calendar(path) for path in sorted(folder.glob("calendar-*.yaml"))]
    assert len(calendars) == 3
    monday = date(2027, 1, 4)
    for _week in range(52):
        days = [monday + timedelta(days=shift) for shift in range(5)]
        free = [day for day in days if day not in holidays_hu(day.year)]
        with_time = [
            day
            for day in free
            if find_interview_slots(
                calendars,
                Window(
                    start=datetime.combine(day, time(0), BUDAPEST),
                    end=datetime.combine(day + timedelta(days=1), time(0), BUDAPEST),
                ),
            )
        ]
        assert len(with_time) >= 2 or len(free) < 4, monday
        monday += timedelta(days=7)
