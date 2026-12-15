"""The command line of the measurements: `poe calibrate` (T-37), `poe loadtest` (T-45) and the
matrix, the report and the switches of the load test (T-46).

Like `measure-memory`, the commands measure the real stack: unless the environment says
otherwise, the settings are those of a real-model run (`LLM_BACKEND=ollama`, `APP_MODE=normal`).
`run` is the load client: it calls a running API (`--base-url`), whatever backend that one has,
and writes the records of the run under `data/index/loadtest/<run id>/`.
`run` goes in resumable parts (`runguard.ResumableRun`): the same command with the same `--run-id`
continues with the next request. A real-model part ends before `--part-seconds` (default 540) are
over; then the exit code is 3 and the command is to be run again.
`matrix` runs the rows of DESIGN 16.1, `report` writes `docs/measurements/loadtest.md`, `switches`
prints the proposal of the two open switches (it changes no setting).
The exit code is 0 after a written result, 1 if the measurement failed, 2 if it did not start or
had to stop (a Hungarian message, never a traceback), 3 after a part of a run that is not finished.
"""

import argparse
import asyncio
import datetime as dt
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from esco_hr_agent.config import ConfigError, Settings
from esco_hr_agent.esco.catalogue import Catalogue, CatalogueError
from esco_hr_agent.esco.fetch import DEFAULT_RELEASE
from esco_hr_agent.ingest.pipeline import CATALOGUE_FILE
from esco_hr_agent.llm.ollama import OllamaBackend, calibration_path
from esco_hr_agent.loadtest.calibrate import EXIT_STOPPED, Tools, run_calibrate
from esco_hr_agent.loadtest.client import LoadClient
from esco_hr_agent.loadtest.estimate import Calibration, CalibrationUnavailable, load_calibration
from esco_hr_agent.loadtest.hardware import (
    HardwareSource,
    SystemHardwareSource,
    hardware_profile,
)
from esco_hr_agent.loadtest.jobtexts import BUILT_IN_SEEDS, OccupationSeed, occupation_seeds
from esco_hr_agent.loadtest.matrix import (
    DEFAULT_PART_SECONDS,
    MEMORY_FILE,
    MatrixRun,
    MemorySampler,
    find_row,
    first_requests,
    plan_fingerprint,
    plan_text,
    run_resumable,
    stack_problems,
)
from esco_hr_agent.loadtest.memory import SnapshotSource, SystemSnapshotSource, windows_memory
from esco_hr_agent.loadtest.metrics import render, summarise
from esco_hr_agent.loadtest.mix import SHARES, route_counts
from esco_hr_agent.loadtest.report import (
    DEFAULT_REPORT,
    build_report,
    load_runs,
    switches_text,
    write_report,
)
from esco_hr_agent.loadtest.runguard import (
    AlreadyRunning,
    HostMemory,
    ProfileChanged,
    RunLock,
    RunStateError,
    format_duration,
    host_guard,
)
from esco_hr_agent.loadtest.stack import ollama_cache_ram, stack_settings
from esco_hr_agent.retrieval.embedder import INGEST_THREADS, OnnxE5Embedder
from esco_hr_agent.retrieval.model_files import verify_model_files
from esco_hr_agent.samples import default_samples_dir, load_samples, read_sample_text

_STACK_ENV = {"LLM_BACKEND": "ollama", "APP_MODE": "normal"}
DEFAULT_BASE_URL = "http://127.0.0.1:8000"
MOCK_REQUESTS = 200
REAL_REQUESTS = 50
#: the weighted mean of one request on the reference machine, extraction cache off (DESIGN 9.2)
REAL_SECONDS_PER_REQUEST = 179.0
MOCK_TIMEOUT_S = 120.0
REAL_TIMEOUT_S = 900.0
#: a part of a run ended on time; the same command goes on
EXIT_PART = 3
APPROVAL_NOTE = "automatikus, a kliensé (auto_steps: approve:client); a kiszolgáló ellenőrzi"
#: the lock of one run in its own folder, a mock run's too (STATUS Q158)
RUN_LOCK = "run.lock"


@dataclass(frozen=True)
class WindowsHost:
    """The two numbers of the host guard; `None` where they cannot be read."""

    windows_free_gb: float | None
    commit_fraction: float | None


def current_host() -> HostMemory:
    reading = windows_memory()
    return WindowsHost(None, None) if reading is None else WindowsHost(*reading)


def _load_embedder(settings: Settings) -> OnnxE5Embedder:
    """The embedder as the ingest runs it (8 threads): `embed_dps` is the speed of the ingest."""
    verify_model_files(settings.data_dir)
    return OnnxE5Embedder.from_files(settings.data_dir, threads=INGEST_THREADS)


def build_tools(settings: Settings) -> Tools:
    return Tools(
        backend=OllamaBackend(settings),
        embedder=lambda: _load_embedder(settings),
        hardware=SystemHardwareSource(settings),
        host=current_host,
    )


# ------------------------------------------------------------------------------- the load client


@dataclass(frozen=True)
class RunOptions:
    base_url: str
    requests: int | None
    concurrency: int
    seed: int
    timeout_s: float | None
    run_id: str
    seconds_per_request: float
    #: the time one part of a real-model run may take; `None` is the default of the backend
    part_seconds: float | None = None
    #: the row of the matrix this run belongs to (T-46); `None` for a free `run`
    matrix: MatrixRun | None = None


def _seeds(settings: Settings) -> tuple[OccupationSeed, ...]:
    """The Hungarian ESCO descriptions if the catalogue is there, else the built-in texts."""
    try:
        with Catalogue.open(
            settings.data_dir / "index" / CATALOGUE_FILE, expected_release=DEFAULT_RELEASE
        ) as catalogue:
            return occupation_seeds(catalogue) or BUILT_IN_SEEDS
    except CatalogueError:
        return BUILT_IN_SEEDS


async def _ready(http: httpx.AsyncClient) -> dict[str, Any] | None:
    """What `/ready` says; `None` (and a message) if the API is not there or not ready."""
    try:
        response = await http.get("/ready")
    except httpx.HTTPError:
        print(
            "Az API nem érhető el: indítsd el, vagy add meg a --base-url értéket.", file=sys.stderr
        )
        return None
    try:
        report: dict[str, Any] = response.json()
    except ValueError:
        print("Az API válasza a /ready címen nem értelmezhető.", file=sys.stderr)
        return None
    if response.status_code != 200 or not report.get("ready"):
        print("Az API nem áll készen: " + "; ".join(report.get("reasons", [])), file=sys.stderr)
        return None
    return report


def _estimate(count: int, mock: bool, seconds_each: float) -> str:
    if mock:
        return "mock háttér: a futás percekig tart"
    return (
        f"becsült idő: {format_duration(count * seconds_each)} "
        "(a valódi modell a kéréseket egyesével dolgozza fel)"
    )


def _write_json(path: Path, document: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")


def _matrix_problems(run: MatrixRun | None, mock: bool, stack: Mapping[str, Any]) -> list[str]:
    """What stops a matrix run from starting: the wrong backend, or a stack whose settings are
    not those of the row (read from the stack, never from this process: STATUS Q146)."""
    if run is None:
        return []
    found: list[str] = []
    if run.mock != mock:
        found.append(
            f"a háttér {'mock' if mock else 'valódi'}, a(z) {run.run_id} futáshoz "
            f"{'mock' if run.mock else 'valódi'} kell"
        )
    if not run.mock:
        found += stack_problems(run, stack)
    return found


def _part_seconds(options: RunOptions, mock: bool) -> float | None:
    """The budget of one part: given, or 540 s for a real model, none for a mock; 0 is none."""
    given = options.part_seconds
    if given is None:
        return None if mock else DEFAULT_PART_SECONDS
    return given if given > 0 else None


def _same_run(document: Mapping[str, Any], options: RunOptions, count: int) -> bool:
    """A run is continued only with the options it started with (the requests would differ)."""
    saved = document.get("options")
    matrix = document.get("matrix")
    return (
        document.get("seed") == options.seed
        and isinstance(saved, Mapping)
        and saved.get("requests") == count
        and saved.get("concurrency") == options.concurrency
        and (matrix is None) == (options.matrix is None)
    )


def _resume_problems(
    document: Mapping[str, Any],
    options: RunOptions,
    count: int,
    stack: Mapping[str, Any],
    plan: Mapping[str, Any],
) -> list[str]:
    """Why a run cannot go on: other options, other planned requests or another stack."""
    problems: list[str] = []
    if not _same_run(document, options, count):
        problems.append("mag, kérésszám, párhuzamosság vagy mátrix-sor")
    saved_plan = document.get("plan")
    if not isinstance(saved_plan, Mapping) or saved_plan.get("sha256") != plan["sha256"]:
        problems.append("a kérések szövege vagy CV-i (a katalógus vagy a minták változtak)")
    saved_stack = document.get("stack")
    before = saved_stack if isinstance(saved_stack, Mapping) else {}
    for key in sorted(before.keys() | stack.keys()):
        if before.get(key) != stack.get(key):
            problems.append(f"{key.upper()}: {before.get(key)!r} -> {stack.get(key)!r}")
    return problems


def _read_document(path: Path) -> dict[str, Any] | None:
    try:
        document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return document


async def load_run(
    http: httpx.AsyncClient,
    settings: Settings,
    options: RunOptions,
    hardware: HardwareSource,
    memory: SnapshotSource | None = None,
    cache_ram: Callable[[], int | None] | None = None,
) -> int:
    """The whole run over `http`: the checks, the records, the summary; the exit code.

    The run is resumable: the same `run_id` continues with the next request. `memory` is where
    the snapshots of a real-model run come from (T-46); a mock run takes none. `cache_ram` reads
    `LLAMA_ARG_CACHE_RAM` of the Ollama container (`None`: not read; STATUS Q146).
    """
    ready = await _ready(http)
    if ready is None:
        return EXIT_STOPPED
    mock = ready.get("mock") is True  # an unknown backend is treated as a real one
    stack = stack_settings(ready, None if mock or cache_ram is None else cache_ram())
    problems = _matrix_problems(options.matrix, mock, stack)
    if problems:
        print("A mátrix futása nem indul: " + "; ".join(problems), file=sys.stderr)
        return EXIT_STOPPED
    count = options.requests or (MOCK_REQUESTS if mock else REAL_REQUESTS)
    samples_dir = default_samples_dir()
    samples = load_samples(samples_dir)
    total = options.matrix.total if options.matrix else count
    planned = first_requests(count, total, options.seed, seeds=_seeds(settings), samples=samples)
    plan = plan_fingerprint(planned)
    client = LoadClient(
        http,
        {sample.cv_id: read_sample_text(samples_dir, sample) for sample in samples},
        timeout_s=options.timeout_s or (MOCK_TIMEOUT_S if mock else REAL_TIMEOUT_S),
    )
    lock = RunLock(settings.data_dir / "index" / "run.lock", options.run_id, real_model=not mock)
    directory = settings.data_dir / "index" / "loadtest" / options.run_id
    # one process at a time on a run, a mock run too: two clients on one folder wrote the same
    # requests twice (T-47, T1-c8; STATUS Q158)
    folder_lock = RunLock(directory / RUN_LOCK, options.run_id, real_model=True)
    with lock, folder_lock:
        directory.mkdir(parents=True, exist_ok=True)
        profile = hardware_profile(hardware, settings)
        document = _read_document(directory / "run.json")
        refused = (
            [] if document is None else _resume_problems(document, options, count, stack, plan)
        )
        if refused:
            print(
                f"A(z) {options.run_id} futás másik beállításokkal indult ({'; '.join(refused)}): "
                "ugyanazzal a paranccsal és stackkel folytatható, vagy adj új --run-id értéket.",
                file=sys.stderr,
            )
            return EXIT_STOPPED
        run_document = _run_document(options, ready, count, profile, document, stack, plan)
        print(
            f"{options.run_id}: {count} kérés, {options.concurrency} párhuzamos; "
            f"{_estimate(count, mock, options.seconds_per_request)}"
        )
        try:
            outcome = await run_resumable(
                client,
                planned,
                directory=directory,
                run_id=options.run_id,
                profile=profile,
                concurrency=options.concurrency,
                seconds_per_request=options.seconds_per_request,
                guard=None if mock else lambda: host_guard(current_host()),
                part_seconds=_part_seconds(options, mock),
                emit=_quiet if mock else print,
                memory=_sampler(memory, directory) if not mock else None,
                on_start=lambda: _write_json(directory / "run.json", run_document),
            )
        except (ProfileChanged, RunStateError, ValueError) as error:
            print(error, file=sys.stderr)
            return EXIT_STOPPED
        summary = summarise(outcome.records, wall_s=outcome.wall_s, mock=mock)
        _write_json(directory / "summary.json", summary.to_json())
    print(render(summary))
    if outcome.stopped_reason is not None:
        print(f"A futás leállt: {outcome.stopped_reason}", file=sys.stderr)
        return EXIT_STOPPED
    if outcome.part_ended:
        print(
            f"A rész véget ért, {outcome.remaining} kérés hátra: futtasd ugyanazt a parancsot "
            f"(--run-id {options.run_id}), és a következő kéréssel folytatja.",
            file=sys.stderr,
        )
        return EXIT_PART
    return 0


def _quiet(_message: str) -> None:
    """A mock run prints no line per request."""


def _sampler(source: SnapshotSource | None, directory: Path) -> MemorySampler | None:
    return None if source is None else MemorySampler(source, directory / MEMORY_FILE)


def _run_document(
    options: RunOptions,
    ready: Mapping[str, Any],
    count: int,
    profile: Mapping[str, Any],
    earlier: Mapping[str, Any] | None,
    stack: Mapping[str, Any],
    plan: Mapping[str, Any],
) -> dict[str, Any]:
    now = dt.datetime.now(dt.UTC).isoformat()
    parts = [*earlier.get("parts", [])] if earlier is not None else []
    document: dict[str, Any] = {
        "run_id": options.run_id,
        "started_at": earlier["started_at"] if earlier is not None else now,
        "parts": [*parts, now],
        "base_url": options.base_url,
        "seed": options.seed,
        "options": {
            "requests": count,
            "concurrency": options.concurrency,
            "timeout_s": options.timeout_s,
        },
        "mix": {"shares": dict(SHARES), "counts": route_counts(count), "approvals": APPROVAL_NOTE},
        "server": dict(ready),
        "stack": dict(stack),
        "plan": dict(plan),
        "hardware_profile": dict(profile),
    }
    if options.matrix is not None:
        run = options.matrix
        document["matrix"] = {
            "row": run.row,
            "run_id": run.run_id,
            "mix_total": run.total,
        }
    return document


async def _connected_run(settings: Settings, options: RunOptions) -> int:
    async with httpx.AsyncClient(
        base_url=options.base_url, timeout=httpx.Timeout(None, connect=10.0)
    ) as http:
        return await load_run(
            http,
            settings,
            options,
            SystemHardwareSource(settings),
            SystemSnapshotSource(),
            cache_ram=ollama_cache_ram,
        )


def run_loadtest(settings: Settings, options: RunOptions) -> int:
    """Run the load client against a running API; the exit codes are those of `calibrate`."""
    try:
        return asyncio.run(_connected_run(settings, options))
    except AlreadyRunning as error:
        print(error, file=sys.stderr)
        return EXIT_STOPPED


def _run_options(args: argparse.Namespace) -> RunOptions:
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%d-%H%M%S")
    return RunOptions(
        base_url=args.base_url,
        requests=args.requests,
        concurrency=args.concurrency,
        seed=args.seed,
        timeout_s=args.timeout,
        run_id=args.run_id or f"loadtest-{stamp}",
        seconds_per_request=args.seconds_per_request,
    )


def _at_least_one(text: str) -> int:
    """A whole number of at least 1; anything else is a message of argparse, not a traceback."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"egész szám kell, nem {text!r}") from None
    if value < 1:
        raise argparse.ArgumentTypeError(f"legalább 1 kell, nem {value}")
    return value


def _positive_seconds(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"szám kell, nem {text!r}") from None
    if not value > 0:
        raise argparse.ArgumentTypeError(f"pozitív szám kell, nem {text}")
    return value


def _seconds_or_zero(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"szám kell, nem {text!r}") from None
    if not value >= 0:
        raise argparse.ArgumentTypeError(f"legalább 0 kell, nem {text}")
    return value


def _add_run_parser(commands: Any) -> None:
    run = commands.add_parser("run", help="a rögzített keverék futtatása egy működő API-n")
    run.add_argument("--base-url", default=DEFAULT_BASE_URL, help="az API címe")
    run.add_argument(
        "--requests", type=_at_least_one, help="a kérések száma (mock: 200, valódi: 50)"
    )
    run.add_argument("--concurrency", type=_at_least_one, default=1, help="egyszerre futó kérések")
    run.add_argument("--seed", type=int, default=1, help="a keverék sorrendjét döntő mag")
    run.add_argument("--timeout", type=_positive_seconds, help="egy kérés időkorlátja másodpercben")
    run.add_argument("--run-id", help="a futás azonosítója (alapérték: időbélyeg)")
    run.add_argument(
        "--seconds-per-request",
        type=_positive_seconds,
        default=REAL_SECONDS_PER_REQUEST,
        help="az indulás előtti becsléshez, valódi modellnél",
    )


# ------------------------------------------------------------------ the matrix, report, switches


def _matrix_options(args: argparse.Namespace, run: MatrixRun) -> RunOptions:
    return RunOptions(
        base_url=args.base_url,
        requests=run.requests,
        concurrency=run.concurrency,
        seed=args.seed,
        timeout_s=args.timeout,
        run_id=run.run_id,
        seconds_per_request=run.seconds_per_request,
        part_seconds=args.part_seconds,
        matrix=run,
    )


def run_matrix(settings: Settings, args: argparse.Namespace) -> int:
    """Print the matrix, or run one row of it (every run of the row, in order, resumably)."""
    if args.row is None:
        print(plan_text())
        return 0
    row = find_row(args.row)
    if row is None:
        print(
            f"Ismeretlen mátrix-sor: {args.row}. A sorok: T1, T3, T4, T5, T6, T7.", file=sys.stderr
        )
        return EXIT_STOPPED
    print(f"{row.row}: {row.title}; becsült idő: {format_duration(row.estimated_seconds)}")
    for run in row.runs:
        code = run_loadtest(settings, _matrix_options(args, run))
        if code != 0:
            return code
    return 0


def _runs_root(settings: Settings, args: argparse.Namespace) -> Path:
    return args.root or settings.data_dir / "index" / "loadtest"


def _loaded(settings: Settings, args: argparse.Namespace) -> dict[str, Any]:
    """The runs of the matrix on disk; a folder that is not its run is named and left out."""
    skipped: list[str] = []
    runs = load_runs(_runs_root(settings, args), skipped)
    for run_id in skipped:
        print(
            f"A(z) {run_id} mappa nem a mátrix {run_id} futása (a run.json-ja mást mond): kimarad.",
            file=sys.stderr,
        )
    return runs


def run_report(settings: Settings, args: argparse.Namespace) -> int:
    """Write the report from the runs on disk; nothing is written if there is no run."""
    runs = _loaded(settings, args)
    if not runs:
        print(
            "Nincs futás a mappában, a jelentés nem készült el. Semmi nem íródott.", file=sys.stderr
        )
        return EXIT_STOPPED
    try:
        calibration: Calibration | CalibrationUnavailable = load_calibration(
            calibration_path(settings)
        )
    except CalibrationUnavailable as unavailable:
        calibration = unavailable
    write_report(args.output, build_report(runs, calibration, now=dt.datetime.now(dt.UTC)))
    print(f"Jelentés: {args.output} ({len(runs)} futás)")
    return 0


def run_switches(settings: Settings, args: argparse.Namespace) -> int:
    """Print the proposal of the two switches; no setting is changed."""
    runs = _loaded(settings, args)
    if not runs:
        print("Nincs futás a mappában, nincs miből dönteni.", file=sys.stderr)
        return EXIT_STOPPED
    print(switches_text(runs))
    return 0


def _add_matrix_parsers(commands: Any) -> None:
    matrix = commands.add_parser(
        "matrix", help="a terheléses mátrix kiírása, vagy egy sora futtatása"
    )
    matrix.add_argument("row", nargs="?", help="a sor (T1, T3, T4, T5, T6, T7); nélküle a terv")
    matrix.add_argument("--base-url", default=DEFAULT_BASE_URL, help="az API címe")
    matrix.add_argument("--seed", type=int, default=1, help="a keverék sorrendjét döntő mag")
    matrix.add_argument(
        "--timeout", type=_positive_seconds, help="egy kérés időkorlátja másodpercben"
    )
    matrix.add_argument(
        "--part-seconds",
        type=_seconds_or_zero,
        help="egy rész legfeljebb ennyi másodpercig tart (valódi: 540; 0: korlát nélkül)",
    )
    report = commands.add_parser("report", help="a jelentés megírása a futásokból")
    report.add_argument("--root", type=Path, help="a futások mappája (alap: data/index/loadtest)")
    report.add_argument("--output", type=Path, default=DEFAULT_REPORT, help="a jelentés helye")
    switches = commands.add_parser("switches", help="a két kapcsoló javaslata a mérésekből")
    switches.add_argument("--root", type=Path, help="a futások mappája (alap: data/index/loadtest)")


def _dispatch(settings: Settings, args: argparse.Namespace) -> int:
    if args.command == "run":
        return run_loadtest(settings, _run_options(args))
    if args.command == "matrix":
        return run_matrix(settings, args)
    if args.command == "report":
        return run_report(settings, args)
    if args.command == "switches":
        return run_switches(settings, args)
    return run_calibrate(settings, build_tools(settings))


def main(argv: Sequence[str] | None = None, *, env: Mapping[str, str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="loadtest", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("calibrate", help="prefill, decode és beágyazás sebességének mérése")
    _add_run_parser(commands)
    _add_matrix_parsers(commands)
    args = parser.parse_args(argv)
    try:
        settings = Settings.from_env({**_STACK_ENV, **(os.environ if env is None else env)})
    except ConfigError as error:
        print(f"Hibás beállítás: {error}", file=sys.stderr)
        return EXIT_STOPPED
    try:
        return _dispatch(settings, args)
    except KeyboardInterrupt:
        print("A mérés megszakadt (Ctrl+C); a korábbi eredmény változatlan.", file=sys.stderr)
        return EXIT_STOPPED


if __name__ == "__main__":
    sys.exit(main())
