"""Sources of ESCO records: the raw download folder and the snapshot file (DESIGN 10.2, 17).

A source is anything with a `release` and `records()`; the stages after it (verify, snapshot)
know nothing else. A new source, such as the official CSV package later, needs no change there.
"""

from collections.abc import Iterator
from pathlib import Path
from typing import Any, Protocol

from pydantic import ValidationError

from esco_hr_agent.esco import fetch, raw_check
from esco_hr_agent.esco.models import Kind, Occupation, Skill
from esco_hr_agent.esco.normalise import IngestError, normalise_concept
from esco_hr_agent.esco.snapshot import SnapshotError, SnapshotManifest, read_snapshot


class Source(Protocol):
    """Where the records of one ESCO release come from."""

    @property
    def release(self) -> str: ...

    def records(self) -> Iterator[Occupation | Skill]: ...


class RawDirSource:
    """The raw folder written by `esco.fetch`, normalised one document at a time.

    The offline check of the folder runs before the first record, so a damaged or incomplete
    download never becomes data. The records come occupations first, each kind by file name.
    """

    def __init__(self, raw_dir: Path, release: str = fetch.DEFAULT_RELEASE) -> None:
        self._raw_dir = raw_dir
        self.release = release

    def records(self) -> Iterator[Occupation | Skill]:
        self._require_clean_folder()
        for kind in fetch.KINDS:
            for path in sorted((self._raw_dir / kind).glob("*.json")):
                yield normalise_concept(kind, self._read(kind, path))

    def _require_clean_folder(self) -> None:
        failed = [
            result.name
            for result in raw_check.run_checks(self._raw_dir, self.release)
            if not result.ok
        ]
        if failed:
            raise IngestError(
                f"A nyers mappa ellenőrzése hibás ({', '.join(failed)}): {self._raw_dir}. "
                f"Részletek: uv run poe ingest check --out {self._raw_dir}"
            )

    @staticmethod
    def _read(kind: Kind, path: Path) -> dict[str, Any]:
        document = fetch.read_json(path)
        if not isinstance(document, dict):
            raise IngestError(f"A nyers {kind}-fájl nem olvasható: {path.name}")
        return document


def read_manifest(path: Path) -> SnapshotManifest:
    """The manifest next to a snapshot; a missing or broken one is a `SnapshotError`."""
    try:
        return SnapshotManifest.model_validate_json(path.read_bytes())
    except (OSError, ValidationError) as error:
        raise SnapshotError(f"A manifest nem olvasható: {path} ({error}).") from error


class SnapshotSource:
    """A written snapshot, read back only if it still has the hash and counts of its manifest.

    The manifest comes with the file, so this finds damage, not forgery; the links and labels
    are the job of `verify`, which every consumer runs on the records (T-13).
    """

    def __init__(self, snapshot_path: Path, manifest_path: Path) -> None:
        self._snapshot_path = snapshot_path
        self._manifest = read_manifest(manifest_path)

    @property
    def release(self) -> str:
        return self._manifest.release

    def records(self) -> Iterator[Occupation | Skill]:
        records = read_snapshot(self._snapshot_path, expected_sha256=self._manifest.sha256)
        occupations = sum(isinstance(record, Occupation) for record in records)
        if (occupations, len(records) - occupations) != (
            self._manifest.occupations,
            self._manifest.skills,
        ):
            raise SnapshotError(
                "A snapshot darabszáma eltér a manifestben állótól "
                f"({self._manifest.occupations} foglalkozás, {self._manifest.skills} készség)."
            )
        yield from records
