"""Shared helpers of spike E1 (throwaway): corpus, documents, models, BM25 tokens, metrics.

Nothing here is imported from ``src/``. Paths are relative to the repository root.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import platform
import random
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SPIKE = Path(__file__).resolve().parent
BENCH_DIR = SPIKE / "benchmarks"
SNAPSHOT = ROOT / "spikes/esco-fetch/out/snapshot/esco-v1.2.1-hu-en.jsonl"
SNAPSHOT_GZ_SHA256 = "346f8d6f579dd32175d2a1d8212e565072a7a703808b5aff6e6685f0d44dc2f7"  # E0 §7
MODELS_DIR = ROOT / "data/models"
INDEX_DIR = ROOT / "data/index/e1"
RELEASE = "v1.2.1"
SEED = 20261211
KINDS = ("occupation", "skill")

# Keep every Hugging Face cache on E: (C: is nearly full); set before huggingface_hub loads.
os.environ.setdefault("HF_HOME", str(MODELS_DIR / "hf-home"))
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")


# --------------------------------------------------------------------------- models


@dataclass(frozen=True)
class ModelSpec:
    key: str
    repo: str
    revision: str  # exact commit hash of the Hugging Face repo
    onnx_file: str
    files: dict[str, str]  # repo path -> sha256 (LFS); every file the session needs
    pooling: str  # "mean" (e5) or "cls" (bge-m3)
    query_prefix: str
    passage_prefix: str
    dim: int
    params_m: int  # total parameters, millions (model card)
    max_len: int = 512


_E5S = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
_E5B = "d128750597153bb5987e10b1c3493a34e5a4502a"
_BGE = "5617a9f61b028005a4858fdac845db406aefb181"
_E5S_TOK = {
    "onnx/tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"
}
_E5B_TOK = {
    "onnx/tokenizer.json": "62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626"
}

MODELS: dict[str, ModelSpec] = {
    m.key: m
    for m in (
        ModelSpec(
            "e5-small-fp32",
            "intfloat/multilingual-e5-small",
            _E5S,
            "onnx/model.onnx",
            {
                "onnx/model.onnx": (
                    "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665"
                ),
                **_E5S_TOK,
            },
            "mean",
            "query: ",
            "passage: ",
            384,
            118,
        ),
        ModelSpec(
            "e5-small-qint8",
            "intfloat/multilingual-e5-small",
            _E5S,
            "onnx/model_qint8_avx512_vnni.onnx",
            {
                "onnx/model_qint8_avx512_vnni.onnx": (
                    "dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88"
                ),
                **_E5S_TOK,
            },
            "mean",
            "query: ",
            "passage: ",
            384,
            118,
        ),
        ModelSpec(
            "e5-base-fp32",
            "intfloat/multilingual-e5-base",
            _E5B,
            "onnx/model.onnx",
            {
                "onnx/model.onnx": (
                    "84a4d426f7e87a6bf5bf195f0bae2c4a7d15f675b23ca96f42fab8326d7a77aa"
                ),
                **_E5B_TOK,
            },
            "mean",
            "query: ",
            "passage: ",
            768,
            278,
        ),
        ModelSpec(
            "e5-base-qint8",
            "intfloat/multilingual-e5-base",
            _E5B,
            "onnx/model_qint8_avx512_vnni.onnx",
            {
                "onnx/model_qint8_avx512_vnni.onnx": (
                    "2523551878658b305550d8759443822dbfda9ed9c8012ef2c354ba2c5b9de503"
                ),
                **_E5B_TOK,
            },
            "mean",
            "query: ",
            "passage: ",
            768,
            278,
        ),
        ModelSpec(
            "bge-m3-fp32",
            "BAAI/bge-m3",
            _BGE,
            "onnx/model.onnx",
            {
                "onnx/model.onnx": (
                    "f84251230831afb359ab26d9fd37d5936d4d9bb5d1d5410e66442f630f24435b"
                ),
                "onnx/model.onnx_data": (
                    "1eebfb28493f67bba03ce0ef64bfdc7fc5a3bd9d7493f818bb1d78cd798416b4"
                ),
                "onnx/Constant_7_attr__value": (  # external tensor, not an LFS file
                    "cdf16f72c5d07b36484056e601ed9687f78477e5d85cee85a34f2406b7fb5906"
                ),
                "onnx/tokenizer.json": (
                    "6710678b12670bc442b99edc952c4d996ae309a7020c1fa0096dd245c2faf790"
                ),
            },
            "cls",
            "",
            "",
            1024,
            568,
        ),
    )
}


def model_dir(spec: ModelSpec) -> Path:
    return MODELS_DIR / spec.repo.replace("/", "__") / spec.revision[:12]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# --------------------------------------------------------------------------- corpus


def load_corpus() -> list[dict[str, Any]]:
    """The processed hu+en snapshot of E0, after checking its gzip SHA-256 (E0 §7)."""
    gz = SNAPSHOT.with_name(SNAPSHOT.name + ".gz")
    got = sha256_file(gz)
    if got != SNAPSHOT_GZ_SHA256:
        raise SystemExit(f"snapshot checksum mismatch: {got}")
    raw = gzip.decompress(gz.read_bytes())
    recs = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line]
    counts = {k: sum(r["kind"] == k for r in recs) for k in KINDS}
    if counts != {"occupation": 3039, "skill": 13939}:
        raise SystemExit(f"unexpected record counts: {counts}")
    return recs


def by_kind(recs: Sequence[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Records per kind, sorted by URI (the fixed document order of every index)."""
    out: dict[str, list[dict[str, Any]]] = {k: [] for k in KINDS}
    for r in recs:
        out[r["kind"]].append(r)
    for k in KINDS:
        out[k].sort(key=lambda r: r["uri"])
    return out


def norm(text: str) -> str:
    return " ".join(text.casefold().split())


# --------------------------------------------------------------------------- documents

# Index variants. "bench" removes the hu alternative labels (leakage rule of E1: they are the
# queries); "prod" is the document the application would index (timing of the full build).
INDEX_VARIANTS = ("bench", "prod")
# Dense document configurations (fields, in DESIGN §6.3 order).
DOC_CONFIGS = ("labels", "labels_desc")


def _labels_line(pref: str | None, alts: Iterable[str]) -> str:
    parts = [p for p in [pref, *alts] if p]
    return "; ".join(parts)


def dense_text(rec: dict[str, Any], config: str, variant: str) -> str:
    """Text of one dense document.

    labels:      hu preferred label; hu alternative labels (prod only) / en preferred label;
                 en alternative labels
    labels_desc: the same plus the hu description after the hu labels (DESIGN §6.3).
    Skill type and relations are metadata, not text (they carry no retrieval signal).
    """
    hu_alts = rec["alt_labels"]["hu"] if variant == "prod" else []
    hu = _labels_line(rec["preferred_label"]["hu"], hu_alts)
    en = _labels_line(rec["preferred_label"]["en"], rec["alt_labels"]["en"])
    if config == "labels":
        return f"{hu}\n{en}"
    if config == "labels_desc":
        desc = rec["description"]["hu"] or ""
        return f"{hu}\n{desc}\n{en}".replace("\n\n", "\n")
    raise ValueError(config)


def bm25_fields(rec: dict[str, Any], lang: str, variant: str, with_desc: bool) -> str:
    """Text of one BM25 document in one language (hu or en)."""
    alts = rec["alt_labels"][lang] if (lang == "en" or variant == "prod") else []
    parts = [_labels_line(rec["preferred_label"][lang], alts)]
    if with_desc:
        parts.append(rec["description"][lang] or "")
    return "\n".join(p for p in parts if p)


# --------------------------------------------------------------------------- BM25 tokens

TOKEN_RE = re.compile(r"(?u)\b\w\w+\b")
# Short function-word lists (BM25's IDF handles the rest). Hungarian: none ship with bm25s.
STOP_HU = frozenset(
    [
        "a",
        "az",
        "egy",
        "és",
        "vagy",
        "is",
        "nem",
        "hogy",
        "de",
        "ha",
        "mint",
        "már",
        "még",
        "meg",
        "el",
        "ki",
        "be",
        "fel",
        "le",
        "át",
        "ide",
        "oda",
        "van",
        "volt",
        "lesz",
        "lehet",
        "kell",
        "az",
        "ez",
        "azt",
        "ezt",
        "azok",
        "ezek",
        "amely",
        "amelyek",
        "aki",
        "akik",
        "ami",
        "amik",
        "által",
        "során",
        "után",
        "előtt",
        "között",
        "alatt",
        "felett",
        "mellett",
        "szerint",
        "valamint",
        "illetve",
        "stb",
        "pl",
        "ill",
        "más",
        "egyéb",
        "minden",
        "több",
        "sok",
    ]
)
STOP_EN = frozenset(
    [
        "a",
        "an",
        "the",
        "and",
        "or",
        "of",
        "to",
        "in",
        "on",
        "for",
        "with",
        "by",
        "as",
        "at",
        "from",
        "is",
        "are",
        "be",
        "this",
        "that",
        "these",
        "those",
        "it",
        "its",
        "into",
        "such",
        "other",
        "etc",
    ]
)


class Tokenizer:
    """lower-case, regex words of >= 2 characters, stop words, optional Snowball stemmer."""

    def __init__(self, lang: str, stem: bool) -> None:
        import Stemmer  # PyStemmer

        self.stop = STOP_HU if lang == "hu" else STOP_EN
        self.stemmer = Stemmer.Stemmer("hungarian" if lang == "hu" else "english") if stem else None

    def __call__(self, text: str) -> list[str]:
        words = [w for w in TOKEN_RE.findall(text.lower()) if w not in self.stop]
        if self.stemmer is not None:
            words = self.stemmer.stemWords(words)
        return words


# --------------------------------------------------------------------------- metrics


def first_rank(ranked: Sequence[int], gold: set[int], k: int = 100) -> int | None:
    """1-based rank of the first gold document in the top-k, else None."""
    for i, doc in enumerate(ranked[:k]):
        if doc in gold:
            return i + 1
    return None


def per_query(ranks: Sequence[int | None]) -> dict[str, list[float]]:
    return {
        "hit@1": [1.0 if r is not None and r <= 1 else 0.0 for r in ranks],
        "hit@5": [1.0 if r is not None and r <= 5 else 0.0 for r in ranks],
        "mrr@10": [1.0 / r if r is not None and r <= 10 else 0.0 for r in ranks],
    }


def bootstrap_ci(values: Sequence[float], n: int = 2000, seed: int = SEED) -> tuple[float, float]:
    import numpy as np

    rng = np.random.default_rng(seed)
    v = np.asarray(values, dtype=np.float64)
    idx = rng.integers(0, len(v), size=(n, len(v)))
    means = v[idx].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return float(lo), float(hi)


def summarise(ranks: Sequence[int | None]) -> dict[str, Any]:
    out: dict[str, Any] = {"n": len(ranks)}
    for name, vals in per_query(ranks).items():
        lo, hi = bootstrap_ci(vals)
        out[name] = round(100 * sum(vals) / len(vals), 1)
        out[name + "_ci"] = [round(100 * lo, 1), round(100 * hi, 1)]
    return out


def paired_diff_ci(
    a: Sequence[float], b: Sequence[float], n: int = 2000, seed: int = SEED
) -> dict[str, float]:
    """Mean of a - b (points) with a paired bootstrap 95 % interval."""
    import numpy as np

    rng = np.random.default_rng(seed)
    d = np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)
    idx = rng.integers(0, len(d), size=(n, len(d)))
    means = d[idx].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {
        "diff": round(100 * float(d.mean()), 1),
        "lo": round(100 * float(lo), 1),
        "hi": round(100 * float(hi), 1),
    }


def rrf(
    rankings: Sequence[Sequence[int]],
    k: int = 60,
    depth: int = 100,
    weights: Sequence[float] | None = None,
) -> list[int]:
    """(Weighted) reciprocal rank fusion; ties broken by document index (deterministic)."""
    score: dict[int, float] = {}
    for j, ranked in enumerate(rankings):
        w = 1.0 if weights is None else weights[j]
        for i, doc in enumerate(ranked[:depth]):
            score[doc] = score.get(doc, 0.0) + w / (k + i + 1)
    return [d for d, _ in sorted(score.items(), key=lambda kv: (-kv[1], kv[0]))]


def percentile(values: Sequence[float], q: float) -> float:
    import numpy as np

    return float(np.percentile(np.asarray(values, dtype=np.float64), q))


# --------------------------------------------------------------------------- hardware


def hardware_profile(threads: int | None = None) -> dict[str, Any]:
    import psutil

    prof: dict[str, Any] = {
        "machine": "reference laptop (i7-1165G7, 4C/8T, AVX-512 VNNI), Windows 11, no Docker",
        "cpu": platform.processor(),
        "physical_cores": psutil.cpu_count(logical=False),
        "logical_cores": psutil.cpu_count(logical=True),
        "ram_gb": round(psutil.virtual_memory().total / 2**30, 1),
        "os": platform.platform(),
        "python": platform.python_version(),
    }
    battery = psutil.sensors_battery()
    if battery is not None:
        prof["on_ac_power"] = battery.power_plugged
    try:
        import onnxruntime

        prof["onnxruntime"] = onnxruntime.__version__
    except ImportError:
        pass
    if threads is not None:
        prof["intra_op_num_threads"] = threads
    return prof


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def seeded(seed: int = SEED) -> random.Random:
    return random.Random(seed)
