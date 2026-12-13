"""Spike L1: run the 14 frozen Hungarian cases against one Ollama model and store raw outputs.

Protocol: spikes/README.md, section L1. Scoring is separate (``score.py``) so it can be
recomputed from the raw outputs. Results are saved after every case; finished cases are skipped
unless ``--force``. The fixtures must match ``fixtures/MANIFEST.json`` byte for byte.

Usage (one real-model run at a time):
  uv run --no-project --with httpx --with pydantic python spikes/llm-hu-quality/run.py --model TAG
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

SPIKE = Path(__file__).resolve().parent
FIX = SPIKE / "fixtures"
RESULTS = SPIKE / "results"
sys.path.insert(0, str(SPIKE.parent / "llm-speed"))
sys.path.insert(0, str(FIX))

import ollama_lib as ol  # noqa: E402
import schemas  # noqa: E402

# Consecutive cases never share a prompt, so the KV prefix cache of the single Ollama slot cannot
# shorten a case's prefill: prompt_eval_count is then the full prompt (needed for DESIGN §8/§12).
ORDER = ["B1", "A1", "B2", "C1", "B3", "D1", "B4", "A2", "B5", "D3", "A3", "C2", "D2", "A4"]


def verify_manifest() -> str:
    manifest_path = FIX / "MANIFEST.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for rel, digest in manifest["files"].items():
        actual = hashlib.sha256((FIX / rel).read_bytes()).hexdigest()
        if actual != digest:
            sys.exit(f"Fixture {rel} changed after freezing ({actual[:12]} != {digest[:12]})")
    return hashlib.sha256(manifest_path.read_bytes()).hexdigest()


def load_cases() -> dict[str, dict[str, Any]]:
    cases = json.loads((FIX / "cases.json").read_text(encoding="utf-8"))
    return {c["id"]: c for c in cases}


def prompt_text(name: str) -> str:
    return (FIX / "prompts" / f"{name}.md").read_text(encoding="utf-8").strip()


def user_text(case: dict[str, Any]) -> str:
    if "cv_file" in case:
        cv = (FIX / case["cv_file"]).read_text(encoding="utf-8").strip()
        return str(case["user_template"]).replace("{cv}", cv)
    return str(case["user"])


def validate(content: str, model: type[BaseModel], done_reason: str | None) -> str | None:
    """None when valid, else a short error message (this text goes into the repair prompt)."""
    try:
        obj = json.loads(content)
    except json.JSONDecodeError as e:
        cut = " The answer was cut off at the token limit; answer shorter." if (
            done_reason == "length") else ""  # fmt: skip
        return f"the answer is not valid JSON ({e.msg} at position {e.pos}).{cut}"
    try:
        model.model_validate(obj)
    except ValidationError as e:
        parts = [f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors()[:5]]
        return "the JSON does not match the required shape: " + "; ".join(parts)
    return None


def run_case(tag: str, rec: dict[str, Any], case: dict[str, Any]) -> dict[str, Any]:
    system = prompt_text(case["prompt"])
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user_text(case)}]
    model = schemas.model_for(case["prompt"], case.get("skill_uris"))
    fmt = schemas.ollama_schema(model) if model else None
    first = ol.chat(tag, messages, case["num_predict"], rec, fmt)
    attempts = [first]
    if model is None:
        first["valid"] = None
        return {"attempts": attempts, "structured": False}
    err = validate(first["content"], model, first["done_reason"])
    first["valid"], first["error"] = err is None, err
    if err is not None:
        repair = prompt_text("repair_json.v1").replace("{error}", err)
        msgs = [
            *messages,
            {"role": "assistant", "content": first["content"]},
            {"role": "user", "content": repair},
        ]
        second = ol.chat(tag, msgs, case["num_predict"], rec, fmt)
        err2 = validate(second["content"], model, second["done_reason"])
        second["valid"], second["error"] = err2 is None, err2
        attempts.append(second)
    return {"attempts": attempts, "structured": True}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--cases", nargs="*", help="subset of case ids (default: all)")
    a = ap.parse_args()
    manifest_sha = verify_manifest()
    cases = load_cases()
    assert sorted(ORDER) == sorted(cases), "ORDER must list every case once"
    path = RESULTS / f"{ol.safe_name(a.model)}.json"
    data: dict[str, Any] = ol.load_json(path) if path.exists() else {"model": a.model}
    if data.get("manifest_sha256", manifest_sha) != manifest_sha:
        sys.exit("Existing results were produced with other fixtures; use a new results file.")
    data["manifest_sha256"] = manifest_sha
    data.setdefault("cases", {})
    data["order"] = ORDER
    todo = [c for c in ORDER if (a.cases is None or c in a.cases)]
    todo = [c for c in todo if a.force or c not in data["cases"]]
    if not todo:
        print(f"{a.model}: all L1 cases done")
        return

    ol.ensure_container(parallel=1)
    if a.model not in ol.installed_models():
        sys.exit(f"{a.model} is not pulled; run spikes/llm-speed/speed.py --part pull first")
    rec = ol.model_record(a.model)
    data["record"] = rec
    data.setdefault("started_at", ol.now())
    data["options"] = ol.options(0) | {"num_predict": "per case", "think": ol.think_flag(rec)}
    # Warm-up with a different prompt (loads the model; discarded).
    data["warmup"] = ol.chat(
        a.model, [{"role": "user", "content": "Mondj egy rövid mondatot."}], 16, rec
    )
    ol.save_json(path, data)
    for cid in todo:
        res = run_case(a.model, rec, cases[cid])
        data["cases"][cid] = res
        last = res["attempts"][-1]
        print(
            f"  {cid}: attempts={len(res['attempts'])} valid={last.get('valid')} "
            f"prompt={last['prompt_eval_count']} out={last['eval_count']} wall={last['wall_s']}s",
            flush=True,
        )
        ol.save_json(path, data)
    if all(c in data["cases"] for c in ORDER):
        data["finished_at"] = ol.now()
        ol.save_json(path, data)


if __name__ == "__main__":
    main()
