"""What the stack under a load test really runs with (T-46, STATUS Q146).

The two switches of ADR-012 are decided on runs that differ in one setting of the stack, so the
setting must be read from the stack, never from the environment of the load client (the client
and the stack may have been started with different values). Two of them are decided in the API
and reported by `/ready` (`stack`: `extraction_cache`, and `use_mmap`, which the API sends to
Ollama with every call); `LLAMA_ARG_CACHE_RAM` is an environment variable of the Ollama container,
read with `docker inspect`. A value that cannot be read is left out, never filled in with a
default: the matrix then refuses the row (`matrix.stack_problems`).
"""

import json
from collections.abc import Mapping
from typing import Any, Final

from esco_hr_agent.loadtest.hardware import CommandRunner, run_command

CACHE_RAM_VARIABLE: Final = "LLAMA_ARG_CACHE_RAM"
OLLAMA_SERVICE: Final = "ollama"


def parse_cache_ram(text: str | None) -> int | None:
    """`LLAMA_ARG_CACHE_RAM` from `docker inspect --format '{{json .Config.Env}}'`, if it is a
    whole number; `None` for anything else."""
    if not text:
        return None
    try:
        entries = json.loads(text)
    except ValueError:
        return None
    if not isinstance(entries, list):
        return None
    for entry in entries:
        name, _, value = str(entry).partition("=")
        if name == CACHE_RAM_VARIABLE:
            return int(value) if value.isdigit() else None
    return None


def ollama_cache_ram(runner: CommandRunner = run_command) -> int | None:
    """The `LLAMA_ARG_CACHE_RAM` of the one running Ollama container of a compose stack; `None`
    if there is no Docker, no such container, more than one, or no readable value."""
    listed = runner(
        [
            "docker",
            "ps",
            "--filter",
            f"label=com.docker.compose.service={OLLAMA_SERVICE}",
            "--format",
            "{{.Names}}",
        ]
    )
    names = listed.split() if listed else []
    if len(names) != 1:
        return None
    return parse_cache_ram(
        runner(["docker", "inspect", "--format", "{{json .Config.Env}}", names[0]])
    )


def stack_settings(ready: Mapping[str, Any], cache_ram: int | None) -> dict[str, Any]:
    """The settings of the stack as `/ready` and the Ollama container say; a value nobody said
    is left out (`use_mmap` may be `None`: the API does not send it)."""
    found: dict[str, Any] = {}
    stack = ready.get("stack")
    if isinstance(stack, Mapping):
        if stack.get("extraction_cache") in ("on", "off"):
            found["extraction_cache"] = stack["extraction_cache"]
        if "use_mmap" in stack and stack["use_mmap"] in (True, False, None):
            found["use_mmap"] = stack["use_mmap"]
    if cache_ram is not None:
        found["llama_arg_cache_ram"] = cache_ram
    return found
