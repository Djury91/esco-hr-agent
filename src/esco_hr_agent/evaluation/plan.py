"""The plan of the evaluation runs on the reference machine and where it stands (T-44).

`plan_runs` gives the runs in their order (DESIGN 15.3, 15.4): the oracle run (no model, the gate
of the real runs), the three base runs with the pinned gemma3, one qwen3-instruct run (ADR-007),
and the LLM-free retrieval run (T-42). Every model run is cut into the parts `[A,B]`, `[C]`, `[D]`,
`[E]`, `[F]`, each with its estimate from the table of DESIGN 15.4 (computed from the same seconds
per question as the runner, `estimate_seconds`). `schedule` packs the parts into windows of the
unattended machine, none longer than the window.

`status` reads `eval/results/`: which part of which run is done, what is missing, how much time is
left, whether a run's `run.json` breaks what the plan prescribes (extraction cache off,
temperature 0, seed 42, no taint; AC-4), and whether the oracle gate is open (AC-3): no real part
starts until every measured rate of the oracle run is perfect. Nothing here runs a model or changes
a setting: the plan only reads and tells the next command (AC-9).
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from esco_hr_agent.config import Settings
from esco_hr_agent.evaluation.metrics import MeasureContext, NotAMeasurement, measure_run
from esco_hr_agent.evaluation.questions import Question
from esco_hr_agent.evaluation.records import (
    EXTRACTION_CACHE,
    read_run,
    result_path,
)
from esco_hr_agent.evaluation.runner import estimate_seconds

#: the parts of a model run, one or two categories each (DESIGN 15.4)
PARTS: Final[tuple[tuple[str, ...], ...]] = (("A", "B"), ("C",), ("D",), ("E",), ("F",))
ORACLE_RUN: Final = "oracle"
BASE_RUNS: Final = ("base-1", "base-2", "base-3")
QWEN3_RUN: Final = "qwen3"
RETRIEVAL_RUN: Final = "retrieval"
QWEN3_TAG: Final = "qwen3:4b-instruct-2507-q4_K_M"
QWEN3_DIGEST: Final = "0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0"
#: the qwen3 run, DESIGN 15.4 ("kb. 35 perc"; its parts are scaled from the gemma3 estimates)
QWEN3_MINUTES: Final = 35
RESERVE: Final = 0.2
#: what a measured run must have recorded (AC-4)
REQUIRED_TEMPERATURE: Final = 0.0
REQUIRED_SEED: Final = 42


@dataclass(frozen=True)
class PlannedPart:
    categories: tuple[str, ...]
    minutes: float

    @property
    def label(self) -> str:
        return ",".join(self.categories)


@dataclass(frozen=True)
class PlannedRun:
    run_id: str
    backend: str
    model_tag: str | None
    digest: str | None
    parts: tuple[PlannedPart, ...]
    note: str

    @property
    def minutes(self) -> float:
        return sum(part.minutes for part in self.parts)

    @property
    def real(self) -> bool:
        return self.backend == "ollama"


def _part_minutes(questions: Sequence[Question]) -> tuple[PlannedPart, ...]:
    parts: list[PlannedPart] = []
    for categories in PARTS:
        seconds = sum(estimate_seconds(q) for q in questions if q.category in categories)
        parts.append(PlannedPart(categories, round(seconds / 60)))
    return tuple(parts)


def plan_runs(questions: Sequence[Question], settings: Settings) -> list[PlannedRun]:
    """The runs in their order, with the estimate of every part (AC-1)."""
    gemma = _part_minutes(questions)
    full = sum(part.minutes for part in gemma) or 1
    qwen = tuple(PlannedPart(p.categories, p.minutes * QWEN3_MINUTES / full) for p in gemma)
    oracle = tuple(PlannedPart(p.categories, 0) for p in gemma)
    runs = [
        PlannedRun(ORACLE_RUN, "oracle", None, None, oracle, "a gold válaszai, modell nélkül"),
        *(
            PlannedRun(run, "ollama", settings.llm_model, settings.llm_digest, gemma, "alapfutás")
            for run in BASE_RUNS
        ),
        PlannedRun(QWEN3_RUN, "ollama", QWEN3_TAG, QWEN3_DIGEST, qwen, "abláció (ADR-007)"),
        PlannedRun(
            RETRIEVAL_RUN,
            "none",
            None,
            None,
            (PlannedPart(("R",), 0),),
            "LLM nélküli visszakeresés (T-42): uv run poe eval-retrieval",
        ),
    ]
    return runs


def total_minutes(runs: Sequence[PlannedRun]) -> float:
    return sum(run.minutes for run in runs)


def with_reserve(minutes: float) -> int:
    """The estimate with the 20% reserve, in whole minutes (AC-2)."""
    return math.ceil(minutes * (1 + RESERVE))


def schedule(runs: Sequence[PlannedRun], window_minutes: float) -> list[list[tuple[str, str]]]:
    """The model parts packed into windows of at most `window_minutes` each (with the reserve),
    in the plan's order; a part longer than the window is a `ValueError`, never cut."""
    windows: list[list[tuple[str, str]]] = []
    used = window_minutes
    for run in runs:
        if not run.real:
            continue
        for part in run.parts:
            need = part.minutes * (1 + RESERVE)
            if need > window_minutes:
                raise ValueError(
                    f"a(z) {run.run_id} [{part.label}] része ({need:.0f} perc) hosszabb, mint az "
                    f"ablak ({window_minutes:.0f} perc)"
                )
            if used + need > window_minutes:
                windows.append([])
                used = 0
            windows[-1].append((run.run_id, part.label))
            used += need
    return windows


# --- where the runs stand ------------------------------------------------------------------------


@dataclass(frozen=True)
class PartState:
    run_id: str
    part: PlannedPart
    done: bool
    missing: tuple[str, ...]


@dataclass(frozen=True)
class RunState:
    run: PlannedRun
    parts: tuple[PartState, ...]
    invalid: tuple[str, ...]

    @property
    def left_minutes(self) -> float:
        return sum(state.part.minutes for state in self.parts if not state.done)


def run_problems(folder: Path, run: PlannedRun) -> list[str]:
    """Why a measured run breaks what the plan prescribes (AC-4); empty when it does not."""
    record = read_run(folder)
    if record is None or not run.real:
        return []
    problems: list[str] = []
    if record.extraction_cache != EXTRACTION_CACHE:
        problems.append(f"kinyerési gyorsítótár: {record.extraction_cache} (off kell)")
    if record.temperature != REQUIRED_TEMPERATURE:
        problems.append(f"temperature: {record.temperature:g} (0 kell)")
    if record.seed != REQUIRED_SEED:
        problems.append(f"seed: {record.seed} (42 kell)")
    if record.model_tag != run.model_tag or record.pinned_digest != run.digest:
        problems.append(
            f"modell: {record.model_tag} {record.pinned_digest[:12]} (a terv: {run.model_tag})"
        )
    problems += [f"szennyezett: {taint}" for taint in record.taints]
    return problems


def run_state(results_dir: Path, run: PlannedRun, questions: Sequence[Question]) -> RunState:
    """Which parts of the run have a result file for every question (a skip counts)."""
    folder = results_dir / run.run_id
    states: list[PartState] = []
    for part in run.parts:
        ids = [q.id for q in questions if q.category in part.categories]
        if run.backend == "none":
            done = (folder / "report.md").is_file()
            states.append(PartState(run.run_id, part, done, () if done else ("report.md",)))
            continue
        missing = tuple(i for i in ids if not result_path(folder, i).is_file())
        states.append(PartState(run.run_id, part, not missing, missing))
    return RunState(run, tuple(states), tuple(run_problems(folder, run)))


def oracle_gate(results_dir: Path, context: MeasureContext) -> list[str]:
    """Why the real runs may not start yet (AC-3); empty when every measured rate of the oracle
    run is perfect (1 where higher is better, 0 where lower is)."""
    folder = results_dir / ORACLE_RUN
    if read_run(folder) is None:
        return ["az orákulum-futás még nem futott: uv run poe eval --run oracle --backend oracle"]
    try:
        measured = measure_run(folder, context)
    except NotAMeasurement as error:
        return [f"az orákulum-futás nem mérhető: {error}"]
    if measured.missing:
        return [f"az orákulum-futásból hiányzik: {', '.join(measured.missing)}"]
    flaws = []
    for metric in measured.metrics:
        if metric.kind != "rate" or metric.status != "measured" or metric.value is None:
            continue
        perfect = 1.0 if metric.higher_is_better else 0.0
        if abs(metric.value - perfect) > 1e-9:
            flaws.append(f"{metric.key} [{metric.category}]: {metric.value:.2%}")
    return [f"az orákulum nem 100%: {flaw}" for flaw in flaws]


def next_command(states: Sequence[RunState], gate: Sequence[str]) -> str | None:
    """The command of the next part that is not done, or `None` when everything is done."""
    for state in states:
        for part in state.parts:
            if part.done:
                continue
            run = state.run
            if run.backend == "none":
                return "uv run poe eval-retrieval"
            if run.real and gate:
                return None
            if not run.real:  # the oracle answers every category at once, in no time
                return f"uv run poe eval --run {run.run_id} --backend {run.backend}"
            return f"uv run poe eval --run {run.run_id} --categories {part.part.label}"
    return None


def render_plan(runs: Sequence[PlannedRun]) -> str:
    lines = ["Az értékelés terve (DESIGN 15.3, 15.4; T-44):", ""]
    for run in runs:
        parts = ", ".join(f"[{p.label}] {p.minutes:.0f} p" for p in run.parts)
        model = f" {run.model_tag}" if run.model_tag else ""
        lines.append(f"- {run.run_id} ({run.backend}{model}): {run.minutes:.0f} perc; {parts}")
        lines.append(f"  {run.note}")
    total = total_minutes(runs)
    hours = f"{total / 60:.1f}".replace(".", ",")
    lines += [
        "",
        f"Összesen: {total:.0f} perc ({hours} óra), 20% tartalékkal {with_reserve(total)} perc.",
        "Minden valódi futás: kinyerési gyorsítótár kikapcsolva, temperature 0, seed 42 (AC-4).",
    ]
    return "\n".join(lines)


def render_status(states: Sequence[RunState], gate: Sequence[str]) -> str:
    lines = ["Az értékelés állása:", ""]
    for state in states:
        marks = " ".join(f"[{p.part.label}]{'✓' if p.done else '·'}" for p in state.parts)
        lines.append(f"- {state.run.run_id}: {marks}; hátra kb. {state.left_minutes:.0f} perc")
        lines += [f"  ÉRVÉNYTELEN: {problem}" for problem in state.invalid]
    left = sum(state.left_minutes for state in states)
    lines += ["", f"Hátralévő becsült idő: {left:.0f} perc (20% tartalékkal {with_reserve(left)})."]
    if gate:
        lines += ["", "A valódi futások kapuja zárva (AC-3):", *(f"- {item}" for item in gate)]
    command = next_command(states, gate)
    lines += [
        "",
        f"Következő: {command}" if command else "Következő: nincs (kész, vagy a kapu zárva).",
    ]
    return "\n".join(lines)


def states_of(
    results_dir: Path, runs: Sequence[PlannedRun], questions: Sequence[Question]
) -> list[RunState]:
    return [run_state(results_dir, run, questions) for run in runs]
