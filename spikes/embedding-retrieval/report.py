"""Render the E1 result tables (Markdown) from results.json (spike, throwaway).

uv run --no-project --python 3.12 python spikes/embedding-retrieval/report.py
"""

from __future__ import annotations

import json
import sys
from typing import Any

from common import SPIKE

BENCHES = ("q_occ", "q_skill", "q_skill_alt", "q_skill_cv")


def cell(res: dict[str, Any], metric: str) -> str:
    lo, hi = res[metric + "_ci"]
    return f"{res[metric]:.1f} [{lo:.0f}–{hi:.0f}]"


def quality(configs: dict[str, Any], bench: str) -> list[str]:
    lines = [
        f"**{bench}** (n = {next(iter(configs.values()))[bench]['n']})",
        "",
        "| Config | hit@1 | hit@5 | MRR@10 | Δ hit@5 vs BM25-hu [95 % CI] |",
        "|---|---:|---:|---:|---:|",
    ]
    for name, res in configs.items():
        r = res[bench]
        vb = res.get("vs_baseline", {}).get(bench, {}).get("hit@5")
        delta = f"{vb['diff']:+.1f} [{vb['lo']:+.1f}, {vb['hi']:+.1f}]" if vb else "baseline"
        lines.append(
            f"| `{name}` | {cell(r, 'hit@1')} | {cell(r, 'hit@5')} | "
            f"{cell(r, 'mrr@10')} | {delta} |"
        )
    return [*lines, ""]


def latency(configs: dict[str, Any]) -> list[str]:
    lines = ["| Config | p50 ms | p95 ms |", "|---|---:|---:|"]
    for name, res in configs.items():
        if "latency_ms" in res:
            lat = res["latency_ms"]
            lines.append(f"| `{name}` | {lat['p50']:.1f} | {lat['p95']:.1f} |")
    return [*lines, ""]


def speed(data: dict[str, Any]) -> list[str]:
    lines = [
        "| Model | Run | Docs | docs/s | tokens/s | mean tokens | full build (min) | load s "
        "| RSS after load MB | peak MB |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for model, info in data.items():
        for run, s in info.items():
            if run.startswith("speed-"):
                lines.append(
                    f"| {model} | {run} | {s['sample_docs']} | {s['docs_per_s']} | "
                    f"{s['tokens_per_s']} | {s['corpus_tokens_mean']} | "
                    f"{s['full_build_min_by_tokens']} | {s['load_s']} | {s['rss_after_load_mb']} "
                    f"| {s['peak_mb']} |"
                )
            elif run.startswith("index-"):
                secs = s["embed_seconds_total"]
                lines.append(
                    f"| {model} | {run} (full) | {s['docs']} | {s['docs_per_s']} | – | "
                    f"{s['tokens_mean']} | {secs / 60 if secs else 0:.1f} | – | – "
                    f"| {s['peak_mb']} |"
                )
            elif run.startswith("queries-"):
                lines.append(
                    f"| {model} | {run} (batch 1, p50 / p95 ms: {s['p50_ms']} / {s['p95_ms']}) | "
                    f"{s['queries']} | – | – | – | – | {s['load_s']} | {s['rss_after_load_mb']} "
                    f"| {s['peak_mb']} |"
                )
    return [*lines, ""]


def fmt(d: dict[str, float]) -> str:
    return f"{d['diff']:+.1f} [{d['lo']:+.1f}, {d['hi']:+.1f}]"


def larger(data: dict[str, Any]) -> list[str]:
    """Paired differences larger model - e5-small fp32 (same retriever and documents)."""
    lines = [
        "| Config (vs e5-small fp32, same retriever) | Benchmark | Δ hit@1 | Δ hit@5 | Δ MRR@10 "
        "| hit@5 CI above +3 (Q27) |",
        "|---|---|---:|---:|---:|:---:|",
    ]
    for name, v in data.get("larger_vs_e5_small_fp32", {}).items():
        for bench in BENCHES:
            d = v["diff"][bench]
            q27 = v["q27"].get(bench)
            mark = "–" if q27 is None else ("**yes**" if q27 else "no")
            lines.append(
                f"| `{name}` | {bench} | {fmt(d['hit@1'])} | {fmt(d['hit@5'])} | "
                f"{fmt(d['mrr@10'])} | {mark} |"
            )
    return [*lines, ""]


def main() -> int:
    data = json.loads((SPIKE / "results.json").read_text(encoding="utf-8"))
    out: list[str] = []
    for b in BENCHES:
        out += quality(data["configs"], b)
    out += ["**Larger models vs e5-small fp32** (paired, points, 95 % CI)", ""]
    out += larger(data)
    out += [
        "**Retrieval latency per query** (BM25 hu+en, dense search, query embedding, fusion)",
        "",
    ]
    out += latency(data["configs"])
    out += ["**Embedding speed and memory**", ""]
    out += speed(data["speed"])
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
