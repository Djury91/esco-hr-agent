"""Embed every R1 query with one dense model (batch 1, as the API would); spike R1, throwaway.

Reuses E1's ``embed.Encoder`` (onnxruntime, no torch) and E1's pinned model files. Writes
``data/index/r1/<model>/queries.npz`` (keys, vectors, per-query latency). The document vectors are
E1's cached ``bench-labels_desc`` index (no hu alternative labels: E1's leakage rule), so nothing
is re-indexed. For the queries E1 already embedded, the new vectors are compared with E1's cache
(max absolute difference) as a determinism check.

    uv run --no-project --python 3.12 --with onnxruntime==1.32.0 --with tokenizers==0.23.3 \
        --with numpy==2.5.5 --with psutil==7.2.2 --with PyStemmer==3.2.1 \
        python spikes/reranker/embed_queries.py --model e5-small-fp32
"""

from __future__ import annotations

import argparse
import json
import sys
import time

import numpy as np
from common_r1 import INDEX_DIR, e1, load_queries, query_key, write_json
from embed import Encoder  # spike E1's embed.py (on sys.path via common_r1)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, choices=["e5-small-fp32", "bge-m3-fp32"])
    ap.add_argument("--threads", type=int, default=4)
    args = ap.parse_args()
    spec = e1.MODELS[args.model]
    queries = load_queries()
    enc = Encoder(spec, args.threads)
    for q in queries[:5]:
        enc.encode([spec.query_prefix + q["text"]])
    vecs, lat = [], []
    for q in queries:
        t0 = time.perf_counter()
        v, _ = enc.encode([spec.query_prefix + q["text"]])
        lat.append(time.perf_counter() - t0)
        vecs.append(v[0])
    out = INDEX_DIR / args.model / "queries.npz"
    out.parent.mkdir(parents=True, exist_ok=True)
    keys = [query_key(q) for q in queries]
    np.savez(out, keys=np.asarray(keys), vec=np.stack(vecs), latency_s=np.asarray(lat))
    # Determinism check against E1's cached query vectors (same model, same texts).
    e1_cache = np.load(e1.INDEX_DIR / args.model / "queries.npz")
    e1_vec = {str(t): v for t, v in zip(e1_cache["texts"], e1_cache["vec"], strict=True)}
    diffs = [
        float(np.abs(v - e1_vec[q["text"]]).max())
        for q, v in zip(queries, vecs, strict=True)
        if q["text"] in e1_vec
    ]
    res = {
        "model": args.model,
        "queries": len(queries),
        "p50_ms": round(1000 * e1.percentile(lat, 50), 1),
        "p95_ms": round(1000 * e1.percentile(lat, 95), 1),
        "compared_with_e1_cache": len(diffs),
        "max_abs_diff_vs_e1_cache": max(diffs) if diffs else None,
        "hardware": e1.hardware_profile(args.threads),
    }
    write_json(INDEX_DIR / args.model / "queries-t4.json", res)
    print(json.dumps({k: v for k, v in res.items() if k != "hardware"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
