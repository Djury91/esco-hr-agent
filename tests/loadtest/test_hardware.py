"""The hardware profile (T-29, AC-1): a fake source, and `None` for whatever cannot be read."""

import json
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx
import pytest

from esco_hr_agent.config import Settings
from esco_hr_agent.loadtest.hardware import (
    OLLAMA_IMAGE,
    SystemHardwareSource,
    describe_pagefile,
    hardware_profile,
    image_digest,
    parse_wslconfig,
    run_command,
)

DIGEST = "sha256:" + "ab" * 32


class FakeSource:
    """Every fact known, unless a method is listed in `unreadable`."""

    def __init__(self, unreadable: frozenset[str] = frozenset()) -> None:
        self._unreadable = unreadable

    def _read[T](self, name: str, value: T) -> T | None:
        return None if name in self._unreadable else value

    def cpu_model(self) -> str | None:
        return self._read("cpu_model", "Intel(R) Core(TM) i7-1165G7")

    def physical_cores(self) -> int | None:
        return self._read("physical_cores", 4)

    def logical_cores(self) -> int | None:
        return self._read("logical_cores", 8)

    def ram_bytes(self) -> int | None:
        return self._read("ram_bytes", 16 * 2**30)

    def os_description(self) -> str | None:
        return self._read("os_description", "Windows 11 10.0.26300")

    def wsl_settings(self) -> Mapping[str, str | None] | None:
        return self._read(
            "wsl_settings", {"memory": "6GB", "swap": "0", "autoMemoryReclaim": "dropCache"}
        )

    def pagefile_setting(self) -> str | None:
        return self._read("pagefile_setting", r"C:\pagefile.sys 8192 16384")

    def ollama_version(self) -> str | None:
        return self._read("ollama_version", "0.40.21")

    def ollama_image_digest(self) -> str | None:
        return self._read("ollama_image_digest", DIGEST)

    def model_digest(self, tag: str) -> str | None:
        return self._read("model_digest", "68ce" * 16)

    def cpu_flags(self) -> Mapping[str, bool] | None:
        return self._read("cpu_flags", {"avx": True, "avx2": True, "avx512f": True})

    def docker_version(self) -> str | None:
        return self._read("docker_version", "29.1.3")

    def code_version(self) -> Mapping[str, str | bool | None] | None:
        code: dict[str, str | bool | None] = {
            "commit": "c0" * 20,
            "src_tree": "5e" * 20,
            "lock": "10" * 20,
            "dirty": False,
        }
        return self._read("code_version", code)


def test_profile_has_every_fact_of_the_card() -> None:
    settings = Settings(llm_model="gemma3:4b-it-q4_K_M", seed=7, num_thread=3)

    profile = hardware_profile(FakeSource(), settings)

    assert profile["cpu"] == {
        "model": "Intel(R) Core(TM) i7-1165G7",
        "physical_cores": 4,
        "logical_cores": 8,
        "flags": {"avx": True, "avx2": True, "avx512f": True},
    }
    assert profile["ram_bytes"] == 16 * 2**30
    assert profile["os"] == "Windows 11 10.0.26300"
    assert profile["wsl"] == {"memory": "6GB", "swap": "0", "autoMemoryReclaim": "dropCache"}
    assert profile["pagefile"] == r"C:\pagefile.sys 8192 16384"
    assert profile["ollama"] == {"version": "0.40.21", "image_digest": DIGEST}
    assert profile["model"] == {
        "tag": "gemma3:4b-it-q4_K_M",
        "pinned_digest": settings.llm_digest,
        "digest": "68ce" * 16,
    }
    assert profile["hw_profile"] == "default"


def test_profile_has_the_rest_of_the_adr_012_record() -> None:
    """ADR-012: the AVX flags, the Docker version and the code the run measured."""
    profile = hardware_profile(FakeSource(), Settings())

    assert profile["cpu"]["flags"] == {"avx": True, "avx2": True, "avx512f": True}
    assert profile["docker_version"] == "29.1.3"
    assert profile["code"] == {
        "commit": "c0" * 20,
        "src_tree": "5e" * 20,
        "lock": "10" * 20,
        "dirty": False,
    }


def test_profile_records_every_setting_in_use() -> None:
    settings = Settings(seed=7, num_thread=3, use_mmap=True)

    recorded = hardware_profile(FakeSource(), settings)["settings"]

    assert recorded["seed"] == 7
    assert recorded["num_thread"] == 3
    assert recorded["use_mmap"] is True
    assert recorded["llama_arg_cache_ram"] == 0
    assert set(Settings.model_fields) <= set(recorded)


def test_profile_is_plain_json() -> None:
    profile = hardware_profile(FakeSource(), Settings())

    assert json.loads(json.dumps(profile)) == profile


def test_unreadable_facts_are_none_not_errors() -> None:
    names = frozenset(
        {
            "cpu_model",
            "physical_cores",
            "logical_cores",
            "ram_bytes",
            "os_description",
            "wsl_settings",
            "pagefile_setting",
            "ollama_version",
            "ollama_image_digest",
            "model_digest",
            "cpu_flags",
            "docker_version",
            "code_version",
        }
    )

    profile = hardware_profile(FakeSource(unreadable=names), Settings())

    assert profile["cpu"] == {
        "model": None,
        "physical_cores": None,
        "logical_cores": None,
        "flags": None,
    }
    assert profile["docker_version"] is None
    assert profile["code"] == {"commit": None, "src_tree": None, "lock": None, "dirty": None}
    assert profile["ram_bytes"] is None
    assert profile["os"] is None
    assert profile["wsl"] == {"memory": None, "swap": None, "autoMemoryReclaim": None}
    assert profile["pagefile"] is None
    assert profile["ollama"] == {"version": None, "image_digest": None}
    assert profile["model"]["digest"] is None
    assert profile["model"]["tag"] == Settings().llm_model


def test_wslconfig_values_are_read_from_any_section() -> None:
    text = (
        "[wsl2]\n# comment\nmemory=6GB\nprocessors=4\n\n"
        "[experimental]\nautoMemoryReclaim = dropCache\n"
    )

    assert parse_wslconfig(text) == {
        "memory": "6GB",
        "swap": None,
        "autoMemoryReclaim": "dropCache",
    }


def test_wslconfig_that_cannot_be_parsed_gives_none() -> None:
    assert parse_wslconfig("memory=6GB with no section") == {
        "memory": None,
        "swap": None,
        "autoMemoryReclaim": None,
    }


def test_empty_wslconfig_value_is_none() -> None:
    assert parse_wslconfig("[wsl2]\nmemory=\n")["memory"] is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (["C:\\pagefile.sys 8192 16384"], "C:\\pagefile.sys 8192 16384"),
        (["C:\\a.sys 1 2", "D:\\b.sys 3 4"], "C:\\a.sys 1 2; D:\\b.sys 3 4"),
        ("C:\\pagefile.sys 8192 16384", "C:\\pagefile.sys 8192 16384"),
        ([], None),
        ([""], None),
        (None, None),
    ],
)
def test_pagefile_description(value: object, expected: str | None) -> None:
    assert describe_pagefile(value) == expected


def test_image_digest_is_the_sha256_part_of_the_repo_digest() -> None:
    assert image_digest([f"ollama/ollama@{DIGEST}"]) == DIGEST
    assert image_digest([]) is None
    assert image_digest(["ollama/ollama"]) is None
    assert image_digest(None) is None


def test_the_image_constant_is_the_one_of_the_compose_file(repo_root: Path) -> None:
    compose = (repo_root / "compose.yaml").read_text(encoding="utf-8")

    assert f"image: {OLLAMA_IMAGE}@sha256:" in compose


def ollama_client(routes: dict[str, Any]) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        body = routes.get(request.url.path)
        if body is None:
            return httpx.Response(404)
        return httpx.Response(200, json=body)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_ollama_version_and_model_digest_come_from_the_api() -> None:
    client = ollama_client(
        {
            "/api/version": {"version": "0.40.21"},
            "/api/tags": {
                "models": [
                    {"name": "other:1b", "digest": "0" * 64},
                    {"name": Settings().llm_model, "digest": "f" * 64},
                ]
            },
        }
    )
    source = SystemHardwareSource(Settings(), client=client)

    assert source.ollama_version() == "0.40.21"
    assert source.model_digest(Settings().llm_model) == "f" * 64
    assert source.model_digest("missing:1b") is None


def test_unreachable_or_broken_ollama_gives_none() -> None:
    down = SystemHardwareSource(Settings(), client=ollama_client({}))
    broken = SystemHardwareSource(Settings(), client=ollama_client({"/api/tags": ["not", "a map"]}))

    assert down.ollama_version() is None
    assert down.model_digest("any") is None
    assert broken.model_digest("any") is None


def test_image_digest_is_read_from_the_running_ollama_container() -> None:
    """Review: compose pulls `tag@digest`, so the tag alone may name no local image; the image
    of the running container is what was measured."""
    answers = {
        "docker ps": "c0ffee\n",
        "docker inspect": "sha256:c4cec4c4\n",
        "docker image inspect": json.dumps([f"ollama/ollama@{DIGEST}"]),
    }
    seen: list[list[str]] = []

    def runner(args: Any) -> str | None:
        seen.append(list(args))
        return next(a for p, a in answers.items() if " ".join(args).startswith(p))

    assert SystemHardwareSource(Settings(), runner=runner).ollama_image_digest() == DIGEST
    assert seen == [
        [
            "docker",
            "ps",
            "--filter",
            "label=com.docker.compose.service=ollama",
            "--format",
            "{{.ID}}",
        ],
        ["docker", "inspect", "--format", "{{.Image}}", "c0ffee"],
        ["docker", "image", "inspect", "--format", "{{json .RepoDigests}}", "sha256:c4cec4c4"],
    ]


@pytest.mark.parametrize("listed", ["", "one\ntwo"])
def test_no_or_two_ollama_containers_give_no_image_digest(listed: str) -> None:
    source = SystemHardwareSource(Settings(), runner=lambda _args: listed)

    assert source.ollama_image_digest() is None


@pytest.mark.parametrize("output", [None, "not json"])
def test_image_digest_is_none_when_docker_fails(output: str | None) -> None:
    source = SystemHardwareSource(Settings(), runner=lambda _args: output)

    assert source.ollama_image_digest() is None


def test_the_real_source_reads_this_machine_without_failing() -> None:
    source = SystemHardwareSource(Settings(), client=ollama_client({}))

    assert (source.physical_cores() or 1) >= 1
    assert (source.logical_cores() or 1) >= 1
    assert (source.ram_bytes() or 1) > 0
    assert source.os_description()
    source.cpu_model()
    source.pagefile_setting()
    source.wsl_settings()


def test_docker_version_comes_from_docker_with_an_argument_list() -> None:
    seen: list[list[str]] = []

    def runner(args: Any) -> str | None:
        seen.append(list(args))
        return "29.1.3"

    assert SystemHardwareSource(Settings(), runner=runner).docker_version() == "29.1.3"
    assert seen == [["docker", "version", "--format", "{{.Server.Version}}"]]


def test_the_code_version_is_the_commit_the_src_tree_and_whether_it_was_changed() -> None:
    """The src tree, the lock and `dirty` say what code ran; a docs commit changes `commit`."""
    answers = {
        "HEAD": "c0" * 20,
        "HEAD:src": "5e" * 20,
        "HEAD:uv.lock": "10" * 20,
        "status": " M src/esco_hr_agent/config.py",
    }
    seen: list[list[str]] = []

    def runner(args: Any) -> str | None:
        seen.append(list(args))
        if args[:2] == ["git", "status"]:
            return answers["status"]
        return answers[args[-1]]

    code = SystemHardwareSource(Settings(), runner=runner).code_version()

    assert code == {"commit": "c0" * 20, "src_tree": "5e" * 20, "lock": "10" * 20, "dirty": True}
    assert ["git", "rev-parse", "HEAD"] in seen
    assert ["git", "rev-parse", "HEAD:src"] in seen
    assert ["git", "rev-parse", "HEAD:uv.lock"] in seen
    assert ["git", "status", "--porcelain", "--", "src", "pyproject.toml", "uv.lock"] in seen


def test_a_clean_tree_is_not_dirty_and_no_git_gives_none() -> None:
    clean = SystemHardwareSource(
        Settings(), runner=lambda args: "" if args[1] == "status" else "ab" * 20
    )
    missing = SystemHardwareSource(Settings(), runner=lambda _args: None)

    assert clean.code_version() == {
        "commit": "ab" * 20,
        "src_tree": "ab" * 20,
        "lock": "ab" * 20,
        "dirty": False,
    }
    assert missing.code_version() == {"commit": None, "src_tree": None, "lock": None, "dirty": None}
    assert missing.docker_version() is None


def test_the_cpu_flags_of_this_machine_are_booleans_or_none() -> None:
    flags = SystemHardwareSource(Settings(), client=ollama_client({})).cpu_flags()

    assert flags is None or (
        set(flags) == {"avx", "avx2", "avx512f"} and all(type(v) is bool for v in flags.values())
    )


def test_run_command_returns_the_output() -> None:
    assert run_command([sys.executable, "-c", "print('ok')"]) == "ok"


def test_run_command_failure_missing_program_and_timeout_are_none() -> None:
    assert run_command([sys.executable, "-c", "raise SystemExit(3)"]) is None
    assert run_command(["no-such-program-esco-t29"]) is None
    assert run_command([sys.executable, "-c", "import time; time.sleep(30)"], timeout=0.3) is None


def test_run_command_never_uses_a_shell() -> None:
    code = "import sys; print(sys.argv[1])"

    out = run_command([sys.executable, "-c", code, "a; echo injected & whoami"])

    assert out == "a; echo injected & whoami"


def test_run_command_passes_the_arguments_as_a_list(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def fake_run(args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        captured.update(kwargs, args=args)
        return subprocess.CompletedProcess(args, 0, stdout="x\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    assert run_command(["docker", "stats"]) == "x"
    assert captured["args"] == ["docker", "stats"]
    assert not captured.get("shell")
    assert captured["timeout"] > 0
