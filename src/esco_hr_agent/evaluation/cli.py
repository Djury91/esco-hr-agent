"""The command line of the evaluation: `uv run poe eval --run base-1 --categories A,B` (T-40).

The command is a client: it needs the API of the stack to be running (`API_URL`, default
`http://127.0.0.1:8000`; with the real model the stack of `compose.yaml` and `compose.dev.yaml`),
and the extraction cache of that server must be off (`EXTRACTION_CACHE=off`, DESIGN 15.3). The
backend is declared with `--backend`: `ollama` (a real measurement, one run at a time), `mock` (the
pipeline against a server with the mock model: marked "NEM mérés") or `oracle` (the gold answers,
no server). The exit code is 0 when the part is done, 1 when the API cut a question (run again), 2
when the run did not start or had to stop (a Hungarian message, never a traceback).

`eval report --run-set base --runs base-1,base-2,base-3 [--baseline-run ID]` measures the raw
results of the runs and writes `eval/results/<run set>/report.md` (T-41).

`eval retrieval` (`uv run poe eval-retrieval`, T-42) measures the retrieval layer on the held-out
half of the R1 benchmarks without a model: it needs the embedder file, the index files and Qdrant
(`compose.dev.yaml` opens it on `127.0.0.1:6333`) and writes `eval/results/retrieval/report.md`.

`eval plan` prints the runs, their parts and the estimates; `eval status` prints where the runs in
`eval/results/` stand, whether the oracle gate is open, and the next command (T-44).
"""

import argparse
import os
import re
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Final, get_args

from esco_hr_agent.config import ConfigError, Settings
from esco_hr_agent.esco.catalogue import Catalogue, CatalogueError
from esco_hr_agent.esco.fetch import DEFAULT_RELEASE
from esco_hr_agent.esco.models import Kind, Occupation, Skill
from esco_hr_agent.evaluation.client import EvalClient
from esco_hr_agent.evaluation.metrics import (
    MeasureContext,
    NotAMeasurement,
    RunMissing,
    measure_run,
)
from esco_hr_agent.evaluation.oracle import OracleClient
from esco_hr_agent.evaluation.plan import (
    oracle_gate,
    plan_runs,
    render_plan,
    render_status,
    states_of,
)
from esco_hr_agent.evaluation.questions import (
    ROOT,
    QuestionSetError,
    load_eval_cvs,
    load_gold_skills,
    load_questions,
)
from esco_hr_agent.evaluation.records import EXTRACTION_CACHE, Backend, write_atomic
from esco_hr_agent.evaluation.report import (
    SHEET_FILE,
    MissingBaseline,
    build_report,
    build_sample_sheet,
)
from esco_hr_agent.evaluation.retrieval_eval import (
    RetrievalDataError,
    RetrievalTools,
    catalogue_leak_check,
    load_heldout,
    run_retrieval_eval,
)
from esco_hr_agent.evaluation.runner import (
    EXIT_STOPPED,
    EvalConfig,
    EvalTools,
    QuestionBackend,
    parse_categories,
    run_eval,
)
from esco_hr_agent.evaluation.variants import VariantRetrievers
from esco_hr_agent.ingest.pipeline import CATALOGUE_FILE, lexical_file_name
from esco_hr_agent.loadtest.cli import current_host
from esco_hr_agent.loadtest.hardware import SystemHardwareSource, hardware_profile
from esco_hr_agent.retrieval.base import ToolUnavailable
from esco_hr_agent.retrieval.embedder import QUERY_THREADS, OnnxE5Embedder
from esco_hr_agent.retrieval.hybrid import load_lexical_indexes
from esco_hr_agent.retrieval.model_files import ModelFileError, verify_model_files
from esco_hr_agent.retrieval.vector_store import (
    VectorStore,
    VectorStoreError,
    connect,
    embedder_collection_name,
)
from esco_hr_agent.ui.client import ApiClient, default_base_url
from esco_hr_agent.ui.errors import ApiError

RESULTS_DIR: Final = ROOT / "eval" / "results"
STACK_ENV: Final[dict[Backend, dict[str, str]]] = {
    "ollama": {"LLM_BACKEND": "ollama", "APP_MODE": "normal"},
    "mock": {"LLM_BACKEND": "mock", "APP_MODE": "loadtest"},
    "oracle": {"LLM_BACKEND": "mock", "APP_MODE": "loadtest"},
}
ALWAYS_ENV: Final = {"EXTRACTION_CACHE": "off"}
QDRANT_TIMEOUT_S: Final = 30
#: a run id or run set becomes a folder name: letters, digits, dot, dash, underscore (review F12)
_NAME: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
KINDS: Final[tuple[Kind, ...]] = get_args(Kind)
RetrievalOpener = Callable[[Settings], AbstractContextManager[RetrievalTools]]


def ready_problem(ready: Mapping[str, Any], backend: Backend) -> str | None:
    """Why the server cannot be used for this backend, in Hungarian; `None` if it can."""
    if ready.get("ready") is not True:
        return "Az API nem kész: " + "; ".join(str(r) for r in ready.get("reasons", ()))
    if ready.get("mock") is not (backend == "mock"):
        return (
            f"A --backend {backend} nem egyezik az API háttérével "
            f"(mock: {ready.get('mock')}): a futás nem indul."
        )
    stack = ready.get("stack")
    cache = stack.get("extraction_cache") if isinstance(stack, Mapping) else None
    if cache != EXTRACTION_CACHE:
        return (
            f"Az API kinyerési gyorsítótára nem kikapcsolt (/ready stack.extraction_cache: "
            f"{cache}): indítsd a stacket EXTRACTION_CACHE=off beállítással (DESIGN 15.3)."
        )
    return None


@dataclass(frozen=True)
class _ApiTools:
    backend: QuestionBackend
    profile: Callable[[], Mapping[str, Any]]
    stack: Callable[[], Mapping[str, Any] | None]


def _api_tools(settings: Settings, backend: Backend, base_url: str) -> _ApiTools:
    """The client over the API, the profile and the stack it reads, or an `ApiError` if down."""
    api = ApiClient(base_url)
    problem = ready_problem(api.ready(), backend)
    if problem is not None:
        raise ApiError("unavailable", problem)
    source = SystemHardwareSource(settings)

    def profile() -> dict[str, Any]:
        return {**hardware_profile(source, settings), "api": {"model": api.ready().get("model")}}

    def stack() -> Mapping[str, Any] | None:
        found = api.ready().get("stack")
        return found if isinstance(found, Mapping) else None

    return _ApiTools(EvalClient(api, load_gold_skills(), source=backend), profile, stack)


def _oracle_profile() -> dict[str, Any]:
    """The oracle runs on no machine and no model: nothing of a profile can change."""
    return {"backend": "oracle"}


def build_tools(settings: Settings, backend: Backend, base_url: str) -> EvalTools:
    """Everything the runner needs: the questions, the CV texts and the backend."""
    questions = load_questions()
    cvs = {cv.cv_id: cv.path.read_text(encoding="utf-8") for cv in load_eval_cvs()}
    skills = load_gold_skills()
    if backend == "oracle":
        tools = _ApiTools(OracleClient(skills), _oracle_profile, lambda: None)
    else:
        tools = _api_tools(settings, backend, base_url)
    today: date = datetime.now().astimezone().date()
    return EvalTools(
        backend=tools.backend,
        questions=questions,
        cvs=cvs,
        profile=tools.profile,
        host=current_host,
        today=lambda: today,
        now=lambda: datetime.now(UTC).isoformat(timespec="seconds"),
        stack=tools.stack,
        skills=skills,
    )


def checked_name(text: str, what: str) -> str:
    """`text` trimmed, if it can be a folder name; a `ValueError` in Hungarian if not."""
    name = text.strip()
    if not _NAME.fullmatch(name) or ".." in name:
        raise ValueError(
            f"érvénytelen {what}: {text!r} (betű, szám, pont, kötőjel, aláhúzás; legfeljebb 64)"
        )
    return name


def run_names(text: str) -> list[str]:
    """The run ids of `--runs`: trimmed, checked, each once, in the order given."""
    names = [checked_name(part, "futásazonosító") for part in text.split(",") if part.strip()]
    if not names:
        raise ValueError("a --runs nem nevez meg futást")
    return list(dict.fromkeys(names))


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


def _report_arguments(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="eval report", description=report_main.__doc__)
    parser.add_argument("--run-set", required=True, help="a jelentés mappája, pl. base")
    parser.add_argument("--runs", required=True, help="vesszővel elválasztott futásazonosítók")
    parser.add_argument("--baseline-run", default=None, help="a korábbi futás, az alapvonal")
    parser.add_argument(
        "--first-measurement",
        action="store_true",
        help="a külső alapvonal nélküli mérőszámok alapvonala maga ez a futás (első mérés)",
    )
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    return parser.parse_args(argv)


def report_main(argv: Sequence[str]) -> int:
    """Measure the runs and write `<results>/<run set>/report.md` and, beside it, the sheet for the
    human scoring (`SHEET_FILE`); exit 2 and a Hungarian message, and neither file, when the report
    is refused (a run marked NEM mérés, a metric without a baseline)."""
    args = _report_arguments(argv)
    try:
        run_set = checked_name(args.run_set, "jelentésmappa")
        names = run_names(args.runs)
        baseline_name = (
            checked_name(args.baseline_run, "alapfutás") if args.baseline_run is not None else None
        )
        context = MeasureContext(
            load_questions(),
            {cv.cv_id: cv.path.read_text(encoding="utf-8") for cv in load_eval_cvs()},
            load_gold_skills(),
        )
        runs = [measure_run(args.results_dir / run, context) for run in names]
        baseline = measure_run(args.results_dir / baseline_name, context) if baseline_name else None
        text = build_report(
            runs,
            run_set=run_set,
            baseline_run=baseline,
            first_measurement=args.first_measurement,
        )
        sheet = build_sample_sheet(runs, run_set=run_set)
    except (NotAMeasurement, MissingBaseline, RunMissing, QuestionSetError, ValueError) as error:
        print(f"A jelentés nem készült el: {error}", file=sys.stderr)
        return EXIT_STOPPED
    folder = args.results_dir / run_set
    write_atomic(folder / SHEET_FILE, sheet)
    write_atomic(folder / "report.md", text)
    print(f"A jelentés elkészült: {folder / 'report.md'} (a mintalap: {folder / SHEET_FILE})")
    return 0


def _records_of(catalogue: Catalogue, kind: Kind) -> list[Occupation | Skill]:
    getter = catalogue.get_occupation if kind == "occupation" else catalogue.get_skill
    return [getter(uri) for uri in catalogue.uris_of(kind)]


def _checked_store(settings: Settings, store: VectorStore) -> VectorStore:
    try:
        store.check_config()
    except VectorStoreError:
        raise
    except Exception as error:
        reason = f"A Qdrant nem érhető el: {settings.qdrant_url}."
        raise ToolUnavailable("qdrant", reason) from error
    return store


@contextmanager
def open_real_tools(settings: Settings) -> Iterator[RetrievalTools]:
    """The product's indexes and embedder, as the API opens them; closed again on exit.

    Needs the embedder file, `data/index/` (catalogue and BM25 files) and Qdrant with the
    collection of the ingest. Anything missing is a `ModelFileError`, `CatalogueError`,
    `ToolUnavailable` or `VectorStoreError`, never a partial measurement.
    """
    verify_model_files(settings.data_dir)
    folder = settings.data_dir / "index"
    embedder = OnnxE5Embedder.from_files(settings.data_dir, threads=QUERY_THREADS)
    client = connect(settings.qdrant_url, QDRANT_TIMEOUT_S)
    try:
        name = embedder_collection_name(DEFAULT_RELEASE, embedder)
        store = _checked_store(settings, VectorStore(client, name, embedder.dim))
        with Catalogue.open(folder / CATALOGUE_FILE, expected_release=DEFAULT_RELEASE) as catalogue:
            stemmed = {
                kind: load_lexical_indexes(
                    folder / lexical_file_name(kind, "hu"), folder / lexical_file_name(kind, "en")
                )
                for kind in KINDS
            }
            retrievers = VariantRetrievers(
                store=store,
                embedder=embedder,
                stemmed=stemmed,
                records_of=lambda kind: _records_of(catalogue, kind),
                catalogue_uris={kind: catalogue.uris_of(kind) for kind in KINDS},
                deployed=settings.rag,
            )
            yield RetrievalTools(
                retrievers=retrievers,
                is_leak=catalogue_leak_check(catalogue),
                release=DEFAULT_RELEASE,
                embedder=f"{embedder.model_id}@{embedder.revision[:8]} {embedder.precision}",
                profile=hardware_profile(SystemHardwareSource(settings), settings),
                deployed=settings.rag,
            )
    finally:
        client.close()


def _retrieval_arguments(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="eval retrieval", description=retrieval_main.__doc__)
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    return parser.parse_args(argv)


def retrieval_main(
    argv: Sequence[str],
    *,
    env: Mapping[str, str] | None = None,
    open_tools: RetrievalOpener = open_real_tools,
) -> int:
    """Measure the five retrieval variants on the held-out sets and write
    `<results>/retrieval/report.md`; exit 2 and a Hungarian message when it cannot run."""
    args = _retrieval_arguments(argv)
    try:
        settings = Settings.from_env(os.environ if env is None else env)
        sets = load_heldout()
        with open_tools(settings) as tools:
            day = datetime.now().astimezone().date()
            text = run_retrieval_eval(sets, tools, day)
    except (
        ConfigError,
        RetrievalDataError,
        ModelFileError,
        CatalogueError,
        ToolUnavailable,
        VectorStoreError,
    ) as error:
        print(f"A visszakeresési mérés nem indult el vagy megállt: {error}", file=sys.stderr)
        return EXIT_STOPPED
    target = args.results_dir / "retrieval" / "report.md"
    write_atomic(target, text)
    print(f"A jelentés elkészült: {target}")
    return 0


def plan_main(argv: Sequence[str], *, status: bool) -> int:
    """Print the plan of the runs, or where they stand in `<results>` (T-44); exit 2 and a
    Hungarian message when the question set cannot be read."""
    parser = argparse.ArgumentParser(prog="eval status" if status else "eval plan")
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)
    try:
        questions = load_questions()
        runs = plan_runs(questions, Settings())
        if not status:
            print(render_plan(runs))
            return 0
        context = MeasureContext(
            questions,
            {cv.cv_id: cv.path.read_text(encoding="utf-8") for cv in load_eval_cvs()},
            load_gold_skills(),
        )
        gate = oracle_gate(args.results_dir, context)
        print(render_status(states_of(args.results_dir, runs, questions), gate))
    except QuestionSetError as error:
        print(f"Hibás kérdéskészlet: {error}", file=sys.stderr)
        return EXIT_STOPPED
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    open_retrieval_tools: RetrievalOpener = open_real_tools,
) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments[:1] == ["report"]:
        return report_main(arguments[1:])
    if arguments[:1] in (["plan"], ["status"]):
        return plan_main(arguments[1:], status=arguments[0] == "status")
    if arguments[:1] == ["retrieval"]:
        return retrieval_main(arguments[1:], env=env, open_tools=open_retrieval_tools)
    args = _arguments(argv)
    backend: Backend = args.backend
    try:
        categories = parse_categories(args.categories) if args.categories else ()
        values = {**(os.environ if env is None else env), **STACK_ENV[backend], **ALWAYS_ENV}
        settings = Settings.from_env(values)
        run_id = checked_name(args.run, "futásazonosító")
        tools = build_tools(settings, backend, args.base_url or default_base_url())
        config = EvalConfig(run_id, backend, args.results_dir, categories)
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
