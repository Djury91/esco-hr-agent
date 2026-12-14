"""The synthetic interviewer calendars and their loader (T-30 AC-8, AC-10).

A calendar lists busy bands: weekly repeating ones (`hétfő 09:00–10:30`) and one-off ones with a
date (`2026-12-16 10:00–11:00`). The file is read with the safe YAML composer, which builds no
objects, and every error names the calendar and the line; it never guesses and never repeats
more of the file than the one token it complains about.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

TIMEZONE = ZoneInfo("Europe/Budapest")
DAY_NAMES = ("hétfő", "kedd", "szerda", "csütörtök", "péntek", "szombat", "vasárnap")
_KEYS = frozenset({"owner", "weekly", "dates"})
_BAND = re.compile(r"(?P<head>\S+) (?P<start>\d{2}:\d{2})[–-](?P<end>\d{2}:\d{2})")
#: a digit is 0-9 only: `\d` alone also takes the digits of other scripts
_TIME = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d", re.ASCII)
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)
_SHOWN_CHARS = 24


class CalendarError(Exception):
    """A calendar file that cannot be trusted: names the calendar and the line (1-based)."""

    def __init__(self, calendar: str, line: int, reason: str) -> None:
        super().__init__(f"{calendar}, line {line}: {reason}")
        self.calendar = calendar
        self.line = line
        self.reason = reason


def _check_times(start: time, end: time) -> None:
    if end <= start:
        raise ValueError("a busy band must end after it starts")


@dataclass(frozen=True, slots=True)
class WeeklyBand:
    """A busy band that repeats every week; `weekday` 0 is Monday."""

    weekday: int
    start: time
    end: time

    def __post_init__(self) -> None:
        _check_times(self.start, self.end)


@dataclass(frozen=True, slots=True)
class DatedBand:
    """A one-off busy band on one date."""

    day: date
    start: time
    end: time

    def __post_init__(self) -> None:
        _check_times(self.start, self.end)


@dataclass(frozen=True, slots=True)
class Calendar:
    """The busy time of one interviewer."""

    owner: str
    weekly: tuple[WeeklyBand, ...] = ()
    dated: tuple[DatedBand, ...] = ()

    def busy_on(self, day: date) -> tuple[tuple[datetime, datetime], ...]:
        """The busy bands of one date as (start, end) times in Europe/Budapest, by start."""
        bands = [
            (band.start, band.end) for band in self.weekly if band.weekday == day.weekday()
        ] + [(band.start, band.end) for band in self.dated if band.day == day]
        return tuple(
            (datetime.combine(day, start, TIMEZONE), datetime.combine(day, end, TIMEZONE))
            for start, end in sorted(bands)
        )


def load_calendar(path: Path) -> Calendar:
    """Read one calendar file; raise `CalendarError` for anything that is not exactly valid."""
    name = path.name
    try:
        root = yaml.compose(path.read_text(encoding="utf-8"), Loader=yaml.SafeLoader)
    except UnicodeDecodeError as error:
        raise CalendarError(name, 1, "the file is not valid UTF-8") from error
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        line = mark.line + 1 if mark is not None else 1
        raise CalendarError(name, line, "invalid YAML") from error
    return _calendar_from(name, root)


def _calendar_from(name: str, root: Node | None) -> Calendar:
    if root is None:
        raise CalendarError(name, 1, "missing owner")
    if not isinstance(root, MappingNode):
        raise CalendarError(name, _line(root), "the top level must be a mapping")
    entries = _entries(name, root)
    if "owner" not in entries:
        raise CalendarError(name, _line(root), "missing owner")
    owner = _scalar(name, entries["owner"], "owner").strip()
    if not owner:
        raise CalendarError(name, _line(entries["owner"]), "missing owner")
    weekly = tuple(
        _weekly_band(name, item) for item in _items(name, entries.get("weekly"), "weekly")
    )
    dated = tuple(_dated_band(name, item) for item in _items(name, entries.get("dates"), "dates"))
    return Calendar(owner=owner, weekly=weekly, dated=dated)


def _entries(name: str, root: MappingNode) -> dict[str, Node]:
    entries: dict[str, Node] = {}
    for key_node, value_node in root.value:
        key = _scalar(name, key_node, "key")
        if key not in _KEYS:
            raise CalendarError(name, _line(key_node), f"unknown key {_shown(key)}")
        if key in entries:
            raise CalendarError(name, _line(key_node), f"duplicate key {key}")
        entries[key] = value_node
    return entries


def _items(name: str, node: Node | None, key: str) -> list[Node]:
    if node is None:
        return []
    if isinstance(node, ScalarNode) and not node.value:
        return []
    if not isinstance(node, SequenceNode):
        raise CalendarError(name, _line(node), f"{key} must be a list")
    return list(node.value)


def _weekly_band(name: str, node: Node) -> WeeklyBand:
    head, start, end = _band_parts(name, node)
    if head not in DAY_NAMES:
        raise CalendarError(name, _line(node), f"unknown day name {_shown(head)}")
    return WeeklyBand(DAY_NAMES.index(head), start, end)


def _dated_band(name: str, node: Node) -> DatedBand:
    head, start, end = _band_parts(name, node)
    try:
        day = date.fromisoformat(head) if _DATE.fullmatch(head) else None
    except ValueError:
        day = None
    if day is None:
        raise CalendarError(name, _line(node), f"bad date {_shown(head)}")
    return DatedBand(day, start, end)


def _band_parts(name: str, node: Node) -> tuple[str, time, time]:
    text = unicodedata.normalize("NFC", _scalar(name, node, "band").strip())
    found = _BAND.fullmatch(text)
    if found is None:
        raise CalendarError(name, _line(node), "bad band or time, expected `<day> HH:MM–HH:MM`")
    start, end = found["start"], found["end"]
    if not (_TIME.fullmatch(start) and _TIME.fullmatch(end)):
        raise CalendarError(name, _line(node), "bad time, expected HH:MM")
    first, last = time.fromisoformat(start), time.fromisoformat(end)
    if last <= first:
        raise CalendarError(name, _line(node), "the end must be after the start")
    return found["head"], first, last


def _scalar(name: str, node: Node, what: str) -> str:
    if not isinstance(node, ScalarNode):
        raise CalendarError(name, _line(node), f"{what} must be plain text")
    return str(node.value)


def _line(node: Node) -> int:
    return int(node.start_mark.line) + 1


def _shown(text: str) -> str:
    return repr(text[:_SHOWN_CHARS])
