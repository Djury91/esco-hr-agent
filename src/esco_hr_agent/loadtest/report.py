"""The report of the load test, `docs/measurements/loadtest.md` (DESIGN 16.2, 16.3; T-46).

It reads the runs of the matrix from `data/index/loadtest/<run id>/` and writes Hungarian text.
Every run section starts with the hardware profile (as a short hash, the full profile is in its
own section), the model digest, the settings and the baseline the numbers are set against. A
measurement and an estimate are never mixed: the estimate comes from `calibration.json` and the
mock run (`estimate.py`) and is labelled as an estimate. What cannot be said from the files that
are there is written as "nincs adat", never filled in.

The two switches are decided by `switches.py` from the measured numbers; the report only passes
the numbers on and shows the proposal.
"""

import datetime as dt
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from esco_hr_agent.loadtest.estimate import (
    Calibration,
    CalibrationUnavailable,
    estimate_request_time,
    mean_work,
)
from esco_hr_agent.loadtest.matrix import (
    MEMORY_FILE,
    REQUESTS_FILE,
    SAME_REQUESTS,
    SECONDS_CACHED,
    SECONDS_UNCACHED,
    MatrixRun,
    all_runs,
    comparable,
    read_records,
    read_snapshots,
    request_seconds,
    row_of,
    stack_problems,
)
from esco_hr_agent.loadtest.memory import (
    WSL_RAISED_MEMORY_GB,
    MemorySnapshot,
    MemoryVerdict,
    evaluate_memory,
    memory_setting_gb,
    worst_verdict,
)
from esco_hr_agent.loadtest.metrics import (
    NA_NO_DATA,
    PERCENTILE_METHOD,
    THINK_TIME_NOTE,
    Percentiles,
    StageRecord,
    Summary,
    percentiles,
    render,
    summarise,
)
from esco_hr_agent.loadtest.runguard import profile_differences, profile_hash
from esco_hr_agent.loadtest.switches import (
    NOT_A_PROPOSAL,
    Decision,
    decide_cache_switch,
    decide_mmap_switch,
    hungarian,
    mean,
)

DEFAULT_REPORT: Final = Path("docs/measurements/loadtest.md")
GIB: Final = 2**30
NANOSECONDS: Final = 1_000_000_000
NO_RUN: Final = "nincs adat (a futás még nem készült el)"
#: an LLM that works at least this share of the request time is the bottleneck
LLM_BOUND_SHARE: Final = 0.5
#: the expected effects of DESIGN 16.4
O1_EXPECTED: Final = (
    f"{SECONDS_UNCACHED:.0f} s -> {SECONDS_CACHED:.0f} s a keverék átlagára (képlet)"
)
O2_EXPECTED: Final = "a közös előtag prefillje 47%-kal rövidebb (L2)"
O5_NOTE: Final = (
    "mérve, elvetve (L2): +16% átvitel, de minden kérés lassabb; ebben a mátrixban nem fut újra."
)
SETTING_KEYS: Final = (
    "llm_model",
    "temperature",
    "seed",
    "num_ctx",
    "num_thread",
    "ollama_num_parallel",
    "llama_arg_cache_ram",
    "use_mmap",
    "extraction_cache",
    "hw_profile",
)
STACK_KEYS: Final = ("extraction_cache", "use_mmap", "llama_arg_cache_ram")
#: the adjacent baseline of the switches: the controls before T6 and after T7 (STATUS Q159)
CONTROLS: Final = ("K1", "K2")
#: the profile paths that may differ between two compared runs: the settings that are switched
SWITCHED_PATHS: Final = tuple(f"settings.{key}" for key in STACK_KEYS)


@dataclass(frozen=True)
class LoadedRun:
    """One run of the matrix as its files say."""

    run: MatrixRun
    document: Mapping[str, Any]
    records: tuple[StageRecord, ...]
    snapshots: tuple[MemorySnapshot, ...]
    summary: Summary

    @property
    def profile(self) -> Mapping[str, Any]:
        profile = self.document.get("hardware_profile")
        return profile if isinstance(profile, Mapping) else {}

    @property
    def seconds(self) -> dict[int, float]:
        return request_seconds(self.records)


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def load_runs(root: Path, skipped: list[str] | None = None) -> dict[str, LoadedRun]:
    """The runs of the matrix that have their files under `root`, by run id.

    A folder counts only if its `run.json` says it is that run of the matrix (a free
    `run --run-id T6` is not T6); the others are named in `skipped` (STATUS Q146).
    """
    found: dict[str, LoadedRun] = {}
    for run in all_runs():
        folder = root / run.run_id
        document = _read_json(folder / "run.json")
        if document is None or not (folder / REQUESTS_FILE).exists():
            continue
        matrix = document.get("matrix")
        if not isinstance(matrix, Mapping) or matrix.get("run_id") != run.run_id:
            if skipped is not None:
                skipped.append(run.run_id)
            continue
        records = tuple(read_records(folder / REQUESTS_FILE))
        done = _read_json(folder / "summary.json") or {}
        server = document.get("server")
        mock = isinstance(server, Mapping) and server.get("mock") is True
        wall = done.get("wall_s")
        summary = summarise(
            records, wall_s=float(wall) if isinstance(wall, int | float) else 0.0, mock=mock
        )
        snapshots = tuple(read_snapshots(folder / MEMORY_FILE))
        found[run.run_id] = LoadedRun(run, document, records, snapshots, summary)
    return found


# ------------------------------------------------------------------------------------ the numbers


def _seconds_by_route(loaded: LoadedRun) -> dict[str, list[float]]:
    routes = {record.index: record.route for record in loaded.records}
    grouped: dict[str, list[float]] = {}
    for index, seconds in loaded.seconds.items():
        grouped.setdefault(routes[index], []).append(seconds)
    return grouped


def _decode_tps(records: Sequence[StageRecord], indexes: set[int]) -> float | None:
    """Output tokens over decode seconds, by the counters of the model server."""
    traces = [r.trace for r in records if r.index in indexes and r.trace is not None]
    decode_ns = sum(trace.decode_ns for trace in traces)
    tokens = sum(trace.output_tokens for trace in traces)
    return tokens / (decode_ns / NANOSECONDS) if decode_ns > 0 and tokens > 0 else None


def _prefill_seconds(records: Sequence[StageRecord], indexes: set[int]) -> float | None:
    traces = [r.trace for r in records if r.index in indexes and r.trace is not None]
    total = sum(trace.prefill_ns for trace in traces)
    return total / NANOSECONDS / len(indexes) if total > 0 and indexes else None


@dataclass(frozen=True)
class MemoryPeaks:
    """The worst values of the snapshots of a run; `None` where nothing could be read."""

    snapshots: int
    containers: Mapping[str, float]
    min_windows_free_gb: float | None
    max_commit: float | None

    @property
    def ollama_gb(self) -> float | None:
        used = [gb for name, gb in self.containers.items() if "ollama" in name.lower()]
        return max(used) if used else None


def during(snapshots: Sequence[MemorySnapshot], indexes: set[int]) -> list[MemorySnapshot]:
    """The snapshots taken after one of the requests `indexes` (`"<n>. kérés után"`): the memory
    of the same requests, so that a longer run does not show a higher peak (STATUS Q146)."""
    found: list[MemorySnapshot] = []
    for snapshot in snapshots:
        head, dot, _rest = snapshot.label.partition(".")
        if dot and head.isdigit() and int(head) in indexes:
            found.append(snapshot)
    return found


def memory_peaks(snapshots: Sequence[MemorySnapshot]) -> MemoryPeaks:
    containers: dict[str, float] = {}
    for snapshot in snapshots:
        for box in snapshot.containers or ():
            if box.usage_bytes is not None:
                containers[box.name] = max(containers.get(box.name, 0.0), box.usage_bytes / GIB)
    free = [s.windows_free_gb for s in snapshots if s.windows_free_gb is not None]
    commit = [s.commit_fraction for s in snapshots if s.commit_fraction is not None]
    return MemoryPeaks(
        len(snapshots), containers, min(free) if free else None, max(commit) if commit else None
    )


# ----------------------------------------------------------------------------------- the switches


@dataclass(frozen=True)
class SwitchReport:
    """The two decisions (`None`: not decidable from the files) and the notes that explain it."""

    cache: Decision | None
    mmap: Decision | None
    notes: tuple[str, ...]


def comparison_problems(base: LoadedRun, other: LoadedRun) -> list[str]:
    """Why two runs cannot be set against each other (empty: they can): a stack that is not the
    one of its row, another hardware profile (the switched settings aside), or other requests."""
    problems = [
        f"{loaded.run.run_id}: {problem}"
        for loaded in (base, other)
        for problem in stack_problems(loaded.run, _stack(loaded))
    ]
    problems += [
        f"a hardverprofil eltér: {difference}"
        for difference in profile_differences(base.profile, other.profile)
        if not difference.startswith(SWITCHED_PATHS)
    ]
    if not comparable(base.document, other.document, base.records, other.records):
        problems.append(f"a {other.run.run_id} nem a {base.run.run_id} ugyanazon kérései")
    return problems


def _stack(loaded: LoadedRun) -> Mapping[str, Any]:
    stack = loaded.document.get("stack")
    return stack if isinstance(stack, Mapping) else {}


def _adjacent(
    runs: Mapping[str, LoadedRun], other_id: str, notes: list[str]
) -> tuple[tuple[LoadedRun, ...], LoadedRun, list[int]] | None:
    """The two controls, the switched run and the request indexes all three timed, if they
    answered the same requests on a comparable machine.

    The switches are set against the controls K1 (before T6) and K2 (after T7), never against T3:
    the speed of the machine moves from run to run, and on the reference machine the first 10
    requests of T3 were 29% slower than the two controls, which agreed within 1% (STATUS Q159).
    """
    other = runs.get(other_id)
    controls = tuple(runs[control] for control in CONTROLS if control in runs)
    if other is None or len(controls) != len(CONTROLS):
        missing = [run_id for run_id in (*CONTROLS, other_id) if run_id not in runs]
        notes.append(
            f"nincs adat: hiányzik {', '.join(missing)} (a {other_id} szomszédos alapvonala a "
            f"{' és a '.join(CONTROLS)} kontroll, STATUS Q159)"
        )
        return None
    problems = [problem for control in controls for problem in comparison_problems(control, other)]
    if problems:
        notes.append(f"érvénytelen összehasonlítás ({other_id}): " + "; ".join(problems))
        return None
    common = sorted(set(other.seconds).intersection(*(set(c.seconds) for c in controls)))
    if len(common) != SAME_REQUESTS:
        notes.append(
            f"a {other_id} és a két kontroll közös, hibátlan kérései: {len(common)} "
            f"(kell: {SAME_REQUESTS})"
        )
        return None
    return controls, other, common


def evaluate_switches(runs: Mapping[str, LoadedRun]) -> SwitchReport:
    """Decide both switches by the fixed rule from the measured runs: T6 and T7, each against the
    two controls K1 and K2 (STATUS Q159).

    The time of a control is the mean over both controls of the same requests; the decode speed is
    the one of both controls together. The memory saving of `use_mmap` must hold against each
    control, so it is measured from the smaller control peak.
    """
    notes: list[str] = []
    cache = mmap = None
    found = _adjacent(runs, "T6", notes)
    if found is not None:
        controls, t6, common = found
        peaks = memory_peaks(t6.snapshots)
        cache = decide_cache_switch(
            [control.seconds[i] for control in controls for i in common],
            [t6.seconds[i] for i in common],
            peaks.min_windows_free_gb,
            peaks.max_commit,
        )
    found = _adjacent(runs, "T7", notes)
    if found is not None:
        controls, t7, common = found
        indexes = set(common)
        control_peaks = [memory_peaks(during(c.snapshots, indexes)).ollama_gb for c in controls]
        mmap = decide_mmap_switch(
            _decode_tps([r for control in controls for r in control.records], indexes),
            _decode_tps(t7.records, indexes),
            None if None in control_peaks else min(p for p in control_peaks if p is not None),
            memory_peaks(during(t7.snapshots, indexes)).ollama_gb,
        )
    return SwitchReport(cache, mmap, tuple(notes))


def switches_text(runs: Mapping[str, LoadedRun]) -> str:
    """The two decisions as Hungarian lines, each with its reason, and the proposal note."""
    found = evaluate_switches(runs)
    lines = [
        "A két kapcsoló (ADR-012, STATUS Q88; a szabály előre rögzített, mérés után nem változik; "
        "az alapvonal a K1 és a K2 kontroll, STATUS Q159):"
    ]
    for name, decision in (("O2 prompt-gyorsítótár", found.cache), ("use_mmap", found.mmap)):
        lines.append(
            f"- {name}: "
            + (decision.reason if decision else "nem dönthető el, a konfiguráció marad")
        )
    lines += [f"- megjegyzés: {note}" for note in found.notes]
    lines.append(NOT_A_PROPOSAL)
    return "\n".join(lines)


# ----------------------------------------------------------------------------------- the sections


def _percent(value: float | None) -> str:
    return "nincs adat" if value is None else f"{hungarian(value * 100)}%"


def _seconds(value: float | None) -> str:
    return "nincs adat" if value is None else hungarian(value)


def _triple_seconds(value: Percentiles | None) -> str:
    if value is None:
        return NA_NO_DATA
    return " / ".join(hungarian(v / 1000) for v in (value.p50, value.p95, value.p99))


def _settings_line(profile: Mapping[str, Any]) -> str:
    settings = profile.get("settings")
    if not isinstance(settings, Mapping):
        return "nincs adat"
    return ", ".join(f"{key}={settings[key]}" for key in SETTING_KEYS if key in settings)


def _stack_line(loaded: LoadedRun) -> str:
    stack = _stack(loaded)
    found = [f"{key}={stack[key]}" for key in STACK_KEYS if key in stack]
    return ", ".join(found) if found else "nincs adat"


def _baseline_text(loaded: LoadedRun, runs: Mapping[str, LoadedRun]) -> str:
    """The baseline of the run, and whether the files show it is a valid one (STATUS Q146)."""
    run = loaded.run
    if run.mock:
        return "nincs: ez a keret LLM nélküli költsége (a becslés T_mock-ja)"
    if not run.baseline:
        return "a kalibrációs becslés"
    base = runs.get(run.baseline)
    if base is None:
        return f"{run.baseline} (nincs adat: a futás hiányzik)"
    if run.mix_total is None and run.requests != base.run.requests:
        return f"{run.baseline} (más kérések: csak az átvitel és a kérésidő vethető össze)"
    problems = comparison_problems(base, loaded)
    if problems:
        return f"{run.baseline} (érvénytelen összevetés: {'; '.join(problems)})"
    return f"{run.baseline} (ugyanazok a kérések, azonos hardverprofil, a sor beállításai)"


def _model_digest(profile: Mapping[str, Any]) -> str:
    model = profile.get("model")
    digest = model.get("digest") if isinstance(model, Mapping) else None
    return str(digest) if digest else "nincs adat"


def _context(loaded: LoadedRun, runs: Mapping[str, LoadedRun]) -> list[str]:
    """What every number of the run is read against: profile, model, settings, baseline."""
    run, profile = loaded.run, loaded.profile
    return [
        f"- Hardverprofil: `{profile_hash(profile)[:12]}` (a teljes profil a Hardverprofil "
        f"szakaszban) · modell digest: `{_model_digest(profile)}`",
        "- A stack beállítása (a /ready-ből és az Ollama-konténerből olvasva): "
        f"{_stack_line(loaded)}",
        f"- A mérőkliens beállításai (nem a stacké): {_settings_line(profile)}",
        f"- Alap, amihez a számok mérve vannak: {_baseline_text(loaded, runs)}",
        f"- Kérések: {loaded.summary.requests}, párhuzamosság: {run.concurrency}, "
        f"mag: {loaded.document.get('seed')}",
    ]


def _overview(runs: Mapping[str, LoadedRun]) -> list[str]:
    lines = [
        "| Futás | Háttér | Kérés | Párh. | Hibaarány | Átvitel (kérés/perc) | "
        "Kérésidő p50 / p95 / p99 (s) |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for loaded in runs.values():
        summary = loaded.summary
        times = percentiles([seconds * 1000 for seconds in loaded.seconds.values()])
        lines.append(
            f"| {loaded.run.run_id} | {'mock' if summary.mock else 'valódi'} | "
            f"{summary.requests} | {loaded.run.concurrency} | {_percent(summary.error_rate)} | "
            f"{_seconds(summary.throughput_per_min)} | {_triple_seconds(times)} |"
        )
    return lines


def _t_mock(runs: Mapping[str, LoadedRun]) -> dict[str, float]:
    """The mean request seconds of the mock run at concurrency 1, by route."""
    mock = runs.get("T1-c1")
    if mock is None:
        return {}
    return {route: sum(v) / len(v) for route, v in _seconds_by_route(mock).items()}


def _estimate_table(
    loaded: LoadedRun,
    calibration: Calibration | CalibrationUnavailable,
    t_mock: Mapping[str, float],
) -> list[str]:
    head = (
        "**Becslés és mérés útvonalanként** (a becslés BECSLÉS: a `calibration.json` és a T1 "
        "mock-futás számából, nem mérés)"
    )
    if isinstance(calibration, CalibrationUnavailable):
        return [head, "", f"Nincs becslés: {calibration}"]
    digest = _model_digest(loaded.profile)
    if digest not in (calibration.model_digest, f"sha256:{calibration.model_digest}"):
        return [head, "", "Nincs becslés: a kalibráció másik modell-digestre készült."]
    work, measured = mean_work(list(loaded.records)), _seconds_by_route(loaded)
    rows = [
        "| Útvonal | Hívás/kérés | Becslés (s) | Mérés, átlag (s) | Eltérés |",
        "|---|---:|---:|---:|---:|",
    ]
    for route in sorted(measured):
        mean_measured = sum(measured[route]) / len(measured[route])
        call = work.get(route)
        if call is None or route not in t_mock:
            rows.append(
                f"| {route} | nincs adat | nincs adat | {hungarian(mean_measured)} | nincs adat |"
            )
            continue
        estimate = estimate_request_time([call], 0.0, t_mock[route], calibration)
        gap = (estimate - mean_measured) / mean_measured if mean_measured > 0 else None
        rows.append(
            f"| {route} | {hungarian(call.calls)} | {hungarian(estimate)} | "
            f"{hungarian(mean_measured)} | {_percent(gap)} |"
        )
    note = (
        "A beágyazás ideje a T_mock-ban benne van (a mock-futás valódi keresést használ), "
        "ezért a képlet beágyazási tagja 0. Az eltérés a becslés a mérés arányában."
    )
    return [head, "", *rows, "", note]


def _run_sections(
    runs: Mapping[str, LoadedRun], calibration: Calibration | CalibrationUnavailable
) -> list[str]:
    t_mock = _t_mock(runs)
    lines: list[str] = []
    for loaded in runs.values():
        lines += [
            f"### {loaded.run.run_id}: {row_of(loaded.run).title}",
            "",
            *_context(loaded, runs),
            "",
        ]
        lines += ["```text", render(loaded.summary), "```", ""]
        if not loaded.run.mock:
            lines += [*_estimate_table(loaded, calibration, t_mock), ""]
    return lines


def _profile_section(runs: Mapping[str, LoadedRun]) -> list[str]:
    if not runs:
        return ["Nincs futás, így nincs hardverprofil sem."]
    first = next(iter(runs.values()))
    lines = [
        "```json",
        json.dumps(first.profile, ensure_ascii=False, indent=2, sort_keys=True),
        "```",
        "",
    ]
    lines.append(f"Ez a {first.run.run_id} futás profilja. A futások profil-hashe:")
    for loaded in runs.values():
        lines.append(f"- {loaded.run.run_id}: `{profile_hash(loaded.profile)[:12]}`")
        if loaded is not first:
            for difference in profile_differences(first.profile, loaded.profile):
                lines.append(f"  - eltérés a {first.run.run_id}-hoz képest: {difference}")
    lines.append(
        "A kapcsolók (gyorsítótár, mmap) értékei a mátrix soraiban szándékosan eltérnek; "
        "minden más eltérés a futások összehasonlíthatóságát rontja."
    )
    return lines


def _bottleneck(runs: Mapping[str, LoadedRun]) -> list[str]:
    """Name the bottleneck from the counters of the longest real run that has them."""
    for run_id in ("T3", "T4", "T6", "T7", "T5-c2", "T5-c4"):
        loaded = runs.get(run_id)
        if loaded is not None and loaded.summary.prefill_share is not None:
            return _bottleneck_of(loaded, runs)
    return ["Nem állapítható meg: nincs valódi-modelles futás az Ollama számlálóival."]


def _bottleneck_of(loaded: LoadedRun, runs: Mapping[str, LoadedRun]) -> list[str]:
    summary = loaded.summary
    traces = [r.trace for r in loaded.records if r.trace is not None]
    llm_s = sum(t.prefill_ns + t.decode_ns for t in traces) / NANOSECONDS
    total_s = sum(r.elapsed_ms for r in loaded.records if r.status == "ok") / 1000
    share = llm_s / total_s if total_s > 0 else None
    top = next(iter(summary.node_share.items()), None)
    prefill, decode = summary.prefill_share or 0.0, summary.decode_share or 0.0
    part = (
        "decode (a tokenek előállítása)" if decode >= prefill else "prefill (a prompt feldolgozása)"
    )
    if share is not None and share >= LLM_BOUND_SHARE:
        verdict = f"Szűk keresztmetszet: a modell {part}."
    elif top is not None:
        verdict = f"Szűk keresztmetszet: nem a modell; a legnagyobb csomópont: {top[0]}."
    else:
        return ["Nem állapítható meg: nincs csomópontonkénti időadat."]
    evidence = [
        f"- bizonyíték ({loaded.run.run_id}): a modell számolása a kérések idejének "
        f"{_percent(share)}-a",
        f"- prefill aránya {_percent(summary.prefill_share)}, "
        f"decode aránya {_percent(summary.decode_share)}",
        f"- a legnagyobb csomópont: {top[0]} ({_percent(top[1])})"
        if top
        else "- nincs csomópontadat",
        f"- sorban állás (queue_ms p50 / p95 / p99): {_triple_ms(summary.queue_ms)}",
    ]
    return [verdict, *evidence, *_concurrency_evidence(runs)]


def _triple_ms(value: Percentiles | None) -> str:
    if value is None:
        return NA_NO_DATA
    return f"{value.p50:.0f} / {value.p95:.0f} / {value.p99:.0f}"


def _concurrency_evidence(runs: Mapping[str, LoadedRun]) -> list[str]:
    base = runs.get("T4")
    lines: list[str] = []
    for run_id in ("T5-c2", "T5-c4"):
        loaded = runs.get(run_id)
        if loaded is None or base is None:
            continue
        before, after = base.summary.throughput_per_min, loaded.summary.throughput_per_min
        if before and after:
            lines.append(
                f"- átvitel párhuzamosságnál ({run_id}): {hungarian(after)} kérés/perc a T4 "
                f"{hungarian(before)} kérés/percéhez képest ({_percent(after / before)})"
            )
    return lines


def _ratio_text(before: float | None, after: float | None) -> str:
    if before is None or after is None or before <= 0:
        return "nincs adat"
    drop = _percent((before - after) / before)
    return f"{hungarian(before)} s -> {hungarian(after)} s ({drop} csökkenés)"


def _optimisations(runs: Mapping[str, LoadedRun]) -> list[str]:
    t3, t4 = runs.get("T3"), runs.get("T4")
    o1 = "nincs mérve (a T3 vagy a T4 hiányzik)"
    if t3 is not None and t4 is not None:
        problems = comparison_problems(t3, t4)
        if not problems:
            common = sorted(set(t3.seconds) & set(t4.seconds))
            o1 = _ratio_text(
                mean([t3.seconds[i] for i in common]), mean([t4.seconds[i] for i in common])
            )
        else:
            o1 = "érvénytelen összehasonlítás: " + "; ".join(problems)
    notes: list[str] = []
    found = _adjacent(runs, "T6", notes)
    o2 = "nincs mérve (" + "; ".join(notes) + ")"
    if found is not None:
        controls, t6, common10 = found
        indexes = set(common10)
        time = _ratio_text(
            mean([c.seconds[i] for c in controls for i in common10]),
            mean([t6.seconds[i] for i in common10]),
        )
        prefills = [_prefill_seconds(c.records, indexes) for c in controls]
        prefill = _ratio_text(
            None if None in prefills else mean([p for p in prefills if p is not None]),
            _prefill_seconds(t6.records, indexes),
        )
        o2 = f"kérésidő {time}; prefill kérésenként {prefill}"
    return [
        "| Optimalizáció | Várt hatás | Mért hatás |",
        "|---|---|---|",
        f"| O1 kinyerési gyorsítótár | {O1_EXPECTED} | T3 -> T4: {o1} |",
        f"| O2 prompt-előtag gyorsítótár | {O2_EXPECTED} | K1 és K2 -> T6: {o2} |",
        f"| O5 párhuzamos dekódolás | +16% átvitel, de minden kérés lassabb | {O5_NOTE} |",
        "",
        "A K1, a T6, a T7 és a K2 hidegen indul (az Ollama-konténer előtte újraindul, T-47): "
        "mind a négy első kérése a modell betöltését is fizeti, így a 10 kérés azonos feltételű.",
    ]


def _memory_section(runs: Mapping[str, LoadedRun]) -> list[str]:
    rows = [
        "| Futás | Pillanatkép | Konténer, csúcs (GiB) | Windows szabad, min (GB) | Commit, max |",
        "|---|---:|---|---:|---:|",
    ]
    for loaded in runs.values():
        peaks = memory_peaks(loaded.snapshots)
        if not peaks.snapshots:
            continue
        boxes = ", ".join(
            f"{name} {hungarian(gb, 2)}" for name, gb in sorted(peaks.containers.items())
        )
        free = (
            "nincs adat"
            if peaks.min_windows_free_gb is None
            else hungarian(peaks.min_windows_free_gb, 2)
        )
        rows.append(
            f"| {loaded.run.run_id} | {peaks.snapshots} | {boxes or 'nincs adat'} | {free} | "
            f"{_percent(peaks.max_commit)} |"
        )
    if len(rows) == 2:
        rows.append("| nincs adat | | | | |")
    return [*rows, "", *_verdict_lines(runs)]


def _verdict(loaded: LoadedRun) -> list[MemoryVerdict]:
    profile = loaded.profile
    wsl = profile.get("wsl")
    memory = wsl.get("memory") if isinstance(wsl, Mapping) else None
    raised = (
        memory_setting_gb(memory if isinstance(memory, str) else None) or 0.0
    ) >= WSL_RAISED_MEMORY_GB
    settings = profile.get("settings")
    mmap = isinstance(settings, Mapping) and settings.get("use_mmap") is True
    return [evaluate_memory(s, use_mmap=mmap, wsl_memory_raised=raised) for s in loaded.snapshots]


def _verdict_lines(runs: Mapping[str, LoadedRun]) -> list[str]:
    verdicts = [
        v for run_id in ("T4", "T5-c2", "T5-c4") if run_id in runs for v in _verdict(runs[run_id])
    ]
    head = "**A 6 GB-os VM memóriája a terhelés alatt (T4 és T5, DESIGN 12.2):** "
    if not verdicts:
        return [head + "nincs adat: a T4 és a T5 még nem futott memóriamérővel."]
    return [head + worst_verdict(verdicts).message]


def _switch_section(runs: Mapping[str, LoadedRun]) -> list[str]:
    return switches_text(runs).splitlines()


def build_report(
    runs: Mapping[str, LoadedRun],
    calibration: Calibration | CalibrationUnavailable,
    *,
    now: dt.datetime,
) -> str:
    """The whole report as Markdown text."""
    lines = [
        "# Terheléses mérés (T-46)",
        "",
        f"**Készült:** {now.isoformat(timespec='seconds')} · "
        "**Parancs:** `uv run poe loadtest-report`",
        "",
        "A mért számok a futások fájljaiból vannak (`data/index/loadtest/<futás>/`); a becslés "
        "külön, BECSLÉS jelöléssel áll, és nem mérés. "
        f"Percentilisek módszere: {PERCENTILE_METHOD}. {THINK_TIME_NOTE}",
        "",
        "## Futások",
        "",
        *(_overview(runs) if runs else [NO_RUN]),
        "",
        "## Hardverprofil",
        "",
        *_profile_section(runs),
        "",
        "## Futásonként",
        "",
        *_run_sections(runs, calibration),
        "## Szűk keresztmetszet",
        "",
        *_bottleneck(runs),
        "",
        "## Optimalizációk: várt és mért hatás",
        "",
        *_optimisations(runs),
        "",
        "## Memória",
        "",
        *_memory_section(runs),
        "",
        "## A két kapcsoló",
        "",
        *_switch_section(runs),
        "",
    ]
    return "\n".join(lines)


def write_report(path: Path, text: str) -> None:
    """Write the report in one step, so a cut run never leaves half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_suffix(".tmp")
    staging.write_text(text, encoding="utf-8", newline="\n")
    staging.replace(path)
