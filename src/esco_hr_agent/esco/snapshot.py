"""The deterministic ESCO snapshot: gzip-compressed JSONL with a manifest (DESIGN 10.2, ADR-003).

The same records always give the same content on every platform: records sorted by
`(kind, uri)`, one canonical JSON object per line, UTF-8, line ending `\\n`. The manifest names it
with `content_sha256`. The file around it is gzip level 9, modification time 0, no file name; its
bytes are the same for every run with the same zlib, but another zlib build may compress
differently, so `sha256` identifies one written file (the committed one), not the content.
"""

import gzip
import hashlib
import io
import os
import tempfile
import zlib
from collections.abc import Iterable
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from esco_hr_agent.esco.models import Occupation, Skill, parse_record, record_to_line

GZIP_LEVEL = 9


class SnapshotError(Exception):
    """The snapshot is missing, corrupt or not the expected one; the message is for the operator."""


class SnapshotManifest(BaseModel):
    """What a written snapshot contains. `sha256` is the hash of the written (compressed) file,
    `content_sha256` of the uncompressed lines."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    release: str
    sha256: str
    content_sha256: str
    occupations: int
    skills: int
    size_bytes: int


def _gzip_bytes(data: bytes) -> bytes:
    buffer = io.BytesIO()
    with gzip.GzipFile(
        filename="", mode="wb", compresslevel=GZIP_LEVEL, fileobj=buffer, mtime=0
    ) as stream:
        stream.write(data)
    return buffer.getvalue()


def _replace_atomically(path: Path, data: bytes) -> None:
    """Write next to the target and replace, so a failure never leaves a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def snapshot_content(records: Iterable[Occupation | Skill]) -> bytes:
    """The uncompressed snapshot: one canonical line per record, sorted by kind and URI."""
    ordered = sorted(records, key=lambda record: (record.kind, record.uri))
    return "".join(record_to_line(record) + "\n" for record in ordered).encode("utf-8")


def write_snapshot(
    records: Iterable[Occupation | Skill], path: Path, *, release: str
) -> SnapshotManifest:
    """Write the records as a deterministic snapshot and return its manifest."""
    records = list(records)
    if len({(record.kind, record.uri) for record in records}) != len(records):
        raise SnapshotError("A snapshotban ismétlődő (fajta, URI) pár van.")
    content = snapshot_content(records)
    data = _gzip_bytes(content)
    _replace_atomically(path, data)
    return SnapshotManifest(
        release=release,
        sha256=hashlib.sha256(data).hexdigest(),
        content_sha256=hashlib.sha256(content).hexdigest(),
        occupations=sum(isinstance(record, Occupation) for record in records),
        skills=sum(isinstance(record, Skill) for record in records),
        size_bytes=len(data),
    )


def _decompress(data: bytes, path: Path) -> str:
    try:
        return gzip.decompress(data).decode("utf-8")
    except (OSError, EOFError, zlib.error, UnicodeDecodeError) as error:
        raise SnapshotError(f"A snapshot sérült vagy nem olvasható: {path} ({error}).") from error


def read_snapshot(path: Path, expected_sha256: str | None = None) -> list[Occupation | Skill]:
    """Read a snapshot; a hash mismatch or a corrupt file raises `SnapshotError`."""
    try:
        data = path.read_bytes()
    except OSError as error:
        raise SnapshotError(f"A snapshot nem olvasható: {path} ({error}).") from error
    if expected_sha256 is not None:
        actual = hashlib.sha256(data).hexdigest()
        if actual != expected_sha256:
            raise SnapshotError(
                f"A snapshot ellenőrző összege eltér: várt {expected_sha256}, kapott {actual}."
            )
    records: list[Occupation | Skill] = []
    for number, line in enumerate(_decompress(data, path).split("\n"), start=1):
        if not line:
            continue
        try:
            records.append(parse_record(line))
        except ValidationError as error:
            raise SnapshotError(f"Érvénytelen snapshot-sor ({number}. sor): {error}") from error
    return records
