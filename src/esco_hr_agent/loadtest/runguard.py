"""The guard of the long real-model runs (DESIGN 16.1, STATUS Q72, Q89; ADR-012).

- `host_guard`: the Windows host has enough free memory and commit left.
- `RunLock`: one real-model run at a time; the lock of a dead process is recognised.
- `ResumableRun`: a run in short, resumable pieces; one JSONL line per finished item, the time
  left printed before it starts, and a stop that names the difference when the hardware profile
  or the model digest changed in the middle of a run.

Nothing here reads the host except the start time of a process; the numbers come from the caller.
"""

import hashlib
import json
import os
import re
import sys
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any, Protocol, Self

import psutil

from esco_hr_agent.config import Settings

MIN_HOST_FREE_GB = 1.5
MAX_COMMIT_FRACTION = 0.90
START_TIME_TOLERANCE_S = 1.0
GUARD_STOP_REASON = "a gazdagép memóriaőre leállította a futást (STATUS Q72)"
_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_MISSING = "<hiányzik>"
#: the lock file is not there (between a release and the next link)
_GONE = object()


class HostMemory(Protocol):
    """The two Windows-side numbers the host guard needs."""

    @property
    def windows_free_gb(self) -> float | None: ...

    @property
    def commit_fraction(self) -> float | None: ...


def host_guard(snapshot: HostMemory) -> bool:
    """True if the run may go on: at least 1.5 GB free and the commit below 90% (Q72).

    A number that could not be read is not enough: the guard fails closed.
    """
    free, commit = snapshot.windows_free_gb, snapshot.commit_fraction
    if free is None or commit is None:
        return False
    return free >= MIN_HOST_FREE_GB and commit < MAX_COMMIT_FRACTION


# ---------------------------------------------------------------------------------- the run lock


@dataclass(frozen=True)
class LockOwner:
    """Who holds the lock: the process and the run it started."""

    pid: int
    started_at: float | None
    run_id: str


class AlreadyRunning(Exception):  # noqa: N818 (name fixed by the task card, AC-6)
    """Another real-model run holds the lock; the message names its process and its run."""

    def __init__(self, owner: LockOwner | None) -> None:
        self.owner = owner
        who = f"{owner.run_id} (folyamat: {owner.pid})" if owner is not None else "ismeretlen futás"
        super().__init__(
            f"Már fut egy valódi-modelles futás: {who}. Egyszerre csak egy futhat; "
            "várd meg a végét, vagy állítsd le."
        )


def process_start_time(pid: int) -> float | None:
    """When the process started (seconds since the epoch); `None` if it does not exist."""
    try:
        return float(psutil.Process(pid).create_time())
    except psutil.Error:
        return None


class RunLock:
    """A file lock for one real-model run; a mock run takes no lock.

    The lock file is created complete (written under a temporary name, then linked into place),
    so no other process ever reads a half-written one. A lock whose process is gone, or whose
    process id was reused by another process, is replaced; a corrupt one too. A lock file that is
    there but cannot be read (another process has it open, a folder in its place) is never
    replaced: the run is refused.

    Replacing a stale lock happens under a guard, an operating-system lock on `run.lock.guard`
    that the system frees when its process dies. Two processes that find the same stale lock
    therefore never both win: the second looks again under the guard and finds the first one's
    live lock. The guard file stays in place (deleting it would open the same race again).
    """

    def __init__(
        self,
        path: Path,
        run_id: str,
        *,
        real_model: bool,
        pid: Callable[[], int] = os.getpid,
        start_time: Callable[[int], float | None] = process_start_time,
    ) -> None:
        self._path = path
        self._run_id = run_id
        self._real_model = real_model
        self._pid = pid
        self._start_time = start_time
        self._held = False

    @classmethod
    def for_settings(cls, settings: Settings, run_id: str) -> Self:
        """The lock under `data/index/`; only the real model (`ollama`) needs it."""
        path = settings.data_dir / "index" / "run.lock"
        return cls(path, run_id, real_model=settings.llm_backend == "ollama")

    def __enter__(self) -> Self:
        self.acquire()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.release()

    def acquire(self) -> None:
        if not self._real_model:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        owner = LockOwner(self._pid(), self._start_time(self._pid()), self._run_id)
        for _ in range(3):
            if self._link(owner):
                self._held = True
                return
            holder = self._holder()
            if holder is _GONE:
                continue
            if isinstance(holder, LockOwner) and self._alive(holder):
                raise AlreadyRunning(holder)
            if self._take_over(owner):
                self._held = True
                return
        holder = self._holder()
        raise AlreadyRunning(holder if isinstance(holder, LockOwner) else None)

    def release(self) -> None:
        if self._held and self._read() == LockOwner(
            self._pid(), self._start_time(self._pid()), self._run_id
        ):
            self._path.unlink(missing_ok=True)
        self._held = False

    def _link(self, owner: LockOwner) -> bool:
        staging = self._path.with_name(f"{self._path.name}.{owner.pid}.tmp")
        staging.write_text(
            json.dumps({"pid": owner.pid, "started_at": owner.started_at, "run_id": owner.run_id}),
            encoding="utf-8",
        )
        try:
            os.link(staging, self._path)
        except FileExistsError:
            return False
        finally:
            staging.unlink(missing_ok=True)
        return True

    def _take_over(self, owner: LockOwner) -> bool:
        """Replace a lock judged stale, under the guard; look at it again there first, because
        another process may have taken it over since."""
        with self._guard():
            holder = self._holder()
            if holder is not _GONE:
                if isinstance(holder, LockOwner) and self._alive(holder):
                    raise AlreadyRunning(holder)
                self._path.unlink()
            return self._link(owner)

    @contextmanager
    def _guard(self) -> Iterator[None]:
        """The operating-system lock of the takeover; busy means another process takes over now,
        and the run is refused rather than waited for."""
        path = self._path.with_name(f"{self._path.name}.guard")
        descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            try:
                _lock_descriptor(descriptor, lock=True)
            except OSError:
                raise AlreadyRunning(None) from None
            try:
                yield
            finally:
                _lock_descriptor(descriptor, lock=False)
        finally:
            os.close(descriptor)

    def _holder(self) -> object:
        """The owner of the lock file; `None` if it is corrupt (it is replaced), `_GONE` if it
        is not there. A file that is there but cannot be read refuses the run."""
        try:
            text = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return _GONE
        except OSError:
            raise AlreadyRunning(None) from None
        return _parse_owner(text)

    def _read(self) -> LockOwner | None:
        try:
            return _parse_owner(self._path.read_text(encoding="utf-8"))
        except OSError:
            return None

    def _alive(self, owner: LockOwner) -> bool:
        started = self._start_time(owner.pid)
        if started is None:
            return False
        return owner.started_at is None or abs(started - owner.started_at) < START_TIME_TOLERANCE_S


def _parse_owner(text: str) -> LockOwner | None:
    try:
        data = json.loads(text)
        started = data["started_at"]
        return LockOwner(
            int(data["pid"]), None if started is None else float(started), str(data["run_id"])
        )
    except (ValueError, KeyError, TypeError):
        return None


def _lock_descriptor(descriptor: int, *, lock: bool) -> None:
    """Take (exclusive, non-blocking: `OSError` if another holds it) or give back the lock on
    the first byte of the file. The system also gives it back when the process dies."""
    if sys.platform == "win32":
        import msvcrt

        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_NBLCK if lock else msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(descriptor, (fcntl.LOCK_EX | fcntl.LOCK_NB) if lock else fcntl.LOCK_UN)


# --------------------------------------------------------------------------- the resumable run


class RunStateError(Exception):
    """The file of a run cannot be read back; it is not guessed at."""


class ProfileChanged(Exception):  # noqa: N818 - a state of the run, not an error class by name
    """The hardware profile (or the model digest) changed between two parts of one run."""

    def __init__(self, differences: Sequence[str]) -> None:
        self.differences = tuple(differences)
        super().__init__(
            "A hardverprofil megváltozott a futás közben, a mérés nem keveredhet profilok "
            "között. Eltérés: " + "; ".join(differences)
        )


def _comparable(profile: Mapping[str, Any]) -> dict[str, Any]:
    """The profile without the facts that are recorded but do not change a measurement: the
    commit (a docs commit is no new code; the src tree, the lock and `dirty` are)."""
    code = profile.get("code")
    if not isinstance(code, Mapping):
        return dict(profile)
    return {**profile, "code": {key: value for key, value in code.items() if key != "commit"}}


def profile_hash(profile: Mapping[str, Any]) -> str:
    """A stable hash of a hardware profile, without the facts that are only recorded."""
    text = json.dumps(
        _comparable(profile), sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def profile_differences(old: Mapping[str, Any], new: Mapping[str, Any]) -> list[str]:
    """Every leaf that differs, as `path: old -> new`, in path order."""
    found = _compare(_comparable(old), _comparable(new), "")
    return [f"{path}: {before!r} -> {after!r}" for path, before, after in found]


def _compare(old: Any, new: Any, path: str) -> list[tuple[str, Any, Any]]:
    if isinstance(old, Mapping) and isinstance(new, Mapping):
        found: list[tuple[str, Any, Any]] = []
        for key in sorted(old.keys() | new.keys()):
            sub = f"{path}.{key}" if path else str(key)
            found += _compare(old.get(key, _MISSING), new.get(key, _MISSING), sub)
        return found
    return [] if old == new else [(path, old, new)]


def format_duration(seconds: float | None) -> str:
    """A time in Hungarian words, rounded up to whole seconds; `None` is unknown."""
    if seconds is None:
        return "ismeretlen"
    whole = int(-(-seconds // 1))
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} óra {minutes} perc"
    if minutes:
        return f"{minutes} perc {secs} mp"
    return f"{secs} mp"


@dataclass(frozen=True)
class RunSummary:
    """What one call of `ResumableRun.run` did."""

    completed: int
    skipped: int
    stopped_reason: str | None


class ResumableRun:
    """Items worked off one by one; every finished item is one JSONL line and is never redone.

    The first line of the file is the header with the hardware profile. A resume against a
    different profile raises `ProfileChanged` while the object is built, before any work.
    An item that was cut off wrote no line, so it runs again.
    """

    def __init__(
        self,
        run_id: str,
        items: Sequence[str],
        *,
        directory: Path,
        profile: Mapping[str, Any],
        seconds_per_item: float | None = None,
        emit: Callable[[str], None] = print,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not _RUN_ID.fullmatch(run_id):
            raise ValueError(f"érvénytelen futásazonosító: {run_id!r}")
        if len(set(items)) != len(items):
            raise ValueError("az elemek között ismétlődés van")
        self.run_id = run_id
        self._items = list(items)
        self._profile = dict(profile)
        self._hash = profile_hash(profile)
        self._hint = seconds_per_item
        self._emit = emit
        self._clock = clock
        self._path = directory / f"{run_id}.jsonl"
        self._durations: dict[str, float] = {}
        self._open()

    @property
    def path(self) -> Path:
        return self._path

    def pending(self) -> list[str]:
        return [item for item in self._items if item not in self._durations]

    def estimated_remaining_seconds(self) -> float | None:
        """The pending items times the mean time of the finished ones (or the hint)."""
        pending = len(self.pending())
        if pending == 0:
            return 0.0
        if self._durations:
            return pending * sum(self._durations.values()) / len(self._durations)
        return None if self._hint is None else pending * self._hint

    def run(
        self, work: Callable[[str], Any], guard: Callable[[], bool] | None = None
    ) -> RunSummary:
        """Work off the pending items; stop (resumably) as soon as `guard` says no."""
        skipped = len(self._durations)
        self._emit(self._status(skipped))
        completed = 0
        for item in self.pending():
            if guard is not None and not guard():
                self._append({"kind": "stopped", "item": item, "reason": GUARD_STOP_REASON})
                self._emit(f"{self.run_id}: leállt a(z) {item!r} előtt: {GUARD_STOP_REASON}")
                return RunSummary(completed, skipped, GUARD_STOP_REASON)
            started = self._clock()
            result = work(item)
            seconds = self._clock() - started
            self._append(
                {
                    "kind": "item",
                    "item": item,
                    "result": result,
                    "seconds": seconds,
                    "profile_hash": self._hash,
                }
            )
            self._durations[item] = seconds
            completed += 1
            self._emit(self._status(skipped))
        return RunSummary(completed, skipped, None)

    def _status(self, skipped: int) -> str:
        return (
            f"{self.run_id}: {len(self._durations)} kész, {len(self.pending())} hátra, "
            f"becsült hátralévő idő: {format_duration(self.estimated_remaining_seconds())}"
            + (f" (indulás előtt kész: {skipped})" if skipped else "")
        )

    def _open(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        if not self._path.exists():
            self._append({"kind": "header", "profile": self._profile, "profile_hash": self._hash})
            return
        records = self._read_complete_lines()
        header = records[0] if records else None
        if not isinstance(header, dict) or header.get("kind") != "header":
            raise RunStateError(
                f"{self._path.name}: hiányzik a fejléc, a folytatás nem biztonságos"
            )
        if not isinstance(header.get("profile"), dict):
            raise RunStateError(f"{self._path.name}: a fejlécből hiányzik a hardverprofil")
        differences = profile_differences(header["profile"], self._profile)
        if differences:
            raise ProfileChanged(differences)
        for record in records[1:]:
            if not isinstance(record, dict) or record.get("kind") != "item":
                continue
            try:
                self._durations[str(record["item"])] = float(record["seconds"])
            except (KeyError, TypeError, ValueError):
                raise RunStateError(
                    f"{self._path.name}: hiányos sor, a folytatás nem biztonságos"
                ) from None

    def _read_complete_lines(self) -> list[Any]:
        text = self._path.read_text(encoding="utf-8")
        *complete, tail = text.split("\n")
        if tail:  # a cut last line: the file is rewritten without it, in one step
            staging = self._path.with_name(f"{self._path.name}.tmp")
            staging.write_text("".join(f"{line}\n" for line in complete), encoding="utf-8")
            staging.replace(self._path)
        try:
            return [json.loads(line) for line in complete]
        except ValueError:
            raise RunStateError(
                f"{self._path.name}: sérült sor, a folytatás nem biztonságos"
            ) from None

    def _append(self, record: Mapping[str, Any]) -> None:
        line = json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
        with self._path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())
