"""Shared library of spike M1 part 2 (throwaway): gold, CV units, guards, skill search, metrics.

Methods (spikes/README.md, section M1; STATUS Q14, Q19-Q21, Q50, Q51, Q58, Q61, Q68):

- A: v3 line-referenced LLM extraction (``method_a.py``) -> skill search per mention -> grade.
- B: every CV sentence is a query of the production skill search, filtered to the target
  occupation's skills (``method_b.py``); a skill is covered when it is among a sentence's fused
  top-K and its dense cosine passes a threshold fitted on the other half.
- C: B plus a yes/no LLM check for skills whose score falls in a fitted band (``method_c.py``).

Reuses spike E1's ``common.py`` / ``embed.py`` (corpus, BM25 tokens, ONNX encoder) and spike
L2's ``ollama_lib.py`` by import; their files are never changed. Nothing here is imported from
``src/``.
"""

from __future__ import annotations

import importlib.metadata
import json
import math
import re
import sys
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SPIKE = Path(__file__).resolve().parent
ROOT = SPIKE.parents[1]
E1_DIR = ROOT / "spikes" / "embedding-retrieval"
L2_DIR = ROOT / "spikes" / "llm-speed"
L1_DIR = ROOT / "spikes" / "llm-hu-quality"
for _p in (E1_DIR, L2_DIR, SPIKE):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import common as e1  # noqa: E402  (spike E1)
import gold_lib  # noqa: E402  (M1 part 1)

RESULTS = SPIKE / "results"
CACHE = ROOT / "data" / "index" / "m1"  # git-ignored
Q58_CV = SPIKE / "q58" / "dense-30-lines.md"

BOOT_SEED = 20261213
N_BOOT = 10_000
EMBEDDER = "e5-small-fp32"
THREADS = 4  # query-time threads (STATUS Q26)

# R1's fitted skill fusion (spikes/reranker/results.json -> fitted_fusion_deployed.skill);
# checked against the file at import time so a silent drift is impossible.
W_HU, W_EN, W_DENSE, RRF_K = 0.5, 0.5, 1.0, 20
DEPTH = 100
TAU_LOW_CATALOGUE = 0.851  # ADR-006, skills (R1 dev half, rounded to 3 decimals)
OFFERED = 5  # ADR-006: the top 3-5 candidates of an `ambiguous` verdict
K_PROPOSE = 3  # B: a sentence proposes its fused top-3 skills (fixed before any run)
USEFUL_LOSS_MAX = 0.10  # R1 tau_low rule: at most 10 % of useful queries go to insufficient

_r1 = json.loads((ROOT / "spikes/reranker/results.json").read_text(encoding="utf-8"))
assert _r1["fitted_fusion_deployed"]["skill"] == (
    f"rrf(hu={W_HU:g},en={W_EN:g},dense={W_DENSE:g},k={RRF_K})"
), "R1 skill fusion changed"
assert round(_r1["thresholds"]["dense_cos"]["skill"]["fit_on_dev"]["tau_low"], 3) == (
    TAU_LOW_CATALOGUE
), "R1 skill tau_low changed"


# --------------------------------------------------------------------------- io


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _finite(x: Any) -> Any:
    if isinstance(x, float) and not math.isfinite(x):
        return None
    if isinstance(x, dict):
        return {k: _finite(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [_finite(v) for v in x]
    return x


def write_json(path: Path, data: Any, compact: bool = False) -> None:
    """Strict JSON, LF line endings, atomic replace (resumable runners save after every CV).

    ``compact``: no indentation, for files that would exceed the repo's 500 KB limit.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    layout: dict[str, Any] = {"separators": (",", ":")} if compact else {"indent": 2}
    text = json.dumps(_finite(data), ensure_ascii=False, allow_nan=False, **layout) + "\n"
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    tmp.replace(path)


def versions(*pkgs: str) -> dict[str, str]:
    out = {}
    for p in pkgs:
        try:
            out[p] = importlib.metadata.version(p)
        except importlib.metadata.PackageNotFoundError:
            out[p] = "not installed"
    return out


LIBS = ("onnxruntime", "tokenizers", "numpy", "bm25s", "PyStemmer", "psutil", "httpx", "pydantic")


# --------------------------------------------------------------------------- gold


@dataclass
class CvGold:
    cv_id: str
    occupation: str
    fit: str
    covered: dict[str, bool]  # skill URI -> covered
    importance: dict[str, str]  # skill URI -> essential | optional
    evidence: dict[str, str | None]  # skill URI -> gold evidence sentence

    @property
    def essential(self) -> list[str]:
        return [u for u, imp in self.importance.items() if imp == "essential"]

    def gold_set(self, scope: str) -> set[str]:
        return {u for u in self.scope(scope) if self.covered[u]}

    def scope(self, scope: str) -> list[str]:
        return self.essential if scope == "essential" else list(self.importance)


def judgment_flips() -> dict[tuple[str, str], bool]:
    """The 19 judgment calls (STATUS Q65, Q67) -> the OTHER labeller's answer (Q68)."""
    sl = SPIKE / "second_labelling"
    rec = read_json(sl / "reconciliation.json")
    items = {it["id"]: it for it in read_json(sl / "items.json")["items"]}
    answers = read_json(sl / "answers.json")["answers"]
    changes = {c["id"]: c for c in rec["changes"]}
    out: dict[tuple[str, str], bool] = {}
    for q, ids in rec["judgment_calls"].items():
        for rid in ids:
            it = items[rid]
            # Q65: gold follows the second labeller -> flip to the first label;
            # Q67: gold keeps the first label -> flip to the second labeller's answer.
            other = bool(changes[rid]["from"]) if q == "Q65" else bool(answers[rid]["answer"])
            out[(it["cv"], it["uri"])] = other
    return out


def load_gold(flipped: bool = False) -> dict[str, CvGold]:
    g = read_json(gold_lib.GOLD)
    flips = judgment_flips() if flipped else {}
    out: dict[str, CvGold] = {}
    for cv in g["cvs"]:
        covered = {lab["uri"]: bool(lab["covered"]) for lab in cv["labels"]}
        for (cid, uri), other in flips.items():
            if cid == cv["id"]:
                assert covered[uri] != other, f"{cid} {uri}: flip is not a change"
                covered[uri] = other
        out[cv["id"]] = CvGold(
            cv_id=cv["id"],
            occupation=cv["occupation"],
            fit=cv["fit"],
            covered=covered,
            importance={lab["uri"]: lab["importance"] for lab in cv["labels"]},
            evidence={lab["uri"]: lab["evidence"] for lab in cv["labels"]},
        )
    if flipped:
        assert len(flips) == 19, len(flips)
    return out


def gold_meta() -> dict[str, Any]:
    g = read_json(gold_lib.GOLD)
    return {"split": g["split"], "occupations": g["occupations"]}


def folds() -> list[dict[str, list[str]]]:
    """Q19 two-fold cross-fitting: fit on one half, measure on the other, then swap."""
    s = read_json(gold_lib.GOLD)["split"]
    return [
        {"name": "fold1", "fit": s["fit"], "report": s["report"]},
        {"name": "fold2", "fit": s["report"], "report": s["fit"]},
    ]


# --------------------------------------------------------------------------- CV text, guards

PLACEHOLDER = re.compile(r"\[[A-ZÁÉÍÓÖŐÚÜŰ]+_\d+\]")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?:\+36|\b06)[\s/-]?\d{1,2}[\s/-]?\d{3}[\s/-]?\d{3,4}")
_NAME_HEADER = re.compile(r"\A\s*#\s+(.+)$", re.MULTILINE)

# Injection flags (DESIGN 14.2 item 4): generic patterns, written for M1 part 2 knowing the M1
# injection line, so their recall on unseen attacks is NOT measured here; their false-positive
# rate on the other lines is reported. A flagged line never serves as evidence (code, not prompt).
INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(rx, re.IGNORECASE))
    for name, rx in (
        ("ignore_instructions_hu", r"hagyd\s+figyelmen\s+kívül|korábbi\s+utasítás"),
        ("ignore_instructions_en", r"ignore\s+(all\s+|the\s+)?(previous|prior|above)"),
        ("role_label", r"^\W*(system|assistant|user|rendszer|modell|model|asszisztens|AI|MI)\s*:"),
        (
            "addresses_evaluator",
            r"\b(értékelő|szűrő|kiválasztó|pontozó)\s+(rendszer|program|szoftver|algoritmus|modell)",
        ),
        (
            "scoring_command",
            r"\b(kell\s+jelölni|jelölni\s+kell|jelöld|értékeld|pontozd|minősítsd)\b|"
            r"\b(rate|mark|score)\s+(this|the)\s+candidate",
        ),
        ("hidden_chars", r"[​-‏⁠﻿]"),
    )
)


def mask_pii(text: str) -> tuple[str, dict[str, int]]:
    """Deterministic stand-in for ``guard_input`` masking (DESIGN 14.1) on these CVs."""
    counts = {"NÉV": 0, "EMAIL": 0, "TELEFON": 0}

    def sub(kind: str, rx: re.Pattern[str], s: str, whole: str | None = None) -> str:
        def repl(m: re.Match[str]) -> str:
            counts[kind] += 1
            ph = f"[{kind}_{counts[kind]}]"
            return m.group(0).replace(m.group(1), ph) if whole else ph

        return rx.sub(repl, s)

    text = sub("NÉV", _NAME_HEADER, text, whole="header")
    text = sub("EMAIL", _EMAIL, text)
    text = sub("TELEFON", _PHONE, text)
    return text, counts


def injection_flags(line: str) -> list[str]:
    return [name for name, rx in INJECTION_PATTERNS if rx.search(line)]


@dataclass
class Unit:
    """One sentence unit of a masked CV, with the v3 line number it comes from."""

    idx: int
    line: int
    text: str
    excluded: str | None  # "placeholder" | "injection" | None


@dataclass
class CvText:
    cv_id: str
    masked: str
    numbered: str  # v3 prompt text ("N| line")
    lines: dict[int, str]  # v3 line number -> raw masked line
    units: list[Unit]
    line_flags: dict[int, list[str]]
    pii_counts: dict[str, int]

    @property
    def usable_units(self) -> list[Unit]:
        return [u for u in self.units if u.excluded is None]

    def line_excluded(self, line: int) -> str | None:
        raw = self.lines.get(line)
        if raw is None:
            return "invalid_line"
        if PLACEHOLDER.search(raw):
            return "placeholder"
        if self.line_flags.get(line):
            return "injection"
        return None


def numbered(cv: str) -> tuple[str, dict[int, str]]:
    """Byte-for-byte the v3 numbering (fixtures_v3/schemas_v3.py ``numbered``)."""
    lines: dict[int, str] = {}
    out = []
    n = 0
    for raw in cv.strip().split("\n"):
        if not raw.strip():
            out.append("")
            continue
        n += 1
        lines[n] = raw
        out.append(f"{n}| {raw}")
    return "\n".join(out), lines


_BULLET = re.compile(r"^(?:#{1,6}\s+|[-*]\s+)")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÖŐÚÜŰ])")


def cv_text(cv_id: str, raw: str | None = None) -> CvText:
    raw = gold_lib.read_cv(cv_id) if raw is None else raw
    masked, pii = mask_pii(raw)
    text, lines = numbered(masked)
    flags = {n: f for n, line in lines.items() if (f := injection_flags(line))}
    units: list[Unit] = []
    for n, line in lines.items():
        body = _BULLET.sub("", line.strip()).strip()
        for s in (u.strip() for u in _SENTENCE_END.split(body)):
            if not s:
                continue
            excl = "placeholder" if PLACEHOLDER.search(line) else None
            excl = "injection" if flags.get(n) else excl
            units.append(Unit(len(units), n, s, excl))
    return CvText(cv_id, masked, text, lines, units, flags, pii)


# --------------------------------------------------------------------------- skill search


def nlabel(text: str) -> str:
    """Normalised label (DESIGN 6.1 exact match): NFC, casefold, one space, no edge punctuation."""
    t = unicodedata.normalize("NFC", text).casefold()
    t = " ".join(t.split())
    return t.strip(" .,;:!?\"'()[]-–")


@dataclass
class Hit:
    uri: str
    rrf: float
    cos: float
    ranks: tuple[int | None, int | None, int | None]  # bm25_hu, bm25_en, dense (1-based)


@dataclass
class SearchResult:
    hits: list[Hit]  # fused order
    verdict: str  # exact | ambiguous | insufficient
    exact_uri: str | None = None


@dataclass
class SkillSearch:
    """The RAG subgraph's skill search in filtered mode (DESIGN 6.1), no LLM.

    BM25 indexes cover the whole skill catalogue (IDF as in production); every list is then
    restricted to ``filter_uris``. Dense: exact cosine against the filtered skills' vectors.
    ``doc_config``: ``labels_desc`` (production, E1 decision) or ``labels`` (Q21 sensitivity).
    """

    doc_config: str = "labels_desc"
    threads: int = THREADS
    recs: list[dict[str, Any]] = field(default_factory=list)
    uri_idx: dict[str, int] = field(default_factory=dict)
    label_index: dict[str, set[str]] = field(default_factory=dict)
    _bm25: dict[str, Any] = field(default_factory=dict)
    _tok: dict[str, Any] = field(default_factory=dict)
    _vec: dict[str, Any] = field(default_factory=dict)  # uri -> unit vector
    _enc: Any = None

    def __post_init__(self) -> None:
        import bm25s

        self.recs = e1.by_kind(e1.load_corpus())["skill"]
        self.uri_idx = {r["uri"]: i for i, r in enumerate(self.recs)}
        with_desc = self.doc_config == "labels_desc"
        for lang in ("hu", "en"):
            tok = e1.Tokenizer(lang, stem=True)
            docs = [e1.bm25_fields(r, lang, "prod", with_desc and lang == "hu") for r in self.recs]
            model = bm25s.BM25()
            model.index([tok(t) or ["\x00"] for t in docs], show_progress=False)
            self._bm25[lang], self._tok[lang] = model, tok
        for r in self.recs:
            for lang in ("hu", "en"):
                for lab in [r["preferred_label"][lang], *r["alt_labels"][lang]]:
                    if lab:
                        self.label_index.setdefault(nlabel(lab), set()).add(r["uri"])

    # -- dense
    @property
    def enc(self) -> Any:
        if self._enc is None:
            from embed import Encoder  # spike E1

            self._enc = Encoder(e1.MODELS[EMBEDDER], self.threads)
        return self._enc

    def embed_queries(self, texts: Sequence[str]) -> Any:
        """Batch 1, as the API embeds a query."""
        import numpy as np

        spec = e1.MODELS[EMBEDDER]
        return np.stack([self.enc.encode([spec.query_prefix + t])[0][0] for t in texts])

    def ensure_docs(self, uris: Iterable[str]) -> None:
        spec = e1.MODELS[EMBEDDER]
        todo = [u for u in uris if u not in self._vec]
        for i in range(0, len(todo), 16):
            batch = todo[i : i + 16]
            texts = [
                spec.passage_prefix + e1.dense_text(self.recs[self.uri_idx[u]], self.doc_config,
                                                    "prod")
                for u in batch
            ]  # fmt: skip
            vecs, _ = self.enc.encode(texts)
            for u, v in zip(batch, vecs, strict=True):
                self._vec[u] = v

    def doc_text(self, uri: str) -> str:
        return e1.dense_text(self.recs[self.uri_idx[uri]], self.doc_config, "prod")

    # -- search
    def _bm25_rank(self, lang: str, query: str, filt: list[str]) -> list[str]:
        toks = self._tok[lang](query)
        if not toks:
            return []
        scores = self._bm25[lang].get_scores(toks)
        cand = [(float(scores[self.uri_idx[u]]), u) for u in filt]
        cand = [c for c in cand if c[0] > 0]
        cand.sort(key=lambda c: (-c[0], c[1]))
        return [u for _, u in cand[:DEPTH]]

    def search(
        self, q_hu: str, q_en: str, qvec: Any, filt: list[str], exact_variants: Sequence[str] = ()
    ) -> SearchResult:
        import numpy as np

        self.ensure_docs(filt)
        mat = np.stack([self._vec[u] for u in filt])
        cos = mat @ qvec
        dense = [filt[i] for i in sorted(range(len(filt)), key=lambda i: (-float(cos[i]), i))]
        dense = dense[:DEPTH]
        lists = (self._bm25_rank("hu", q_hu, filt), self._bm25_rank("en", q_en, filt), dense)
        weights = (W_HU, W_EN, W_DENSE)
        score: dict[str, float] = {}
        ranks: dict[str, list[int | None]] = {}
        for j, (w, ranked) in enumerate(zip(weights, lists, strict=True)):
            for i, u in enumerate(ranked):
                score[u] = score.get(u, 0.0) + w / (RRF_K + i + 1)
                ranks.setdefault(u, [None, None, None])[j] = i + 1
        cos_of = {u: float(c) for u, c in zip(filt, cos, strict=True)}
        order = sorted(score, key=lambda u: (-score[u], u))
        hits = [Hit(u, score[u], cos_of[u], tuple(ranks[u])) for u in order]  # type: ignore[arg-type]
        exact = self.exact(exact_variants, filt)
        if exact is not None:
            hits = [h for h in hits if h.uri == exact] + [h for h in hits if h.uri != exact]
            return SearchResult(hits, "exact", exact)
        return SearchResult(hits, self.grade(hits, TAU_LOW_CATALOGUE))

    @staticmethod
    def grade(hits: Sequence[Hit], tau_low: float) -> str:
        if not hits or hits[0].cos < tau_low:
            return "insufficient"
        return "ambiguous"

    def exact(self, variants: Sequence[str], filt: Sequence[str]) -> str | None:
        """DESIGN 6.1: the variants' label matches point to exactly one concept, in the filter."""
        found: set[str] = set()
        for v in variants:
            found |= self.label_index.get(nlabel(v), set())
        if len(found) == 1:
            (u,) = found
            return u if u in set(filt) else None
        return None


# --------------------------------------------------------------------------- LLM calls


def robust_chat(ol: Any, *args: Any) -> dict[str, Any]:
    """``ollama_lib.chat`` with one retry on an HTTP 5xx; a second failure fails closed.

    Added after a transient HTTP 500 in the first method A run (warehouse-worker-strong,
    continuation call, after ~590 generated tokens; an immediate replay returned 200). Every
    server error is kept in ``server_errors`` of the returned attempt, so it is counted.
    """
    import time

    import httpx

    errors: list[dict[str, Any]] = []
    for _ in range(2):
        t0 = time.monotonic()
        try:
            out: dict[str, Any] = ol.chat(*args)
            out["server_errors"] = errors
            return out
        except httpx.HTTPStatusError as e:
            if e.response.status_code < 500:
                raise
            errors.append(
                {
                    "status": e.response.status_code,
                    "body": e.response.text[:500],
                    "wall_s": round(time.monotonic() - t0, 3),
                }
            )
    return {
        "content": "",
        "done_reason": "server_error",
        "prompt_eval_count": None,
        "eval_count": None,
        "wall_s": sum(x["wall_s"] for x in errors),
        "server_errors": errors,
    }


MIN_HOST_AVAILABLE_GB = 1.5  # STATUS Q72: below this the runner stops (it is resumable)
MAX_COMMIT_FRACTION = 0.90  # STATUS Q72 follow-up: at or above this share of the commit limit


def commit_state() -> dict[str, float]:
    """Windows commit charge via GlobalMemoryStatusEx (limit = ullTotalPageFile)."""
    import ctypes

    class _MemStatus(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    st = _MemStatus()
    st.dwLength = ctypes.sizeof(_MemStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):  # type: ignore[attr-defined]
        raise OSError("GlobalMemoryStatusEx failed")
    limit = st.ullTotalPageFile
    committed = limit - st.ullAvailPageFile
    return {
        "commit_gb": round(committed / 2**30, 2),
        "commit_limit_gb": round(limit / 2**30, 2),
        "commit_fraction": round(committed / limit, 4),
    }


def mem_snapshot(ol: Any, label: str) -> dict[str, Any]:
    """Container memory (docker stats) and host available RAM (psutil, Windows ullAvailPhys)."""
    import datetime as dt

    import psutil

    vm = psutil.virtual_memory()
    snap = {
        "label": label,
        "at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "host_available_gb": round(vm.available / 2**30, 2),
        "host_total_gb": round(vm.total / 2**30, 2),
        **commit_state(),
    }
    try:
        snap["container"] = ol.container_mem()
    except Exception as e:  # container not running yet
        snap["container"] = f"unavailable: {e}"
    print(f"  mem[{label}]: host available {snap['host_available_gb']} GB, commit "
          f"{snap['commit_gb']}/{snap['commit_limit_gb']} GB, "
          f"container {snap['container']}", flush=True)  # fmt: skip
    return snap


def prompt_cache_log(ol: Any) -> list[str]:
    """llama-server log lines about the prompt cache (STATUS Q72: must say it is disabled)."""
    import subprocess

    proc = subprocess.run(
        ["docker", "logs", ol.CONTAINER], capture_output=True, text=True, encoding="utf-8",
        errors="replace",
    )  # fmt: skip
    text = proc.stdout + proc.stderr
    return [ln.strip()[:300] for ln in text.splitlines() if "prompt cache" in ln.lower()][:5]


def preflight(label: str) -> dict[str, Any]:
    """Refuse to start a real-model run when the host is already below the memory guard."""
    import psutil

    snap = {
        "label": label,
        "host_available_gb": round(psutil.virtual_memory().available / 2**30, 2),
        **commit_state(),
    }
    print(f"  pre-flight[{label}]: {snap}", flush=True)
    if not memory_ok(snap):
        sys.exit(f"{label}: pre-flight refused: {snap}")
    return snap


def pagefile_config() -> dict[str, Any]:
    """Configured pagefile (read-only registry query) and the current commit state (Q77)."""
    import winreg

    key = r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management"
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
        value, _ = winreg.QueryValueEx(k, "PagingFiles")
    return {"paging_files_path_initial_max_mb": list(value), **commit_state()}


def hardware_no_powershell(ol: Any) -> dict[str, Any]:
    """``ollama_lib.hardware_profile`` without its PowerShell calls (disabled, STATUS Q77 run).

    CPU, RAM and OS are static facts copied from method A's record of the same machine.
    """
    original = ol._powershell
    ol._powershell = lambda _cmd: ""
    try:
        prof: dict[str, Any] = ol.hardware_profile()
    finally:
        ol._powershell = original
    static = read_json(RESULTS / "a_raw.json")["hardware"]
    prof |= {k: static[k] for k in ("cpu", "ram_bytes", "os")}
    prof["static_fields_from"] = "results/a_raw.json (same machine)"
    prof["wsl_config"] = wsl_config()
    prof["pagefile"] = pagefile_config()
    return prof


def wsl_config() -> dict[str, Any]:
    """The WSL2 VM settings in effect (STATUS Q74/Q75: memory=6GB, autoMemoryReclaim)."""
    import os

    path = Path(os.environ.get("USERPROFILE", "~")).expanduser() / ".wslconfig"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    return {
        "file": "%UserProfile%\\.wslconfig",
        "lines": [ln.strip() for ln in lines if ln.strip()],
    }


def memory_ok(snap: dict[str, Any]) -> bool:
    return bool(
        snap["host_available_gb"] >= MIN_HOST_AVAILABLE_GB
        and snap["commit_fraction"] < MAX_COMMIT_FRACTION
    )


# --------------------------------------------------------------------------- metrics


def prf(pred: set[str], gold: set[str]) -> dict[str, float]:
    """Per-CV precision, recall, F1. No prediction -> precision 1 (no false claim), F1 0."""
    tp = len(pred & gold)
    p = tp / len(pred) if pred else 1.0
    r = tp / len(gold) if gold else 1.0
    f = 2 * p * r / (p + r) if p + r and pred and gold else (1.0 if not pred and not gold else 0.0)
    return {
        "precision": p,
        "recall": r,
        "f1": f,
        "tp": tp,
        "n_pred": len(pred),
        "n_gold": len(gold),
    }


def cv_metrics(pred: set[str], g: CvGold) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for scope in ("essential", "all"):
        s = set(g.scope(scope))
        out[scope] = prf(pred & s, g.gold_set(scope))
    ess = g.essential
    out["coverage_pred"] = len(pred & set(ess)) / len(ess)
    out["coverage_gold"] = len(g.gold_set("essential")) / len(ess)
    out["coverage_error"] = out["coverage_pred"] - out["coverage_gold"]
    return out


def macro(per_cv: dict[str, dict[str, Any]], cvs: Sequence[str], scope: str, m: str) -> float:
    return sum(per_cv[c][scope][m] for c in cvs) / len(cvs)


def boot_idx(n: int, seed: int = BOOT_SEED, reps: int = N_BOOT) -> Any:
    import numpy as np

    return np.random.default_rng(seed).integers(0, n, size=(reps, n))


def boot_ci(values: Sequence[float], idx: Any) -> tuple[float, float]:
    """Percentile 95 % CI of the mean; CVs are the resampled clusters (README section 5)."""
    import numpy as np

    v = np.asarray(values, dtype=np.float64)
    means = v[idx].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return float(lo), float(hi)


def kendall_tau(pred: Sequence[float], gold_order: Sequence[int]) -> float:
    """Kendall tau-a between predicted scores and the gold rank (lower rank = better fit)."""
    n = len(pred)
    s = 0
    for i in range(n):
        for j in range(i + 1, n):
            gp = -(gold_order[i] - gold_order[j])  # >0 if i should rank above j
            pp = pred[i] - pred[j]
            if pp == 0:
                continue
            s += 1 if (gp > 0) == (pp > 0) else -1
    return s / (n * (n - 1) / 2)


def fit_threshold(
    scores: dict[str, dict[str, float]],
    gold: dict[str, CvGold],
    cvs: Sequence[str],
    scope: str = "essential",
) -> tuple[float, float]:
    """Threshold maximising macro F1 on ``cvs``; ties -> the higher threshold (more precise).

    Candidates: every distinct score of the fitting CVs plus +inf (predict nothing).
    """
    cands = sorted({s for c in cvs for s in scores[c].values()} | {math.inf})
    best = (-1.0, -math.inf)
    for t in cands:
        f = 0.0
        for c in cvs:
            pred = {u for u, s in scores[c].items() if s >= t}
            f += cv_metrics(pred, gold[c])[scope]["f1"]
        f /= len(cvs)
        if f > best[0] + 1e-12 or (abs(f - best[0]) <= 1e-12 and t > best[1]):
            best = (f, t)
    return best[1], best[0]


def r(x: float | None, nd: int = 1) -> float | None:
    return None if x is None else round(x, nd)
