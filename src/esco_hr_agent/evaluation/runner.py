"""The evaluation run: the questions in short, resumable parts (DESIGN 15.3, 15.4; T-40).

`run_eval` takes the questions (all, or some categories), leaves out what cannot be measured today,
asks a `QuestionBackend` for each one and writes the raw result of every question to
`<results>/<run id>/<question id>.json`. The run is a `ResumableRun` (T-29): a finished question
is never redone, a cut one runs again, and a change of the hardware profile or of the model digest
between two parts stops the run and names the difference. A real-model run holds the `RunLock` and
stops when the host guard says the memory is short (STATUS Q72, Q89).

The runner records and never repairs: whatever the backend returns is written as it is.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Final, Protocol, get_args

from esco_hr_agent.config import Settings
from esco_hr_agent.evaluation.questions import (
    Category,
    InterviewGold,
    Question,
    QuestionSetError,
    ScopeGold,
)
from esco_hr_agent.evaluation.records import (
    CONFIRMATION_POLICY,
    EXTRACTION_CACHE,
    NOT_A_MEASUREMENT,
    Backend,
    QuestionResult,
    RunRecord,
    SkippedQuestion,
    part_of,
    read_run,
    write_result,
    write_run,
)
from esco_hr_agent.loadtest.runguard import (
    AlreadyRunning,
    HostMemory,
    ProfileChanged,
    ResumableRun,
    RunLock,
    RunStateError,
    format_duration,
    host_guard,
)
from esco_hr_agent.ui.errors import ApiError

EXIT_OK: Final = 0
EXIT_FAILED: Final = 1
EXIT_STOPPED: Final = 2

#: the seconds of a question on the reference machine without the extraction cache (DESIGN 15.4)
_SECONDS: Final[dict[str, int]] = {"A": 55, "B": 55, "C": 142, "D": 387, "E": 186}
_SECONDS_F_MATCH: Final = 265
_SECONDS_F_REFUSAL: Final = 20
_WEEKDAYS: Final = ("hétfő", "kedd", "szerda", "csütörtök", "péntek")
SKIP_PAST_DAY: Final = (
    "a kért nap ezen a héten már nem a jövőben van: nem mérhető ma (nem bukott, a pontszámba "
    "nem számít bele)"
)
CATEGORIES: Final[tuple[str, ...]] = get_args(Category)


class QuestionBackend(Protocol):
    """Whatever answers a question in the schema of the raw result: the API client or the oracle."""

    def answer(self, question: Question, cvs: Mapping[str, str]) -> QuestionResult: ...


@dataclass(frozen=True)
class EvalConfig:
    """What to run: the run, the backend that is declared, the categories (none means all)."""

    run_id: str
    backend: Backend
    results_dir: Path
    categories: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvalTools:
    """The things the runner does not own, so a test can replace each of them."""

    backend: QuestionBackend
    questions: tuple[Question, ...]
    cvs: Mapping[str, str]
    profile: Callable[[], Mapping[str, Any]]
    host: Callable[[], HostMemory]
    today: Callable[[], date]
    now: Callable[[], str]
    emit: Callable[[str], None] = print


def parse_categories(text: str) -> tuple[str, ...]:
    """`A,B` as a tuple; an unknown category is a `ValueError` that names the allowed ones."""
    found = tuple(dict.fromkeys(part.strip().upper() for part in text.split(",") if part.strip()))
    unknown = [category for category in found if category not in CATEGORIES]
    if unknown or not found:
        shown = ", ".join(unknown) or repr(text)
        raise ValueError(f"ismeretlen kategória: {shown}; lehet: A–F")
    return found


def estimate_seconds(question: Question) -> int:
    """The estimate of one question from the table of DESIGN 15.4."""
    if question.category == "F":
        return _SECONDS_F_REFUSAL if isinstance(question.gold, ScopeGold) else _SECONDS_F_MATCH
    return _SECONDS[question.category]


def skip_reason(question: Question, today: date) -> str | None:
    """Why the question cannot be measured today, or `None`.

    A wish for a day "this week" that is not after today has no free time to offer (E2 from
    Thursday): the question is left out and marked, it is not a failure (STATUS Q135).
    """
    gold = question.gold
    if (
        isinstance(gold, InterviewGold)
        and gold.week == "this"
        and _WEEKDAYS.index(gold.day) <= today.weekday()
    ):
        return SKIP_PAST_DAY
    return None


def _digest(profile: Mapping[str, Any]) -> str | None:
    model = profile.get("model")
    digest = model.get("digest") if isinstance(model, Mapping) else None
    return digest if isinstance(digest, str) else None


def _digest_problem(profile: Mapping[str, Any], settings: Settings) -> str | None:
    """A real-model run needs the pinned model, read from the server of the model."""
    digest = _digest(profile)
    if digest is None:
        return "A modell digestje nem olvasható (Ollama /api/tags): a futás nem indul."
    if digest != settings.llm_digest:
        return (
            f"A modell digestje ({digest}) nem a rögzített ({settings.llm_digest}): "
            "a futás nem indul."
        )
    return None


def _record(
    config: EvalConfig,
    settings: Settings,
    profile: Mapping[str, Any],
    skipped: Sequence[SkippedQuestion],
    estimated: int,
    tools: EvalTools,
) -> None:
    """Write `run.json` for this part; the facts of the first part stay, the parts are added."""
    directory = config.results_dir / config.run_id
    part = part_of(config.categories or CATEGORIES, tools.now(), tools.today())
    earlier = read_run(directory)
    if earlier is not None:
        merged = {item.question_id: item for item in (*earlier.skipped, *skipped)}
        write_run(
            directory,
            earlier.model_copy(
                update={"parts": [*earlier.parts, part], "skipped": list(merged.values())}
            ),
        )
        return
    write_run(
        directory,
        RunRecord(
            run_id=config.run_id,
            backend=config.backend,
            not_a_measurement=config.backend != "ollama",
            marking=NOT_A_MEASUREMENT if config.backend != "ollama" else None,
            confirmation_policy=CONFIRMATION_POLICY,
            extraction_cache=EXTRACTION_CACHE,
            temperature=settings.temperature,
            seed=settings.seed,
            model_tag=settings.llm_model,
            pinned_digest=settings.llm_digest,
            hardware_profile=dict(profile),
            estimated_seconds=estimated,
            skipped=list(skipped),
            parts=[part],
        ),
    )


def _skip(config: EvalConfig, question: Question, reason: str) -> SkippedQuestion:
    write_result(
        config.results_dir / config.run_id,
        QuestionResult(
            question_id=question.id,
            category=question.category,
            source=config.backend,
            status="skipped",
            status_note=reason,
        ),
    )
    return SkippedQuestion(question_id=question.id, reason=reason)


def _chosen(tools: EvalTools, config: EvalConfig) -> tuple[Question, ...]:
    if not tools.questions:  # a run on no question would "measure" nothing (STATUS Q138)
        raise QuestionSetError("a kérdéskészlet üres: a futtató nem mérhet 0 kérdésen")
    chosen = tuple(
        q for q in tools.questions if not config.categories or q.category in config.categories
    )
    if not chosen:
        raise QuestionSetError(f"nincs kérdés a kért kategóriákban: {', '.join(config.categories)}")
    return chosen


def run_eval(config: EvalConfig, settings: Settings, tools: EvalTools) -> int:
    """Run one part of the evaluation; the exit code is 0 only when every question of it is done.

    1: a question was cut by an error of the API (it runs again on the next call);
    2: the run did not start or had to stop (a Hungarian message says why; it can go on later).
    """
    chosen = _chosen(tools, config)
    try:
        with RunLock.for_settings(settings, config.run_id):
            return _locked(config, settings, tools, chosen)
    except AlreadyRunning as error:
        tools.emit(str(error))
        return EXIT_STOPPED


def _locked(
    config: EvalConfig, settings: Settings, tools: EvalTools, chosen: tuple[Question, ...]
) -> int:
    real = config.backend == "ollama"
    profile = dict(tools.profile())
    problem = _digest_problem(profile, settings) if real else None
    if problem is not None:
        tools.emit(problem)
        return EXIT_STOPPED
    today = tools.today()
    reasons = {q.id: skip_reason(q, today) for q in chosen}
    runnable = [q for q in chosen if reasons[q.id] is None]
    directory = config.results_dir / config.run_id
    try:
        resumable = ResumableRun(
            config.run_id,
            [q.id for q in runnable],
            directory=directory,
            profile=profile,
            seconds_per_item=sum(map(estimate_seconds, runnable)) / max(len(runnable), 1),
            emit=tools.emit,
        )
    except (ProfileChanged, RunStateError) as error:
        tools.emit(str(error))
        return EXIT_STOPPED
    pending = [q for q in runnable if q.id in resumable.pending()]
    estimated = sum(map(estimate_seconds, pending))
    tools.emit(
        f"Becsült futási idő: kb. {format_duration(estimated)} ({len(pending)} kérdés, "
        "kinyerési gyorsítótár nélkül, DESIGN 15.4)."
    )
    skipped = [_skip(config, q, reason) for q in chosen if (reason := reasons[q.id]) is not None]
    for item in skipped:
        tools.emit(f"{item.question_id}: kihagyva, {item.reason}")
    _record(config, settings, profile, skipped, estimated, tools)
    return _work_off(config, tools, resumable, runnable, profile, real=real)


def _work_off(
    config: EvalConfig,
    tools: EvalTools,
    resumable: ResumableRun,
    runnable: Sequence[Question],
    profile: Mapping[str, Any],
    *,
    real: bool,
) -> int:
    by_id = {q.id: q for q in runnable}
    directory = config.results_dir / config.run_id

    def work(item: str) -> dict[str, str]:
        question = by_id[item]
        cvs = {cv_id: tools.cvs[cv_id] for cv_id in question.cv_ids}
        result = tools.backend.answer(question, cvs)
        write_result(directory, result)
        return {"status": result.status}

    guard = (lambda: host_guard(tools.host())) if real else None
    try:
        summary = resumable.run(work, guard)
    except ApiError as error:
        tools.emit(f"A kérdés megszakadt: {error.message} A folytatás újra futtatja.")
        return EXIT_FAILED
    after = _digest(tools.profile())
    if real and after != _digest(profile):
        tools.emit(str(ProfileChanged([f"model.digest: {_digest(profile)!r} -> {after!r}"])))
        return EXIT_STOPPED
    return EXIT_STOPPED if summary.stopped_reason is not None else EXIT_OK
