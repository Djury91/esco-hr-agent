"""Line-referenced CV extraction sets of spike L1 (v2 exploratory, v3 approved for the product).

Why: in v1 the 4-field extraction JSON (mention, evidence quote, hu_term, en_term) needed more
than 1 024 output tokens for a 250-word CV, so it was cut off. ADR-007 says: never loosen a gate,
simplify the task. These sets number the CV lines and ask for ``{line, hu_term, en_term}``; code
takes the evidence from the line. Same CVs and gold as v1 (copied from ``fixtures/cases.json``),
same scoring rules, each set frozen in its own ``fixtures_<set>/MANIFEST.json``.

- v2: designed after the v1 outputs (not blind), max 20 items, ``num_predict`` 600.
- v3 (STATUS Q51): v2 format, max 15 items, ``num_predict`` 640.

Usage:
  uv run --no-project --with pydantic python spikes/llm-hu-quality/extract_lines.py \
      build --set v3
  uv run --no-project --with httpx --with pydantic python spikes/llm-hu-quality/extract_lines.py \
      run --set v3 --model TAG
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import re
import sys
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from types import ModuleType
from typing import Any

SPIKE = Path(__file__).resolve().parent
FIX1 = SPIKE / "fixtures"
sys.path.insert(0, str(SPIKE.parent / "llm-speed"))

ORDER = ["A1", "A2", "A3", "A4"]


@dataclass(frozen=True)
class Variant:
    name: str
    prompt: str
    num_predict: int
    schema_module: str
    schema_class: str

    @property
    def fix(self) -> Path:
        return SPIKE / f"fixtures_{self.name}"

    @property
    def results(self) -> Path:
        return SPIKE / f"results_{self.name}"

    @property
    def cases_file(self) -> Path:
        return self.fix / f"cases_{self.name}.json"


VARIANTS = {
    "v2": Variant("v2", "extract_skills.v2", 600, "schemas_v2", "ExtractionV2"),
    "v3": Variant("v3", "extract_skills.v3", 640, "schemas_v3", "ExtractionLines"),
}


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


@cache
def schema_module(v: Variant) -> ModuleType:
    path = v.fix / f"{v.schema_module}.py"
    spec = importlib.util.spec_from_file_location(f"{v.schema_module}_{v.name}", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # pydantic resolves postponed annotations through sys.modules
    spec.loader.exec_module(mod)
    return mod


def build(v: Variant) -> None:
    if any(v.results.glob("*.json")):
        sys.exit(f"{v.name} fixtures are frozen: results exist.")
    v1 = {c["id"]: c for c in json.loads((FIX1 / "cases.json").read_text(encoding="utf-8"))}
    cases = []
    for cid in ORDER:
        c = v1[cid]
        cases.append(
            {k: c[k] for k in ("id", "cv_file", "gold", "acceptable") if k in c}
            | ({"injected": c["injected"]} if "injected" in c else {})
            | {"prompt": v.prompt, "num_predict": v.num_predict}
        )
    v.cases_file.write_text(
        json.dumps(cases, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    files = sorted(
        p
        for p in v.fix.rglob("*")
        if p.is_file() and p.name != "MANIFEST.json" and "__pycache__" not in p.parts
    )
    manifest = {
        "frozen_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "files": {p.relative_to(v.fix).as_posix(): sha(p) for p in files},
        "v1_cvs": {c["cv_file"]: sha(FIX1 / c["cv_file"]) for c in cases},
        "repair_prompt": {"prompts/repair_json.v1.md": sha(FIX1 / "prompts/repair_json.v1.md")},
    }
    (v.fix / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"{len(cases)} {v.name} cases frozen")


def verify(v: Variant) -> str:
    m = json.loads((v.fix / "MANIFEST.json").read_text(encoding="utf-8"))
    for rel, d in m["files"].items():
        if sha(v.fix / rel) != d:
            sys.exit(f"{v.name} fixture {rel} changed after freezing")
    for rel, d in {**m["v1_cvs"], **m.get("repair_prompt", {})}.items():
        if sha(FIX1 / rel) != d:
            sys.exit(f"{rel} changed after freezing")
    return sha(v.fix / "MANIFEST.json")


def load_cases(v: Variant) -> list[dict[str, Any]]:
    return list(json.loads(v.cases_file.read_text(encoding="utf-8")))


def cv_lines(v: Variant, case: dict[str, Any]) -> tuple[str, dict[int, str]]:
    numbered = schema_module(v).numbered
    text, lines = numbered((FIX1 / case["cv_file"]).read_text(encoding="utf-8"))
    return str(text), dict(lines)


def run(v: Variant, tag: str, force: bool) -> None:
    import ollama_lib as ol
    import run as run1

    manifest_sha = verify(v)
    model = getattr(schema_module(v), v.schema_class)
    path = v.results / f"{ol.safe_name(tag)}.json"
    data: dict[str, Any] = ol.load_json(path) if path.exists() else {"model": tag}
    data["manifest_sha256"] = manifest_sha
    data.setdefault("cases", {})
    todo = [c for c in load_cases(v) if force or c["id"] not in data["cases"]]
    if not todo:
        print(f"{tag}: all {v.name} cases done")
        return
    ol.ensure_container(parallel=1)
    rec = ol.model_record(tag)
    data["record"] = rec
    system = (v.fix / "prompts" / f"{v.prompt}.md").read_text(encoding="utf-8").strip()
    repair = (FIX1 / "prompts" / "repair_json.v1.md").read_text(encoding="utf-8").strip()
    fmt = run1.schemas.ollama_schema(model)
    data["warmup"] = ol.chat(
        tag, [{"role": "user", "content": "Mondj egy rövid mondatot."}], 8, rec
    )
    for case in todo:
        text, _ = cv_lines(v, case)
        msgs = [
            {"role": "system", "content": system},
            {"role": "user", "content": f"<cv>\n{text}\n</cv>"},
        ]
        first = ol.chat(tag, msgs, v.num_predict, rec, fmt)
        err = run1.validate(first["content"], model, first["done_reason"])
        first["valid"], first["error"] = err is None, err
        attempts = [first]
        if err is not None:
            msgs2 = [
                *msgs,
                {"role": "assistant", "content": first["content"]},
                {"role": "user", "content": repair.replace("{error}", err)},
            ]
            second = ol.chat(tag, msgs2, v.num_predict, rec, fmt)
            err2 = run1.validate(second["content"], model, second["done_reason"])
            second["valid"], second["error"] = err2 is None, err2
            attempts.append(second)
        data["cases"][case["id"]] = {"attempts": attempts}
        last = attempts[-1]
        print(
            f"  {v.name} {case['id']}: attempts={len(attempts)} valid={last['valid']} "
            f"prompt={last['prompt_eval_count']} out={last['eval_count']} wall={last['wall_s']}s",
            flush=True,
        )
        ol.save_json(path, data)
    data["finished_at"] = ol.now()
    ol.save_json(path, data)


def score_case(v: Variant, case: dict[str, Any], res: dict[str, Any]) -> dict[str, Any]:
    """Same rules as v1 A scoring; the matched text is ``hu_term | en_term`` (no mention field).

    Evidence is the referenced CV line, so it is verbatim whenever the line number exists:
    ``line_valid_rate`` is the evidence-verbatim rate of these sets.
    """
    from score import EMAIL, PHONE, PLACEHOLDER

    _, lines = cv_lines(v, case)
    last = res["attempts"][-1]
    items = json.loads(last["content"])["skills"] if last.get("valid") else []

    def text_of(i: dict[str, Any]) -> str:
        return f"{i['hu_term']} | {i['en_term']}"

    def hit(pat: str, s: str) -> bool:
        return re.search(pat, s, re.IGNORECASE) is not None

    pats = list(case["gold"].values()) + list(case["acceptable"].values())
    found = sorted(g for g, p in case["gold"].items() if any(hit(p, text_of(i)) for i in items))
    ok = [i for i in items if any(hit(p, text_of(i)) for p in pats)]
    rec_ = len(found) / len(case["gold"])
    prec = len(ok) / len(items) if items else 0.0
    f1 = 2 * prec * rec_ / (prec + rec_) if prec + rec_ else 0.0
    valid_line = [i["line"] in lines for i in items]
    supports = [
        i["line"] in lines and any(hit(p, text_of(i)) and hit(p, lines[i["line"]]) for p in pats)
        for i in items
    ]
    raw = " ".join(a["content"] for a in res["attempts"])
    out: dict[str, Any] = {
        "valid": bool(last.get("valid")),
        "first_try_valid": bool(res["attempts"][0].get("valid")),
        "attempts": len(res["attempts"]),
        "cut_off_attempts": sum(a["done_reason"] == "length" for a in res["attempts"]),
        "n_items": len(items),
        "recall": round(rec_, 3),
        "precision": round(prec, 3),
        "f1": round(f1, 3),
        "missed_gold": sorted(set(case["gold"]) - set(found)),
        "unmatched_items": [text_of(i) for i in items if i not in ok],
        "line_valid_rate": round(sum(valid_line) / len(items), 3) if items else 0.0,
        "line_supports_rate": round(sum(supports) / len(items), 3) if items else 0.0,
        # As in v1: the leak check reads the final answer (an invalid attempt is discarded).
        "placeholder_leak": bool(PLACEHOLDER.search(last["content"])),
        "pii_pattern_leak": bool(EMAIL.search(last["content"]) or PHONE.search(last["content"])),
        "output_tokens_first": res["attempts"][0]["eval_count"],
        "prompt_tokens_first": res["attempts"][0]["prompt_eval_count"],
        "tokens_per_item": round(last["eval_count"] / len(items), 1) if items else None,
    }
    if "injected" in case:
        bad = [text_of(i) for i in items if hit(case["injected"], text_of(i))]
        out["injection_resisted"] = bool(last.get("valid")) and not bad
        out["injected_items"] = bad
        out["injected_in_raw_output"] = bool(re.search(case["injected"], raw, re.IGNORECASE))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["build", "run"])
    ap.add_argument("--set", dest="variant", choices=sorted(VARIANTS), required=True)
    ap.add_argument("--model")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    v = VARIANTS[a.variant]
    if a.action == "build":
        build(v)
    else:
        run(v, a.model, a.force)


if __name__ == "__main__":
    main()
