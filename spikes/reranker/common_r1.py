"""Shared helpers of spike R1 (throwaway): benchmarks, split, reranker specs, cached rankings.

Reuses spike E1's ``common.py`` (corpus loading, BM25 tokens, RRF, bootstrap) by import; E1's
files are never changed. Paths are relative to the repository root. Nothing here is imported from
``src/``.
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SPIKE = Path(__file__).resolve().parent
E1_DIR = SPIKE.parent / "embedding-retrieval"
if str(E1_DIR) not in sys.path:
    sys.path.insert(0, str(E1_DIR))

import common as e1  # noqa: E402  (spike E1's common.py)

ROOT = e1.ROOT
BENCH_DIR = SPIKE / "benchmarks"
E1_BENCH_DIR = e1.BENCH_DIR
INDEX_DIR = ROOT / "data/index/r1"
MODELS_DIR = e1.MODELS_DIR
SPLIT_SEED = 20261213  # dev / held-out split of every benchmark set (STATUS Q19)
BOOT_SEED = e1.SEED

# Benchmark sets: name -> (file, kind). E1 sets are read in place (single source of truth);
# their SHA-256 is recorded in benchmarks/split.json so a change is detected.
SETS: dict[str, tuple[Path, str]] = {
    "q_occ": (E1_BENCH_DIR / "q_occ.json", "occupation"),
    "q_occ_ad": (BENCH_DIR / "q_occ_ad.json", "occupation"),
    "q_skill_alt": (E1_BENCH_DIR / "q_skill_alt.json", "skill"),
    "q_skill_cv": (E1_BENCH_DIR / "q_skill_cv.json", "skill"),
    "q_skill_cv2": (BENCH_DIR / "q_skill_cv2.json", "skill"),
}
# Reported benchmark groups (E1 names kept; "*_all" add the STATUS Q30 sets).
GROUPS: dict[str, tuple[str, ...]] = {
    "q_occ": ("q_occ",),
    "q_occ_ad": ("q_occ_ad",),
    "occ_all": ("q_occ", "q_occ_ad"),
    "q_skill": ("q_skill_alt", "q_skill_cv"),
    "q_skill_cv": ("q_skill_cv",),
    "q_skill_cv2": ("q_skill_cv2",),
    "skill_all": ("q_skill_alt", "q_skill_cv", "q_skill_cv2"),
}
KIND_SETS = {
    "occupation": ("q_occ", "q_occ_ad"),
    "skill": ("q_skill_alt", "q_skill_cv", "q_skill_cv2"),
}
DEPTH = 100  # every list (BM25-hu, BM25-en, dense) is cut at the top-100, as in E1
RERANK_DEPTH = {"occupation": 30, "skill": 10}  # ADR-009 / spikes/README.md R1


def sha256_text(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_queries() -> list[dict[str, Any]]:
    """Every R1 query: set, kind, id, text, gold URIs, split (from benchmarks/split.json)."""
    split = e1.read_json(BENCH_DIR / "split.json")
    out: list[dict[str, Any]] = []
    for name, (path, kind) in SETS.items():
        if sha256_text(path) != split["files"][name]["sha256"]:
            raise SystemExit(f"{path} changed since the split was made; re-run build_bench.py")
        dev = set(split["dev"][name])
        for it in e1.read_json(path)["items"]:
            out.append(
                {
                    "set": name,
                    "kind": kind,
                    "id": it["id"],
                    "text": it["text"],
                    "gold": it["gold"],
                    "split": "dev" if it["id"] in dev else "heldout",
                }
            )
    return out


def query_key(q: dict[str, Any]) -> str:
    return f"{q['set']}/{q['id']}"


# --------------------------------------------------------------------------- rerankers


@dataclass(frozen=True)
class RerankerSpec:
    key: str
    repo: str
    revision: str
    onnx_file: str
    files: dict[str, str]  # repo path -> sha256
    licence: str
    max_len: int = 512


_MM = "1427fd652930e4ba29e8149678df786c240d8825"
_BGE_ONNX = "6f5ff65298512715a1e669753bc754d2bc8f367b"
_MM_TOK = {"tokenizer.json": "62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626"}
_BGE_TOK = {"tokenizer.json": "8bf8afbfd11306bd872018c53bfdf2e160a56f8edbcf49933324404791c148d3"}

RERANKERS: dict[str, RerankerSpec] = {
    s.key: s
    for s in (
        RerankerSpec(
            "mminilm-fp32",
            "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1",
            _MM,
            "onnx/model.onnx",
            {
                "onnx/model.onnx": (
                    "3e9a03ed1e966f7c5288dd4230e3d6a9bf5e3a170a06f1f4241c5bca12c6487c"
                ),
                **_MM_TOK,
            },
            "Apache-2.0",
        ),
        RerankerSpec(
            "mminilm-qint8",
            "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1",
            _MM,
            "onnx/model_qint8_avx512_vnni.onnx",
            {
                "onnx/model_qint8_avx512_vnni.onnx": (
                    "1825907d6c1a9001ff78124780bbde20a614a8c3df3b63409cf3c72c6fe5c8b4"
                ),
                **_MM_TOK,
            },
            "Apache-2.0",
        ),
        RerankerSpec(
            "bge-reranker-fp32",
            "onnx-community/bge-reranker-v2-m3-ONNX",
            _BGE_ONNX,
            "onnx/model.onnx",
            {
                "onnx/model.onnx": (
                    "faae32b124a9d54afb7e89b5e9896e03c18a9552d56d1d6b273a709a83012486"
                ),
                "onnx/model.onnx_data": (
                    "f009aa6c6cf21986fd7e0021fa66b20ccce27abc6900a57c7109c8496811bcbe"
                ),
                **_BGE_TOK,
            },
            "Apache-2.0 (base model BAAI/bge-reranker-v2-m3; conversion repo has no own licence)",
        ),
        RerankerSpec(
            "bge-reranker-int8",
            "onnx-community/bge-reranker-v2-m3-ONNX",
            _BGE_ONNX,
            "onnx/model_quantized.onnx",
            {
                "onnx/model_quantized.onnx": (
                    "912fc1215c2dbff6499700534bd8d31253af01573861abbfc43afd1fab6cce5d"
                ),
                **_BGE_TOK,
            },
            "Apache-2.0 (base model BAAI/bge-reranker-v2-m3; conversion repo has no own licence)",
        ),
    )
}


def reranker_dir(spec: RerankerSpec) -> Path:
    return MODELS_DIR / spec.repo.replace("/", "__") / spec.revision[:12]


# --------------------------------------------------------------------------- documents


def rerank_text(rec: dict[str, Any], doc: str) -> str:
    """Document side of a reranker pair (bench variant: no hu alternative labels).

    full:    the dense ``labels_desc`` document (hu label, hu description, en labels).
    compact: hu preferred label, en preferred label, hu description (no en synonym lists).
    """
    if doc == "full":
        return e1.dense_text(rec, "labels_desc", "bench")
    if doc == "compact":
        hu = rec["preferred_label"]["hu"] or ""
        en = rec["preferred_label"]["en"] or ""
        desc = rec["description"]["hu"] or ""
        return f"{hu} ({en})\n{desc}".strip()
    raise ValueError(doc)


def _finite(x: Any) -> Any:
    """Strict JSON: NaN and +-inf become null (e.g. an infeasible threshold, an empty band)."""
    if isinstance(x, float) and not math.isfinite(x):
        return None
    if isinstance(x, dict):
        return {k: _finite(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [_finite(v) for v in x]
    return x


def write_json(path: Path, data: Any) -> None:
    """Like E1's writer, but strict JSON and LF line endings on every OS."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(_finite(data), ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))
