"""The command line of the measurements: `poe calibrate` (T-37) and `poe loadtest` (T-45).

Like `measure-memory`, the commands measure the real stack: unless the environment says
otherwise, the settings are those of a real-model run (`LLM_BACKEND=ollama`, `APP_MODE=normal`).
`run` is the load client: it calls a running API (`--base-url`), whatever backend that one has,
and writes the records of the run under `data/index/loadtest/<run id>/`.
The exit code is 0 after a written result, 1 if the measurement failed, 2 if it did not start or
had to stop (a Hungarian message, never a traceback).
"""

import argparse
import asyncio
import datetime as dt
import json
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from esco_hr_agent.config import ConfigError, Settings
from esco_hr_agent.esco.catalogue import Catalogue, CatalogueError
from esco_hr_agent.esco.fetch import DEFAULT_RELEASE
from esco_hr_agent.ingest.pipeline import CATALOGUE_FILE
from esco_hr_agent.llm.ollama import OllamaBackend
from esco_hr_agent.loadtest.calibrate import EXIT_STOPPED, Tools, run_calibrate
from esco_hr_agent.loadtest.client import LoadClient, run_load
from esco_hr_agent.loadtest.hardware import (
    HardwareSource,
    SystemHardwareSource,
    hardware_profile,
)
from esco_hr_agent.loadtest.jobtexts import BUILT_IN_SEEDS, OccupationSeed, occupation_seeds
from esco_hr_agent.loadtest.memory import windows_memory
from esco_hr_agent.loadtest.metrics import StageRecord, render, summarise
from esco_hr_agent.loadtest.mix import SHARES, build_requests, route_counts
from esco_hr_agent.loadtest.runguard import (
    GUARD_STOP_REASON,
    AlreadyRunning,
    HostMemory,
    RunLock,
    format_duration,
    host_guard,
)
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
APPROVAL_NOTE = "automatikus, a kliensé (auto_steps: approve:client); a kiszolgáló ellenőrzi"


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


async def load_run(
    http: httpx.AsyncClient, settings: Settings, options: RunOptions, hardware: HardwareSource
) -> int:
    """The whole run over `http`: the checks, the records, the summary; the exit code."""
    ready = await _ready(http)
    if ready is None:
        return EXIT_STOPPED
    mock = ready.get("mock") is True  # an unknown backend is treated as a real one
    count = options.requests or (MOCK_REQUESTS if mock else REAL_REQUESTS)
    samples_dir = default_samples_dir()
    samples = load_samples(samples_dir)
    planned = build_requests(count, options.seed, seeds=_seeds(settings), samples=samples)
    client = LoadClient(
        http,
        {sample.cv_id: read_sample_text(samples_dir, sample) for sample in samples},
        timeout_s=options.timeout_s or (MOCK_TIMEOUT_S if mock else REAL_TIMEOUT_S),
    )
    lock = RunLock(settings.data_dir / "index" / "run.lock", options.run_id, real_model=not mock)
    with lock:
        directory = settings.data_dir / "index" / "loadtest" / options.run_id
        directory.mkdir(parents=True, exist_ok=True)
        profile = hardware_profile(hardware, settings)
        _write_json(directory / "run.json", _run_document(options, ready, count, profile))
        print(
            f"{options.run_id}: {count} kérés, {options.concurrency} párhuzamos; "
            f"{_estimate(count, mock, options.seconds_per_request)}"
        )
        with (directory / "requests.jsonl").open("w", encoding="utf-8") as lines:

            def keep(record: StageRecord) -> None:
                lines.write(json.dumps(record.to_json(), ensure_ascii=False) + "\n")
                lines.flush()

            result = await run_load(
                client,
                planned,
                concurrency=options.concurrency,
                sink=keep,
                guard=None if mock else lambda: host_guard(current_host()),
                stop_reason=GUARD_STOP_REASON,
            )
    summary = summarise(result.records, wall_s=result.wall_s, mock=mock)
    _write_json(directory / "summary.json", summary.to_json())
    print(render(summary))
    if result.stopped_reason is not None:
        print(f"A futás leállt: {result.stopped_reason}", file=sys.stderr)
        return EXIT_STOPPED
    return 0


def _run_document(
    options: RunOptions, ready: Mapping[str, Any], count: int, profile: Mapping[str, Any]
) -> dict[str, Any]:
    return {
        "run_id": options.run_id,
        "started_at": dt.datetime.now(dt.UTC).isoformat(),
        "base_url": options.base_url,
        "seed": options.seed,
        "options": {
            "requests": count,
            "concurrency": options.concurrency,
            "timeout_s": options.timeout_s,
        },
        "mix": {"shares": dict(SHARES), "counts": route_counts(count), "approvals": APPROVAL_NOTE},
        "server": dict(ready),
        "hardware_profile": dict(profile),
    }


async def _connected_run(settings: Settings, options: RunOptions) -> int:
    async with httpx.AsyncClient(
        base_url=options.base_url, timeout=httpx.Timeout(None, connect=10.0)
    ) as http:
        return await load_run(http, settings, options, SystemHardwareSource(settings))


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


def _add_run_parser(commands: Any) -> None:
    run = commands.add_parser("run", help="a rögzített keverék futtatása egy működő API-n")
    run.add_argument("--base-url", default=DEFAULT_BASE_URL, help="az API címe")
    run.add_argument("--requests", type=int, help="a kérések száma (mock: 200, valódi: 50)")
    run.add_argument("--concurrency", type=int, default=1, help="egyszerre futó kérések")
    run.add_argument("--seed", type=int, default=1, help="a keverék sorrendjét döntő mag")
    run.add_argument("--timeout", type=float, help="egy kérés időkorlátja másodpercben")
    run.add_argument("--run-id", help="a futás azonosítója (alapérték: időbélyeg)")
    run.add_argument(
        "--seconds-per-request",
        type=float,
        default=REAL_SECONDS_PER_REQUEST,
        help="az indulás előtti becsléshez, valódi modellnél",
    )


def main(argv: Sequence[str] | None = None, *, env: Mapping[str, str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="loadtest", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("calibrate", help="prefill, decode és beágyazás sebességének mérése")
    _add_run_parser(commands)
    args = parser.parse_args(argv)
    try:
        settings = Settings.from_env({**_STACK_ENV, **(os.environ if env is None else env)})
    except ConfigError as error:
        print(f"Hibás beállítás: {error}", file=sys.stderr)
        return EXIT_STOPPED
    try:
        if args.command == "run":
            return run_loadtest(settings, _run_options(args))
        return run_calibrate(settings, build_tools(settings))
    except KeyboardInterrupt:
        print("A mérés megszakadt (Ctrl+C); a korábbi eredmény változatlan.", file=sys.stderr)
        return EXIT_STOPPED


if __name__ == "__main__":
    sys.exit(main())
