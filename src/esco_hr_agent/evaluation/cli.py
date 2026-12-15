"""The command line of the evaluation: `uv run poe eval --run base-1 --categories A,B` (T-40).

The command is a client: it needs the API of the stack to be running (`API_URL`, default
`http://127.0.0.1:8000`; with the real model the stack of `compose.yaml` and `compose.dev.yaml`),
and the extraction cache of that server must be off (`EXTRACTION_CACHE=off`, DESIGN 15.3). The
backend is declared with `--backend`: `ollama` (a real measurement, one run at a time), `mock` (the
pipeline against a server with the mock model: marked "NEM mérés") or `oracle` (the gold answers,
no server). The exit code is 0 when the part is done, 1 when the API cut a question (run again), 2
when the run did not start or had to stop (a Hungarian message, never a traceback).
"""

import argparse
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Final, get_args

from esco_hr_agent.config import ConfigError, Settings
from esco_hr_agent.evaluation.client import EvalClient
from esco_hr_agent.evaluation.oracle import OracleClient
from esco_hr_agent.evaluation.questions import (
    ROOT,
    QuestionSetError,
    load_eval_cvs,
    load_gold_skills,
    load_questions,
)
from esco_hr_agent.evaluation.records import Backend
from esco_hr_agent.evaluation.runner import (
    EXIT_STOPPED,
    EvalConfig,
    EvalTools,
    QuestionBackend,
    parse_categories,
    run_eval,
)
from esco_hr_agent.loadtest.cli import current_host
from esco_hr_agent.loadtest.hardware import SystemHardwareSource, hardware_profile
from esco_hr_agent.ui.client import ApiClient, default_base_url
from esco_hr_agent.ui.errors import ApiError

RESULTS_DIR: Final = ROOT / "eval" / "results"
STACK_ENV: Final[dict[Backend, dict[str, str]]] = {
    "ollama": {"LLM_BACKEND": "ollama", "APP_MODE": "normal"},
    "mock": {"LLM_BACKEND": "mock", "APP_MODE": "loadtest"},
    "oracle": {"LLM_BACKEND": "mock", "APP_MODE": "loadtest"},
}
ALWAYS_ENV: Final = {"EXTRACTION_CACHE": "off"}


def ready_problem(ready: Mapping[str, Any], backend: Backend) -> str | None:
    """Why the server cannot be used for this backend, in Hungarian; `None` if it can."""
    if ready.get("ready") is not True:
        return "Az API nem kész: " + "; ".join(str(r) for r in ready.get("reasons", ()))
    if ready.get("mock") is not (backend == "mock"):
        return (
            f"A --backend {backend} nem egyezik az API háttérével "
            f"(mock: {ready.get('mock')}): a futás nem indul."
        )
    return None


def _api_tools(
    settings: Settings, backend: Backend, base_url: str
) -> tuple[QuestionBackend, Callable[[], Mapping[str, Any]]]:
    """The client over the API and the function of the profile, or an `ApiError` if it is down."""
    api = ApiClient(base_url)
    problem = ready_problem(api.ready(), backend)
    if problem is not None:
        raise ApiError("unavailable", problem)
    source = SystemHardwareSource(settings)

    def profile() -> dict[str, Any]:
        return {**hardware_profile(source, settings), "api": {"model": api.ready().get("model")}}

    return EvalClient(api, load_gold_skills(), source=backend), profile


def _oracle_profile() -> dict[str, Any]:
    """The oracle runs on no machine and no model: nothing of a profile can change."""
    return {"backend": "oracle"}


def build_tools(settings: Settings, backend: Backend, base_url: str) -> EvalTools:
    """Everything the runner needs: the questions, the CV texts and the backend."""
    questions = load_questions()
    cvs = {cv.cv_id: cv.path.read_text(encoding="utf-8") for cv in load_eval_cvs()}
    if backend == "oracle":
        answerer: QuestionBackend = OracleClient(load_gold_skills())
        profile: Callable[[], Mapping[str, Any]] = _oracle_profile
    else:
        answerer, profile = _api_tools(settings, backend, base_url)
    today: date = datetime.now().astimezone().date()
    return EvalTools(
        backend=answerer,
        questions=questions,
        cvs=cvs,
        profile=profile,
        host=current_host,
        today=lambda: today,
        now=lambda: datetime.now(UTC).isoformat(timespec="seconds"),
    )


def _arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="eval", description=__doc__)
    parser.add_argument("--run", required=True, help="a futás azonosítója, pl. base-1")
    parser.add_argument(
        "--categories", default="", help="vesszővel elválasztott kategóriák, pl. A,B"
    )
    parser.add_argument("--backend", choices=get_args(Backend), default="ollama")
    parser.add_argument("--base-url", default=None, help="az API címe (alapértelmezés: API_URL)")
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None, *, env: Mapping[str, str] | None = None) -> int:
    args = _arguments(argv)
    backend: Backend = args.backend
    try:
        categories = parse_categories(args.categories) if args.categories else ()
        values = {**(os.environ if env is None else env), **STACK_ENV[backend], **ALWAYS_ENV}
        settings = Settings.from_env(values)
        tools = build_tools(settings, backend, args.base_url or default_base_url())
        config = EvalConfig(args.run, backend, args.results_dir, categories)
        return run_eval(config, settings, tools)
    except (ValueError, ConfigError, QuestionSetError) as error:
        print(f"Hibás beállítás vagy kérdéskészlet: {error}", file=sys.stderr)
    except ApiError as error:
        print(f"Az API nem használható: {error.message}", file=sys.stderr)
    except KeyboardInterrupt:
        print(
            "A futás megszakadt (Ctrl+C); a folytatás kihagyja a kész kérdéseket.", file=sys.stderr
        )
    return EXIT_STOPPED


if __name__ == "__main__":
    sys.exit(main())
