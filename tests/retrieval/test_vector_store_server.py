"""T-12 against a real Qdrant server: what the in-memory client cannot show.

Needs a server at `QDRANT_URL` (default `http://127.0.0.1:6333`), for example
`docker run --rm -p 127.0.0.1:6333:6333 qdrant/qdrant:v1.20.3`, then
`uv run pytest -m docker tests/retrieval/test_vector_store_server.py`. The test writes one
collection of its own and deletes it afterwards. The vectors are random: this is about the server,
not about the quality of the embedder.
"""

import os
import uuid
from collections.abc import Iterator

import numpy as np
import numpy.typing as npt
import pytest
from qdrant_client import QdrantClient

from esco_hr_agent.esco.models import Kind
from esco_hr_agent.retrieval.embedder import DIM
from esco_hr_agent.retrieval.vector_store import PointInput, VectorStore

pytestmark = pytest.mark.docker

SKILLS = 13_939  # the number of skills in ESCO v1.2.1, the largest filter a search can have
OCCUPATIONS = 500
LIMIT = 100

Matrix = npt.NDArray[np.float32]


def _unit_rows(count: int, seed: int) -> Matrix:
    rows = np.random.default_rng(seed).standard_normal((count, DIM)).astype(np.float32)
    return np.asarray(rows / np.linalg.norm(rows, axis=1, keepdims=True), dtype=np.float32)


def _point(number: int, vector: Matrix) -> PointInput:
    kind: Kind = "skill" if number < SKILLS else "occupation"
    return PointInput(
        uri=f"http://example.org/{kind}/{number}",
        kind=kind,
        preferred_label=f"fogalom {number}",
        lang="hu",
        isco_code=None,
        skill_type=None,
        release="v0.0.0",
        content_hash=f"{number:064d}",
        vector=vector,
    )


@pytest.fixture(scope="module")
def vectors() -> Matrix:
    return _unit_rows(SKILLS + OCCUPATIONS, seed=0)


@pytest.fixture(scope="module")
def points(vectors: Matrix) -> list[PointInput]:
    return [_point(number, vector) for number, vector in enumerate(vectors)]


@pytest.fixture(scope="module")
def store(points: list[PointInput]) -> Iterator[VectorStore]:
    client = QdrantClient(url=os.environ.get("QDRANT_URL", "http://127.0.0.1:6333"))
    built = VectorStore(client, f"test_{uuid.uuid4().hex}")
    built.ensure_collection()
    try:
        built.upsert_if_changed(points)
        yield built
    finally:
        client.delete_collection(built.collection)


def test_a_finished_collection_is_complete_and_a_second_run_writes_nothing(
    store: VectorStore, points: list[PointInput]
) -> None:
    store.ensure_collection()
    assert store.compare({point.uri: point.content_hash for point in points}).is_complete
    assert store.upsert_if_changed(points).written == 0


@pytest.mark.parametrize("filtered", [None, SKILLS, 50])
def test_the_search_is_exact_with_and_without_a_filter(
    store: VectorStore, points: list[PointInput], vectors: Matrix, filtered: int | None
) -> None:
    allowed = None if filtered is None else [point.uri for point in points[:filtered]]
    candidates = vectors[: SKILLS if filtered is None else filtered]
    for query in _unit_rows(10, seed=1):
        cosines = candidates @ query
        best = np.sort(cosines)[::-1][:LIMIT]
        found = store.search(query, "skill", allowed, LIMIT)
        numbers = [int(uri.rsplit("/", 1)[-1]) for uri, _ in found]
        assert len(set(numbers)) == len(best)
        # Each score is the true cosine of its own point, and the list holds the best ones.
        assert [score for _, score in found] == pytest.approx(cosines[numbers], abs=1e-5)
        assert [score for _, score in found] == pytest.approx(best, abs=1e-5)


def test_the_stored_vector_is_the_given_one(
    store: VectorStore, points: list[PointInput], vectors: Matrix
) -> None:
    stored = store.vectors([point.uri for point in points[:300]])
    for number in range(300):
        assert stored[points[number].uri] == pytest.approx(vectors[number], abs=1e-6)
