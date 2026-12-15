"""Helpers of the tests of the retrieval evaluation (T-42): a mini index and a scripted retriever.

The mini index is the synthetic ESCO fixture over the in-memory Qdrant and the hash embedder, so
nothing here says anything about retrieval quality: it checks the wiring and the counting. No text
of the eval set or of a benchmark is copied here.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field

from qdrant_client import QdrantClient
from support.esco import MINI_RELEASE, mini_records

from esco_hr_agent.config import RagConstants
from esco_hr_agent.esco.models import Kind, Occupation, Skill
from esco_hr_agent.evaluation.retrieval_eval import (
    LeakCheck,
    Query,
    RetrievalTools,
    RetrieverFactory,
)
from esco_hr_agent.evaluation.variants import VariantRetrievers
from esco_hr_agent.retrieval.base import Hit, QueryVariants, RetrievalOutput
from esco_hr_agent.retrieval.bm25 import Bm25Index
from esco_hr_agent.retrieval.documents import dense_text
from esco_hr_agent.retrieval.embedder import HashEmbedder
from esco_hr_agent.retrieval.hybrid import LexicalIndexes
from esco_hr_agent.retrieval.vector_store import VectorStore, point_from_record

KINDS: tuple[Kind, ...] = ("occupation", "skill")
COLLECTION = "retrieval_eval_test"


def mini_retrievers(deployed: RagConstants | None = None) -> VariantRetrievers:
    """The variant retrievers over the fixture records (5 occupations, 26 skills)."""
    records = mini_records()
    store = VectorStore(QdrantClient(":memory:"), COLLECTION)
    store.ensure_collection()
    vectors = HashEmbedder().embed_passages([dense_text(record) for record in records])
    store.upsert_if_changed(
        [point_from_record(record, vectors[i], MINI_RELEASE) for i, record in enumerate(records)]
    )
    by_kind: dict[Kind, list[Occupation | Skill]] = {
        kind: [record for record in records if record.kind == kind] for kind in KINDS
    }
    return VariantRetrievers(
        store=store,
        embedder=HashEmbedder(),
        stemmed={
            kind: LexicalIndexes(
                Bm25Index.build(by_kind[kind], "hu"), Bm25Index.build(by_kind[kind], "en")
            )
            for kind in KINDS
        },
        records_of=lambda kind: by_kind[kind],
        catalogue_uris={kind: [record.uri for record in by_kind[kind]] for kind in KINDS},
        deployed=deployed or RagConstants(),
    )


def query(
    text: str,
    gold: Sequence[str],
    *,
    number: int = 1,
    set_name: str = "q_test",
    kind: Kind = "occupation",
) -> Query:
    return Query(
        set_name=set_name, id=f"{set_name}{number:02d}", text=text, gold=tuple(gold), kind=kind
    )


@dataclass
class ScriptedRetriever:
    """Answers each query text with a fixed list of URIs, cut at `limit`; remembers the calls."""

    answers: Mapping[str, Sequence[str]]
    calls: list[tuple[str, Kind, int]] = field(default_factory=list)
    variants: list[QueryVariants] = field(default_factory=list)

    async def retrieve(
        self,
        variants: QueryVariants,
        kind: Kind,
        filter_uris: Collection[str] | None,
        limit: int,
    ) -> RetrievalOutput:
        self.calls.append((variants.hu, kind, limit))
        self.variants.append(variants)
        uris = list(self.answers.get(variants.hu, ()))[:limit]
        return RetrievalOutput(
            hits=tuple(
                Hit(uri=uri, rrf_score=1.0 / (i + 1), dense_cos=None) for i, uri in enumerate(uris)
            )
        )


PROFILE = {"cpu": {"model": "test cpu"}, "note": "mock"}


def never_leaks(kind: Kind, text: str) -> bool:
    return False


def mini_tools(
    retrievers: RetrieverFactory | None = None,
    is_leak: LeakCheck = never_leaks,
    deployed: RagConstants | None = None,
) -> RetrievalTools:
    """The tools of a run over the mini index (or over the given retrievers)."""
    chosen = deployed or RagConstants()
    return RetrievalTools(
        retrievers=retrievers or mini_retrievers(chosen),
        is_leak=is_leak,
        release=MINI_RELEASE,
        embedder="test/hash-embedder",
        profile=PROFILE,
        deployed=chosen,
    )
