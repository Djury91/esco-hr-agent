"""The command line of the measurements: `uv run poe calibrate` (T-37).

Like `measure-memory`, the command measures the real stack: unless the environment says
otherwise, the settings are those of a real-model run (`LLM_BACKEND=ollama`, `APP_MODE=normal`).
The exit code is 0 after a written result, 1 if the measurement failed, 2 if it did not start or
had to stop (a Hungarian message, never a traceback).
"""

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from esco_hr_agent.config import ConfigError, Settings
from esco_hr_agent.llm.ollama import OllamaBackend
from esco_hr_agent.loadtest.calibrate import EXIT_STOPPED, Tools, run_calibrate
from esco_hr_agent.loadtest.hardware import SystemHardwareSource
from esco_hr_agent.loadtest.memory import windows_memory
from esco_hr_agent.loadtest.runguard import HostMemory
from esco_hr_agent.retrieval.embedder import INGEST_THREADS, OnnxE5Embedder
from esco_hr_agent.retrieval.model_files import verify_model_files

_STACK_ENV = {"LLM_BACKEND": "ollama", "APP_MODE": "normal"}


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


def main(argv: Sequence[str] | None = None, *, env: Mapping[str, str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="loadtest", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("calibrate", help="prefill, decode és beágyazás sebességének mérése")
    parser.parse_args(argv)
    try:
        settings = Settings.from_env({**_STACK_ENV, **(os.environ if env is None else env)})
    except ConfigError as error:
        print(f"Hibás beállítás: {error}", file=sys.stderr)
        return EXIT_STOPPED
    try:
        return run_calibrate(settings, build_tools(settings))
    except KeyboardInterrupt:
        print("A mérés megszakadt (Ctrl+C); a korábbi eredmény változatlan.", file=sys.stderr)
        return EXIT_STOPPED


if __name__ == "__main__":
    sys.exit(main())
