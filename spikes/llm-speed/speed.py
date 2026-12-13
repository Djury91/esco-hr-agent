"""Spike L2: prefill / decode speed, load time, memory and parallel decode of one Ollama model.

Protocol: spikes/README.md, section L2. Results are written after every block to
``results/<model>.json``; a finished part is skipped unless ``--force``.

Usage (one real-model run at a time):
  uv run --no-project --with httpx python spikes/llm-speed/speed.py --model TAG --part pull
  uv run --no-project --with httpx python spikes/llm-speed/speed.py --model TAG --part single
  uv run --no-project --with httpx python spikes/llm-speed/speed.py --model TAG --part parallel
  uv run --no-project --with httpx python spikes/llm-speed/speed.py --model TAG --part rm
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import threading
import time
from pathlib import Path
from typing import Any

import ollama_lib as ol

SPIKE = Path(__file__).resolve().parent
RESULTS = SPIKE / "results"
TEXT_FILE = SPIKE / "fixtures/esco_hu_text.txt"
SNAPSHOT = ol.ROOT / "spikes/esco-fetch/out/snapshot/esco-v1.2.1-hu-en.jsonl"

# Character budgets chosen for ~256 / ~1 024 / ~2 048 tokens of Hungarian at ~3.2 chars/token.
# The text is identical for every model; the real token count is recorded per model, so a
# tokenizer that needs more tokens for the same Hungarian text pays for it in wall time.
SIZES = {"p256": 820, "p1k": 3300, "p2k": 6600}
PREFIX_CHARS, SUFFIX_CHARS = 2600, 700
REPEATS = 3
DECODE_TOKENS = 256
DECODE_PROMPT = (
    "({n}. kérés) Sorold fel részletesen, számozott listában, legalább 40 pontban, mit csinál "
    "egy raktári dolgozó egy átlagos munkanapon; minden ponthoz írj két teljes mondatot."
)


def build_text() -> str:
    """Hungarian ESCO occupation descriptions (v1.2.1), fixed seed; written once, then reused."""
    if TEXT_FILE.exists():
        return TEXT_FILE.read_text(encoding="utf-8")
    descs = []
    with SNAPSHOT.open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            d = (r.get("description") or {}).get("hu") or ""
            if r["kind"] == "occupation" and len(d) > 200:
                descs.append((r["uri"], d.strip()))
    descs.sort()
    random.Random(ol.SEED).shuffle(descs)
    parts, total = [], 0
    for _, d in descs:
        parts.append(d)
        total += len(d) + 2
        if total > 9000:
            break
    text = "\n\n".join(parts)
    TEXT_FILE.parent.mkdir(parents=True, exist_ok=True)
    TEXT_FILE.write_text(text + "\n", encoding="utf-8", newline="\n")
    return text


def result_path(tag: str) -> Path:
    return RESULTS / f"{ol.safe_name(tag)}.json"


def load(tag: str) -> dict[str, Any]:
    p = result_path(tag)
    return ol.load_json(p) if p.exists() else {"model": tag}


def save(tag: str, data: dict[str, Any]) -> None:
    ol.save_json(result_path(tag), data)


def nonce() -> str:
    return str(time.time_ns())[-9:]


def prefill_prompt(text: str, size: str, rep: int) -> str:
    head = f"Mérés {size}, {rep}. ismétlés, azonosító {nonce()}."
    return f"{head}\n\n{text[: SIZES[size]]}\n\nFoglald össze egyetlen szóban."


# --------------------------------------------------------------------------- parts


def part_pull(tag: str, force: bool) -> None:
    data = load(tag)
    if data.get("record") and not force:
        print(f"{tag}: pull already recorded, skipping")
        return
    ol.ensure_container(parallel=1)
    pull_info: dict[str, Any] = {"already_present": tag in ol.installed_models()}
    if not pull_info["already_present"]:
        pull_info |= ol.pull(tag)
    data["pull"] = pull_info
    data["record"] = ol.model_record(tag)
    data["profile"] = ol.hardware_profile()
    save(tag, data)
    print(f"{tag}: digest {data['record']['digest']}, {data['record']['size_bytes'] / 1e9:.2f} GB")


def part_single(tag: str, force: bool) -> None:
    data = load(tag)
    if data.get("single_done") and not force:
        print(f"{tag}: single part done, skipping")
        return
    rec = data["record"]
    text = build_text()
    ol.ensure_container(parallel=1)
    s: dict[str, Any] = {"started_at": ol.now()}
    data["single"] = s

    s["first_request"] = ol.generate(tag, "Szia!", 1, rec)  # load after pull (page cache warm)
    s["mem_after_load"] = ol.container_mem()
    s["warmup"] = ol.generate(tag, "Írj egy rövid mondatot a raktározásról.", 16, rec)
    save(tag, data)

    s["prefill"] = {}
    for size in SIZES:
        runs = [ol.generate(tag, prefill_prompt(text, size, r), 1, rec) for r in range(REPEATS)]
        s["prefill"][size] = runs
        print(f"  prefill {size}: {[x['prefill_tps'] for x in runs]} tok/s", flush=True)
        save(tag, data)

    prefix = f"Előtag-teszt, azonosító {nonce()}.\n\n{text[:PREFIX_CHARS]}"
    a = ol.generate(tag, f"{prefix}\n\n{text[3000 : 3000 + SUFFIX_CHARS]}\n\nEgy szó:", 1, rec)
    b = ol.generate(tag, f"{prefix}\n\n{text[4000 : 4000 + SUFFIX_CHARS]}\n\nEgy szó:", 1, rec)
    s["prefix_cache"] = {"first": a, "second_same_prefix": b}
    print(f"  prefix cache: {a['wall_s']} s -> {b['wall_s']} s", flush=True)
    save(tag, data)

    s["decode"] = [ol.generate(tag, DECODE_PROMPT.format(n=r + 1), DECODE_TOKENS, rec)
                   for r in range(REPEATS)]  # fmt: skip
    print(f"  decode: {[x['decode_tps'] for x in s['decode']]} tok/s", flush=True)
    save(tag, data)

    t8: dict[str, Any] = {"reload": ol.generate(tag, "Szia!", 1, rec, num_thread=8)}
    for size in SIZES:
        t8[size] = ol.generate(tag, prefill_prompt(text, size, 9), 1, rec, num_thread=8)
    t8["decode"] = ol.generate(tag, DECODE_PROMPT.format(n=9), DECODE_TOKENS, rec, num_thread=8)
    s["threads8"] = t8
    print(f"  threads=8: p2k {t8['p2k']['prefill_tps']}, decode {t8['decode']['decode_tps']}")
    s["mem_after"] = ol.container_mem()
    # Back to 4 threads so the next part starts from the default runner.
    ol.generate(tag, "Szia!", 1, rec)
    s["finished_at"] = ol.now()
    data["single_done"] = True
    save(tag, data)


def _concurrent(calls: list[Any]) -> tuple[list[dict[str, Any]], float]:
    results: list[dict[str, Any]] = [{} for _ in calls]
    barrier = threading.Barrier(len(calls))

    def run(i: int) -> None:
        barrier.wait()
        results[i] = calls[i]()

    threads = [threading.Thread(target=run, args=(i,)) for i in range(len(calls))]
    t0 = time.monotonic()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results, round(time.monotonic() - t0, 3)


def part_parallel(tag: str, force: bool) -> None:
    data = load(tag)
    if data.get("parallel_done") and not force:
        print(f"{tag}: parallel part done, skipping")
        return
    rec = data["record"]
    text = build_text()
    p: dict[str, Any] = {"started_at": ol.now(), "num_parallel": 2}
    data["parallel"] = p
    ol.drop_page_cache()
    ol.ensure_container(parallel=2, restart=True)
    p["cold_first_request"] = ol.generate(tag, "Szia!", 1, rec)  # page cache dropped: cold load
    p["mem_after_load"] = ol.container_mem()
    p["ollama_ps"] = ol.api("GET", "/api/ps")
    ol.generate(tag, "Írj egy rövid mondatot a raktározásról.", 16, rec)
    p["single_stream"] = ol.generate(tag, DECODE_PROMPT.format(n=21), DECODE_TOKENS, rec)
    save(tag, data)

    p["two_streams"] = []
    for rep in range(2):
        prompts = [DECODE_PROMPT.format(n=30 + 2 * rep + k) for k in range(2)]
        calls = [
            (lambda q=q: ol.generate(tag, q, DECODE_TOKENS, rec)) for q in prompts
        ]  # fmt: skip
        res, wall = _concurrent(calls)
        p["two_streams"].append({"streams": res, "wall_s": wall})
        print(f"  two streams: {[r['decode_tps'] for r in res]} tok/s, wall {wall} s", flush=True)
        save(tag, data)

    calls = [
        lambda: ol.generate(tag, DECODE_PROMPT.format(n=40), DECODE_TOKENS, rec),
        lambda: ol.generate(tag, prefill_prompt(text, "p2k", 40), 1, rec),
    ]
    res, wall = _concurrent(calls)
    p["decode_with_prefill"] = {"decode": res[0], "prefill": res[1], "wall_s": wall}
    p["mem_after"] = ol.container_mem()
    p["finished_at"] = ol.now()
    data["parallel_done"] = True
    save(tag, data)
    ol.ensure_container(parallel=1, restart=True)


def part_rm(tag: str, force: bool) -> None:
    data = load(tag)
    if data.get("removed") and not force:
        print(f"{tag}: already removed")
        return
    ol.ensure_container(parallel=1)
    ol.delete(tag)
    data["removed"] = ol.now()
    save(tag, data)
    print(f"{tag}: removed; left: {list(ol.installed_models())}")


# --------------------------------------------------------------------------- summary


def med(xs: list[float | None]) -> float | None:
    vals = [x for x in xs if x is not None]
    return round(statistics.median(vals), 2) if vals else None


def summarize(data: dict[str, Any]) -> dict[str, Any]:
    s, p = data.get("single", {}), data.get("parallel", {})
    out: dict[str, Any] = {"model": data["model"], "digest": data.get("record", {}).get("digest")}
    for size, runs in s.get("prefill", {}).items():
        out[f"prefill_tps_{size}"] = med([r["prefill_tps"] for r in runs])
        out[f"prompt_tokens_{size}"] = med([r["prompt_eval_count"] for r in runs])
    if "prefix_cache" in s:
        a, b = s["prefix_cache"]["first"], s["prefix_cache"]["second_same_prefix"]
        out["prefix_first_s"] = round(a["prompt_eval_duration"] / 1e9, 2)
        out["prefix_second_s"] = round(b["prompt_eval_duration"] / 1e9, 2)
        out["prefix_second_evaluated_tokens"] = b["prompt_eval_count"]
        out["prefix_first_tokens"] = a["prompt_eval_count"]
    if "decode" in s:
        out["decode_tps"] = med([r["decode_tps"] for r in s["decode"]])
        out["decode_tokens"] = [r["eval_count"] for r in s["decode"]]
    if "threads8" in s:
        t8 = s["threads8"]
        out["t8_prefill_tps_p2k"] = t8["p2k"]["prefill_tps"]
        out["t8_decode_tps"] = t8["decode"]["decode_tps"]
    if "first_request" in s:
        out["load_s_warm"] = s["first_request"]["load_s"]
        out["mem_after_load"] = s["mem_after_load"]["mem_usage"]
    if "cold_first_request" in p:
        out["load_s_cold"] = p["cold_first_request"]["load_s"]
        out["mem_after_load_par2"] = p["mem_after_load"]["mem_usage"]
        ps = p.get("ollama_ps", {}).get("models", [])
        out["ollama_ps_size_gb"] = round(ps[0]["size"] / 1e9, 2) if ps else None
    if p.get("two_streams"):
        out["par2_single_decode_tps"] = p["single_stream"]["decode_tps"]
        aggs = []
        for t in p["two_streams"]:
            per = [r["decode_tps"] for r in t["streams"]]
            aggs.append(sum(x for x in per if x))
        out["par2_per_stream_tps"] = [
            [r["decode_tps"] for r in t["streams"]] for t in p["two_streams"]
        ]
        out["par2_aggregate_tps"] = med(aggs)
    if "decode_with_prefill" in p:
        d = p["decode_with_prefill"]
        out["par2_decode_tps_during_prefill"] = d["decode"]["decode_tps"]
        out["par2_prefill_tps_during_decode"] = d["prefill"]["prefill_tps"]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--part", choices=["pull", "single", "parallel", "rm", "summary"])
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if a.part == "summary":
        print(json.dumps(summarize(load(a.model)), ensure_ascii=False, indent=2))
        return
    {"pull": part_pull, "single": part_single, "parallel": part_parallel, "rm": part_rm}[a.part](
        a.model, a.force
    )


if __name__ == "__main__":
    main()
