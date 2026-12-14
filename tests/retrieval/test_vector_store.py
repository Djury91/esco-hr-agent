"""T-12 AC-1 to AC-4: the collection name, the points, the conditional upsert and the exact search.

The Qdrant client is the in-memory one (no container). What only a real server can show (payload
indexes, the exact flag doing work, a filter of 13 939 ids over the wire) is in
`test_vector_store_server.py`.
"""

import threading
import uuid
from collections.abc import Collection
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from qdrant_client import QdrantClient, models
from support.esco import MINI_RELEASE, mini_records

import esco_hr_agent
from esco_hr_agent.esco.models import Kind, Occupation, Skill
from esco_hr_agent.retrieval.documents import dense_text
from esco_hr_agent.retrieval.embedder import HashEmbedder, Vectors
from esco_hr_agent.retrieval.model_files import E5_SMALL_FP32
from esco_hr_agent.retrieval.vector_store import (
    CollectionMismatch,
    CollectionMissing,
    PointInput,
    VectorStore,
    collection_name,
    connect,
    content_hash,
    embedder_collection_name,
    point_from_record,
    point_id,
)

NAME = "test_collection"
E5 = (E5_SMALL_FP32.repo, E5_SMALL_FP32.revision)


class RecordingClient(QdrantClient):
    """The in-memory client that remembers the arguments of every search."""

    def __init__(self) -> None:
        super().__init__(":memory:")
        self.queries: list[dict[str, Any]] = []

    def query_points(self, *args: Any, **kwargs: Any) -> models.QueryResponse:
        self.queries.append(kwargs)
        return super().query_points(*args, **kwargs)


def make_points(
    embedder: HashEmbedder | None = None, records: list[Occupation | Skill] | None = None
) -> list[PointInput]:
    chosen = records if records is not None else mini_records()
    vectors = (embedder or HashEmbedder()).embed_passages([dense_text(r) for r in chosen])
    return [point_from_record(r, vectors[i], MINI_RELEASE) for i, r in enumerate(chosen)]


def filled_store(client: QdrantClient | None = None) -> tuple[VectorStore, list[PointInput]]:
    store = VectorStore(client or QdrantClient(":memory:"), NAME)
    store.ensure_collection()
    points = make_points()
    store.upsert_if_changed(points)
    return store, points


def query_vector(text: str) -> Vectors:
    return np.asarray(HashEmbedder().embed_queries([text])[0], dtype=np.float32)


def unit(row: Vectors) -> Vectors:
    return np.asarray(row / np.linalg.norm(row), dtype=np.float32)


# AC-1: the name


def test_the_name_has_the_documented_shape() -> None:
    name = collection_name("v1.2.1", *E5, "fp32", "labels_desc")

    assert name == "esco_v1_2_1__e5small-614241f6-fp32-labels_desc"


def test_the_embedder_helper_gives_the_same_name_from_the_embedder_fields() -> None:
    class Pinned(HashEmbedder):
        @property
        def model_id(self) -> str:
            return E5_SMALL_FP32.repo

        @property
        def revision(self) -> str:
            return E5_SMALL_FP32.revision

        @property
        def precision(self) -> str:
            return "fp32"

    assert embedder_collection_name("v1.2.1", Pinned()) == (
        "esco_v1_2_1__e5small-614241f6-fp32-labels_desc"
    )


@pytest.mark.parametrize(
    "changed",
    [
        {"release": "v1.3.0"},
        {"model_id": "intfloat/multilingual-e5-base"},
        {"revision": "715352f7aaaa"},
        {"precision": "qint8"},
        {"doc_config": "labels"},
    ],
)
def test_each_of_the_five_inputs_changes_the_name(changed: dict[str, str]) -> None:
    base = {
        "release": "v1.2.1",
        "model_id": E5[0],
        "revision": E5[1],
        "precision": "fp32",
        "doc_config": "labels_desc",
    }

    assert collection_name(**base) != collection_name(**{**base, **changed})


def test_only_the_first_eight_characters_of_the_revision_count() -> None:
    same = collection_name("v1", "a/b", "614241f6aaaa", "fp32", "d")
    other_tail = collection_name("v1", "a/b", "614241f6bbbb", "fp32", "d")

    assert same == other_tail
    assert collection_name("v1", "a/b", "614241f7aaaa", "fp32", "d") != same


@pytest.mark.parametrize("bad", [{"release": ""}, {"model_id": "org/"}, {"revision": "x y"}])
def test_an_input_that_cannot_be_part_of_a_name_is_refused(bad: dict[str, str]) -> None:
    arguments = {"release": "v1", "model_id": "a/b", "revision": "614241f6", **bad}

    with pytest.raises(ValueError, match=r"gyűjtemény|revízió"):
        collection_name(**arguments, precision="fp32", doc_config="labels_desc")


# AC-2: the point


def test_the_point_id_is_the_uuid5_of_the_uri() -> None:
    uri = "http://data.europa.eu/esco/skill/x"

    assert point_id(uri) == str(uuid.uuid5(uuid.NAMESPACE_URL, uri))


def test_a_created_collection_has_384_cosine_dimensions_and_is_empty() -> None:
    client = QdrantClient(":memory:")
    VectorStore(client, NAME).ensure_collection()

    info = client.get_collection(NAME)

    vectors = info.config.params.vectors
    assert isinstance(vectors, models.VectorParams)
    assert (vectors.size, vectors.distance) == (384, models.Distance.COSINE)
    assert info.points_count == 0


def test_the_stored_point_has_the_uuid_id_and_the_documented_payload() -> None:
    client = QdrantClient(":memory:")
    store, points = filled_store(client)
    by_uri = {p.uri: p for p in points}
    cook = next(p for p in points if p.kind == "occupation")
    skill = next(p for p in points if p.kind == "skill")

    cook_record, skill_record = (
        client.retrieve(NAME, ids=[point_id(p.uri)], with_payload=True)[0] for p in (cook, skill)
    )

    assert cook_record.payload == {
        "uri": cook.uri,
        "kind": "occupation",
        "preferred_label": by_uri[cook.uri].preferred_label,
        "lang": "hu",
        "isco_code": by_uri[cook.uri].isco_code,
        "release": MINI_RELEASE,
        "content_hash": cook.content_hash,
    }
    assert skill_record.payload == {
        "uri": skill.uri,
        "kind": "skill",
        "preferred_label": skill.preferred_label,
        "lang": "hu",
        "skill_type": skill.skill_type,
        "release": MINI_RELEASE,
        "content_hash": skill.content_hash,
    }
    assert store.collection == NAME


def test_the_language_of_a_label_that_fell_back_to_english_is_en() -> None:
    fallback = next(p for p in make_points() if p.preferred_label == "food allergens")

    assert fallback.lang == "en"


def test_the_content_hash_follows_the_text_and_the_metadata() -> None:
    record = mini_records()[0]
    other_label = record.model_copy(
        update={"alt_labels": record.alt_labels.model_copy(update={"hu": ["új név"]})}
    )
    other_isco = record.model_copy(update={"isco_code": "9999"})

    assert content_hash(record) == content_hash(record.model_copy())
    assert content_hash(record) != content_hash(other_label)
    assert content_hash(record) != content_hash(other_isco)


def test_the_stored_vector_is_the_normalised_input() -> None:
    store, points = filled_store()
    scaled = replace(points[0], uri="u:scaled", vector=points[0].vector * 3)
    store.upsert_if_changed([scaled])

    stored = store.vectors(["u:scaled"])["u:scaled"]

    assert np.allclose(stored, unit(points[0].vector), atol=1e-6)


# The collection: existing, missing, of another shape


def test_ensure_collection_twice_keeps_the_points() -> None:
    store, points = filled_store()

    store.ensure_collection()

    assert len(store.stored_hashes()) == len(points)


def test_a_creation_cut_before_the_payload_index_is_completed_by_the_next_one() -> None:
    class CutClient(QdrantClient):
        def __init__(self) -> None:
            super().__init__(":memory:")
            self.calls = 0

        def create_payload_index(self, *args: Any, **kwargs: Any) -> models.UpdateResult:
            self.calls += 1
            if self.calls == 1:
                raise ConnectionError("cut")
            return super().create_payload_index(*args, **kwargs)

    client = CutClient()
    with pytest.raises(ConnectionError):
        VectorStore(client, NAME).ensure_collection()
    VectorStore(client, NAME).ensure_collection()
    assert client.calls == 2


def test_a_collection_with_another_vector_size_is_a_mismatch() -> None:
    client = QdrantClient(":memory:")
    client.create_collection(
        NAME, vectors_config=models.VectorParams(size=16, distance=models.Distance.COSINE)
    )

    with pytest.raises(CollectionMismatch, match="16"):
        VectorStore(client, NAME).ensure_collection()
    with pytest.raises(CollectionMismatch):
        VectorStore(client, NAME).search(query_vector("szakács"), "skill", None, 5)


@pytest.mark.parametrize("distance", [models.Distance.DOT, models.Distance.EUCLID])
def test_a_collection_with_another_distance_is_a_mismatch_and_is_never_searched(
    distance: models.Distance,
) -> None:
    client = RecordingClient()
    client.create_collection(NAME, vectors_config=models.VectorParams(size=384, distance=distance))

    with pytest.raises(CollectionMismatch):
        VectorStore(client, NAME).search(query_vector("szakács"), "skill", None, 5)

    assert client.queries == []


def test_a_collection_with_named_vectors_is_a_mismatch() -> None:
    client = QdrantClient(":memory:")
    client.create_collection(
        NAME,
        vectors_config={"dense": models.VectorParams(size=384, distance=models.Distance.COSINE)},
    )

    with pytest.raises(CollectionMismatch, match="nevesített"):
        VectorStore(client, NAME).check_config()


def test_a_missing_collection_is_reported_as_missing_by_every_reading_call() -> None:
    store = VectorStore(QdrantClient(":memory:"), NAME)

    with pytest.raises(CollectionMissing):
        store.check_config()
    with pytest.raises(CollectionMissing):
        store.search(query_vector("szakács"), "skill", None, 5)
    with pytest.raises(CollectionMissing):
        store.vectors(["u"])


def test_the_check_is_repeated_until_it_passes() -> None:
    client = QdrantClient(":memory:")
    store = VectorStore(client, NAME)
    with pytest.raises(CollectionMissing):
        store.search(query_vector("szakács"), "skill", None, 5)

    store.ensure_collection()
    store.upsert_if_changed(make_points())

    assert store.search(query_vector("szakács"), "occupation", None, 1)


# AC-3: the conditional upsert


def test_the_first_upsert_writes_everything_and_an_unchanged_second_one_nothing() -> None:
    store = VectorStore(QdrantClient(":memory:"), NAME)
    store.ensure_collection()
    points = make_points()

    first = store.upsert_if_changed(points)
    second = store.upsert_if_changed(points)

    assert (first.written, first.skipped) == (len(points), 0)
    assert (second.written, second.skipped) == (0, len(points))


def test_a_changed_record_is_the_only_one_written_again() -> None:
    client = RecordingClient()
    store, points = filled_store(client)
    changed = replace(points[3], content_hash="other", preferred_label="új címke")

    summary = store.upsert_if_changed([*points[:3], changed, *points[4:]])

    assert (summary.written, summary.skipped) == (1, len(points) - 1)
    stored = client.retrieve(NAME, ids=[point_id(changed.uri)], with_payload=True)[0].payload
    assert stored is not None
    assert stored["preferred_label"] == "új címke"


def test_the_batches_do_not_change_the_result() -> None:
    store = VectorStore(QdrantClient(":memory:"), NAME)
    store.ensure_collection()
    points = make_points()

    first = store.upsert_if_changed(points, batch_size=4)
    second = store.upsert_if_changed(points, batch_size=7)

    assert (first.written, second.written) == (len(points), 0)


def test_an_interrupted_run_is_completed_by_the_next_one() -> None:
    store = VectorStore(QdrantClient(":memory:"), NAME)
    store.ensure_collection()
    points = make_points()
    store.upsert_if_changed(points[:10])
    expected = {p.uri: p.content_hash for p in points}

    partly = store.compare(expected)
    summary = store.upsert_if_changed(points)

    assert not partly.is_complete
    assert partly.missing == tuple(sorted(p.uri for p in points[10:]))
    assert (summary.written, summary.skipped) == (len(points) - 10, 10)
    assert store.compare(expected).is_complete


@pytest.mark.parametrize("bad", ["duplicate", "short", "zero", "nan"])
def test_a_bad_point_is_refused_before_anything_is_written(bad: str) -> None:
    client = QdrantClient(":memory:")
    store = VectorStore(client, NAME)
    store.ensure_collection()
    points = make_points()
    last = points[-1]
    broken = {
        "duplicate": points[0],
        "short": replace(last, uri="u:b", vector=points[0].vector[:10]),
        "zero": replace(last, uri="u:b", vector=np.zeros(384, dtype=np.float32)),
        "nan": replace(last, uri="u:b", vector=np.full(384, np.nan, dtype=np.float32)),
    }[bad]

    with pytest.raises(ValueError):
        store.upsert_if_changed([*points, broken], batch_size=5)

    assert client.get_collection(NAME).points_count == 0


def test_a_batch_size_below_one_is_refused() -> None:
    store, points = filled_store()

    with pytest.raises(ValueError, match="batch_size"):
        store.upsert_if_changed(points, batch_size=0)


# Stale points and the comparison with the records


def test_a_collection_built_from_the_records_is_complete() -> None:
    store, points = filled_store()

    report = store.compare({p.uri: p.content_hash for p in points})

    assert report.is_complete
    assert store.stored_hashes() == {p.uri: p.content_hash for p in points}


def test_a_point_of_a_removed_record_is_reported_as_stale_and_can_be_deleted() -> None:
    store, points = filled_store()
    expected = {p.uri: p.content_hash for p in points[1:]}

    before = store.compare(expected)
    deleted = store.delete_stale(expected)
    after = store.compare(expected)

    assert before.stale == (points[0].uri,)
    assert (before.missing, before.changed) == ((), ())
    assert deleted == 1
    assert after.is_complete


def test_a_changed_hash_is_reported_and_a_missing_point_too() -> None:
    store, points = filled_store()
    expected = {p.uri: p.content_hash for p in points}
    expected[points[0].uri] = "new"
    expected["u:never-ingested"] = "h"

    report = store.compare(expected)

    assert report.changed == (points[0].uri,)
    assert report.missing == ("u:never-ingested",)
    assert not report.is_complete


def test_delete_stale_with_everything_kept_deletes_nothing() -> None:
    store, points = filled_store()

    assert store.delete_stale([p.uri for p in points]) == 0
    assert len(store.stored_hashes()) == len(points)


def test_a_point_without_payload_is_stale_whatever_its_name() -> None:
    client = QdrantClient(":memory:")
    store, points = filled_store(client)
    orphan = str(uuid.uuid5(uuid.NAMESPACE_URL, "orphan"))
    client.upsert(NAME, points=[models.PointStruct(id=orphan, vector=[1.0] * 384, payload={})])

    report = store.compare({p.uri: p.content_hash for p in points})
    deleted = store.delete_stale([p.uri for p in points])

    assert report.stale == (orphan,)
    assert deleted == 1


def test_more_points_than_one_scroll_page_are_all_seen() -> None:
    store = VectorStore(QdrantClient(":memory:"), NAME, dim=4)
    store.ensure_collection()
    template = make_points(HashEmbedder(dim=4))[0]
    many = [replace(template, uri=f"u:{n}", content_hash=f"h{n}") for n in range(2300)]

    store.upsert_if_changed(many)

    assert len(store.stored_hashes()) == 2300


# AC-4: the exact search


def test_the_search_is_exact_and_asks_for_the_kind_and_the_limit() -> None:
    client = RecordingClient()
    store, _ = filled_store(client)

    store.search(query_vector("szakács"), "occupation", None, 3)

    (query,) = client.queries
    assert query["search_params"].exact is True
    assert query["limit"] == 3


@pytest.mark.parametrize("kind", ["occupation", "skill"])
def test_only_points_of_the_kind_come_back(kind: Kind) -> None:
    store, points = filled_store()
    of_kind = {p.uri for p in points if p.kind == kind}

    found = store.search(query_vector("szakács konyha szoftver"), kind, None, 100)

    assert {uri for uri, _ in found} == of_kind


def test_the_cosines_are_true_cosines_in_decreasing_order() -> None:
    store, points = filled_store()
    query = query_vector("vevők kiszolgálása")

    found = store.search(query, "skill", None, 100)

    by_uri = {p.uri: p.vector for p in points}
    for uri, cos in found:
        assert cos == pytest.approx(float(unit(query) @ unit(by_uri[uri])), abs=1e-6)
    scores = [cos for _, cos in found]
    assert scores == sorted(scores, reverse=True)


def test_the_filter_keeps_only_the_listed_concepts_of_the_kind() -> None:
    store, points = filled_store()
    skills = [p.uri for p in points if p.kind == "skill"]
    occupation = next(p.uri for p in points if p.kind == "occupation")
    chosen = [skills[3], skills[10], occupation, "u:unknown"]

    found = store.search(query_vector("konyha"), "skill", chosen, 100)

    assert {uri for uri, _ in found} == {skills[3], skills[10]}


def test_an_empty_filter_means_no_candidates_and_never_reaches_qdrant() -> None:
    client = RecordingClient()
    store, _ = filled_store(client)

    empties: list[Collection[str]] = [[], (), set(), frozenset()]
    for empty in empties:
        assert store.search(query_vector("szakács"), "occupation", empty, 5) == []

    assert client.queries == []


def test_no_filter_is_not_the_same_as_an_empty_one() -> None:
    store, _ = filled_store()

    assert store.search(query_vector("szakács"), "occupation", None, 5)


def test_a_filter_of_many_thousand_uris_still_finds_the_few_that_exist() -> None:
    store, points = filled_store()
    present = [p.uri for p in points if p.kind == "skill"][:2]
    huge = [*(f"u:ghost-{n}" for n in range(13_937)), *present]

    found = store.search(query_vector("konyha"), "skill", huge, 100)

    assert {uri for uri, _ in found} == set(present)


def test_a_limit_below_one_gives_nothing() -> None:
    store, _ = filled_store()

    assert store.search(query_vector("szakács"), "occupation", None, 0) == []


def test_equal_cosines_are_ordered_by_uri() -> None:
    store = VectorStore(QdrantClient(":memory:"), NAME)
    store.ensure_collection()
    template = make_points()[-1]
    twins = [
        replace(template, uri=uri, content_hash=uri, kind="skill") for uri in ("u:c", "u:a", "u:b")
    ]
    store.upsert_if_changed(twins)

    found = store.search(template.vector, "skill", None, 10)

    assert [uri for uri, _ in found] == ["u:a", "u:b", "u:c"]
    assert max(cos for _, cos in found) - min(cos for _, cos in found) < 1e-6


def test_cosines_that_differ_by_more_than_rounding_keep_their_own_order() -> None:
    """5e-6 apart is a real difference; only the noise below 6 decimals counts as a tie."""
    store = VectorStore(QdrantClient(":memory:"), NAME)
    store.ensure_collection()
    template = make_points()[-1]

    def at(cosine: float) -> Vectors:
        row = np.zeros(384, dtype=np.float32)
        row[0], row[1] = cosine, np.sqrt(1 - cosine**2)
        return row

    better, worse = at(0.600005), at(0.6)
    store.upsert_if_changed(
        [
            replace(template, uri="u:a", content_hash="a", kind="skill", vector=worse),
            replace(template, uri="u:b", content_hash="b", kind="skill", vector=better),
        ]
    )

    found = store.search(at(1.0), "skill", None, 10)

    assert [uri for uri, _ in found] == ["u:b", "u:a"]


def test_a_vector_of_the_wrong_size_is_refused() -> None:
    store, _ = filled_store()

    with pytest.raises(ValueError, match="alakja"):
        store.search(np.ones(10, dtype=np.float32), "skill", None, 5)


def test_a_hit_without_a_uri_in_its_payload_is_a_damaged_collection() -> None:
    client = QdrantClient(":memory:")
    store, _ = filled_store(client)
    client.overwrite_payload(NAME, payload={"kind": "skill"}, points=[point_id(mini_uri())])

    with pytest.raises(Exception, match="uri"):
        store.search(query_vector("szakács"), "skill", None, 100)


def mini_uri() -> str:
    return next(r.uri for r in mini_records() if r.kind == "skill")


def test_the_vectors_call_leaves_out_unknown_uris() -> None:
    store, points = filled_store()

    found = store.vectors([points[0].uri, "u:unknown"])

    assert list(found) == [points[0].uri]
    assert found[points[0].uri].shape == (384,)


# The connection --------------------------------------------------------------------------------


class _Answer(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = b'{"result": {"exists": true}, "status": "ok", "time": 0.0}'
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        pass


def test_the_connection_ignores_the_proxy_of_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The queries go to the configured address only, and a proxy that is down changes nothing."""
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    with HTTPServer(("127.0.0.1", 0), _Answer) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        client = connect(f"http://127.0.0.1:{server.server_port}", timeout_s=5)
        try:
            found = client.collection_exists("any")
        finally:
            client.close()
            server.shutdown()

    assert found is True


def test_every_part_of_the_product_connects_through_the_same_function() -> None:
    source = Path(esco_hr_agent.__file__).parent

    callers = {
        path.name for path in source.rglob("*.py") if "QdrantClient(" in path.read_text("utf-8")
    }

    assert callers == {"vector_store.py"}
