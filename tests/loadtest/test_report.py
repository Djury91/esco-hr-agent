"""T-46 AC-4 to AC-6, AC-10 to AC-12: the report, built from run folders written by hand.

The numbers are chosen so that every figure of the report is worked out by hand: the T3 requests
take 100 s each, with 40 s of prefill and 20 s of decode by the counters of the model server; the
calibration is 36 prefill token/s and 8.8 decode token/s, so the estimate is 60 s plus the
mock cost of 0.5 s, against 100 s measured.
"""

import argparse
import dataclasses
import datetime as dt
import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from esco_hr_agent.config import Settings
from esco_hr_agent.loadtest import cli
from esco_hr_agent.loadtest.estimate import Calibration, CalibrationUnavailable
from esco_hr_agent.loadtest.matrix import all_runs
from esco_hr_agent.loadtest.memory import ContainerMemory, MemorySnapshot, VmMemory
from esco_hr_agent.loadtest.metrics import (
    PERCENTILE_METHOD,
    THINK_TIME_NOTE,
    StageRecord,
    TraceSummary,
)
from esco_hr_agent.loadtest.report import (
    LoadedRun,
    build_report,
    evaluate_switches,
    load_runs,
    memory_peaks,
    switches_text,
    write_report,
)
from esco_hr_agent.loadtest.switches import NOT_A_PROPOSAL

NS = 1_000_000_000
DIGEST = "a" * 64
GIB = 2**30
NOW = dt.datetime(2026, 12, 20, 8, 0, tzinfo=dt.UTC)
CALIBRATION = Calibration(36.0, 8.8, 25.0, DIGEST, "2026-12-15T09:30:00+00:00")


def trace(
    *,
    calls: int = 2,
    prompt: int = 1440,
    output: int = 176,
    prefill_s: float = 40.0,
    decode_s: float = 20.0,
    nodes: dict[str, int] | None = None,
) -> TraceSummary:
    return TraceSummary(
        node_ms=nodes or {"extract": 90_000, "search": 10_000},
        llm_calls=calls,
        cache_hits=0,
        prompt_tokens=prompt,
        output_tokens=output,
        queue_ms=0,
        server_errors=0,
        repairs=0,
        prefill_ns=int(prefill_s * NS),
        decode_ns=int(decode_s * NS),
        client_retries=0,
    )


def rec(
    index: int,
    seconds: float,
    summary: TraceSummary | None,
    route: str = "job_profile",
    status: str = "ok",
) -> StageRecord:
    return StageRecord(
        index=index,
        route=route,
        stage="run",
        status=status,  # type: ignore[arg-type]
        started_at=float(index),
        elapsed_ms=seconds * 1000,
        first_content_ms=seconds * 500,
        http_status=None,
        error=None,
        segments=1,
        trace=summary,
    )


def snapshot(
    label: str = "s",
    *,
    ollama_gib: float = 3.0,
    free: float | None = 3.0,
    commit: float | None = 0.7,
    available_gib: float = 1.0,
    swap: int = 0,
) -> MemorySnapshot:
    return MemorySnapshot(
        label=label,
        taken_at="2026-12-20T07:00:00+00:00",
        vm=VmMemory(6 * GIB, 4 * GIB, 0, int(available_gib * GIB), swap),
        containers=(
            ContainerMemory("stack-ollama-1", int(ollama_gib * GIB), None, False),
            ContainerMemory("stack-api-1", int(1.2 * GIB), None, False),
        ),
        windows_free_gb=free,
        commit_fraction=commit,
    )


def profile(**settings: Any) -> dict[str, Any]:
    return {
        "cpu": {"model": "Test CPU", "physical_cores": 4},
        "model": {"tag": "gemma", "digest": DIGEST},
        "wsl": {"memory": "6GB"},
        "settings": {
            "llm_model": "gemma",
            "seed": 42,
            "num_thread": 4,
            "llama_arg_cache_ram": 0,
            "use_mmap": None,
            "extraction_cache": "off",
            **settings,
        },
    }


def row_stack(run_id: str) -> dict[str, Any]:
    """The stack settings the row of `run_id` needs, as the load client records them."""
    run = next(run for run in all_runs() if run.run_id == run_id)
    return {
        "extraction_cache": run.extraction_cache or "on",
        "use_mmap": run.mmap,
        "llama_arg_cache_ram": 0 if run.cache_ram is None else run.cache_ram,
    }


def row_plan(run_id: str) -> dict[str, Any]:
    """A fingerprint of the planned requests: T6 and T7 are the first ten of the T3 fifty."""
    run = next(run for run in all_runs() if run.run_id == run_id)
    if run.mock:
        return {"sha256": f"mock-{run.requests}", "head_sha256": "mock-head", "head": 10}
    if run.requests == 10:
        return {"sha256": "first-ten", "head_sha256": "first-ten", "head": 10}
    if run.requests == 50:
        return {"sha256": "all-fifty", "head_sha256": "first-ten", "head": 10}
    return {"sha256": f"own-{run.run_id}", "head_sha256": f"own-head-{run.run_id}", "head": 10}


def write_run(
    root: Path,
    run_id: str,
    records: Sequence[StageRecord],
    *,
    seed: int = 1,
    mock: bool = False,
    wall_s: float = 100.0,
    snapshots: Sequence[MemorySnapshot] = (),
    hardware: dict[str, Any] | None = None,
    stack: dict[str, Any] | None = None,
    plan: dict[str, Any] | None = None,
    matrix_run_id: str | None = None,
) -> None:
    run = next(run for run in all_runs() if run.run_id == run_id)
    folder = root / run_id
    folder.mkdir(parents=True)
    document = {
        "run_id": run_id,
        "seed": seed,
        "options": {"requests": run.requests, "concurrency": run.concurrency, "timeout_s": None},
        "matrix": {"row": run.row, "run_id": matrix_run_id or run_id, "mix_total": run.total},
        "server": {"ready": True, "mock": mock},
        "stack": row_stack(run_id) if stack is None else stack,
        "plan": row_plan(run_id) if plan is None else plan,
        "hardware_profile": hardware or profile(),
    }
    (folder / "run.json").write_text(json.dumps(document), encoding="utf-8")
    (folder / "requests.jsonl").write_text(
        "".join(json.dumps(r.to_json()) + "\n" for r in records), encoding="utf-8"
    )
    (folder / "summary.json").write_text(json.dumps({"wall_s": wall_s}), encoding="utf-8")
    if snapshots:
        (folder / "memory.jsonl").write_text(
            "".join(json.dumps(dataclasses.asdict(s)) + "\n" for s in snapshots), encoding="utf-8"
        )


def t3_records(count: int = 50) -> list[StageRecord]:
    return [rec(n, 100.0, trace()) for n in range(count)]


def write_controls(
    root: Path,
    seconds: tuple[float, float] = (100.0, 100.0),
    *,
    ollama_gib: tuple[float, float] = (4.0, 4.0),
    decode_s: float = 20.0,
) -> None:
    """The two controls K1 and K2 around T6 and T7: the first ten requests of T3 on its stack."""
    for run_id, each, gib in zip(("K1", "K2"), seconds, ollama_gib, strict=True):
        write_run(
            root,
            run_id,
            [rec(n, each, trace(decode_s=decode_s)) for n in range(10)],
            snapshots=[snapshot("0. kérés után", ollama_gib=gib)],
        )


def full_set(root: Path) -> None:
    """Every run of the matrix a report needs, with the numbers of the module text."""
    write_run(
        root,
        "T1-c1",
        [
            rec(n, 0.5, trace(calls=0, prompt=0, output=0, prefill_s=0, decode_s=0))
            for n in range(200)
        ],
        mock=True,
        wall_s=100.0,
        hardware=profile(),
    )
    write_run(
        root,
        "T3",
        t3_records(),
        wall_s=5000.0,
        snapshots=[snapshot("0. kérés után", ollama_gib=4.0)],
    )
    write_run(
        root,
        "T4",
        [
            rec(n, 20.0, trace(calls=1, prompt=720, output=88, prefill_s=20, decode_s=10))
            for n in range(50)
        ],
        wall_s=1000.0,
        hardware=profile(extraction_cache="on"),
        snapshots=[snapshot(available_gib=1.0), snapshot(available_gib=0.8)],
    )
    write_controls(root)
    write_run(
        root,
        "T6",
        [rec(n, 80.0, trace(prefill_s=30.0, decode_s=20.0)) for n in range(10)],
        wall_s=800.0,
        hardware=profile(llama_arg_cache_ram=1024),
        snapshots=[snapshot(free=3.0, commit=0.7), snapshot(free=2.5, commit=0.75)],
    )
    write_run(
        root,
        "T7",
        [rec(n, 100.0, trace(decode_s=20.5)) for n in range(10)],
        wall_s=1000.0,
        hardware=profile(use_mmap=True),
        snapshots=[snapshot("0. kérés után", ollama_gib=2.5)],
    )


@pytest.fixture
def runs(tmp_path: Path) -> dict[str, LoadedRun]:
    full_set(tmp_path)
    return load_runs(tmp_path)


def report(
    runs: dict[str, LoadedRun], calibration: Calibration | CalibrationUnavailable = CALIBRATION
) -> str:
    return build_report(runs, calibration, now=NOW)


# --- reading the runs --------------------------------------------------------------------------


def test_the_runs_that_have_their_files_are_read_and_the_others_are_not(
    runs: dict[str, LoadedRun],
) -> None:
    assert list(runs) == ["T1-c1", "T3", "T4", "K1", "T6", "T7", "K2"]
    t3 = runs["T3"]
    assert t3.summary.requests == 50 and t3.summary.wall_s == 5000.0
    assert runs["T1-c1"].summary.mock is True and t3.summary.mock is False
    assert len(t3.snapshots) == 1 and runs["T1-c1"].snapshots == ()


def test_a_folder_without_its_records_is_no_run(tmp_path: Path) -> None:
    (tmp_path / "T3").mkdir()
    (tmp_path / "T3" / "run.json").write_text("{}", encoding="utf-8")

    assert load_runs(tmp_path) == {}
    assert load_runs(tmp_path / "missing") == {}


# --- AC-5: the sections ------------------------------------------------------------------------


def test_the_report_has_every_section_of_the_card(runs: dict[str, LoadedRun]) -> None:
    text = report(runs)

    for heading in (
        "# Terheléses mérés (T-46)",
        "## Futások",
        "## Hardverprofil",
        "## Futásonként",
        "## Szűk keresztmetszet",
        "## Optimalizációk: várt és mért hatás",
        "## Memória",
        "## A két kapcsoló",
    ):
        assert heading in text
    for run_id in ("T1-c1", "T3", "T4", "T6", "T7"):
        assert f"### {run_id}:" in text


def test_every_run_shows_the_measures_of_the_design_through_the_shared_render(
    runs: dict[str, LoadedRun],
) -> None:
    text = report(runs)

    assert "Kérések: 50, hibás: 0 (hibaarány: 0.0%)" in text
    assert (
        "Átviteli sebesség: 0.6 kérés/perc (5000.0 mp alatt; csak a sikeres kérések, 0 "
        "sikertelen kimaradt)"
    ) in text
    assert "job_profile/run: ok 50, hiba 0, kihagyva 0; 100000 / 100000 / 100000" in text
    assert "első tartalom: 50000 / 50000 / 50000" in text
    assert "Csomópontonkénti időarány: extract 90.0%, search 10.0%" in text
    assert "Prefill aránya: 66.7%; decode aránya: 33.3%" in text
    assert "Sorban állás (queue_ms): 0 / 0 / 0" in text
    assert "5xx válaszok: 0" in text and "a kliens újrapróbálásai: 0" in text


def test_the_overview_table_gives_the_request_time_in_seconds(runs: dict[str, LoadedRun]) -> None:
    text = report(runs)

    assert "| T3 | valódi | 50 | 1 | 0,0% | 0,6 | 100,0 / 100,0 / 100,0 |" in text
    assert "| T1-c1 | mock | 200 | 1 | 0,0% |" in text


def test_the_report_says_which_percentile_method_and_that_think_time_is_left_out(
    runs: dict[str, LoadedRun],
) -> None:
    text = report(runs)

    assert PERCENTILE_METHOD in text
    assert THINK_TIME_NOTE in text


def test_the_report_is_made_of_the_measured_runs_only_when_none_is_missing_a_number() -> None:
    text = report({})

    assert "nincs adat (a futás még nem készült el)" in text
    assert "Nem állapítható meg: nincs valódi-modelles futás" in text
    assert "nincs adat: a T4 és a T5 még nem futott memóriamérővel" in text


# --- AC-6: profile, digest, settings, baseline -------------------------------------------------


def test_every_run_section_carries_profile_digest_settings_and_baseline(
    runs: dict[str, LoadedRun],
) -> None:
    text = report(runs)
    section = text.split("### T6:")[1].split("### T7:")[0]

    assert "Hardverprofil: `" in section
    assert f"modell digest: `{DIGEST}`" in section
    assert "llama_arg_cache_ram=1024" in section and "extraction_cache=off" in section
    assert (
        "Alap, amihez a számok mérve vannak: T3 (ugyanazok a kérések, azonos hardverprofil, "
        "a sor beállításai)"
    ) in section
    t3 = text.split("### T3:")[1].split("### T4:")[0]
    assert "a kalibrációs becslés" in t3
    mock = text.split("### T1-c1:")[1].split("### T3:")[0]
    assert "LLM nélküli költsége" in mock


def test_the_full_profile_is_there_and_the_differences_between_runs_are_named(
    runs: dict[str, LoadedRun],
) -> None:
    text = report(runs)
    profile_part = text.split("## Hardverprofil")[1].split("## Futásonként")[0]

    assert '"cpu"' in profile_part and "Test CPU" in profile_part
    assert "settings.llama_arg_cache_ram: 0 -> 1024" in profile_part
    assert "settings.use_mmap: None -> True" in profile_part


# --- AC-4: the estimate beside the measurement -------------------------------------------------


def test_the_estimate_is_worked_out_from_the_calibration_and_set_beside_the_measurement(
    runs: dict[str, LoadedRun],
) -> None:
    text = report(runs)
    section = text.split("### T3:")[1].split("### T4:")[0]

    # 1440 / 36 + 176 / 8.8 = 40 + 20 = 60 s, plus the mock cost of 0.5 s: 60.5 s against 100 s
    assert "| job_profile | 2,0 | 60,5 | 100,0 | -39,5% |" in section
    assert "BECSLÉS" in section and "nem mérés" in section


def test_a_mock_run_has_no_estimate_table(runs: dict[str, LoadedRun]) -> None:
    section = report(runs).split("### T1-c1:")[1].split("### T3:")[0]

    assert "Becslés és mérés" not in section


def test_without_a_calibration_there_is_no_estimate_and_no_made_up_one(
    runs: dict[str, LoadedRun],
) -> None:
    text = report(runs, CalibrationUnavailable("Nincs kalibráció (x): futtasd a poe calibrate-et."))

    assert "Nincs becslés: Nincs kalibráció" in text
    assert "60,5" not in text


def test_a_calibration_of_another_model_gives_no_estimate(runs: dict[str, LoadedRun]) -> None:
    other = dataclasses.replace(CALIBRATION, model_digest="b" * 64)

    assert "a kalibráció másik modell-digestre készült" in report(runs, other)


def test_without_a_mock_run_the_estimate_cell_is_empty_not_guessed(tmp_path: Path) -> None:
    write_run(tmp_path, "T3", t3_records())

    text = report(load_runs(tmp_path))

    assert "| job_profile | nincs adat | nincs adat | 100,0 | nincs adat |" in text


# --- AC-5: the bottleneck with evidence --------------------------------------------------------


def test_the_bottleneck_is_named_from_the_counters_with_its_evidence(
    runs: dict[str, LoadedRun],
) -> None:
    section = report(runs).split("## Szűk keresztmetszet")[1].split("## Optimalizációk")[0]

    assert "Szűk keresztmetszet: a modell prefill (a prompt feldolgozása)." in section
    assert "bizonyíték (T3): a modell számolása a kérések idejének 60,0%-a" in section
    assert "prefill aránya 66,7%, decode aránya 33,3%" in section
    assert "a legnagyobb csomópont: extract (90,0%)" in section
    assert "sorban állás (queue_ms p50 / p95 / p99): 0 / 0 / 0" in section


def test_the_bottleneck_is_decode_where_decode_is_larger(tmp_path: Path) -> None:
    write_run(
        tmp_path, "T3", [rec(n, 100.0, trace(prefill_s=10.0, decode_s=50.0)) for n in range(5)]
    )

    section = report(load_runs(tmp_path)).split("## Szűk keresztmetszet")[1]

    assert "a modell decode (a tokenek előállítása)" in section


def test_the_bottleneck_is_not_the_model_where_the_model_is_idle(tmp_path: Path) -> None:
    quiet = trace(prefill_s=1.0, decode_s=1.0, nodes={"retrieve": 80_000, "plan": 20_000})
    write_run(tmp_path, "T3", [rec(n, 100.0, quiet) for n in range(5)])

    section = report(load_runs(tmp_path)).split("## Szűk keresztmetszet")[1]

    assert "nem a modell; a legnagyobb csomópont: retrieve" in section


def test_the_concurrency_evidence_is_the_throughput_against_the_single_request_run(
    tmp_path: Path,
) -> None:
    write_run(tmp_path, "T3", t3_records(5))
    write_run(tmp_path, "T4", [rec(n, 20.0, trace()) for n in range(50)], wall_s=1000.0)
    write_run(tmp_path, "T5-c2", [rec(n, 20.0, trace()) for n in range(20)], wall_s=400.0)

    section = report(load_runs(tmp_path)).split("## Szűk keresztmetszet")[1].split("## Opt")[0]

    # T4: 50 per 1000 s = 3.0 per minute; T5-c2: 20 per 400 s = 3.0 per minute
    assert (
        "átvitel párhuzamosságnál (T5-c2): 3,0 kérés/perc a T4 3,0 kérés/percéhez képest (100,0%)"
        in section
    )


# --- AC-5: O1, O2, O5 --------------------------------------------------------------------------


def test_o1_o2_and_o5_come_with_their_expected_and_their_measured_effect(
    runs: dict[str, LoadedRun],
) -> None:
    text = report(runs)
    section = text.split("## Optimalizációk: várt és mért hatás")[1].split("## Memória")[0]

    assert "179 s -> 38 s" in section
    assert "T3 -> T4: 100,0 s -> 20,0 s (80,0% csökkenés)" in section
    assert "a közös előtag prefillje 47%-kal rövidebb" in section
    assert (
        "K1 és K2 -> T6: kérésidő 100,0 s -> 80,0 s (20,0% csökkenés); "
        "prefill kérésenként 40,0 s -> 30,0 s (25,0% csökkenés)"
    ) in section
    assert "O5 párhuzamos dekódolás" in section and "mérve, elvetve" in section


def test_an_optimisation_that_was_not_measured_says_so(tmp_path: Path) -> None:
    write_run(tmp_path, "T3", t3_records())

    section = report(load_runs(tmp_path)).split("## Optimalizációk")[1].split("## Memória")[0]

    assert "nincs mérve (a T3 vagy a T4 hiányzik)" in section
    assert "nincs mérve (nincs adat: hiányzik K1, K2, T6" in section


def test_o2_is_not_measured_on_another_sequence(tmp_path: Path) -> None:
    write_controls(tmp_path)
    write_run(tmp_path, "T6", [rec(n, 80.0, trace()) for n in range(10)], seed=2)

    section = report(load_runs(tmp_path)).split("## Optimalizációk")[1].split("## Memória")[0]

    assert "érvénytelen összehasonlítás (T6): a T6 nem a K1 ugyanazon kérései" in section


# --- AC-12 and the memory section --------------------------------------------------------------


def test_the_memory_section_gives_the_worst_values_per_run(runs: dict[str, LoadedRun]) -> None:
    section = report(runs).split("## Memória")[1].split("## A két kapcsoló")[0]

    assert "| T3 | 1 | stack-api-1 1,20, stack-ollama-1 4,00 | 3,00 | 70,0% |" in section
    assert "| T6 | 2 | stack-api-1 1,20, stack-ollama-1 3,00 | 2,50 | 75,0% |" in section


def test_a_vm_that_does_not_fit_gives_the_verdict_and_the_reserve_step(
    runs: dict[str, LoadedRun],
) -> None:
    section = report(runs).split("## Memória")[1].split("## A két kapcsoló")[0]

    # the T4 snapshots leave 0.8 GiB available: more than the 0.5 GiB limit, so it fits
    assert "**A 6 GB-os VM memóriája a terhelés alatt (T4 és T5, DESIGN 12.2):** Elfér" in section


def test_a_vm_with_too_little_free_memory_names_the_first_step_of_the_reserve(
    tmp_path: Path,
) -> None:
    write_run(
        tmp_path,
        "T4",
        [rec(0, 20.0, trace())],
        snapshots=[snapshot(available_gib=1.0), snapshot(available_gib=0.3)],
    )

    section = report(load_runs(tmp_path)).split("## Memória")[1].split("## A két")[0]

    assert "Nem fér el: a VM-ben 0,5 GB-nál kevesebb a szabad memória" in section
    assert "`use_mmap: true`" in section


def test_a_t5_that_stopped_the_vm_after_mmap_names_the_second_step(tmp_path: Path) -> None:
    write_run(
        tmp_path,
        "T5-c2",
        [rec(0, 20.0, trace())],
        hardware=profile(use_mmap=True),
        snapshots=[snapshot(swap=GIB)],
    )

    section = report(load_runs(tmp_path)).split("## Memória")[1].split("## A két")[0]

    assert "a VM cserehelyet használ" in section and "memory=7GB" in section


def test_the_peaks_of_no_snapshot_are_nothing_not_zero() -> None:
    peaks = memory_peaks([])

    assert peaks.snapshots == 0 and peaks.containers == {}
    assert peaks.min_windows_free_gb is None and peaks.max_commit is None
    assert peaks.ollama_gb is None


def test_the_ollama_peak_is_the_largest_over_the_snapshots_and_the_containers() -> None:
    peaks = memory_peaks(
        [snapshot(ollama_gib=2.0), snapshot(ollama_gib=3.5), snapshot(ollama_gib=1.0)]
    )

    assert peaks.ollama_gb == 3.5


def test_the_ollama_peak_is_the_big_container_not_the_small_init_one() -> None:
    both = dataclasses.replace(
        snapshot(ollama_gib=3.0),
        containers=(
            ContainerMemory("stack-ollama-init-1", GIB // 100, None, False),
            ContainerMemory("stack-ollama-1", 3 * GIB, None, False),
        ),
    )

    assert memory_peaks([both]).ollama_gb == 3.0


def test_unreadable_windows_numbers_are_none_in_the_peaks() -> None:
    peaks = memory_peaks([snapshot(free=None, commit=None)])

    assert peaks.min_windows_free_gb is None and peaks.max_commit is None
    assert peaks.ollama_gb == 3.0


# --- AC-7 to AC-11 in the report ---------------------------------------------------------------


def test_the_switches_are_decided_from_the_measured_runs(runs: dict[str, LoadedRun]) -> None:
    found = evaluate_switches(runs)

    assert found.notes == ()
    assert found.cache is not None and found.cache.switch is True
    assert found.mmap is not None and found.mmap.switch is True
    assert "100,0 s -> 80,0 s, csökkenés 20,0%" in found.cache.reason
    assert "2,50 GB" in found.cache.reason and "75,0%" in found.cache.reason
    assert "8,8 -> 8,6 token/s" in found.mmap.reason
    assert "4,00 -> 2,50 GB, különbség 1,50 GB" in found.mmap.reason


def test_the_report_shows_the_decisions_with_their_reasons_and_as_a_proposal(
    runs: dict[str, LoadedRun],
) -> None:
    section = report(runs).split("## A két kapcsoló")[1]

    assert "LLAMA_ARG_CACHE_RAM=1024: átáll;" in section
    assert "use_mmap: true: átáll;" in section
    assert NOT_A_PROPOSAL in section


def test_a_cache_that_does_not_pay_off_stays_off(tmp_path: Path) -> None:
    write_controls(tmp_path)
    write_run(tmp_path, "T6", [rec(n, 95.0, trace()) for n in range(10)], snapshots=[snapshot()])

    found = evaluate_switches(load_runs(tmp_path))

    assert found.cache is not None and found.cache.switch is False
    assert "nem teljesült: a kérések átlagos ideje legalább 15%-kal csökken" in found.cache.reason
    assert found.mmap is None


def test_the_border_of_fifteen_percent_comes_through_the_whole_chain(tmp_path: Path) -> None:
    write_controls(tmp_path)
    write_run(tmp_path, "T6", [rec(n, 85.0, trace()) for n in range(10)], snapshots=[snapshot()])
    other = tmp_path / "other"
    write_controls(other)
    write_run(other, "T6", [rec(n, 85.1, trace()) for n in range(10)], snapshots=[snapshot()])

    exact, just_short = evaluate_switches(load_runs(tmp_path)), evaluate_switches(load_runs(other))

    assert exact.cache is not None and exact.cache.switch is True
    assert just_short.cache is not None and just_short.cache.switch is False


def test_the_windows_memory_of_the_t6_run_decides_not_the_best_moment(tmp_path: Path) -> None:
    write_controls(tmp_path)
    write_run(
        tmp_path,
        "T6",
        [rec(n, 50.0, trace()) for n in range(10)],
        snapshots=[snapshot(free=4.0), snapshot(free=1.2), snapshot(free=4.0)],
    )

    found = evaluate_switches(load_runs(tmp_path))

    assert found.cache is not None and found.cache.switch is False
    assert "nem teljesült: a Windows szabad memóriája 1,5 GB felett marad (1,20 GB)" in (
        found.cache.reason
    )


def test_no_memory_snapshot_means_the_cache_stays_off(tmp_path: Path) -> None:
    write_controls(tmp_path)
    write_run(tmp_path, "T6", [rec(n, 50.0, trace()) for n in range(10)])

    found = evaluate_switches(load_runs(tmp_path))

    assert found.cache is not None and found.cache.switch is False
    assert "nincs adat" in found.cache.reason


def test_a_run_of_another_seed_is_no_comparison_and_decides_nothing(tmp_path: Path) -> None:
    write_controls(tmp_path)
    write_run(
        tmp_path, "T6", [rec(n, 50.0, trace()) for n in range(10)], seed=5, snapshots=[snapshot()]
    )

    found = evaluate_switches(load_runs(tmp_path))

    assert found.cache is None
    assert any("érvénytelen összehasonlítás" in note for note in found.notes)
    assert "nem dönthető el, a konfiguráció marad" in switches_text(load_runs(tmp_path))


def test_a_failed_request_of_the_ten_stops_the_decision(tmp_path: Path) -> None:
    records = [rec(n, 50.0, trace()) for n in range(9)] + [rec(9, 50.0, trace(), status="error")]
    write_controls(tmp_path)
    write_run(tmp_path, "T6", records, snapshots=[snapshot()])

    found = evaluate_switches(load_runs(tmp_path))

    assert found.cache is None
    assert any("közös, hibátlan kérései: 9 (kell: 10)" in note for note in found.notes)


# --- STATUS Q159: the switches are set against the adjacent controls, never against T3 ---------


def test_q159_without_the_two_controls_no_switch_is_decided_even_with_t3(tmp_path: Path) -> None:
    write_run(tmp_path, "T3", t3_records())
    write_run(tmp_path, "K1", [rec(n, 100.0, trace()) for n in range(10)])
    write_run(tmp_path, "T6", [rec(n, 50.0, trace()) for n in range(10)], snapshots=[snapshot()])

    found = evaluate_switches(load_runs(tmp_path))

    assert found.cache is None and found.mmap is None
    assert any("hiányzik K2" in note and "Q159" in note for note in found.notes)


def test_q159_a_slow_t3_does_not_turn_the_machine_drift_into_a_switch(tmp_path: Path) -> None:
    """The night of T-47: T3's first ten were 72 s, the controls 55.6 and 56.0 s, T6 51.7 s.
    Against T3 that is -28% (switch); against the controls -7.3% (stays off)."""
    write_run(tmp_path, "T3", [rec(n, 72.0, trace()) for n in range(50)])
    write_controls(tmp_path, (55.6, 56.0))
    write_run(tmp_path, "T6", [rec(n, 51.7, trace()) for n in range(10)], snapshots=[snapshot()])

    found = evaluate_switches(load_runs(tmp_path))

    assert found.cache is not None and found.cache.switch is False
    assert "55,8 s -> 51,7 s, csökkenés 7,3%" in found.cache.reason


def test_q159_the_memory_saving_of_mmap_must_hold_against_each_control(tmp_path: Path) -> None:
    write_controls(tmp_path, ollama_gib=(4.0, 3.25))
    write_run(
        tmp_path,
        "T7",
        [rec(n, 100.0, trace(decode_s=20.0)) for n in range(10)],
        hardware=profile(use_mmap=True),
        snapshots=[snapshot("0. kérés után", ollama_gib=2.5)],
    )

    found = evaluate_switches(load_runs(tmp_path))

    assert found.mmap is not None and found.mmap.switch is False
    # against the smaller control: 0.75 GiB (against their mean it would be 1.125, a switch)
    assert "3,25 -> 2,50 GB, különbség 0,75 GB" in found.mmap.reason


def test_q159_the_o2_line_of_the_report_is_not_set_against_t3(runs: dict[str, LoadedRun]) -> None:
    assert "T3 első 10" not in report(runs)


def test_the_mmap_rule_needs_the_counters_of_both_runs(tmp_path: Path) -> None:
    write_controls(tmp_path, decode_s=0.0)
    write_run(tmp_path, "T7", [rec(n, 100.0, trace()) for n in range(10)])

    found = evaluate_switches(load_runs(tmp_path))

    assert found.mmap is not None and found.mmap.switch is False
    assert "nincs mért decode-sebesség" in found.mmap.reason


def test_deciding_changes_nothing_on_disk(tmp_path: Path) -> None:
    full_set(tmp_path)
    before = sorted(
        (p.relative_to(tmp_path), p.read_bytes()) for p in tmp_path.rglob("*") if p.is_file()
    )

    switches_text(load_runs(tmp_path))
    report(load_runs(tmp_path))

    after = sorted(
        (p.relative_to(tmp_path), p.read_bytes()) for p in tmp_path.rglob("*") if p.is_file()
    )
    assert before == after


# --- the commands ------------------------------------------------------------------------------


def report_args(root: Path, output: Path) -> argparse.Namespace:
    return argparse.Namespace(root=root, output=output)


def test_the_report_command_writes_the_file_in_one_step(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, output = tmp_path / "runs", tmp_path / "docs" / "loadtest.md"
    full_set(root)
    settings = Settings(data_dir=tmp_path / "data")

    code = cli.run_report(settings, report_args(root, output))

    text = output.read_text(encoding="utf-8")
    assert code == 0
    assert text.startswith("# Terheléses mérés (T-46)")
    assert "Nincs becslés: Nincs kalibráció" in text  # no calibration.json in the data dir
    assert not output.with_suffix(".tmp").exists()
    assert f"Jelentés: {output} (7 futás)" in capsys.readouterr().out


def test_the_report_command_uses_the_calibration_file_of_the_data_dir(tmp_path: Path) -> None:
    root, output = tmp_path / "runs", tmp_path / "loadtest.md"
    full_set(root)
    index = tmp_path / "data" / "index"
    index.mkdir(parents=True)
    (index / "calibration.json").write_text(
        json.dumps(
            {
                "prefill_tps": 36.0,
                "decode_tps": 8.8,
                "embed_dps": 25.0,
                "model_digest": DIGEST,
                "measured_at": "x",
            }
        ),
        encoding="utf-8",
    )

    cli.run_report(Settings(data_dir=tmp_path / "data"), report_args(root, output))

    assert "| job_profile | 2,0 | 60,5 | 100,0 | -39,5% |" in output.read_text(encoding="utf-8")


def test_the_report_command_writes_nothing_without_a_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "loadtest.md"

    code = cli.run_report(Settings(data_dir=tmp_path), report_args(tmp_path / "none", output))

    assert code == 2
    assert not output.exists()
    assert "Semmi nem íródott" in capsys.readouterr().err


def test_a_report_that_is_overwritten_is_replaced_whole(tmp_path: Path) -> None:
    output = tmp_path / "loadtest.md"
    output.write_text("régi", encoding="utf-8")

    write_report(output, "új\n")

    assert output.read_text(encoding="utf-8") == "új\n"


def test_the_switches_command_prints_the_proposal_and_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "runs"
    full_set(root)

    code = cli.run_switches(Settings(data_dir=tmp_path), argparse.Namespace(root=root))

    shown = capsys.readouterr().out
    assert code == 0
    assert "LLAMA_ARG_CACHE_RAM=1024: átáll;" in shown and "use_mmap: true: átáll;" in shown
    assert NOT_A_PROPOSAL in shown


def test_the_switches_command_without_a_run_is_a_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.run_switches(Settings(data_dir=tmp_path), argparse.Namespace(root=tmp_path / "x"))

    assert code == 2
    assert "nincs miből dönteni" in capsys.readouterr().err


def test_the_command_line_knows_the_report_and_the_switches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[str, argparse.Namespace]] = []

    def fake(name: str) -> Callable[[Settings, argparse.Namespace], int]:
        def run(_settings: Settings, args: argparse.Namespace) -> int:
            seen.append((name, args))
            return 0

        return run

    monkeypatch.setattr(cli, "run_report", fake("report"))
    monkeypatch.setattr(cli, "run_switches", fake("switches"))
    env = {"DATA_DIR": str(tmp_path)}

    cli.main(["report", "--root", "r", "--output", "o.md"], env=env)
    cli.main(["switches"], env=env)

    assert seen[0][0] == "report" and seen[0][1].output == Path("o.md")
    assert seen[1][0] == "switches" and seen[1][1].root is None
