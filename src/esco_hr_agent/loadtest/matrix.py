"""The run matrix of the load test and its resumable engine (DESIGN 16.1, STATUS Q141; T-46).

`MATRIX` is the table of DESIGN 16.1 without the optional T2: the runs T1, T3 to T7 and the two
controls K1 (before T6) and K2 (after T7), each with its request count, concurrency, the settings of
the stack it needs and the time it is expected to take. The controls run the same 10 requests on the
stack of T3: the switches are set against them, never against T3, because the speed of the machine
moves from run to run (STATUS Q159).
A real run is long (50 requests take about 2.5 hours), so it goes in parts: `run_resumable` works
the requests off through `runguard.ResumableRun`, one JSONL line per finished request, and a part
ends before the time budget is over. The same command continues with the next request; a request
that finished is never repeated, one that was cut off runs again.

Up to `concurrency` requests are in flight at once: a new one starts as soon as any of them ends
(STATUS Q146, F6), but never more than `LOOKAHEAD * concurrency` past the oldest one not yet
written. A request is written when it and all before it are finished, so a hard cut leaves at most
`LOOKAHEAD * concurrency - 1` finished requests to repeat; a part that ends on time loses none.

The same 10 requests: K1, T6, T7 and K2 are the first 10 of the 50 of T3 (same seed, same mix,
same texts), so that their times and speeds can be set against each other. `plan_fingerprint` is
the hash of what was sent, and `comparable` checks it. The settings a row needs are checked
against the stack (`stack_problems`, read by `stack.py`), never against the environment of the
client.
"""

import asyncio
import dataclasses
import hashlib
import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal

from esco_hr_agent.loadtest.client import LoadClient
from esco_hr_agent.loadtest.jobtexts import BUILT_IN_SEEDS, OccupationSeed
from esco_hr_agent.loadtest.memory import (
    ContainerMemory,
    MemorySnapshot,
    SnapshotSource,
    VmMemory,
    take_snapshot,
)
from esco_hr_agent.loadtest.metrics import StageRecord, TraceSummary
from esco_hr_agent.loadtest.mix import PlannedRequest, build_requests
from esco_hr_agent.loadtest.runguard import GUARD_STOP_REASON, ResumableRun, format_duration
from esco_hr_agent.samples import Sample

#: the weighted mean of one request on the reference machine, extraction cache off (DESIGN 9.2)
SECONDS_UNCACHED: Final = 179.0
#: the same with the extraction cache on (DESIGN 16.4, O1)
SECONDS_CACHED: Final = 38.0
MIX_TOTAL: Final = 50
SAME_REQUESTS: Final = 10
PART_STOP_REASON: Final = "a rész időkerete elfogyott"
#: a real-model part is shorter than this (CLAUDE.md: foreground runs under 10 minutes)
DEFAULT_PART_SECONDS: Final = 540.0
MEMORY_INTERVAL_S: Final = 30.0
MEMORY_FILE: Final = "memory.jsonl"
REQUESTS_FILE: Final = "requests.jsonl"
#: how many windows of `concurrency` requests may run ahead of the oldest one not yet written
LOOKAHEAD: Final = 2

Cache = Literal["on", "off"]


@dataclass(frozen=True)
class MatrixRun:
    """One run of the matrix: what to send, and the settings of the stack it needs.

    `mix_total` is the size of the mix the requests are the first `requests` of (T6, T7: the 50 of
    T3). `None` for the settings the run does not care about (a mock run).
    """

    run_id: str
    row: str
    requests: int
    concurrency: int
    mock: bool
    seconds_per_request: float
    baseline: str | None = None
    mix_total: int | None = None
    extraction_cache: Cache | None = None
    cache_ram: int | None = None
    mmap: bool | None = None

    @property
    def total(self) -> int:
        """The size of the mix this run takes its requests from."""
        return self.mix_total or self.requests

    @property
    def estimated_seconds(self) -> float:
        return self.requests * self.seconds_per_request


@dataclass(frozen=True)
class MatrixRow:
    row: str
    title: str
    purpose: str
    runs: tuple[MatrixRun, ...]

    @property
    def requests(self) -> int:
        return sum(run.requests for run in self.runs)

    @property
    def estimated_seconds(self) -> float:
        return sum(run.estimated_seconds for run in self.runs)


def _real(
    row: str, run_id: str, requests: int, concurrency: int, cache: Cache, **changes: Any
) -> MatrixRun:
    uncached = cache == "off"
    values: dict[str, Any] = {
        "seconds_per_request": SECONDS_UNCACHED if uncached else SECONDS_CACHED,
        "extraction_cache": cache,
        "cache_ram": 0,
        "mmap": False,
        **changes,
    }
    return MatrixRun(run_id, row, requests=requests, concurrency=concurrency, mock=False, **values)


def _mock(run_id: str, concurrency: int) -> MatrixRun:
    return MatrixRun(
        run_id,
        "T1",
        requests=200,
        concurrency=concurrency,
        mock=True,
        seconds_per_request=0.0,
    )


MATRIX: Final[tuple[MatrixRow, ...]] = (
    MatrixRow(
        "T1",
        "Mock LLM, 200 kérés, párhuzamosság 1, 2, 4, 8",
        "a gráf, a keresés és az API saját költsége, LLM nélkül",
        tuple(_mock(f"T1-c{c}", c) for c in (1, 2, 4, 8)),
    ),
    MatrixRow(
        "T3",
        "Valódi LLM, kinyerési gyorsítótár nélkül, 50 kérés, 1",
        "valós késleltetés útvonalanként, a legrosszabb eset",
        (_real("T3", "T3", 50, 1, "off"),),
    ),
    MatrixRow(
        "T4",
        "Valódi LLM, gyorsítótárral, 50 kérés, 1",
        "az O1 optimalizáció hatása (STATUS Q82)",
        (_real("T4", "T4", 50, 1, "on", baseline="T3"),),
    ),
    MatrixRow(
        "T5",
        "Valódi LLM, gyorsítótárral, 2 x 20 kérés, párhuzamosság 2 és 4",
        "sorban állás; várható, hogy az átvitel nem nő",
        (
            _real("T5", "T5-c2", 20, 2, "on", baseline="T4"),
            _real("T5", "T5-c4", 20, 4, "on", baseline="T4"),
        ),
    ),
    MatrixRow(
        "K1",
        "Kontroll a T6 előtt: a T3 stackje, a T3 ugyanazon 10 kérése, 1",
        "a kapcsolók szomszédos alapvonala: a gép sebessége futásról futásra változik (Q159)",
        (_real("K1", "K1", SAME_REQUESTS, 1, "off", baseline="T3", mix_total=MIX_TOTAL),),
    ),
    MatrixRow(
        "T6",
        "Valódi LLM, LLAMA_ARG_CACHE_RAM=1024, 10 kérés, 1 (a T3 ugyanazon 10 kérése)",
        "az O2 hatása (STATUS Q73)",
        (
            _real(
                "T6",
                "T6",
                SAME_REQUESTS,
                1,
                "off",
                baseline="T3",
                mix_total=MIX_TOTAL,
                cache_ram=1024,
            ),
        ),
    ),
    MatrixRow(
        "T7",
        "Valódi LLM, use_mmap: true, 10 kérés, 1 (ugyanazon a 10 kérésen)",
        "memória és sebesség (STATUS Q76)",
        (
            _real(
                "T7", "T7", SAME_REQUESTS, 1, "off", baseline="T3", mix_total=MIX_TOTAL, mmap=True
            ),
        ),
    ),
    MatrixRow(
        "K2",
        "Kontroll a T7 után: a T3 stackje, a T3 ugyanazon 10 kérése, 1",
        "a kapcsolók szomszédos alapvonala, a K1 párja (STATUS Q159)",
        (_real("K2", "K2", SAME_REQUESTS, 1, "off", baseline="T3", mix_total=MIX_TOTAL),),
    ),
)


def row_of(run: MatrixRun) -> MatrixRow:
    return next(row for row in MATRIX if row.row == run.row)


def all_runs() -> tuple[MatrixRun, ...]:
    return tuple(run for row in MATRIX for run in row.runs)


def find_row(row_id: str) -> MatrixRow | None:
    return next((row for row in MATRIX if row.row == row_id.upper()), None)


def real_request_total() -> int:
    """The requests the real model answers in the whole matrix (DESIGN 16.1: 180, with the two
    controls of STATUS Q159)."""
    return sum(run.requests for run in all_runs() if not run.mock)


def real_estimated_seconds() -> float:
    return sum(run.estimated_seconds for run in all_runs() if not run.mock)


def plan_text() -> str:
    """The matrix as Hungarian text, with the estimated time of every row (before any run)."""
    lines = ["A terheléses mátrix (DESIGN 16.1):"]
    for row in MATRIX:
        when = "percek" if row.estimated_seconds == 0 else format_duration(row.estimated_seconds)
        lines.append(f"  {row.row}: {row.title}; {row.requests} kérés; becsült idő: {when}")
    lines.append(
        f"A valódi modell összesen {real_request_total()} kérés, becsült idő: "
        f"{format_duration(real_estimated_seconds())}."
    )
    return "\n".join(lines)


# --------------------------------------------------------------------------- the requests and rules


def first_requests(
    count: int,
    total: int,
    seed: int,
    *,
    seeds: Sequence[OccupationSeed] = BUILT_IN_SEEDS,
    samples: Sequence[Sample] | None = None,
) -> tuple[PlannedRequest, ...]:
    """The first `count` requests of the mix of `total`: the same sequence for the same seed."""
    return build_requests(total, seed, seeds=seeds, samples=samples)[:count]


def planned_requests(
    run: MatrixRun,
    seed: int,
    *,
    seeds: Sequence[OccupationSeed] = BUILT_IN_SEEDS,
    samples: Sequence[Sample] | None = None,
) -> tuple[PlannedRequest, ...]:
    return first_requests(run.requests, run.total, seed, seeds=seeds, samples=samples)


def stack_problems(run: MatrixRun, stack: Mapping[str, Any] | None) -> list[str]:
    """What differs between the settings of the stack and what the run needs (empty: fine).

    `stack` is what `stack.stack_settings` read from the stack; a setting it does not have could
    not be read, which is a problem too, never a pass. `use_mmap` `None` means the API does not
    send it, and Ollama's CPU default (off, DESIGN 13) holds.
    """
    if run.mock:
        return []
    found = stack or {}
    problems: list[str] = []
    if run.extraction_cache is not None:
        problems += _differs(
            "EXTRACTION_CACHE", found, "extraction_cache", run.extraction_cache, "a /ready"
        )
    if run.cache_ram is not None:
        problems += _differs(
            "LLAMA_ARG_CACHE_RAM", found, "llama_arg_cache_ram", run.cache_ram, "az Ollama-konténer"
        )
    if run.mmap is not None:
        if "use_mmap" not in found:
            problems.append("USE_MMAP: nem olvasható (a /ready nem mondja meg)")
        elif (found["use_mmap"] is True) != run.mmap:
            problems.append(f"USE_MMAP: a stacké {found['use_mmap']!r}, a futáshoz {run.mmap} kell")
    return problems


def _differs(
    name: str, stack: Mapping[str, Any], key: str, needed: object, where: str
) -> list[str]:
    if key not in stack:
        return [f"{name}: nem olvasható ({where} nem mondja meg)"]
    if stack[key] != needed:
        return [f"{name}: a stacké {stack[key]!r}, a futáshoz {needed!r} kell"]
    return []


def plan_sha256(planned: Sequence[PlannedRequest]) -> str:
    """The hash of the requests as they are sent: index, route, text, CVs and approval."""
    rows = [
        [request.index, request.route, request.message, list(request.cv_ids), request.auto_approve]
        for request in planned
    ]
    text = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def plan_fingerprint(planned: Sequence[PlannedRequest]) -> dict[str, Any]:
    """The hash of all the planned requests and of their first `SAME_REQUESTS` (T6, T7)."""
    return {
        "sha256": plan_sha256(planned),
        "head_sha256": plan_sha256(planned[:SAME_REQUESTS]),
        "head": SAME_REQUESTS,
    }


def comparable(
    first: Mapping[str, Any],
    second: Mapping[str, Any],
    first_records: Sequence[StageRecord],
    second_records: Sequence[StageRecord],
) -> bool:
    """True if two runs answered the same requests: the same seed and mix, the same planned
    requests by their fingerprint (the second may be the first ten of the first), and the same
    index and route for every request of the second run. A run without a fingerprint is never
    comparable: what it sent cannot be shown."""
    if first.get("seed") != second.get("seed"):
        return False
    if _mix_total(first) != _mix_total(second):
        return False
    ours, theirs = first.get("plan"), second.get("plan")
    if not isinstance(ours, Mapping) or not isinstance(theirs, Mapping):
        return False
    if theirs.get("sha256") not in (ours.get("sha256"), ours.get("head_sha256")):
        return False
    routes = {(record.index, record.route) for record in first_records}
    return all((record.index, record.route) in routes for record in second_records)


def _mix_total(document: Mapping[str, Any]) -> object:
    matrix = document.get("matrix")
    if isinstance(matrix, Mapping) and "mix_total" in matrix:
        return matrix["mix_total"]
    options = document.get("options")
    return options.get("requests") if isinstance(options, Mapping) else None


# ------------------------------------------------------------------------------- the record files


def stage_record_from_json(data: Mapping[str, Any]) -> StageRecord:
    """The inverse of `StageRecord.to_json`."""
    trace = data["trace"]
    return StageRecord(
        index=int(data["index"]),
        route=str(data["route"]),
        stage=data["stage"],
        status=data["status"],
        started_at=float(data["started_at"]),
        elapsed_ms=float(data["elapsed_ms"]),
        first_content_ms=data["first_content_ms"],
        http_status=data["http_status"],
        error=data["error"],
        segments=int(data["segments"]),
        auto_steps=tuple(data["auto_steps"]),
        trace=None if trace is None else TraceSummary(**trace),
    )


def read_records(path: Path) -> list[StageRecord]:
    """The records of a `requests.jsonl`; an empty list if the file is not there."""
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [stage_record_from_json(json.loads(line)) for line in lines if line.strip()]


def request_seconds(records: Sequence[StageRecord]) -> dict[int, float]:
    """The server time of every request that went through (all its stages, in seconds).

    A request with a failed stage has no time: failures are counted, not timed.
    """
    totals: dict[int, float] = {}
    failed: set[int] = set()
    for record in records:
        if record.status == "error":
            failed.add(record.index)
        totals[record.index] = totals.get(record.index, 0.0) + record.elapsed_ms / 1000
    return {index: total for index, total in totals.items() if index not in failed}


def _state_lines(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _finished(state: Path) -> list[dict[str, Any]]:
    """The finished items of a state file, each once: if two processes wrote the same request,
    the first line counts (STATUS Q146, F9)."""
    seen: set[str] = set()
    found: list[dict[str, Any]] = []
    for line in _state_lines(state):
        if line.get("kind") != "item" or str(line.get("item")) in seen:
            continue
        seen.add(str(line.get("item")))
        found.append(line)
    return found


def _write_requests(path: Path, state: Path) -> None:
    """`requests.jsonl` as the state file says: a request the state lost is not in it."""
    lines = [
        json.dumps(record, ensure_ascii=False) + "\n"
        for item in _finished(state)
        for record in item["result"]
    ]
    staging = path.with_name(f"{path.name}.tmp")
    staging.write_text("".join(lines), encoding="utf-8", newline="\n")
    staging.replace(path)


# ----------------------------------------------------------------------------------- the memory


def snapshot_from_json(data: Mapping[str, Any]) -> MemorySnapshot:
    vm, containers = data["vm"], data["containers"]
    return MemorySnapshot(
        label=data["label"],
        taken_at=data["taken_at"],
        vm=None if vm is None else VmMemory(**vm),
        containers=None if containers is None else tuple(ContainerMemory(**c) for c in containers),
        windows_free_gb=data["windows_free_gb"],
        commit_fraction=data["commit_fraction"],
    )


def read_snapshots(path: Path) -> list[MemorySnapshot]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [snapshot_from_json(json.loads(line)) for line in lines if line.strip()]


class MemorySampler:
    """A memory snapshot of the stack into `memory.jsonl` at most every `interval_s` seconds."""

    def __init__(
        self,
        source: SnapshotSource,
        path: Path,
        *,
        interval_s: float = MEMORY_INTERVAL_S,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._source = source
        self._path = path
        self._interval_s = interval_s
        self._clock = clock
        self._last: float | None = None

    def sample(self, label: str, *, force: bool = False) -> None:
        now = self._clock()
        if not force and self._last is not None and now - self._last < self._interval_s:
            return
        self._last = now
        snapshot = take_snapshot(self._source, label)
        with self._path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(dataclasses.asdict(snapshot), ensure_ascii=False) + "\n")


# ----------------------------------------------------------------------------------- the engine


class _StopError(Exception):
    """The window may start no request: the memory guard or the time of the part says so."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class _Window:
    """Up to `concurrency` requests in flight; they finish into a result, read in order.

    A new request starts whenever one in flight ends (not only when the oldest is read), so a
    slow request does not lower the concurrency; at most `LOOKAHEAD * concurrency` requests run
    ahead of the oldest one not read yet. `finished` gets the own time of every request that
    ended, for the time budget of the part.
    """

    def __init__(
        self,
        client: LoadClient,
        pending: Sequence[PlannedRequest],
        concurrency: int,
        stop_reason: Callable[[int], str | None],
        *,
        finished: Callable[[float], None] | None = None,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._client = client
        self._pending = list(pending)
        self._position = {str(planned.index): n for n, planned in enumerate(self._pending)}
        self._concurrency = concurrency
        self._stop_reason = stop_reason
        self._finished = finished
        self._clock = clock
        self._tasks: dict[str, asyncio.Task[list[StageRecord]]] = {}
        self._next = 0
        self._oldest = 0
        self._stopped: str | None = None

    def _running(self) -> list[asyncio.Task[list[StageRecord]]]:
        return [task for task in self._tasks.values() if not task.done()]

    def _fill(self) -> None:
        """Start requests while a slot is free, the window allows it and nothing says stop."""
        while (
            self._stopped is None
            and self._next < len(self._pending)
            and self._next < self._oldest + LOOKAHEAD * self._concurrency
            and len(self._running()) < self._concurrency
        ):
            reason = self._stop_reason(self._next)
            if reason is not None:
                self._stopped = reason
                return
            planned = self._pending[self._next]
            task = asyncio.ensure_future(self._timed(planned))
            task.add_done_callback(self._ended)
            self._tasks[str(planned.index)] = task
            self._next += 1

    def _ended(self, task: asyncio.Task[list[StageRecord]]) -> None:
        if not task.cancelled():
            self._fill()

    async def _timed(self, planned: PlannedRequest) -> list[StageRecord]:
        began = self._clock()
        records = await self._client.run_request(planned)
        if self._finished is not None:
            self._finished(self._clock() - began)
        return records

    async def records_of(self, item: str) -> list[StageRecord]:
        self._oldest = self._position[item]
        self._fill()
        while item not in self._tasks:
            running = self._running()
            if self._stopped is not None or not running:
                raise _StopError(self._stopped or GUARD_STOP_REASON)
            await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
            self._fill()
        return await self._tasks[item]

    async def cancel(self) -> None:
        tasks = [task for task in self._tasks.values() if not task.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


@dataclass(frozen=True)
class Outcome:
    """What one call of `run_resumable` did. `part_ended` is a stop for time, not for a fault."""

    records: tuple[StageRecord, ...]
    wall_s: float
    stopped_reason: str | None
    part_ended: bool
    remaining: int


class _PartClock:
    """The time budget of one part: a request is not started if it would not end inside it."""

    def __init__(
        self,
        budget_s: float | None,
        expected_s: float,
        clock: Callable[[], float],
    ) -> None:
        self._budget_s = budget_s
        self._expected_s = expected_s
        self._clock = clock
        self._began = clock()
        self._finished: list[float] = []

    def finished(self, seconds: float) -> None:
        self._finished.append(seconds)

    def over(self, started_in_part: int) -> bool:
        if self._budget_s is None or started_in_part == 0:
            return False
        each = sum(self._finished) / len(self._finished) if self._finished else self._expected_s
        return self._clock() - self._began + each > self._budget_s


async def run_resumable(
    client: LoadClient,
    planned: Sequence[PlannedRequest],
    *,
    directory: Path,
    run_id: str,
    profile: Mapping[str, Any],
    concurrency: int,
    seconds_per_request: float,
    guard: Callable[[], bool] | None,
    part_seconds: float | None,
    emit: Callable[[str], None],
    memory: MemorySampler | None = None,
    clock: Callable[[], float] = time.perf_counter,
    on_start: Callable[[], None] | None = None,
) -> Outcome:
    """Work the requests off through a `ResumableRun`; the files stay consistent at any cut.

    `ResumableRun` raises `ProfileChanged` or `RunStateError` while it is built, before any work;
    `on_start` is called only after that (the caller writes its `run.json` there, STATUS Q146).
    """
    if concurrency < 1:
        raise ValueError("the concurrency must be at least 1")
    state = ResumableRun(
        run_id,
        [str(request.index) for request in planned],
        directory=directory,
        profile=profile,
        seconds_per_item=seconds_per_request,
        emit=emit,
        clock=clock,
    )
    if on_start is not None:
        on_start()
    requests_path = directory / REQUESTS_FILE
    _write_requests(requests_path, state.path)
    waiting = set(state.pending())
    part = _PartClock(part_seconds, seconds_per_request, clock)
    window = _Window(
        client,
        [request for request in planned if str(request.index) in waiting],
        concurrency,
        lambda started: _stop_reason(guard, part, started),
        finished=part.finished,
        clock=clock,
    )
    if memory is not None:
        memory.sample("a rész indulása", force=True)
    loop = asyncio.get_running_loop()

    def work(item: str) -> list[dict[str, Any]]:
        records = asyncio.run_coroutine_threadsafe(window.records_of(item), loop).result()
        lines = [record.to_json() for record in records]
        with requests_path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.writelines(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)
        if memory is not None:
            memory.sample(f"{item}. kérés után")
        return lines

    stopped: str | None = None
    try:
        summary = await asyncio.to_thread(state.run, work, guard)
        stopped = summary.stopped_reason
    except _StopError as stop:
        stopped = stop.reason
    finally:
        await window.cancel()
    finished = _finished(state.path)
    return Outcome(
        records=tuple(read_records(requests_path)),
        wall_s=sum(float(item["seconds"]) for item in finished),
        stopped_reason=None if stopped == PART_STOP_REASON else stopped,
        part_ended=stopped == PART_STOP_REASON,
        remaining=len(state.pending()),
    )


def _stop_reason(guard: Callable[[], bool] | None, part: _PartClock, started: int) -> str | None:
    if guard is not None and not guard():
        return GUARD_STOP_REASON
    if part.over(started):
        return PART_STOP_REASON
    return None
