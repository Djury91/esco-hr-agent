"""The lexical index: BM25 over one kind and one language (DESIGN 6.1, 6.3, 10.2 step 6, ADR-004).

One `Bm25Index` holds the documents of one kind in one language (`hu`: Snowball `hungarian`,
`en`: `english`), so the term statistics are per kind, as they were when the fusion constants were
fitted (R1). The documents are kept in URI order, so a tie in the score is always settled by the
URI and the order is the same on every machine.

A hit is a document that shares at least one stemmed token with the query. A document with a zero
score is no hit and never gets a rank: the fusion constants were fitted on lists built this way.

An index file is one NumPy archive (arrays and JSON text, no pickle), so loading a file never
executes code. A file that is missing, damaged or of another language raises `IndexFileError`.
"""

import io
import os
import re
import tempfile
import unicodedata
import zipfile
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from threading import Lock
from typing import Literal, Self, get_args

import bm25s
import numpy as np
import numpy.typing as npt
import Stemmer
from pydantic import BaseModel, ConfigDict

from esco_hr_agent.esco.models import Occupation, Skill
from esco_hr_agent.retrieval.documents import bm25_en_text, bm25_hu_text

Lang = Literal["hu", "en"]

_FORMAT = 1
# The bm25s defaults (Lucene BM25), written out because the fitted constants depend on them.
_K1 = 1.5
_B = 0.75
_STEMMER_NAMES: dict[Lang, str] = {"hu": "hungarian", "en": "english"}
_TOKEN = re.compile(r"\w{2,}")
_SOFT_HYPHEN = "\u00ad"

# Short function-word lists, as in the measured spikes (IDF handles the rest); bm25s ships none
# for Hungarian. Written as text because 90 quoted words would fill the page.
_STOP_WORDS_HU = (
    "a az egy és vagy is nem hogy de ha mint már még meg el ki be fel le át ide oda van volt "
    "lesz lehet kell ez azt ezt azok ezek amely amelyek aki akik ami amik által során után "
    "előtt között alatt felett mellett szerint valamint illetve stb pl ill más egyéb minden "
    "több sok"
)
_STOP_WORDS_EN = (
    "a an the and or of to in on for with by as at from is are be this that these those it "
    "its into such other etc"
)
_STOP_WORDS: dict[Lang, frozenset[str]] = {
    "hu": frozenset(_STOP_WORDS_HU.split()),
    "en": frozenset(_STOP_WORDS_EN.split()),
}


class IndexFileError(Exception):
    """An index file is missing, damaged or of another language; the message is for the operator."""


class Tokenizer:
    """Lower-case words of two or more characters, without stop words, as Snowball stems.

    `\\w` does not match the non-breaking hyphen (U+2011) nor the plain one, so a label written
    with either gives the same tokens. Pasted text may hold decomposed accents or soft hyphens,
    which `\\w` would cut a word at, so both are undone first (the catalogue has neither).

    Safe to share between threads: a PyStemmer instance "must not be called concurrently", so a
    lock lets one thread at a time use it (stemming a query takes microseconds).

    `stem=False` keeps the words as they are (the `stemming_off` ablation of T-42); everything
    else (case, stop words, hyphens) stays the product's.
    """

    def __init__(self, lang: Lang, *, stem: bool = True) -> None:
        _check_lang(lang)
        self._stop_words = _STOP_WORDS[lang]
        self._stemmer = Stemmer.Stemmer(_STEMMER_NAMES[lang]) if stem else None
        self._stemmer_lock = Lock()

    def __call__(self, text: str) -> list[str]:
        clean = unicodedata.normalize("NFC", text).replace(_SOFT_HYPHEN, "").lower()
        words = [word for word in _TOKEN.findall(clean) if word not in self._stop_words]
        if self._stemmer is None:
            return words
        with self._stemmer_lock:
            return list(self._stemmer.stemWords(words))


class _Meta(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    format: int
    lang: Lang
    uris: list[str]
    vocab: dict[str, int]


@dataclass(frozen=True, slots=True)
class _Csc:
    """The BM25 scores as a compressed sparse column matrix: documents x vocabulary."""

    vocab: dict[str, int]
    data: npt.NDArray[np.float32]
    indices: npt.NDArray[np.integer]
    indptr: npt.NDArray[np.integer]


class Bm25Index:
    """A BM25 index over documents of one kind in one language.

    Ownership: `save` replaces the file atomically (the new content is written under a temporary
    name in the same folder, then renamed), so an interrupted save never leaves a half-written
    file at `path`; it can only leave a `.<name>.*.tmp` file, which is safe to delete. The caller
    (T-13) owns everything around that: where the file lives, that the Hungarian and the English
    file belong to the same catalogue release, and which temporary files to clean up.
    """

    def __init__(self, lang: Lang, uris: tuple[str, ...], csc: _Csc, *, stem: bool = True) -> None:
        self._lang = lang
        self._uris = uris
        self._position = {uri: position for position, uri in enumerate(uris)}
        self._csc = csc
        self._stem = stem
        self._tokenizer = Tokenizer(lang, stem=stem)
        self._model = _scorer(csc, len(uris))

    @property
    def lang(self) -> Lang:
        return self._lang

    @property
    def uris(self) -> tuple[str, ...]:
        """The URIs of the indexed documents, in the fixed (sorted) document order."""
        return self._uris

    @classmethod
    def build(cls, records: Iterable[Occupation | Skill], lang: Lang, *, stem: bool = True) -> Self:
        """Index the records of one kind; a duplicate URI is an error, no records is fine.

        `stem=False` builds the index of the `stemming_off` ablation: documents and queries keep
        their words unstemmed. Such an index lives in memory only: `save` refuses it.
        """
        _check_lang(lang)
        text_of = bm25_hu_text if lang == "hu" else bm25_en_text
        ordered = sorted(records, key=lambda record: record.uri)
        uris = tuple(record.uri for record in ordered)
        if len(set(uris)) != len(uris):
            raise ValueError("Egy URI kétszer szerepel az indexelendő rekordok között.")
        tokenizer = Tokenizer(lang, stem=stem)
        documents = [tokenizer(text_of(record)) for record in ordered]
        return cls(lang, uris, _score_matrix(documents), stem=stem)

    def search(
        self, query: str, k: int, within: Collection[str] | None = None
    ) -> list[tuple[str, float]]:
        """The best `k` documents with a positive score, best first, ties by URI.

        With `within`, only those URIs can come back; the term statistics stay those of the whole
        index. An empty query, an empty index or no known word gives an empty list.
        """
        tokens = self._tokenizer(query)
        if k <= 0 or not tokens or self._model is None:
            return []
        scores = np.asarray(self._model.get_scores(tokens), dtype=np.float32)
        if within is not None:
            scores = np.where(self._mask(within), scores, np.float32(0))
        candidates = np.flatnonzero(scores > 0)
        # Last key first: the score decides, the document position (= URI order) settles ties.
        order = np.lexsort((candidates, -scores[candidates]))[:k]
        return [(self._uris[i], float(scores[i])) for i in candidates[order]]

    def save(self, path: Path) -> None:
        """Write the index to `path` atomically (see the class docstring for who owns what)."""
        if not self._stem:
            raise ValueError("Szótövezés nélküli BM25-index nem menthető: csak mérőeszköz (T-42).")
        meta = _Meta(format=_FORMAT, lang=self._lang, uris=list(self._uris), vocab=self._csc.vocab)
        buffer = io.BytesIO()
        np.savez(
            buffer,
            data=self._csc.data,
            indices=self._csc.indices,
            indptr=self._csc.indptr,
            meta=np.frombuffer(meta.model_dump_json().encode("utf-8"), dtype=np.uint8),
        )
        _replace_atomically(path, buffer.getvalue())

    @classmethod
    def load(cls, path: Path, lang: Lang) -> Self:
        """Read an index file of language `lang`; raise `IndexFileError` if it cannot be used."""
        _check_lang(lang)
        meta, csc = _read(path)
        if meta.lang != lang:
            raise IndexFileError(
                f"A BM25-indexfájl {meta.lang} nyelvű, de {lang} nyelvű kell: {path}"
            )
        return cls(lang, tuple(meta.uris), csc)

    def _mask(self, within: Collection[str]) -> npt.NDArray[np.bool_]:
        mask = np.zeros(len(self._uris), dtype=np.bool_)
        mask[
            np.array([self._position[u] for u in within if u in self._position], dtype=np.intp)
        ] = True
        return mask


def _check_lang(lang: str) -> None:
    if lang not in get_args(Lang):
        raise ValueError(f"Ismeretlen nyelv: {lang!r}; hu | en")


def _score_matrix(documents: list[list[str]]) -> _Csc:
    """Score the tokenised documents; the vocabulary is sorted, so the result is reproducible."""
    vocab = {token: i for i, token in enumerate(sorted({t for doc in documents for t in doc}))}
    if not vocab:
        return _Csc(
            vocab={},
            data=np.empty(0, dtype=np.float32),
            indices=np.empty(0, dtype=np.int32),
            indptr=np.zeros(1, dtype=np.int64),
        )
    model = bm25s.BM25(k1=_K1, b=_B, method="lucene")
    ids = [[vocab[token] for token in doc] for doc in documents]
    model.index((ids, vocab), create_empty_token=False, show_progress=False)
    scores = model.scores
    return _Csc(vocab, scores["data"], scores["indices"], scores["indptr"])


def _scorer(csc: _Csc, num_docs: int) -> "bm25s.BM25 | None":
    """A bm25s scorer over stored scores; `get_scores` reads only the fields set here."""
    if not csc.vocab:
        return None
    model = bm25s.BM25(k1=_K1, b=_B, method="lucene")
    model.scores = {
        "data": csc.data,
        "indices": csc.indices,
        "indptr": csc.indptr,
        "num_docs": num_docs,
    }
    model.vocab_dict = csc.vocab
    model.nonoccurrence_array = None
    return model


def _read(path: Path) -> tuple[_Meta, _Csc]:
    try:
        with np.load(path, allow_pickle=False) as archive:
            meta = _Meta.model_validate_json(archive["meta"].tobytes())
            csc = _Csc(meta.vocab, archive["data"], archive["indices"], archive["indptr"])
    except FileNotFoundError:
        raise IndexFileError(f"A BM25-indexfájl nem található: {path}") from None
    except (OSError, EOFError, KeyError, ValueError, zipfile.BadZipFile) as error:
        raise IndexFileError(f"A BM25-indexfájl sérült vagy ismeretlen: {path}") from error
    _check_consistent(path, meta, csc)
    return meta, csc


def _check_consistent(path: Path, meta: _Meta, csc: _Csc) -> None:
    """Reject a file whose parts do not fit together, so a search cannot index out of range."""
    uris, vocab_size = meta.uris, len(meta.vocab)
    arrays = (csc.data, csc.indices, csc.indptr)
    problems = [
        meta.format != _FORMAT,
        any(array.ndim != 1 for array in arrays),
        csc.data.dtype.kind != "f" or csc.indices.dtype.kind != "i" or csc.indptr.dtype.kind != "i",
        any(first >= second for first, second in pairwise(uris)),
        sorted(meta.vocab.values()) != list(range(vocab_size)),
    ]
    if not any(problems):
        problems = [
            len(csc.indptr) != vocab_size + 1,
            len(csc.data) != len(csc.indices),
            csc.indptr[0] != 0,
            bool(np.any(np.diff(csc.indptr) < 0)),
            csc.indptr[-1] != len(csc.data),
            bool(len(csc.indices) and (csc.indices.min() < 0 or csc.indices.max() >= len(uris))),
        ]
    if any(problems):
        raise IndexFileError(f"A BM25-indexfájl sérült vagy ismeretlen: {path}")


def _replace_atomically(path: Path, data: bytes) -> None:
    """Write next to the target, flush to disk and rename, so a failure leaves `path` untouched."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
