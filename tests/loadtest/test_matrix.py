"""T-46 AC-1 to AC-3 and the resumable run (STATUS Q141): the matrix, its parts and its settings.

The API is the fake one of the T-45 tests; the model is never started. A part of a run is cut
short with a time budget that is gone after the first request (`part_seconds=1e-9`).
"""

import argparse
import json
import tomllib
from pathlib import Path
from typing import Any

import pytest

from esco_hr_agent.config import Settings
from esco_hr_agent.loadtest import cli
from esco_hr_agent.loadtest.cli import EXIT_PART, RunOptions, WindowsHost, load_run
from esco_hr_agent.loadtest.client import LoadClient
from esco_hr_agent.loadtest.matrix import (
    DEFAULT_PART_SECONDS,
    MATRIX,
    MemorySampler,
    _PartClock,
    all_runs,
    comparable,
    find_row,
    plan_text,
    planned_requests,
    read_records,
    read_snapshots,
    real_estimated_seconds,
    real_request_total,
    request_seconds,
    run_resumable,
    stack_problems,
    stage_record_from_json,
)
from esco_hr_agent.loadtest.memory import ContainerMemory, VmMemory
from esco_hr_agent.loadtest.metrics import StageRecord, TraceSummary
from esco_hr_agent.loadtest.mix import PlannedRequest
from loadtest.fake_api import FakeApi
from loadtest.test_client import api_for, lines_of, options, read_json, settings_in
from loadtest.test_hardware import FakeSource

GOOD_HOST = WindowsHost(8.0, 0.5)


def run_of(run_id: str) -> Any:
    return next(run for run in all_runs() if run.run_id == run_id)


# --- AC-1: the matrix --------------------------------------------------------------------------


def test_the_matrix_has_the_rows_of_the_design_without_the_optional_t2() -> None:
    assert [row.row for row in MATRIX] == ["T1", "T3", "T4", "T5", "K1", "T6", "T7", "K2"]
    assert find_row("t3") is MATRIX[1]
    assert find_row("T2") is None


def test_the_runs_have_the_request_counts_and_concurrency_of_the_design() -> None:
    shape = {run.run_id: (run.requests, run.concurrency, run.mock) for run in all_runs()}

    assert shape == {
        "T1-c1": (200, 1, True),
        "T1-c2": (200, 2, True),
        "T1-c4": (200, 4, True),
        "T1-c8": (200, 8, True),
        "T3": (50, 1, False),
        "T4": (50, 1, False),
        "T5-c2": (20, 2, False),
        "T5-c4": (20, 4, False),
        "K1": (10, 1, False),
        "T6": (10, 1, False),
        "T7": (10, 1, False),
        "K2": (10, 1, False),
    }


def test_the_real_model_answers_180_requests_with_the_two_controls_of_q159() -> None:
    assert real_request_total() == 180


def test_the_estimated_hours_are_those_of_the_design() -> None:
    hours = {row.row: round(row.estimated_seconds / 3600, 1) for row in MATRIX}

    assert hours == {
        "T1": 0.0,
        "T3": 2.5,
        "T4": 0.5,
        "T5": 0.4,
        "K1": 0.5,
        "T6": 0.5,
        "T7": 0.5,
        "K2": 0.5,
    }
    assert round(real_estimated_seconds() / 3600, 1) == 5.4


def test_the_uncached_runs_cost_179_seconds_a_request_and_the_cached_ones_38() -> None:
    seconds = {run.run_id: run.seconds_per_request for run in all_runs() if not run.mock}

    assert seconds == {
        "T3": 179.0,
        "T4": 38.0,
        "T5-c2": 38.0,
        "T5-c4": 38.0,
        "K1": 179.0,
        "T6": 179.0,
        "T7": 179.0,
        "K2": 179.0,
    }


def test_each_run_names_the_settings_it_needs() -> None:
    needs = {
        run.run_id: (run.extraction_cache, run.cache_ram, run.mmap)
        for run in all_runs()
        if not run.mock
    }

    assert needs == {
        "T3": ("off", 0, False),
        "T4": ("on", 0, False),
        "T5-c2": ("on", 0, False),
        "T5-c4": ("on", 0, False),
        "K1": ("off", 0, False),
        "T6": ("off", 1024, False),
        "T7": ("off", 0, True),
        "K2": ("off", 0, False),
    }


def test_every_run_has_a_baseline_it_is_set_against() -> None:
    baselines = {run.run_id: run.baseline for run in all_runs() if not run.mock}

    assert baselines == {
        "T3": None,
        "T4": "T3",
        "T5-c2": "T4",
        "T5-c4": "T4",
        "K1": "T3",
        "T6": "T3",
        "T7": "T3",
        "K2": "T3",
    }


def test_the_plan_prints_the_time_of_every_row_before_anything_runs() -> None:
    text = plan_text()

    assert "T3: Valódi LLM, kinyerési gyorsítótár nélkül" in text
    assert "50 kérés; becsült idő: 2 óra 29 perc" in text
    assert "T1: Mock LLM" in text and "becsült idő: percek" in text
    assert "180 kérés, becsült idő: 5 óra 25 perc" in text


# --- AC-3: the same 10 requests ----------------------------------------------------------------


def key_of(request: Any) -> tuple[int, str, str, tuple[str, ...], bool]:
    return (request.index, request.route, request.message, request.cv_ids, request.auto_approve)


@pytest.mark.parametrize("run_id", ["K1", "T6", "T7", "K2"])
def test_t6_t7_and_the_controls_are_the_first_ten_requests_of_t3(run_id: str) -> None:
    t3 = planned_requests(run_of("T3"), 7)
    other = planned_requests(run_of(run_id), 7)

    assert len(t3) == 50 and len(other) == 10
    assert [key_of(r) for r in other] == [key_of(r) for r in t3[:10]]
    assert [r.index for r in other] == list(range(10))


def test_t4_asks_the_same_fifty_requests_as_t3_and_t5_is_its_own_twenty() -> None:
    t3, t4 = planned_requests(run_of("T3"), 7), planned_requests(run_of("T4"), 7)
    t5 = planned_requests(run_of("T5-c2"), 7)

    assert [key_of(r) for r in t3] == [key_of(r) for r in t4]
    assert [key_of(r) for r in t5] == [key_of(r) for r in planned_requests(run_of("T5-c4"), 7)]
    assert len(t5) == 20


def test_another_seed_is_another_sequence_so_the_check_is_not_vacuous() -> None:
    same = [key_of(r) for r in planned_requests(run_of("T6"), 7)]
    other = [key_of(r) for r in planned_requests(run_of("T6"), 8)]

    assert same != other


def record(index: int, route: str = "job_profile", **changes: Any) -> StageRecord:
    values: dict[str, Any] = {
        "index": index,
        "route": route,
        "stage": "run",
        "status": "ok",
        "started_at": 0.0,
        "elapsed_ms": 1000.0,
        "first_content_ms": None,
        "http_status": None,
        "error": None,
        "segments": 1,
    }
    return StageRecord(**{**values, **changes})


def document(seed: int = 1, total: int = 50) -> dict[str, Any]:
    plan = {"sha256": "same-ten", "head_sha256": "same-ten", "head": 10}
    return {"seed": seed, "matrix": {"mix_total": total}, "plan": plan}


def test_runs_of_the_same_seed_and_mix_are_comparable() -> None:
    t3 = [record(i) for i in range(50)]
    t6 = [record(i) for i in range(10)]

    assert comparable(document(), document(), t3, t6) is True


@pytest.mark.parametrize(
    ("other_doc", "other_records"),
    [
        (document(seed=2), [record(i) for i in range(10)]),  # another seed
        (document(total=10), [record(i) for i in range(10)]),  # another mix
        (document(), [record(i) for i in range(9)] + [record(77)]),  # a request T3 did not ask
        (document(), [record(0, "cv_match")] + [record(i) for i in range(1, 10)]),  # another route
    ],
)
def test_another_sequence_is_an_invalid_comparison(
    other_doc: dict[str, Any], other_records: list[StageRecord]
) -> None:
    t3 = [record(i) for i in range(50)]

    assert comparable(document(), other_doc, t3, other_records) is False


def test_a_run_without_a_matrix_block_is_compared_by_its_request_count() -> None:
    free = {"seed": 1, "options": {"requests": 50}, "plan": document()["plan"]}

    assert comparable(free, document(), [record(0)], [record(0)]) is True


# --- the settings of a run ---------------------------------------------------------------------


def stack(cache: str = "off", cache_ram: int = 0, mmap: bool | None = False) -> dict[str, Any]:
    """The settings of the stack as the load client reads them (STATUS Q146)."""
    return {"extraction_cache": cache, "use_mmap": mmap, "llama_arg_cache_ram": cache_ram}


def test_the_settings_of_the_stack_must_match_the_row() -> None:
    assert stack_problems(run_of("T3"), stack()) == []
    assert stack_problems(run_of("T6"), stack(cache_ram=1024)) == []
    assert stack_problems(run_of("T7"), stack(mmap=True)) == []
    assert stack_problems(run_of("T4"), stack(cache="on")) == []


def test_every_difference_is_named() -> None:
    problems = stack_problems(run_of("T6"), stack(cache="on", mmap=True))

    assert len(problems) == 3
    assert "EXTRACTION_CACHE" in problems[0] and "LLAMA_ARG_CACHE_RAM" in problems[1]
    assert "USE_MMAP" in problems[2]


def test_a_mock_run_needs_no_settings() -> None:
    assert stack_problems(run_of("T1-c4"), stack(cache="on", mmap=True)) == []


# --- the record files --------------------------------------------------------------------------


def traced() -> TraceSummary:
    return TraceSummary({"plan": 5}, 2, 1, 300, 40, 7, 0, 1, 11, 22, 3)


def test_a_record_survives_the_trip_through_its_json() -> None:
    for original in (record(3, trace=traced()), record(4, status="error", http_status=500)):
        assert stage_record_from_json(json.loads(json.dumps(original.to_json()))) == original


def test_a_missing_records_file_is_no_records(tmp_path: Path) -> None:
    assert read_records(tmp_path / "nope.jsonl") == []
    assert read_snapshots(tmp_path / "nope.jsonl") == []


def test_the_time_of_a_request_is_the_sum_of_its_stages_and_a_failed_one_has_none() -> None:
    records = [
        record(0, elapsed_ms=2000.0),
        record(0, stage="confirm", elapsed_ms=500.0),
        record(1, status="error", elapsed_ms=900.0),
        record(1, "cv_match", stage="confirm", elapsed_ms=100.0, status="skipped"),
        record(2, elapsed_ms=1500.0),
    ]

    assert request_seconds(records) == {0: 2.5, 2: 1.5}


# --- AC-2: the run in parts --------------------------------------------------------------------


def real_options(**changes: Any) -> RunOptions:
    values: dict[str, Any] = {
        "requests": 6,
        "concurrency": 1,
        "seed": 2,
        "part_seconds": 1e-9,
        **changes,
    }
    return options(**values)


def messages(api: FakeApi) -> int:
    return sum(
        1 for method, path, _ in api.calls if method == "POST" and path.endswith("/messages")
    )


@pytest.fixture
def good_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "current_host", lambda: GOOD_HOST)


async def test_a_real_run_goes_in_parts_and_never_repeats_a_finished_request(
    tmp_path: Path, good_host: None, capsys: pytest.CaptureFixture[str]
) -> None:
    api = api_for(6, 2, mock=False)
    settings = settings_in(tmp_path)
    codes = []
    for _ in range(6):
        codes.append(await load_run(api.client(), settings, real_options(), FakeSource()))

    folder = tmp_path / "index" / "loadtest" / "run-a"
    assert codes == [EXIT_PART] * 5 + [0]
    assert messages(api) == 6  # six requests, six messages: none was asked twice
    records = lines_of(folder / "requests.jsonl")
    assert sorted({r["index"] for r in records}) == list(range(6))
    assert len([r for r in records if r["stage"] == "run"]) == 6
    shown = capsys.readouterr()
    assert "becsült hátralévő idő" in shown.out
    assert "futtasd ugyanazt a parancsot" in shown.err


async def test_the_same_command_continues_with_the_next_request(
    tmp_path: Path, good_host: None, capsys: pytest.CaptureFixture[str]
) -> None:
    api = api_for(6, 2, mock=False)
    settings = settings_in(tmp_path)

    first = await load_run(api.client(), settings, real_options(), FakeSource())
    started = read_json(tmp_path / "index" / "loadtest" / "run-a" / "run.json")["started_at"]
    second = await load_run(api.client(), settings, real_options(), FakeSource())

    folder = tmp_path / "index" / "loadtest" / "run-a"
    assert (first, second) == (EXIT_PART, EXIT_PART)
    assert sorted({r["index"] for r in lines_of(folder / "requests.jsonl")}) == [0, 1]
    assert "(indulás előtt kész: 1)" in capsys.readouterr().out
    run = read_json(folder / "run.json")
    assert run["started_at"] == started and len(run["parts"]) == 2
    assert read_json(folder / "summary.json")["requests"] == 2


async def test_a_resumed_run_has_the_same_records_as_one_that_ran_through(
    tmp_path: Path, good_host: None
) -> None:
    api = api_for(6, 2, mock=False)
    parted, whole = tmp_path / "parted", tmp_path / "whole"
    while (
        await load_run(api.client(), settings_in(parted), real_options(), FakeSource()) == EXIT_PART
    ):
        pass
    await load_run(
        api_for(6, 2, mock=False).client(),
        settings_in(whole),
        real_options(part_seconds=0),
        FakeSource(),
    )

    def shape(path: Path) -> list[tuple[int, str, str]]:
        found = lines_of(path / "index" / "loadtest" / "run-a" / "requests.jsonl")
        return [(r["index"], r["route"], r["stage"]) for r in found]

    assert shape(parted) == shape(whole)


async def test_a_finished_request_the_state_does_not_know_is_dropped_on_resume(
    tmp_path: Path, good_host: None
) -> None:
    api = api_for(6, 2, mock=False)
    settings = settings_in(tmp_path)
    await load_run(api.client(), settings, real_options(), FakeSource())
    path = tmp_path / "index" / "loadtest" / "run-a" / "requests.jsonl"
    last = path.read_text(encoding="utf-8").splitlines()[-1]
    stray = json.loads(last) | {"index": 99}
    with path.open("a", encoding="utf-8") as handle:  # a cut between the two files
        handle.write(json.dumps(stray) + "\n")

    await load_run(api.client(), settings, real_options(), FakeSource())

    assert 99 not in {r["index"] for r in lines_of(path)}


async def test_a_run_goes_on_only_with_the_options_it_started_with(
    tmp_path: Path, good_host: None, capsys: pytest.CaptureFixture[str]
) -> None:
    api = api_for(6, 2, mock=False)
    settings = settings_in(tmp_path)
    await load_run(api.client(), settings, real_options(), FakeSource())
    before = messages(api)

    code = await load_run(api.client(), settings, real_options(seed=9), FakeSource())

    assert code == 2
    assert "másik beállításokkal indult" in capsys.readouterr().err
    assert messages(api) == before


async def test_a_changed_hardware_profile_stops_the_resume_and_names_the_difference(
    tmp_path: Path, good_host: None, capsys: pytest.CaptureFixture[str]
) -> None:
    api = api_for(6, 2, mock=False)
    settings = settings_in(tmp_path)
    await load_run(api.client(), settings, real_options(), FakeSource())
    before = messages(api)

    code = await load_run(
        api.client(), settings, real_options(), FakeSource(frozenset({"cpu_model"}))
    )

    assert code == 2
    assert "cpu.model" in capsys.readouterr().err
    assert messages(api) == before


async def test_a_memory_guard_that_says_no_stops_the_run_and_it_can_be_continued(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    api = api_for(6, 2, mock=False)
    settings = settings_in(tmp_path)
    monkeypatch.setattr(cli, "current_host", lambda: GOOD_HOST)
    await load_run(api.client(), settings, real_options(), FakeSource())
    monkeypatch.setattr(cli, "current_host", lambda: WindowsHost(0.5, 0.5))

    code = await load_run(api.client(), settings, real_options(), FakeSource())

    assert code == 2
    assert "memóriaőre" in capsys.readouterr().err
    assert messages(api) == 1
    monkeypatch.setattr(cli, "current_host", lambda: GOOD_HOST)
    assert await load_run(api.client(), settings, real_options(), FakeSource()) == EXIT_PART
    assert messages(api) == 2


async def test_a_mock_run_is_not_cut_into_parts_by_default(tmp_path: Path) -> None:
    api = api_for(12, 3)

    code = await load_run(
        api.client(), settings_in(tmp_path), options(part_seconds=None), FakeSource()
    )

    assert code == 0
    assert messages(api) == 12


async def test_zero_part_seconds_means_no_limit_on_a_real_run(
    tmp_path: Path, good_host: None
) -> None:
    api = api_for(6, 2, mock=False)

    code = await load_run(
        api.client(), settings_in(tmp_path), real_options(part_seconds=0), FakeSource()
    )

    assert code == 0 and messages(api) == 6


async def test_a_real_run_without_a_part_option_gets_a_budget_that_fits_in_ten_minutes() -> None:
    assert DEFAULT_PART_SECONDS < 600
    unlimited = cli._part_seconds(options(part_seconds=None), mock=True)
    real = cli._part_seconds(options(part_seconds=None), mock=False)
    assert unlimited is None and real == DEFAULT_PART_SECONDS
    assert cli._part_seconds(options(part_seconds=-3.0), mock=False) is None


async def test_the_window_keeps_the_concurrency_and_loses_no_request(tmp_path: Path) -> None:
    api = api_for(12, 3)

    code = await load_run(
        api.client(), settings_in(tmp_path), options(requests=12, concurrency=4), FakeSource()
    )

    records = lines_of(tmp_path / "index" / "loadtest" / "run-a" / "requests.jsonl")
    assert code == 0
    assert api.peak == 4
    assert sorted({r["index"] for r in records if r["stage"] == "run"}) == list(range(12))


async def test_a_part_with_concurrency_two_ends_with_every_started_request_finished(
    tmp_path: Path, good_host: None
) -> None:
    api = api_for(6, 2, mock=False)
    settings = settings_in(tmp_path)
    parted = real_options(concurrency=2)

    codes = [await load_run(api.client(), settings, parted, FakeSource()) for _ in range(6)]

    assert codes == [EXIT_PART] * 5 + [0]
    assert messages(api) == 6
    records = lines_of(tmp_path / "index" / "loadtest" / "run-a" / "requests.jsonl")
    assert sorted({r["index"] for r in records if r["stage"] == "run"}) == list(range(6))


# --- the matrix run: backend, settings, lock, memory -------------------------------------------


def matrix_options(run_id: str, **changes: Any) -> RunOptions:
    run = run_of(run_id)
    return RunOptions(
        base_url="http://api",
        requests=run.requests,
        concurrency=run.concurrency,
        seed=1,
        timeout_s=30.0,
        run_id=run.run_id,
        seconds_per_request=run.seconds_per_request,
        matrix=run,
        **changes,
    )


def real_api(use_mmap: bool | None = None) -> FakeApi:
    """A real-model fake whose /ready reports the stack a row needs (STATUS Q146)."""
    api = api_for(50, 1, mock=False)
    api.ready["stack"] = {"extraction_cache": "off", "use_mmap": use_mmap}
    return api


def real_settings(tmp_path: Path) -> Settings:
    """The settings of the client: they no longer decide whether a row may start."""
    return Settings(llm_backend="ollama", app_mode="normal", data_dir=tmp_path)


async def test_a_matrix_run_writes_its_row_into_run_json(tmp_path: Path, good_host: None) -> None:
    api = real_api()
    settings = real_settings(tmp_path)

    code = await load_run(
        api.client(),
        settings,
        matrix_options("T6", part_seconds=0),
        FakeSource(),
        cache_ram=lambda: 1024,
    )

    run = read_json(tmp_path / "index" / "loadtest" / "T6" / "run.json")
    assert run["matrix"] == {"row": "T6", "run_id": "T6", "mix_total": 50}
    assert run["options"]["requests"] == 10
    assert code == 0


async def test_t6_sends_the_first_ten_requests_of_the_fifty(
    tmp_path: Path, good_host: None
) -> None:
    from esco_hr_agent.loadtest.mix import build_requests

    api = real_api()
    settings = real_settings(tmp_path)

    await load_run(
        api.client(),
        settings,
        matrix_options("T6", part_seconds=0),
        FakeSource(),
        cache_ram=lambda: 1024,
    )

    sent = [body["message"] for method, path, body in api.calls if path.endswith("/messages")]
    assert sent == [r.message for r in build_requests(50, 1)[:10]]


async def test_a_real_row_does_not_start_on_a_mock_api(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    api = api_for(50, 1, mock=True)
    settings = Settings(
        llm_backend="ollama", app_mode="normal", data_dir=tmp_path, extraction_cache="off"
    )

    code = await load_run(api.client(), settings, matrix_options("T3"), FakeSource())

    assert code == 2
    assert "a háttér mock, a(z) T3 futáshoz valódi kell" in capsys.readouterr().err
    assert api.sessions == []
    assert not (tmp_path / "index" / "loadtest").exists()


async def test_a_mock_row_does_not_start_on_a_real_api(
    tmp_path: Path, good_host: None, capsys: pytest.CaptureFixture[str]
) -> None:
    api = api_for(200, 1, mock=False)

    code = await load_run(
        api.client(), settings_in(tmp_path), matrix_options("T1-c1"), FakeSource()
    )

    assert code == 2
    assert "a háttér valódi, a(z) T1-c1 futáshoz mock kell" in capsys.readouterr().err
    assert api.sessions == []


async def test_a_row_with_other_settings_than_it_needs_does_not_start(
    tmp_path: Path, good_host: None, capsys: pytest.CaptureFixture[str]
) -> None:
    api = api_for(50, 1, mock=False)

    code = await load_run(api.client(), settings_in(tmp_path), matrix_options("T3"), FakeSource())

    assert code == 2
    assert "EXTRACTION_CACHE" in capsys.readouterr().err
    assert api.sessions == []


async def test_a_real_matrix_run_holds_the_lock_and_takes_memory_snapshots(
    tmp_path: Path, good_host: None
) -> None:
    api = real_api(use_mmap=True)
    lock = tmp_path / "index" / "run.lock"
    seen: list[bool] = []
    api.on_message = lambda: seen.append(lock.exists())
    settings = real_settings(tmp_path)

    await load_run(
        api.client(),
        settings,
        matrix_options("T7", part_seconds=0),
        FakeSource(),
        FakeMemory(),
        cache_ram=lambda: 0,
    )

    assert seen and all(seen) and not lock.exists()
    taken = read_snapshots(tmp_path / "index" / "loadtest" / "T7" / "memory.jsonl")
    assert len(taken) >= 1
    assert taken[0].label == "a rész indulása"
    assert taken[0].containers == (ContainerMemory("stack-ollama-1", 3 * 2**30, None, False),)
    assert taken[0].windows_free_gb == 4.0 and taken[0].commit_fraction == 0.6


async def test_a_mock_run_takes_no_memory_snapshot(tmp_path: Path) -> None:
    api = api_for(12, 3)

    await load_run(api.client(), settings_in(tmp_path), options(), FakeSource(), FakeMemory())

    assert not (tmp_path / "index" / "loadtest" / "run-a" / "memory.jsonl").exists()


class FakeMemory:
    def vm_memory(self) -> VmMemory | None:
        return VmMemory(6 * 2**30, 4 * 2**30, 0, 2 * 2**30, 0)

    def containers(self) -> tuple[ContainerMemory, ...] | None:
        return (ContainerMemory("stack-ollama-1", 3 * 2**30, None, False),)

    def windows_free_gb(self) -> float | None:
        return 4.0

    def commit_fraction(self) -> float | None:
        return 0.6


async def test_the_engine_takes_a_snapshot_at_the_start_and_after_every_request(
    tmp_path: Path,
) -> None:
    api = FakeApi()
    client = LoadClient(api.client(), {}, timeout_s=30.0)
    planned = [PlannedRequest(n, "job_profile", f"job_profile:{n}", (), False) for n in range(3)]
    path = tmp_path / "m.jsonl"

    await run_resumable(
        client,
        planned,
        directory=tmp_path,
        run_id="engine",
        profile={},
        concurrency=1,
        seconds_per_request=1.0,
        guard=None,
        part_seconds=None,
        emit=lambda _line: None,
        memory=MemorySampler(FakeMemory(), path, interval_s=0.0),
    )

    labels = [snapshot.label for snapshot in read_snapshots(path)]
    assert labels == ["a rész indulása", "0. kérés után", "1. kérés után", "2. kérés után"]


def test_the_sampler_takes_a_snapshot_at_most_every_interval(tmp_path: Path) -> None:
    now = [0.0]
    sampler = MemorySampler(
        FakeMemory(), tmp_path / "m.jsonl", interval_s=30.0, clock=lambda: now[0]
    )

    sampler.sample("a")
    now[0] = 10.0
    sampler.sample("b")  # too soon
    sampler.sample("c", force=True)
    now[0] = 41.0
    sampler.sample("d")

    assert [s.label for s in read_snapshots(tmp_path / "m.jsonl")] == ["a", "c", "d"]


# --- the commands ------------------------------------------------------------------------------


def matrix_args(row: str | None, **changes: Any) -> argparse.Namespace:
    values: dict[str, Any] = {
        "row": row,
        "base_url": "http://x:1",
        "seed": 3,
        "timeout": 20.0,
        "part_seconds": 100.0,
    }
    return argparse.Namespace(**{**values, **changes})


def test_the_matrix_command_without_a_row_prints_the_plan(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.run_matrix(settings_in(tmp_path), matrix_args(None))

    assert code == 0
    assert "180 kérés, becsült idő: 5 óra 25 perc" in capsys.readouterr().out


def test_an_unknown_row_is_a_message(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.run_matrix(settings_in(tmp_path), matrix_args("T9")) == 2
    assert "Ismeretlen mátrix-sor: T9" in capsys.readouterr().err


def test_a_row_prints_its_estimated_time_and_runs_each_of_its_runs_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[RunOptions] = []

    def fake_run(_settings: Settings, given: RunOptions) -> int:
        seen.append(given)
        return 0

    monkeypatch.setattr(cli, "run_loadtest", fake_run)

    code = cli.run_matrix(settings_in(tmp_path), matrix_args("T5"))

    assert code == 0
    assert [(o.run_id, o.requests, o.concurrency, o.seed) for o in seen] == [
        ("T5-c2", 20, 2, 3),
        ("T5-c4", 20, 4, 3),
    ]
    assert all(o.part_seconds == 100.0 and o.seconds_per_request == 38.0 for o in seen)
    assert all(o.matrix is not None for o in seen)
    assert "T5:" in capsys.readouterr().out


def test_a_part_that_is_not_finished_stops_the_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []

    def fake_run(_settings: Settings, given: RunOptions) -> int:
        seen.append(given.run_id)
        return EXIT_PART

    monkeypatch.setattr(cli, "run_loadtest", fake_run)

    assert cli.run_matrix(settings_in(tmp_path), matrix_args("T5")) == EXIT_PART
    assert seen == ["T5-c2"]


def test_the_command_line_hands_the_matrix_arguments_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[argparse.Namespace] = []

    def fake_matrix(_settings: Settings, args: argparse.Namespace) -> int:
        seen.append(args)
        return 0

    monkeypatch.setattr(cli, "run_matrix", fake_matrix)
    env = {"DATA_DIR": str(tmp_path)}

    cli.main(["matrix"], env=env)
    cli.main(["matrix", "t3", "--seed", "5", "--part-seconds", "120"], env=env)

    assert (seen[0].row, seen[0].seed, seen[0].part_seconds) == (None, 1, None)
    assert (seen[1].row, seen[1].seed, seen[1].part_seconds) == ("t3", 5, 120.0)


def test_the_poe_tasks_and_claude_rows_follow_the_loadtest_ones(repo_root: Path) -> None:
    project = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))
    tasks = project["tool"]["poe"]["tasks"]
    order = list(tasks)
    names = ["loadtest-matrix", "loadtest-report", "loadtest-switches"]

    for offset, (name, command) in enumerate(
        zip(names, ["matrix", "report", "switches"], strict=True)
    ):
        assert tasks[name]["cmd"] == f"python -m esco_hr_agent.loadtest.cli {command}"
        assert order.index(name) == order.index("loadtest") + 1 + offset
    rows = [
        line.split("`")[1]
        for line in (repo_root / "CLAUDE.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("| `uv run poe ")
    ]
    for offset, name in enumerate(names):
        assert rows.index(f"uv run poe {name}") == rows.index("uv run poe loadtest") + 1 + offset


# --- the engine in detail ----------------------------------------------------------------------


def engine_arguments(tmp_path: Path, api: FakeApi, **changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "directory": tmp_path,
        "run_id": "engine",
        "profile": {},
        "concurrency": 1,
        "seconds_per_request": 1.0,
        "guard": None,
        "part_seconds": None,
        "emit": lambda _line: None,
    }
    return {**values, **changes}


def job_requests(count: int) -> list[PlannedRequest]:
    return [PlannedRequest(n, "job_profile", f"job_profile:{n}", (), False) for n in range(count)]


async def test_the_wall_time_is_the_sum_of_the_seconds_the_state_file_has(tmp_path: Path) -> None:
    api = FakeApi()

    outcome = await run_resumable(
        LoadClient(api.client(), {}, timeout_s=30.0),
        job_requests(3),
        **engine_arguments(tmp_path, api),
    )

    lines = [
        json.loads(line) for line in (tmp_path / "engine.jsonl").read_text("utf-8").splitlines()
    ]
    seconds = [line["seconds"] for line in lines if line["kind"] == "item"]
    assert len(seconds) == 3 and outcome.wall_s == sum(seconds) > 0
    assert (outcome.remaining, outcome.part_ended, outcome.stopped_reason) == (0, False, None)


async def test_a_concurrency_below_one_is_refused_before_anything_is_written(
    tmp_path: Path,
) -> None:
    api = FakeApi()

    with pytest.raises(ValueError, match="concurrency"):
        await run_resumable(
            LoadClient(api.client(), {}, timeout_s=30.0),
            job_requests(1),
            **engine_arguments(tmp_path, api, concurrency=0),
        )

    assert not (tmp_path / "engine.jsonl").exists()


def test_a_request_is_not_started_if_it_would_not_end_inside_the_part() -> None:
    now = [0.0]
    fresh = _PartClock(100.0, 60.0, lambda: now[0])
    learned = _PartClock(100.0, 60.0, lambda: now[0])
    learned.finished(10.0)
    now[0] = 50.0

    assert fresh.over(1) is True  # 50 + the hint of 60 is more than 100
    assert learned.over(1) is False  # 50 + the 10 s the finished request took fits
    assert fresh.over(0) is False  # the first request of a part always starts
    assert _PartClock(None, 60.0, lambda: now[0]).over(5) is False


async def test_a_run_is_not_continued_with_another_request_count(
    tmp_path: Path, good_host: None, capsys: pytest.CaptureFixture[str]
) -> None:
    api = api_for(6, 2, mock=False)
    settings = settings_in(tmp_path)
    await load_run(api.client(), settings, real_options(), FakeSource())
    before = messages(api)

    code = await load_run(api.client(), settings, real_options(requests=8), FakeSource())

    assert code == 2
    assert "másik beállításokkal indult" in capsys.readouterr().err
    assert messages(api) == before


async def test_a_mock_run_prints_no_line_per_request(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    await load_run(api_for(12, 3).client(), settings_in(tmp_path), options(), FakeSource())

    assert "hátralévő idő" not in capsys.readouterr().out


async def test_the_part_budget_learns_from_the_requests_that_finished(tmp_path: Path) -> None:
    now = [0.0]
    api = FakeApi()
    api.on_message = lambda: now.__setitem__(0, now[0] + 10.0)  # every request takes 10 s

    outcome = await run_resumable(
        LoadClient(api.client(), {}, timeout_s=30.0),
        job_requests(12),
        **engine_arguments(
            tmp_path,
            api,
            part_seconds=100.0,
            seconds_per_request=60.0,
            clock=lambda: now[0],
        ),
    )

    # by the hint of 60 s the part would stop after 5 requests; the 10 s they really take let
    # it go on until a next one would not end inside the 100 s
    assert outcome.part_ended is True
    assert outcome.remaining == 2
