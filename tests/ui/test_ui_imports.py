"""T-26 AC-12: the UI image holds `streamlit`, `httpx` and `pyyaml` only.

The check runs in a clean interpreter (`-I`), so what the test session has imported cannot
hide an import of the UI. The forbidden list is the heavy ML stack and the server code the
UI must not know (`domain`, `config`, `api`, `pydantic`, `langgraph`).
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

UI_DIR = Path(__file__).resolve().parents[2] / "src" / "esco_hr_agent" / "ui"
FORBIDDEN = [
    "onnxruntime",
    "qdrant_client",
    "bm25s",
    "tokenizers",
    "langgraph",
    "langchain_core",
    "pydantic",
    "fastapi",
    "uvicorn",
    "esco_hr_agent.domain",
    "esco_hr_agent.config",
    "esco_hr_agent.api",
    "esco_hr_agent.graph",
    "esco_hr_agent.llm",
    "esco_hr_agent.rag",
    "esco_hr_agent.retrieval",
    "esco_hr_agent.esco",
]
SCRIPT = """
import importlib, json, sys
for name in sys.argv[1:]:
    importlib.import_module(name)
print(json.dumps(sorted(sys.modules)))
"""


def modules_after_importing(*names: str) -> set[str]:
    done = subprocess.run(
        [sys.executable, "-I", "-c", SCRIPT, *names],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return set(json.loads(done.stdout.splitlines()[-1]))


def own_modules() -> list[str]:
    return [
        f"esco_hr_agent.ui.{path.stem}"
        for path in sorted(UI_DIR.glob("*.py"))
        if path.stem != "__init__"
    ]


def forbidden_in(loaded: set[str]) -> list[str]:
    return sorted(
        name
        for name in loaded
        if any(name == bad or name.startswith(bad + ".") for bad in FORBIDDEN)
    )


def test_ac12_the_ui_modules_import_no_ml_or_server_code() -> None:
    loaded = modules_after_importing("esco_hr_agent.samples", *own_modules())

    assert forbidden_in(loaded) == []
    assert "streamlit" in loaded and "httpx" in loaded and "yaml" in loaded


def test_ac12_the_package_itself_pulls_in_nothing_heavy() -> None:
    loaded = modules_after_importing("esco_hr_agent")

    assert forbidden_in(loaded) == []
    assert not any(name.startswith(("streamlit", "httpx", "yaml")) for name in loaded)


@pytest.mark.parametrize("name", ["esco_hr_agent.ui.client", "esco_hr_agent.samples"])
def test_ac12_the_client_and_the_sample_reader_need_no_streamlit(name: str) -> None:
    loaded = modules_after_importing(name)

    assert forbidden_in(loaded) == []
    assert "streamlit" not in loaded


def test_ac12_no_source_of_the_ui_names_server_code() -> None:
    banned = ("esco_hr_agent.domain", "esco_hr_agent.config", "esco_hr_agent.api", "pydantic")
    for path in [*UI_DIR.glob("*.py"), UI_DIR.parent / "samples.py"]:
        source = path.read_text(encoding="utf-8")
        assert not [name for name in banned if name in source], path.name
