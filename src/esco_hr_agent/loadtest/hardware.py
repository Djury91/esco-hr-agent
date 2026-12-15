"""The hardware profile recorded with every measurement run (DESIGN 12.3, ADR-012).

`hardware_profile` asks a `HardwareSource` and the settings; a fact the source cannot read is
`None`. `SystemHardwareSource` reads the real host without changing it: no PowerShell, no writes
to `.wslconfig`, the page file or Docker; every command runs with an argument list (never through
a shell) and has a timeout.
"""

import configparser
import json
import platform
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

import httpx
import psutil

from esco_hr_agent.config import Settings

COMMAND_TIMEOUT_S = 10.0
OLLAMA_IMAGE = "ollama/ollama:0.40.21"
WSL_KEYS = ("memory", "swap", "autoMemoryReclaim")
#: what ran: `commit` is for the report only (`runguard` leaves it out of the comparison); the
#: tree of `src`, the blob of the lock and uncommitted changes there decide whether the code changed
CODE_KEYS = ("commit", "src_tree", "lock", "dirty")
#: the CPU features that decide the speed of the model (`IsProcessorFeaturePresent` numbers)
_WINDOWS_FEATURES = {"avx": 39, "avx2": 40, "avx512f": 41}

CommandRunner = Callable[[Sequence[str]], str | None]


class HardwareSource(Protocol):
    """Where the facts of the machine come from; every method returns `None` when unreadable."""

    def cpu_model(self) -> str | None: ...

    def physical_cores(self) -> int | None: ...

    def logical_cores(self) -> int | None: ...

    def ram_bytes(self) -> int | None: ...

    def os_description(self) -> str | None: ...

    def wsl_settings(self) -> Mapping[str, str | None] | None: ...

    def pagefile_setting(self) -> str | None: ...

    def ollama_version(self) -> str | None: ...

    def ollama_image_digest(self) -> str | None: ...

    def model_digest(self, tag: str) -> str | None: ...

    def cpu_flags(self) -> Mapping[str, bool] | None: ...

    def docker_version(self) -> str | None: ...

    def code_version(self) -> Mapping[str, str | bool | None] | None: ...


def run_command(args: Sequence[str], timeout: float = COMMAND_TIMEOUT_S) -> str | None:
    """Run a read-only command, return its stdout; `None` if it failed, timed out or is missing."""
    try:
        done = subprocess.run(
            list(args),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def hardware_profile(source: HardwareSource, settings: Settings) -> dict[str, Any]:
    """Every fact that can change a measurement, and every setting the run really uses."""
    wsl = source.wsl_settings() or {}
    code = source.code_version() or {}
    flags = source.cpu_flags()
    return {
        "cpu": {
            "model": source.cpu_model(),
            "physical_cores": source.physical_cores(),
            "logical_cores": source.logical_cores(),
            "flags": None if flags is None else dict(flags),
        },
        "docker_version": source.docker_version(),
        "code": {key: code.get(key) for key in CODE_KEYS},
        "ram_bytes": source.ram_bytes(),
        "os": source.os_description(),
        "wsl": {key: wsl.get(key) for key in WSL_KEYS},
        "pagefile": source.pagefile_setting(),
        "ollama": {
            "version": source.ollama_version(),
            "image_digest": source.ollama_image_digest(),
        },
        "model": {
            "tag": settings.llm_model,
            "pinned_digest": settings.llm_digest,
            "digest": source.model_digest(settings.llm_model),
        },
        "hw_profile": settings.hw_profile,
        "settings": settings.model_dump(mode="json"),
    }


def parse_wslconfig(text: str) -> dict[str, str | None]:
    """The settings of `WSL_KEYS` from the text of a `.wslconfig`; a missing key is `None`."""
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        parser.read_string(text)
    except configparser.Error:
        return dict.fromkeys(WSL_KEYS)
    found: dict[str, str | None] = dict.fromkeys(WSL_KEYS)
    for section in parser.sections():
        for key in WSL_KEYS:
            if parser.has_option(section, key):
                found[key] = parser.get(section, key).strip() or None
    return found


def describe_pagefile(value: object) -> str | None:
    """The page file setting (a `PagingFiles` registry value) as one readable line."""
    entries = [value] if isinstance(value, str) else list(value) if isinstance(value, list) else []
    text = "; ".join(str(entry).strip() for entry in entries if str(entry).strip())
    return text or None


def image_digest(repo_digests: object) -> str | None:
    """The `sha256:` digest of the first entry of a `RepoDigests` list."""
    if not isinstance(repo_digests, list):
        return None
    for entry in repo_digests:
        _, separator, digest = str(entry).partition("@")
        if separator and digest.startswith("sha256:"):
            return digest
    return None


class SystemHardwareSource:
    """The real machine; Windows-only facts are `None` on other systems."""

    def __init__(
        self,
        settings: Settings,
        runner: CommandRunner = run_command,
        client: httpx.Client | None = None,
    ) -> None:
        self._ollama_url = settings.ollama_url.rstrip("/")
        self._runner = runner
        self._client = client or httpx.Client(timeout=COMMAND_TIMEOUT_S)

    def cpu_model(self) -> str | None:
        if sys.platform != "win32":
            return _linux_cpu_model()
        name = _registry_value(
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString"
        )
        return name.strip() if isinstance(name, str) and name.strip() else None

    def physical_cores(self) -> int | None:
        return _count(logical=False)

    def logical_cores(self) -> int | None:
        return _count(logical=True)

    def ram_bytes(self) -> int | None:
        return int(psutil.virtual_memory().total)

    def os_description(self) -> str | None:
        return f"{platform.system()} {platform.release()} {platform.version()}".strip() or None

    def wsl_settings(self) -> Mapping[str, str | None] | None:
        path = Path.home() / ".wslconfig"
        try:
            return parse_wslconfig(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            return None

    def pagefile_setting(self) -> str | None:
        if sys.platform != "win32":
            return None
        return describe_pagefile(
            _registry_value(
                r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management",
                "PagingFiles",
            )
        )

    def ollama_version(self) -> str | None:
        body = self._ollama_json("/api/version")
        version = body.get("version") if isinstance(body, dict) else None
        return version if isinstance(version, str) else None

    def ollama_image_digest(self) -> str | None:
        """The digest of the image the running `ollama` service was made from. Compose pulls
        `tag@digest`, so the tag alone may name no local image; the container is what ran."""
        listed = self._runner(
            [
                "docker",
                "ps",
                "--filter",
                "label=com.docker.compose.service=ollama",
                "--format",
                "{{.ID}}",
            ]
        )
        containers = (listed or "").split()
        if len(containers) != 1:
            return None
        image = self._runner(["docker", "inspect", "--format", "{{.Image}}", containers[0]]) or ""
        if not image.strip():
            return None
        out = self._runner(
            ["docker", "image", "inspect", "--format", "{{json .RepoDigests}}", image.strip()]
        )
        if out is None:
            return None
        try:
            return image_digest(json.loads(out))
        except ValueError:
            return None

    def model_digest(self, tag: str) -> str | None:
        body = self._ollama_json("/api/tags")
        models = body.get("models") if isinstance(body, dict) else None
        for model in models if isinstance(models, list) else []:
            if isinstance(model, dict) and model.get("name") == tag:
                digest = model.get("digest")
                return digest if isinstance(digest, str) else None
        return None

    def cpu_flags(self) -> Mapping[str, bool] | None:
        if sys.platform == "win32":
            import ctypes

            present = ctypes.windll.kernel32.IsProcessorFeaturePresent
            return {name: bool(present(number)) for name, number in _WINDOWS_FEATURES.items()}
        try:
            text = Path("/proc/cpuinfo").read_text(encoding="utf-8")
        except OSError:
            return None
        found = next((line for line in text.splitlines() if line.startswith("flags")), None)
        if found is None:
            return None
        words = set(found.partition(":")[2].split())
        return {name: name in words for name in _WINDOWS_FEATURES}

    def docker_version(self) -> str | None:
        return self._runner(["docker", "version", "--format", "{{.Server.Version}}"]) or None

    def code_version(self) -> Mapping[str, str | bool | None] | None:
        status = self._runner(
            ["git", "status", "--porcelain", "--", "src", "pyproject.toml", "uv.lock"]
        )
        return {
            "commit": self._runner(["git", "rev-parse", "HEAD"]) or None,
            "src_tree": self._runner(["git", "rev-parse", "HEAD:src"]) or None,
            "lock": self._runner(["git", "rev-parse", "HEAD:uv.lock"]) or None,
            "dirty": None if status is None else bool(status.strip()),
        }

    def _ollama_json(self, path: str) -> Any:
        try:
            response = self._client.get(f"{self._ollama_url}{path}")
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError):
            return None


def _count(*, logical: bool) -> int | None:
    count = psutil.cpu_count(logical=logical)
    return int(count) if count else None


def _linux_cpu_model() -> str | None:
    try:
        lines = Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        name, _, value = line.partition(":")
        if name.strip() == "model name" and value.strip():
            return value.strip()
    return None


def _registry_value(key_path: str, name: str) -> Any:
    """A value of `HKEY_LOCAL_MACHINE`, read-only; `None` where there is no registry."""
    if sys.platform != "win32":
        return None
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path) as key:
            value, _ = winreg.QueryValueEx(key, name)
    except OSError:
        return None
    return value
