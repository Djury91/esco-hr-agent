"""`calibrate` (T-37, AC-1 to AC-5): the speed of the machine, measured on fake counters.

No model, no Ollama, no embedder file: the backend, the embedder, the hardware source and the host
memory are fakes. The fake counters are chosen so that the speeds are worked out by hand.
"""

import datetime as dt
import json
import logging
import tomllib
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest

from esco_hr_agent.config import Settings
from esco_hr_agent.llm import ollama
from esco_hr_agent.llm.base import (
    LlmRequest,
    LlmUnavailable,
    RawChat,
    estimate_tokens,
)
from esco_hr_agent.llm.ollama import OllamaBackend, calibrated_speeds, calibration_path
from esco_hr_agent.loadtest import cli
from esco_hr_agent.loadtest.calibrate import (
    DECODE_PROMPT_NAME,
    DECODE_SAMPLES,
    DECODE_TOKENS,
    EMBED_SAMPLES,
    EMBED_TEXTS,
    EXIT_FAILED,
    EXIT_OK,
    EXIT_STOPPED,
    PREFILL_PROMPT_NAME,
    PREFILL_SAMPLES,
    CalibrationError,
    Tools,
    decode_speed,
    median,
    prefill_speed,
    run_calibrate,
    tokens_per_second,
)
from esco_hr_agent.loadtest.hardware import hardware_profile
from esco_hr_agent.loadtest.runguard import RunLock
from esco_hr_agent.retrieval.embedder import Vectors
from esco_hr_agent.retrieval.model_files import ModelFileError

NS = 1_000_000_000
DIGEST = Settings().llm_digest
OTHER_DIGEST = "b" * 64
NOW = dt.datetime(2026, 12, 15, 9, 30, tzinfo=dt.UTC)


def real_settings(tmp_path: Path, **changes: Any) -> Settings:
    return Settings(llm_backend="ollama", app_mode="normal", data_dir=tmp_path, **changes)


def raw(
    *,
    prompt_tokens: int = 0,
    prompt_ns: int = 0,
    output_tokens: int = 0,
    output_ns: int = 0,
) -> RawChat:
    return RawChat(
        content="x",
        done_reason="stop",
        prompt_tokens=prompt_tokens,
        output_tokens=output_tokens,
        queue_ms=0,
        duration_ms=0,
        prompt_eval_duration=prompt_ns,
        eval_duration=output_ns,
    )


# 36, 18 and 72 token/s: the median is 36, the mean 42
PREFILL_COUNTERS = [(360, 10 * NS), (360, 20 * NS), (360, 5 * NS)]
# 8.8, 4.4 and 17.6 token/s: the median is 8.8, the mean 10.27
DECODE_COUNTERS = [(88, 10 * NS), (88, 20 * NS), (88, 5 * NS)]


class FakeModel:
    """The calibration side of a backend: answers the two prompts from fixed counters."""

    model = "gemma3:4b-it-q4_K_M"
    digest = DIGEST

    def __init__(
        self,
        prefill: Sequence[tuple[int, int]] = PREFILL_COUNTERS,
        decode: Sequence[tuple[int, int]] = DECODE_COUNTERS,
        *,
        not_ready: str | None = None,
        fail_on_call: int | None = None,
    ) -> None:
        self._prefill = iter(prefill)
        self._decode = iter(decode)
        self._not_ready = not_ready
        self._fail_on_call = fail_on_call
        self.requests: list[LlmRequest] = []
        self.warmed = False

    async def warm_up(self) -> None:
        self.warmed = True

    def is_ready(self) -> bool:
        return self._not_ready is None

    def not_ready_reason(self) -> str | None:
        return self._not_ready

    async def chat(self, request: LlmRequest, json_schema: dict[str, Any] | None) -> RawChat:
        self.requests.append(request)
        if self._fail_on_call == len(self.requests):
            raise LlmUnavailable("a modellszerver nem érhető el")
        if request.prompt_name == PREFILL_PROMPT_NAME:
            tokens, nanoseconds = next(self._prefill)
            return raw(prompt_tokens=tokens, prompt_ns=nanoseconds, output_tokens=1, output_ns=NS)
        tokens, nanoseconds = next(self._decode)
        return raw(prompt_tokens=20, prompt_ns=NS, output_tokens=tokens, output_ns=nanoseconds)


class FakeEmbedder:
    def __init__(self) -> None:
        self.batches: list[int] = []

    def embed_passages(self, texts: Sequence[str], batch_size: int = 32) -> Vectors:
        self.batches.append(len(texts))
        return np.zeros((len(texts), 4), dtype=np.float32)


class FakeSource:
    """A hardware source that knows two facts; the profile is compared to itself."""

    def cpu_model(self) -> str | None:
        return "Test CPU"

    def physical_cores(self) -> int | None:
        return 4

    def logical_cores(self) -> int | None:
        return 8

    def ram_bytes(self) -> int | None:
        return 16 * 2**30

    def os_description(self) -> str | None:
        return "Test OS"

    def wsl_settings(self) -> Mapping[str, str | None] | None:
        return None

    def pagefile_setting(self) -> str | None:
        return None

    def ollama_version(self) -> str | None:
        return "0.40.21"

    def ollama_image_digest(self) -> str | None:
        return None

    def model_digest(self, tag: str) -> str | None:
        return DIGEST

    def cpu_flags(self) -> Mapping[str, bool] | None:
        return {"avx2": True}

    def docker_version(self) -> str | None:
        return None

    def code_version(self) -> Mapping[str, str | bool | None] | None:
        return {"commit": "c0", "src_tree": "5e", "lock": "10", "dirty": False}


@dataclass(frozen=True)
class Host:
    windows_free_gb: float | None = 8.0
    commit_fraction: float | None = 0.5


def timer(*elapsed: float) -> Callable[[], float]:
    """A clock that shows `elapsed` seconds between every pair of readings."""

    def readings() -> Iterator[float]:
        moment = 0.0
        for seconds in elapsed:
            yield moment
            yield moment + seconds
            moment += seconds + 1

    source = readings()
    return lambda: next(source)


@dataclass
class Setup:
    settings: Settings
    model: FakeModel
    embedder: FakeEmbedder
    said: list[str]
    tools: Tools


def setup(
    tmp_path: Path,
    *,
    settings: Settings | None = None,
    model: FakeModel | None = None,
    host: Callable[[], Host] = Host,
    embedder_factory: Callable[[FakeEmbedder], FakeEmbedder] | None = None,
) -> Setup:
    chosen = settings or real_settings(tmp_path)
    fake_model = model or FakeModel()
    fake_embedder = FakeEmbedder()
    said: list[str] = []

    def load_embedder() -> FakeEmbedder:
        return embedder_factory(fake_embedder) if embedder_factory else fake_embedder

    tools = Tools(
        backend=fake_model,
        embedder=load_embedder,
        hardware=FakeSource(),
        host=host,
        emit=said.append,
        clock=timer(1.0, 2.0, 0.5),
        now=lambda: NOW,
    )
    return Setup(chosen, fake_model, fake_embedder, said, tools)


def written(settings: Settings) -> dict[str, Any]:
    loaded = json.loads(calibration_path(settings).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


# --------------------------------------------------------------------------------------- AC-1


@pytest.mark.parametrize(
    ("tokens", "nanoseconds", "expected"),
    [(360, 10 * NS, 36.0), (88, 10 * NS, 8.8), (1000, 2 * NS, 500.0), (5, NS // 2, 10.0)],
)
def test_the_speed_is_the_counter_over_the_duration_in_seconds(
    tokens: int, nanoseconds: int, expected: float
) -> None:
    assert tokens_per_second(tokens, nanoseconds) == pytest.approx(expected)


@pytest.mark.parametrize(("tokens", "nanoseconds"), [(0, NS), (10, 0), (-1, NS), (10, -5)])
def test_a_missing_counter_is_an_error_and_not_a_speed(tokens: int, nanoseconds: int) -> None:
    with pytest.raises(CalibrationError):
        tokens_per_second(tokens, nanoseconds)


def test_prefill_reads_the_prompt_counters_and_decode_the_output_counters() -> None:
    answer = raw(prompt_tokens=360, prompt_ns=10 * NS, output_tokens=88, output_ns=20 * NS)

    assert prefill_speed(answer) == pytest.approx(36.0)
    assert decode_speed(answer) == pytest.approx(4.4)


def test_a_one_token_answer_is_no_decode_measurement() -> None:
    with pytest.raises(CalibrationError):
        decode_speed(raw(output_tokens=1, output_ns=NS))


def test_the_median_is_not_the_mean() -> None:
    assert median([36.0, 18.0, 72.0]) == 36.0
    assert median([1.0, 2.0, 3.0, 4.0]) == 2.5


def test_the_call_series_is_a_long_prompt_with_a_short_answer_then_the_reverse(
    tmp_path: Path,
) -> None:
    run = setup(tmp_path)

    assert run_calibrate(run.settings, run.tools) == EXIT_OK

    names = [request.prompt_name for request in run.model.requests]
    assert names == [PREFILL_PROMPT_NAME] * PREFILL_SAMPLES + [DECODE_PROMPT_NAME] * DECODE_SAMPLES
    prefill = [r for r in run.model.requests if r.prompt_name == PREFILL_PROMPT_NAME]
    decode = [r for r in run.model.requests if r.prompt_name == DECODE_PROMPT_NAME]
    assert all(request.num_predict == 1 for request in prefill)
    assert all(request.characters() >= 3000 for request in prefill)
    assert all(request.num_predict == DECODE_TOKENS >= 100 for request in decode)
    assert all(request.characters() <= 300 for request in decode)


def test_every_prefill_prompt_differs_so_a_prompt_cache_cannot_answer(tmp_path: Path) -> None:
    run = setup(tmp_path)

    assert run_calibrate(run.settings, run.tools) == EXIT_OK

    prompts = [r.user for r in run.model.requests if r.prompt_name == PREFILL_PROMPT_NAME]
    assert len(set(prompts)) == PREFILL_SAMPLES


def test_the_longest_call_fits_the_context_window(tmp_path: Path) -> None:
    run = setup(tmp_path)
    run_calibrate(run.settings, run.tools)

    for request in run.model.requests:
        tokens = estimate_tokens(request.characters()) + request.num_predict
        assert tokens < run.settings.num_ctx


def test_the_prefill_and_decode_values_are_medians(tmp_path: Path) -> None:
    run = setup(tmp_path)

    run_calibrate(run.settings, run.tools)

    saved = written(run.settings)
    assert saved["prefill_tps"] == 36.0
    assert saved["decode_tps"] == 8.8


def test_embedding_speed_is_documents_per_second_and_a_median(tmp_path: Path) -> None:
    run = setup(tmp_path)
    count = len(EMBED_TEXTS)

    run_calibrate(run.settings, run.tools)

    # the clock shows 1.0, 2.0 and 0.5 s per run: count / 1, count / 2 and count / 0.5
    assert written(run.settings)["embed_dps"] == round(count / 1.0, 2)
    assert run.embedder.batches[0] < count  # the warm-up run is short and not timed
    assert run.embedder.batches[1:] == [count] * EMBED_SAMPLES


def test_the_embedding_texts_are_fixed_and_distinct() -> None:
    assert len(EMBED_TEXTS) >= 32
    assert len(set(EMBED_TEXTS)) == len(EMBED_TEXTS)


# --------------------------------------------------------------------------------------- AC-2


def test_the_file_holds_values_profile_digest_time_and_sample_counts(tmp_path: Path) -> None:
    run = setup(tmp_path)

    assert run_calibrate(run.settings, run.tools) == EXIT_OK

    saved = written(run.settings)
    assert calibration_path(run.settings) == tmp_path / "index" / "calibration.json"
    assert saved["prefill_tps"] == 36.0
    assert saved["decode_tps"] == 8.8
    assert saved["embed_dps"] > 0
    assert saved["model_digest"] == DIGEST
    assert saved["model_tag"] == run.settings.llm_model
    assert saved["measured_at"] == "2026-12-15T09:30:00+00:00"
    assert saved["samples"] == {
        "prefill": PREFILL_SAMPLES,
        "decode": DECODE_SAMPLES,
        "embed": EMBED_SAMPLES,
    }
    assert saved["hardware_profile"] == json.loads(
        json.dumps(hardware_profile(FakeSource(), run.settings))
    )


def test_the_written_file_is_the_one_the_timeout_formula_reads(tmp_path: Path) -> None:
    run = setup(tmp_path)

    run_calibrate(run.settings, run.tools)

    assert calibrated_speeds(run.settings) == (36.0, 8.8)


def test_the_result_is_written_in_one_step_and_the_values_are_printed(tmp_path: Path) -> None:
    run = setup(tmp_path)

    run_calibrate(run.settings, run.tools)

    assert sorted(path.name for path in (tmp_path / "index").iterdir()) == ["calibration.json"]
    shown = "\n".join(run.said)
    assert "36" in shown
    assert "8,8" in shown


def test_the_run_is_announced_with_an_estimated_time_before_the_first_call(
    tmp_path: Path,
) -> None:
    run = setup(tmp_path)

    run_calibrate(run.settings, run.tools)

    assert "becsült ideje" in run.said[0]


# --------------------------------------------------------------------------------------- AC-3


def with_digest(text: str) -> str:
    return text.replace("DIGEST", DIGEST)


def put_calibration(settings: Settings, **fields: Any) -> Path:
    content = {"prefill_tps": 20.0, "decode_tps": 5.0, "model_digest": DIGEST, **fields}
    path = calibration_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content), encoding="utf-8")
    return path


def test_without_a_file_the_defaults_are_used(tmp_path: Path) -> None:
    assert calibrated_speeds(real_settings(tmp_path)) == (36, 8.8)


def test_a_file_with_the_same_digest_gives_the_speeds(tmp_path: Path) -> None:
    settings = real_settings(tmp_path)
    put_calibration(settings)

    assert calibrated_speeds(settings) == (20.0, 5.0)


def test_a_different_digest_warns_and_is_not_used(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    settings = real_settings(tmp_path)
    put_calibration(settings, model_digest=OTHER_DIGEST)

    with caplog.at_level(logging.WARNING, logger=ollama.__name__):
        speeds = calibrated_speeds(settings)

    assert speeds == (36, 8.8)
    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    assert "digest" in caplog.text


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[]",
        '{"prefill_tps": 20}',
        with_digest('{"prefill_tps": 0, "decode_tps": 5, "model_digest": "DIGEST"}'),
        with_digest('{"prefill_tps": "fast", "decode_tps": 5, "model_digest": "DIGEST"}'),
        with_digest('{"prefill_tps": true, "decode_tps": 5, "model_digest": "DIGEST"}'),
        with_digest('{"prefill_tps": 1e999, "decode_tps": 5, "model_digest": "DIGEST"}'),
        with_digest('{"prefill_tps": 20, "decode_tps": 1e6, "model_digest": "DIGEST"}'),
        with_digest('{"prefill_tps": 0.05, "decode_tps": 5, "model_digest": "DIGEST"}'),
    ],
)
def test_a_broken_file_warns_and_the_defaults_stay(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, text: str
) -> None:
    settings = real_settings(tmp_path)
    path = calibration_path(settings)
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger=ollama.__name__):
        speeds = calibrated_speeds(settings)

    assert speeds == (36, 8.8)
    assert len(caplog.records) == 1


def test_a_speed_the_operator_set_wins_over_the_file(tmp_path: Path) -> None:
    settings = real_settings(tmp_path, prefill_tokens_per_s=50)
    put_calibration(settings)

    assert calibrated_speeds(settings) == (50, 5.0)


async def test_the_backend_limits_a_call_with_the_calibrated_speeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[Any, ...]] = []

    def record(*args: Any) -> int:
        seen.append(args)
        return 30

    reply = {
        "message": {"role": "assistant", "content": "x"},
        "done": True,
        "done_reason": "stop",
    }
    monkeypatch.setattr(ollama, "call_timeout_s", record)
    settings = real_settings(tmp_path)
    put_calibration(settings)
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=reply))
    backend = OllamaBackend(settings, transport, estimator=lambda chars: 100)

    await backend.chat(LlmRequest("p", "s", "u", 50), None)

    assert seen == [(100, 50, 20.0, 5.0)]


# --------------------------------------------------------------------------------------- AC-4


@pytest.mark.parametrize("mode", ["demo", "test", "loadtest"])
def test_the_mock_backend_records_nothing_and_exits_with_an_error(
    tmp_path: Path, mode: str
) -> None:
    settings = Settings(llm_backend="mock", app_mode=mode, data_dir=tmp_path)  # type: ignore[arg-type]
    run = setup(tmp_path, settings=settings)

    code = run_calibrate(settings, run.tools)

    assert code == EXIT_STOPPED
    assert "nincs valódi modell" in " ".join(run.said).lower()
    assert not calibration_path(settings).exists()
    assert run.model.requests == []
    assert not run.model.warmed


def test_an_unavailable_model_records_nothing_and_exits_with_an_error(tmp_path: Path) -> None:
    run = setup(tmp_path, model=FakeModel(not_ready="Az Ollama nem érhető el."))

    code = run_calibrate(run.settings, run.tools)

    assert code == EXIT_STOPPED
    shown = " ".join(run.said)
    assert "nincs valódi modell" in shown.lower()
    assert "Az Ollama nem érhető el." in shown
    assert not calibration_path(run.settings).exists()
    assert run.model.requests == []


def test_a_call_that_fails_in_the_middle_leaves_no_file(tmp_path: Path) -> None:
    run = setup(tmp_path, model=FakeModel(fail_on_call=PREFILL_SAMPLES + 1))

    assert run_calibrate(run.settings, run.tools) == EXIT_FAILED

    assert not calibration_path(run.settings).exists()


def test_a_counter_the_model_did_not_give_leaves_no_file(tmp_path: Path) -> None:
    run = setup(tmp_path, model=FakeModel(prefill=[(360, 0)] * 3))

    assert run_calibrate(run.settings, run.tools) == EXIT_FAILED

    assert not calibration_path(run.settings).exists()


def test_a_missing_embedder_file_leaves_no_file(tmp_path: Path) -> None:
    def missing(_embedder: FakeEmbedder) -> FakeEmbedder:
        raise ModelFileError("Hiányzik a modellfájl.")

    run = setup(tmp_path, embedder_factory=missing)

    assert run_calibrate(run.settings, run.tools) == EXIT_FAILED

    assert not calibration_path(run.settings).exists()
    assert "Hiányzik a modellfájl." in " ".join(run.said)


def test_a_failed_run_keeps_the_earlier_file(tmp_path: Path) -> None:
    settings = real_settings(tmp_path)
    before = put_calibration(settings).read_text(encoding="utf-8")
    run = setup(tmp_path, model=FakeModel(fail_on_call=1))

    assert run_calibrate(settings, run.tools) == EXIT_FAILED

    assert calibration_path(settings).read_text(encoding="utf-8") == before


def test_the_command_line_refuses_the_mock_backend(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = {"LLM_BACKEND": "mock", "APP_MODE": "demo", "DATA_DIR": str(tmp_path)}

    code = cli.main(["calibrate"], env=env)

    assert code == EXIT_STOPPED
    assert "nincs valódi modell" in capsys.readouterr().out.lower()
    assert not (tmp_path / "index" / "calibration.json").exists()


def test_the_command_line_reports_a_bad_setting_without_a_traceback(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = cli.main(["calibrate"], env={"LLM_BACKEND": "gpu"})

    assert code == EXIT_STOPPED
    assert "LLM_BACKEND" in capsys.readouterr().err


# --------------------------------------------------------------------------------------- AC-5


def test_a_run_that_holds_the_lock_refuses_the_calibration(tmp_path: Path) -> None:
    run = setup(tmp_path)
    lock_path = tmp_path / "index" / "run.lock"

    with RunLock(lock_path, "eval-first", real_model=True):
        code = run_calibrate(run.settings, run.tools)

    assert code == EXIT_STOPPED
    assert "eval-first" in " ".join(run.said)
    assert run.model.requests == []
    assert not calibration_path(run.settings).exists()


def test_the_lock_is_free_after_the_run(tmp_path: Path) -> None:
    run = setup(tmp_path)

    run_calibrate(run.settings, run.tools)

    assert not (tmp_path / "index" / "run.lock").exists()


def test_the_lock_is_free_after_a_failed_run(tmp_path: Path) -> None:
    run = setup(tmp_path, model=FakeModel(fail_on_call=1))

    run_calibrate(run.settings, run.tools)

    assert not (tmp_path / "index" / "run.lock").exists()


@pytest.mark.parametrize(
    "host",
    [Host(1.0, 0.5), Host(8.0, 0.95), Host(None, 0.5), Host(8.0, None)],
    ids=["low free memory", "high commit", "free unreadable", "commit unreadable"],
)
def test_the_host_guard_stops_the_run_before_the_first_call(tmp_path: Path, host: Host) -> None:
    run = setup(tmp_path, host=lambda: host)

    code = run_calibrate(run.settings, run.tools)

    assert code == EXIT_STOPPED
    assert "memóriaőr" in " ".join(run.said)
    assert run.model.requests == []
    assert not calibration_path(run.settings).exists()


@pytest.mark.parametrize("host", [Host(None, 0.5), Host(8.0, None)], ids=["free", "commit"])
def test_an_unreadable_host_says_that_the_guard_reads_only_on_windows(
    tmp_path: Path, host: Host
) -> None:
    run = setup(tmp_path, host=lambda: host)

    code = run_calibrate(run.settings, run.tools)

    said = " ".join(run.said)
    assert code == EXIT_STOPPED
    assert "csak Windowson" in said
    assert "1,5 GB" not in said  # nothing is low: the reading is missing
    assert run.model.requests == []


def test_the_command_line_stops_on_ctrl_c_without_a_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def interrupted(settings: Settings, tools: Any) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "run_calibrate", interrupted)
    monkeypatch.setattr(cli, "build_tools", lambda settings: None)

    code = cli.main(["calibrate"], env={"DATA_DIR": str(tmp_path)})

    assert code == EXIT_STOPPED
    assert "megszak" in capsys.readouterr().err.lower()


def test_the_host_guard_is_asked_again_during_the_run(tmp_path: Path) -> None:
    readings = iter([Host(8.0, 0.5), Host(8.0, 0.5), Host(0.5, 0.5)])
    run = setup(tmp_path, host=lambda: next(readings, Host(0.5, 0.5)))

    code = run_calibrate(run.settings, run.tools)

    assert code == EXIT_STOPPED
    assert 0 < len(run.model.requests) < PREFILL_SAMPLES + DECODE_SAMPLES
    assert not calibration_path(run.settings).exists()


# ------------------------------------------------------------------------------------ the task


def test_the_poe_task_runs_the_calibrate_command(repo_root: Path) -> None:
    project = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))

    task = project["tool"]["poe"]["tasks"]["calibrate"]

    assert task["cmd"] == "python -m esco_hr_agent.loadtest.cli calibrate"
