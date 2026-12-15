"""The fixes of the package 17 review (STATUS Q146), one test or more per finding.

F1: the settings of the stack are read from the stack (`/ready` and the Ollama container), never
from the environment of the load client. F2 to F10: what a run folder must prove before it counts,
the memory window of the mmap rule, the order of the `run.json` write, the fingerprint of the
planned requests, the sliding window, the throughput, the double write, the command line and the
borders of the two switch rules.
"""

import json
import time
from pathlib import Path
from typing import Any

import pytest

from esco_hr_agent.config import Settings
from esco_hr_agent.loadtest import cli, matrix
from esco_hr_agent.loadtest.cli import EXIT_PART, RunOptions, WindowsHost, load_run
from esco_hr_agent.loadtest.client import LoadClient
from esco_hr_agent.loadtest.jobtexts import BUILT_IN_SEEDS
from esco_hr_agent.loadtest.matrix import (
    _finished,
    _Window,
    _write_requests,
    all_runs,
    comparable,
    first_requests,
    plan_fingerprint,
    stack_problems,
)
from esco_hr_agent.loadtest.metrics import render, summarise
from esco_hr_agent.loadtest.mix import PlannedRequest
from esco_hr_agent.loadtest.report import build_report, evaluate_switches, load_runs
from esco_hr_agent.loadtest.stack import ollama_cache_ram, parse_cache_ram, stack_settings
from esco_hr_agent.loadtest.switches import decide_cache_switch, decide_mmap_switch
from loadtest.fake_api import FakeApi, Reply
from loadtest.test_client import api_for, lines_of, settings_in
from loadtest.test_hardware import FakeSource
from loadtest.test_report import (
    CALIBRATION,
    NOW,
    full_set,
    profile,
    rec,
    row_stack,
    snapshot,
    trace,
    write_run,
)

GOOD_HOST = WindowsHost(8.0, 0.5)
T6_STACK = {"extraction_cache": "off", "use_mmap": False}


def run_of(run_id: str) -> Any:
    return next(run for run in all_runs() if run.run_id == run_id)


@pytest.fixture
def good_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "current_host", lambda: GOOD_HOST)


def real_api(requests: int, seed: int, stack: dict[str, Any] | None = None) -> FakeApi:
    api = api_for(requests, seed, mock=False)
    api.ready = {"ready": True, "mock": False, "reasons": [], "stack": stack or dict(T6_STACK)}
    return api


def t6_options(**changes: Any) -> RunOptions:
    run = run_of("T6")
    values: dict[str, Any] = {
        "base_url": "http://api",
        "requests": run.requests,
        "concurrency": run.concurrency,
        "seed": 1,
        "timeout_s": 30.0,
        "run_id": run.run_id,
        "seconds_per_request": run.seconds_per_request,
        "part_seconds": 0,
        "matrix": run,
    }
    return RunOptions(**{**values, **changes})


def messages(api: FakeApi) -> int:
    return sum(
        1 for method, path, _ in api.calls if method == "POST" and path.endswith("/messages")
    )


def folder_of(tmp_path: Path, run_id: str) -> Path:
    return tmp_path / "index" / "loadtest" / run_id


# --- F1: the stack settings come from the stack --------------------------------------------------


class Runner:
    """A fake `docker` command line: an answer per first two words, every call remembered."""

    def __init__(self, answers: dict[str, str | None]) -> None:
        self.answers = answers
        self.calls: list[list[str]] = []

    def __call__(self, command: Any) -> str | None:
        self.calls.append(list(command))
        return self.answers.get(" ".join(command[:2]))


def test_review_f1_the_cache_ram_is_read_from_the_one_ollama_container() -> None:
    runner = Runner(
        {
            "docker ps": "stack-ollama-1\n",
            "docker inspect": '["PATH=/usr/bin","LLAMA_ARG_CACHE_RAM=1024","HOME=/root"]',
        }
    )

    assert ollama_cache_ram(runner) == 1024
    listing, inspect = runner.calls
    assert "label=com.docker.compose.service=ollama" in listing
    assert inspect[-1] == "stack-ollama-1"


@pytest.mark.parametrize(
    "answers",
    [
        {"docker ps": None},  # no docker
        {"docker ps": ""},  # no ollama container
        {"docker ps": "a-ollama-1\nb-ollama-1\n", "docker inspect": '["LLAMA_ARG_CACHE_RAM=0"]'},
        {"docker ps": "stack-ollama-1", "docker inspect": '["PATH=/usr/bin"]'},  # not set
        {"docker ps": "stack-ollama-1", "docker inspect": '["LLAMA_ARG_CACHE_RAM=sok"]'},
        {"docker ps": "stack-ollama-1", "docker inspect": "not json"},
    ],
)
def test_review_f1_an_unreadable_cache_ram_is_unknown_never_a_default(
    answers: dict[str, str | None],
) -> None:
    assert ollama_cache_ram(Runner(answers)) is None


def test_review_f1_the_environment_list_is_parsed_by_its_exact_name() -> None:
    assert parse_cache_ram('["XLLAMA_ARG_CACHE_RAM=5","LLAMA_ARG_CACHE_RAM=0"]') == 0
    assert parse_cache_ram(None) is None


def test_review_f1_the_stack_settings_are_what_ready_and_the_container_say() -> None:
    ready = {"ready": True, "stack": {"extraction_cache": "off", "use_mmap": None}}

    assert stack_settings(ready, 1024) == {
        "extraction_cache": "off",
        "use_mmap": None,
        "llama_arg_cache_ram": 1024,
    }
    assert stack_settings({"ready": True}, None) == {}


def test_review_f1_a_row_is_checked_against_the_stack() -> None:
    t6 = {"extraction_cache": "off", "use_mmap": False, "llama_arg_cache_ram": 1024}

    assert stack_problems(run_of("T6"), t6) == []
    assert stack_problems(run_of("T3"), {**t6, "llama_arg_cache_ram": 0, "use_mmap": None}) == []
    assert stack_problems(run_of("T7"), {**t6, "llama_arg_cache_ram": 0, "use_mmap": True}) == []
    assert stack_problems(run_of("T1-c4"), {}) == []
    wrong = stack_problems(run_of("T7"), {**t6, "extraction_cache": "on"})
    assert [problem.split(":")[0] for problem in wrong] == [
        "EXTRACTION_CACHE",
        "LLAMA_ARG_CACHE_RAM",
        "USE_MMAP",
    ]


def test_review_f1_a_setting_the_stack_does_not_tell_is_a_problem_not_a_pass() -> None:
    problems = stack_problems(run_of("T6"), {})

    assert len(problems) == 3
    assert all("nem" in problem for problem in problems)


async def test_review_f1_a_row_whose_stack_differs_does_not_start_even_if_the_client_matches(
    tmp_path: Path, good_host: None, capsys: pytest.CaptureFixture[str]
) -> None:
    api = real_api(50, 1, {"extraction_cache": "on", "use_mmap": False})
    client_matches = Settings(
        llm_backend="ollama",
        app_mode="normal",
        data_dir=tmp_path,
        extraction_cache="off",
        llama_arg_cache_ram=1024,
    )

    code = await load_run(
        api.client(), client_matches, t6_options(), FakeSource(), cache_ram=lambda: 1024
    )

    assert code == 2
    assert "EXTRACTION_CACHE" in capsys.readouterr().err
    assert api.sessions == []


async def test_review_f1_a_row_starts_on_the_stack_settings_and_run_json_records_them(
    tmp_path: Path, good_host: None
) -> None:
    api = real_api(50, 1)

    code = await load_run(
        api.client(), settings_in(tmp_path), t6_options(), FakeSource(), cache_ram=lambda: 1024
    )

    document = json.loads((folder_of(tmp_path, "T6") / "run.json").read_text("utf-8"))
    assert code == 0
    assert document["stack"] == {
        "extraction_cache": "off",
        "use_mmap": False,
        "llama_arg_cache_ram": 1024,
    }


async def test_review_f1_a_row_does_not_start_when_the_container_cannot_be_read(
    tmp_path: Path, good_host: None, capsys: pytest.CaptureFixture[str]
) -> None:
    api = real_api(50, 1)

    code = await load_run(
        api.client(), settings_in(tmp_path), t6_options(), FakeSource(), cache_ram=lambda: None
    )

    assert code == 2
    assert "LLAMA_ARG_CACHE_RAM" in capsys.readouterr().err
    assert api.sessions == []


async def test_review_f1_a_resume_on_another_stack_is_refused(
    tmp_path: Path, good_host: None, capsys: pytest.CaptureFixture[str]
) -> None:
    api = real_api(50, 1)
    settings = settings_in(tmp_path)
    first = await load_run(
        api.client(),
        settings,
        t6_options(part_seconds=1e-9),
        FakeSource(),
        cache_ram=lambda: 1024,
    )
    before = messages(api)
    api.ready = {**api.ready, "stack": {"extraction_cache": "off", "use_mmap": True}}

    code = await load_run(
        api.client(),
        settings,
        t6_options(part_seconds=1e-9),
        FakeSource(),
        cache_ram=lambda: 1024,
    )

    assert first == EXIT_PART
    assert code == 2
    assert "USE_MMAP" in capsys.readouterr().err
    assert messages(api) == before


def test_review_f1_a_run_whose_recorded_stack_is_not_its_rows_decides_no_switch(
    tmp_path: Path,
) -> None:
    full_set(tmp_path)
    t6 = tmp_path / "T6" / "run.json"
    document = json.loads(t6.read_text("utf-8"))
    document["stack"] = row_stack("T3")  # T6 ran with the cache of T3: not a T6 at all
    t6.write_text(json.dumps(document), encoding="utf-8")

    found = evaluate_switches(load_runs(tmp_path))

    assert found.cache is None
    assert any("LLAMA_ARG_CACHE_RAM" in note for note in found.notes)


def test_review_f1_o1_is_not_measured_on_a_t4_that_ran_without_the_cache(tmp_path: Path) -> None:
    full_set(tmp_path)
    t4 = tmp_path / "T4" / "run.json"
    document = json.loads(t4.read_text("utf-8"))
    document["stack"] = row_stack("T3")
    t4.write_text(json.dumps(document), encoding="utf-8")

    text = build_report(load_runs(tmp_path), CALIBRATION, now=NOW)

    o1 = next(line for line in text.splitlines() if line.startswith("| O1"))
    assert "érvénytelen" in o1 and "EXTRACTION_CACHE" in o1


def test_review_f1_the_report_shows_the_measured_stack_of_every_run(tmp_path: Path) -> None:
    full_set(tmp_path)

    text = build_report(load_runs(tmp_path), CALIBRATION, now=NOW)

    section = text.split("### T6:")[1].split("### T7:")[0]
    assert "A stack beállítása (a /ready-ből és az Ollama-konténerből olvasva):" in section
    assert "llama_arg_cache_ram=1024" in section


# --- F2: what a run folder must prove ------------------------------------------------------------


def test_review_f2_a_folder_counts_only_with_its_own_matrix_run_id(tmp_path: Path) -> None:
    full_set(tmp_path)
    t6 = tmp_path / "T6" / "run.json"
    document = json.loads(t6.read_text("utf-8"))
    del document["matrix"]  # a free `run --run-id T6`
    t6.write_text(json.dumps(document), encoding="utf-8")
    skipped: list[str] = []

    runs = load_runs(tmp_path, skipped)

    assert "T6" not in runs
    assert skipped == ["T6"]


def test_review_f2_runs_on_another_hardware_profile_are_not_compared(tmp_path: Path) -> None:
    full_set(tmp_path)
    t6 = tmp_path / "T6" / "run.json"
    document = json.loads(t6.read_text("utf-8"))
    document["hardware_profile"] = {**profile(llama_arg_cache_ram=1024), "wsl": {"memory": "8GB"}}
    t6.write_text(json.dumps(document), encoding="utf-8")

    found = evaluate_switches(load_runs(tmp_path))

    assert found.cache is None
    assert any("wsl.memory" in note for note in found.notes)


def test_review_f2_the_three_switched_settings_may_differ_between_the_runs(
    tmp_path: Path,
) -> None:
    full_set(tmp_path)  # T6 has llama_arg_cache_ram=1024, T7 use_mmap=True in its profile

    found = evaluate_switches(load_runs(tmp_path))

    assert found.cache is not None and found.mmap is not None


# --- F3: the mmap memory of the same ten requests ----------------------------------------------


def mmap_runs(tmp_path: Path, control_first_ten_gib: float) -> Any:
    """The controls (STATUS Q159) carry snapshots outside the ten requests too, which never
    count: only the memory of the same requests is set against T7."""
    first_ten = [snapshot(f"{n}. kérés után", ollama_gib=control_first_ten_gib) for n in range(10)]
    later = [
        snapshot("30. kérés után", ollama_gib=6.0),
        snapshot("a rész indulása", ollama_gib=7.0),
    ]
    for control in ("K1", "K2"):
        write_run(
            tmp_path,
            control,
            [rec(n, 100.0, trace()) for n in range(10)],
            snapshots=[*first_ten, *later],
        )
    write_run(
        tmp_path,
        "T7",
        [rec(n, 100.0, trace()) for n in range(10)],
        hardware=profile(use_mmap=True),
        snapshots=[snapshot(f"{n}. kérés után", ollama_gib=2.5) for n in range(10)],
    )
    return evaluate_switches(load_runs(tmp_path)).mmap


def test_review_f3_the_mmap_memory_rule_compares_the_same_ten_requests(tmp_path: Path) -> None:
    decision = mmap_runs(tmp_path, 3.0)  # 3.0 -> 2.5 GiB on the same ten: 0.5 GiB saved

    assert decision is not None
    assert decision.conditions[1].met is False
    assert decision.switch is False


def test_review_f3_a_saving_on_the_same_ten_requests_still_switches(tmp_path: Path) -> None:
    decision = mmap_runs(tmp_path, 4.0)

    assert decision is not None and decision.switch is True


# --- F4: run.json is written after the resume is checked ---------------------------------------


async def test_review_f4_a_refused_resume_leaves_run_json_as_it_was(
    tmp_path: Path, good_host: None
) -> None:
    api = real_api(50, 1)
    settings = settings_in(tmp_path)
    await load_run(
        api.client(), settings, t6_options(part_seconds=1e-9), FakeSource(), cache_ram=lambda: 1024
    )
    path = folder_of(tmp_path, "T6") / "run.json"
    before = path.read_bytes()

    code = await load_run(
        api.client(),
        settings,
        t6_options(part_seconds=1e-9),
        FakeSource(frozenset({"cpu_model"})),
        cache_ram=lambda: 1024,
    )

    assert code == 2
    assert path.read_bytes() == before


# --- F5: the fingerprint of the planned requests -----------------------------------------------


def test_review_f5_the_fingerprint_names_the_whole_plan_and_its_first_ten() -> None:
    fifty = first_requests(50, 50, 1)
    ten = first_requests(10, 50, 1)

    whole, head = plan_fingerprint(fifty), plan_fingerprint(ten)

    assert whole["head_sha256"] == head["sha256"] == head["head_sha256"]
    assert whole["sha256"] != head["sha256"]
    assert plan_fingerprint(first_requests(50, 50, 2))["sha256"] != whole["sha256"]
    other_texts = first_requests(50, 50, 1, seeds=BUILT_IN_SEEDS[:3])
    assert plan_fingerprint(other_texts)["sha256"] != whole["sha256"]


async def test_review_f5_run_json_has_the_fingerprint_of_what_was_sent(
    tmp_path: Path, good_host: None
) -> None:
    api = real_api(50, 1)

    await load_run(
        api.client(), settings_in(tmp_path), t6_options(), FakeSource(), cache_ram=lambda: 1024
    )

    document = json.loads((folder_of(tmp_path, "T6") / "run.json").read_text("utf-8"))
    sent = first_requests(10, 50, 1, seeds=cli._seeds(settings_in(tmp_path)))
    assert document["plan"] == plan_fingerprint(sent)


async def test_review_f5_a_resume_with_other_planned_requests_is_refused(
    tmp_path: Path,
    good_host: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    api = real_api(50, 1)
    settings = settings_in(tmp_path)
    await load_run(
        api.client(), settings, t6_options(part_seconds=1e-9), FakeSource(), cache_ram=lambda: 1024
    )
    before = messages(api)
    monkeypatch.setattr(cli, "_seeds", lambda _settings: BUILT_IN_SEEDS[:3])  # the catalogue went

    code = await load_run(
        api.client(), settings, t6_options(part_seconds=1e-9), FakeSource(), cache_ram=lambda: 1024
    )

    assert code == 2
    assert "kérések" in capsys.readouterr().err
    assert messages(api) == before


def fingerprinted(plan: dict[str, Any] | None) -> dict[str, Any]:
    document: dict[str, Any] = {"seed": 1, "matrix": {"mix_total": 50}}
    if plan is not None:
        document["plan"] = plan
    return document


def test_review_f5_runs_with_other_texts_are_not_comparable() -> None:
    t3 = fingerprinted({"sha256": "fifty", "head_sha256": "ten", "head": 10})
    t3_records_ = [rec(n, 1.0, None) for n in range(50)]
    t6_records = [rec(n, 1.0, None) for n in range(10)]

    assert comparable(t3, fingerprinted({"sha256": "ten"}), t3_records_, t6_records) is True
    assert comparable(t3, fingerprinted({"sha256": "fifty"}), t3_records_, t3_records_) is True
    assert comparable(t3, fingerprinted({"sha256": "else"}), t3_records_, t6_records) is False
    assert comparable(t3, fingerprinted(None), t3_records_, t6_records) is False
    assert comparable(fingerprinted(None), fingerprinted(None), t3_records_, t6_records) is False


# --- F6 and F8: the window ------------------------------------------------------------------------


def job_requests(count: int) -> list[PlannedRequest]:
    return [PlannedRequest(n, "job_profile", f"job_profile:{n}", (), False) for n in range(count)]


def timed_api(slow: dict[int, float]) -> tuple[FakeApi, list[tuple[float, str]]]:
    """A fake API that remembers when each message arrived; `slow` delays some requests."""
    api = FakeApi()
    started: list[tuple[float, str]] = []
    for index, delay in slow.items():
        api.message_replies[f"job_profile:{index}"] = Reply(
            api.standard(f"job_profile:{index}").events, delay_s=delay
        )

    def arrived() -> None:
        body = api.calls[-1][2]
        started.append((time.perf_counter(), str(body["message"])))

    api.on_message = arrived
    return api, started


async def window_of(api: FakeApi, count: int, concurrency: int, **changes: Any) -> _Window:
    return _Window(
        LoadClient(api.client(), {}, timeout_s=30.0),
        job_requests(count),
        concurrency,
        lambda _started: None,
        **changes,
    )


async def test_review_f6_a_slow_request_does_not_hold_back_the_next_ones() -> None:
    api, started = timed_api({0: 0.6})
    window = await window_of(api, 4, 2)

    for item in range(4):
        await window.records_of(str(item))

    at = {message: moment for moment, message in started}
    slow_ends = at["job_profile:0"] + 0.6
    assert at["job_profile:2"] < slow_ends - 0.2
    assert at["job_profile:3"] < slow_ends - 0.2


async def test_review_f6_the_window_runs_at_most_two_concurrency_ahead_of_the_oldest() -> None:
    api, started = timed_api({0: 0.6})
    window = await window_of(api, 6, 2)

    for item in range(6):
        await window.records_of(str(item))

    at = {message: moment for moment, message in started}
    slow_ends = at["job_profile:0"] + 0.6
    assert at["job_profile:3"] < slow_ends - 0.2  # inside the window of four
    assert at["job_profile:4"] >= slow_ends - 0.05  # waits until the oldest is handed over


async def test_review_f6_the_window_still_keeps_the_concurrency() -> None:
    api, _started = timed_api({})
    window = await window_of(api, 12, 3)

    for item in range(12):
        await window.records_of(str(item))

    assert api.peak == 3


async def test_review_f8_the_part_clock_learns_the_own_time_of_each_request() -> None:
    api, _started = timed_api({0: 0.3, 1: 0.3})
    durations: list[float] = []
    window = await window_of(api, 2, 2, finished=durations.append, clock=time.perf_counter)

    await window.records_of("0")
    await window.records_of("1")  # it ended while the first was awaited: its wait is near zero

    assert len(durations) == 2
    assert min(durations) >= 0.25


# --- F7: the throughput --------------------------------------------------------------------------


def test_review_f7_the_throughput_counts_the_successful_requests_only() -> None:
    records = [rec(n, 1.0, None) for n in range(3)] + [rec(3, 1.0, None, status="error")]

    summary = summarise(records, wall_s=60.0, mock=False)

    assert summary.throughput_per_min == 3.0
    text = render(summary)
    assert "sikeres kérések" in text and "1 sikertelen" in text


# --- F9: a request is counted once ----------------------------------------------------------------


def test_review_f9_a_request_written_twice_is_counted_once(tmp_path: Path) -> None:
    state = tmp_path / "run.jsonl"
    item = {"kind": "item", "item": "0", "seconds": 1.0, "result": [rec(0, 1.0, None).to_json()]}
    state.write_text(
        json.dumps({"kind": "header"}) + "\n" + (json.dumps(item) + "\n") * 2, encoding="utf-8"
    )

    _write_requests(tmp_path / "requests.jsonl", state)

    assert len(_finished(state)) == 1
    assert len(lines_of(tmp_path / "requests.jsonl")) == 1


# --- F10: the command line, the lock, the baseline text, the borders, the fake API ---------------


@pytest.mark.parametrize(
    "argv",
    [
        ["run", "--requests", "-5"],
        ["run", "--requests", "0"],
        ["run", "--concurrency", "0"],
        ["run", "--timeout", "0"],
        ["matrix", "T3", "--part-seconds", "-1"],
    ],
)
def test_review_f10_a_number_out_of_range_is_a_message_not_a_traceback(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stop:
        cli.main(argv, env={})

    assert stop.value.code == 2
    err = capsys.readouterr().err
    assert "Traceback" not in err and ("legalább" in err or "pozitív" in err)


async def test_review_f10_the_summary_is_written_while_the_lock_is_held(
    tmp_path: Path, good_host: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = real_api(50, 1)
    held: list[bool] = []
    write = cli._write_json
    lock_file = tmp_path / "index" / "run.lock"

    def watched(path: Path, document: Any) -> None:
        if path.name == "summary.json":
            held.append(lock_file.exists())
        write(path, document)

    monkeypatch.setattr(cli, "_write_json", watched)

    await load_run(
        api.client(), settings_in(tmp_path), t6_options(), FakeSource(), cache_ram=lambda: 1024
    )

    assert held == [True]


def test_review_f10_the_baseline_line_says_whether_the_comparison_holds(tmp_path: Path) -> None:
    full_set(tmp_path)
    t7 = tmp_path / "T7" / "run.json"
    document = json.loads(t7.read_text("utf-8"))
    document["plan"] = {"sha256": "other-ten", "head_sha256": "other-ten", "head": 10}
    t7.write_text(json.dumps(document), encoding="utf-8")

    text = build_report(load_runs(tmp_path), CALIBRATION, now=NOW)

    t6 = text.split("### T6:")[1].split("### T7:")[0]
    t7_section = text.split("### T7:")[1].split("## ")[0]
    assert "Alap, amihez a számok mérve vannak: T3 (ugyanazok a kérések," in t6
    assert "T3 (érvénytelen összevetés" in t7_section


def test_review_f10_the_time_rule_holds_at_exactly_fifteen_percent() -> None:
    decision = decide_cache_switch([0.7] * 10, [0.595] * 10, 3.0, 0.5)

    assert decision.conditions[0].met is True
    assert decision.switch is True


def test_review_f10_a_decrease_just_below_the_border_does_not_read_fifteen_percent() -> None:
    decision = decide_cache_switch([100.0] * 10, [85.001] * 10, 3.0, 0.5)

    assert decision.conditions[0].met is False
    assert "15,0%" not in decision.conditions[0].detail


def test_review_f10_the_decode_and_memory_rules_hold_at_their_borders() -> None:
    at_border = decide_mmap_switch(8.4, 7.98, 3.3, 2.3)
    beyond = decide_mmap_switch(100.0, 94.999, 3.3, 2.31)

    assert [c.met for c in at_border.conditions] == [True, True]
    assert [c.met for c in beyond.conditions] == [False, False]
    assert "5,0%" not in beyond.conditions[0].detail


async def test_review_f10_a_session_without_an_occupation_fails_the_confirm_without_a_put(
    tmp_path: Path,
) -> None:
    api = FakeApi()
    api.session_body = {**api.session_body, "occupation_uri": None}
    client = LoadClient(api.client(), {"cv-1": "szöveg"}, timeout_s=30.0)

    records = await client.run_request(PlannedRequest(0, "cv_match", "cv_match:0", (), False))

    confirm = next(r for r in records if r.stage == "confirm")
    assert confirm.status == "error" and confirm.error == "no_occupation"
    assert not any(method == "PUT" for method, _path, _body in api.calls)


async def test_review_f10_the_fake_refuses_what_the_server_refuses() -> None:
    api = FakeApi()
    async with api.client() as http:
        approval = {"approval": {"decision": "approve", "draft_hash": "foreign"}}
        resumed = await http.post("/v1/runs/t1/resume", json=approval)
        other = {"occupation_uri": "http://data.europa.eu/esco/occupation/other", "items": []}
        confirmed = await http.put("/v1/sessions/s/confirmations", json=other)

    assert resumed.status_code == 422
    assert confirmed.status_code == 422


async def test_review_f6_the_engine_wires_the_part_clock_to_the_window(tmp_path: Path) -> None:
    """With two requests in flight the part learns 0.3 s each, not the 0 s wait of the second."""
    api, _started = timed_api({0: 0.3, 1: 0.3, 2: 0.3, 3: 0.3})

    outcome = await matrix.run_resumable(
        LoadClient(api.client(), {}, timeout_s=30.0),
        job_requests(4),
        directory=tmp_path,
        run_id="engine",
        profile={},
        concurrency=2,
        seconds_per_request=0.01,
        guard=None,
        part_seconds=0.5,
        emit=lambda _line: None,
    )

    # learned from the wait times (0.3 and 0) the part would start the third and fourth;
    # learned from the own times (0.3 each) it stops after the first two
    assert outcome.part_ended is True
    assert outcome.remaining == 2


def test_review_the_clocks_of_the_measurement_resolve_microseconds() -> None:
    """Q146: `time.monotonic` ticks in 15.6 ms steps on Windows with Python 3.12, which turned a
    fast request into 0 s (a part started one request too many) and put the ms latencies of the
    mock run on a 15.6 ms grid; every clock of the client and the engine is `perf_counter`."""
    import inspect

    from esco_hr_agent.loadtest import client, matrix

    defaults = [
        inspect.signature(client.LoadClient).parameters["clock"].default,
        inspect.signature(client.run_load).parameters["clock"].default,
        inspect.signature(matrix._Window).parameters["clock"].default,
        inspect.signature(matrix.run_resumable).parameters["clock"].default,
    ]

    assert all(clock is time.perf_counter for clock in defaults)
    assert time.get_clock_info("perf_counter").resolution <= 1e-6


async def test_review_f1_a_free_run_resumed_on_another_stack_is_refused(
    tmp_path: Path, good_host: None, capsys: pytest.CaptureFixture[str]
) -> None:
    """Q146: a run outside the matrix checks no row, but it goes on only on the stack it began on;
    the message names the setting that changed."""
    api = real_api(50, 1, {"extraction_cache": "on", "use_mmap": None})
    settings = settings_in(tmp_path)
    free = t6_options(matrix=None, run_id="free", part_seconds=1e-9)
    first = await load_run(api.client(), settings, free, FakeSource())
    before = messages(api)
    api.ready = {**api.ready, "stack": {"extraction_cache": "on", "use_mmap": True}}

    code = await load_run(api.client(), settings, free, FakeSource())

    assert first == EXIT_PART
    assert code == 2
    assert "USE_MMAP: None -> True" in capsys.readouterr().err
    assert messages(api) == before


def test_review_f1_a_mock_run_never_checks_the_stack() -> None:
    """Q146: the stack is a question of the real model; a mock row with settings is still not
    held back by a stack that cannot be read."""
    import dataclasses

    mock_row = dataclasses.replace(run_of("T6"), mock=True)

    assert stack_problems(mock_row, {}) == []
    assert stack_problems(mock_row, None) == []


def test_review_f5_the_fingerprint_sees_the_cvs_and_the_approval() -> None:
    """Q146: two plans that differ only in the CVs or in the approval are not the same requests."""
    import dataclasses

    planned = first_requests(10, 50, 1)
    other_cvs = [dataclasses.replace(planned[0], cv_ids=("cv-other",)), *planned[1:]]
    other_approval = [
        dataclasses.replace(planned[0], auto_approve=not planned[0].auto_approve),
        *planned[1:],
    ]

    whole = plan_fingerprint(planned)["sha256"]

    assert plan_fingerprint(other_cvs)["sha256"] != whole
    assert plan_fingerprint(other_approval)["sha256"] != whole
