"""T-12 AC-9: the RAG subgraph on the real retriever (BM25, in-memory Qdrant), no `FakeRetriever`.

The embedder is the hash stand-in, so the verdicts here come from the label match of the catalogue
(`exact`, `ambiguous`) or from the weak cosines of unrelated words (`insufficient`); what the test
shows is that the retriever's answers pass the subgraph's own checks (catalogue, kind, filter).
"""

import pytest
from qdrant_client import QdrantClient
from support import esco as fixture
from support.llm import scripted_client
from support.rag import REWRITE, rewrite_json

from esco_hr_agent.config import RagConstants
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.esco.models import Kind
from esco_hr_agent.rag.search import SearchEsco, make_search_esco
from esco_hr_agent.retrieval.bm25 import Bm25Index
from esco_hr_agent.retrieval.documents import dense_text
from esco_hr_agent.retrieval.embedder import HashEmbedder
from esco_hr_agent.retrieval.hybrid import HybridRetriever, LexicalIndexes
from esco_hr_agent.retrieval.vector_store import VectorStore, point_from_record

KINDS: tuple[Kind, ...] = ("occupation", "skill")


def real_retriever() -> HybridRetriever:
    records = fixture.mini_records()
    embedder = HashEmbedder()
    store = VectorStore(QdrantClient(":memory:"), "test_collection")
    store.ensure_collection()
    vectors = embedder.embed_passages([dense_text(r) for r in records])
    store.upsert_if_changed(
        [point_from_record(r, vectors[i], fixture.MINI_RELEASE) for i, r in enumerate(records)]
    )
    lexical = {
        kind: LexicalIndexes(
            Bm25Index.build([r for r in records if r.kind == kind], "hu"),
            Bm25Index.build([r for r in records if r.kind == kind], "en"),
        )
        for kind in KINDS
    }
    return HybridRetriever(
        store=store,
        embedder=embedder,
        lexical=lexical,
        catalogue_uris={kind: [r.uri for r in records if r.kind == kind] for kind in KINDS},
        rag=RagConstants(),
    )


def make_search(catalogue: Catalogue) -> SearchEsco:
    return make_search_esco(
        retriever=real_retriever(),
        catalogue=catalogue,
        llm=scripted_client({}).client,
        rag=RagConstants(),
    )


async def test_an_exact_label_runs_through_the_real_retriever(esco_catalogue: Catalogue) -> None:
    search = make_search(esco_catalogue)

    result = await search("szakács", "occupation")

    assert result.verdict == "exact"
    assert result.exact_label == "szakács"
    assert result.hits[0].uri == fixture.COOK
    assert all(item.cos is not None for item in result.hits)
    assert result.degraded is False
    assert result.attempts == 1


async def test_a_shared_label_is_ambiguous_with_both_concepts_and_real_cosines(
    esco_catalogue: Catalogue,
) -> None:
    search = make_search(esco_catalogue)

    result = await search(fixture.SKILL_SHARED_LABEL, "skill")

    assert result.verdict == "ambiguous"
    uris = [item.uri for item in result.hits]
    assert set(uris[:2]) == {fixture.SKILL_SERVE_CUSTOMERS, fixture.SKILL_INFORM_CUSTOMERS}
    assert len(uris) <= 5
    assert all(item.cos is not None for item in result.hits)


async def test_unrelated_words_are_insufficient_without_a_model_call(
    esco_catalogue: Catalogue,
) -> None:
    scripted = scripted_client({})
    search = make_search_esco(
        retriever=real_retriever(),
        catalogue=esco_catalogue,
        llm=scripted.client,
        rag=RagConstants(),
    )

    result = await search("zzz ismeretlen", "skill")

    assert result.verdict == "insufficient"
    assert result.hits == ()
    assert result.trace.attempts[0].hits
    assert scripted.backend.calls == []


async def test_the_second_occupation_attempt_searches_the_rewritten_words(
    esco_catalogue: Catalogue,
) -> None:
    scripted = scripted_client({REWRITE: [rewrite_json(["pék", "kenyér"], ["baker", "bread"])]})
    search = make_search_esco(
        retriever=real_retriever(),
        catalogue=esco_catalogue,
        llm=scripted.client,
        rag=RagConstants(),
    )

    result = await search("zzz ismeretlen", "occupation")

    assert result.verdict == "insufficient"
    assert result.attempts == 2
    first, second = result.trace.attempts
    assert (first.query.hu, second.query.hu) == ("zzz ismeretlen", "pék kenyér")
    assert second.query.en == "baker bread"


@pytest.mark.parametrize("filtered", [True, False])
async def test_a_filtered_skill_search_stays_inside_the_filter(
    esco_catalogue: Catalogue, filtered: bool
) -> None:
    search = make_search(esco_catalogue)
    allowed = list(fixture.COOK_ESSENTIAL)

    result = await search("konyhai eszközök", "skill", allowed if filtered else None)

    found = {item.uri for item in result.hits} | {
        item.uri for attempt in result.trace.attempts for item in attempt.hits
    }
    assert found
    if filtered:
        assert found <= set(allowed)


async def test_an_empty_filter_gives_no_candidates_through_the_whole_subgraph(
    esco_catalogue: Catalogue,
) -> None:
    search = make_search(esco_catalogue)

    result = await search("konyhai eszközök", "skill", [])

    assert result.verdict == "insufficient"
    assert result.hits == ()
    assert result.trace.attempts[0].hits == ()
