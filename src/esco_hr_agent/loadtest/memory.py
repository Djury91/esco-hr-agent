"""Memory of the whole product in the 6 GB VM, and the rule that reads it (DESIGN 12.2).

`take_snapshot` asks a `SnapshotSource` (the VM's `free -m`, `docker stats`, the Windows free
memory and commit); `evaluate_memory` applies the rule of DESIGN 12.2 in plain code; `main` is
`uv run poe measure-memory`: a snapshot after the full start, a sample under load, a report in
`docs/measurements/memory-first-start.md`. A value that cannot be read is `None`: the verdict
then says it cannot tell, it never guesses.
"""

import argparse
import datetime as dt
import json
import os
import re
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

import httpx

from esco_hr_agent.config import ConfigError, Settings
from esco_hr_agent.loadtest.hardware import (
    CommandRunner,
    HardwareSource,
    SystemHardwareSource,
    hardware_profile,
    run_command,
)
from esco_hr_agent.loadtest.runguard import AlreadyRunning, RunLock, format_duration, host_guard

MIB = 2**20
GIB = 2**30
MIN_VM_AVAILABLE_BYTES = GIB // 2
MAX_VM_SWAP_USED_BYTES = 0
WSL_RAISED_MEMORY_GB = 7.0
DEFAULT_REPORT = Path("docs/measurements/memory-first-start.md")
SAMPLE_INTERVAL_S = 10.0
LOAD_TIMEOUT_S = 600.0
LOAD_ESTIMATE_S = 300.0
LOAD_MESSAGE = (
    "Raktárvezetőt keresünk egy webáruházhoz: a feladat a készletgazdálkodás, a beszállítói "
    "kapcsolattartás és egy tízfős csapat vezetése."
)
# The command measures the real stack: unless the environment says otherwise, the settings of the
# profile and the run lock are those of a real-model run.
_STACK_ENV = {"LLM_BACKEND": "ollama", "APP_MODE": "normal"}
EXIT_OK = 0
#: the outcome of a load that ran to its end
LOAD_DONE = "lefutott"
EXIT_FAILED = 1
EXIT_STOPPED = 2
_SIZE = re.compile(r"\s*([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]+)\s*")
_UNITS = {
    "b": 1,
    "kb": 10**3,
    "mb": 10**6,
    "gb": 10**9,
    "kib": 2**10,
    "mib": 2**20,
    "gib": 2**30,
}
_WINDOWS_VM_FREE = (
    ["wsl", "-d", "docker-desktop", "-e", "free", "-m"],
    ["wsl", "-e", "free", "-m"],
)


@dataclass(frozen=True)
class VmMemory:
    """The memory of the WSL VM, in bytes; the two `None`-able fields are not on every system."""

    total_bytes: int
    used_bytes: int | None
    free_bytes: int | None
    available_bytes: int | None
    swap_used_bytes: int | None


@dataclass(frozen=True)
class ContainerMemory:
    name: str
    usage_bytes: int | None
    limit_bytes: int | None
    oom_killed: bool | None


@dataclass(frozen=True)
class MemorySnapshot:
    """One look at the memory of the machine; `None` is a value that could not be read."""

    label: str
    taken_at: str
    vm: VmMemory | None
    containers: tuple[ContainerMemory, ...] | None
    windows_free_gb: float | None
    commit_fraction: float | None


class SnapshotSource(Protocol):
    """Where the memory numbers come from; every method returns `None` when unreadable."""

    def vm_memory(self) -> VmMemory | None: ...

    def containers(self) -> tuple[ContainerMemory, ...] | None: ...

    def windows_free_gb(self) -> float | None: ...

    def commit_fraction(self) -> float | None: ...


def take_snapshot(
    source: SnapshotSource, label: str, clock: Callable[[], dt.datetime] | None = None
) -> MemorySnapshot:
    now = (clock or (lambda: dt.datetime.now(dt.UTC)))()
    return MemorySnapshot(
        label=label,
        taken_at=now.isoformat(timespec="seconds"),
        vm=source.vm_memory(),
        containers=source.containers(),
        windows_free_gb=source.windows_free_gb(),
        commit_fraction=source.commit_fraction(),
    )


# ------------------------------------------------------------------------------------ the rule


class Status(StrEnum):
    FITS = "fits"
    DOES_NOT_FIT = "does_not_fit"
    UNKNOWN = "unknown"


class Reason(StrEnum):
    LOW_FREE_MEMORY = "low_free_memory"
    SWAP_USED = "swap_used"
    CONTAINER_OOM = "container_oom"


class Action(StrEnum):
    NONE = "none"
    USE_MMAP = "use_mmap"
    RAISE_WSL_MEMORY = "raise_wsl_memory"
    NO_STEP_LEFT = "no_step_left"


_REASON_TEXT = {
    Reason.LOW_FREE_MEMORY: "a VM-ben 0,5 GB-nál kevesebb a szabad memória",
    Reason.SWAP_USED: "a VM cserehelyet használ",
    Reason.CONTAINER_OOM: "egy konténer memóriahiány (OOM) miatt leállt",
}
_ACTION_TEXT = {
    Action.NONE: "",
    Action.USE_MMAP: "1. lépés: `use_mmap: true` (STATUS Q76), majd új mérés.",
    Action.RAISE_WSL_MEMORY: (
        "2. lépés: `memory=7GB` a `.wslconfig`-ban (DESIGN 12.2), majd új mérés."
    ),
    Action.NO_STEP_LEFT: (
        "Mindkét előre rögzített lépés megvolt, a probléma fennáll: a döntés a vezénylőé."
    ),
}


@dataclass(frozen=True)
class MemoryVerdict:
    status: Status
    reasons: tuple[Reason, ...]
    unreadable: tuple[str, ...]
    action: Action

    @property
    def message(self) -> str:
        """The verdict in Hungarian, with the next step when the product does not fit."""
        if self.status is Status.FITS:
            return "Elfér: nincs memóriahiány, cserehely-használat és OOM."
        if self.status is Status.UNKNOWN:
            return "Nem állapítható meg, mert nem olvasható: " + ", ".join(self.unreadable) + "."
        problems = "; ".join(_REASON_TEXT[reason] for reason in self.reasons)
        return f"Nem fér el: {problems}. {_ACTION_TEXT[self.action]}"


def evaluate_memory(
    snapshot: MemorySnapshot, *, use_mmap: bool = False, wsl_memory_raised: bool = False
) -> MemoryVerdict:
    """The rule of DESIGN 12.2.

    The product does not fit if less than 0.5 GB is available in the VM, or the VM uses swap, or
    a container stopped for lack of memory. Then step 1 is `use_mmap: true`; if that is already
    on and the problem stays, step 2 is `memory=7GB`. The free memory is the `available` column
    of `free`: the page cache is reclaimable and fills the VM by design (DESIGN 12.2).
    """
    reasons = _reasons(snapshot)
    unreadable = _unreadable(snapshot)
    if reasons:
        return MemoryVerdict(
            Status.DOES_NOT_FIT, reasons, unreadable, _next_step(use_mmap, wsl_memory_raised)
        )
    status = Status.UNKNOWN if unreadable else Status.FITS
    return MemoryVerdict(status, (), unreadable, Action.NONE)


def _reasons(snapshot: MemorySnapshot) -> tuple[Reason, ...]:
    found: list[Reason] = []
    vm = snapshot.vm
    if vm and vm.available_bytes is not None and vm.available_bytes < MIN_VM_AVAILABLE_BYTES:
        found.append(Reason.LOW_FREE_MEMORY)
    if vm and vm.swap_used_bytes is not None and vm.swap_used_bytes > MAX_VM_SWAP_USED_BYTES:
        found.append(Reason.SWAP_USED)
    if any(box.oom_killed for box in snapshot.containers or ()):
        found.append(Reason.CONTAINER_OOM)
    return tuple(found)


def _unreadable(snapshot: MemorySnapshot) -> tuple[str, ...]:
    vm = snapshot.vm
    missing: list[str] = []
    if vm is None or vm.available_bytes is None:
        missing.append("a VM szabad memóriája")
    if vm is None or vm.swap_used_bytes is None:
        missing.append("a VM cserehely-használata")
    containers = snapshot.containers
    if containers is not None and not containers:
        missing.append("a konténerek (egy sem látszik: áll a stack, vagy rossz a projekt neve)")
    elif containers is None or any(box.oom_killed is None for box in containers):
        missing.append("a konténerek OOM-állapota")
    return tuple(missing)


def _next_step(use_mmap: bool, wsl_memory_raised: bool) -> Action:
    if not use_mmap:
        return Action.USE_MMAP
    if not wsl_memory_raised:
        return Action.RAISE_WSL_MEMORY
    return Action.NO_STEP_LEFT


def worst_verdict(verdicts: Sequence[MemoryVerdict]) -> MemoryVerdict:
    """The verdict of a series: a failure beats an unknown, an unknown beats a fit."""
    order = {Status.DOES_NOT_FIT: 0, Status.UNKNOWN: 1, Status.FITS: 2}
    return min(verdicts, key=lambda verdict: order[verdict.status])


def memory_setting_gb(text: str | None) -> float | None:
    """`6GB` -> 6.0 (a `.wslconfig` memory value); `None` if it is not a size in GB or MB."""
    match = _SIZE.fullmatch(text or "")
    if match is None:
        return None
    factor = {"gb": 1.0, "mb": 1 / 1024}.get(match.group(2).lower())
    return None if factor is None else float(match.group(1)) * factor


# ---------------------------------------------------------------------------- parsing the host


def parse_free(text: str) -> VmMemory | None:
    """The output of `free -m` (MiB) as bytes; `None` if there is no `Mem:` row with a total."""
    columns: list[str] = []
    mem: dict[str, int] = {}
    swap: list[int] = []
    for line in text.splitlines():
        words = line.split()
        if not words:
            continue
        if words[0] == "total":
            columns = words
        elif words[0] == "Mem:" and all(word.isdecimal() for word in words[1:]):
            mem = {name: int(word) * MIB for name, word in zip(columns, words[1:], strict=False)}
        elif words[0] == "Swap:" and all(word.isdecimal() for word in words[1:]):
            swap = [int(word) * MIB for word in words[1:]]
    if "total" not in mem:
        return None
    return VmMemory(
        total_bytes=mem["total"],
        used_bytes=mem.get("used"),
        free_bytes=mem.get("free"),
        available_bytes=mem.get("available"),
        swap_used_bytes=swap[1] if len(swap) > 1 else None,
    )


def parse_size(text: str) -> int | None:
    """`1.5GiB` -> bytes; `None` if it is not a size."""
    match = _SIZE.fullmatch(text)
    factor = _UNITS.get(match.group(2).lower()) if match else None
    if match is None or factor is None:
        return None
    return int(float(match.group(1)) * factor)


def parse_docker_stats(text: str) -> dict[str, tuple[int | None, int | None]]:
    """`docker stats --format '{{json .}}'` lines as `{name: (usage, limit)}`."""
    found: dict[str, tuple[int | None, int | None]] = {}
    for line in text.splitlines():
        try:
            row = json.loads(line)
            name = str(row["Name"])
            usage, _, limit = str(row["MemUsage"]).partition("/")
        except (ValueError, KeyError, TypeError):
            continue
        found[name] = (parse_size(usage), parse_size(limit))
    return found


def parse_oom_flags(text: str) -> dict[str, bool | None]:
    """Lines of `docker inspect --format '{{.Name}} {{.State.OOMKilled}} {{.RestartCount}}'` as
    `{name: flag}`. Docker clears `OOMKilled` when the restart policy starts a killed container
    again, so a container that restarted and says `false` has an unknown flag, not a clean one.
    """
    flags: dict[str, bool | None] = {}
    for line in text.splitlines():
        words = line.split()
        if len(words) != 3 or words[1] not in ("true", "false") or not words[2].isdecimal():
            continue
        name = words[0].lstrip("/")
        if words[1] == "true":
            flags[name] = True
        else:
            flags[name] = None if int(words[2]) > 0 else False
    return flags


def windows_memory() -> tuple[float, float] | None:
    """Free physical memory (GB) and the commit fraction, from `GlobalMemoryStatusEx` (Q72).

    `None` on other systems or if the call fails.
    """
    if sys.platform != "win32":
        return None
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    status = MemoryStatus()
    status.dwLength = ctypes.sizeof(MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    limit = status.ullTotalPageFile
    if limit == 0:
        return None
    return status.ullAvailPhys / GIB, (limit - status.ullAvailPageFile) / limit


class SystemSnapshotSource:
    """The real machine, read-only: `wsl ... free -m`, `docker stats`, `docker inspect`, Windows."""

    def __init__(
        self,
        runner: CommandRunner = run_command,
        project: str | None = None,
        windows: Callable[[], tuple[float, float] | None] = windows_memory,
        vm_commands: Sequence[Sequence[str]] | None = None,
    ) -> None:
        self._runner = runner
        self._project = project
        self._windows = windows
        default = _WINDOWS_VM_FREE if sys.platform == "win32" else (["free", "-m"],)
        self._vm_commands = default if vm_commands is None else vm_commands

    def vm_memory(self) -> VmMemory | None:
        """The first answer with an `available` column; without one anywhere, the first answer
        (its totals go into the report, the verdict stays unknown)."""
        first: VmMemory | None = None
        for command in self._vm_commands:
            out = self._runner(command)
            parsed = parse_free(out) if out else None
            if parsed is not None and parsed.available_bytes is not None:
                return parsed
            first = first or parsed
        return first

    def containers(self) -> tuple[ContainerMemory, ...] | None:
        listed = self._runner(
            ["docker", "ps", "-a", "--format", "{{.Names}}", *self._project_filter()]
        )
        stats = self._runner(["docker", "stats", "--no-stream", "--format", "{{json .}}"])
        if listed is None and stats is None:
            return None
        names = listed.split() if listed else []
        usage = parse_docker_stats(stats or "")
        flags = self._oom_flags(names)
        if not names:
            names = sorted(usage)
        return tuple(
            ContainerMemory(name, *usage.get(name, (None, None)), flags.get(name)) for name in names
        )

    def windows_free_gb(self) -> float | None:
        reading = self._windows()
        return None if reading is None else reading[0]

    def commit_fraction(self) -> float | None:
        reading = self._windows()
        return None if reading is None else reading[1]

    def _project_filter(self) -> list[str]:
        if self._project is None:
            return []
        return ["--filter", f"label=com.docker.compose.project={self._project}"]

    def _oom_flags(self, names: Sequence[str]) -> dict[str, bool | None]:
        if not names:
            return {}
        out = self._runner(
            [
                "docker",
                "inspect",
                "--format",
                "{{.Name}} {{.State.OOMKilled}} {{.RestartCount}}",
                *names,
            ]
        )
        return parse_oom_flags(out or "")


# ---------------------------------------------------------------------------- load and sampling


class LoadDriver(Protocol):
    """A request with the real model that keeps the product busy while memory is sampled."""

    def start(self) -> None: ...

    def finished(self) -> bool: ...

    def outcome(self) -> str: ...

    def stop(self) -> None: ...


class ApiLoad:
    """One job-profile message to the API (the answer stream is read to its end)."""

    def __init__(
        self,
        api_url: str,
        timeout_s: float = LOAD_TIMEOUT_S,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._url = api_url.rstrip("/")
        self._timeout_s = timeout_s
        self._transport = transport
        self._thread = threading.Thread(target=self._send, daemon=True)
        self._outcome = "még nem indult"
        self._cancel = threading.Event()

    def start(self) -> None:
        self._outcome = "fut"
        self._thread.start()

    def finished(self) -> bool:
        return not self._thread.is_alive()

    def outcome(self) -> str:
        return self._outcome

    def stop(self) -> None:
        self._cancel.set()

    def _send(self) -> None:
        try:
            with httpx.Client(timeout=self._timeout_s, transport=self._transport) as client:
                created = client.post(f"{self._url}/v1/sessions")
                created.raise_for_status()
                session = created.json()["session_id"]
                with client.stream(
                    "POST",
                    f"{self._url}/v1/sessions/{session}/messages",
                    json={"message": LOAD_MESSAGE},
                ) as response:
                    response.raise_for_status()
                    for _ in response.iter_lines():
                        if self._cancel.is_set():
                            self._outcome = "leállítva"
                            return
            self._outcome = LOAD_DONE
        except (httpx.HTTPError, ValueError, KeyError) as error:
            self._outcome = f"hiba: {type(error).__name__}"


@dataclass(frozen=True)
class Measurement:
    after_start: MemorySnapshot
    samples: tuple[MemorySnapshot, ...]
    load_outcome: str
    stopped_by_guard: bool
    #: one more look when the load is over: an OOM in the last interval is not missed
    after_load: MemorySnapshot | None = None

    @property
    def snapshots(self) -> tuple[MemorySnapshot, ...]:
        last = () if self.after_load is None else (self.after_load,)
        return (self.after_start, *self.samples, *last)

    @property
    def load_ran(self) -> bool:
        """The load ran to its end and was sampled at least once (AC-9)."""
        return self.load_outcome == LOAD_DONE and bool(self.samples)


def measure(
    source: SnapshotSource,
    load: LoadDriver,
    *,
    interval_s: float = SAMPLE_INTERVAL_S,
    timeout_s: float = LOAD_TIMEOUT_S,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Measurement:
    """A snapshot after the full start, then one every `interval_s` while the load runs."""
    after_start = take_snapshot(source, "indítás után")
    samples: list[MemorySnapshot] = []
    stopped = False
    started = clock()
    load.start()
    while not load.finished() and clock() - started < timeout_s:
        sleep(interval_s)
        sample = take_snapshot(source, f"terhelés alatt {len(samples) + 1}")
        samples.append(sample)
        if not host_guard(sample):
            load.stop()
            stopped = True
            break
    if not load.finished() and not stopped:
        load.stop()
    after_load = take_snapshot(source, "terhelés után")
    return Measurement(after_start, tuple(samples), load.outcome(), stopped, after_load)


# ------------------------------------------------------------------------------------ the report


def _gib(value: int | float | None, unit: int = GIB) -> str:
    return "nincs adat" if value is None else f"{value / unit:.2f}"


def _vm_row(snapshot: MemorySnapshot) -> str:
    vm = snapshot.vm
    vm_cells = (
        [_gib(None)] * 4
        if vm is None
        else [
            _gib(vm.total_bytes),
            _gib(vm.used_bytes),
            _gib(vm.available_bytes),
            _gib(vm.swap_used_bytes),
        ]
    )
    cells = [
        snapshot.label,
        *vm_cells,
        "nincs adat" if snapshot.windows_free_gb is None else f"{snapshot.windows_free_gb:.2f}",
        "nincs adat" if snapshot.commit_fraction is None else f"{snapshot.commit_fraction:.1%}",
    ]
    return "| " + " | ".join(cells) + " |"


def _container_rows(snapshot: MemorySnapshot) -> list[str]:
    if snapshot.containers is None:
        return ["| nincs adat | | | |"]
    return [
        f"| {box.name} | {_gib(box.usage_bytes)} | {_gib(box.limit_bytes)} | "
        f"{'nincs adat' if box.oom_killed is None else ('igen' if box.oom_killed else 'nem')} |"
        for box in snapshot.containers
    ]


def render_report(
    profile: Mapping[str, Any], measurement: Measurement, verdict: MemoryVerdict
) -> str:
    """The text of `docs/measurements/memory-first-start.md` (headings as in its template)."""
    lines = [
        "# Az első teljes indítás memóriája (T-29, AC-9, AC-10)",
        "",
        f"**Mérve:** {measurement.after_start.taken_at} · "
        f"**Parancs:** `uv run poe measure-memory` · **Terhelés:** {measurement.load_outcome}",
        "",
        "## Hardverprofil",
        "",
        "```json",
        json.dumps(profile, ensure_ascii=False, indent=2, sort_keys=True),
        "```",
        "",
        "## VM és Windows",
        "",
        "| Pillanatkép | VM összes (GiB) | VM használt (GiB) | VM elérhető (GiB) | Cserehely (GiB) "
        "| Windows szabad (GB) | Commit |",
        "|---|---:|---:|---:|---:|---:|---:|",
        *(_vm_row(snapshot) for snapshot in measurement.snapshots),
        "",
        "## Konténerenkénti memória",
    ]
    for snapshot in measurement.snapshots:
        lines += [
            "",
            f"**{snapshot.label}**",
            "",
            "| Konténer | Használat (GiB) | Korlát (GiB) | OOM |",
            "|---|---:|---:|---|",
            *_container_rows(snapshot),
        ]
    lines += ["", "## Verdikt", "", verdict.message, ""]
    if measurement.stopped_by_guard:
        lines += [
            f"A terhelést a gazdagép memóriaőre leállította (Q72): {verdict.status.value}.",
            "",
        ]
    return "\n".join(lines)


def write_report(path: Path, text: str) -> None:
    """Write the report in one step, so a cut run never leaves half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_suffix(".tmp")
    staging.write_text(text, encoding="utf-8", newline="\n")
    staging.replace(path)


# ------------------------------------------------------------------------------ the command line


@dataclass(frozen=True)
class Tools:
    """What the command talks to; the tests replace all of it."""

    snapshots: SnapshotSource
    hardware: HardwareSource
    load: LoadDriver
    confirm: Callable[[str], bool]
    emit: Callable[[str], None] = print
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic


def _ask(question: str) -> bool:
    try:
        return input(question).strip().lower() in ("i", "igen", "y", "yes")
    except EOFError:
        return False


def run_measure_memory(settings: Settings, tools: Tools, *, report: Path, assume_yes: bool) -> int:
    estimate = format_duration(LOAD_ESTIMATE_S + SAMPLE_INTERVAL_S)
    tools.emit(f"A mérés becsült ideje: kb. {estimate} (valódi modellel, terhelés alatt).")
    if (
        settings.llm_backend == "ollama"
        and not assume_yes
        and not tools.confirm("Indulhat? [i/N] ")
    ):
        tools.emit("Megszakítva, semmi nem íródott.")
        return EXIT_STOPPED
    try:
        with RunLock.for_settings(settings, "measure-memory"):
            return _measure_and_write(settings, tools, report)
    except AlreadyRunning as error:
        tools.emit(str(error))
        return EXIT_STOPPED


def _measure_and_write(settings: Settings, tools: Tools, report: Path) -> int:
    first = take_snapshot(tools.snapshots, "indulás előtti őr")
    if not host_guard(first):
        tools.emit(
            "A gazdagép memóriaőre nem engedi a mérést: legalább 1,5 GB szabad memória és 90% "
            "alatti commit kell (STATUS Q72). Semmi nem íródott."
        )
        return EXIT_STOPPED
    profile = hardware_profile(tools.hardware, settings)
    model = profile["model"]
    if settings.llm_backend == "ollama" and (
        model["digest"] is None or model["digest"] != model["pinned_digest"]
    ):
        tools.emit(
            "A futó modell digestje nem olvasható, vagy nem a rögzített (várt: "
            f"{model['pinned_digest']}, kapott: {model['digest'] or 'nincs adat'}); a mérés így "
            "nem volna megismételhető. Indítsd a stacket a compose.dev.yaml-lel is, hogy az "
            "Ollama a 127.0.0.1:11434 címen elérhető legyen. Semmi nem íródott."
        )
        return EXIT_STOPPED
    measurement = measure(tools.snapshots, tools.load, sleep=tools.sleep, clock=tools.clock)
    raised = (memory_setting_gb(profile["wsl"]["memory"]) or 0.0) >= WSL_RAISED_MEMORY_GB
    verdicts = [
        evaluate_memory(snap, use_mmap=settings.use_mmap is True, wsl_memory_raised=raised)
        for snap in measurement.snapshots
    ]
    if not measurement.stopped_by_guard and not measurement.load_ran:
        unread = (
            f"a terhelés alatti memória (a terhelés: {measurement.load_outcome}, "
            f"minta: {len(measurement.samples)})"
        )
        verdicts.append(MemoryVerdict(Status.UNKNOWN, (), (unread,), Action.NONE))
    verdict = worst_verdict(verdicts)
    write_report(report, render_report(profile, measurement, verdict))
    tools.emit(f"Jelentés: {report}\n{verdict.message}")
    if measurement.stopped_by_guard:
        return EXIT_STOPPED
    return EXIT_OK if measurement.load_ran else EXIT_FAILED


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="measure-memory", description=__doc__)
    parser.add_argument("--yes", action="store_true", help="ne kérdezzen indulás előtt")
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--project", default=None, help="a compose-projekt neve (szűrés)")
    args = parser.parse_args(argv)
    try:
        settings = Settings.from_env({**_STACK_ENV, **os.environ})
    except ConfigError as error:
        print(f"Hibás beállítás: {error}", file=sys.stderr)
        return EXIT_STOPPED
    tools = Tools(
        snapshots=SystemSnapshotSource(project=args.project),
        hardware=SystemHardwareSource(settings),
        load=ApiLoad(args.api_url),
        confirm=_ask,
    )
    return run_measure_memory(settings, tools, report=args.report, assume_yes=args.yes)


if __name__ == "__main__":
    sys.exit(main())
