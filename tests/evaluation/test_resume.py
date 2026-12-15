"""T-40 AC-6 and AC-7: parts, interruptions, the run lock, the memory guard, a changed profile.

The backend is a recorder; nothing here asks a model. A real-model run (`ollama` in the settings)
takes the lock under the temporary data folder, and its profile carries the pinned digest.
"""

import itertools
from collections.abc import Callable
from pathlib import Path
from typing import Any

from eval_rig import (
    Memory,
    Recorder,
    fixed_profile,
    interview_question,
    job_question,
    scope_question,
    settings_for,
    tools_for,
)

from esco_hr_agent.config import Settings
from esco_hr_agent.evaluation.questions import Question
from esco_hr_agent.evaluation.records import read_run
from esco_hr_agent.evaluation.runner import (
    EXIT_FAILED,
    EXIT_OK,
    EXIT_STOPPED,
    EvalConfig,
    run_eval,
)
from esco_hr_agent.loadtest.runguard import GUARD_STOP_REASON, RunLock
from esco_hr_agent.ui.errors import ApiError


def _questions() -> list[Question]:
    return [
        job_question("A1"),
        job_question("B1"),
        scope_question("F3"),
        interview_question("E1", week="next"),
    ]


def _run(
    tmp_path: Path,
    recorder: Recorder,
    *,
    categories: tuple[str, ...] = (),
    profile: Callable[[], dict[str, Any]] | None = None,
    settings: Settings | None = None,
    host: Memory | None = None,
    lines: list[str] | None = None,
    backend: str = "mock",
) -> int:
    tools = tools_for(
        recorder, _questions(), profile=profile or fixed_profile(), host=host, lines=lines
    )
    config = EvalConfig("base-1", backend, tmp_path / "out", categories)  # type: ignore[arg-type]
    return run_eval(config, settings or settings_for(tmp_path), tools)


# --- AC-6: parts and interruptions --------------------------------------------------------------


def test_ac6_a_part_runs_only_its_categories_and_the_next_part_skips_the_finished(
    tmp_path: Path,
) -> None:
    first, second = Recorder(), Recorder()

    assert _run(tmp_path, first, categories=("A", "B")) == EXIT_OK
    assert _run(tmp_path, second) == EXIT_OK

    assert first.asked == ["A1", "B1"]
    assert second.asked == ["F3", "E1"]
    record = read_run(tmp_path / "out" / "base-1")
    assert record is not None and len(record.parts) == 2
    assert record.parts[0].categories == ["A", "B"]
    results = sorted(p.name for p in (tmp_path / "out" / "base-1").glob("*.json"))
    assert results == ["A1.json", "B1.json", "E1.json", "F3.json", "run.json"]


def test_ac6_a_cut_question_has_no_result_and_runs_again(tmp_path: Path) -> None:
    cut = Recorder({"B1": ApiError("unreachable", "Az API nem érhető el.")})
    lines: list[str] = []

    assert _run(tmp_path, cut, lines=lines) == EXIT_FAILED

    assert cut.asked == ["A1", "B1"]
    assert not (tmp_path / "out" / "base-1" / "B1.json").exists()
    assert any("megszakadt" in line and "Az API nem érhető el." in line for line in lines)
    again = Recorder()
    assert _run(tmp_path, again) == EXIT_OK
    assert again.asked == ["B1", "F3", "E1"]


def test_ac6_the_estimate_is_printed_before_the_first_question(tmp_path: Path) -> None:
    lines: list[str] = []

    _run(tmp_path, Recorder(), lines=lines)

    assert lines[0].startswith("Becsült futási idő: kb. ")
    assert "4 kérdés" in lines[0]


# --- AC-6: the lock and the memory guard of a real-model run ------------------------------------


def _real(tmp_path: Path) -> Settings:
    return settings_for(tmp_path, "ollama")


def _real_profile(settings: Settings) -> Callable[[], dict[str, Any]]:
    return fixed_profile(settings.llm_digest)


def test_ac6_a_real_run_refuses_to_start_while_another_holds_the_lock(tmp_path: Path) -> None:
    settings = _real(tmp_path)
    recorder, lines = Recorder(), list[str]()

    with RunLock.for_settings(settings, "calibrate"):
        code = _run(
            tmp_path,
            recorder,
            settings=settings,
            profile=_real_profile(settings),
            lines=lines,
            backend="ollama",
        )

    assert code == EXIT_STOPPED and recorder.asked == []
    assert any(
        "Már fut egy valódi-modelles futás" in line and "calibrate" in line for line in lines
    )
    assert (
        _run(
            tmp_path, recorder, settings=settings, profile=_real_profile(settings), backend="ollama"
        )
        == EXIT_OK
    )
    assert not (tmp_path / "data" / "index" / "run.lock").exists()  # released at the end


def test_ac6_a_mock_run_takes_no_lock(tmp_path: Path) -> None:
    settings = settings_for(tmp_path)

    with RunLock(tmp_path / "x.lock", "other", real_model=True):
        assert _run(tmp_path, Recorder(), settings=settings) == EXIT_OK


def test_ac6_the_memory_guard_stops_a_real_run_and_it_goes_on_later(tmp_path: Path) -> None:
    settings = _real(tmp_path)
    host = Memory(free_gb=0.5)
    first, lines = Recorder(), list[str]()

    code = _run(
        tmp_path, first, settings=settings, profile=_real_profile(settings), host=host,
        lines=lines, backend="ollama",
    )  # fmt: skip

    assert code == EXIT_STOPPED and first.asked == []
    assert any(GUARD_STOP_REASON in line for line in lines)
    host.free_gb = 8.0
    later = Recorder()
    assert _run(
        tmp_path, later, settings=settings, profile=_real_profile(settings), host=host,
        backend="ollama",
    ) == EXIT_OK  # fmt: skip
    assert later.asked == ["A1", "B1", "F3", "E1"]


def test_ac6_a_mock_run_does_not_read_the_memory(tmp_path: Path) -> None:
    recorder = Recorder()

    assert _run(tmp_path, recorder, host=Memory(free_gb=0.1)) == EXIT_OK
    assert recorder.asked == ["A1", "B1", "F3", "E1"]


def test_ac6_a_real_run_needs_the_pinned_model(tmp_path: Path) -> None:
    settings = _real(tmp_path)
    for profile, reason in (
        (fixed_profile("0" * 64), "nem a rögzített"),
        (fixed_profile(None), "nem olvasható"),
    ):
        recorder, lines = Recorder(), list[str]()

        code = _run(
            tmp_path, recorder, settings=settings, profile=profile, lines=lines, backend="ollama"
        )

        assert code == EXIT_STOPPED and recorder.asked == []
        assert any(reason in line for line in lines)
    assert read_run(tmp_path / "out" / "base-1") is None


def test_ac6_a_real_run_is_a_measurement(tmp_path: Path) -> None:
    settings = _real(tmp_path)

    _run(tmp_path, Recorder(), settings=settings, profile=_real_profile(settings), backend="ollama")

    record = read_run(tmp_path / "out" / "base-1")
    assert record is not None and not record.not_a_measurement and record.marking is None


# --- AC-7: a changed profile or digest stops the run --------------------------------------------


def test_ac7_a_changed_hardware_profile_stops_the_next_part_and_names_the_difference(
    tmp_path: Path,
) -> None:
    assert _run(tmp_path, Recorder(), categories=("A",), profile=fixed_profile()) == EXIT_OK
    recorder, lines = Recorder(), list[str]()

    def other() -> dict[str, Any]:
        return {"cpu": "another machine", "model": {"digest": None}}

    code = _run(tmp_path, recorder, profile=other, lines=lines)

    assert code == EXIT_STOPPED and recorder.asked == []
    assert any("cpu" in line and "another machine" in line for line in lines)


def test_ac7_a_changed_model_digest_stops_the_next_part(tmp_path: Path) -> None:
    assert _run(tmp_path, Recorder(), categories=("A",), profile=fixed_profile("a" * 64)) == EXIT_OK
    recorder, lines = Recorder(), list[str]()

    code = _run(tmp_path, recorder, profile=fixed_profile("b" * 64), lines=lines)

    assert code == EXIT_STOPPED and recorder.asked == []
    assert any("model.digest" in line for line in lines)


def test_ac7_a_digest_that_changes_during_a_part_stops_the_run(tmp_path: Path) -> None:
    settings = _real(tmp_path)
    reads = itertools.chain([settings.llm_digest], itertools.repeat("c" * 64))
    lines: list[str] = []

    def drifting() -> dict[str, Any]:
        return {"cpu": "test", "model": {"digest": next(reads)}}

    code = _run(
        tmp_path, Recorder(), profile=drifting, settings=settings, lines=lines, backend="ollama"
    )

    assert code == EXIT_STOPPED
    assert any("model.digest" in line and "c" * 64 in line for line in lines)


def test_ac7_the_same_profile_goes_on_without_a_word(tmp_path: Path) -> None:
    assert _run(tmp_path, Recorder(), categories=("A",)) == EXIT_OK
    lines: list[str] = []

    assert _run(tmp_path, Recorder(), lines=lines) == EXIT_OK
    assert not any("Eltérés" in line for line in lines)
