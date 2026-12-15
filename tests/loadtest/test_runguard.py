"""The host guard, the run lock and the resumable run (T-29, AC-5, AC-6, AC-7, AC-8)."""

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psutil
import pytest

from esco_hr_agent.config import Settings
from esco_hr_agent.loadtest.runguard import (
    AlreadyRunning,
    LockOwner,
    ProfileChanged,
    ResumableRun,
    RunLock,
    RunStateError,
    format_duration,
    host_guard,
    process_start_time,
    profile_differences,
    profile_hash,
)

PROFILE: dict[str, Any] = {
    "cpu": {"model": "Test CPU", "physical_cores": 4},
    "model": {"tag": "gemma3:4b-it-q4_K_M", "digest": "aaaa"},
    "wsl": {"memory": "6GB"},
    "settings": {"seed": 42, "num_thread": 4},
}


# --------------------------------------------------------------------------------------- AC-5


@dataclass(frozen=True)
class Host:
    windows_free_gb: float | None
    commit_fraction: float | None


@pytest.mark.parametrize(
    ("free", "commit", "allowed"),
    [
        (1.5, 0.89, True),
        (1.49, 0.89, False),
        (1.5, 0.90, False),
        (1.5, 0.9001, False),
        (1.49, 0.90, False),
        (8.0, 0.2, True),
        (0.0, 0.0, False),
    ],
)
def test_host_guard_borders(free: float, commit: float, allowed: bool) -> None:
    assert host_guard(Host(free, commit)) is allowed


@pytest.mark.parametrize("host", [Host(None, 0.5), Host(4.0, None), Host(None, None)])
def test_host_guard_fails_closed_on_an_unreadable_number(host: Host) -> None:
    assert host_guard(host) is False


# --------------------------------------------------------------------------------------- AC-6


def real_lock(path: Path, run_id: str = "eval-1", **extra: Any) -> RunLock:
    return RunLock(path, run_id, real_model=True, **extra)


def test_a_real_run_writes_its_process_and_run_into_the_lock(tmp_path: Path) -> None:
    path = tmp_path / "index" / "run.lock"

    with real_lock(path, "eval-7", pid=lambda: 4242, start_time=lambda _pid: 100.0):
        written = json.loads(path.read_text(encoding="utf-8"))

    assert written == {"pid": 4242, "started_at": 100.0, "run_id": "eval-7"}
    assert not path.exists()


def test_the_lock_is_released_when_the_run_fails(tmp_path: Path) -> None:
    path = tmp_path / "run.lock"

    with pytest.raises(RuntimeError), real_lock(path):
        raise RuntimeError("boom")

    assert not path.exists()


def test_a_second_run_is_refused_and_the_error_names_the_first(tmp_path: Path) -> None:
    path = tmp_path / "run.lock"

    with real_lock(path, "eval-first"), pytest.raises(AlreadyRunning) as refused:
        real_lock(path, "load-second").acquire()

    assert refused.value.owner is not None
    assert refused.value.owner.run_id == "eval-first"
    assert "eval-first" in str(refused.value)
    assert str(refused.value.owner.pid) in str(refused.value)


def test_the_refused_run_leaves_the_first_lock_alone(tmp_path: Path) -> None:
    path = tmp_path / "run.lock"

    with real_lock(path, "eval-first"):
        with pytest.raises(AlreadyRunning):
            real_lock(path, "load-second").acquire()
        assert json.loads(path.read_text(encoding="utf-8"))["run_id"] == "eval-first"


def test_no_staging_file_stays_behind(tmp_path: Path) -> None:
    path = tmp_path / "run.lock"

    with real_lock(path), pytest.raises(AlreadyRunning):
        real_lock(path, "other").acquire()

    assert list(tmp_path.iterdir()) == []


def test_a_mock_run_takes_no_lock_and_ignores_a_held_one(tmp_path: Path) -> None:
    path = tmp_path / "run.lock"

    with real_lock(path, "eval-first"):
        with RunLock(path, "mock-run", real_model=False):
            assert json.loads(path.read_text(encoding="utf-8"))["run_id"] == "eval-first"
        assert path.exists()

    with RunLock(path, "mock-run", real_model=False):
        assert not path.exists()


def test_the_lock_of_a_dead_process_is_replaced(tmp_path: Path) -> None:
    path = tmp_path / "run.lock"
    real_lock(path, "old", pid=lambda: 4242, start_time=lambda _pid: 100.0).acquire()

    with real_lock(path, "new", pid=lambda: 7, start_time=lambda _pid: None):
        assert json.loads(path.read_text(encoding="utf-8"))["run_id"] == "new"


def test_a_reused_process_id_is_not_the_old_owner(tmp_path: Path) -> None:
    path = tmp_path / "run.lock"
    real_lock(path, "old", pid=lambda: 4242, start_time=lambda _pid: 100.0).acquire()

    def started(pid: int) -> float | None:
        return 500.0 if pid == 4242 else 600.0

    with real_lock(path, "new", pid=lambda: 7, start_time=started):
        assert json.loads(path.read_text(encoding="utf-8"))["run_id"] == "new"


def test_the_same_process_start_within_a_second_is_the_same_owner(tmp_path: Path) -> None:
    path = tmp_path / "run.lock"
    real_lock(path, "old", pid=lambda: 4242, start_time=lambda _pid: 100.0).acquire()

    with pytest.raises(AlreadyRunning):
        real_lock(path, "new", pid=lambda: 7, start_time=lambda _pid: 100.9).acquire()


def test_a_lock_without_a_start_time_counts_by_its_process_alone(tmp_path: Path) -> None:
    path = tmp_path / "run.lock"
    path.write_text(json.dumps({"pid": 4242, "started_at": None, "run_id": "old"}))

    with pytest.raises(AlreadyRunning):
        real_lock(path, "new", start_time=lambda _pid: 5.0).acquire()


@pytest.mark.parametrize("content", ["", "not json", "[]", '{"pid": "x"}', '{"run_id": "a"}'])
def test_an_unreadable_lock_file_is_replaced(tmp_path: Path, content: str) -> None:
    path = tmp_path / "run.lock"
    path.write_text(content)

    with real_lock(path, "new"):
        assert json.loads(path.read_text(encoding="utf-8"))["run_id"] == "new"


def _started(pid: int) -> float | None:
    """Process 4242 is gone; 7 and 8 are alive."""
    return {7: 600.0, 8: 700.0}.get(pid)


def test_two_takeovers_of_one_stale_lock_leave_one_holder(tmp_path: Path) -> None:
    """Review: the other process takes the stale lock over between our look and our takeover."""
    path = tmp_path / "run.lock"
    real_lock(path, "old", pid=lambda: 4242, start_time=lambda _pid: 100.0).acquire()
    first = real_lock(path, "first", pid=lambda: 7, start_time=_started)

    class Late(RunLock):
        def _take_over(self, owner: LockOwner) -> bool:
            first.acquire()
            return super()._take_over(owner)

    with pytest.raises(AlreadyRunning) as refused:
        Late(path, "second", real_model=True, pid=lambda: 8, start_time=_started).acquire()

    assert refused.value.owner is not None
    assert refused.value.owner.run_id == "first"
    assert json.loads(path.read_text(encoding="utf-8"))["run_id"] == "first"


def test_a_takeover_while_another_one_runs_is_refused_and_touches_nothing(tmp_path: Path) -> None:
    path = tmp_path / "run.lock"
    real_lock(path, "old", pid=lambda: 4242, start_time=lambda _pid: 100.0).acquire()

    with real_lock(path, "other")._guard(), pytest.raises(AlreadyRunning) as refused:
        real_lock(path, "new", start_time=lambda _pid: None).acquire()

    assert refused.value.owner is None
    assert json.loads(path.read_text(encoding="utf-8"))["run_id"] == "old"


def test_a_lock_that_exists_but_cannot_be_read_is_not_taken(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review: a sharing violation on a live lock is not a dead lock (fail closed)."""
    path = tmp_path / "run.lock"
    real_lock(path, "first", pid=lambda: 4242, start_time=lambda _pid: 100.0).acquire()
    real_read = Path.read_text

    def denied(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == path:
            raise PermissionError(13, "a fájlt más folyamat használja")
        return real_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", denied)
    with pytest.raises(AlreadyRunning) as refused:
        real_lock(path, "second", start_time=lambda _pid: None).acquire()
    monkeypatch.undo()

    assert refused.value.owner is None
    assert json.loads(path.read_text(encoding="utf-8"))["run_id"] == "first"


def test_a_folder_in_the_place_of_the_lock_refuses_the_run(tmp_path: Path) -> None:
    path = tmp_path / "run.lock"
    path.mkdir()

    with pytest.raises(AlreadyRunning) as refused:
        real_lock(path).acquire()

    assert refused.value.owner is None
    assert path.is_dir()


def test_release_does_not_delete_a_lock_that_is_not_ours(tmp_path: Path) -> None:
    path = tmp_path / "run.lock"
    lock = real_lock(path, "mine")
    lock.acquire()
    path.write_text(json.dumps({"pid": 1, "started_at": None, "run_id": "theirs"}))

    lock.release()

    assert json.loads(path.read_text(encoding="utf-8"))["run_id"] == "theirs"


def test_releasing_a_lock_never_taken_is_harmless(tmp_path: Path) -> None:
    path = tmp_path / "run.lock"
    path.write_text(json.dumps({"pid": 1, "started_at": None, "run_id": "theirs"}))

    real_lock(path, "mine").release()

    assert path.exists()


def test_the_lock_lives_under_the_index_folder_and_follows_the_backend(tmp_path: Path) -> None:
    real = Settings(llm_backend="ollama", app_mode="normal", data_dir=tmp_path)
    mock = Settings(llm_backend="mock", app_mode="loadtest", data_dir=tmp_path)

    with RunLock.for_settings(real, "eval"):
        assert (tmp_path / "index" / "run.lock").exists()
    with RunLock.for_settings(mock, "eval"):
        assert not (tmp_path / "index" / "run.lock").exists()


def test_process_start_time_of_a_live_and_a_finished_process() -> None:
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()

    assert process_start_time(child.pid) is None
    assert (process_start_time(os.getpid()) or 0) > 0


def _kill_tree(pid: int) -> None:
    try:
        parent = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return
    for process in [*parent.children(recursive=True), parent]:
        try:
            process.kill()
        except psutil.NoSuchProcess:
            continue


def test_two_real_processes_exclude_each_other_and_a_killed_one_is_recognised(
    tmp_path: Path,
) -> None:
    path = tmp_path / "index" / "run.lock"
    script = (
        "import os, sys, time\n"
        "from pathlib import Path\n"
        "from esco_hr_agent.loadtest.runguard import RunLock\n"
        "RunLock(Path(sys.argv[1]), 'child-run', real_model=True).acquire()\n"
        "print(os.getpid(), flush=True)\n"
        "time.sleep(120)\n"
    )
    child = subprocess.Popen(
        [sys.executable, "-c", script, str(path)], stdout=subprocess.PIPE, text=True
    )
    try:
        assert child.stdout is not None
        worker = int(child.stdout.readline())

        with pytest.raises(AlreadyRunning) as refused:
            real_lock(path, "parent-run").acquire()
        assert refused.value.owner is not None
        assert refused.value.owner.pid == worker
        assert "child-run" in str(refused.value)

        psutil.Process(worker).kill()
        psutil.Process(worker).wait(timeout=10)
        assert path.exists()

        with real_lock(path, "parent-run"):
            assert json.loads(path.read_text(encoding="utf-8"))["run_id"] == "parent-run"
    finally:
        _kill_tree(child.pid)
        child.wait()
        if child.stdout is not None:
            child.stdout.close()


# --------------------------------------------------------------------------------------- AC-7


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Worker:
    """Takes `seconds` on the fake clock per item and remembers what it did."""

    def __init__(self, clock: Clock, seconds: float = 5.0, fail_on: str | None = None) -> None:
        self.clock = clock
        self.seconds = seconds
        self.fail_on = fail_on
        self.done: list[str] = []

    def __call__(self, item: str) -> dict[str, Any]:
        if item == self.fail_on:
            raise KeyboardInterrupt
        self.clock.now += self.seconds
        self.done.append(item)
        return {"answer": item.upper()}


def make_run(
    tmp_path: Path,
    clock: Clock,
    out: list[str],
    items: tuple[str, ...] = ("a", "b", "c", "d"),
    profile: dict[str, Any] | None = None,
    hint: float | None = None,
) -> ResumableRun:
    return ResumableRun(
        "run-1",
        items,
        directory=tmp_path,
        profile=profile or PROFILE,
        seconds_per_item=hint,
        emit=out.append,
        clock=clock,
    )


def lines_of(run: ResumableRun) -> list[dict[str, Any]]:
    return [json.loads(line) for line in run.path.read_text(encoding="utf-8").splitlines()]


def test_every_finished_item_is_one_jsonl_line_with_result_and_profile_hash(
    tmp_path: Path,
) -> None:
    clock, out = Clock(), list[str]()
    run = make_run(tmp_path, clock, out)

    summary = run.run(Worker(clock))

    written = lines_of(run)
    assert written[0]["kind"] == "header"
    assert written[0]["profile"] == PROFILE
    assert [line["item"] for line in written[1:]] == ["a", "b", "c", "d"]
    assert written[1]["result"] == {"answer": "A"}
    assert written[1]["profile_hash"] == profile_hash(PROFILE)
    assert written[1]["seconds"] == 5.0
    assert (summary.completed, summary.skipped, summary.stopped_reason) == (4, 0, None)


def test_a_resume_skips_finished_items_and_runs_the_rest(tmp_path: Path) -> None:
    clock, out = Clock(), list[str]()
    make_run(tmp_path, clock, out).run(Worker(clock), guard=_stop_after(2))
    resumed = Worker(clock)

    summary = make_run(tmp_path, clock, out).run(resumed)

    assert resumed.done == ["c", "d"]
    assert (summary.completed, summary.skipped) == (2, 2)


def _stop_after(count: int) -> Any:
    calls = {"n": 0}

    def guard() -> bool:
        calls["n"] += 1
        return calls["n"] <= count

    return guard


def test_the_cut_item_runs_again(tmp_path: Path) -> None:
    clock, out = Clock(), list[str]()
    cut = Worker(clock, fail_on="c")
    with pytest.raises(KeyboardInterrupt):
        make_run(tmp_path, clock, out).run(cut)
    assert cut.done == ["a", "b"]

    resumed = Worker(clock)
    make_run(tmp_path, clock, out).run(resumed)

    assert resumed.done == ["c", "d"]


def test_an_item_that_finished_is_never_run_twice(tmp_path: Path) -> None:
    clock, out = Clock(), list[str]()
    make_run(tmp_path, clock, out).run(Worker(clock))
    again = Worker(clock)

    summary = make_run(tmp_path, clock, out).run(again)

    assert again.done == []
    assert (summary.completed, summary.skipped) == (0, 4)


def test_a_half_written_last_line_is_dropped_and_its_item_runs_again(tmp_path: Path) -> None:
    clock, out = Clock(), list[str]()
    first = make_run(tmp_path, clock, out)
    first.run(Worker(clock), guard=_stop_after(2))
    with first.path.open("a", encoding="utf-8") as handle:
        handle.write('{"kind": "item", "item": "c", "res')
    resumed = Worker(clock)

    run = make_run(tmp_path, clock, out)
    run.run(resumed)

    assert resumed.done == ["c", "d"]
    assert [line["item"] for line in lines_of(run) if line["kind"] == "item"] == [
        "a",
        "b",
        "c",
        "d",
    ]


def test_the_time_left_is_printed_before_the_first_item_with_a_hint(tmp_path: Path) -> None:
    clock, out = Clock(), list[str]()
    order: list[str] = []

    def work(item: str) -> None:
        order.append(f"work {item} after {len(out)} lines")

    make_run(tmp_path, clock, out, hint=30.0).run(work)

    assert "becsült hátralévő idő: 2 perc 0 mp" in out[0]
    assert "0 kész, 4 hátra" in out[0]
    assert order[0] == "work a after 1 lines"


def test_without_a_hint_or_history_the_time_left_is_unknown(tmp_path: Path) -> None:
    clock, out = Clock(), list[str]()

    make_run(tmp_path, clock, out).run(Worker(clock))

    assert "becsült hátralévő idő: ismeretlen" in out[0]
    assert "becsült hátralévő idő: 15 mp" in out[1]
    assert "becsült hátralévő idő: 0 mp" in out[-1]


def test_a_resume_estimates_from_the_recorded_times(tmp_path: Path) -> None:
    clock, out = Clock(), list[str]()
    make_run(tmp_path, clock, out).run(Worker(clock, seconds=10.0), guard=_stop_after(2))
    out.clear()

    run = make_run(tmp_path, clock, out, hint=999.0)

    assert run.estimated_remaining_seconds() == 20.0
    run.run(Worker(clock, seconds=10.0))
    assert "2 kész, 2 hátra" in out[0]
    assert "becsült hátralévő idő: 20 mp" in out[0]


def test_nothing_pending_means_zero_time_left(tmp_path: Path) -> None:
    clock, out = Clock(), list[str]()
    make_run(tmp_path, clock, out, items=()).run(Worker(clock))

    run = make_run(tmp_path, clock, out, items=())

    assert run.estimated_remaining_seconds() == 0.0


@pytest.mark.parametrize(
    ("seconds", "text"),
    [
        (None, "ismeretlen"),
        (0, "0 mp"),
        (0.2, "1 mp"),
        (59, "59 mp"),
        (60, "1 perc 0 mp"),
        (125.5, "2 perc 6 mp"),
        (3600, "1 óra 0 perc"),
        (9000, "2 óra 30 perc"),
    ],
)
def test_format_duration(seconds: float | None, text: str) -> None:
    assert format_duration(seconds) == text


def test_the_guard_stops_the_run_resumably(tmp_path: Path) -> None:
    clock, out = Clock(), list[str]()
    run = make_run(tmp_path, clock, out)
    worker = Worker(clock)

    summary = run.run(worker, guard=_stop_after(2))

    assert worker.done == ["a", "b"]
    assert summary.completed == 2
    assert summary.stopped_reason is not None
    assert "Q72" in summary.stopped_reason
    stop = lines_of(run)[-1]
    assert (stop["kind"], stop["item"]) == ("stopped", "c")
    assert "c" in out[-1]
    resumed = Worker(clock)
    again = make_run(tmp_path, clock, out).run(resumed)
    assert resumed.done == ["c", "d"]
    assert again.stopped_reason is None


def test_a_run_id_that_could_leave_the_folder_is_refused(tmp_path: Path) -> None:
    for bad in ("../x", "a/b", "", ".hidden", "a b"):
        with pytest.raises(ValueError, match="futásazonosító"):
            ResumableRun(bad, ["a"], directory=tmp_path, profile=PROFILE)


def test_duplicate_items_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="ismétlődés"):
        ResumableRun("r", ["a", "a"], directory=tmp_path, profile=PROFILE)


def test_a_file_without_a_header_is_not_resumed(tmp_path: Path) -> None:
    (tmp_path / "run-1.jsonl").write_text('{"kind": "item", "item": "a", "seconds": 1}\n')

    with pytest.raises(RunStateError, match="fejléc"):
        make_run(tmp_path, Clock(), [])


@pytest.mark.parametrize(
    "lines",
    [
        ['{"kind": "header"}'],
        ["[1, 2]"],
        [json.dumps({"kind": "header", "profile": PROFILE}), '{"kind": "item", "item": "a"}'],
        [json.dumps({"kind": "header", "profile": PROFILE}), '{"kind": "item", "seconds": 1}'],
    ],
)
def test_a_header_or_a_line_with_missing_fields_is_not_resumed(
    tmp_path: Path, lines: list[str]
) -> None:
    (tmp_path / "run-1.jsonl").write_text("".join(f"{line}\n" for line in lines))

    with pytest.raises(RunStateError):
        make_run(tmp_path, Clock(), [])


def test_a_corrupt_line_is_not_resumed(tmp_path: Path) -> None:
    clock, out = Clock(), list[str]()
    run = make_run(tmp_path, clock, out)
    run.run(Worker(clock), guard=_stop_after(1))
    text = run.path.read_text(encoding="utf-8").replace('"kind": "item"', "garbage")
    run.path.write_text(text, encoding="utf-8")

    with pytest.raises(RunStateError, match="sérült"):
        make_run(tmp_path, clock, out)


# --------------------------------------------------------------------------------------- AC-8


def changed(**edits: Any) -> dict[str, Any]:
    profile: dict[str, Any] = json.loads(json.dumps(PROFILE))
    for dotted, value in edits.items():
        *parents, leaf = dotted.split("__")
        target = profile
        for parent in parents:
            target = target[parent]
        target[leaf] = value
    return profile


def test_a_changed_model_digest_stops_the_resume_and_names_the_difference(tmp_path: Path) -> None:
    clock, out = Clock(), list[str]()
    make_run(tmp_path, clock, out).run(Worker(clock), guard=_stop_after(2))
    before = (tmp_path / "run-1.jsonl").read_bytes()

    with pytest.raises(ProfileChanged) as stopped:
        make_run(tmp_path, clock, out, profile=changed(model__digest="bbbb"))

    assert stopped.value.differences == ("model.digest: 'aaaa' -> 'bbbb'",)
    assert "model.digest" in str(stopped.value)
    assert "'aaaa'" in str(stopped.value)
    assert (tmp_path / "run-1.jsonl").read_bytes() == before


def test_every_difference_is_named(tmp_path: Path) -> None:
    clock, out = Clock(), list[str]()
    make_run(tmp_path, clock, out).run(Worker(clock), guard=_stop_after(1))

    with pytest.raises(ProfileChanged) as stopped:
        make_run(
            tmp_path,
            clock,
            out,
            profile=changed(wsl__memory="7GB", settings__seed=7, cpu__model=None),
        )

    assert stopped.value.differences == (
        "cpu.model: 'Test CPU' -> None",
        "settings.seed: 42 -> 7",
        "wsl.memory: '6GB' -> '7GB'",
    )


def test_the_same_profile_resumes(tmp_path: Path) -> None:
    clock, out = Clock(), list[str]()
    make_run(tmp_path, clock, out).run(Worker(clock), guard=_stop_after(1))

    run = make_run(tmp_path, clock, out, profile=json.loads(json.dumps(PROFILE)))

    assert run.pending() == ["b", "c", "d"]


def test_a_profile_change_runs_no_work(tmp_path: Path) -> None:
    clock, out = Clock(), list[str]()
    make_run(tmp_path, clock, out).run(Worker(clock), guard=_stop_after(1))
    worker = Worker(clock)

    with pytest.raises(ProfileChanged):
        make_run(tmp_path, clock, out, profile=changed(model__digest="bbbb")).run(worker)

    assert worker.done == []


def test_profile_differences_see_added_and_removed_keys() -> None:
    old = {"a": 1, "b": {"c": 2}}
    new = {"a": 1, "b": {"d": 3}}

    assert profile_differences(old, new) == [
        "b.c: 2 -> '<hiányzik>'",
        "b.d: '<hiányzik>' -> 3",
    ]
    assert profile_differences(old, old) == []


def test_a_new_commit_alone_does_not_stop_a_resume_but_new_code_does(tmp_path: Path) -> None:
    """The commit is recorded for the report; what ran is the src tree, the lock and `dirty`."""
    base = {**PROFILE, "code": {"commit": "c1", "src_tree": "t1", "dirty": False}}
    docs_commit = {**base, "code": {"commit": "c2", "src_tree": "t1", "dirty": False}}
    new_code = {**base, "code": {"commit": "c3", "src_tree": "t2", "dirty": False}}

    assert profile_hash(docs_commit) == profile_hash(base)
    assert profile_differences(base, docs_commit) == []
    assert profile_hash(new_code) != profile_hash(base)
    assert profile_differences(base, new_code) == ["code.src_tree: 't1' -> 't2'"]


def test_the_profile_hash_is_stable_and_sensitive() -> None:
    reordered = {key: PROFILE[key] for key in reversed(list(PROFILE))}

    assert profile_hash(PROFILE) == profile_hash(reordered)
    assert profile_hash(PROFILE) != profile_hash(changed(model__digest="bbbb"))
    assert len(profile_hash(PROFILE)) == 64
