"""T-46 AC-4: the estimated request time from the work and the calibrated speeds."""

import json
from pathlib import Path
from typing import Any

import pytest

from esco_hr_agent.loadtest.calibrate import write_calibration
from esco_hr_agent.loadtest.estimate import (
    Calibration,
    CalibrationUnavailable,
    CallWork,
    estimate_request_time,
    load_calibration,
    mean_work,
)
from esco_hr_agent.loadtest.metrics import StageRecord, TraceSummary

CALIBRATION = Calibration(
    prefill_tps=40.0, decode_tps=10.0, embed_dps=20.0, model_digest="d" * 64, measured_at="x"
)


def trace(*, calls: int, prompt: int, output: int) -> TraceSummary:
    return TraceSummary(
        node_ms={},
        llm_calls=calls,
        cache_hits=0,
        prompt_tokens=prompt,
        output_tokens=output,
        queue_ms=0,
        server_errors=0,
        repairs=0,
        prefill_ns=0,
        decode_ns=0,
        client_retries=0,
    )


def stage(
    index: int,
    route: str,
    *,
    stage_name: str = "run",
    status: str = "ok",
    summary: TraceSummary | None = None,
) -> StageRecord:
    return StageRecord(
        index=index,
        route=route,
        stage=stage_name,  # type: ignore[arg-type]
        status=status,  # type: ignore[arg-type]
        started_at=0.0,
        elapsed_ms=1000.0,
        first_content_ms=None,
        http_status=None,
        error=None,
        segments=1,
        trace=summary,
    )


# --- the formula by hand -----------------------------------------------------------------------


def test_the_estimate_is_the_formula_of_the_design_worked_out_by_hand() -> None:
    calls = [CallWork(400, 100), CallWork(800, 50)]

    # call 1: 400/40 + 100/10 = 20 s; call 2: 800/40 + 50/10 = 25 s; load 1 s per call = 2 s;
    # embeddings 40/20 = 2 s; the cost without a model 3 s
    estimate = estimate_request_time(calls, 40, 3.0, CALIBRATION, load_s=1.0)

    assert estimate == pytest.approx(52.0)


def test_the_load_time_defaults_to_zero_and_counts_per_call() -> None:
    aggregated = [CallWork(1200, 150, calls=2)]

    assert estimate_request_time(aggregated, 0, 0.0, CALIBRATION) == pytest.approx(45.0)
    assert estimate_request_time(aggregated, 0, 0.0, CALIBRATION, load_s=2.0) == pytest.approx(49.0)


def test_without_model_calls_only_the_embeddings_and_the_mock_cost_remain() -> None:
    assert estimate_request_time([], 10, 0.5, CALIBRATION) == pytest.approx(1.0)


def test_a_slower_machine_gives_a_longer_estimate() -> None:
    slow = Calibration(20.0, 5.0, 10.0, "d" * 64, "x")
    work = [CallWork(400, 100)]

    assert estimate_request_time(work, 0, 0.0, slow) == pytest.approx(
        2 * estimate_request_time(work, 0, 0.0, CALIBRATION)
    )


# --- the work of the requests ------------------------------------------------------------------


def test_the_mean_work_is_per_request_and_route() -> None:
    records = [
        stage(0, "job_profile", summary=trace(calls=2, prompt=1000, output=200)),
        stage(1, "job_profile", summary=trace(calls=4, prompt=3000, output=400)),
        stage(2, "cv_match", summary=trace(calls=3, prompt=900, output=90)),
        stage(2, "cv_match", stage_name="confirm"),
    ]

    work = mean_work(records)

    assert work["job_profile"] == CallWork(2000, 300, 3)
    assert work["cv_match"] == CallWork(900, 90, 3)


def test_a_failed_request_and_a_request_without_trace_are_left_out_of_the_work() -> None:
    records = [
        stage(0, "job_profile", summary=trace(calls=2, prompt=1000, output=200)),
        stage(1, "job_profile", status="error", summary=trace(calls=9, prompt=9000, output=900)),
        stage(2, "job_profile"),
    ]

    assert mean_work(records) == {"job_profile": CallWork(1000, 200, 2)}


# --- the calibration file ----------------------------------------------------------------------


def file_with(tmp_path: Path, **changes: Any) -> Path:
    record: dict[str, Any] = {
        "schema": 1,
        "prefill_tps": 36.0,
        "decode_tps": 8.8,
        "embed_dps": 25.5,
        "model_digest": "a" * 64,
        "measured_at": "2026-12-15T09:30:00+00:00",
    }
    record.update(changes)
    path = tmp_path / "calibration.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


def test_the_calibration_is_read_from_the_file_calibrate_writes(tmp_path: Path) -> None:
    path = tmp_path / "index" / "calibration.json"
    write_calibration(
        path,
        {
            "schema": 1,
            "prefill_tps": 36.2,
            "decode_tps": 8.8,
            "embed_dps": 25.5,
            "model_tag": "m",
            "model_digest": "a" * 64,
            "measured_at": "2026-12-15T09:30:00+00:00",
        },
    )

    assert load_calibration(path) == Calibration(
        36.2, 8.8, 25.5, "a" * 64, "2026-12-15T09:30:00+00:00"
    )


def test_a_missing_calibration_is_a_message_that_names_the_command(tmp_path: Path) -> None:
    with pytest.raises(CalibrationUnavailable, match="poe calibrate"):
        load_calibration(tmp_path / "nope.json")


@pytest.mark.parametrize(
    "changes",
    [
        {"prefill_tps": 0.0},
        {"decode_tps": -3.0},
        {"decode_tps": 1e9},
        {"prefill_tps": "36"},
        {"embed_dps": None},
        {"prefill_tps": True},
        {"model_digest": ""},
        {"model_digest": 7},
    ],
)
def test_an_unusable_calibration_is_refused(tmp_path: Path, changes: dict[str, Any]) -> None:
    with pytest.raises(CalibrationUnavailable):
        load_calibration(file_with(tmp_path, **changes))


@pytest.mark.parametrize(
    ("speed", "usable"), [(0.1, True), (1000.0, True), (0.09, False), (1000.1, False)]
)
def test_the_borders_of_a_plausible_speed(tmp_path: Path, speed: float, usable: bool) -> None:
    path = file_with(tmp_path, prefill_tps=speed, decode_tps=speed)

    if usable:
        assert load_calibration(path).prefill_tps == speed
    else:
        with pytest.raises(CalibrationUnavailable):
            load_calibration(path)


@pytest.mark.parametrize("text", ["", "{", "[1, 2]", "null"])
def test_a_broken_calibration_file_is_refused(tmp_path: Path, text: str) -> None:
    path = tmp_path / "calibration.json"
    path.write_text(text, encoding="utf-8")

    with pytest.raises(CalibrationUnavailable):
        load_calibration(path)
