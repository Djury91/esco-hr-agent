"""The hybrid retriever: two BM25 lists and an exact dense list, fused (DESIGN 6.1, 10.2; ADR-004).

`HybridRetriever` is the real `Retriever` of the RAG subgraph. For one search it builds three
ranked lists of at most `list_depth` URIs (BM25 over the Hungarian text, BM25 over the English
text, exact cosine over the vectors), fuses them with the fitted weighted RRF of its kind, keeps
the best `limit` and gives each of them its dense cosine.

The cosine is the true cosine of the stored vector (STATUS Q39). A hit that is in the dense list
has the score Qdrant computed; a hit that came from BM25 only has it computed here from its stored
vector. `tau_low` was fitted on exactly these cosines, so a hit never goes without one.

Fail closed: every failure of a part (Qdrant, the embedder, an index that does not fit the
catalogue, a collection with holes) is a `ToolUnavailable`; any other exception would stop the run
without an answer. A hole would be invisible otherwise (the dense list is one candidate shorter and
the rest looks normal), so the points are checked twice: the first search of a kind compares every
stored URI with the catalogue (`check_points`, about half a second), and every search checks that
the dense list is as long as an exact search must make it. What stays unseen: points deleted on the
server after the first check, if no hit needs them and at least `list_depth` candidates are left.
Nothing a user wrote goes into a reason. A search that cannot be asked (an empty Hungarian text, an
empty filter, `limit < 1`) answers with no hits and calls nothing.

The blocking parts (embedding, BM25, Qdrant) run in a worker thread, so one slow query does not
stop the event loop. After `__init__` only the set of checked kinds changes, and it only grows (a
race repeats the check), so one instance serves any number of concurrent searches.
"""

import asyncio
from collections.abc import Collection, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import get_args

import numpy as np

from esco_hr_agent.config import RagConstants
from esco_hr_agent.esco.models import Kind
from esco_hr_agent.retrieval.base import Hit, QueryVariants, RetrievalOutput, ToolUnavailable
from esco_hr_agent.retrieval.bm25 import Bm25Index, IndexFileError
from esco_hr_agent.retrieval.embedder import Embedder, Vectors
from esco_hr_agent.retrieval.fusion import fuse
from esco_hr_agent.retrieval.vector_store import VectorStore, VectorStoreError

_BM25 = "bm25"
_INDEX = "index"
_EMBEDDER = "embedder"
_QDRANT = "qdrant"


@dataclass(frozen=True, slots=True)
class LexicalIndexes:
    """The Hungarian and the English BM25 index of one kind."""

    hu: Bm25Index
    en: Bm25Index


def load_lexical_indexes(hu_path: Path, en_path: Path) -> LexicalIndexes:
    """Load the two index files of one kind; a missing or damaged one is `ToolUnavailable`."""
    try:
        return LexicalIndexes(Bm25Index.load(hu_path, "hu"), Bm25Index.load(en_path, "en"))
    except IndexFileError as error:
        raise ToolUnavailable(_BM25, str(error)) from error


@contextmanager
def _unavailable(tool: str) -> Iterator[None]:
    """Turn any failure of one part into `ToolUnavailable`; the reason names the error type only."""
    try:
        yield
    except ToolUnavailable:
        raise
    except VectorStoreError as error:
        raise ToolUnavailable(tool, str(error)) from error
    except Exception as error:
        raise ToolUnavailable(tool, f"{type(error).__name__} hiba") from error


def cosine(left: Vectors, right: Vectors) -> float:
    """The cosine of two vectors, computed in double precision; zero vectors have none."""
    a, b = np.asarray(left, dtype=np.float64), np.asarray(right, dtype=np.float64)
    norm = float(np.linalg.norm(a) * np.linalg.norm(b))
    if norm == 0.0:
        raise ValueError("Nulla vektornak nincs koszinusza.")
    return float(a @ b) / norm


class HybridRetriever:
    """The `Retriever` over the BM25 indexes and the Qdrant collection of one release.

    `catalogue_uris` are the URIs of the catalogue per kind. The BM25 indexes of a kind must hold
    exactly these (the Hungarian and the English one alike); if they do not, that kind answers
    `ToolUnavailable` (`unavailable_reason` tells why, so a readiness check can ask without a
    search). Qdrant points outside this set (a concept that left the snapshot) are ignored; points
    inside it that are missing make a search that needs them `ToolUnavailable`.
    """

    def __init__(
        self,
        *,
        store: VectorStore,
        embedder: Embedder,
        lexical: Mapping[Kind, LexicalIndexes],
        catalogue_uris: Mapping[Kind, Collection[str]],
        rag: RagConstants,
    ) -> None:
        self._store = store
        self._embedder = embedder
        self._lexical = dict(lexical)
        self._uris = {kind: frozenset(catalogue_uris.get(kind, ())) for kind in get_args(Kind)}
        self._rag = rag
        self._reasons = {kind: self._problem(kind) for kind in get_args(Kind)}
        self._checked: frozenset[Kind] = frozenset()

    def unavailable_reason(self, kind: Kind) -> str | None:
        """Why searches of this kind cannot be answered whatever Qdrant does, or `None`."""
        return self._reasons[kind]

    def check_points(self, kind: Kind) -> None:
        """Raise `ToolUnavailable` unless every concept of the kind has a point in Qdrant.

        The first search does this by itself; a readiness check can call it earlier. A check that
        passed is not repeated, one that failed is.
        """
        if kind in self._checked:
            return
        with _unavailable(_QDRANT):
            missing = self._uris[kind] - self._store.stored_hashes().keys()
            if missing:
                raise VectorStoreError(
                    f"A gyűjtemény hiányos: {len(missing)} {kind} pontja nincs meg, "
                    f"például {min(missing)}"
                )
        self._checked |= {kind}

    async def retrieve(
        self,
        variants: QueryVariants,
        kind: Kind,
        filter_uris: Collection[str] | None,
        limit: int,
    ) -> RetrievalOutput:
        """The fused hits of one search, best first, at most `limit` (see the module text)."""
        allowed = None if filter_uris is None else frozenset(filter_uris)
        return await asyncio.to_thread(self._retrieve, variants, kind, allowed, limit)

    def _problem(self, kind: Kind) -> str | None:
        indexes = self._lexical.get(kind)
        if indexes is None:
            return f"Nincs BM25-index a(z) {kind} fajtához."
        if self._embedder.dim != self._store.dim:
            return "A beágyazó és a Qdrant-gyűjtemény dimenziója nem egyezik."
        known = self._uris[kind]
        for index in (indexes.hu, indexes.en):
            if frozenset(index.uris) != known or len(index.uris) != len(known):
                return (
                    f"A {index.lang} BM25-index URI-jai nem egyeznek a katalógus {kind} URI-jaival."
                )
        return None

    def _retrieve(
        self, variants: QueryVariants, kind: Kind, allowed: frozenset[str] | None, limit: int
    ) -> RetrievalOutput:
        reason = self._reasons[kind]
        if reason is not None:
            raise ToolUnavailable(_INDEX, reason)
        within = allowed if allowed is None else allowed & self._uris[kind]
        if limit < 1 or not variants.hu.strip() or (within is not None and not within):
            return RetrievalOutput(hits=())
        depth = self._rag.list_depth
        indexes = self._lexical[kind]
        with _unavailable(_BM25):
            bm25_hu = [uri for uri, _ in indexes.hu.search(variants.hu, depth, within)]
            bm25_en = [uri for uri, _ in indexes.en.search(variants.en, depth, within)]
        query, dense = self._dense(variants.hu, kind, within, depth)
        fused = fuse(bm25_hu, bm25_en, [uri for uri, _ in dense], kind, self._rag)[:limit]
        cosines = dict(dense)
        self._add_missing_cosines(query, [hit.uri for hit in fused], cosines)
        return RetrievalOutput(
            hits=tuple(
                Hit(
                    uri=hit.uri,
                    rrf_score=hit.score,
                    dense_cos=cosines[hit.uri],
                    rank_bm25_hu=hit.ranks[0],
                    rank_bm25_en=hit.ranks[1],
                    rank_dense=hit.ranks[2],
                )
                for hit in fused
            )
        )

    def _dense(
        self, text: str, kind: Kind, within: frozenset[str] | None, depth: int
    ) -> tuple[Vectors, list[tuple[str, float]]]:
        """The query vector and the dense list, without points the catalogue does not know."""
        with _unavailable(_EMBEDDER):
            query = self._embedder.embed_queries([text])[0]
        self.check_points(kind)
        expected = min(depth, len(self._uris[kind] if within is None else within))
        with _unavailable(_QDRANT):
            found = self._store.search(query, kind, within, depth)
            if len(found) < expected:
                raise VectorStoreError(
                    f"A gyűjtemény hiányos: {expected} {kind} helyett {len(found)} jött vissza"
                )
        known = self._uris[kind]
        return query, [(uri, score) for uri, score in found if uri in known]

    def _add_missing_cosines(
        self, query: Vectors, uris: list[str], cosines: dict[str, float]
    ) -> None:
        """Fill in the cosine of every hit that the dense list did not hold (STATUS Q39)."""
        missing = [uri for uri in uris if uri not in cosines]
        if not missing:
            return
        with _unavailable(_QDRANT):
            stored = self._store.vectors(missing)
            for uri in missing:
                if uri not in stored:
                    raise VectorStoreError(f"A gyűjtemény hiányos, nincs pont ehhez: {uri}")
                cosines[uri] = cosine(query, stored[uri])
