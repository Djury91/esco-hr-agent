"""`warm-cache` (T-37, AC-6 to AC-8): the demo CVs go into the durable extraction cache.

No model and no network: the model is a fake backend that answers from the text of the call, or
the rule-based demo mock. The six CVs are the synthetic ones of `data/synthetic/cvs`.
"""

import re
import shutil
import sqlite3
import sys
import tomllib
from collections.abc import Awaitable, Callable
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
import yaml
from support.extraction import answer, items, skill

from esco_hr_agent.config import Settings
from esco_hr_agent.extraction import cli
from esco_hr_agent.extraction.cache import DEMO, StoredCache, cache_key, create_cache, session_scope
from esco_hr_agent.extraction.extract import PROMPT_NAME, PROMPT_VERSION
from esco_hr_agent.extraction.warm import (
    EXIT_FAILED,
    EXIT_OK,
    EXIT_STOPPED,
    SECONDS_PER_CV,
    Tools,
    run_warm_cache,
)
from esco_hr_agent.graph.nodes.guard import masked_cv_or_none
from esco_hr_agent.llm.base import LlmRequest, LlmUnavailable, RawChat
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.llm.prompts import load_prompt
from esco_hr_agent.loadtest.runguard import RunLock
from esco_hr_agent.samples import load_samples, read_sample_text

FIRST_LINE = re.compile(r"^(\d+)\| ", re.MULTILINE)
CARRIES_LINE_ONE = re.compile(r"^1\| ", re.MULTILINE)
SIX = 6
DIGEST = "d" * 64


class Recorder:
    """A fake model: it cites the first line it was given, and fails on marker words.

    `hiba-elso` in the text: the call fails (`llm_error`). `reszleges` in the text: the first
    call (it carries line 1) gives a full answer and the continuation fails (`partial`).
    `megszakit` in the text: the user presses Ctrl+C.
    """

    model = "recorder"
    digest = DIGEST

    def __init__(self, events: list[str] | None = None) -> None:
        self.calls: list[LlmRequest] = []
        self._events = events if events is not None else []

    async def chat(self, request: LlmRequest, json_schema: dict[str, Any] | None) -> RawChat:
        self.calls.append(request)
        self._events.append("call")
        text = request.user
        if "megszakit" in text:
            raise KeyboardInterrupt
        if "hiba-elso" in text or ("reszleges" in text and not CARRIES_LINE_ONE.search(text)):
            raise LlmUnavailable("a modellszerver nem érhető el")
        if "reszleges" in text:
            return reply(answer(*items(3, 15)))
        first = int(FIRST_LINE.findall(text)[0])
        return reply(answer(skill(first, "készség", "skill")))


def reply(content: str) -> RawChat:
    return RawChat(content, "stop", 100, 20, 0, 0)


async def ready() -> str | None:
    return None


def settings(tmp_path: Path, **changes: Any) -> Settings:
    values: dict[str, Any] = {
        "llm_backend": "ollama",
        "app_mode": "normal",
        "state_dir": tmp_path / "state",
        "data_dir": tmp_path / "data",
    }
    return Settings(**{**values, **changes})


def put_demo_cvs(repo_root: Path, config: Settings) -> Path:
    target = config.data_dir / "synthetic" / "cvs"
    shutil.copytree(repo_root / "data" / "synthetic" / "cvs", target)
    return target


def put_cvs(config: Settings, texts: dict[str, str]) -> None:
    """A manifest and the files of the given CVs, in the place the command looks for them."""
    folder = config.data_dir / "synthetic" / "cvs"
    folder.mkdir(parents=True)
    manifest = []
    for cv_id, text in texts.items():
        (folder / f"{cv_id}.md").write_text(text, encoding="utf-8")
        manifest.append(
            {
                "cv_id": cv_id,
                "file": f"{cv_id}.md",
                "title": cv_id,
                "occupation_uri": "http://data.europa.eu/esco/occupation/x",
                "occupation_label": "x",
                "group": None,
                "fit": "strong",
                "note": "x",
            }
        )
    (folder / "manifest.yaml").write_text(
        yaml.safe_dump(manifest, allow_unicode=True), encoding="utf-8"
    )


def plain_cv(*marker_lines: str) -> str:
    return "\n".join(
        ["Tapasztalat", "Raktárosként dolgoztam három évig.", *marker_lines, "Targoncát vezettem."]
    )


def long_cv() -> str:
    return "\n".join(["Tapasztalat", "reszleges", *(f"{n}. sor" for n in range(20))])


class Run:
    def __init__(
        self,
        config: Settings,
        backend: Recorder | None = None,
        ready_: Callable[[], Awaitable[str | None]] = ready,
    ) -> None:
        self.settings = config
        self.events: list[str] = []
        self.backend = backend or Recorder(self.events)
        self.said: list[str] = []
        self.tools = Tools(
            llm=LLMClient(self.backend),
            cache=create_cache(config),
            ready=ready_,
            emit=self._emit,
        )

    def _emit(self, line: str) -> None:
        self.events.append(line)
        self.said.append(line)

    def go(self) -> int:
        return run_warm_cache(self.settings, self.tools)

    @property
    def text(self) -> str:
        return "\n".join(self.said)


def stored_keys(config: Settings) -> list[str]:
    path = config.state_dir / "extraction_cache.sqlite"
    if not path.exists():
        return []
    with closing(sqlite3.connect(path)) as connection:
        return [row[0] for row in connection.execute("SELECT key FROM extraction")]


@pytest.fixture
def demo(repo_root: Path, tmp_path: Path) -> Run:
    config = settings(tmp_path)
    put_demo_cvs(repo_root, config)
    return Run(config)


# --------------------------------------------------------------------------------------- AC-6


def test_all_six_demo_cvs_are_extracted_and_stored(demo: Run) -> None:
    assert demo.go() == EXIT_OK

    assert len(demo.backend.calls) == SIX
    assert len(stored_keys(demo.settings)) == SIX


def test_each_entry_is_the_demo_entry_of_the_masked_text(demo: Run, repo_root: Path) -> None:
    demo.go()

    folder = demo.settings.data_dir / "synthetic" / "cvs"
    prompt = load_prompt(PROMPT_NAME, PROMPT_VERSION)
    store = StoredCache(demo.settings.state_dir / "extraction_cache.sqlite")
    for sample in load_samples(folder):
        masked = masked_cv_or_none(
            sample.cv_id, read_sample_text(folder, sample), demo.settings.max_cv_chars
        )
        assert masked is not None
        key = cache_key(masked, prompt, DIGEST)
        assert store.get(key, scope=DEMO) is not None
        assert store.get(key, scope=DEMO).status == "ok"  # type: ignore[union-attr]
        assert store.get(key, scope=session_scope("someone")) is not None  # sessions see `demo`


def test_the_model_gets_the_masked_text_only(demo: Run) -> None:
    demo.go()

    sent = "\n".join(request.user for request in demo.backend.calls)
    assert "@example.invalid" not in sent
    assert "+36 70" not in sent


def test_a_demo_entry_is_on_the_disk_and_a_session_entry_is_not(demo: Run) -> None:
    demo.go()

    reopened = StoredCache(demo.settings.state_dir / "extraction_cache.sqlite")
    assert len(stored_keys(demo.settings)) == SIX
    assert reopened.get(stored_keys(demo.settings)[0], scope=DEMO) is not None


def test_every_cv_of_the_manifest_is_reported(demo: Run, repo_root: Path) -> None:
    demo.go()

    for cv_id in (f"cv-0{number}" for number in range(1, SIX + 1)):
        assert cv_id in demo.text


# --------------------------------------------------------------------------------------- AC-7


def test_the_second_run_skips_every_cv_with_no_model_call(demo: Run) -> None:
    demo.go()
    first_calls = len(demo.backend.calls)
    demo.said.clear()

    assert demo.go() == EXIT_OK

    assert len(demo.backend.calls) == first_calls
    assert len(stored_keys(demo.settings)) == SIX
    assert demo.text.count("kihagyva") == SIX


def test_the_estimated_time_is_printed_before_the_first_call(demo: Run) -> None:
    demo.go()

    first_call = demo.events.index("call")
    estimate = next(i for i, line in enumerate(demo.events) if "kb. 12 perc" in line)
    assert estimate < first_call
    assert SECONDS_PER_CV == 120


def test_the_estimate_counts_only_the_cvs_still_to_do(repo_root: Path, tmp_path: Path) -> None:
    config = settings(tmp_path)
    put_demo_cvs(repo_root, config)
    Run(config).go()
    second = Run(config)

    second.go()

    assert "kb. 12 perc" not in second.text
    assert "kb. 0 perc" in second.text


def test_an_interrupted_run_goes_on_with_the_next_cv(repo_root: Path, tmp_path: Path) -> None:
    config = settings(tmp_path)
    folder = put_demo_cvs(repo_root, config)
    marked = folder / "cv-03.md"
    marked.write_text(marked.read_text(encoding="utf-8") + "\nmegszakit\n", encoding="utf-8")
    first = Run(config)

    with pytest.raises(KeyboardInterrupt):
        first.go()

    assert len(first.backend.calls) == 3
    assert len(stored_keys(config)) == 2
    marked.write_text(marked.read_text(encoding="utf-8").replace("megszakit", ""), encoding="utf-8")
    second = Run(config)
    assert second.go() == EXIT_OK
    assert len(second.backend.calls) == SIX - 2
    assert len(stored_keys(config)) == SIX


# --------------------------------------------------------------------------------------- AC-8


@pytest.mark.parametrize("mode", ["test", "loadtest"])
def test_a_mock_run_outside_the_demo_mode_skips_itself_and_exits_zero(
    repo_root: Path, tmp_path: Path, mode: str
) -> None:
    config = settings(tmp_path, llm_backend="mock", app_mode=mode)
    put_demo_cvs(repo_root, config)
    run = Run(config)

    assert run.go() == EXIT_OK

    assert "kihagy" in run.text
    assert run.backend.calls == []
    assert stored_keys(config) == []


def test_the_demo_mock_warms_the_cache_under_its_own_digest(
    repo_root: Path, tmp_path: Path
) -> None:
    config = settings(tmp_path, llm_backend="mock", app_mode="demo")
    put_demo_cvs(repo_root, config)
    said: list[str] = []
    tools = cli.build_tools(config, emit=said.append)

    assert run_warm_cache(config, tools) == EXIT_OK

    keys = stored_keys(config)
    assert len(keys) == SIX
    assert all(":demo-mock-v1:" in key for key in keys)
    assert not any("kihagy" in line for line in said)


def test_an_llm_error_and_a_partial_cv_are_reported_not_stored_and_the_rest_goes_on(
    tmp_path: Path,
) -> None:
    config = settings(tmp_path)
    put_cvs(
        config,
        {
            "cv-a": plain_cv(),
            "cv-b": plain_cv("hiba-elso"),
            "cv-c": long_cv(),
            "cv-d": plain_cv("második"),
        },
    )
    run = Run(config)

    assert run.go() == EXIT_FAILED

    assert len(stored_keys(config)) == 2
    assert "cv-b" in run.text and "llm_error" in run.text
    assert "cv-c" in run.text and "partial" in run.text
    assert "cv-d" in run.text


def test_a_failed_cv_is_tried_again_by_the_next_run(tmp_path: Path) -> None:
    config = settings(tmp_path)
    put_cvs(config, {"cv-a": plain_cv(), "cv-b": plain_cv("hiba-elso")})
    Run(config).go()
    second = Run(config)

    assert second.go() == EXIT_FAILED

    assert len(second.backend.calls) == 1
    assert len(stored_keys(config)) == 1


def test_a_cv_that_the_guard_rejects_is_reported_and_the_rest_goes_on(tmp_path: Path) -> None:
    config = settings(tmp_path)
    put_cvs(config, {"cv-a": "x" * 40_000, "cv-b": plain_cv()})
    run = Run(config)

    assert run.go() == EXIT_FAILED

    assert len(run.backend.calls) == 1
    assert len(stored_keys(config)) == 1
    assert "cv-a" in run.text


def test_a_missing_cv_file_is_reported_and_the_rest_goes_on(tmp_path: Path) -> None:
    config = settings(tmp_path)
    put_cvs(config, {"cv-a": plain_cv(), "cv-b": plain_cv("második")})
    (config.data_dir / "synthetic" / "cvs" / "cv-a.md").unlink()
    run = Run(config)

    assert run.go() == EXIT_FAILED

    assert len(stored_keys(config)) == 1
    assert "cv-a" in run.text


def test_no_cv_text_is_printed(tmp_path: Path) -> None:
    config = settings(tmp_path)
    put_cvs(config, {"cv-a": plain_cv("titkos-szoveg", "hiba-elso")})
    run = Run(config)

    run.go()

    assert "titkos-szoveg" not in run.text


def test_a_model_that_is_not_ready_stops_the_run_before_any_call(
    repo_root: Path, tmp_path: Path
) -> None:
    config = settings(tmp_path)
    put_demo_cvs(repo_root, config)

    async def not_ready() -> str | None:
        return "A modell digestje eltér."

    run = Run(config, ready_=not_ready)

    assert run.go() == EXIT_STOPPED

    assert "A modell digestje eltér." in run.text
    assert run.backend.calls == []
    assert stored_keys(config) == []


def test_a_switched_off_cache_stops_the_run_because_it_would_store_nothing(
    repo_root: Path, tmp_path: Path
) -> None:
    config = settings(tmp_path, extraction_cache="off")
    put_demo_cvs(repo_root, config)
    run = Run(config)

    assert run.go() == EXIT_STOPPED

    assert "gyorsítótár" in run.text
    assert run.backend.calls == []


def test_a_missing_manifest_stops_the_run(tmp_path: Path) -> None:
    run = Run(settings(tmp_path))

    assert run.go() == EXIT_STOPPED

    assert run.backend.calls == []


# ------------------------------------------------------------------------- the command line


def fake_build(run: Run) -> Callable[..., Tools]:
    return lambda config, emit=print: run.tools


def env_of(config: Settings) -> dict[str, str]:
    return {
        "LLM_BACKEND": config.llm_backend,
        "APP_MODE": config.app_mode,
        "STATE_DIR": str(config.state_dir),
        "DATA_DIR": str(config.data_dir),
    }


def test_the_command_runs_the_warm_up(demo: Run) -> None:
    code = cli.main(["warm-cache"], env=env_of(demo.settings), build=fake_build(demo))

    assert code == EXIT_OK
    assert len(stored_keys(demo.settings)) == SIX


def test_the_command_refuses_a_run_while_another_real_model_run_holds_the_lock(
    demo: Run,
) -> None:
    with RunLock(demo.settings.data_dir / "index" / "run.lock", "eval-first", real_model=True):
        code = cli.main(["warm-cache"], env=env_of(demo.settings), build=fake_build(demo))

    assert code == EXIT_STOPPED
    assert demo.backend.calls == []


def test_the_command_runs_without_a_lock_where_the_host_tools_are_not_installed(
    demo: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The `api` image has no `psutil`, so `loadtest.runguard` cannot be imported there."""
    monkeypatch.setitem(sys.modules, "psutil", None)
    monkeypatch.delitem(sys.modules, "esco_hr_agent.loadtest.runguard")

    code = cli.main(["warm-cache"], env=env_of(demo.settings), build=fake_build(demo))

    assert code == EXIT_OK
    assert len(stored_keys(demo.settings)) == SIX


def test_a_broken_run_guard_is_not_taken_for_a_missing_psutil(
    demo: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a missing `psutil` may drop the lock; any other import error is a bug (STATUS Q138)."""
    monkeypatch.setitem(sys.modules, "esco_hr_agent.loadtest.runguard", None)

    with pytest.raises(ImportError):
        cli.main(["warm-cache"], env=env_of(demo.settings), build=fake_build(demo))

    assert demo.backend.calls == []


def test_a_cache_that_cannot_be_opened_is_reported_without_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = settings(tmp_path)

    def broken(config: Settings, emit: Callable[[str], None] = print) -> Tools:
        raise OSError("csak olvasható a mappa")

    code = cli.main(["warm-cache"], env=env_of(config), build=broken)

    assert code == EXIT_STOPPED
    assert "csak olvasható a mappa" in capsys.readouterr().err
    assert not (config.data_dir / "index" / "run.lock").exists()


def test_the_command_frees_the_lock_after_the_run(demo: Run) -> None:
    cli.main(["warm-cache"], env=env_of(demo.settings), build=fake_build(demo))

    assert not (demo.settings.data_dir / "index" / "run.lock").exists()


def test_the_command_says_how_to_go_on_after_an_interrupt(
    repo_root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = settings(tmp_path)
    folder = put_demo_cvs(repo_root, config)
    (folder / "cv-02.md").write_text("megszakit", encoding="utf-8")
    run = Run(config)

    code = cli.main(["warm-cache"], env=env_of(config), build=fake_build(run))

    assert code == cli.EXIT_INTERRUPTED
    assert "futtasd újra" in capsys.readouterr().err
    assert len(stored_keys(config)) == 1


def test_a_bad_setting_is_reported_without_a_traceback(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["warm-cache"], env={"LLM_BACKEND": "gpu"}) == EXIT_STOPPED
    assert "LLM_BACKEND" in capsys.readouterr().err


def test_the_poe_task_runs_the_warm_cache_command(repo_root: Path) -> None:
    project = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))

    task = project["tool"]["poe"]["tasks"]["warm-cache"]

    assert task["cmd"] == "python -m esco_hr_agent.extraction.cli warm-cache"
