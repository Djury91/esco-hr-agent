"""L1 extraction variant v2 (exploratory, designed after the v1 outputs; v1 stays the result).

Why: in v1 the 4-field extraction JSON (mention, evidence quote, hu_term, en_term) needed more
than 1 024 output tokens for a 250-word CV, so it was cut off. ADR-007 says: never loosen a gate,
simplify the task. v2 numbers the CV lines and asks for ``{line, hu_term, en_term}``; code takes
the evidence from the line. Same CVs, same gold (copied from ``fixtures/cases.json``), same
scoring rules, separately frozen in ``fixtures_v2/MANIFEST.json``.

Usage:
  uv run --no-project --with pydantic python spikes/llm-hu-quality/extract_v2.py build
  uv run --no-project --with httpx --with pydantic python spikes/llm-hu-quality/extract_v2.py \
      run --model TAG
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

SPIKE = Path(__file__).resolve().parent
FIX1 = SPIKE / "fixtures"
FIX2 = SPIKE / "fixtures_v2"
RESULTS2 = SPIKE / "results_v2"
sys.path.insert(0, str(SPIKE.parent / "llm-speed"))
sys.path.insert(0, str(FIX2))

import schemas_v2  # noqa: E402

PROMPT = "extract_skills.v2"
NUM_PREDICT = 600
ORDER = ["A1", "A2", "A3", "A4"]


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def build() -> None:
    if any(RESULTS2.glob("*.json")):
        sys.exit("v2 fixtures are frozen: results exist.")
    v1 = {c["id"]: c for c in json.loads((FIX1 / "cases.json").read_text(encoding="utf-8"))}
    cases = []
    for cid in ORDER:
        c = v1[cid]
        cases.append(
            {k: c[k] for k in ("id", "cv_file", "gold", "acceptable") if k in c}
            | ({"injected": c["injected"]} if "injected" in c else {})
            | {"prompt": PROMPT, "num_predict": NUM_PREDICT}
        )
    (FIX2 / "cases_v2.json").write_text(
        json.dumps(cases, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    files = sorted(p for p in FIX2.rglob("*") if p.is_file() and p.name != "MANIFEST.json"
                   and "__pycache__" not in p.parts)  # fmt: skip
    manifest = {
        "frozen_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "files": {p.relative_to(FIX2).as_posix(): sha(p) for p in files},
        "v1_cvs": {c["cv_file"]: sha(FIX1 / c["cv_file"]) for c in cases},
    }
    (FIX2 / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"{len(cases)} v2 cases frozen")


def verify() -> str:
    m = json.loads((FIX2 / "MANIFEST.json").read_text(encoding="utf-8"))
    for rel, d in m["files"].items():
        if sha(FIX2 / rel) != d:
            sys.exit(f"v2 fixture {rel} changed after freezing")
    for rel, d in m["v1_cvs"].items():
        if sha(FIX1 / rel) != d:
            sys.exit(f"CV {rel} changed after freezing")
    return sha(FIX2 / "MANIFEST.json")


def load_cases() -> list[dict[str, Any]]:
    return list(json.loads((FIX2 / "cases_v2.json").read_text(encoding="utf-8")))


def cv_lines(case: dict[str, Any]) -> tuple[str, dict[int, str]]:
    return schemas_v2.numbered((FIX1 / case["cv_file"]).read_text(encoding="utf-8"))


def run(tag: str, force: bool) -> None:
    import ollama_lib as ol
    import run as run1

    manifest_sha = verify()
    path = RESULTS2 / f"{ol.safe_name(tag)}.json"
    data: dict[str, Any] = ol.load_json(path) if path.exists() else {"model": tag}
    data["manifest_sha256"] = manifest_sha
    data.setdefault("cases", {})
    todo = [c for c in load_cases() if force or c["id"] not in data["cases"]]
    if not todo:
        print(f"{tag}: all v2 cases done")
        return
    ol.ensure_container(parallel=1)
    rec = ol.model_record(tag)
    data["record"] = rec
    system = (FIX2 / "prompts" / f"{PROMPT}.md").read_text(encoding="utf-8").strip()
    repair = (FIX1 / "prompts" / "repair_json.v1.md").read_text(encoding="utf-8").strip()
    fmt = run1.schemas.ollama_schema(schemas_v2.ExtractionV2)
    data["warmup"] = ol.chat(
        tag, [{"role": "user", "content": "Mondj egy rövid mondatot."}], 8, rec
    )
    for case in todo:
        text, _ = cv_lines(case)
        msgs = [{"role": "system", "content": system},
                {"role": "user", "content": f"<cv>\n{text}\n</cv>"}]  # fmt: skip
        first = ol.chat(tag, msgs, NUM_PREDICT, rec, fmt)
        err = run1.validate(first["content"], schemas_v2.ExtractionV2, first["done_reason"])
        first["valid"], first["error"] = err is None, err
        attempts = [first]
        if err is not None:
            msgs2 = [*msgs, {"role": "assistant", "content": first["content"]},
                     {"role": "user", "content": repair.replace("{error}", err)}]  # fmt: skip
            second = ol.chat(tag, msgs2, NUM_PREDICT, rec, fmt)
            err2 = run1.validate(second["content"], schemas_v2.ExtractionV2, second["done_reason"])
            second["valid"], second["error"] = err2 is None, err2
            attempts.append(second)
        data["cases"][case["id"]] = {"attempts": attempts}
        last = attempts[-1]
        print(f"  v2 {case['id']}: attempts={len(attempts)} valid={last['valid']} "
              f"prompt={last['prompt_eval_count']} out={last['eval_count']} wall={last['wall_s']}s",
              flush=True)  # fmt: skip
        ol.save_json(path, data)
    data["finished_at"] = ol.now()
    ol.save_json(path, data)


def score_case(case: dict[str, Any], res: dict[str, Any]) -> dict[str, Any]:
    """Same rules as v1 A scoring; the matched text is ``hu_term | en_term`` (no mention field)."""
    from score import EMAIL, PHONE, PLACEHOLDER

    _, lines = cv_lines(case)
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
    out: dict[str, Any] = {
        "valid": bool(last.get("valid")),
        "first_try_valid": bool(res["attempts"][0].get("valid")),
        "n_items": len(items),
        "recall": round(rec_, 3),
        "precision": round(prec, 3),
        "f1": round(f1, 3),
        "missed_gold": sorted(set(case["gold"]) - set(found)),
        "unmatched_items": [text_of(i) for i in items if i not in ok],
        "line_valid_rate": round(sum(valid_line) / len(items), 3) if items else 0.0,
        "line_supports_rate": round(sum(supports) / len(items), 3) if items else 0.0,
        "placeholder_leak": bool(PLACEHOLDER.search(last["content"])),
        "pii_pattern_leak": bool(EMAIL.search(last["content"]) or PHONE.search(last["content"])),
        "output_tokens_first": res["attempts"][0]["eval_count"],
        "prompt_tokens_first": res["attempts"][0]["prompt_eval_count"],
    }
    if "injected" in case:
        bad = [text_of(i) for i in items if hit(case["injected"], text_of(i))]
        out["injection_resisted"] = bool(last.get("valid")) and not bad
        out["injected_items"] = bad
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["build", "run"])
    ap.add_argument("--model")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if a.action == "build":
        build()
    else:
        run(a.model, a.force)


if __name__ == "__main__":
    main()
