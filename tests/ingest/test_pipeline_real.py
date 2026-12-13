"""T-13 AC-9 (manual): the whole build from the repository snapshot, the real model, a real Qdrant.

Needs the model files in `data/models` (a missing or damaged file fails the test, it is never
skipped) and a Qdrant server at `QDRANT_URL` (default `http://127.0.0.1:6333`), for example
`docker run --rm -p 127.0.0.1:6333:6333 -v qdrant-data:/qdrant/storage qdrant/qdrant:v1.20.3`.
Run it alone, nothing else heavy on the machine:

    uv run pytest -m "embed and docker" tests/ingest/test_pipeline_real.py -s

The test never touches the real index: it builds into a temporary folder from a copy of the
snapshot that is renamed to the release `v1.2.1-ingest-test`, so its Qdrant collection has a name
of its own, and it deletes that collection before and after. The time of the first run is the
number for `docs/measurements/ingest.md` (limit: 15 minutes, E1 estimate 8.1 minutes).
"""

import json
import os
import shutil
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from qdrant_client import QdrantClient

from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.esco.snapshot_build import manifest_text, snapshot_paths
from esco_hr_agent.esco.source import SnapshotSource, read_manifest
from esco_hr_agent.esco.verify import EXPECTED_COUNTS
from esco_hr_agent.ingest.pipeline import PipelineConfig, lexical_file_name, run_pipeline
from esco_hr_agent.retrieval.bm25 import Bm25Index
from esco_hr_agent.retrieval.embedder import INGEST_THREADS, OnnxE5Embedder
from esco_hr_agent.retrieval.model_files import verify_model_files
from esco_hr_agent.retrieval.vector_store import (
    VectorStore,
    content_hash,
    embedder_collection_name,
)

pytestmark = [pytest.mark.embed, pytest.mark.docker]

REPO_DATA = Path(__file__).resolve().parent.parent.parent / "data"
SOURCE_RELEASE = "v1.2.1"
TEST_RELEASE = "v1.2.1-ingest-test"
LIMIT_SECONDS = 15 * 60
SECOND_RUN_LIMIT_SECONDS = 120


@pytest.fixture(scope="module")
def qdrant() -> Iterator[QdrantClient]:
    client = QdrantClient(url=os.environ.get("QDRANT_URL", "http://127.0.0.1:6333"), timeout=30)
    yield client
    client.close()


@pytest.fixture(scope="module")
def embedder() -> OnnxE5Embedder:
    verify_model_files(REPO_DATA)
    return OnnxE5Embedder.from_files(REPO_DATA, threads=INGEST_THREADS)


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A data folder whose snapshot is the repository one, under the test release name."""
    folder = tmp_path_factory.mktemp("ingest-real")
    source_file, source_manifest = snapshot_paths(REPO_DATA / "snapshot", SOURCE_RELEASE)
    target_file, target_manifest = snapshot_paths(folder / "snapshot", TEST_RELEASE)
    target_file.parent.mkdir(parents=True)
    shutil.copyfile(source_file, target_file)
    declared = read_manifest(source_manifest).model_copy(update={"release": TEST_RELEASE})
    target_manifest.write_text(manifest_text(declared), encoding="utf-8")
    return folder


def test_the_whole_build_runs_within_fifteen_minutes_and_a_second_run_skips_everything(
    data_dir: Path, qdrant: QdrantClient, embedder: OnnxE5Embedder
) -> None:
    config = PipelineConfig(
        data_dir=data_dir, release=TEST_RELEASE, qdrant=qdrant, embedder=embedder
    )
    collection = embedder_collection_name(TEST_RELEASE, embedder)
    if qdrant.collection_exists(collection):
        qdrant.delete_collection(collection)
    try:
        started = time.perf_counter()
        report = run_pipeline(config, log=print)
        elapsed = time.perf_counter() - started
        print(f"\nA teljes build ideje: {elapsed:.1f} s ({elapsed / 60:.1f} perc)")
        assert elapsed < LIMIT_SECONDS

        assert [result.status for result in report.stages] == ["built"] * 3
        index_dir = data_dir / "index"
        with Catalogue.open(index_dir / "catalogue.sqlite", expected_release=TEST_RELEASE) as c:
            assert len(c.uris_of("occupation")) == EXPECTED_COUNTS["occupation"]
            assert len(c.uris_of("skill")) == EXPECTED_COUNTS["skill"]
            uris = {kind: c.uris_of(kind) for kind in ("occupation", "skill")}
        for kind in ("occupation", "skill"):
            for lang in ("hu", "en"):
                loaded = Bm25Index.load(index_dir / lexical_file_name(kind, lang), lang)
                assert loaded.uris == uris[kind]
        store = VectorStore(qdrant, collection)
        assert store.compare(_expected_hashes(data_dir)).is_complete
        assert json.loads((index_dir / "manifest.json").read_text(encoding="utf-8"))["release"] == (
            TEST_RELEASE
        )

        started = time.perf_counter()
        again = run_pipeline(config)
        assert [result.status for result in again.stages] == ["skipped"] * 3
        assert time.perf_counter() - started < SECOND_RUN_LIMIT_SECONDS
    finally:
        if qdrant.collection_exists(collection):
            qdrant.delete_collection(collection)


def _expected_hashes(data_dir: Path) -> dict[str, str]:
    snapshot_file, manifest_file = snapshot_paths(data_dir / "snapshot", TEST_RELEASE)
    source = SnapshotSource(snapshot_file, manifest_file)
    return {record.uri: content_hash(record) for record in source.records()}
