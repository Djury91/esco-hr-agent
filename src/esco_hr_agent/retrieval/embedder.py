"""The embedder: `intfloat/multilingual-e5-small` as fp32 ONNX, and a model-free stand-in.

DESIGN 6.3, 10.2 step 7, 12.3; ADR-008. `OnnxE5Embedder` runs the pinned model with ONNX Runtime
and the `tokenizers` library (no torch). The fitted constants (`tau_low`, the fusion weights) are
measured on exactly the vectors this class produces, so the steps below are fixed:

1. `query: ` or `passage: ` in front of the text (e5 was trained with them).
2. Unicode NFC and no soft hyphens. The model's own normaliser already folds decomposed accents
   (checked on the real tokenizer), but it keeps a soft hyphen as a token of its own, which would
   change the vector of a text pasted from a PDF. Both steps leave the catalogue texts unchanged.
3. Truncation at 512 tokens, no padding in the tokenizer; each batch is padded to its longest
   text by this class and the padded positions are masked out.
4. Mean pooling over the real tokens, then L2 normalisation, so a dot product is the cosine.

Nothing here can reach the network: the tokenizer and the session load local files, only the CPU
provider is requested, and ONNX Runtime's telemetry switch is turned off before the session opens.

`HashEmbedder` has the same interface and needs no file, so the tests of the index and the
pipeline run anywhere (`LLM_BACKEND=mock` rule: every test works without a model).
"""

import hashlib
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol, Self

import numpy as np
import numpy.typing as npt
import onnxruntime as ort
from tokenizers import Tokenizer

from esco_hr_agent.retrieval.documents import PASSAGE_PREFIX
from esco_hr_agent.retrieval.model_files import (
    E5_SMALL_FP32,
    MODEL_FILE,
    TOKENIZER_FILE,
    ModelFileError,
    model_directory,
)

QUERY_PREFIX = "query: "
DIM = 384
MAX_TOKENS = 512
DEFAULT_BATCH_SIZE = 32
INGEST_THREADS = 8  # the ingest runs alone on the machine (STATUS Q26)
QUERY_THREADS = 4  # the API shares the CPU with the LLM (STATUS Q26)
_SOFT_HYPHEN = "\u00ad"
_WORD = re.compile(r"\w+")
_SUPPORTED_PRECISION = "fp32"

Vectors = npt.NDArray[np.float32]


class Embedder(Protocol):
    """Turns texts into L2-normalised vectors; the prefixes are the embedder's business."""

    @property
    def model_id(self) -> str: ...

    @property
    def revision(self) -> str: ...

    @property
    def precision(self) -> str: ...

    @property
    def dim(self) -> int: ...

    def embed_queries(self, texts: Sequence[str]) -> Vectors:
        """One row per query text, in the given order."""
        ...

    def embed_passages(self, texts: Sequence[str], batch_size: int = DEFAULT_BATCH_SIZE) -> Vectors:
        """One row per document text, in the given order.

        A text that already starts with `passage: ` (as `dense_text` does) gets no second one.
        """
        ...


def _clean(text: str) -> str:
    return unicodedata.normalize("NFC", text).replace(_SOFT_HYPHEN, "")


def _as_query(text: str) -> str:
    return QUERY_PREFIX + _clean(text)


def _as_passage(text: str) -> str:
    return PASSAGE_PREFIX + _clean(text).removeprefix(PASSAGE_PREFIX)


def _check_batch_size(batch_size: int) -> None:
    if batch_size < 1:
        raise ValueError(f"batch_size legalább 1 legyen, nem {batch_size}")


# The ONNX embedder ------------------------------------------------------------------------------


class _Encoding(Protocol):
    @property
    def ids(self) -> list[int]: ...


class _TokenizerLike(Protocol):
    """The few `tokenizers.Tokenizer` methods used, so a test can stand in for it."""

    def no_padding(self) -> None: ...

    def enable_truncation(self, max_length: int) -> Any: ...

    def encode_batch(self, input: list[Any]) -> Sequence[_Encoding]: ...


class _NodeArg(Protocol):
    @property
    def name(self) -> str: ...


class _SessionLike(Protocol):
    """The few `onnxruntime.InferenceSession` methods used, so a test can stand in for it."""

    def get_inputs(self) -> Sequence[_NodeArg]: ...

    def get_outputs(self) -> Sequence[_NodeArg]: ...

    def run(self, output_names: Any, input_feed: Any) -> Sequence[Any]: ...


def session_options(threads: int) -> ort.SessionOptions:
    """Intra-op threads as asked, one inter-op thread, full graph optimisation (as measured)."""
    if threads < 1:
        raise ValueError(f"A szálak száma legalább 1 legyen, nem {threads}")
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    return options


def _check_precision(precision: str) -> None:
    if precision != _SUPPORTED_PRECISION:
        raise ValueError(
            f"Nem támogatott beágyazó pontosság: {precision}; csak {_SUPPORTED_PRECISION} "
            "(a qint8-hoz saját tau_low és saját gyűjtemény kell, STATUS Q40)"
        )


class OnnxE5Embedder:
    """The fp32 `multilingual-e5-small` model on the CPU.

    Thread safety: one instance can be shared by several threads (the API embeds queries from
    several requests at once). `InferenceSession.run` may be called concurrently according to the
    ONNX Runtime documentation; concurrent calls share the session's intra-op pool, so they take
    turns on the CPU rather than run faster. The `tokenizers` documentation says concurrent
    encodes take a read guard. This class keeps no state that changes after `__init__`, and the
    tokenizer is configured only there. A test with the real files embeds from several threads.
    """

    def __init__(
        self, session: _SessionLike, tokenizer: _TokenizerLike, *, precision: str = "fp32"
    ) -> None:
        _check_precision(precision)
        tokenizer.no_padding()
        tokenizer.enable_truncation(max_length=MAX_TOKENS)
        self._session = session
        self._tokenizer = tokenizer
        self._input_names = frozenset(arg.name for arg in session.get_inputs())
        self._output_name = session.get_outputs()[0].name
        self._precision = precision

    @classmethod
    def from_files(cls, data_dir: Path, *, threads: int, precision: str = "fp32") -> Self:
        """Load the model and tokenizer from `<data_dir>/models/...` with `threads` CPU threads.

        Use `INGEST_THREADS` for the ingest and `QUERY_THREADS` for the API. The files are not
        hashed here: call `verify_model_files` first (it is the caller's decision when).
        """
        _check_precision(precision)
        options = session_options(threads)
        folder = model_directory(data_dir, E5_SMALL_FP32)
        for name in (MODEL_FILE, TOKENIZER_FILE):
            if not (folder / name).is_file():
                raise ModelFileError(f"Hiányzik a(z) {name} modellfájl: {folder}")
        ort.disable_telemetry_events()
        session = ort.InferenceSession(
            str(folder / MODEL_FILE), options, providers=["CPUExecutionProvider"]
        )
        tokenizer = Tokenizer.from_file(str(folder / TOKENIZER_FILE))
        return cls(session, tokenizer, precision=precision)

    @property
    def model_id(self) -> str:
        return E5_SMALL_FP32.repo

    @property
    def revision(self) -> str:
        return E5_SMALL_FP32.revision

    @property
    def precision(self) -> str:
        return self._precision

    @property
    def dim(self) -> int:
        return DIM

    def embed_queries(self, texts: Sequence[str]) -> Vectors:
        return self._embed([_as_query(text) for text in texts], DEFAULT_BATCH_SIZE)

    def embed_passages(self, texts: Sequence[str], batch_size: int = DEFAULT_BATCH_SIZE) -> Vectors:
        return self._embed([_as_passage(text) for text in texts], batch_size)

    def _embed(self, texts: list[str], batch_size: int) -> Vectors:
        """Sort by token count (less padding), run in batches, return in the original order."""
        _check_batch_size(batch_size)
        result = np.empty((len(texts), DIM), dtype=np.float32)
        if not texts:
            return result
        ids = [encoding.ids for encoding in self._tokenizer.encode_batch(texts)]
        order = sorted(range(len(ids)), key=lambda i: (len(ids[i]), i))
        for start in range(0, len(order), batch_size):
            chunk = order[start : start + batch_size]
            result[chunk] = self._run([ids[i] for i in chunk])
        return result

    def _run(self, batch: list[list[int]]) -> Vectors:
        width = max(len(row) for row in batch)
        input_ids = np.zeros((len(batch), width), dtype=np.int64)
        mask = np.zeros((len(batch), width), dtype=np.int64)
        for i, row in enumerate(batch):
            input_ids[i, : len(row)] = row
            mask[i, : len(row)] = 1
        feed = {"input_ids": input_ids, "attention_mask": mask}
        if "token_type_ids" in self._input_names:
            feed["token_type_ids"] = np.zeros_like(input_ids)
        hidden = np.asarray(self._session.run([self._output_name], feed)[0], dtype=np.float32)
        return _mean_pool_normalised(hidden, mask)


def _mean_pool_normalised(hidden: Vectors, mask: npt.NDArray[np.int64]) -> Vectors:
    """Mean of the real tokens' hidden states, scaled to length 1."""
    weights = mask[:, :, None].astype(np.float32)
    mean = (hidden * weights).sum(axis=1) / np.maximum(weights.sum(axis=1), 1.0)
    norm = np.maximum(np.linalg.norm(mean, axis=1, keepdims=True), np.float32(1e-12))
    return np.asarray(mean / norm, dtype=np.float32)


# The stand-in for tests -------------------------------------------------------------------------


class HashEmbedder:
    """A bag-of-words embedder from stable hashes: no model, the same vector on every machine.

    Each word adds weight to one coordinate chosen by a BLAKE2 hash (never the built-in `hash`,
    which differs between processes), so two texts with common words have a higher cosine than two
    strangers. The prefixes carry no meaning here: a leading `passage: ` is dropped, the query
    prefix is not needed. It is stateless, so it can be shared between threads. Not for production:
    the vectors say nothing about meaning.
    """

    def __init__(self, dim: int = DIM) -> None:
        if dim < 1:
            raise ValueError(f"A dim legalább 1 legyen, nem {dim}")
        self._dim = dim

    @property
    def model_id(self) -> str:
        return "test/hash-embedder"

    @property
    def revision(self) -> str:
        return "1"

    @property
    def precision(self) -> str:
        return "none"

    @property
    def dim(self) -> int:
        return self._dim

    def embed_queries(self, texts: Sequence[str]) -> Vectors:
        return self._embed([_clean(text) for text in texts])

    def embed_passages(self, texts: Sequence[str], batch_size: int = DEFAULT_BATCH_SIZE) -> Vectors:
        _check_batch_size(batch_size)
        return self._embed([_clean(text).removeprefix(PASSAGE_PREFIX) for text in texts])

    def _embed(self, texts: list[str]) -> Vectors:
        result = np.zeros((len(texts), self._dim), dtype=np.float32)
        for row, text in zip(result, texts, strict=True):
            # A text without words (empty, blank) still maps to a unit vector: the empty word.
            words = Counter(_WORD.findall(text.casefold())) or Counter({"": 1})
            for word, count in words.items():
                row[self._index(word)] += 1.0 + math.log(count)
            row /= np.linalg.norm(row)
        return result

    def _index(self, word: str) -> int:
        digest = hashlib.blake2b(word.encode("utf-8"), digest_size=8).digest()
        return int.from_bytes(digest, "big") % self._dim
