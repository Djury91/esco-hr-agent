"""Print the L2 table (markdown) for every model with results; also writes results/summary.json.

Usage: uv run --no-project --with httpx python spikes/llm-speed/report.py
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import ollama_lib as ol
import speed

RESULTS = Path(__file__).resolve().parent / "results"


def mem_gib(s: str | None) -> str:
    return (s or "").split("/")[0].strip()


def main() -> None:
    rows: list[dict[str, Any]] = []
    for p in sorted(RESULTS.glob("*.json")):
        if p.name == "summary.json":
            continue
        rows.append(speed.summarize(ol.load_json(p)))
    ol.save_json(RESULTS / "summary.json", rows)
    head = (
        "| Model | prompt tok 256/1k/2k | prefill tok/s 256/1k/2k | prefix 2nd call s (tok) "
        "| decode tok/s | 8 thr: prefill 2k / decode | load warm / cold s "
        "| RAM cold load / ollama ps GB "
        "| par2: 1 stream / 2 streams agg | par2 decode during prefill |"
    )
    print(head)
    print("|" + "---|" * (head.count("|") - 1))
    for r in rows:
        pt = "/".join(str(r.get(f"prompt_tokens_{s}")) for s in speed.SIZES)
        pf = "/".join(str(r.get(f"prefill_tps_{s}")) for s in speed.SIZES)
        print(
            f"| `{r['model']}` | {pt} | {pf} "
            f"| {r.get('prefix_first_s')} -> {r.get('prefix_second_s')} "
            f"({r.get('prefix_second_evaluated_tokens')}) "
            f"| {r.get('decode_tps')} | {r.get('t8_prefill_tps_p2k')} / {r.get('t8_decode_tps')} "
            f"| {r.get('load_s_warm')} / {r.get('load_s_cold')} "
            f"| {mem_gib(r.get('mem_after_load_par2'))} / {r.get('ollama_ps_size_gb')} "
            f"| {r.get('par2_single_decode_tps')} / {r.get('par2_aggregate_tps')} "
            f"| {r.get('par2_decode_tps_during_prefill')} |"
        )


if __name__ == "__main__":
    main()
