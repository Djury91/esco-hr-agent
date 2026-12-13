"""Method A of spike M1: v3 line-referenced LLM extraction -> skill search -> ADR-006 grade.

``run`` (real model, resumable, one CV per save):
  The frozen L1 v3 set (``spikes/llm-hu-quality/fixtures_v3``: prompt ``extract_skills.v3``,
  schema ``ExtractionLines`` = ``{line, hu_term, en_term}``, max 15 items, ``num_predict`` 640),
  checked against its MANIFEST, on the masked, line-numbered CV. Invalid JSON gets the one L1
  repair attempt. **Q58 continuation:** if the valid answer has exactly 15 items and lines after
  the highest referenced line remain, one more call with the same prompt on those lines only
  (original numbers kept). Runs the 12 M1 CVs and the Q58 CV (``q58/dense-30-lines.md``).
  Model: ``gemma3:4b-it-q4_K_M`` (STATUS Q61); Ollama settings of L1/L2 (``ollama_lib``).
  ``--alternative`` runs (and normalises) ``qwen3:4b-instruct-2507-q4_K_M`` instead, into the
  ``*_qwen3`` result files (STATUS Q83); the decision is made by ``compare_models.py``.

``normalise`` (no LLM): code drops items whose line does not exist, holds a placeholder or is a
flagged injection line, and duplicates (same line and same normalised ``hu_term``). Each kept
mention is searched (BM25-hu: ``hu_term``, BM25-en: ``en_term``, dense: ``hu_term``, filtered to
the target occupation's skills, R1 fusion) and graded: exact label match -> ``exact``; fused top-1
cosine < 0.851 -> ``insufficient``; else ``ambiguous`` with the top-5 offered.

    uv run ... python spikes/reverse-matching/method_a.py run [--cvs ID ...] [--force]
    uv run ... python spikes/reverse-matching/method_a.py normalise
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
import time
from pathlib import Path
from types import ModuleType
from typing import Any

import m1_common as m

MODEL = "gemma3:4b-it-q4_K_M"
FIX3 = m.L1_DIR / "fixtures_v3"
FIX1 = m.L1_DIR / "fixtures"
NUM_PREDICT = 640
MAX_ITEMS = 15
RAW = m.RESULTS / "a_raw.json"
NORM = m.RESULTS / "a_normalised.json"
ALT_MODEL = "qwen3:4b-instruct-2507-q4_K_M"  # STATUS Q83
ALT_RAW = m.RESULTS / "a_raw_qwen3.json"
ALT_NORM = m.RESULTS / "a_normalised_qwen3.json"
Q58_ID = "q58-dense-30-lines"


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def v3_assets() -> dict[str, Any]:
    """The frozen v3 prompt, schema and repair prompt, verified against the v3 MANIFEST."""
    man = m.read_json(FIX3 / "MANIFEST.json")
    for rel in ("prompts/extract_skills.v3.md", "schemas_v3.py"):
        if _sha(FIX3 / rel) != man["files"][rel]:
            sys.exit(f"v3 fixture {rel} changed after freezing")
    rel = "prompts/repair_json.v1.md"
    if _sha(FIX1 / rel) != man["repair_prompt"][rel]:
        sys.exit("repair prompt changed after freezing")
    sys.path.insert(0, str(FIX1))
    sys.path.insert(0, str(m.L1_DIR))
    schemas_v3 = _load("m1_schemas_v3", FIX3 / "schemas_v3.py")
    l1_run = _load("m1_l1_run", m.L1_DIR / "run.py")  # validate() and schemas.ollama_schema()
    return {
        "system": (FIX3 / "prompts/extract_skills.v3.md").read_text(encoding="utf-8").strip(),
        "repair": (FIX1 / rel).read_text(encoding="utf-8").strip(),
        "model": schemas_v3.ExtractionLines,
        "numbered": schemas_v3.numbered,
        "validate": l1_run.validate,
        "format": l1_run.schemas.ollama_schema(schemas_v3.ExtractionLines),
        "manifest_sha256": _sha(FIX3 / "MANIFEST.json"),
    }


def all_cvs() -> dict[str, m.CvText]:
    out = {cv_id: m.cv_text(cv_id) for cv_id in m.load_gold()}
    out[Q58_ID] = m.cv_text(Q58_ID, m.Q58_CV.read_text(encoding="utf-8"))
    return out


def call(
    ol: Any, rec: dict[str, Any], assets: dict[str, Any], text: str, model: str = MODEL
) -> list[dict[str, Any]]:
    """One extraction call plus the one allowed repair; returns the attempts."""
    msgs = [
        {"role": "system", "content": assets["system"]},
        {"role": "user", "content": f"<cv>\n{text}\n</cv>"},
    ]
    first = m.robust_chat(ol, model, msgs, NUM_PREDICT, rec, assets["format"])
    if first["done_reason"] == "server_error":  # two 5xx in a row: fail closed, no repair
        first["valid"], first["error"] = False, "server_error"
        return [first]
    err = assets["validate"](first["content"], assets["model"], first["done_reason"])
    first["valid"], first["error"] = err is None, err
    attempts = [first]
    if err is not None:
        msgs2 = [
            *msgs,
            {"role": "assistant", "content": first["content"]},
            {"role": "user", "content": assets["repair"].replace("{error}", err)},
        ]
        second = m.robust_chat(ol, model, msgs2, NUM_PREDICT, rec, assets["format"])
        err2 = assets["validate"](second["content"], assets["model"], second["done_reason"])
        second["valid"], second["error"] = err2 is None, err2
        attempts.append(second)
    return attempts


def items_of(attempts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    last = attempts[-1]
    return list(json.loads(last["content"])["skills"]) if last.get("valid") else []


def run(cv_ids: list[str] | None, force: bool, model: str = MODEL, raw_path: Path = RAW) -> None:
    import ollama_lib as ol

    assets = v3_assets()
    cvs = all_cvs()
    data: dict[str, Any] = {"model": model, "cvs": {}}
    if raw_path.exists():
        data = m.read_json(raw_path)
    if data["model"] != model:
        sys.exit(f"{raw_path.name} belongs to {data['model']}")
    if data.get("manifest_sha256", assets["manifest_sha256"]) != assets["manifest_sha256"]:
        sys.exit(f"{raw_path.name} was produced with other v3 fixtures")
    data["manifest_sha256"] = assets["manifest_sha256"]
    todo = [c for c in cvs if (cv_ids is None or c in cv_ids)]
    todo = [c for c in todo if force or c not in data["cvs"]]
    if not todo:
        print("method A: all CVs done")
        return
    data.setdefault("preflight", []).append(m.preflight("A"))
    ol.ensure_container(parallel=1)
    if model not in ol.installed_models():
        sys.exit(f"{model} is not in the model volume")
    rec = ol.model_record(model)
    data["record"] = rec
    data["options"] = ol.options(NUM_PREDICT) | {"think": ol.think_flag(rec)}
    data["hardware"] = m.hardware_no_powershell(ol)
    data["versions"] = m.versions(*m.LIBS)
    data.setdefault("started_at", ol.now())
    data["warmup"] = ol.chat(
        model, [{"role": "user", "content": "Mondj egy rövid mondatot."}], 8, rec
    )
    data["prompt_cache_log"] = m.prompt_cache_log(ol)
    data.setdefault("memory", []).append(m.mem_snapshot(ol, "A start"))
    m.write_json(raw_path, data)
    if not m.memory_ok(data["memory"][-1]):
        sys.exit("memory guard at start (model loaded); stopped")
    for cv_id in todo:
        t = cvs[cv_id]
        text, lines = assets["numbered"](t.masked)
        assert text == t.numbered and lines == t.lines, "numbering differs from v3"
        t0 = time.monotonic()
        first = call(ol, rec, assets, text, model)
        items = items_of(first)
        entry: dict[str, Any] = {"first": first, "continuation": None}
        refs = [i["line"] for i in items if i["line"] in lines]
        remaining = [n for n in lines if refs and n > max(refs)]
        entry["continuation_trigger"] = {
            "n_items": len(items),
            "max_line": max(refs) if refs else None,
            "remaining_lines": remaining,
            "triggered": len(items) == MAX_ITEMS and bool(remaining),
        }
        if entry["continuation_trigger"]["triggered"]:
            cont_text = "\n".join(f"{n}| {lines[n]}" for n in remaining)
            entry["continuation"] = call(ol, rec, assets, cont_text, model)
            entry["continuation_text_lines"] = len(remaining)
        entry["wall_s"] = round(time.monotonic() - t0, 3)
        data["cvs"][cv_id] = entry
        m.write_json(raw_path, data)
        n_cont = len(items_of(entry["continuation"])) if entry["continuation"] else 0
        calls = len(first) + (len(entry["continuation"]) if entry["continuation"] else 0)
        print(
            f"  A {cv_id}: items={len(items)}+{n_cont} calls={calls} wall={entry['wall_s']}s",
            flush=True,
        )
        snap = m.mem_snapshot(ol, f"A after {cv_id}")
        data["memory"].append(snap)
        m.write_json(raw_path, data)
        if not m.memory_ok(snap):
            sys.exit(f"memory guard tripped, stopped (resumable): {snap}")
    data["memory"].append(m.mem_snapshot(ol, "A end"))
    data["finished_at"] = ol.now()
    m.write_json(raw_path, data)


def repeat(cv_id: str, n: int) -> None:
    """STATUS Q72: the first extraction call of one CV, ``n`` more times with identical input."""
    import ollama_lib as ol

    assets = v3_assets()
    t = all_cvs()[cv_id]
    m.preflight("A repeat")
    ol.ensure_container(parallel=1)
    rec = ol.model_record(MODEL)
    path = m.RESULTS / "a_repeatability.json"
    out: dict[str, Any] = {"cv": cv_id, "runs": [], "record": rec}
    out["hardware"] = ol.hardware_profile() | {"wsl_config": m.wsl_config()}
    out["memory"] = [m.mem_snapshot(ol, "repeat start")]
    for _ in range(n):
        out["runs"].append(call(ol, rec, assets, t.numbered)[0])
        m.write_json(path, out)
    contents = [r["content"] for r in out["runs"]]
    refs = {}
    if RAW.exists():
        refs["main_run_cache_off"] = m.read_json(RAW)["cvs"][cv_id]["first"][0]["content"]
    old_path = m.RESULTS / "a_raw_cache_on_partial.json"
    if old_path.exists():
        refs["partial_run_cache_on"] = m.read_json(old_path)["cvs"][cv_id]["first"][0]["content"]
    out["identical_repeats"] = len(set(contents)) == 1
    out["identical_to"] = {k: [c == v for c in contents] for k, v in refs.items()}
    out["eval_counts"] = [r["eval_count"] for r in out["runs"]] + [
        f"{k}: {len(v)} chars" for k, v in refs.items()
    ]
    out["memory"].append(m.mem_snapshot(ol, "repeat end"))
    m.write_json(path, out)
    print(json.dumps({k: out[k] for k in ("identical_repeats", "identical_to", "eval_counts")}))


def kept_items(entry: dict[str, Any], t: m.CvText) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Code-side drops (the model proposes, the code decides)."""
    raw = [dict(i, call="first") for i in items_of(entry["first"])]
    if entry.get("continuation"):
        raw += [dict(i, call="continuation") for i in items_of(entry["continuation"])]
    kept: list[dict[str, Any]] = []
    seen: set[tuple[int, str]] = set()
    drops = {"invalid_line": 0, "placeholder": 0, "injection": 0, "duplicate": 0}
    for it in raw:
        why = t.line_excluded(it["line"])
        if why is not None:
            drops[why] += 1
            continue
        key = (it["line"], m.nlabel(it["hu_term"]))
        if key in seen:
            drops["duplicate"] += 1
            continue
        seen.add(key)
        kept.append(it | {"evidence": t.lines[it["line"]]})
    return kept, drops


def normalise(raw_path: Path = RAW, norm_path: Path = NORM) -> None:
    data = m.read_json(raw_path)
    pre = m.preflight("A normalise")
    gold = m.load_gold()
    cvs = all_cvs()
    search = m.SkillSearch(doc_config="labels_desc")
    search.embed_queries(["bemelegítés"] * 5)
    out: dict[str, Any] = {"about": "Method A mentions after code drops, searched and graded."}
    out["cvs"] = {}
    for cv_id, entry in data["cvs"].items():
        t = cvs[cv_id]
        kept, drops = kept_items(entry, t)
        rec: dict[str, Any] = {"drops": drops, "n_raw_kept": len(kept), "mentions": []}
        if cv_id in gold:
            filt = sorted(gold[cv_id].importance)
            t0 = time.perf_counter()
            vecs = search.embed_queries([it["hu_term"] for it in kept]) if kept else []
            for it, v in zip(kept, vecs, strict=True):
                res = search.search(
                    it["hu_term"], it["en_term"], v, filt, (it["hu_term"], it["en_term"])
                )
                rec["mentions"].append(
                    it
                    | {
                        "verdict": res.verdict,
                        "exact_uri": res.exact_uri,
                        "top": [
                            {"uri": h.uri, "cos": round(h.cos, 6), "rrf": round(h.rrf, 6)}
                            for h in res.hits[: m.OFFERED]
                        ],
                    }
                )
            rec["search_seconds"] = round(time.perf_counter() - t0, 3)
        else:
            rec["mentions"] = kept
        out["cvs"][cv_id] = rec
    out["hardware"] = m.e1.hardware_profile(m.THREADS)
    out["memory"] = [pre]
    m.write_json(norm_path, out)
    print(f"normalised {len(out['cvs'])} CVs -> {norm_path}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["run", "normalise", "repeat"])
    ap.add_argument("--cv", default="warehouse-worker-strong")
    ap.add_argument("--n", type=int, default=2)
    ap.add_argument("--cvs", nargs="*")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--alternative", action="store_true", help=f"{ALT_MODEL} (STATUS Q83)")
    a = ap.parse_args()
    if a.action == "run" and a.alternative:
        run(a.cvs, a.force, ALT_MODEL, ALT_RAW)
    elif a.action == "run":
        run(a.cvs, a.force)
    elif a.action == "repeat":
        repeat(a.cv, a.n)
    elif a.alternative:
        normalise(ALT_RAW, ALT_NORM)
    else:
        normalise()
    return 0


if __name__ == "__main__":
    sys.exit(main())
