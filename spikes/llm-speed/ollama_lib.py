"""Shared helpers of spikes L2 and L1 (throwaway): Ollama in Docker, requests, hardware profile.

Nothing here is imported from ``src/``. One real-model run at a time (CLAUDE.md).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx

SPIKE = Path(__file__).resolve().parent
ROOT = SPIKE.parents[1]

IMAGE = "ollama/ollama:0.40.21"
CONTAINER = "esco-ollama-spike"
VOLUME = "esco-ollama-models"  # named volume: model blobs live in the WSL2 ext4 disk, not on 9p
HOST_PORT = 11434
BASE_URL = f"http://127.0.0.1:{HOST_PORT}"
CPUS = "8"
# Prompt cache of the bundled llama-server: 0 disables it (STATUS Q72). With the default
# (8192 MiB host RAM) it grew to 5.2 GiB after 16 prompts in M1 and starved the 16 GB host.
CACHE_RAM_MIB = "0"

SEED = 42
NUM_CTX = 4096
NUM_THREAD = 4

DOCKER_BIN = r"C:\Program Files\Docker\Docker\resources\bin"
if DOCKER_BIN not in os.environ.get("PATH", ""):
    os.environ["PATH"] = DOCKER_BIN + os.pathsep + os.environ.get("PATH", "")


def now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


def safe_name(tag: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", tag)


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8", newline="\n")
    tmp.replace(path)


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- docker


def docker(*args: str, check: bool = True) -> str:
    proc = subprocess.run(
        ["docker", *args], capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if check and proc.returncode != 0:
        raise RuntimeError(f"docker {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


def container_env() -> dict[str, str] | None:
    out = docker("inspect", CONTAINER, "--format", "{{json .Config.Env}}", check=False)
    if not out:
        return None
    env = dict(item.split("=", 1) for item in json.loads(out))
    running = docker("inspect", CONTAINER, "--format", "{{.State.Running}}", check=False)
    return env if running == "true" else None


def drop_page_cache() -> None:
    """Drop the WSL2 VM page cache so the next model load reads from disk (cold load)."""
    docker(
        "run", "--rm", "--privileged", "--entrypoint", "sh", IMAGE, "-c",
        "sync; echo 3 > /proc/sys/vm/drop_caches",
    )  # fmt: skip


def ensure_container(parallel: int, restart: bool = False) -> None:
    env = container_env()
    if (
        env is not None
        and env.get("OLLAMA_NUM_PARALLEL") == str(parallel)
        and env.get("LLAMA_ARG_CACHE_RAM") == CACHE_RAM_MIB
        and not restart
    ):
        wait_ready()
        return
    docker("rm", "-f", CONTAINER, check=False)
    docker(
        "run", "-d", "--name", CONTAINER,
        "--cpus", CPUS,
        "-p", f"127.0.0.1:{HOST_PORT}:11434",
        "-v", f"{VOLUME}:/root/.ollama",
        "-e", f"OLLAMA_NUM_PARALLEL={parallel}",
        "-e", "OLLAMA_MAX_LOADED_MODELS=1",
        "-e", "OLLAMA_KEEP_ALIVE=-1",
        "-e", f"LLAMA_ARG_CACHE_RAM={CACHE_RAM_MIB}",
        IMAGE,
    )  # fmt: skip
    wait_ready()


def wait_ready(timeout_s: float = 60) -> None:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_s:
        try:
            httpx.get(f"{BASE_URL}/api/version", timeout=2).raise_for_status()
            return
        except httpx.HTTPError:
            time.sleep(1)
    raise RuntimeError("Ollama did not become ready")


def container_mem() -> dict[str, Any]:
    out = docker("stats", "--no-stream", "--format", "{{json .}}", CONTAINER)
    s = json.loads(out)
    return {
        "mem_usage": s.get("MemUsage"),
        "mem_perc": s.get("MemPerc"),
        "cpu_perc": s.get("CPUPerc"),
    }


def container_limits() -> dict[str, Any]:
    hc = json.loads(docker("inspect", CONTAINER, "--format", "{{json .HostConfig}}"))
    env = json.loads(docker("inspect", CONTAINER, "--format", "{{json .Config.Env}}"))
    return {
        "nano_cpus": hc.get("NanoCpus"),
        "memory_limit_bytes": hc.get("Memory"),
        "port_bindings": hc.get("PortBindings"),
        "mounts": json.loads(docker("inspect", CONTAINER, "--format", "{{json .Mounts}}")),
        "env": [e for e in env if e.startswith(("OLLAMA_", "LLAMA_ARG_"))],
    }


def backend_log_lines() -> list[str]:
    proc = subprocess.run(
        ["docker", "logs", CONTAINER], capture_output=True, text=True, encoding="utf-8",
        errors="replace",
    )  # fmt: skip
    text = proc.stdout + proc.stderr
    keys = (
        "load_backend",
        "CPU :",
        "system info",
        "inference compute",
        "starting runner",
        "prompt cache",
    )
    return [ln.strip()[:400] for ln in text.splitlines() if any(k in ln for k in keys)][-12:]


# --------------------------------------------------------------------------- ollama api


def api(method: str, path: str, payload: dict[str, Any] | None = None, timeout: float = 900) -> Any:
    r = httpx.request(method, f"{BASE_URL}{path}", json=payload, timeout=timeout)
    r.raise_for_status()
    return r.json()


def installed_models() -> dict[str, dict[str, Any]]:
    return {m["name"]: m for m in api("GET", "/api/tags")["models"]}


def pull(tag: str) -> dict[str, Any]:
    t0 = time.monotonic()
    last = -10.0
    with httpx.stream(
        "POST", f"{BASE_URL}/api/pull", json={"model": tag, "stream": True}, timeout=None
    ) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line:
                continue
            ev = json.loads(line)
            if "error" in ev:
                raise RuntimeError(f"pull {tag}: {ev['error']}")
            total, done = ev.get("total"), ev.get("completed")
            if total and done:
                pct = 100 * done / total
                if pct - last >= 10:
                    print(f"  pull {tag}: {ev.get('status', '')[:30]} {pct:.0f}%", flush=True)
                    last = pct
    return {"pull_seconds": round(time.monotonic() - t0, 1)}


def model_record(tag: str) -> dict[str, Any]:
    m = installed_models()[tag]
    show = api("POST", "/api/show", {"model": tag})
    info = show.get("model_info", {})
    arch = info.get("general.architecture", "")
    return {
        "tag": tag,
        "digest": m["digest"],
        "size_bytes": m["size"],
        "details": m.get("details"),
        "capabilities": show.get("capabilities", []),
        "architecture": arch,
        "parameter_count": info.get("general.parameter_count"),
        "context_length": info.get(f"{arch}.context_length"),
        "block_count": info.get(f"{arch}.block_count"),
    }


def delete(tag: str) -> None:
    httpx.request("DELETE", f"{BASE_URL}/api/delete", json={"model": tag}, timeout=120)


def options(num_predict: int, num_thread: int = NUM_THREAD) -> dict[str, Any]:
    return {
        "temperature": 0,
        "seed": SEED,
        "num_ctx": NUM_CTX,
        "num_thread": num_thread,
        "num_predict": num_predict,
    }


TIMING_KEYS = (
    "total_duration",
    "load_duration",
    "prompt_eval_count",
    "prompt_eval_duration",
    "eval_count",
    "eval_duration",
    "done_reason",
)


def counters(resp: dict[str, Any]) -> dict[str, Any]:
    out = {k: resp.get(k) for k in TIMING_KEYS}
    pc, pd = out["prompt_eval_count"], out["prompt_eval_duration"]
    ec, ed = out["eval_count"], out["eval_duration"]
    out["prefill_tps"] = round(pc / (pd / 1e9), 2) if pc and pd else None
    out["decode_tps"] = round(ec / (ed / 1e9), 2) if ec and ed and ec > 1 else None
    out["load_s"] = round((out["load_duration"] or 0) / 1e9, 3)
    return out


def think_flag(record: dict[str, Any]) -> dict[str, Any]:
    """Thinking off for thinking-capable models; omit the field for the others."""
    return {"think": False} if "thinking" in record.get("capabilities", []) else {}


def generate(
    tag: str, prompt: str, num_predict: int, record: dict[str, Any], num_thread: int = NUM_THREAD
) -> dict[str, Any]:
    payload = {
        "model": tag,
        "prompt": prompt,
        "stream": False,
        "keep_alive": -1,
        "options": options(num_predict, num_thread),
        **think_flag(record),
    }
    t0 = time.monotonic()
    t_start = time.time()
    resp = api("POST", "/api/generate", payload)
    out = counters(resp)
    out["wall_s"] = round(time.monotonic() - t0, 3)
    out["t_start"] = t_start
    out["response_chars"] = len(resp.get("response", ""))
    out["thinking_chars"] = len(resp.get("thinking", "") or "")
    return out


def chat(
    tag: str,
    messages: list[dict[str, str]],
    num_predict: int,
    record: dict[str, Any],
    fmt: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": tag,
        "messages": messages,
        "stream": False,
        "keep_alive": -1,
        "options": options(num_predict),
        **think_flag(record),
    }
    if fmt is not None:
        payload["format"] = fmt
    t0 = time.monotonic()
    resp = api("POST", "/api/chat", payload)
    out = counters(resp)
    out["wall_s"] = round(time.monotonic() - t0, 3)
    msg = resp.get("message", {})
    out["content"] = msg.get("content", "")
    out["thinking"] = msg.get("thinking") or ""
    return out


# --------------------------------------------------------------------------- hardware profile


def _powershell(cmd: str) -> str:
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )  # fmt: skip
    return proc.stdout.strip()


def hardware_profile() -> dict[str, Any]:
    cpu = _powershell(
        "Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,"
        "NumberOfLogicalProcessors,MaxClockSpeed | ConvertTo-Json"
    )
    ram = _powershell("(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory")
    osv = _powershell('$o = Get-CimInstance Win32_OperatingSystem; "$($o.Caption) $($o.Version)"')
    flags_line = docker("exec", CONTAINER, "sh", "-c", "grep -m1 '^flags' /proc/cpuinfo")
    flags = set(flags_line.split(":", 1)[-1].split())
    info = json.loads(docker("info", "--format", "{{json .}}"))
    image = json.loads(docker("image", "inspect", IMAGE, "--format", "{{json .RepoDigests}}"))
    return {
        "recorded_at": now(),
        "cpu": json.loads(cpu) if cpu else None,
        "ram_bytes": int(ram) if ram.isdigit() else ram,
        "os": osv,
        "avx": {f: f in flags for f in ("avx2", "avx512f", "avx512_vnni", "avx512bw", "fma")},
        "docker_server_version": info.get("ServerVersion"),
        "docker_vm_cpus": info.get("NCPU"),
        "docker_vm_mem_bytes": info.get("MemTotal"),
        "docker_kernel": info.get("KernelVersion"),
        "ollama_image": IMAGE,
        "ollama_image_digests": image,
        "ollama_version": api("GET", "/api/version").get("version"),
        "container_limits": container_limits(),
        "backend_log": backend_log_lines(),
        "num_ctx": NUM_CTX,
        "seed": SEED,
    }
