"""T-12 AC-5 to AC-8: the hybrid retriever over the in-memory Qdrant and the mini catalogue.

The embedder is the hash stand-in, so these tests say nothing about retrieval quality (the F4
evaluation and the manual `embed` run do). What they check is the wiring: which text goes to which
list, the filter, the cosines, the limit, the failures and the use from several threads.
"""

import asyncio
import threading
import time
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException
from support.esco import MINI_RELEASE, mini_records

from esco_hr_agent.config import RagConstants
from esco_hr_agent.esco.models import Kind, Occupation, Skill
from esco_hr_agent.retrieval.base import Hit, QueryVariants, Retriever, ToolUnavailable
from esco_hr_agent.retrieval.bm25 import Bm25Index, Lang
from esco_hr_agent.retrieval.documents import dense_text
from esco_hr_agent.retrieval.embedder import HashEmbedder, Vectors
from esco_hr_agent.retrieval.hybrid import (
    HybridRetriever,
    LexicalIndexes,
    cosine,
    load_lexical_indexes,
)
from esco_hr_agent.retrieval.vector_store import VectorStore, point_from_record, point_id

NAME = "test_collection"
KINDS: tuple[Kind, ...] = ("occupation", "skill")


class SpyIndex(Bm25Index):
    """A BM25 index that remembers its searches as `(query, k, within)`."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.calls: list[tuple[str, int, frozenset[str] | None]] = []

    def search(
        self, query: str, k: int, within: Collection[str] | None = None
    ) -> list[tuple[str, float]]:
        self.calls.append((query, k, None if within is None else frozenset(within)))
        return super().search(query, k, within)


class SpyEmbedder(HashEmbedder):
    """The hash embedder that remembers its calls, can fail and can be slow."""

    def __init__(self, dim: int = 384, *, fail: Exception | None = None, delay: float = 0) -> None:
        super().__init__(dim)
        self.queries: list[list[str]] = []
        self.threads: set[str] = set()
        self._fail = fail
        self._delay = delay

    def embed_queries(self, texts: Sequence[str]) -> Vectors:
        self.queries.append(list(texts))
        self.threads.add(threading.current_thread().name)
        time.sleep(self._delay)
        if self._fail is not None:
            raise self._fail
        return super().embed_queries(texts)


class SpyStore(VectorStore):
    """A store that remembers its searches as `(kind, filter_uris, limit)`, and its vector reads."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.searches: list[tuple[Kind, frozenset[str] | None, int]] = []
        self.sent: list[Vectors] = []
        self.vector_reads: list[list[str]] = []

    def search(
        self, vector: Vectors, kind: Kind, filter_uris: Collection[str] | None, limit: int
    ) -> list[tuple[str, float]]:
        allowed = None if filter_uris is None else frozenset(filter_uris)
        self.searches.append((kind, allowed, limit))
        self.sent.append(vector)
        return super().search(vector, kind, filter_uris, limit)

    def vectors(self, uris: Collection[str]) -> dict[str, Vectors]:
        self.vector_reads.append(sorted(uris))
        return super().vectors(uris)


class DownClient(QdrantClient):
    """An in-memory client whose server has gone away."""

    def __init__(self) -> None:
        super().__init__(":memory:")
        self.down = False

    def query_points(self, *args: Any, **kwargs: Any) -> Any:
        if self.down:
            raise ResponseHandlingException(ConnectionError("connection refused"))
        return super().query_points(*args, **kwargs)

    def collection_exists(self, *args: Any, **kwargs: Any) -> bool:
        if self.down:
            raise ResponseHandlingException(ConnectionError("connection refused"))
        return super().collection_exists(*args, **kwargs)


@dataclass
class Rig:
    retriever: HybridRetriever
    client: QdrantClient
    store: SpyStore
    embedder: SpyEmbedder
    hu: dict[Kind, SpyIndex] = field(default_factory=dict)
    en: dict[Kind, SpyIndex] = field(default_factory=dict)

    @property
    def calls(self) -> int:
        """Everything the parts were asked, to check that nothing was asked."""
        return (
            len(self.embedder.queries)
            + len(self.store.searches)
            + sum(len(i.calls) for i in (*self.hu.values(), *self.en.values()))
        )


def build(
    *,
    rag: RagConstants | None = None,
    records: list[Occupation | Skill] | None = None,
    client: QdrantClient | None = None,
    embedder: SpyEmbedder | None = None,
    fill: bool = True,
    catalogue: list[Occupation | Skill] | None = None,
) -> Rig:
    chosen = records if records is not None else mini_records()
    known = catalogue if catalogue is not None else chosen
    spy_embedder = embedder or SpyEmbedder()
    qdrant = client or QdrantClient(":memory:")
    store = SpyStore(qdrant, NAME)
    if fill:
        store.ensure_collection()
        vectors = HashEmbedder().embed_passages([dense_text(r) for r in chosen])
        store.upsert_if_changed(
            [point_from_record(r, vectors[i], MINI_RELEASE) for i, r in enumerate(chosen)]
        )
    hu: dict[Kind, SpyIndex] = {}
    en: dict[Kind, SpyIndex] = {}
    for kind in KINDS:
        of_kind = [r for r in chosen if r.kind == kind]
        hu[kind] = SpyIndex.build(of_kind, "hu")
        en[kind] = SpyIndex.build(of_kind, "en")
    retriever = HybridRetriever(
        store=store,
        embedder=spy_embedder,
        lexical={kind: LexicalIndexes(hu[kind], en[kind]) for kind in KINDS},
        catalogue_uris={kind: [r.uri for r in known if r.kind == kind] for kind in KINDS},
        rag=rag or RagConstants(),
    )
    return Rig(retriever, qdrant, store, spy_embedder, hu, en)


def variants(hu: str, en: str | None = None) -> QueryVariants:
    return QueryVariants(raw=hu, hu=hu, en=hu if en is None else en)


def uris(hits: Sequence[Hit]) -> list[str]:
    return [item.uri for item in hits]


def passage_vector(uri: str) -> Vectors:
    record = next(r for r in mini_records() if r.uri == uri)
    return np.asarray(HashEmbedder().embed_passages([dense_text(record)])[0], dtype=np.float32)


def true_cosine(query: str, uri: str) -> float:
    left = HashEmbedder().embed_queries([query])[0].astype(np.float64)
    right = passage_vector(uri).astype(np.float64)
    return float(left @ right / (np.linalg.norm(left) * np.linalg.norm(right)))


def skill_uris() -> list[str]:
    return [r.uri for r in mini_records() if r.kind == "skill"]


# AC-5: the three lists and their inputs


async def test_each_list_gets_its_own_text_and_the_depth() -> None:
    rig = build()

    await rig.retriever.retrieve(variants("konyhai szakács", "kitchen cook"), "occupation", None, 5)

    assert rig.hu["occupation"].calls == [("konyhai szakács", 100, None)]
    assert rig.en["occupation"].calls == [("kitchen cook", 100, None)]
    assert rig.embedder.queries == [["konyhai szakács"]]
    assert [(kind, allowed, depth) for kind, allowed, depth in rig.store.searches] == [
        ("occupation", None, 100)
    ]
    expected = HashEmbedder().embed_queries(["konyhai szakács"])[0]
    assert np.array_equal(rig.store.sent[0], expected)
    assert rig.hu["skill"].calls == rig.en["skill"].calls == []


async def test_the_english_text_never_reaches_the_dense_search() -> None:
    rig = build()

    await rig.retriever.retrieve(
        variants("szakács", "completely different words"), "skill", None, 5
    )

    assert rig.embedder.queries == [["szakács"]]


async def test_the_depth_of_the_lists_comes_from_the_constants() -> None:
    rig = build(rag=RagConstants(list_depth=7))

    await rig.retriever.retrieve(variants("szakács"), "occupation", None, 5)

    assert rig.hu["occupation"].calls[0][1] == 7
    assert rig.store.searches[0][2] == 7


async def test_the_hit_carries_the_ranks_and_the_fused_score() -> None:
    rig = build()

    output = await rig.retriever.retrieve(variants("szakács", "cook"), "occupation", None, 5)

    first = output.hits[0]
    assert first.rank_bm25_hu == first.rank_bm25_en == 1
    assert first.rank_dense is not None
    weights = RagConstants().occupation_fusion
    expected = weights.bm25_hu / 21 + weights.bm25_en / 21 + weights.dense / (20 + first.rank_dense)
    assert first.rrf_score == pytest.approx(expected)
    assert not output.degraded
    scores = [item.rrf_score for item in output.hits]
    assert scores == sorted(scores, reverse=True)


async def test_the_skill_weights_are_used_for_skills() -> None:
    rig = build()

    output = await rig.retriever.retrieve(
        variants("vendégek kiszolgálása", "serve customers"), "skill", None, 5
    )

    first = output.hits[0]
    weights = RagConstants().skill_fusion
    assert first.rank_bm25_hu is not None
    assert first.rank_bm25_en is not None
    assert first.rank_dense is not None
    expected = (
        weights.bm25_hu / (20 + first.rank_bm25_hu)
        + weights.bm25_en / (20 + first.rank_bm25_en)
        + weights.dense / (20 + first.rank_dense)
    )
    assert first.rrf_score == pytest.approx(expected)


async def test_the_filter_reaches_all_three_lists_and_limits_the_answer() -> None:
    rig = build()
    skills = skill_uris()
    chosen = {skills[0], skills[1], skills[9], skills[14]}
    asked = [*chosen, mini_records()[0].uri, "u:unknown"]  # an occupation and a stranger

    output = await rig.retriever.retrieve(
        variants("vevők kiszolgálása", "serve customers"), "skill", asked, 5
    )

    assert set(uris(output.hits)) <= chosen
    assert output.hits
    assert rig.hu["skill"].calls[0][2] == frozenset(chosen)
    assert rig.en["skill"].calls[0][2] == frozenset(chosen)
    assert rig.store.searches[0][1] == frozenset(chosen)


async def test_an_empty_filter_means_no_candidates_and_asks_nobody() -> None:
    rig = build()

    empties: list[Collection[str]] = [[], (), set()]
    for empty in empties:
        output = await rig.retriever.retrieve(variants("szakács"), "occupation", empty, 5)
        assert output.hits == ()

    assert rig.calls == 0


async def test_a_filter_without_a_concept_of_the_kind_means_no_candidates_either() -> None:
    rig = build()

    output = await rig.retriever.retrieve(
        variants("szakács"), "occupation", [*skill_uris(), "u:unknown"], 5
    )

    assert output.hits == ()
    assert rig.calls == 0


async def test_a_filter_is_not_changed_by_the_search() -> None:
    rig = build()
    asked = [skill_uris()[0], skill_uris()[1]]

    await rig.retriever.retrieve(variants("szakács"), "skill", asked, 5)

    assert asked == [skill_uris()[0], skill_uris()[1]]


# Empty and blank texts


@pytest.mark.parametrize("blank", ["", " ", "  \t\n"])
async def test_a_blank_hungarian_text_gives_nothing_and_asks_nobody(blank: str) -> None:
    rig = build()

    output = await rig.retriever.retrieve(
        QueryVariants(raw="x", hu=blank, en="cook"), "occupation", None, 5
    )

    assert output.hits == ()
    assert rig.calls == 0


@pytest.mark.parametrize("blank", ["", "   "])
async def test_a_blank_english_text_leaves_the_other_two_lists_working(blank: str) -> None:
    rig = build()

    output = await rig.retriever.retrieve(
        QueryVariants(raw="x", hu="szakács", en=blank), "occupation", None, 5
    )

    assert output.hits
    assert all(item.rank_bm25_en is None for item in output.hits)
    assert all(item.dense_cos is not None for item in output.hits)


async def test_a_text_without_any_known_word_still_answers_from_the_dense_list() -> None:
    rig = build()

    output = await rig.retriever.retrieve(variants("zzzz qqqq"), "skill", None, 5)

    assert output.hits
    assert all(item.rank_bm25_hu is None and item.rank_bm25_en is None for item in output.hits)
    assert all(item.rank_dense is not None for item in output.hits)


# AC-6: the cosine of every hit


async def test_a_dense_hit_carries_its_true_cosine() -> None:
    rig = build()

    output = await rig.retriever.retrieve(variants("szakács", "cook"), "occupation", None, 5)

    for item in output.hits:
        assert item.dense_cos == pytest.approx(true_cosine("szakács", item.uri), abs=1e-6)
    assert rig.store.vector_reads == []


@pytest.mark.parametrize(
    ("kind", "text", "english"),
    [
        ("occupation", "bolti eladó", "cook"),
        ("skill", "vevők kiszolgálása", "serve customers"),
    ],
)
async def test_a_hit_that_is_not_in_the_dense_list_gets_its_cosine_from_its_stored_vector(
    kind: Kind, text: str, english: str
) -> None:
    rig = build(rag=RagConstants(list_depth=1))

    output = await rig.retriever.retrieve(variants(text, english), kind, None, 5)

    outside = [item for item in output.hits if item.rank_dense is None]
    assert outside, "the case must put a hit outside the dense list"
    assert len(rig.store.vector_reads) == 1
    assert rig.store.vector_reads[0] == sorted(item.uri for item in outside)
    for item in output.hits:
        assert item.dense_cos is not None
        assert item.dense_cos == pytest.approx(true_cosine(text, item.uri), abs=1e-6)


async def test_the_cosine_does_not_depend_on_the_depth_of_the_lists() -> None:
    deep = await build().retriever.retrieve(variants("szakács", "cook"), "occupation", None, 5)
    shallow = await build(rag=RagConstants(list_depth=1)).retriever.retrieve(
        variants("szakács", "cook"), "occupation", None, 5
    )

    deep_cos = {item.uri: item.dense_cos for item in deep.hits}
    for item in shallow.hits:
        assert item.dense_cos == pytest.approx(deep_cos[item.uri], abs=1e-6)


def test_the_cosine_function_is_the_double_precision_cosine() -> None:
    left = np.array([3, 4, 0], dtype=np.float32)
    right = np.array([4, 3, 0], dtype=np.float32)

    assert cosine(left, right) == pytest.approx(24 / 25)
    assert cosine(left * 7, right) == pytest.approx(24 / 25)
    with pytest.raises(ValueError):
        cosine(left, np.zeros(3, dtype=np.float32))


# AC-7: the limit


@pytest.mark.parametrize("limit", [1, 2, 3, 5, 100])
async def test_at_most_the_limit_hits_come_back_and_they_are_the_head_of_the_longer_list(
    limit: int,
) -> None:
    rig = build()
    full = await rig.retriever.retrieve(variants("konyhai szakács"), "skill", None, 100)

    cut = await rig.retriever.retrieve(variants("konyhai szakács"), "skill", None, limit)

    assert len(cut.hits) == min(limit, len(full.hits))
    assert cut.hits == full.hits[:limit]


@pytest.mark.parametrize("limit", [0, -3])
async def test_a_limit_below_one_gives_no_hits(limit: int) -> None:
    rig = build()

    output = await rig.retriever.retrieve(variants("szakács"), "occupation", None, limit)

    assert output.hits == ()
    assert rig.calls == 0


# Ties and determinism


async def test_equal_hits_come_back_ordered_by_uri_every_time() -> None:
    original = next(r for r in mini_records() if r.kind == "skill")
    twins = [
        original.model_copy(update={"uri": f"http://data.europa.eu/esco/skill/twin-{n}"})
        for n in (3, 1, 2)
    ]
    rig = build(records=[*mini_records(), *twins])

    runs = [
        await rig.retriever.retrieve(variants(original.preferred_label.hu), "skill", None, 4)
        for _ in range(3)
    ]

    tied = [item.uri for item in runs[0].hits[:4]]
    assert tied[:3] == sorted(tied[:3])
    assert {original.uri, *(t.uri for t in twins)} == set(tied)
    assert runs[0] == runs[1] == runs[2]


# The collection does not match the catalogue


async def test_a_point_of_a_concept_that_left_the_snapshot_is_never_returned() -> None:
    rig = build()
    clean = await rig.retriever.retrieve(variants("szakács konyha"), "skill", None, 5)
    skill = next(r for r in mini_records() if r.kind == "skill")
    template = point_from_record(skill, np.ones(384, np.float32), MINI_RELEASE)
    ghost = replace(
        template,
        uri="u:ghost",
        content_hash="h",
        vector=HashEmbedder().embed_queries(["szakács konyha"])[0],
    )
    rig.store.upsert_if_changed([ghost])

    output = await rig.retriever.retrieve(variants("szakács konyha"), "skill", None, 5)

    assert "u:ghost" not in uris(output.hits)
    assert output == clean


async def test_a_missing_point_that_a_hit_needs_is_a_tool_failure_not_a_missing_cosine() -> None:
    rig = build(rag=RagConstants(list_depth=1))
    target = next(r for r in mini_records() if r.preferred_label.hu == "vendégek kiszolgálása")
    rig.client.delete(
        NAME, points_selector=models.PointIdsList(points=[point_id(target.uri)]), wait=True
    )

    with pytest.raises(ToolUnavailable) as caught:
        await rig.retriever.retrieve(variants("vendégek kiszolgálása"), "skill", None, 5)

    assert caught.value.tool == "qdrant"
    assert target.uri in caught.value.reason
    assert "hiányos" in caught.value.reason


def _drop(rig: Rig, dropped: list[str]) -> None:
    ids: list[models.ExtendedPointId] = [point_id(uri) for uri in dropped]
    rig.client.delete(NAME, points_selector=models.PointIdsList(points=ids), wait=True)


async def test_a_missing_point_fails_the_search_even_if_no_hit_needs_it() -> None:
    """Without the check the dense list is one candidate shorter, and nobody would know."""
    rig = build()
    dropped = skill_uris()[0]
    _drop(rig, [dropped])

    for _ in range(2):  # a failed check is not remembered as passed
        with pytest.raises(ToolUnavailable) as caught:
            await rig.retriever.retrieve(variants("xyzzy"), "skill", None, 5)
        assert caught.value.tool == "qdrant"
        assert "hiányos" in caught.value.reason
        assert dropped in caught.value.reason
    assert (await rig.retriever.retrieve(variants("szakács"), "occupation", None, 5)).hits


async def test_the_check_of_the_points_can_be_asked_for_without_a_search() -> None:
    rig = build()
    rig.retriever.check_points("skill")
    broken = build()
    _drop(broken, skill_uris()[:2])
    with pytest.raises(ToolUnavailable, match="hiányos"):
        broken.retriever.check_points("skill")


@pytest.mark.parametrize("filtered", [True, False])
async def test_a_collection_that_loses_points_later_is_noticed_by_its_short_list(
    filtered: bool,
) -> None:
    rig = build()
    within = skill_uris()[:4] if filtered else None
    assert (await rig.retriever.retrieve(variants("xyzzy"), "skill", within, 5)).hits
    _drop(rig, skill_uris()[:1])

    with pytest.raises(ToolUnavailable, match="hiányos"):
        await rig.retriever.retrieve(variants("xyzzy"), "skill", within, 5)


async def test_a_hit_that_lost_its_point_after_the_check_is_a_tool_failure() -> None:
    rig = build(rag=RagConstants(list_depth=1))
    target = next(r for r in mini_records() if r.preferred_label.hu == "vendégek kiszolgálása")
    rig.retriever.check_points("skill")
    _drop(rig, [target.uri])

    with pytest.raises(ToolUnavailable) as caught:
        await rig.retriever.retrieve(variants("vendégek kiszolgálása"), "skill", None, 5)

    assert target.uri in caught.value.reason


async def test_a_bm25_index_that_does_not_fit_the_catalogue_fails_that_kind_only() -> None:
    records = mini_records()
    fewer = [r for r in records if r.uri != skill_uris()[0]]
    rig = build(records=fewer, catalogue=records, fill=True)

    with pytest.raises(ToolUnavailable) as caught:
        await rig.retriever.retrieve(variants("szakács"), "skill", None, 5)
    occupations = await rig.retriever.retrieve(variants("szakács"), "occupation", None, 5)

    assert caught.value.tool == "index"
    assert "skill" in caught.value.reason
    assert rig.retriever.unavailable_reason("skill") == caught.value.reason
    assert rig.retriever.unavailable_reason("occupation") is None
    assert occupations.hits


async def test_the_hungarian_and_the_english_index_must_hold_the_same_concepts() -> None:
    rig = build()
    of_skills = [r for r in mini_records() if r.kind == "skill"]
    short_en = SpyIndex.build(of_skills[1:], "en")
    retriever = HybridRetriever(
        store=rig.store,
        embedder=rig.embedder,
        lexical={
            "occupation": LexicalIndexes(rig.hu["occupation"], rig.en["occupation"]),
            "skill": LexicalIndexes(rig.hu["skill"], short_en),
        },
        catalogue_uris={kind: [r.uri for r in mini_records() if r.kind == kind] for kind in KINDS},
        rag=RagConstants(),
    )

    with pytest.raises(ToolUnavailable, match="en BM25"):
        await retriever.retrieve(variants("szakács"), "skill", None, 5)


async def test_a_kind_without_indexes_is_unavailable() -> None:
    rig = build()
    retriever = HybridRetriever(
        store=rig.store,
        embedder=rig.embedder,
        lexical={"occupation": LexicalIndexes(rig.hu["occupation"], rig.en["occupation"])},
        catalogue_uris={kind: [r.uri for r in mini_records() if r.kind == kind] for kind in KINDS},
        rag=RagConstants(),
    )

    with pytest.raises(ToolUnavailable):
        await retriever.retrieve(variants("szakács"), "skill", None, 5)


# AC-8: failures are ToolUnavailable


async def test_a_missing_collection_is_a_tool_failure_not_an_empty_answer() -> None:
    rig = build(fill=False)

    with pytest.raises(ToolUnavailable) as caught:
        await rig.retriever.retrieve(variants("szakács"), "occupation", None, 5)

    assert caught.value.tool == "qdrant"
    assert NAME in caught.value.reason


async def test_a_collection_of_another_shape_is_a_tool_failure() -> None:
    client = QdrantClient(":memory:")
    client.create_collection(
        NAME, vectors_config=models.VectorParams(size=384, distance=models.Distance.DOT)
    )
    rig = build(client=client, fill=False)

    with pytest.raises(ToolUnavailable) as caught:
        await rig.retriever.retrieve(variants("szakács"), "occupation", None, 5)

    assert caught.value.tool == "qdrant"


async def test_a_collection_that_cannot_be_reached_is_a_tool_failure() -> None:
    client = DownClient()
    rig = build(client=client)
    client.down = True

    with pytest.raises(ToolUnavailable) as caught:
        await rig.retriever.retrieve(variants("szakács"), "occupation", None, 5)

    assert caught.value.tool == "qdrant"
    assert "ResponseHandlingException" in caught.value.reason


async def test_a_server_that_goes_away_after_the_first_search_is_a_tool_failure_too() -> None:
    client = DownClient()
    rig = build(client=client)
    await rig.retriever.retrieve(variants("szakács"), "occupation", None, 5)
    client.down = True

    with pytest.raises(ToolUnavailable):
        await rig.retriever.retrieve(variants("szakács"), "occupation", None, 5)


async def test_a_failing_embedder_is_a_tool_failure_and_the_reason_holds_no_user_text() -> None:
    secret = "titkos lekérdezés"
    rig = build(embedder=SpyEmbedder(fail=RuntimeError(secret)))

    with pytest.raises(ToolUnavailable) as caught:
        await rig.retriever.retrieve(variants(secret), "occupation", None, 5)

    assert caught.value.tool == "embedder"
    assert secret not in str(caught.value)
    assert caught.value.__cause__ is not None


async def test_an_embedder_of_another_dimension_is_a_tool_failure() -> None:
    rig = build(embedder=SpyEmbedder(dim=16))

    with pytest.raises(ToolUnavailable, match="dimenzió"):
        await rig.retriever.retrieve(variants("szakács"), "occupation", None, 5)


async def test_after_a_failure_the_same_retriever_works_again() -> None:
    client = DownClient()
    rig = build(client=client)
    client.down = True
    with pytest.raises(ToolUnavailable):
        await rig.retriever.retrieve(variants("szakács"), "occupation", None, 5)
    client.down = False

    output = await rig.retriever.retrieve(variants("szakács"), "occupation", None, 5)

    assert output.hits


def test_the_lexical_files_load_and_a_missing_or_damaged_one_is_a_tool_failure(
    tmp_path: Path,
) -> None:
    skills = [r for r in mini_records() if r.kind == "skill"]
    paths: dict[Lang, Path] = {"hu": tmp_path / "hu.npz", "en": tmp_path / "en.npz"}
    for lang, path in paths.items():
        Bm25Index.build(skills, lang).save(path)

    loaded = load_lexical_indexes(paths["hu"], paths["en"])

    assert (loaded.hu.lang, loaded.en.lang) == ("hu", "en")
    assert loaded.hu.uris == tuple(sorted(r.uri for r in skills))
    with pytest.raises(ToolUnavailable) as missing:
        load_lexical_indexes(tmp_path / "none.npz", paths["en"])
    assert missing.value.tool == "bm25"
    with pytest.raises(ToolUnavailable):
        load_lexical_indexes(paths["en"], paths["hu"])  # swapped languages
    paths["hu"].write_bytes(b"not an archive")
    with pytest.raises(ToolUnavailable):
        load_lexical_indexes(paths["hu"], paths["en"])


# AC-9 (first part): the protocol; the thread behaviour


def test_the_retriever_is_a_retriever() -> None:
    retriever: Retriever = build().retriever

    assert asyncio.iscoroutinefunction(retriever.retrieve)


async def test_one_retriever_serves_many_searches_at_once_with_the_same_answers() -> None:
    rig = build(embedder=SpyEmbedder(delay=0.005))
    asked = [
        (variants(label), kind)
        for label in ("szakács", "pincér", "vevők kiszolgálása", "szoftver tesztelés", "konyha")
        for kind in KINDS
    ] * 4
    sequential = [await rig.retriever.retrieve(v, k, None, 5) for v, k in asked]

    parallel = await asyncio.gather(*(rig.retriever.retrieve(v, k, None, 5) for v, k in asked))

    assert parallel == sequential
    assert threading.current_thread().name not in rig.embedder.threads
    assert len(rig.embedder.threads) > 1


async def test_a_slow_search_does_not_stop_the_event_loop() -> None:
    rig = build(embedder=SpyEmbedder(delay=0.3))
    ticks = 0

    async def count() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.01)
            ticks += 1

    ticker = asyncio.create_task(count())
    await rig.retriever.retrieve(variants("szakács"), "occupation", None, 5)
    ticker.cancel()

    assert ticks >= 10
