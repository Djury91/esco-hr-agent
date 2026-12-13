"""T-13 AC-1 to AC-8: the ingest pipeline on the mini snapshot, `HashEmbedder`, in-memory Qdrant.

Nothing here needs the model file, Docker or the network. The real build is
`test_pipeline_real.py` (manual).
"""

import errno
import hashlib
import json
import shutil
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ResponseHandlingException
from support.esco import MINI_RELEASE, OCCUPATION_COUNT, SKILL_COUNT, mini_records

from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.esco.models import Description, Kind, Occupation, Skill
from esco_hr_agent.esco.normalise import IngestError
from esco_hr_agent.esco.snapshot import SnapshotError, write_snapshot
from esco_hr_agent.esco.snapshot_build import manifest_text, snapshot_paths
from esco_hr_agent.ingest import cli, pipeline
from esco_hr_agent.ingest.pipeline import (
    PipelineConfig,
    PipelineError,
    QdrantUnavailable,
    UnknownStage,
    ensure_model,
    lexical_file_name,
    run_pipeline,
)
from esco_hr_agent.ingest.report import RunReport, format_report, load_manifest
from esco_hr_agent.retrieval.bm25 import Bm25Index
from esco_hr_agent.retrieval.documents import dense_text
from esco_hr_agent.retrieval.embedder import INGEST_THREADS, HashEmbedder, OnnxE5Embedder, Vectors
from esco_hr_agent.retrieval.model_files import (
    ModelFile,
    ModelFileError,
    ModelSpec,
    model_directory,
)
from esco_hr_agent.retrieval.vector_store import (
    VectorStore,
    content_hash,
    embedder_collection_name,
)

MINI_COUNTS: dict[Kind, int] = {"occupation": OCCUPATION_COUNT, "skill": SKILL_COUNT}
POINTS = OCCUPATION_COUNT + SKILL_COUNT
FOUR_FILES = {
    lexical_file_name(kind, lang) for kind in ("occupation", "skill") for lang in ("hu", "en")
}


class SpyEmbedder(HashEmbedder):
    """A `HashEmbedder` that remembers every call, and can be told to fail on one."""

    def __init__(self, fail_on_call: int | None = None) -> None:
        super().__init__()
        self.calls: list[tuple[list[str], int]] = []
        self.fail_on_call = fail_on_call

    def embed_passages(self, texts: Sequence[str], batch_size: int = 32) -> Vectors:
        self.calls.append((list(texts), batch_size))
        if self.fail_on_call == len(self.calls):
            raise RuntimeError("a beágyazás megszakadt")
        return super().embed_passages(texts, batch_size)

    @property
    def embedded(self) -> int:
        return sum(len(texts) for texts, _ in self.calls)


def write_snapshot_dir(data_dir: Path, records: Sequence[Occupation | Skill]) -> None:
    """A snapshot and its manifest in `<data_dir>/snapshot`, as `ingest snapshot` writes them."""
    snapshot_path, manifest_path = snapshot_paths(data_dir / "snapshot", MINI_RELEASE)
    manifest = write_snapshot(records, snapshot_path, release=MINI_RELEASE)
    manifest_path.write_text(manifest_text(manifest), encoding="utf-8")


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    write_snapshot_dir(tmp_path, mini_records())
    return tmp_path


@pytest.fixture
def qdrant() -> QdrantClient:
    return QdrantClient(":memory:")


def make_config(
    data_dir: Path, qdrant: QdrantClient, embedder: HashEmbedder | None = None, **changes: Any
) -> PipelineConfig:
    config = PipelineConfig(
        data_dir=data_dir,
        qdrant=qdrant,
        embedder=embedder or SpyEmbedder(),
        expected_counts=MINI_COUNTS,
    )
    return replace(config, **changes)


def statuses(report: RunReport) -> dict[str, str]:
    return {result.name: result.status for result in report.stages}


def index_files(data_dir: Path, *, with_manifest: bool = True) -> dict[str, str]:
    """File name -> SHA-256 of everything in the index folder."""
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted((data_dir / "index").iterdir())
        if with_manifest or path.name != "manifest.json"
    }


def collection_of(config: PipelineConfig) -> str:
    assert config.embedder is not None
    return embedder_collection_name(MINI_RELEASE, config.embedder)


def expected_hashes() -> dict[str, str]:
    return {record.uri: content_hash(record) for record in mini_records()}


def changed_skill(records: list[Occupation | Skill]) -> list[Occupation | Skill]:
    """The records with one skill's Hungarian description rewritten."""
    out = list(records)
    for number, record in enumerate(out):
        if isinstance(record, Skill) and record.description.hu:
            out[number] = record.model_copy(update={"description": Description(hu="Új leírás.")})
            return out
    raise AssertionError("no skill with a description")


def without_last_skill(records: list[Occupation | Skill]) -> list[Occupation | Skill]:
    """The records without the last skill, and without the links to it."""
    dropped = records[-1]
    assert isinstance(dropped, Skill)
    kept: list[Occupation | Skill] = []
    for record in records[:-1]:
        if isinstance(record, Occupation):
            record = record.model_copy(
                update={
                    "essential_skills": [u for u in record.essential_skills if u != dropped.uri],
                    "optional_skills": [u for u in record.optional_skills if u != dropped.uri],
                }
            )
        kept.append(record)
    return kept


# AC-1: the stages and their outputs --------------------------------------------------------------


def test_a_full_run_builds_every_output(data_dir: Path, qdrant: QdrantClient) -> None:
    config = make_config(data_dir, qdrant)
    report = run_pipeline(config)

    assert [result.name for result in report.stages] == ["catalogue", "lexical", "dense"]
    assert set(statuses(report).values()) == {"built"}
    assert set(index_files(data_dir)) == {"catalogue.sqlite", "manifest.json", *FOUR_FILES}
    with Catalogue.open(
        data_dir / "index" / "catalogue.sqlite", expected_release=MINI_RELEASE
    ) as c:
        assert len(c.uris_of("occupation")) == OCCUPATION_COUNT
        assert len(c.uris_of("skill")) == SKILL_COUNT
    for kind in ("occupation", "skill"):
        for lang in ("hu", "en"):
            index = Bm25Index.load(data_dir / "index" / lexical_file_name(kind, lang), lang)
            assert len(index.uris) == (OCCUPATION_COUNT if kind == "occupation" else SKILL_COUNT)
    store = VectorStore(qdrant, collection_of(config))
    assert store.compare(expected_hashes()).is_complete


def test_the_dense_collection_has_the_name_of_the_t12_rule(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    config = make_config(data_dir, qdrant)
    run_pipeline(config)
    assert [c.name for c in qdrant.get_collections().collections] == [collection_of(config)]


def test_nothing_is_written_when_the_snapshot_is_missing(
    tmp_path: Path, qdrant: QdrantClient
) -> None:
    with pytest.raises(IngestError, match="uv run poe ingest snapshot"):
        run_pipeline(make_config(tmp_path, qdrant))
    assert not (tmp_path / "index").exists()


# AC-2: idempotence from the content --------------------------------------------------------------


def test_the_second_run_skips_every_stage(data_dir: Path, qdrant: QdrantClient) -> None:
    embedder = SpyEmbedder()
    config = make_config(data_dir, qdrant, embedder)
    run_pipeline(config)
    before = index_files(data_dir, with_manifest=False)
    embedded_before = embedder.embedded

    report = run_pipeline(config)

    assert set(statuses(report).values()) == {"skipped"}
    assert embedder.embedded == embedded_before
    assert index_files(data_dir, with_manifest=False) == before
    assert format_report(report).count("kihagyva") == 3


def test_a_changed_record_rebuilds_the_files_and_re_embeds_only_that_record(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    embedder = SpyEmbedder()
    config = make_config(data_dir, qdrant, embedder)
    run_pipeline(config)
    embedder.calls.clear()
    write_snapshot_dir(data_dir, changed_skill(mini_records()))

    report = run_pipeline(config)

    assert statuses(report) == {"catalogue": "built", "lexical": "built", "dense": "built"}
    assert embedder.embedded == 1
    assert embedder.calls[0][0][0] == dense_text(
        next(r for r in changed_skill(mini_records()) if r not in mini_records())
    )
    changed = {r.uri: content_hash(r) for r in changed_skill(mini_records())}
    assert VectorStore(qdrant, collection_of(config)).compare(changed).is_complete


def test_a_missing_index_file_rebuilds_only_its_stage(data_dir: Path, qdrant: QdrantClient) -> None:
    config = make_config(data_dir, qdrant)
    run_pipeline(config)
    (data_dir / "index" / lexical_file_name("skill", "hu")).unlink()

    report = run_pipeline(config)

    assert statuses(report) == {"catalogue": "skipped", "lexical": "built", "dense": "skipped"}
    assert (data_dir / "index" / lexical_file_name("skill", "hu")).is_file()


def test_a_damaged_index_file_is_rebuilt(data_dir: Path, qdrant: QdrantClient) -> None:
    config = make_config(data_dir, qdrant)
    run_pipeline(config)
    target = data_dir / "index" / "catalogue.sqlite"
    target.write_bytes(target.read_bytes()[:100])

    report = run_pipeline(config)

    assert statuses(report)["catalogue"] == "built"
    with Catalogue.open(target, expected_release=MINI_RELEASE) as opened:
        assert len(opened.uris_of("skill")) == SKILL_COUNT


def test_a_file_of_another_snapshot_under_an_edited_manifest_is_rebuilt(
    data_dir: Path, qdrant: QdrantClient, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """The manifest was made to match the foreign file; the URIs in it still give it away."""
    config = make_config(data_dir, qdrant)
    run_pipeline(config)
    other = tmp_path_factory.mktemp("other")
    write_snapshot_dir(other, without_last_skill(mini_records()))
    smaller = make_config(other, QdrantClient(":memory:"))
    run_pipeline(
        replace(smaller, expected_counts={"occupation": 5, "skill": SKILL_COUNT - 1}), ["catalogue"]
    )
    foreign = other / "index" / "catalogue.sqlite"
    target = data_dir / "index" / "catalogue.sqlite"
    shutil.copyfile(foreign, target)
    manifest = json.loads((data_dir / "index" / "manifest.json").read_text(encoding="utf-8"))
    manifest["stages"]["catalogue"]["outputs"]["catalogue.sqlite"] = hashlib.sha256(
        target.read_bytes()
    ).hexdigest()
    (data_dir / "index" / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    report = run_pipeline(config)

    assert statuses(report)["catalogue"] == "built"
    with Catalogue.open(target, expected_release=MINI_RELEASE) as opened:
        assert len(opened.uris_of("skill")) == SKILL_COUNT


def test_a_valid_index_file_with_other_content_is_rebuilt(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    """Same URIs, same format, other words in it: only the recorded SHA-256 tells."""
    config = make_config(data_dir, qdrant)
    run_pipeline(config)
    target = data_dir / "index" / lexical_file_name("skill", "hu")
    before = Bm25Index.load(target, "hu")
    skills = [r for r in changed_skill(mini_records()) if isinstance(r, Skill)]
    Bm25Index.build(skills, "hu").save(target)
    assert Bm25Index.load(target, "hu").uris == before.uris

    assert statuses(run_pipeline(config))["lexical"] == "built"


def test_a_lexical_file_of_other_concepts_under_an_edited_manifest_is_rebuilt(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    config = make_config(data_dir, qdrant)
    run_pipeline(config)
    target = data_dir / "index" / lexical_file_name("skill", "hu")
    skills = [r for r in without_last_skill(mini_records()) if isinstance(r, Skill)]
    Bm25Index.build(skills, "hu").save(target)
    manifest_path = data_dir / "index" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["stages"]["lexical"]["outputs"][target.name] = hashlib.sha256(
        target.read_bytes()
    ).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    assert statuses(run_pipeline(config))["lexical"] == "built"
    assert len(Bm25Index.load(target, "hu").uris) == SKILL_COUNT


def test_a_rebuild_that_is_cut_leaves_no_entry_of_the_old_build(
    data_dir: Path, qdrant: QdrantClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_config(data_dir, qdrant)
    run_pipeline(config)
    (data_dir / "index" / lexical_file_name("skill", "hu")).unlink()

    def cut(self: Bm25Index, path: Path) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(Bm25Index, "save", cut)
    with pytest.raises(KeyboardInterrupt):
        run_pipeline(config)

    manifest = load_manifest(data_dir / "index" / "manifest.json")
    assert manifest is not None
    assert set(manifest.stages) == {"catalogue", "dense"}


def test_a_collection_that_loses_a_point_during_the_run_is_not_called_finished(
    data_dir: Path,
) -> None:
    class LossyClient(QdrantClient):
        def upsert(self, *args: Any, **kwargs: Any) -> Any:
            return super().upsert(*args, **{**kwargs, "points": kwargs["points"][1:]})

    with pytest.raises(PipelineError, match="hiányzik 1"):
        run_pipeline(make_config(data_dir, LossyClient(":memory:")))

    manifest = load_manifest(data_dir / "index" / "manifest.json")
    assert manifest is not None
    assert "dense" not in manifest.stages


def test_a_missing_or_broken_manifest_rebuilds_the_files_but_not_the_points(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    embedder = SpyEmbedder()
    config = make_config(data_dir, qdrant, embedder)
    run_pipeline(config)
    embedder.calls.clear()
    (data_dir / "index" / "manifest.json").write_text("{kaputt", encoding="utf-8")

    report = run_pipeline(config)

    assert statuses(report) == {"catalogue": "built", "lexical": "built", "dense": "built"}
    assert embedder.embedded == 0
    assert load_manifest(data_dir / "index" / "manifest.json") is not None


def test_an_emptied_collection_is_filled_again_although_the_manifest_says_done(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    embedder = SpyEmbedder()
    config = make_config(data_dir, qdrant, embedder)
    run_pipeline(config)
    embedder.calls.clear()
    qdrant.delete_collection(collection_of(config))

    report = run_pipeline(config)

    assert statuses(report)["dense"] == "built"
    assert embedder.embedded == POINTS
    assert VectorStore(qdrant, collection_of(config)).compare(expected_hashes()).is_complete


def test_a_point_that_the_snapshot_no_longer_has_is_deleted(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    config = make_config(data_dir, qdrant)
    run_pipeline(config)
    write_snapshot_dir(data_dir, without_last_skill(mini_records()))
    config = replace(config, expected_counts={"occupation": 5, "skill": SKILL_COUNT - 1})

    run_pipeline(config)

    kept = {r.uri: content_hash(r) for r in without_last_skill(mini_records())}
    assert VectorStore(qdrant, collection_of(config)).compare(kept).is_complete


def test_a_change_in_the_code_of_a_stage_rebuilds_that_stage(
    data_dir: Path, qdrant: QdrantClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_config(data_dir, qdrant)
    run_pipeline(config)
    original = pipeline._source_bytes

    def edited(module_name: str) -> bytes:
        suffix = b"# edited" if module_name == "esco_hr_agent.retrieval.bm25" else b""
        return original(module_name) + suffix

    monkeypatch.setattr(pipeline, "_source_bytes", edited)

    report = run_pipeline(config)

    assert statuses(report) == {"catalogue": "skipped", "lexical": "built", "dense": "skipped"}


def test_line_endings_do_not_change_the_code_fingerprint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    module = tmp_path / "sample_mod.py"
    module.write_bytes(b"x = 1\r\ny = 2\r\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    assert pipeline._source_bytes("sample_mod") == b"x = 1\ny = 2\n"


# AC-3: threads, batches, order, collection -------------------------------------------------------


def test_the_dense_stage_embeds_in_batches_of_32_in_length_order(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    embedder = SpyEmbedder()
    run_pipeline(make_config(data_dir, qdrant, embedder, chunk_size=10))

    assert len(embedder.calls) == 4
    assert {batch_size for _, batch_size in embedder.calls} == {32}
    lengths = [len(text) for texts, _ in embedder.calls for text in texts]
    assert lengths == sorted(lengths)
    assert len(lengths) == POINTS


def test_the_remaining_time_follows_the_text_length_not_the_number_of_records() -> None:
    """Short texts come first: after half of the records most of the work is still ahead."""
    lengths = [10, 10, 40, 60]
    assert pipeline.remaining_seconds(elapsed=2.0, lengths=lengths, finished=2) == 10.0
    assert pipeline.remaining_seconds(elapsed=12.0, lengths=lengths, finished=4) == 0.0


def test_the_real_embedder_is_loaded_with_eight_threads_after_the_file_check(
    data_dir: Path, qdrant: QdrantClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    def fake_from_files(data: Path, *, threads: int, precision: str = "fp32") -> HashEmbedder:
        seen["threads"] = threads
        seen["checked_first"] = seen.get("checked") == data
        return HashEmbedder()

    monkeypatch.setattr(pipeline, "verify_model_files", lambda data: seen.update(checked=data))
    monkeypatch.setattr(OnnxE5Embedder, "from_files", fake_from_files)

    run_pipeline(
        make_config(data_dir, qdrant, embedder=None, embedder_none=True)
        if False
        else replace(make_config(data_dir, qdrant), embedder=None),
        ["dense"],
    )

    assert seen["threads"] == INGEST_THREADS == 8
    assert seen["checked_first"] is True


# AC-4: the model file ----------------------------------------------------------------------------


def test_a_missing_model_file_stops_the_dense_stage_and_names_the_file(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    config = replace(make_config(data_dir, qdrant), embedder=None)
    with pytest.raises(ModelFileError, match=r"onnx/model\.onnx"):
        run_pipeline(config, ["dense"])
    assert qdrant.get_collections().collections == []


def test_a_wrong_model_file_stops_the_dense_stage(data_dir: Path, qdrant: QdrantClient) -> None:
    folder = model_directory(data_dir)
    (folder / "onnx").mkdir(parents=True)
    (folder / "onnx" / "model.onnx").write_bytes(b"not the model")
    config = replace(make_config(data_dir, qdrant), embedder=None)
    with pytest.raises(ModelFileError, match="nem a rögzített"):
        run_pipeline(config, ["dense"])


def test_a_killed_download_leaves_no_part_file_behind(data_dir: Path, qdrant: QdrantClient) -> None:
    folder = model_directory(data_dir) / "onnx"
    folder.mkdir(parents=True)
    leftover = folder / ".model.onnx.abc123.part"
    leftover.write_bytes(b"half")
    config = replace(make_config(data_dir, qdrant), embedder=None)
    with pytest.raises(ModelFileError):
        run_pipeline(config, ["dense"])
    assert not leftover.exists()


TINY = b"tiny model"
TINY_SPEC = ModelSpec(
    repo="test/tiny",
    revision="0123456789abcdef",
    files=(ModelFile("onnx/model.onnx", len(TINY), hashlib.sha256(TINY).hexdigest()),),
)


def flaky_client(failures: int) -> tuple[httpx.Client, list[int]]:
    requests: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(1)
        if len(requests) <= failures:
            return httpx.Response(503)
        return httpx.Response(200, content=TINY, headers={"Content-Length": str(len(TINY))})

    return httpx.Client(transport=httpx.MockTransport(handler)), requests


def test_the_model_download_is_tried_at_most_three_times(tmp_path: Path) -> None:
    client, requests = flaky_client(failures=2)
    folder = ensure_model(tmp_path, client, TINY_SPEC)
    assert (folder / "onnx" / "model.onnx").read_bytes() == TINY
    assert len(requests) == 3

    failing, failed_requests = flaky_client(failures=99)
    with pytest.raises(ModelFileError, match="HTTP 503"):
        ensure_model(tmp_path / "other", failing, TINY_SPEC)
    assert len(failed_requests) == 3


# AC-5: a bad snapshot stops the run, nothing is built --------------------------------------------


def snapshot_files(data_dir: Path) -> tuple[Path, Path]:
    return snapshot_paths(data_dir / "snapshot", MINI_RELEASE)


def test_a_snapshot_file_with_another_hash_stops_the_run(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    path, _ = snapshot_files(data_dir)
    path.write_bytes(path.read_bytes() + b"x")
    with pytest.raises(SnapshotError):
        run_pipeline(make_config(data_dir, qdrant))
    assert not (data_dir / "index").exists()
    assert qdrant.get_collections().collections == []


def test_a_manifest_with_a_wrong_content_hash_stops_the_run(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    _, manifest_path = snapshot_files(data_dir)
    declared = json.loads(manifest_path.read_text(encoding="utf-8"))
    declared["content_sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(declared), encoding="utf-8")
    with pytest.raises(SnapshotError, match="tartalmának hash-e"):
        run_pipeline(make_config(data_dir, qdrant))
    assert not (data_dir / "index").exists()


def test_a_snapshot_of_another_release_stops_the_run(data_dir: Path, qdrant: QdrantClient) -> None:
    _, manifest_path = snapshot_files(data_dir)
    declared = json.loads(manifest_path.read_text(encoding="utf-8"))
    declared["release"] = "v9.9.9"
    manifest_path.write_text(json.dumps(declared), encoding="utf-8")
    with pytest.raises(SnapshotError, match=r"v9\.9\.9"):
        run_pipeline(make_config(data_dir, qdrant))
    assert not (data_dir / "index").exists()


def test_a_link_to_a_skill_outside_the_snapshot_stops_the_run(
    tmp_path: Path, qdrant: QdrantClient
) -> None:
    records = mini_records()
    first = next(r for r in records if isinstance(r, Occupation))
    broken = first.model_copy(
        update={"essential_skills": [*first.essential_skills, "http://x/skill/missing"]}
    )
    write_snapshot_dir(tmp_path, [broken if r is first else r for r in records])
    with pytest.raises(IngestError, match="nincs a kiadásban"):
        run_pipeline(make_config(tmp_path, qdrant))
    assert not (tmp_path / "index").exists()


def test_the_counts_of_the_full_release_are_the_default(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    with pytest.raises(IngestError, match="Hibás darabszám"):
        run_pipeline(make_config(data_dir, qdrant, expected_counts=None))
    assert not (data_dir / "index").exists()


# AC-6: a cut run goes on -------------------------------------------------------------------------


def test_a_cut_dense_stage_is_continued_with_the_missing_records_only(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    config = make_config(data_dir, qdrant, SpyEmbedder(fail_on_call=3), chunk_size=10)
    with pytest.raises(RuntimeError, match="megszakadt"):
        run_pipeline(config)
    manifest = load_manifest(data_dir / "index" / "manifest.json")
    assert manifest is not None
    assert set(manifest.stages) == {"catalogue", "lexical"}
    assert len(VectorStore(qdrant, collection_of(config)).stored_hashes()) == 20

    resumed = SpyEmbedder()
    report = run_pipeline(replace(config, embedder=resumed))

    assert statuses(report) == {"catalogue": "skipped", "lexical": "skipped", "dense": "built"}
    assert resumed.embedded == POINTS - 20
    assert VectorStore(qdrant, collection_of(config)).compare(expected_hashes()).is_complete


def test_a_cut_lexical_stage_starts_again_and_leftover_temporary_files_go(
    data_dir: Path, qdrant: QdrantClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_config(data_dir, qdrant)
    original = Bm25Index.save
    saved: list[Path] = []

    def cut(self: Bm25Index, path: Path) -> None:
        if len(saved) == 2:
            raise KeyboardInterrupt
        saved.append(path)
        original(self, path)

    monkeypatch.setattr(Bm25Index, "save", cut)
    with pytest.raises(KeyboardInterrupt):
        run_pipeline(config)
    monkeypatch.undo()
    stray = data_dir / "index" / ".bm25-skill-hu.npz.zz9.tmp"
    stray.write_bytes(b"half")
    manifest = load_manifest(data_dir / "index" / "manifest.json")
    assert manifest is not None
    assert set(manifest.stages) == {"catalogue"}

    report = run_pipeline(config)

    assert statuses(report) == {"catalogue": "skipped", "lexical": "built", "dense": "built"}
    assert not stray.exists()
    assert set(index_files(data_dir)) == {"catalogue.sqlite", "manifest.json", *FOUR_FILES}


# AC-7: the report --------------------------------------------------------------------------------


def test_the_manifest_holds_counts_times_collection_embedder_and_release(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    config = make_config(data_dir, qdrant)
    report = run_pipeline(config)
    manifest = load_manifest(data_dir / "index" / "manifest.json")

    assert manifest is not None
    assert manifest.release == MINI_RELEASE
    assert manifest.last_run == {"catalogue": "built", "lexical": "built", "dense": "built"}
    assert manifest.stages["catalogue"].counts == MINI_COUNTS
    assert sorted(manifest.stages["lexical"].counts) == sorted(FOUR_FILES)
    assert manifest.stages["lexical"].counts[lexical_file_name("skill", "en")] == SKILL_COUNT
    dense = manifest.stages["dense"]
    assert dense.collection == collection_of(config)
    assert dense.embedder is not None
    assert (dense.embedder.model, dense.embedder.revision, dense.embedder.precision) == (
        "test/hash-embedder",
        "1",
        "none",
    )
    assert dense.counts == {"points": POINTS, "embedded": POINTS, "deleted": 0}
    for entry in manifest.stages.values():
        assert entry.seconds >= 0
    recorded = {**manifest.stages["catalogue"].outputs, **manifest.stages["lexical"].outputs}
    assert recorded == {k: v for k, v in index_files(data_dir).items() if k != "manifest.json"}
    assert report.manifest == manifest


def test_the_console_report_names_the_collection_the_embedder_and_the_times(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    config = make_config(data_dir, qdrant)
    text = format_report(run_pipeline(config))
    assert collection_of(config) in text
    assert "test/hash-embedder" in text
    assert "pontosság none" in text
    assert MINI_RELEASE in text
    assert text.count(" s") >= 3
    assert "felépítve" in text


def test_the_report_of_a_partial_run_says_which_stages_are_not_ready(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    config = make_config(data_dir, qdrant)
    run_pipeline(config)
    same = format_report(run_pipeline(config, ["lexical"]))
    assert same.count("most nem futott; korábban elkészült") == 2
    assert "FIGYELEM" not in same

    write_snapshot_dir(data_dir, changed_skill(mini_records()))
    other = format_report(run_pipeline(config, ["lexical"]))
    assert other.count("ehhez a snapshothoz még nem készült el") == 2
    assert "FIGYELEM: az index nem teljes. Futtasd: uv run poe ingest" in other
    assert collection_of(config) not in other


def test_a_new_snapshot_drops_the_entries_of_the_old_one(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    config = make_config(data_dir, qdrant)
    run_pipeline(config)
    write_snapshot_dir(data_dir, changed_skill(mini_records()))
    run_pipeline(config, ["lexical"])
    manifest = load_manifest(data_dir / "index" / "manifest.json")
    assert manifest is not None
    assert set(manifest.stages) == {"lexical"}


# AC-8: one stage; an unknown name ----------------------------------------------------------------


def test_one_stage_can_run_alone(data_dir: Path, qdrant: QdrantClient) -> None:
    report = run_pipeline(make_config(data_dir, qdrant), ["lexical"])
    assert [result.name for result in report.stages] == ["lexical"]
    assert set(index_files(data_dir)) == {"manifest.json", *FOUR_FILES}
    assert qdrant.get_collections().collections == []


def test_stages_run_in_pipeline_order_whatever_the_order_given(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    report = run_pipeline(make_config(data_dir, qdrant), ["dense", "catalogue"])
    assert [result.name for result in report.stages] == ["catalogue", "dense"]


def test_an_unknown_stage_is_an_error_and_nothing_is_read_or_written(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    with pytest.raises(UnknownStage, match="Ismeretlen szakasz: sparse"):
        run_pipeline(make_config(data_dir, qdrant), ["lexical", "sparse"])
    assert not (data_dir / "index").exists()


# Operator errors ---------------------------------------------------------------------------------


class DownQdrant(QdrantClient):
    def __init__(self) -> None:
        super().__init__(":memory:")

    def collection_exists(self, *args: Any, **kwargs: Any) -> bool:
        raise ResponseHandlingException(ConnectionRefusedError("elutasítva"))


def test_a_missing_qdrant_is_a_clear_error_that_keeps_the_files(data_dir: Path) -> None:
    with pytest.raises(QdrantUnavailable, match="Qdrant nem érhető el"):
        run_pipeline(make_config(data_dir, DownQdrant()))
    manifest = load_manifest(data_dir / "index" / "manifest.json")
    assert manifest is not None
    assert set(manifest.stages) == {"catalogue", "lexical"}


def test_a_collection_of_the_wrong_shape_is_reported_with_what_to_do(
    data_dir: Path, qdrant: QdrantClient
) -> None:
    config = make_config(data_dir, qdrant)
    from qdrant_client import models

    qdrant.create_collection(
        collection_of(config),
        vectors_config=models.VectorParams(size=8, distance=models.Distance.DOT),
    )
    with pytest.raises(PipelineError, match="törli a Qdrantban"):
        run_pipeline(config)


def test_a_full_disk_is_a_clear_error(
    data_dir: Path, qdrant: QdrantClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(self: Bm25Index, path: Path) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(Bm25Index, "save", full)
    with pytest.raises(PipelineError, match="szabad hely a lemezen"):
        run_pipeline(make_config(data_dir, qdrant))


# The command line --------------------------------------------------------------------------------


def hook_for(qdrant: QdrantClient, embedder: HashEmbedder | None) -> Callable[..., Any]:
    return lambda config: replace(
        config, qdrant=qdrant, embedder=embedder, expected_counts=MINI_COUNTS
    )


@pytest.fixture
def cli_env(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    return data_dir


def test_a_bare_ingest_runs_the_whole_pipeline(
    cli_env: Path, qdrant: QdrantClient, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main([], config_hook=hook_for(qdrant, SpyEmbedder())) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "felépítve" in out
    assert set(index_files(cli_env)) == {"catalogue.sqlite", "manifest.json", *FOUR_FILES}


@pytest.mark.parametrize("argv", [["lexical"], ["all", "--stage", "lexical"]])
def test_a_stage_command_runs_only_that_stage(
    cli_env: Path, qdrant: QdrantClient, argv: list[str]
) -> None:
    assert cli.main(argv, config_hook=hook_for(qdrant, SpyEmbedder())) == cli.EXIT_OK
    assert set(index_files(cli_env)) == {"manifest.json", *FOUR_FILES}


def test_an_unknown_stage_exits_with_a_hungarian_message_and_no_traceback(
    cli_env: Path, qdrant: QdrantClient, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.main(["all", "--stage", "sparse"], config_hook=hook_for(qdrant, SpyEmbedder()))
    err = capsys.readouterr().err
    assert code == cli.EXIT_STOPPED
    assert "HIBA: Ismeretlen szakasz: sparse" in err
    assert "Traceback" not in err


def test_a_missing_model_file_exits_non_zero_with_the_file_and_the_remedy(
    cli_env: Path, qdrant: QdrantClient, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.main(["dense"], config_hook=hook_for(qdrant, None))
    err = capsys.readouterr().err
    assert code == cli.EXIT_STOPPED
    assert "onnx/model.onnx" in err
    assert "--download-model" in err
    assert "Traceback" not in err


def test_a_missing_qdrant_exits_non_zero_without_a_traceback(
    cli_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.main(["all"], config_hook=hook_for(DownQdrant(), SpyEmbedder()))
    err = capsys.readouterr().err
    assert code == cli.EXIT_STOPPED
    assert "Qdrant" in err
    assert "Traceback" not in err


def test_a_bad_snapshot_exits_non_zero_and_builds_nothing(
    cli_env: Path, qdrant: QdrantClient, capsys: pytest.CaptureFixture[str]
) -> None:
    path, _ = snapshot_files(cli_env)
    path.write_bytes(b"damaged")
    assert cli.main([], config_hook=hook_for(qdrant, SpyEmbedder())) == cli.EXIT_STOPPED
    assert "HIBA" in capsys.readouterr().err
    assert not (cli_env / "index").exists()


@pytest.mark.parametrize("command", ["fetch", "check", "snapshot"])
def test_the_earlier_commands_still_exist(command: str) -> None:
    assert cli._build_parser().parse_args([command]).command == command
