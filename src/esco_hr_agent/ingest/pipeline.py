"""The ingest pipeline: snapshot check, catalogue, lexical indexes, dense index (DESIGN 10.2, 12.1).

`run_pipeline` reads the snapshot in the repository, verifies it, and builds from it, in this
order: the SQLite catalogue, the four BM25 files (kind x language), the Qdrant collection. Nothing
is written before the snapshot passed its checks (the file hash, the counts, the links, the
content hash of the manifest).

How a stage decides that it has nothing to do (it never believes the manifest alone):

- The manifest entry must name the same `input`: a hash of the snapshot content, of the source of
  the modules the stage's output depends on (line endings folded, so a Windows and a Linux
  checkout agree) and of the library versions. A new snapshot, an edited tokenizer or a changed
  label rule rebuilds the stage.
- Every output file must exist and have the SHA-256 the manifest recorded, so a missing, cut or
  replaced file rebuilds the stage.
- The content must fit the snapshot: the catalogue holds its URIs, each BM25 file holds the URIs
  of its kind in its own language. This catches a file from another snapshot under a manifest that
  was edited to match.
- The dense stage always asks Qdrant (`stored_hashes`, `compare`), so an emptied or changed
  collection is refilled; it embeds only the records whose `content_hash` is not stored. The
  manifest entry of that stage is a record of the build, not a reason to skip.

What it cannot notice: a change in the embedder code or in the ONNX runtime that alters the
vectors while the model pin stays (a point with the right hash keeps its old vector); a point
whose vector was altered on the server while its payload stayed; a library other than the ones
named in `_LIBRARIES` changing the output. The operator drops the collection (or the index folder)
after such a change.

The manifest is written after each finished stage and never names an output that does not exist
yet: a stage drops its own entry before it starts rebuilding. A run cut at any point leaves the
finished stages as they were; the cut stage starts again (the BM25 files and the catalogue are
written under a temporary name and moved, the dense stage continues where the collection stands).
"""

import errno
import hashlib
import importlib.metadata
import importlib.util
import json
import sqlite3
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import batched
from pathlib import Path
from typing import get_args

import httpx
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ApiException

from esco_hr_agent.config import Settings
from esco_hr_agent.esco import fetch
from esco_hr_agent.esco.catalogue import Catalogue, CatalogueError, build_catalogue
from esco_hr_agent.esco.models import Kind, Occupation, Skill
from esco_hr_agent.esco.normalise import IngestError
from esco_hr_agent.esco.snapshot import SnapshotError, snapshot_content
from esco_hr_agent.esco.snapshot_build import snapshot_paths
from esco_hr_agent.esco.source import SnapshotSource, read_manifest
from esco_hr_agent.esco.verify import EXPECTED_COUNTS, verify
from esco_hr_agent.ingest.report import (
    MANIFEST_NAME,
    EmbedderInfo,
    Manifest,
    RunReport,
    StageEntry,
    StageName,
    StageResult,
    load_manifest,
    save_manifest,
)
from esco_hr_agent.retrieval.bm25 import Bm25Index, IndexFileError, Lang
from esco_hr_agent.retrieval.documents import dense_text
from esco_hr_agent.retrieval.embedder import (
    DEFAULT_BATCH_SIZE,
    INGEST_THREADS,
    Embedder,
    OnnxE5Embedder,
)
from esco_hr_agent.retrieval.model_files import (
    E5_SMALL_FP32,
    ModelFileError,
    ModelSpec,
    ensure_model_files,
    model_directory,
    verify_model_files,
)
from esco_hr_agent.retrieval.vector_store import (
    CollectionMismatch,
    VectorStore,
    content_hash,
    embedder_collection_name,
    point_from_record,
)

STAGES: tuple[StageName, ...] = get_args(StageName)
CATALOGUE_FILE = "catalogue.sqlite"
DENSE_CHUNK = 256
MODEL_ATTEMPTS = 3
_KINDS: tuple[Kind, ...] = get_args(Kind)
_LANGS: tuple[Lang, ...] = get_args(Lang)
_CODE: dict[StageName, tuple[str, ...]] = {
    "catalogue": ("esco_hr_agent.esco.catalogue", "esco_hr_agent.esco.models", __name__),
    "lexical": (
        "esco_hr_agent.retrieval.bm25",
        "esco_hr_agent.retrieval.documents",
        "esco_hr_agent.esco.models",
        __name__,
    ),
    "dense": (),
}
_LIBRARIES: dict[StageName, tuple[str, ...]] = {
    "catalogue": (),
    "lexical": ("bm25s", "PyStemmer", "numpy"),
    "dense": (),
}
_QDRANT_TIMEOUT_S = 30
_MODEL_TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=60.0, pool=10.0)

Log = Callable[[str], None]


class PipelineError(Exception):
    """The run cannot go on; the message is for the operator and says what to do."""


class UnknownStage(PipelineError):  # noqa: N818 (a state of the command line, not an error class)
    """The name given to `--stage` is not a stage."""


class QdrantUnavailable(PipelineError):  # noqa: N818 (a state, as in the vector store)
    """Qdrant does not answer, or answers with an error."""


def _ignore(_message: str) -> None:
    return None


@dataclass(frozen=True)
class PipelineConfig:
    """Where things are. `qdrant` and `embedder` are for tests; the real run builds its own.

    `expected_counts` defaults to the totals of the full release (a test passes the mini ones).
    """

    data_dir: Path
    release: str = fetch.DEFAULT_RELEASE
    qdrant_url: str = field(default_factory=lambda: Settings().qdrant_url)
    expected_counts: Mapping[Kind, int] | None = None
    qdrant: QdrantClient | None = None
    embedder: Embedder | None = None
    download_model: bool = False
    chunk_size: int = DENSE_CHUNK

    @property
    def snapshot_dir(self) -> Path:
        return self.data_dir / "snapshot"

    @property
    def index_dir(self) -> Path:
        return self.data_dir / "index"

    @property
    def manifest_path(self) -> Path:
        return self.index_dir / MANIFEST_NAME

    @classmethod
    def from_settings(cls, settings: Settings, *, download_model: bool = False) -> "PipelineConfig":
        return cls(
            data_dir=settings.data_dir,
            qdrant_url=settings.qdrant_url,
            download_model=download_model,
        )


def lexical_file_name(kind: Kind, lang: Lang) -> str:
    """The BM25 file of a kind and a language, in the index folder."""
    return f"bm25-{kind}-{lang}.npz"


# The snapshot ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Snapshot:
    records: list[Occupation | Skill]
    content_sha256: str
    occupations: int
    skills: int

    def of_kind(self, kind: Kind) -> list[Occupation | Skill]:
        return [record for record in self.records if record.kind == kind]

    def uris_of(self, kind: Kind) -> tuple[str, ...]:
        return tuple(sorted(record.uri for record in self.of_kind(kind)))


def _load_snapshot(config: PipelineConfig) -> _Snapshot:
    """Read the snapshot and check it fully; raise before anything is written if it is wrong."""
    snapshot_path, manifest_path = snapshot_paths(config.snapshot_dir, config.release)
    if not (snapshot_path.is_file() and manifest_path.is_file()):
        raise IngestError(
            f"Nincs snapshot a(z) {config.release} kiadáshoz: {config.snapshot_dir}. "
            "Készítsd el: uv run poe ingest snapshot"
        )
    declared = read_manifest(manifest_path)
    source = SnapshotSource(snapshot_path, manifest_path)
    if source.release != config.release:
        raise SnapshotError(
            f"A snapshot kiadása {source.release}, de {config.release} van beállítva."
        )
    records = list(source.records())
    verify(records, EXPECTED_COUNTS if config.expected_counts is None else config.expected_counts)
    content = hashlib.sha256(snapshot_content(records)).hexdigest()
    if content != declared.content_sha256:
        raise SnapshotError(
            "A snapshot tartalmának hash-e eltér a manifestben állótól: "
            f"várt {declared.content_sha256}, kapott {content}."
        )
    return _Snapshot(records, content, declared.occupations, declared.skills)


# What a stage depends on -------------------------------------------------------------------------


def _source_bytes(module_name: str) -> bytes:
    """The source of a module with LF line endings (a checkout may have CRLF)."""
    spec = importlib.util.find_spec(module_name)
    if spec is None or spec.origin is None:
        raise PipelineError(f"A(z) {module_name} modul forrása nem található.")
    return Path(spec.origin).read_bytes().replace(b"\r\n", b"\n")


def _stage_key(stage: StageName, snapshot: _Snapshot, *extra: str) -> str:
    parts = [
        snapshot.content_sha256,
        *(hashlib.sha256(_source_bytes(name)).hexdigest() for name in _CODE[stage]),
        *(f"{name}=={importlib.metadata.version(name)}" for name in _LIBRARIES[stage]),
        *extra,
    ]
    return hashlib.sha256(json.dumps(parts).encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str | None:
    """The SHA-256 of a file, or `None` if it is not there."""
    try:
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
        return None


class _Run:
    """One pipeline run: the verified snapshot, the manifest as it stands, and where it is saved."""

    def __init__(
        self, config: PipelineConfig, snapshot: _Snapshot, manifest: Manifest, log: Log
    ) -> None:
        self.config = config
        self.snapshot = snapshot
        self.manifest = manifest
        self.log = log

    def is_current(self, stage: StageName, key: str, files: Sequence[Path]) -> bool:
        """The entry names this input, and every output file is there with the recorded hash."""
        entry = self.manifest.stages.get(stage)
        if entry is None or entry.input != key:
            return False
        if set(entry.outputs) != {path.name for path in files}:
            return False
        return all(_sha256_file(path) == entry.outputs[path.name] for path in files)

    def start(self, stage: StageName) -> None:
        """Drop the stage's entry before its outputs change, so the manifest never lies."""
        if stage in self.manifest.stages:
            self.manifest = self.manifest.without_stage(stage)
            save_manifest(self.config.manifest_path, self.manifest)

    def finish(self, stage: StageName, entry: StageEntry) -> None:
        self.manifest = self.manifest.with_stage(stage, entry, "built")
        save_manifest(self.config.manifest_path, self.manifest)

    def skip(self, stage: StageName) -> None:
        self.manifest = self.manifest.with_skipped(stage)
        save_manifest(self.config.manifest_path, self.manifest)


def _counts(snapshot: _Snapshot) -> dict[str, int]:
    return {"occupation": snapshot.occupations, "skill": snapshot.skills}


# Stage 1: the catalogue --------------------------------------------------------------------------


def _catalogue_matches(path: Path, snapshot: _Snapshot, release: str) -> bool:
    try:
        with Catalogue.open(path, expected_release=release) as opened:
            return all(opened.uris_of(kind) == snapshot.uris_of(kind) for kind in _KINDS)
    except CatalogueError:
        return False


def _catalogue_stage(run: _Run) -> StageResult:
    started = time.perf_counter()
    path = run.config.index_dir / CATALOGUE_FILE
    key = _stage_key("catalogue", run.snapshot)
    detail = f"{run.snapshot.occupations} foglalkozás, {run.snapshot.skills} készség"
    if run.is_current("catalogue", key, [path]) and _catalogue_matches(
        path, run.snapshot, run.config.release
    ):
        run.skip("catalogue")
        return StageResult("catalogue", "skipped", time.perf_counter() - started, detail)
    run.start("catalogue")
    build_catalogue(run.snapshot.records, path, run.config.release)
    seconds = time.perf_counter() - started
    entry = StageEntry(
        input=key,
        seconds=round(seconds, 2),
        counts=_counts(run.snapshot),
        outputs={path.name: _sha256_file(path) or ""},
    )
    run.finish("catalogue", entry)
    return StageResult("catalogue", "built", seconds, detail)


# Stage 2: the lexical indexes --------------------------------------------------------------------


def _lexical_paths(index_dir: Path) -> dict[tuple[Kind, Lang], Path]:
    return {
        (kind, lang): index_dir / lexical_file_name(kind, lang)
        for kind in _KINDS
        for lang in _LANGS
    }


def _lexical_matches(paths: Mapping[tuple[Kind, Lang], Path], snapshot: _Snapshot) -> bool:
    for (kind, lang), path in paths.items():
        try:
            index = Bm25Index.load(path, lang)
        except IndexFileError:
            return False
        if index.uris != snapshot.uris_of(kind):
            return False
    return True


def _lexical_stage(run: _Run) -> StageResult:
    started = time.perf_counter()
    paths = _lexical_paths(run.config.index_dir)
    key = _stage_key("lexical", run.snapshot)
    detail = f"{len(paths)} BM25-fájl"
    if run.is_current("lexical", key, list(paths.values())) and _lexical_matches(
        paths, run.snapshot
    ):
        run.skip("lexical")
        return StageResult("lexical", "skipped", time.perf_counter() - started, detail)
    run.start("lexical")
    counts: dict[str, int] = {}
    for (kind, lang), path in paths.items():
        index = Bm25Index.build(run.snapshot.of_kind(kind), lang)
        index.save(path)
        counts[path.name] = len(index.uris)
    seconds = time.perf_counter() - started
    entry = StageEntry(
        input=key,
        seconds=round(seconds, 2),
        counts=counts,
        outputs={path.name: _sha256_file(path) or "" for path in paths.values()},
    )
    run.finish("lexical", entry)
    return StageResult("lexical", "built", seconds, detail)


# Stage 3: the dense index ------------------------------------------------------------------------


def ensure_model(
    data_dir: Path,
    client: httpx.Client,
    spec: ModelSpec = E5_SMALL_FP32,
    attempts: int = MODEL_ATTEMPTS,
    log: Log = _ignore,
) -> Path:
    """Download the model files that are missing or wrong, trying at most `attempts` times."""
    last: ModelFileError | None = None
    for attempt in range(1, attempts + 1):
        try:
            return ensure_model_files(data_dir, client, spec)
        except ModelFileError as error:
            last = error
            log(f"Modellletöltés, {attempt}. kísérlet sikertelen: {error}")
    assert last is not None
    raise last


def _remove_partial_downloads(data_dir: Path, log: Log) -> None:
    """A killed download leaves `.<file>.*.part` (up to 470 MB) next to the model."""
    for leftover in model_directory(data_dir).glob("**/.*.part"):
        leftover.unlink(missing_ok=True)
        log(f"Törölt félbemaradt letöltés: {leftover.name}")


def _load_embedder(config: PipelineConfig, log: Log) -> Embedder:
    """The injected embedder, or the pinned model after its SHA-256 check (never unchecked)."""
    if config.embedder is not None:
        return config.embedder
    _remove_partial_downloads(config.data_dir, log)
    if config.download_model:
        with httpx.Client(timeout=_MODEL_TIMEOUT) as client:
            ensure_model(config.data_dir, client, log=log)
    verify_model_files(config.data_dir)
    return OnnxE5Embedder.from_files(config.data_dir, threads=INGEST_THREADS)


def _embedder_info(embedder: Embedder) -> EmbedderInfo:
    return EmbedderInfo(
        model=embedder.model_id, revision=embedder.revision, precision=embedder.precision
    )


def _qdrant_client(config: PipelineConfig) -> QdrantClient:
    return config.qdrant or QdrantClient(url=config.qdrant_url, timeout=_QDRANT_TIMEOUT_S)


def remaining_seconds(elapsed: float, lengths: Sequence[int], finished: int) -> float:
    """How long the rest takes, if the time follows the length of the texts.

    The shortest texts run first, so counting records promised 3 minutes for a build of 9. By text
    length the first estimates were between 6 and 11 (docs/measurements/ingest.md): still rough.
    """
    return elapsed * sum(lengths[finished:]) / sum(lengths[:finished])


def _embed_missing(
    run: _Run, store: VectorStore, embedder: Embedder, todo: list[Occupation | Skill]
) -> None:
    """Embed and write the records in chunks of similar length; a cut loses at most one chunk."""
    lengths = [len(dense_text(record)) for record in todo]
    started = time.perf_counter()
    for done, chunk in enumerate(batched(todo, run.config.chunk_size)):
        vectors = embedder.embed_passages(
            [dense_text(record) for record in chunk], batch_size=DEFAULT_BATCH_SIZE
        )
        store.upsert_if_changed(
            [
                point_from_record(record, vectors[number], run.config.release)
                for number, record in enumerate(chunk)
            ]
        )
        finished = done * run.config.chunk_size + len(chunk)
        minutes = remaining_seconds(time.perf_counter() - started, lengths, finished) / 60
        run.log(
            f"  sűrű index: {finished}/{len(todo)} beágyazva, becsült hátralévő idő "
            f"{minutes:.1f} perc".replace(".", ",")
        )


def _dense_stage(run: _Run) -> StageResult:
    started = time.perf_counter()
    embedder = _load_embedder(run.config, run.log)
    client = _qdrant_client(run.config)
    try:
        return _dense_in_qdrant(run, embedder, client, started)
    except (ApiException, httpx.HTTPError) as error:
        raise QdrantUnavailable(
            f"A Qdrant nem érhető el vagy hibát jelzett ({run.config.qdrant_url}): {error}. "
            "Indítsd el a Qdrantot, majd futtasd újra: a kész pontok megmaradnak."
        ) from error
    except CollectionMismatch as error:
        raise PipelineError(
            f"{error}. A gyűjteményt az üzemeltető törli a Qdrantban, majd futtasd újra."
        ) from error
    finally:
        if run.config.qdrant is None:
            client.close()


def _dense_in_qdrant(
    run: _Run, embedder: Embedder, client: QdrantClient, started: float
) -> StageResult:
    name = embedder_collection_name(run.config.release, embedder)
    store = VectorStore(client, name, dim=embedder.dim)
    store.ensure_collection()
    expected = {record.uri: content_hash(record) for record in run.snapshot.records}
    stored = store.stored_hashes()
    todo = [
        record for record in run.snapshot.records if stored.get(record.uri) != expected[record.uri]
    ]
    # Sort by text length before chunking: the padding of a batch is paid for the longest text.
    todo.sort(key=lambda record: (len(dense_text(record)), record.uri))
    key = _stage_key("dense", run.snapshot, name, embedder.model_id, embedder.revision)
    if todo:
        run.start("dense")
        _embed_missing(run, store, embedder, todo)
    removed = store.delete_stale(expected)
    outcome = store.compare(expected)
    if not outcome.is_complete:
        raise PipelineError(
            f"A gyűjtemény a futás után sem teljes ({name}): hiányzik {len(outcome.missing)}, "
            f"eltér {len(outcome.changed)}, felesleges {len(outcome.stale)} pont."
        )
    entry = run.manifest.stages.get("dense")
    unchanged = not todo and not removed and entry is not None and entry.input == key
    seconds = time.perf_counter() - started
    detail = f"{len(expected)} pont, most beágyazva {len(todo)}, törölve {removed}"
    if unchanged:
        run.skip("dense")
        return StageResult("dense", "skipped", seconds, detail)
    run.finish(
        "dense",
        StageEntry(
            input=key,
            seconds=round(seconds, 2),
            counts={"points": len(expected), "embedded": len(todo), "deleted": removed},
            collection=name,
            embedder=_embedder_info(embedder),
        ),
    )
    return StageResult("dense", "built", seconds, detail)


# The run -----------------------------------------------------------------------------------------

_STAGE_FUNCTIONS: dict[StageName, Callable[[_Run], StageResult]] = {
    "catalogue": _catalogue_stage,
    "lexical": _lexical_stage,
    "dense": _dense_stage,
}


def _select(stages: Sequence[str]) -> tuple[StageName, ...]:
    unknown = [name for name in stages if name not in STAGES]
    if unknown:
        raise UnknownStage(
            f"Ismeretlen szakasz: {', '.join(unknown)}. Lehetséges: {', '.join(STAGES)}."
        )
    return tuple(name for name in STAGES if name in stages)


def _remove_temporaries(index_dir: Path, log: Log) -> None:
    """A killed save leaves `.<name>.*.tmp` next to its target; nothing else has this shape."""
    for leftover in index_dir.glob(".*.tmp"):
        leftover.unlink(missing_ok=True)
        log(f"Törölt félbemaradt ideiglenes fájl: {leftover.name}")


def _starting_manifest(config: PipelineConfig, snapshot: _Snapshot) -> Manifest:
    """The manifest on disk if it belongs to this snapshot, otherwise an empty one."""
    found = load_manifest(config.manifest_path)
    if (
        found is not None
        and found.release == config.release
        and found.snapshot_content_sha256 == snapshot.content_sha256
    ):
        return found.model_copy(update={"last_run": {}})
    return Manifest(release=config.release, snapshot_content_sha256=snapshot.content_sha256)


def _disk_message(error: OSError | sqlite3.Error, index_dir: Path) -> str:
    full = (isinstance(error, OSError) and error.errno == errno.ENOSPC) or "disk is full" in str(
        error
    )
    if full:
        return (
            f"Elfogyott a szabad hely a lemezen ({index_dir}). Szabadíts fel helyet, majd "
            "futtasd újra: a kész szakaszok megmaradnak."
        )
    reason = error.strerror if isinstance(error, OSError) and error.strerror else str(error)
    return f"Az indexmappa nem használható ({index_dir}): {reason}"


def run_pipeline(
    config: PipelineConfig, stages: Sequence[str] = STAGES, log: Log = _ignore
) -> RunReport:
    """Run the selected stages in pipeline order and return what happened.

    Raises `UnknownStage` before anything is read, `IngestError` or `SnapshotError` if the snapshot
    is not good (nothing is written), `ModelFileError` if the model file is missing or wrong,
    `PipelineError` (also `QdrantUnavailable`) for the rest.
    """
    selected = _select(stages)
    snapshot = _load_snapshot(config)
    log(
        f"Snapshot rendben: {config.release}, {snapshot.occupations} foglalkozás, "
        f"{snapshot.skills} készség."
    )
    try:
        config.index_dir.mkdir(parents=True, exist_ok=True)
        _remove_temporaries(config.index_dir, log)
        run = _Run(config, snapshot, _starting_manifest(config, snapshot), log)
        results = []
        for name in selected:
            log(f"Szakasz: {name}")
            results.append(_STAGE_FUNCTIONS[name](run))
    except (OSError, sqlite3.Error) as error:
        raise PipelineError(_disk_message(error, config.index_dir)) from error
    return RunReport(
        release=config.release,
        occupations=snapshot.occupations,
        skills=snapshot.skills,
        stages=tuple(results),
        manifest=run.manifest,
        manifest_path=config.manifest_path,
    )
