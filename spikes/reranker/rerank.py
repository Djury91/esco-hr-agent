"""Cross-encoder reranking with onnxruntime (no torch); spike R1, throwaway. Three modes:

``check``    Sanity check of an ONNX export without torch. bge-reranker-v2-m3: the model card's
             own example pairs and scores (fp16 reference: ['query', 'passage'] -5.65;
             panda pair [-8.19, 5.26]); mMiniLM: a relevant Hungarian pair must outscore an
             irrelevant one.
``score``    Score the fitted e5-small fusion's candidates (``data/index/r1/candidates.json``:
             top-30 per occupation query, top-10 per skill query) and append one JSON line per
             query to ``data/index/r1/rerank/<model>-<doc>/scores.jsonl``. Resumable: queries
             already in the file are skipped; ``--max-seconds`` stops cleanly after a query.
``latency``  Per-query wall time of reranking (tokenise + ONNX run for all pairs of the query) on
             a fixed sample of held-out queries, after 5 warm-ups; p50 / p95, RSS after load,
             process peak working set. This is the number the ADR-009 rule uses.

    uv run --no-project --python 3.12 --with onnxruntime==1.32.0 --with tokenizers==0.23.3 \
        --with numpy==2.5.5 --with psutil==7.2.2 --with PyStemmer==3.2.1 \
        python spikes/reranker/rerank.py score --model mminilm-fp32 --doc full --threads 8
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
from common_r1 import (
    INDEX_DIR,
    RERANKERS,
    SPLIT_SEED,
    RerankerSpec,
    e1,
    load_queries,
    query_key,
    rerank_text,
    reranker_dir,
    write_json,
)


class CrossEncoder:
    def __init__(self, spec: RerankerSpec, threads: int) -> None:
        import onnxruntime as ort
        import psutil
        from tokenizers import Tokenizer

        base = reranker_dir(spec)
        self.tok = Tokenizer.from_file(str(base / "tokenizer.json"))
        self.tok.no_padding()
        self.tok.enable_truncation(max_length=spec.max_len, strategy="longest_first")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 1
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        t0 = time.perf_counter()
        self.sess = ort.InferenceSession(
            str(base / spec.onnx_file), opts, providers=["CPUExecutionProvider"]
        )
        self.load_s = time.perf_counter() - t0
        self.inputs = [i.name for i in self.sess.get_inputs()]
        self.output = self.sess.get_outputs()[0].name
        self.rss_after_load_mb = psutil.Process().memory_info().rss / 2**20

    def score(self, query: str, docs: list[str], batch: int = 0) -> tuple[np.ndarray, int]:
        """Relevance logits for (query, doc) pairs, and the number of real tokens.

        batch = 0: every pair in one padded batch; batch = n: length-sorted batches of n.
        """
        enc = self.tok.encode_batch([(query, d) for d in docs])
        order = list(range(len(enc)))
        size = len(enc) if batch <= 0 else batch
        if batch > 0:
            order.sort(key=lambda i: len(enc[i].ids))
        out = np.zeros(len(enc), dtype=np.float32)
        for b in range(0, len(order), size):
            part = order[b : b + size]
            width = max(len(enc[i].ids) for i in part)
            ids = np.zeros((len(part), width), dtype=np.int64)
            mask = np.zeros((len(part), width), dtype=np.int64)
            for r, i in enumerate(part):
                ids[r, : len(enc[i].ids)] = enc[i].ids
                mask[r, : len(enc[i].ids)] = 1
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self.inputs:
                feed["token_type_ids"] = np.zeros_like(ids)
            logits = self.sess.run([self.output], feed)[0]
            out[part] = logits.reshape(len(part), -1)[:, 0]
        return out, int(sum(len(e.ids) for e in enc))


def peak_mb() -> float:
    import psutil

    mem = psutil.Process().memory_info()
    return round(getattr(mem, "peak_wset", mem.rss) / 2**20, 1)


def doc_texts(doc: str) -> dict[str, list[str]]:
    kinds = e1.by_kind(e1.load_corpus())
    return {k: [rerank_text(r, doc) for r in kinds[k]] for k in e1.KINDS}


def cache_path(model: str, doc: str) -> Path:
    return INDEX_DIR / "rerank" / f"{model}-{doc}" / "scores.jsonl"


def read_cache(path: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:  # a torn last line after a hard stop
                continue
            out[rec["key"]] = rec
    return out


def run_check(args: argparse.Namespace) -> int:
    spec = RERANKERS[args.model]
    enc = CrossEncoder(spec, args.threads)
    if args.model.startswith("bge"):
        s1, _ = enc.score("query", ["passage"])
        s2, _ = enc.score(
            "what is panda?",
            [
                "hi",
                "The giant panda (Ailuropoda melanoleuca), sometimes called a panda bear or "
                "simply panda, is a bear species endemic to China.",
            ],
        )
        got = [float(s1[0]), *map(float, s2)]
        ref = [-5.65234375, -8.1875, 5.26171875]  # model card, fp16
        ok = all(abs(a - b) < 0.1 for a, b in zip(got, ref, strict=True))
        print(json.dumps({"model": args.model, "scores": got, "reference_fp16": ref, "ok": ok}))
    else:
        s, _ = enc.score(
            "targoncavezető raktárba",
            [
                "targonca vezetője\nVillás targoncát működtet a raktárban.",
                "fodrász\nHajat vág, fest és formáz.",
            ],
        )
        ok = bool(s[0] > s[1])
        print(json.dumps({"model": args.model, "scores": s.tolist(), "ok": ok}))
    return 0 if ok else 1


def run_score(args: argparse.Namespace) -> int:
    spec = RERANKERS[args.model]
    cands = e1.read_json(INDEX_DIR / "candidates.json")
    queries = [q for q in load_queries() if args.split in ("all", q["split"])]
    if args.sets:
        queries = [q for q in queries if q["set"] in args.sets]
    if args.limit:
        queries = random.Random(SPLIT_SEED).sample(queries, min(args.limit, len(queries)))
    path = cache_path(args.model, args.doc)
    path.parent.mkdir(parents=True, exist_ok=True)
    done = read_cache(path)
    todo = [q for q in queries if query_key(q) not in done]
    print(f"{args.model}-{args.doc}: {len(queries)} queries, {len(todo)} to score", flush=True)
    if not todo:
        return 0
    texts = doc_texts(args.doc)
    enc = CrossEncoder(spec, args.threads)
    started = time.perf_counter()
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        for n, q in enumerate(todo):
            if args.max_seconds and time.perf_counter() - started > args.max_seconds:
                print(f"stopping after {args.max_seconds}s (resumable)")
                break
            docs = [c["doc"] for c in cands[query_key(q)]]
            t0 = time.perf_counter()
            scores, ntok = enc.score(q["text"], [texts[q["kind"]][d] for d in docs], args.batch)
            rec = {
                "key": query_key(q),
                "docs": docs,
                "scores": [round(float(s), 5) for s in scores],
                "tokens": ntok,
                "seconds": round(time.perf_counter() - t0, 4),
            }
            fh.write(json.dumps(rec) + "\n")
            fh.flush()
            if (n + 1) % 25 == 0:
                el = time.perf_counter() - started
                print(f"  {n + 1}/{len(todo)} in {el:.0f}s", flush=True)
    meta = {
        "model": args.model,
        "doc": args.doc,
        "threads": args.threads,
        "scored": len(read_cache(path)),
        "rss_after_load_mb": round(enc.rss_after_load_mb, 1),
        "peak_mb": peak_mb(),
        "load_s": round(enc.load_s, 2),
        "hardware": e1.hardware_profile(args.threads),
    }
    write_json(path.with_name(f"meta-{int(time.time())}.json"), meta)
    print(json.dumps({k: v for k, v in meta.items() if k != "hardware"}))
    return 0


def latency_sample(n: int) -> dict[str, list[dict[str, Any]]]:
    """Fixed held-out samples: job ads and synonym titles (occupation), CV-style phrases and
    synonyms (skill)."""
    qs = [q for q in load_queries() if q["split"] == "heldout"]
    rng = random.Random(SPLIT_SEED)
    pick = {
        "occupation_ad": [q for q in qs if q["set"] == "q_occ_ad"],
        "occupation_title": [q for q in qs if q["set"] == "q_occ"],
        "skill_cv": [q for q in qs if q["set"] in ("q_skill_cv", "q_skill_cv2")],
        "skill_alt": [q for q in qs if q["set"] == "q_skill_alt"],
    }
    return {k: rng.sample(v, min(n, len(v))) for k, v in pick.items()}


def run_latency(args: argparse.Namespace) -> int:
    spec = RERANKERS[args.model]
    cands = e1.read_json(INDEX_DIR / "candidates.json")
    texts = doc_texts(args.doc)
    enc = CrossEncoder(spec, args.threads)
    samples = latency_sample(args.n)
    warm = samples["occupation_ad"][:5]
    for q in warm:
        docs = [texts[q["kind"]][c["doc"]] for c in cands[query_key(q)]]
        enc.score(q["text"], docs, args.batch)
    res: dict[str, Any] = {
        "model": args.model,
        "doc": args.doc,
        "threads": args.threads,
        "batch": args.batch or "all pairs of the query in one batch",
        "load_s": round(enc.load_s, 2),
        "rss_after_load_mb": round(enc.rss_after_load_mb, 1),
        "groups": {},
    }
    for name, qs in samples.items():
        lat, toks, pairs = [], [], []
        for q in qs:
            docs = [texts[q["kind"]][c["doc"]] for c in cands[query_key(q)]]
            t0 = time.perf_counter()
            _, ntok = enc.score(q["text"], docs, args.batch)
            lat.append(time.perf_counter() - t0)
            toks.append(ntok)
            pairs.append(len(docs))
        res["groups"][name] = {
            "queries": len(qs),
            "pairs_per_query": round(float(np.mean(pairs)), 1),
            "tokens_per_query_mean": round(float(np.mean(toks)), 1),
            "p50_s": round(e1.percentile(lat, 50), 3),
            "p95_s": round(e1.percentile(lat, 95), 3),
            "mean_s": round(float(np.mean(lat)), 3),
            "per_pair_ms_p50": round(1000 * e1.percentile(lat, 50) / float(np.mean(pairs)), 1),
        }
    res["peak_mb"] = peak_mb()
    res["hardware"] = e1.hardware_profile(args.threads)
    out = INDEX_DIR / "latency" / f"{args.model}-{args.doc}-t{args.threads}-b{args.batch}.json"
    write_json(out, res)
    print(json.dumps({k: v for k, v in res.items() if k != "hardware"}, indent=1))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("mode", choices=["check", "score", "latency"])
    ap.add_argument("--model", required=True, choices=sorted(RERANKERS))
    ap.add_argument("--doc", default="full", choices=["full", "compact"])
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--split", default="all", choices=["all", "dev", "heldout"])
    ap.add_argument("--sets", nargs="*", default=[])
    ap.add_argument("--limit", type=int, default=0, help="seeded random sample of N queries")
    ap.add_argument("--max-seconds", type=float, default=0.0)
    ap.add_argument("--n", type=int, default=30, help="latency: queries per group")
    ap.add_argument(
        "--batch", type=int, default=8, help="0: one batch per query; n: length-sorted batches"
    )
    args = ap.parse_args()
    run = {"check": run_check, "score": run_score, "latency": run_latency}
    return int(run[args.mode](args))


if __name__ == "__main__":
    sys.exit(main())
