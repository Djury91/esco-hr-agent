"""The command line of the extraction: `uv run poe warm-cache` (T-37).

Like the other measurement commands it runs the real stack unless the environment says otherwise
(`LLM_BACKEND=ollama`, `APP_MODE=normal`); the `warm-cache` compose service sets the same. The exit
code is 0 when every demo CV is stored (or the run skipped itself), 1 if a CV failed, 2 if the run
did not start (a Hungarian message, never a traceback), 130 after Ctrl+C: the CVs that were done
are in the cache, so the same command goes on with the next one.

One real-model run at a time (STATUS Q116): where the host tools are installed the run takes the
run lock. The `api` image has no `psutil`, so there `loadtest.runguard` cannot be imported and the
service runs without it; the compose ordering is the guard there.
"""

import argparse
import os
import sqlite3
import sys
from collections.abc import Callable, Mapping, Sequence

from esco_hr_agent.config import ConfigError, Settings
from esco_hr_agent.extraction.cache import create_cache
from esco_hr_agent.extraction.warm import EXIT_STOPPED, Tools, run_warm_cache
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.llm.factory import create_llm
from esco_hr_agent.llm.ollama import OllamaBackend

EXIT_INTERRUPTED = 130
_STACK_ENV = {"LLM_BACKEND": "ollama", "APP_MODE": "normal"}
_RESUME_HINT = "Megszakítva. A kész CV-k a gyorsítótárban vannak: futtasd újra a parancsot."

Build = Callable[..., Tools]


def build_tools(settings: Settings, emit: Callable[[str], None] = print) -> Tools:
    """The client, the cache and the readiness check of the configured backend.

    The real backend is ready after `warm_up`: the installed model has the configured digest and
    answers a short call. The mock backends are always ready.
    """
    backend = create_llm(settings)

    async def ready() -> str | None:
        if isinstance(backend, OllamaBackend):
            await backend.warm_up()
            return backend.not_ready_reason()
        return None

    return Tools(LLMClient(backend), create_cache(settings), ready, emit)


def _locked(settings: Settings, run: Callable[[], int]) -> int:
    try:
        from esco_hr_agent.loadtest.runguard import AlreadyRunning, RunLock
    except ImportError as error:
        if error.name != "psutil":  # only the missing host tools may drop the lock; a bug may not
            raise
        return run()
    try:
        with RunLock.for_settings(settings, "warm-cache"):
            return run()
    except AlreadyRunning as error:
        print(error)
        return EXIT_STOPPED


def _run(settings: Settings, build: Build) -> int:
    try:
        tools = build(settings)
    except (OSError, sqlite3.Error) as error:
        print(f"A gyorsítótár vagy a modell nem készíthető elő: {error}", file=sys.stderr)
        return EXIT_STOPPED
    return run_warm_cache(settings, tools)


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    build: Build = build_tools,
) -> int:
    parser = argparse.ArgumentParser(prog="extraction", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("warm-cache", help="a bemutató CV-k készségeinek kinyerése a gyorsítótárba")
    parser.parse_args(argv)
    try:
        settings = Settings.from_env({**_STACK_ENV, **(os.environ if env is None else env)})
    except ConfigError as error:
        print(f"Hibás beállítás: {error}", file=sys.stderr)
        return EXIT_STOPPED
    try:
        return _locked(settings, lambda: _run(settings, build))
    except KeyboardInterrupt:
        print(_RESUME_HINT, file=sys.stderr)
        return EXIT_INTERRUPTED


if __name__ == "__main__":
    sys.exit(main())
