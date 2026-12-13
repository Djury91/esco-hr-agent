"""Command line of the ingestion pipeline: `uv run poe ingest <command>`.

Commands: `fetch` downloads the pinned ESCO release into the raw folder (resumable, about 28
minutes for the full release at 6 parallel requests), `check` verifies a raw folder offline and
writes nothing. The exit code is 0 on success, 1 if concepts failed or a check failed, and 2 if
the run had to stop. Later stages (T-09, T-13) add their commands here.
"""

import argparse
import asyncio
import os
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import httpx

from esco_hr_agent.config import ConfigError, Settings
from esco_hr_agent.esco import fetch

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_STOPPED = 2
EXIT_INTERRUPTED = 130

_STOP_HINT = (
    "Leállítás: Ctrl+C abban a konzolban, ahol a parancs fut. Windowson a `uv run` megszakítása "
    "nem állítja le a gyerekfolyamatot."
)


def _release(text: str) -> str:
    if not fetch.is_release(text):
        raise argparse.ArgumentTypeError(f"a kiadás alakja v1.2.1, nem {text!r}")
    return text


def _positive(text: str) -> int:
    if not text.isdecimal() or int(text) < 1:
        raise argparse.ArgumentTypeError(f"legalább 1 kell, nem {text!r}")
    return int(text)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ingest", description="Az ESCO-adat betöltése.")
    commands = parser.add_subparsers(dest="command", required=True)
    fetch_cmd = commands.add_parser(
        "fetch", help="a rögzített ESCO-kiadás letöltése", epilog=_STOP_HINT
    )
    fetch_cmd.add_argument(
        "--limit", type=_positive, help="csak N foglalkozás és N készség (próba)"
    )
    fetch_cmd.add_argument(
        "--concurrency",
        type=int,
        default=fetch.MAX_CONCURRENCY,
        choices=range(1, fetch.MAX_CONCURRENCY + 1),
        metavar=f"1..{fetch.MAX_CONCURRENCY}",
        help="párhuzamos kérések száma",
    )
    check_cmd = commands.add_parser("check", help="a nyers mappa ellenőrzése, hálózat nélkül")
    for command in (fetch_cmd, check_cmd):
        command.add_argument("--release", type=_release, default=fetch.DEFAULT_RELEASE)
        command.add_argument("--out", type=Path, help="nyers mappa (alapból DATA_DIR/raw/esco/…)")
    return parser


def _default_out(release: str) -> Path:
    return Settings.from_env(os.environ).data_dir / "raw" / "esco" / release


def _print_progress(progress: fetch.Progress) -> None:
    finished = progress.fetched + progress.failed
    rate = progress.fetched / progress.elapsed_s if progress.elapsed_s > 0 else 0.0
    eta = f"{(progress.todo - finished) / rate / 60:.1f} perc" if rate > 0 else "?"
    print(
        f"[{time.strftime('%H:%M:%S')}] {finished}/{progress.todo} "
        f"(letöltve {progress.fetched}, hibás {progress.failed}) {rate:.2f} fogalom/s, "
        f"kérés {progress.requests}, hiba {progress.errors}, hátralévő idő {eta}",
        flush=True,
    )


def _print_report(report: fetch.FetchReport, limit: int | None) -> None:
    print(
        f"Összesen az API szerint: {report.totals}; kiválasztva: {report.selected}; "
        f"már megvolt: {report.skipped}; most letöltve: {report.fetched}; "
        f"hibás: {len(report.failed)}; kérés: {report.requests}, hiba: {report.errors}, "
        f"újrapróbálás: {report.retries}; törölt maradék ideiglenes fájl: "
        f"{report.stale_temp_files_removed}; idő: {report.seconds:.1f} s"
    )
    for failed in report.failed:
        print(f"HIBÁS  {failed.kind}  {failed.uri}  {failed.error}")
    if report.failed:
        print("Futtasd újra ugyanazt a parancsot: csak a hiányzó fogalmakat tölti le.")
    if limit is not None:
        print("A --limit csak mintát tölt le, ezért az `ingest check` hiányosnak fogja jelezni.")


def _run_fetch(args: argparse.Namespace, client: httpx.AsyncClient | None) -> int:
    out: Path = args.out or _default_out(args.release)
    print(f"Letöltés: {args.release} -> {out}\n{_STOP_HINT}", flush=True)
    report = asyncio.run(
        fetch.fetch_release(
            out,
            release=args.release,
            concurrency=args.concurrency,
            limit=args.limit,
            client=client,
            on_progress=_print_progress,
        )
    )
    _print_report(report, args.limit)
    return EXIT_OK if report.ok else EXIT_FAILED


def _run_check(args: argparse.Namespace) -> int:
    out: Path = args.out or _default_out(args.release)
    results = fetch.run_checks(out, args.release)
    width = max(len(result.name) for result in results)
    for result in results:
        print(f"{'PASS' if result.ok else 'FAIL'}  {result.name:<{width}}  {result.detail}")
    return EXIT_OK if all(result.ok for result in results) else EXIT_FAILED


def _tolerate_any_character() -> None:
    """Never let a console without Hungarian letters turn a message into a traceback."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="replace")


def main(argv: Sequence[str] | None = None, *, client: httpx.AsyncClient | None = None) -> int:
    """Run one command; `client` lets tests serve the ESCO API from memory."""
    _tolerate_any_character()
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "fetch":
            return _run_fetch(args, client)
        return _run_check(args)
    except (fetch.FetchError, ConfigError) as exc:
        print(f"HIBA: {exc}", file=sys.stderr)
        return EXIT_STOPPED
    except KeyboardInterrupt:
        print("Megszakítva. A következő futás onnan folytatja.", file=sys.stderr)
        return EXIT_INTERRUPTED


if __name__ == "__main__":
    sys.exit(main())
