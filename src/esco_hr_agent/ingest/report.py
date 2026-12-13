"""The ingest manifest (`data/index/manifest.json`) and the console report (DESIGN 10.2, 13).

The manifest says which input each stage built its output from (`input`, a hash of the snapshot
content, the stage's code and the libraries it relies on) and the SHA-256 of every output file.
It is written after each finished stage, never before the outputs it names exist. A stage counts as
done only if the manifest entry, the files on disk and (for the dense stage) the Qdrant collection
all agree; the manifest alone is never believed (see `pipeline`).

A manifest that is missing, unreadable or of another format reads as `None`: a rebuild is always
correct, so there is nothing to repair.
"""

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError

MANIFEST_FORMAT = 1
MANIFEST_NAME = "manifest.json"

StageName = Literal["catalogue", "lexical", "dense"]
Status = Literal["built", "skipped"]

_STAGE_TITLE: dict[StageName, str] = {
    "catalogue": "katalógus",
    "lexical": "lexikai index",
    "dense": "sűrű index",
}
_STATUS_TEXT: dict[str, str] = {"built": "felépítve", "skipped": "kihagyva (változatlan)"}


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class EmbedderInfo(_Frozen):
    """Which embedder made the vectors."""

    model: str
    revision: str
    precision: str


class StageEntry(_Frozen):
    """What one finished stage produced and from what.

    `seconds` is the duration of the run that built it (a resumed dense build counts only its own
    run). `outputs` maps a file name to its SHA-256; the dense stage has none (its output is the
    collection, checked on the server).
    """

    input: str
    seconds: float
    counts: dict[str, int]
    outputs: dict[str, str] = Field(default_factory=dict)
    collection: str | None = None
    embedder: EmbedderInfo | None = None


class Manifest(_Frozen):
    """The report of the index folder: the release, the snapshot and the stage entries."""

    format: int = MANIFEST_FORMAT
    release: str
    snapshot_content_sha256: str
    stages: dict[str, StageEntry] = Field(default_factory=dict)
    last_run: dict[str, Status] = Field(default_factory=dict)

    def with_stage(self, name: str, entry: StageEntry, status: Status) -> Self:
        return self.model_copy(
            update={
                "stages": {**self.stages, name: entry},
                "last_run": {**self.last_run, name: status},
            }
        )

    def without_stage(self, name: str) -> Self:
        return self.model_copy(
            update={"stages": {k: v for k, v in self.stages.items() if k != name}}
        )

    def with_skipped(self, name: str) -> Self:
        return self.model_copy(update={"last_run": {**self.last_run, name: "skipped"}})


def load_manifest(path: Path) -> Manifest | None:
    """The manifest, or `None` if it is missing, damaged or of another format."""
    try:
        manifest = Manifest.model_validate_json(path.read_bytes())
    except (OSError, ValidationError):
        return None
    return manifest if manifest.format == MANIFEST_FORMAT else None


def save_manifest(path: Path, manifest: Manifest) -> None:
    """Write next to the target, flush to disk and rename, so a failure never leaves half a file."""
    text = json.dumps(manifest.model_dump(), sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(text.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


@dataclass(frozen=True, slots=True)
class StageResult:
    """How one stage went in this run."""

    name: StageName
    status: Status
    seconds: float
    detail: str


@dataclass(frozen=True, slots=True)
class RunReport:
    """What one pipeline run did, for the console."""

    release: str
    occupations: int
    skills: int
    stages: tuple[StageResult, ...]
    manifest: Manifest
    manifest_path: Path


def _decimal(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def format_report(report: RunReport) -> str:
    """The Hungarian console report: the snapshot, every stage of this run, the dense details."""
    lines = [
        f"Kiadás: {report.release}; snapshot: {report.occupations} foglalkozás, "
        f"{report.skills} készség (ellenőrizve)"
    ]
    results = {result.name: result for result in report.stages}
    for name, title in _STAGE_TITLE.items():
        if name in results:
            result = results[name]
            text = f"{_STATUS_TEXT[result.status]}; {_decimal(result.seconds)} s"
            text += f"; {result.detail}" if result.detail else ""
        elif name in report.manifest.stages:
            text = "most nem futott; korábban elkészült"
        else:
            text = "most nem futott; ehhez a snapshothoz még nem készült el"
        lines.append(f"  {title:<14}{text}")
    dense = report.manifest.stages.get("dense")
    if dense is not None and dense.collection is not None and dense.embedder is not None:
        embedder = dense.embedder
        lines.append(
            f"Gyűjtemény: {dense.collection}; beágyazó: {embedder.model}, "
            f"revízió {embedder.revision[:12]}, pontosság {embedder.precision}"
        )
    lines.append(f"Jelentés: {report.manifest_path}")
    if not _STAGE_TITLE.keys() <= report.manifest.stages.keys():
        lines.append("FIGYELEM: az index nem teljes. Futtasd: uv run poe ingest")
    return "\n".join(lines)
