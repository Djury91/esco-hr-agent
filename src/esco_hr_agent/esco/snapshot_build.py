"""Build the committed snapshot from any source (DESIGN 10.2, steps 2-4; ADR-003).

`build_snapshot` reads a source, verifies the records and only then writes. The two files (the
snapshot and its manifest) are first written into a staging folder inside the target folder and
moved into place at the very end. If a move fails half way, the earlier files are put back, so a
failed build or a Ctrl+C leaves them as they were. Only a hard kill between the two moves can leave
a pair that does not match, and `SnapshotSource` refuses that. The manifest text is
canonical (sorted keys, LF, no time, no path) and is the T-02 manifest unchanged.
"""

import json
import os
import shutil
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from esco_hr_agent.esco.models import Kind, Occupation, Skill
from esco_hr_agent.esco.normalise import IngestError
from esco_hr_agent.esco.snapshot import SnapshotManifest, write_snapshot
from esco_hr_agent.esco.source import Source
from esco_hr_agent.esco.verify import EXPECTED_COUNTS, VerifyReport, verify

STAGING_PREFIX = ".esco-snapshot-build-"


@dataclass(frozen=True)
class BuildResult:
    manifest: SnapshotManifest
    report: VerifyReport
    snapshot_path: Path
    manifest_path: Path


def snapshot_paths(directory: Path, release: str) -> tuple[Path, Path]:
    """The snapshot file and its manifest file of a release in a folder."""
    stem = f"esco-{release}-hu-en"
    return directory / f"{stem}.jsonl.gz", directory / f"{stem}.manifest.json"


def manifest_text(manifest: SnapshotManifest) -> str:
    """The canonical manifest file content: sorted keys, two-space indent, one final newline."""
    return json.dumps(manifest.model_dump(), sort_keys=True, indent=2) + "\n"


def _remove_stale_staging(out_dir: Path) -> None:
    """Drop the staging folders that a killed earlier build left behind (and nothing else)."""
    for path in out_dir.glob(f"{STAGING_PREFIX}*"):
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path, ignore_errors=True)


def _swap_in(staged: list[tuple[Path, Path]], backup_dir: Path) -> None:
    """Move every staged file over its target; if any move fails, put the earlier files back."""
    moved: list[tuple[Path, Path | None]] = []
    try:
        for staged_path, target in staged:
            backup = backup_dir / f"old-{target.name}" if target.exists() else None
            if backup is not None:
                os.replace(target, backup)
            moved.append((target, backup))
            os.replace(staged_path, target)
    except BaseException:
        for target, backup in reversed(moved):
            if backup is None:
                target.unlink(missing_ok=True)
            else:
                os.replace(backup, target)
        raise


def _publish(
    records: list[Occupation | Skill], release: str, out_dir: Path
) -> tuple[SnapshotManifest, Path, Path]:
    snapshot_path, manifest_path = snapshot_paths(out_dir, release)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        _remove_stale_staging(out_dir)
        with tempfile.TemporaryDirectory(dir=out_dir, prefix=STAGING_PREFIX) as name:
            staging = Path(name)
            manifest = write_snapshot(records, staging / snapshot_path.name, release=release)
            (staging / manifest_path.name).write_bytes(manifest_text(manifest).encode("utf-8"))
            _swap_in(
                [
                    (staging / snapshot_path.name, snapshot_path),
                    (staging / manifest_path.name, manifest_path),
                ],
                staging,
            )
    except OSError as error:
        raise IngestError(
            f"A snapshot nem írható ({out_dir}): {error.strerror or error}."
        ) from error
    return manifest, snapshot_path, manifest_path


def build_snapshot(
    source: Source, out_dir: Path, *, expected_counts: Mapping[Kind, int] | None = None
) -> BuildResult:
    """Read, verify and write the snapshot of the source's release into `out_dir`.

    `expected_counts` defaults to the totals of the full release. Raises `IngestError` before
    anything is written if the source or the verification fails.
    """
    records = list(source.records())
    report = verify(records, EXPECTED_COUNTS if expected_counts is None else expected_counts)
    manifest, snapshot_path, manifest_path = _publish(records, source.release, out_dir)
    return BuildResult(manifest, report, snapshot_path, manifest_path)
