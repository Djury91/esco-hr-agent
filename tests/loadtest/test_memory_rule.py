"""The memory snapshot, the rule of DESIGN 12.2 and the report (T-29, AC-2, AC-3, AC-4, AC-9).

Every source of a number is a fake here; nothing reads the host and no Docker runs.
"""

import datetime as dt
import json
import re
import sys
import time
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest

from esco_hr_agent.config import Settings
from esco_hr_agent.loadtest.memory import (
    GIB,
    MIB,
    Action,
    ApiLoad,
    ContainerMemory,
    MemorySnapshot,
    Reason,
    Status,
    SystemSnapshotSource,
    Tools,
    VmMemory,
    evaluate_memory,
    main,
    measure,
    memory_setting_gb,
    parse_docker_stats,
    parse_free,
    parse_oom_flags,
    parse_size,
    render_report,
    run_measure_memory,
    take_snapshot,
    worst_verdict,
)
from esco_hr_agent.loadtest.runguard import AlreadyRunning, RunLock

HALF_GB = GIB // 2
FREE_M = """\
               total        used        free      shared  buff/cache   available
Mem:            5930        1234        3000          10        1696        4400
Swap:           2048           0        2048
"""


def vm(
    available: int | None = 2 * GIB, swap_used: int | None = 0, total: int = 6 * GIB
) -> VmMemory:
    return VmMemory(
        total_bytes=total,
        used_bytes=4 * GIB,
        free_bytes=GIB,
        available_bytes=available,
        swap_used_bytes=swap_used,
    )


def snap(
    machine: VmMemory | None = None,
    containers: tuple[ContainerMemory, ...] | None = (ContainerMemory("api", GIB, 6 * GIB, False),),
    free_gb: float | None = 4.0,
    commit: float | None = 0.6,
    label: str = "x",
) -> MemorySnapshot:
    return MemorySnapshot(
        label=label,
        taken_at="2026-12-15T10:00:00+00:00",
        vm=machine if machine is not None else vm(),
        containers=containers,
        windows_free_gb=free_gb,
        commit_fraction=commit,
    )


def box(name: str = "api", oom: bool | None = False) -> ContainerMemory:
    return ContainerMemory(name, usage_bytes=GIB, limit_bytes=6 * GIB, oom_killed=oom)


class FakeSnapshots:
    def __init__(self, snapshots: list[MemorySnapshot] | None = None) -> None:
        self.calls = 0
        self._queue = snapshots

    def _current(self) -> MemorySnapshot:
        if self._queue is None:
            return snap()
        return self._queue[min(self.calls - 1, len(self._queue) - 1)]

    def vm_memory(self) -> VmMemory | None:
        self.calls += 1
        return self._current().vm

    def containers(self) -> tuple[ContainerMemory, ...] | None:
        return self._current().containers

    def windows_free_gb(self) -> float | None:
        return self._current().windows_free_gb

    def commit_fraction(self) -> float | None:
        return self._current().commit_fraction


# --------------------------------------------------------------------------------------- AC-2


def test_snapshot_collects_every_source() -> None:
    source = FakeSnapshots([snap(containers=(box("api"), box("qdrant")), free_gb=3.2, commit=0.71)])
    when = dt.datetime(2026, 12, 15, 10, 30, tzinfo=dt.UTC)

    taken = take_snapshot(source, "indítás után", clock=lambda: when)

    assert taken.label == "indítás után"
    assert taken.taken_at == "2026-12-15T10:30:00+00:00"
    assert taken.vm == vm()
    assert [c.name for c in taken.containers or ()] == ["api", "qdrant"]
    assert taken.windows_free_gb == 3.2
    assert taken.commit_fraction == 0.71


def test_snapshot_keeps_unreadable_sources_as_none() -> None:
    nothing = MemorySnapshot("x", "t", None, None, None, None)

    taken = take_snapshot(FakeSnapshots([nothing]), "x")

    assert (taken.vm, taken.containers, taken.windows_free_gb, taken.commit_fraction) == (
        None,
        None,
        None,
        None,
    )


def test_parse_free_reads_mem_and_swap_in_bytes() -> None:
    parsed = parse_free(FREE_M)

    assert parsed == VmMemory(
        total_bytes=5930 * MIB,
        used_bytes=1234 * MIB,
        free_bytes=3000 * MIB,
        available_bytes=4400 * MIB,
        swap_used_bytes=0,
    )


def test_parse_free_swap_used_is_the_second_swap_column() -> None:
    text = FREE_M.replace("Swap:           2048           0        2048", "Swap: 2048 300 1748")

    parsed = parse_free(text)

    assert parsed is not None
    assert parsed.swap_used_bytes == 300 * MIB


def test_parse_free_without_an_available_column_leaves_it_none() -> None:
    text = "total used free shared buffers\nMem: 5930 1234 3000 10 99\nSwap: 0 0 0\n"

    parsed = parse_free(text)

    assert parsed is not None
    assert parsed.available_bytes is None
    assert parsed.free_bytes == 3000 * MIB


@pytest.mark.parametrize("text", ["", "free: not found", "Mem: 1 2 3\n"])
def test_parse_free_garbage_is_none(text: str) -> None:
    assert parse_free(text) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1.5GiB", int(1.5 * GIB)),
        ("512MiB", 512 * MIB),
        ("100KiB", 100 * 1024),
        ("0B", 0),
        ("2GB", 2 * 10**9),
        (" 3.2 MiB ", int(3.2 * MIB)),
        ("", None),
        ("lots", None),
        ("5XB", None),
    ],
)
def test_parse_size(text: str, expected: int | None) -> None:
    assert parse_size(text) == expected


def test_parse_docker_stats_reads_usage_and_limit() -> None:
    lines = "\n".join(
        [
            json.dumps({"Name": "api", "MemUsage": "1.2GiB / 5.79GiB"}),
            json.dumps({"Name": "qdrant", "MemUsage": "200MiB / 5.79GiB"}),
            "not json",
            json.dumps({"Name": "ui"}),
        ]
    )

    stats = parse_docker_stats(lines)

    assert stats == {
        "api": (int(1.2 * GIB), int(5.79 * GIB)),
        "qdrant": (200 * MIB, int(5.79 * GIB)),
    }


def test_parse_oom_flags() -> None:
    assert parse_oom_flags("/api false 0\n/ollama true 0\nnoise\n/x maybe 0\n/y false") == {
        "api": False,
        "ollama": True,
    }


def test_a_restarted_container_has_an_unknown_oom_state() -> None:
    """Review: a restart (`restart: unless-stopped`) clears `OOMKilled`; it is not "fits"."""
    flags = parse_oom_flags("/esco-api-1 false 0\n/esco-ollama-1 false 2\n/esco-ui-1 true 1")

    assert flags == {"esco-api-1": False, "esco-ollama-1": None, "esco-ui-1": True}
    assert evaluate_memory(snap(containers=(box("ollama", oom=None),))).status is Status.UNKNOWN


def test_the_inspect_command_asks_for_the_restart_count() -> None:
    runner = FakeRunner(DOCKER_ANSWERS)

    SystemSnapshotSource(runner=runner).containers()

    inspect = next(call for call in runner.calls if call[:2] == ["docker", "inspect"])
    assert "{{.RestartCount}}" in " ".join(inspect)


def test_no_container_at_all_is_unknown_not_fits() -> None:
    """Review: docker answered, but no container of the stack is there (stack down)."""
    found = SystemSnapshotSource(
        runner=FakeRunner({"docker ps": "", "docker stats": ""})
    ).containers()

    verdict = evaluate_memory(snap(containers=found))

    assert found == ()
    assert verdict.status is Status.UNKNOWN
    assert "konténer" in verdict.message


class FakeRunner:
    """Answers a command by its first words; records every call."""

    def __init__(self, answers: Mapping[str, str | None]) -> None:
        self.answers = answers
        self.calls: list[list[str]] = []

    def __call__(self, args: Any) -> str | None:
        command = list(args)
        self.calls.append(command)
        for prefix, answer in self.answers.items():
            if " ".join(command).startswith(prefix):
                return answer
        return None


DOCKER_ANSWERS = {
    "docker ps": "esco-api-1\nesco-ollama-1",
    "docker stats": "\n".join(
        [
            json.dumps({"Name": "esco-api-1", "MemUsage": "1GiB / 6GiB"}),
            json.dumps({"Name": "esco-ollama-1", "MemUsage": "4GiB / 6GiB"}),
        ]
    ),
    "docker inspect": "/esco-api-1 false 0\n/esco-ollama-1 true 0",
}


def test_containers_join_stats_and_the_oom_flag() -> None:
    runner = FakeRunner(DOCKER_ANSWERS)
    source = SystemSnapshotSource(runner=runner)

    found = source.containers()

    assert found == (
        ContainerMemory("esco-api-1", GIB, 6 * GIB, False),
        ContainerMemory("esco-ollama-1", 4 * GIB, 6 * GIB, True),
    )


def test_a_stopped_container_is_listed_without_usage() -> None:
    answers = dict(DOCKER_ANSWERS)
    answers["docker stats"] = json.dumps({"Name": "esco-api-1", "MemUsage": "1GiB / 6GiB"})
    source = SystemSnapshotSource(runner=FakeRunner(answers))

    found = source.containers() or ()

    assert found[1] == ContainerMemory("esco-ollama-1", None, None, True)


def test_containers_are_none_when_docker_does_not_answer() -> None:
    assert SystemSnapshotSource(runner=FakeRunner({})).containers() is None


def test_containers_are_filtered_by_compose_project_and_run_without_a_shell() -> None:
    runner = FakeRunner(DOCKER_ANSWERS)

    SystemSnapshotSource(runner=runner, project="esco").containers()

    listing = next(call for call in runner.calls if call[:2] == ["docker", "ps"])
    assert "label=com.docker.compose.project=esco" in listing
    assert all(isinstance(part, str) for call in runner.calls for part in call)


def test_only_read_only_docker_commands_are_used() -> None:
    runner = FakeRunner(DOCKER_ANSWERS)
    source = SystemSnapshotSource(runner=runner)

    source.containers()
    source.vm_memory()

    verbs = {call[1] for call in runner.calls if call[0] == "docker"}
    assert verbs <= {"ps", "stats", "inspect"}
    assert not any(
        part in ("rm", "kill", "stop", "restart", "exec", "run") for c in runner.calls for part in c
    )


def test_vm_memory_goes_through_the_candidate_commands_until_one_parses() -> None:
    answers: dict[str, str | None] = {"wsl -e free": FREE_M, "free": FREE_M}
    runner = FakeRunner(answers)

    parsed = SystemSnapshotSource(runner=runner).vm_memory()

    assert parsed is not None
    assert parsed.total_bytes == 5930 * MIB
    assert runner.calls[-1][-2:] == ["free", "-m"]


OLD_FREE = """\
             total       used       free     shared    buffers     cached
Mem:          5930       1234       3000         10        100       1596
Swap:         2048          0       2048
"""


def test_vm_memory_goes_on_when_a_command_has_no_available_column() -> None:
    """Review: a `free` without `available` (busybox, old procps) does not end the search."""
    runner = FakeRunner({"first": OLD_FREE, "second": FREE_M})
    source = SystemSnapshotSource(runner=runner, vm_commands=[["first"], ["second"]])

    parsed = source.vm_memory()

    assert parsed is not None
    assert parsed.available_bytes == 4400 * MIB


def test_vm_memory_without_any_available_column_keeps_the_totals() -> None:
    runner = FakeRunner({"first": OLD_FREE, "second": OLD_FREE})
    source = SystemSnapshotSource(runner=runner, vm_commands=[["first"], ["second"]])

    parsed = source.vm_memory()

    assert parsed is not None
    assert parsed.available_bytes is None
    assert parsed.total_bytes == 5930 * MIB
    assert [call[0] for call in runner.calls] == ["first", "second"]


def test_vm_memory_is_none_when_nothing_parses() -> None:
    assert SystemSnapshotSource(runner=FakeRunner({})).vm_memory() is None


def test_windows_numbers_come_from_the_reader() -> None:
    source = SystemSnapshotSource(runner=FakeRunner({}), windows=lambda: (2.5, 0.75))

    assert source.windows_free_gb() == 2.5
    assert source.commit_fraction() == 0.75


def test_windows_numbers_are_none_without_a_reader_result() -> None:
    source = SystemSnapshotSource(runner=FakeRunner({}), windows=lambda: None)

    assert source.windows_free_gb() is None
    assert source.commit_fraction() is None


@pytest.mark.skipif(sys.platform != "win32", reason="GlobalMemoryStatusEx is Windows only")
def test_the_real_windows_reader_gives_plausible_numbers() -> None:
    reading = SystemSnapshotSource(runner=FakeRunner({})).windows_free_gb()

    assert reading is not None
    assert reading > 0


# --------------------------------------------------------------------------------------- AC-3


def test_everything_in_order_fits() -> None:
    verdict = evaluate_memory(snap(containers=(box("api"), box("ollama"))))

    assert verdict.status is Status.FITS
    assert verdict.reasons == ()
    assert verdict.action is Action.NONE
    assert verdict.message.startswith("Elfér")


def test_low_free_memory_alone_does_not_fit() -> None:
    verdict = evaluate_memory(snap(vm(available=100 * MIB)))

    assert verdict.status is Status.DOES_NOT_FIT
    assert verdict.reasons == (Reason.LOW_FREE_MEMORY,)
    assert verdict.action is Action.USE_MMAP


def test_swap_use_alone_does_not_fit() -> None:
    verdict = evaluate_memory(snap(vm(swap_used=50 * MIB)))

    assert verdict.status is Status.DOES_NOT_FIT
    assert verdict.reasons == (Reason.SWAP_USED,)


def test_a_container_stopped_for_lack_of_memory_does_not_fit() -> None:
    verdict = evaluate_memory(snap(containers=(box("api"), box("ollama", oom=True))))

    assert verdict.status is Status.DOES_NOT_FIT
    assert verdict.reasons == (Reason.CONTAINER_OOM,)


def test_all_three_reasons_are_reported_together() -> None:
    verdict = evaluate_memory(
        snap(vm(available=1, swap_used=1), containers=(box("ollama", oom=True),))
    )

    assert verdict.reasons == (Reason.LOW_FREE_MEMORY, Reason.SWAP_USED, Reason.CONTAINER_OOM)


def test_step_one_is_use_mmap_then_step_two_is_more_wsl_memory() -> None:
    problem = snap(vm(available=1))

    first = evaluate_memory(problem)
    second = evaluate_memory(problem, use_mmap=True)
    third = evaluate_memory(problem, use_mmap=True, wsl_memory_raised=True)

    assert first.action is Action.USE_MMAP
    assert "use_mmap" in first.message
    assert second.action is Action.RAISE_WSL_MEMORY
    assert "memory=7GB" in second.message
    assert third.action is Action.NO_STEP_LEFT
    assert "vezénylőé" in third.message


def test_the_wsl_step_is_not_offered_before_mmap_is_tried() -> None:
    verdict = evaluate_memory(snap(vm(available=1)), wsl_memory_raised=True)

    assert verdict.action is Action.USE_MMAP


def test_a_fitting_snapshot_has_no_step_even_if_the_steps_are_applied() -> None:
    verdict = evaluate_memory(snap(), use_mmap=True, wsl_memory_raised=True)

    assert verdict.status is Status.FITS
    assert verdict.action is Action.NONE


def test_unreadable_vm_memory_is_unknown_not_fits() -> None:
    verdict = evaluate_memory(
        MemorySnapshot(
            "x", "t", vm=None, containers=(box(),), windows_free_gb=4, commit_fraction=0.5
        )
    )

    assert verdict.status is Status.UNKNOWN
    assert verdict.action is Action.NONE
    assert len(verdict.unreadable) == 2
    assert "nem állapítható meg" in verdict.message.lower()


def test_unreadable_containers_are_unknown() -> None:
    assert evaluate_memory(snap(containers=None)).status is Status.UNKNOWN
    assert evaluate_memory(snap(containers=(box(oom=None),))).status is Status.UNKNOWN


def test_missing_available_column_is_unknown() -> None:
    assert evaluate_memory(snap(vm(available=None))).status is Status.UNKNOWN


def test_a_known_failure_beats_an_unknown_value() -> None:
    verdict = evaluate_memory(snap(vm(swap_used=1, available=None)))

    assert verdict.status is Status.DOES_NOT_FIT
    assert verdict.reasons == (Reason.SWAP_USED,)
    assert verdict.unreadable == ("a VM szabad memóriája",)


def test_worst_verdict_orders_failure_unknown_fit() -> None:
    fits = evaluate_memory(snap())
    unknown = evaluate_memory(snap(containers=None))
    fails = evaluate_memory(snap(vm(available=1)))

    assert worst_verdict([fits, unknown, fails]) is fails
    assert worst_verdict([fits, unknown]) is unknown
    assert worst_verdict([fits]) is fits


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("6GB", 6.0),
        ("7gb", 7.0),
        ("8192MB", 8.0),
        ("7.5GB", 7.5),
        ("", None),
        (None, None),
        ("x", None),
    ],
)
def test_memory_setting_gb(text: str | None, expected: float | None) -> None:
    assert memory_setting_gb(text) == expected


# --------------------------------------------------------------------------------------- AC-4


def test_exactly_half_a_gb_available_still_fits() -> None:
    assert evaluate_memory(snap(vm(available=HALF_GB))).status is Status.FITS


def test_one_byte_below_half_a_gb_does_not_fit() -> None:
    verdict = evaluate_memory(snap(vm(available=HALF_GB - 1)))

    assert verdict.status is Status.DOES_NOT_FIT
    assert verdict.reasons == (Reason.LOW_FREE_MEMORY,)


def test_the_card_border_values_in_gb() -> None:
    assert evaluate_memory(snap(vm(available=int(0.5 * GIB)))).status is Status.FITS
    assert evaluate_memory(snap(vm(available=int(0.499 * GIB)))).status is Status.DOES_NOT_FIT


def test_zero_bytes_of_swap_fit_and_one_byte_does_not() -> None:
    assert evaluate_memory(snap(vm(swap_used=0))).status is Status.FITS
    assert evaluate_memory(snap(vm(swap_used=1))).status is Status.DOES_NOT_FIT


# --------------------------------------------------------------------------------------- AC-9


class FakeLoad:
    """A load that finishes after `rounds` polls."""

    def __init__(self, rounds: int = 3, outcome: str = "lefutott") -> None:
        self._rounds = rounds
        self._outcome = outcome
        self.started = False
        self.stopped = False

    def start(self) -> None:
        self.started = True

    def finished(self) -> bool:
        self._rounds -= 1
        return self._rounds < 0 or self.stopped

    def outcome(self) -> str:
        return self._outcome

    def stop(self) -> None:
        self.stopped = True


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def test_measure_takes_a_snapshot_after_start_and_samples_under_load() -> None:
    clock = FakeClock()
    source = FakeSnapshots()
    load = FakeLoad(rounds=3)

    result = measure(source, load, interval_s=10, timeout_s=600, sleep=clock.sleep, clock=clock)

    assert load.started
    assert result.after_start.label == "indítás után"
    assert [s.label for s in result.samples] == [
        "terhelés alatt 1",
        "terhelés alatt 2",
        "terhelés alatt 3",
    ]
    assert result.load_outcome == "lefutott"
    assert not result.stopped_by_guard
    assert clock.now == 30


def test_measure_takes_one_more_snapshot_after_the_load() -> None:
    """Review: an OOM in the last interval before the load ends is not missed."""
    clock = FakeClock()

    result = measure(
        FakeSnapshots(), FakeLoad(rounds=2), interval_s=10, timeout_s=600,
        sleep=clock.sleep, clock=clock,
    )  # fmt: skip

    assert result.after_load is not None
    assert result.after_load.label == "terhelés után"
    assert result.snapshots[-1] is result.after_load
    assert len(result.samples) == 2


def test_measure_stops_the_load_when_the_host_guard_fails() -> None:
    clock = FakeClock()
    source = FakeSnapshots([snap(), snap(free_gb=1.49)])
    load = FakeLoad(rounds=50, outcome="leállítva")

    result = measure(source, load, interval_s=10, timeout_s=600, sleep=clock.sleep, clock=clock)

    assert result.stopped_by_guard
    assert load.stopped
    assert len(result.samples) == 1


def test_measure_stops_a_load_that_outlasts_the_timeout() -> None:
    clock = FakeClock()
    load = FakeLoad(rounds=10_000)

    result = measure(
        FakeSnapshots(), load, interval_s=10, timeout_s=35, sleep=clock.sleep, clock=clock
    )

    assert load.stopped
    assert not result.stopped_by_guard
    assert len(result.samples) == 4


def test_report_has_the_profile_the_memory_per_container_and_the_verdict() -> None:
    clock = FakeClock()
    source = FakeSnapshots([snap(containers=(box("esco-api-1"), box("esco-ollama-1", oom=True)))])
    result = measure(source, FakeLoad(rounds=1), sleep=clock.sleep, clock=clock)
    verdict = worst_verdict([evaluate_memory(s) for s in result.snapshots])
    profile = {"cpu": {"model": "Test CPU"}, "wsl": {"memory": "6GB"}}

    text = render_report(profile, result, verdict)

    assert '"model": "Test CPU"' in text
    assert "| esco-api-1 | 1.00 | 6.00 | nem |" in text
    assert "| esco-ollama-1 | 1.00 | 6.00 | igen |" in text
    assert "indítás után" in text
    assert "terhelés alatt 1" in text
    assert "Nem fér el" in text
    assert "use_mmap" in text
    assert "lefutott" in text


def test_report_writes_no_data_as_a_number() -> None:
    clock = FakeClock()
    source = FakeSnapshots(
        [
            MemorySnapshot(
                "x", "t", vm=None, containers=None, windows_free_gb=None, commit_fraction=None
            )
        ]
    )
    result = measure(source, FakeLoad(rounds=0), sleep=clock.sleep, clock=clock)

    text = render_report({}, result, evaluate_memory(result.after_start))

    assert "nincs adat" in text
    assert "Nem állapítható meg" in text


def test_report_headings_match_the_template_file(repo_root: Path) -> None:
    """The committed file is the template until AC-10 is measured, then the measured report.
    Either way its headings are those of the report. A template holds no number; a measured
    report holds numbers only with their provenance: when, on which code and model, and the
    verdict (PRINCIPLES 3; STATUS Q157)."""
    document = (repo_root / "docs/measurements/memory-first-start.md").read_text(encoding="utf-8")
    clock = FakeClock()
    result = measure(FakeSnapshots(), FakeLoad(rounds=0), sleep=clock.sleep, clock=clock)

    text = render_report({}, result, evaluate_memory(result.after_start))

    def headings(markdown: str) -> list[str]:
        return re.findall(r"^#{1,2} .+$", markdown, flags=re.MULTILINE)

    assert headings(text) == headings(document)
    if "még nem mérve" in document.lower():
        assert not re.search(r"\d+[.,]\d+ ?GiB", document)
    else:
        assert re.search(r"^\*\*Mérve:\*\* \d{4}-\d\d-\d\dT\d\d:\d\d", document, re.MULTILINE)
        assert '"commit": "' in document and '"dirty": false' in document
        assert re.search(r'"digest": "[0-9a-f]{64}"', document)
        verdict = document.split("## Verdikt", 1)[1].strip()
        assert verdict and "még nem mérve" not in verdict.lower()


# ------------------------------------------------------------------------------------ the command


class Recorder:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def __call__(self, line: str) -> None:
        self.lines.append(line)

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


class FakeHardware:
    """A machine with the settings of the reference profile; the digest is the one to compare."""

    def cpu_model(self) -> str | None:
        return "Test CPU"

    def physical_cores(self) -> int | None:
        return 4

    def logical_cores(self) -> int | None:
        return 8

    def ram_bytes(self) -> int | None:
        return 16 * GIB

    def os_description(self) -> str | None:
        return "Test OS"

    def wsl_settings(self) -> dict[str, str | None] | None:
        return {"memory": "6GB", "swap": None, "autoMemoryReclaim": "dropCache"}

    def pagefile_setting(self) -> str | None:
        return None

    def ollama_version(self) -> str | None:
        return "0.40.21"

    def ollama_image_digest(self) -> str | None:
        return None

    def model_digest(self, tag: str) -> str | None:
        return Settings().llm_digest

    def cpu_flags(self) -> dict[str, bool] | None:
        return None

    def docker_version(self) -> str | None:
        return None

    def code_version(self) -> dict[str, str | bool | None] | None:
        return None


def build_tools(
    recorder: Recorder,
    *,
    answer: bool = True,
    source: FakeSnapshots | None = None,
    load: FakeLoad | None = None,
) -> tuple[Tools, list[str]]:
    asked: list[str] = []

    def confirm(question: str) -> bool:
        asked.append(question)
        return answer

    clock = FakeClock()
    return (
        Tools(
            snapshots=source or FakeSnapshots(),
            hardware=FakeHardware(),
            load=load or FakeLoad(rounds=1),
            confirm=confirm,
            emit=recorder,
            sleep=clock.sleep,
            clock=clock,
        ),
        asked,
    )


def real_settings(tmp_path: Path, **extra: Any) -> Settings:
    return Settings(llm_backend="ollama", app_mode="normal", data_dir=tmp_path / "data", **extra)


def test_the_command_prints_the_estimate_asks_and_writes_the_report(tmp_path: Path) -> None:
    out, report = Recorder(), tmp_path / "report.md"
    wired, asked = build_tools(out)

    code = run_measure_memory(real_settings(tmp_path), wired, report=report, assume_yes=False)

    assert code == 0
    assert "becsült ideje" in out.lines[0]
    assert len(asked) == 1
    text = report.read_text(encoding="utf-8")
    assert "Test CPU" in text
    assert "Elfér" in text


def test_the_command_writes_nothing_when_the_answer_is_no(tmp_path: Path) -> None:
    out, report = Recorder(), tmp_path / "report.md"
    load = FakeLoad()
    wired, _ = build_tools(out, answer=False, load=load)

    code = run_measure_memory(real_settings(tmp_path), wired, report=report, assume_yes=False)

    assert code == 2
    assert not report.exists()
    assert not load.started


def test_yes_skips_the_question(tmp_path: Path) -> None:
    out, report = Recorder(), tmp_path / "report.md"
    wired, asked = build_tools(out)

    code = run_measure_memory(real_settings(tmp_path), wired, report=report, assume_yes=True)

    assert code == 0
    assert asked == []


def test_a_mock_run_asks_nothing_and_takes_no_lock(tmp_path: Path) -> None:
    out, report = Recorder(), tmp_path / "report.md"
    wired, asked = build_tools(out)
    settings = Settings(llm_backend="mock", app_mode="loadtest", data_dir=tmp_path / "data")

    code = run_measure_memory(settings, wired, report=report, assume_yes=False)

    assert code == 0
    assert asked == []
    assert not (tmp_path / "data" / "index" / "run.lock").exists()


def test_the_lock_is_held_during_the_run_and_released_after(tmp_path: Path) -> None:
    out, report = Recorder(), tmp_path / "report.md"
    settings = real_settings(tmp_path)
    lock_file = tmp_path / "data" / "index" / "run.lock"
    seen: list[bool] = []

    class WatchingLoad(FakeLoad):
        def start(self) -> None:
            seen.append(lock_file.exists())
            super().start()

    wired, _ = build_tools(out, load=WatchingLoad(rounds=1))

    run_measure_memory(settings, wired, report=report, assume_yes=True)

    assert seen == [True]
    assert not lock_file.exists()


def test_a_second_real_run_is_refused_and_names_the_first(tmp_path: Path) -> None:
    out, report = Recorder(), tmp_path / "report.md"
    settings = real_settings(tmp_path)
    wired, _ = build_tools(out)

    with RunLock.for_settings(settings, "eval-0042"):
        code = run_measure_memory(settings, wired, report=report, assume_yes=True)

    assert code == 2
    assert "eval-0042" in out.text
    assert not report.exists()
    assert issubclass(AlreadyRunning, Exception)


def test_the_host_guard_refuses_to_start_and_writes_nothing(tmp_path: Path) -> None:
    out, report = Recorder(), tmp_path / "report.md"
    load = FakeLoad()
    wired, _ = build_tools(out, source=FakeSnapshots([snap(free_gb=1.49)]), load=load)

    code = run_measure_memory(real_settings(tmp_path), wired, report=report, assume_yes=True)

    assert code == 2
    assert "memóriaőr" in out.text
    assert not report.exists()
    assert not load.started


def test_a_guard_stop_during_the_load_still_writes_the_report(tmp_path: Path) -> None:
    out, report = Recorder(), tmp_path / "report.md"
    source = FakeSnapshots([snap(), snap(), snap(free_gb=1.0)])
    wired, _ = build_tools(out, source=source, load=FakeLoad(rounds=50))

    code = run_measure_memory(real_settings(tmp_path), wired, report=report, assume_yes=True)

    assert code == 2
    assert "leállította" in report.read_text(encoding="utf-8")


def test_an_oom_seen_only_after_the_load_does_not_fit(tmp_path: Path) -> None:
    out, report = Recorder(), tmp_path / "report.md"
    killed = snap(containers=(box("esco-ollama-1", oom=True),))
    wired, _ = build_tools(out, source=FakeSnapshots([snap(), snap(), snap(), killed]))

    run_measure_memory(real_settings(tmp_path), wired, report=report, assume_yes=True)

    assert "Nem fér el" in report.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("load", "shown"),
    [
        (FakeLoad(rounds=1, outcome="hiba: ConnectError"), "hiba: ConnectError"),
        (FakeLoad(rounds=0), "lefutott"),
    ],
)
def test_a_load_that_failed_or_left_no_sample_gives_no_verdict_and_a_failed_exit(
    tmp_path: Path, load: FakeLoad, shown: str
) -> None:
    """Review: "fits" needs a sample under a load that ran (AC-9), not the idle stack alone."""
    out, report = Recorder(), tmp_path / "report.md"
    wired, _ = build_tools(out, load=load)

    code = run_measure_memory(real_settings(tmp_path), wired, report=report, assume_yes=True)

    text = report.read_text(encoding="utf-8")
    assert code == 1
    assert "Elfér" not in text
    assert "Nem állapítható meg" in text
    assert shown in text


class OtherModel(FakeHardware):
    def __init__(self, digest: str | None) -> None:
        self._digest = digest

    def model_digest(self, tag: str) -> str | None:
        return self._digest


@pytest.mark.parametrize("digest", [None, "0" * 64])
def test_a_real_measurement_needs_the_pinned_model_running(
    tmp_path: Path, digest: str | None
) -> None:
    """Review: without the digest of the running model the measurement cannot be reproduced."""
    out, report = Recorder(), tmp_path / "report.md"
    load = FakeLoad()
    wired, _ = build_tools(out, load=load)

    code = run_measure_memory(
        real_settings(tmp_path), replace(wired, hardware=OtherModel(digest)),
        report=report, assume_yes=True,
    )  # fmt: skip

    assert code == 2
    assert not load.started
    assert not report.exists()
    assert "compose.dev.yaml" in out.text


def test_the_verdict_uses_the_settings_to_pick_the_step(tmp_path: Path) -> None:
    problem = FakeSnapshots([snap(vm(available=1))])
    first, second = Recorder(), Recorder()

    run_measure_memory(
        real_settings(tmp_path), build_tools(first, source=problem)[0],
        report=tmp_path / "a.md", assume_yes=True,
    )  # fmt: skip
    run_measure_memory(
        real_settings(tmp_path, use_mmap=True), build_tools(second, source=problem)[0],
        report=tmp_path / "b.md", assume_yes=True,
    )  # fmt: skip

    assert "use_mmap: true" in first.text
    assert "memory=7GB" in second.text


# ------------------------------------------------------------------------------- the API load


def api_transport(message_status: int = 200) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/v1/sessions":
            return httpx.Response(201, json={"session_id": "s1"})
        return httpx.Response(message_status, text='data: {"type": "done"}\n\n')

    return httpx.MockTransport(handler), seen


def wait_until_finished(load: ApiLoad) -> None:
    for _ in range(200):
        if load.finished():
            return
        time.sleep(0.01)
    raise AssertionError("the load did not finish")


def test_the_api_load_sends_one_job_profile_message() -> None:
    transport, seen = api_transport()
    load = ApiLoad("http://api.test/", transport=transport)

    load.start()
    wait_until_finished(load)

    assert load.outcome() == "lefutott"
    assert [(r.method, r.url.path) for r in seen] == [
        ("POST", "/v1/sessions"),
        ("POST", "/v1/sessions/s1/messages"),
    ]
    assert json.loads(seen[1].content)["message"].startswith("Raktárvezetőt")


def test_the_api_load_reports_a_refused_request() -> None:
    transport, _ = api_transport(message_status=503)
    load = ApiLoad("http://api.test", transport=transport)

    load.start()
    wait_until_finished(load)

    assert load.outcome() == "hiba: HTTPStatusError"


def test_the_api_load_has_not_started_before_start() -> None:
    transport, seen = api_transport()

    load = ApiLoad("http://api.test", transport=transport)

    assert seen == []
    assert load.outcome() == "még nem indult"


# --------------------------------------------------------------------------- the command line


def test_a_bad_setting_stops_the_command_with_a_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LLM_BACKEND", "bogus")

    code = main(["--yes"])

    assert code == 2
    assert "LLM_BACKEND" in capsys.readouterr().err


def test_the_command_line_reaches_the_command(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    captured: dict[str, Any] = {}

    def fake_run(settings: Settings, wired: Tools, *, report: Path, assume_yes: bool) -> int:
        captured.update(settings=settings, report=report, assume_yes=assume_yes)
        return 0

    monkeypatch.setattr("esco_hr_agent.loadtest.memory.run_measure_memory", fake_run)
    monkeypatch.setenv("LLM_BACKEND", "mock")
    monkeypatch.setenv("APP_MODE", "loadtest")

    code = main(["--yes", "--report", str(tmp_path / "r.md")])

    assert code == 0
    assert captured["assume_yes"] is True
    assert captured["report"] == tmp_path / "r.md"
    assert captured["settings"].llm_backend == "mock"


def test_the_command_measures_the_real_stack_unless_told_otherwise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Settings] = {}

    def fake_run(settings: Settings, wired: Tools, *, report: Path, assume_yes: bool) -> int:
        captured["settings"] = settings
        return 0

    monkeypatch.setattr("esco_hr_agent.loadtest.memory.run_measure_memory", fake_run)
    monkeypatch.delenv("LLM_BACKEND", raising=False)
    monkeypatch.delenv("APP_MODE", raising=False)

    main(["--yes"])

    assert captured["settings"].llm_backend == "ollama"
    assert captured["settings"].app_mode == "normal"
