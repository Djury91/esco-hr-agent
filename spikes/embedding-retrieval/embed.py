"""Dense embeddings with onnxruntime (no torch): resumable index build, speed sample, queries.

Spike E1, throwaway. Three modes:

``index``   Embed every document (3 039 occupations + 13 939 skills) for one model, document
            configuration and index variant. Documents are sorted by token length (less
            padding), cut into chunks of 1 024 (32 batches of 32); each finished chunk is saved
            to ``data/index/e1/<model>/<variant>-<config>/chunk_NNNN.npz``, so a stopped run
            resumes where it stopped. ``--max-seconds`` ends the run cleanly after a chunk.
``sample``  Estimate the full build time from 16 of the build's own length-sorted batches of
            32 (one random batch per stratum, seed fixed, after a warm-up batch). Writes
            ``speed-<variant>-<config>-t<threads>.json`` next to the chunks.
``queries`` Embed every benchmark query one at a time (batch 1, as the API would), after 5
            warm-up queries; saves the vectors and the per-query latency.

Every output records the hardware profile, the thread setting and the process peak memory.

    uv run --no-project --python 3.12 --with onnxruntime==1.32.0 --with tokenizers==0.23.3 \
        --with numpy==2.5.5 --with psutil==7.2.2 --with PyStemmer==3.2.1 \
        python spikes/embedding-retrieval/embed.py index --model e5-small-fp32 --config labels
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
from common import (
    BENCH_DIR,
    INDEX_DIR,
    KINDS,
    MODELS,
    SEED,
    ModelSpec,
    by_kind,
    dense_text,
    hardware_profile,
    load_corpus,
    model_dir,
    percentile,
    write_json,
)

BATCH = 32
CHUNK = 1024
STRATA = 16  # speed sample: 16 batches of 32 = 512 documents
BENCH_FILES = ("q_occ", "q_skill_alt", "q_skill_cv")


class Encoder:
    def __init__(self, spec: ModelSpec, threads: int) -> None:
        import onnxruntime as ort
        import psutil
        from tokenizers import Tokenizer

        self.spec = spec
        base = model_dir(spec)
        self.tok = Tokenizer.from_file(str(base / "onnx/tokenizer.json"))
        self.tok.no_padding()
        self.tok.enable_truncation(max_length=spec.max_len)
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

    def lengths(self, texts: list[str]) -> list[int]:
        return [len(e.ids) for e in self.tok.encode_batch(texts)]

    def encode(self, texts: list[str]) -> tuple[np.ndarray, int]:
        """L2-normalised embeddings and the number of real (non-pad) tokens."""
        enc = self.tok.encode_batch(texts)
        width = max(len(e.ids) for e in enc)
        ids = np.zeros((len(enc), width), dtype=np.int64)
        mask = np.zeros((len(enc), width), dtype=np.int64)
        for i, e in enumerate(enc):
            ids[i, : len(e.ids)] = e.ids
            mask[i, : len(e.ids)] = 1
        feed = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self.inputs:
            feed["token_type_ids"] = np.zeros_like(ids)
        hidden = self.sess.run([self.output], {k: v for k, v in feed.items() if k in self.inputs})[
            0
        ]
        if self.spec.pooling == "cls":
            vec = hidden[:, 0, :]
        else:
            m = mask[:, :, None].astype(np.float32)
            vec = (hidden * m).sum(axis=1) / np.maximum(m.sum(axis=1), 1e-9)
        vec = vec / np.linalg.norm(vec, axis=1, keepdims=True)
        return vec.astype(np.float32), int(mask.sum())


def documents(config: str, variant: str) -> tuple[list[str], list[str]]:
    """Global document order: occupations by URI, then skills by URI."""
    kinds = by_kind(load_corpus())
    uris, texts = [], []
    for kind in KINDS:
        for rec in kinds[kind]:
            uris.append(rec["uri"])
            texts.append(dense_text(rec, config, variant))
    return uris, texts


def peak_mb() -> float:
    import psutil

    mem = psutil.Process().memory_info()
    return round(getattr(mem, "peak_wset", mem.rss) / 2**20, 1)


def out_dir(model: str, variant: str, config: str) -> Path:
    return INDEX_DIR / model / f"{variant}-{config}"


def run_index(args: argparse.Namespace) -> int:
    spec = MODELS[args.model]
    uris, texts = documents(args.config, args.variant)
    uri_digest = hashlib.sha256("\n".join(uris).encode()).hexdigest()
    prefixed = [spec.passage_prefix + t for t in texts]
    digest = hashlib.sha256("\n\x00".join(prefixed).encode()).hexdigest()
    target = out_dir(args.model, args.variant, args.config)
    target.mkdir(parents=True, exist_ok=True)
    meta_path = target / "meta.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta["text_sha256"] != digest:
            print("document texts changed since the cached run; delete", target, file=sys.stderr)
            return 1
    else:
        meta = {"text_sha256": digest, "uri_sha256": uri_digest, "runs": []}
    enc = Encoder(spec, args.threads)
    lens = enc.lengths(prefixed)
    order = sorted(range(len(texts)), key=lambda i: (lens[i], i))
    chunks = [order[i : i + CHUNK] for i in range(0, len(order), CHUNK)]
    meta.update(
        {
            "model": args.model,
            "repo": spec.repo,
            "revision": spec.revision,
            "onnx_file": spec.onnx_file,
            "config": args.config,
            "variant": args.variant,
            "docs": len(texts),
            "chunks": len(chunks),
            "batch": BATCH,
            "tokens_total": int(sum(lens)),
            "tokens_mean": round(float(np.mean(lens)), 1),
            "truncated_docs": int(sum(n >= spec.max_len for n in lens)),
        }
    )
    started = time.perf_counter()
    run = {"threads": args.threads, "chunks_done": [], "seconds": 0.0, "docs": 0, "tokens": 0}
    for c, idx in enumerate(chunks):
        path = target / f"chunk_{c:04d}.npz"
        if path.exists():
            continue
        if args.max_seconds and time.perf_counter() - started > args.max_seconds:
            print(f"stopping after {args.max_seconds}s (resumable)")
            break
        t0 = time.perf_counter()
        vecs, ntok = [], 0
        for b in range(0, len(idx), BATCH):
            v, n = enc.encode([prefixed[i] for i in idx[b : b + BATCH]])
            vecs.append(v)
            ntok += n
        secs = time.perf_counter() - t0
        tmp = path.with_suffix(".tmp.npz")
        np.savez(tmp, idx=np.asarray(idx, dtype=np.int32), vec=np.concatenate(vecs))
        tmp.replace(path)
        run["chunks_done"].append(c)
        run["seconds"] += secs
        run["docs"] += len(idx)
        run["tokens"] += ntok
        print(
            f"chunk {c + 1}/{len(chunks)}: {len(idx)} docs in {secs:.1f}s "
            f"({len(idx) / secs:.1f} docs/s, max len {lens[idx[-1]]})",
            flush=True,
        )
    run["peak_mb"] = peak_mb()
    run["rss_after_load_mb"] = round(enc.rss_after_load_mb, 1)
    run["load_s"] = round(enc.load_s, 2)
    run["hardware"] = hardware_profile(args.threads)
    meta["runs"].append(run)
    done = sorted(
        int(p.stem.split("_")[1]) for p in target.glob("chunk_*.npz") if ".tmp" not in p.name
    )
    meta["complete"] = len(done) == len(chunks)
    secs = sum(r["seconds"] for r in meta["runs"])
    ndocs = sum(r["docs"] for r in meta["runs"])
    meta["embed_seconds_total"] = round(secs, 1)
    meta["docs_per_s"] = round(ndocs / secs, 2) if secs else None
    write_json(meta_path, meta)
    print(
        f"{args.model} {args.variant}-{args.config}: {len(done)}/{len(chunks)} chunks, "
        f"{meta['docs_per_s']} docs/s, peak {run['peak_mb']} MB"
    )
    return 0 if meta["complete"] else 3


def run_sample(args: argparse.Namespace) -> int:
    """Estimate the full build from a stratified sample of the build's own batches.

    The full build embeds length-sorted batches of 32. Random documents batched together carry
    far more padding than those batches, so they overestimate the build time (measured: +37 %
    for e5-small). Instead: sort every document by length exactly as ``index`` does, cut the
    order into 16 equal strata of batches, time one random batch per stratum (seed fixed), and
    estimate the build as the sum over strata of (batch time x batches in the stratum).
    """
    import random

    spec = MODELS[args.model]
    _, texts = documents(args.config, args.variant)
    prefixed = [spec.passage_prefix + t for t in texts]
    enc = Encoder(spec, args.threads)
    lens_all = enc.lengths(prefixed)
    order = sorted(range(len(texts)), key=lambda i: (lens_all[i], i))
    batches = [order[i : i + BATCH] for i in range(0, len(order), BATCH)]
    strata = [
        batches[s * len(batches) // STRATA : (s + 1) * len(batches) // STRATA]
        for s in range(STRATA)
    ]
    rng = random.Random(SEED)
    picks = [rng.randrange(len(st)) for st in strata]
    warm = strata[STRATA // 2][(picks[STRATA // 2] + 1) % len(strata[STRATA // 2])]
    enc.encode([prefixed[i] for i in warm])
    est, secs, ndocs, ntok = 0.0, 0.0, 0, 0
    per_batch = []
    for st, k in zip(strata, picks, strict=True):
        batch = st[k]
        t0 = time.perf_counter()
        _, n = enc.encode([prefixed[i] for i in batch])
        dt = time.perf_counter() - t0
        per_batch.append(round(dt, 3))
        est += dt * len(st)
        secs += dt
        ndocs += len(batch)
        ntok += n
    full_tokens = int(sum(lens_all))
    res = {
        "model": args.model,
        "config": args.config,
        "variant": args.variant,
        "method": f"stratified: 1 random length-sorted batch of {BATCH} from each of "
        f"{STRATA} strata",
        "sample_docs": ndocs,
        "batch": BATCH,
        "seconds": round(secs, 2),
        "batch_seconds": per_batch,
        "docs_per_s": round(len(texts) / est, 2),
        "tokens_per_s": round(full_tokens / est, 1),
        "corpus_docs": len(texts),
        "corpus_tokens_mean": round(full_tokens / len(texts), 1),
        "full_build_min_by_tokens": round(est / 60, 1),  # name kept for evaluate.py
        "load_s": round(enc.load_s, 2),
        "rss_after_load_mb": round(enc.rss_after_load_mb, 1),
        "peak_mb": peak_mb(),
        "hardware": hardware_profile(args.threads),
    }
    path = INDEX_DIR / args.model / f"speed-{args.variant}-{args.config}-t{args.threads}.json"
    write_json(path, res)
    print(json.dumps({k: v for k, v in res.items() if k not in ("hardware", "batch_seconds")}))
    return 0


def run_queries(args: argparse.Namespace) -> int:
    spec = MODELS[args.model]
    enc = Encoder(spec, args.threads)
    texts: list[str] = []
    for name in BENCH_FILES:
        bench = json.loads((BENCH_DIR / f"{name}.json").read_text(encoding="utf-8"))
        texts += [it["text"] for it in bench["items"]]
    for t in texts[:5]:
        enc.encode([spec.query_prefix + t])
    vecs, lat = [], []
    for t in texts:
        t0 = time.perf_counter()
        v, _ = enc.encode([spec.query_prefix + t])
        lat.append(time.perf_counter() - t0)
        vecs.append(v[0])
    path = INDEX_DIR / args.model / "queries.npz"
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez(path, vec=np.stack(vecs), latency_s=np.asarray(lat), texts=np.asarray(texts))
    res = {
        "model": args.model,
        "queries": len(texts),
        "p50_ms": round(1000 * percentile(lat, 50), 1),
        "p95_ms": round(1000 * percentile(lat, 95), 1),
        "load_s": round(enc.load_s, 2),
        "rss_after_load_mb": round(enc.rss_after_load_mb, 1),
        "peak_mb": peak_mb(),
        "hardware": hardware_profile(args.threads),
    }
    write_json(INDEX_DIR / args.model / f"queries-t{args.threads}.json", res)
    print(json.dumps({k: v for k, v in res.items() if k != "hardware"}))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("mode", choices=["index", "sample", "queries"])
    ap.add_argument("--model", required=True, choices=sorted(MODELS))
    ap.add_argument("--config", default="labels_desc", choices=["labels", "labels_desc"])
    ap.add_argument("--variant", default="bench", choices=["bench", "prod"])
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--max-seconds", type=float, default=0.0)
    args = ap.parse_args()
    run: dict[str, Any] = {"index": run_index, "sample": run_sample, "queries": run_queries}
    return int(run[args.mode](args))


if __name__ == "__main__":
    sys.exit(main())
