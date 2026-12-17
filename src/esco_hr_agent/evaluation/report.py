"""The Hungarian Markdown report of a run set (T-41, DESIGN 15.2, 15.3).

Every number carries its count, its 95% Wilson interval, the baseline it is compared with and,
above the tables, the hardware profile, the model digest, the seed and the id of the run
(PRINCIPLES 3). A metric without a baseline is not a result: the report is not written and the
error names the metric. A run marked "NEM mérés" (mock, oracle) gives no number: the report is
refused and says why. A metric with `n = 0` is "nincs adat", never 0% or 100%.

Which baseline a metric gets, in this order: the measured reference of R1 or M1 (`REFERENCES`);
the expectation of the design (100%, or 0); the value of an earlier run (`baseline_run`); and, only
when the caller says so (`first_measurement`), the run itself as the first measurement.

The sheet for the human scoring of faithfulness and language (T-41 AC-11) is a file of its own
beside the report (`SHEET_FILE`, `build_sample_sheet`; STATUS Q201, T-54): one block per run and
answer made the report of three runs larger than the 500 KB limit of the repository.
"""

import json
from collections.abc import Sequence
from typing import Final, Literal

from pydantic import BaseModel

from esco_hr_agent.evaluation.compare import Comparison, agreement, compare_runs
from esco_hr_agent.evaluation.metrics import (
    SPECS,
    Metric,
    NotAMeasurement,
    RunMetrics,
)

BaselineKind = Literal["reference", "expected", "previous_run", "first"]

HIT3_TARGET: Final = (
    "cél: hit@3 ≥ 80% (1. fejezet); az R1 hit@5-alapvonala: 75,6% [68,9; 81,7] (STATUS Q48)"
)
_R1: Final = "R1 (referenciagép, Docker nélkül, a félretett fél, másik készlet)"
_M1: Final = "M1 (ADR-013, fejlesztői készlet, másik készlet)"
NOT_MEASURABLE: Final = "orákulumon nem mérhető"
SHEET_FILE: Final = "mintalap.md"
_HUMAN: Final = "Ezek a pontok **emberi pontozást igényelnek**, automatikus számuk nincs."
NO_DATA: Final = "nincs adat"
_LIST_HEAD: Final = 2


class MissingBaseline(Exception):  # noqa: N818 - a refusal, named after what is missing
    """A measured metric has no baseline, so it is no result (PRINCIPLES 3)."""

    def __init__(self, names: Sequence[str]) -> None:
        super().__init__(
            "Alapvonal nélküli mérőszám nem kerülhet a jelentésbe: " + "; ".join(names)
        )
        self.names = tuple(names)


class Baseline(BaseModel):
    kind: BaselineKind
    text: str


#: the measured references of the design: (metric key, category) -> text
REFERENCES: Final[dict[tuple[str, str], str]] = {
    ("occupation.hit1", "A"): f"{_R1}: foglalkozás hit@1 50,6%",
    ("occupation.hit3", "A"): HIT3_TARGET,
    ("occupation.hit5", "A"): f"{_R1}: foglalkozás hit@5 75,6% [68,9; 81,7]",
    ("offered.recall", "D"): f"{_M1}: 73,8%",
    ("offered.rows_per_cv", "D"): f"{_M1}: 16,2 sor",
}
SKILL_REFERENCE: Final = f"{_R1}: készségkeresés hit@1 49,0%, hit@5 71,0% [62,0; 80,0]"


def _plain_percent(value: float) -> str:
    return f"{value * 100:.1f}".replace(".", ",")


def percent(value: float) -> str:
    return _plain_percent(value) + "%"


def _number(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")


def describe(metric: Metric) -> str:
    """The value with its count and interval, or why there is none."""
    if metric.status == "not_measurable_on_oracle":
        return NOT_MEASURABLE
    if metric.value is None:
        return NO_DATA
    if metric.kind == "count":
        return f"{metric.k:g} (n = {metric.n})"
    if metric.kind == "mean":
        return f"{_number(metric.value)} (Σ {metric.k:g}, n = {metric.n})"
    low, high = metric.interval or (0.0, 1.0)
    interval = f"[{_plain_percent(low)}; {_plain_percent(high)}]"
    return f"{metric.k:g}/{metric.n} ({percent(metric.value)}) {interval}"


def _expectation(metric: Metric) -> str | None:
    if metric.expected is None:
        return None
    return "elvárás: 100%" if metric.expected == 1.0 else f"elvárás: {metric.expected:g}"


def baseline_for(
    metric: Metric, baseline_run: RunMetrics | None, *, first_measurement: bool
) -> Baseline | None:
    """The baseline of one metric, in the order of the module text; `None` if there is none."""
    reference = REFERENCES.get((metric.key, metric.category))
    if reference is not None:
        return Baseline(kind="reference", text=reference)
    if (expected := _expectation(metric)) is not None:
        return Baseline(kind="expected", text=expected)
    earlier = baseline_run.metric(metric.key, metric.category) if baseline_run else None
    if baseline_run is not None and earlier is not None and earlier.value is not None:
        return Baseline(kind="previous_run", text=f"{baseline_run.run_id}: {describe(earlier)}")
    if first_measurement:
        return Baseline(kind="first", text="első mérés: ez a futás az alapvonal")
    return None


def _order(metric: Metric) -> tuple[int, str]:
    return list(SPECS).index(metric.key), metric.category


def _all_metrics(runs: Sequence[RunMetrics]) -> list[Metric]:
    """One metric per key and category, the first run's if it has it."""
    seen: dict[tuple[str, str], Metric] = {}
    for run in runs:
        for metric in run.metrics:
            seen.setdefault((metric.key, metric.category), metric)
    return sorted(seen.values(), key=_order)


def baselines(
    runs: Sequence[RunMetrics], baseline_run: RunMetrics | None, *, first_measurement: bool
) -> dict[tuple[str, str], Baseline]:
    """The baseline of every metric that has data in some run; `MissingBaseline` if one has none."""
    found: dict[tuple[str, str], Baseline] = {}
    missing: list[str] = []
    for metric in _all_metrics(runs):
        measured = any(
            (m := run.metric(metric.key, metric.category)) is not None and m.value is not None
            for run in runs
        )
        baseline = baseline_for(metric, baseline_run, first_measurement=first_measurement)
        if baseline is not None:
            found[(metric.key, metric.category)] = baseline
        elif measured:
            missing.append(f"{metric.label} ({metric.category})")
    if missing:
        raise MissingBaseline(missing)
    return found


def _refuse_if_marked(runs: Sequence[RunMetrics]) -> None:
    marked = [run for run in runs if run.not_a_measurement]
    if marked:
        names = ", ".join(f"{run.run_id} ({run.backend}, {run.marking})" for run in marked)
        raise NotAMeasurement(
            f"A jelentés nem ad számot NEM mérés futásból: {names}. "
            "A mock és az orákulum futás a csővezetéket és a mérőkódot igazolja, a rendszert nem."
        )
    tainted = [run for run in runs if run.taints]
    if tainted:
        names = "; ".join(f"{run.run_id}: {', '.join(run.taints)}" for run in tainted)
        raise NotAMeasurement(f"A jelentés nem ad számot szennyezett futásból: {names}.")


#: what every run of one set must share, or its numbers are not of the same system (review F4)
_SHARED: Final[dict[str, str]] = {
    "backend": "háttér",
    "model_tag": "modell",
    "pinned_digest": "modell digest",
    "seed": "seed",
    "temperature": "hőmérséklet",
    "extraction_cache": "kinyerési gyorsítótár",
    "confirmation_policy": "átnéző",
    "hardware_profile": "hardverprofil",
}


def _refuse_unlike(runs: Sequence[RunMetrics]) -> None:
    """The runs of a set are repeats of one setup: any difference refuses the report."""
    if len(runs) < 2:
        return
    first = runs[0]
    differences = [
        f"{name}: {first.run_id} és {run.run_id} eltér"
        for field, name in _SHARED.items()
        for run in runs[1:]
        if getattr(run, field) != getattr(first, field)
    ]
    if differences:
        raise NotAMeasurement(
            "Egy halmaz futásai ugyanannak a beállításnak az ismétlései kell legyenek: "
            + "; ".join(differences)
            + ". Más beállítású futást a --baseline-run hasonlít össze."
        )


# --- the sections --------------------------------------------------------------------------------


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(cell.replace("|", "\\|") for cell in row) + " |" for row in rows]
    return [*lines, ""]


def _runs_section(runs: Sequence[RunMetrics]) -> list[str]:
    rows = [
        [
            run.run_id,
            run.model_tag,
            run.pinned_digest,
            str(run.seed),
            f"{run.temperature:g}",
            run.extraction_cache,
            run.confirmation_policy,
        ]
        for run in runs
    ]
    header = ["futás", "modell", "digest", "seed", "hőmérséklet", "kinyerési gyorsítótár", "átnéző"]
    lines = ["## Futások", "", *_table(header, rows)]
    for run in runs:
        profile = json.dumps(run.hardware_profile, indent=2, ensure_ascii=False, sort_keys=True)
        lines += [f"Hardverprofil ({run.run_id}):", "", "```json", profile, "```", ""]
    return lines


def _limits_section() -> list[str]:
    return [
        "## Hatókör és korlátok",
        "",
        "- **Felső korlát.** A megerősítést hibátlan átnéző végzi a gold alapján "
        "(`gold_oracle_reviewer`, DESIGN 11.3): a lefedettség és a sorrend a rendszer és egy "
        "hibátlan ember együttes felső korlátja, nem a rendszeré.",
        "- **Személyes adat.** Az API a promptot nem adja ki, ezért az ellenőrzés a futás által "
        "rögzített maszkolt CV-ken (a modell CV-bemenete) és a válaszok szövegén fut, nem a "
        "promptokon (STATUS Q140).",
        "- **Elvetett mondatok.** Az API a válasz elvetett mondatainak csak a számát adja ki, az "
        "okukat nem: az arány okonként nem számolható, csak az összeg; a kinyerés elvetett "
        "említései okonként szerepelnek.",
        "- **A gold.** A C és D goldja két címkéző közös része a vak második címkézés után "
        "(`data/synthetic/eval/second_labelling/egyeztetes.md`, STATUS Q182–Q184). A többi "
        "kategória goldja egy szerző olvasata; az A és a B eredménye inkább felső becslés "
        "(ismert optimizmus, `eval/README.md`).",
        "- **Hűség és magyar nyelv** emberi pontozást igényel (lásd a mintalapot: "
        f"`{SHEET_FILE}`); nincs automatikus számuk.",
        "- **Alapvonalak** másik készleten mértek (R1, M1): irányt mutatnak, nem azonos mérés.",
        "",
    ]


def _cells(runs: Sequence[RunMetrics], metric: Metric) -> list[str]:
    cells: list[str] = []
    for run in runs:
        found = run.metric(metric.key, metric.category)
        cells.append(describe(found) if found is not None else NO_DATA)
    return cells


def _metrics_section(
    runs: Sequence[RunMetrics], found: dict[tuple[str, str], Baseline]
) -> list[str]:
    header = ["mérőszám", "kat.", *[f"{run.run_id}" for run in runs], "alapvonal"]
    rows = []
    for metric in _all_metrics(runs):
        baseline = found.get((metric.key, metric.category))
        rows.append(
            [
                metric.label,
                metric.category,
                *_cells(runs, metric),
                baseline.text if baseline else "-",
            ]
        )
    note = [
        "A 95%-os Wilson-intervallum csak arányra számolható; az átlag és az összeg mellett a "
        "darabszám áll. A `nincs adat` azt jelenti, hogy nem volt mit mérni, nem 0%-ot.",
        "",
    ]
    return ["## Mérőszámok kategóriánként", "", *_table(header, rows), *note]


def _questions_section(runs: Sequence[RunMetrics]) -> list[str]:
    rows = []
    for row in agreement(runs):
        values = [f"{v.k:g}/{v.n}" if v is not None and v.n else NO_DATA for v in row.values]
        rows.append([row.question_id, row.key, *values, "azonos" if row.same else "eltérő"])
    header = ["kérdés", "ellenőrzés", *[run.run_id for run in runs], "egyezés"]
    title = "## Kérdésenként és a futások egyezése" if len(runs) > 1 else "## Kérdésenként"
    return [title, "", *_table(header, rows)]


def _comparison_section(comparison: Comparison) -> list[str]:
    names = {
        "regression": "REGRESSZIÓ: legalább egy mérőszám romlott, a javulás ezt nem fedi",
        "improvement": "javulás, romlás nélkül",
        "unchanged": "változatlan",
    }
    rows = [
        [
            row.label,
            row.category,
            describe(row.base),
            describe(row.candidate),
            "-" if row.difference is None else _number(row.difference),
            {
                "better": "javul",
                "worse": "romlik",
                "same": "azonos",
                "not_comparable": "nem összevethető",
            }[row.direction],
            "igen" if row.significant else "nem",
        ]
        for row in comparison.rows
    ]
    header = [
        "mérőszám",
        "kat.",
        comparison.base_run,
        comparison.candidate_run,
        "különbség",
        "irány",
        "az intervallumok szétválnak",
    ]
    lines = [f"### {comparison.candidate_run} az alapfutáshoz ({comparison.base_run}) képest", ""]
    lines += [f"Ítélet: **{names[comparison.verdict]}**.", ""]
    lines += [f"- eltérés a beállításban: {item}" for item in comparison.differences]
    return [*lines, "", *_table(header, rows)]


def _lists_section(runs: Sequence[RunMetrics]) -> list[str]:
    lines = ["## Listák", ""]
    for run in runs:
        for question, uris in sorted(run.off_gold.items()):
            lines.append(
                f"- {run.run_id}, {question}: goldon kívüli találat, a második címkézés dönti el "
                f"(nem számít hamis pozitívnak): {len(uris)} db: {', '.join(uris)}"
            )
        for reason, count in sorted(run.drop_reasons.items()):
            lines.append(f"- {run.run_id}: elvetett kinyert említés, ok `{reason}`: {count}")
        sentences = run.answer_kept + sum(run.answer_drops.values())
        for reason, count in sorted(run.answer_drops.items()):
            lines.append(
                f"- {run.run_id}: elejtett válaszmondat, ok `{reason}`: {count} / {sentences} "
                f"mondat ({percent(count / sentences) if sentences else '-'})"
            )
        for item in run.skipped:
            lines.append(f"- {run.run_id}, {item.question_id}: kihagyva (NEM mérés): {item.reason}")
        for question in run.missing:
            lines.append(f"- {run.run_id}, {question}: nincs eredményfájl (nem futott)")
    return [*lines, *([] if len(lines) > _LIST_HEAD else ["Nincs tétel."]), ""]


def _references_section() -> list[str]:
    lines = ["## Alapvonalak", ""]
    lines += [f"- {text}" for text in REFERENCES.values()]
    lines += [f"- {SKILL_REFERENCE}", ""]
    return lines


def _sheet_pointer_section() -> list[str]:
    return [
        "## Hűség és magyar nyelv: emberi mintalap",
        "",
        f"{_HUMAN} A mintalap a jelentés mellett, külön fájlban van: "
        f"[`{SHEET_FILE}`]({SHEET_FILE}).",
        "",
    ]


def build_sample_sheet(runs: Sequence[RunMetrics], *, run_set: str) -> str:
    """The sheet for the human scoring of the runs of a set (T-41 AC-11), written beside the
    report as `SHEET_FILE`; raises `NotAMeasurement` like the report."""
    _refuse_if_marked(runs)
    lines = [
        f"# Emberi mintalap: {run_set}",
        "",
        f"{_HUMAN} Minden "
        "válasznál nézd meg: állítja-e a mondat azt, amit a hivatkozott tény; jó-e a magyar nyelv. "
        "A hivatkozás-ellenőrző két ismert vakfoltját is keresd: forrás nélküli tagmondat egy "
        "hivatkozott mondaton belül, és eltérő mértékegység (például „5 hónap” az „5 év” tényre).",
        "",
    ]
    for run in runs:
        for sample in run.samples:
            lines += [f"### {run.run_id}, {sample.question_id}", "", sample.text, ""]
            lines += [f"- {title}: {text}" for title, text in sample.sections]
            lines += [f"- [{number}] {text}" for number, text in sample.citations]
            lines += [
                "",
                "Hű a tényekhez: [ ] igen [ ] nem · Jó magyar nyelv: [ ] igen [ ] nem",
                "",
            ]
    return "\n".join(lines).rstrip() + "\n"


def build_report(
    runs: Sequence[RunMetrics],
    *,
    run_set: str,
    baseline_run: RunMetrics | None = None,
    first_measurement: bool = False,
) -> str:
    """The report of the runs of a set; raises `NotAMeasurement` or `MissingBaseline`, and a
    `ValueError` when asked both to be the first measurement and to compare with a baseline."""
    if first_measurement and baseline_run is not None:
        raise ValueError(
            "A --first-measurement és a --baseline-run együtt nem adható: az első mérésnek nincs "
            "alapfutása, a többi az alapfutáshoz hasonlít (STATUS Q142)."
        )
    _refuse_if_marked(runs)
    _refuse_unlike(runs)
    if baseline_run is not None:
        _refuse_if_marked([baseline_run])
    found = baselines(runs, baseline_run, first_measurement=first_measurement)
    lines = [f"# Értékelő jelentés: {run_set}", ""]
    lines += _runs_section(runs) + _limits_section() + _metrics_section(runs, found)
    lines += _questions_section(runs)
    if baseline_run is not None:
        lines += ["## Összevetés az alapfutással", ""]
        for run in runs:
            lines += _comparison_section(compare_runs(baseline_run, run))
    lines += _lists_section(runs) + _references_section() + _sheet_pointer_section()
    return "\n".join(lines).rstrip() + "\n"
