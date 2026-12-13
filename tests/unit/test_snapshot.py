"""The deterministic snapshot writer and reader (T-02, AC-3, AC-4)."""

import gzip
import hashlib
import json
import random
from pathlib import Path

import pytest
from support import esco as fixture

from esco_hr_agent.esco.models import Occupation, Skill, record_to_line
from esco_hr_agent.esco.snapshot import SnapshotError, read_snapshot, write_snapshot

RELEASE = fixture.MINI_RELEASE
# SHA-256 of the fixture's uncompressed lines; change it only together with the fixture.
GOLDEN = "0575b9b2ac87c5cfe6483d289bbb61156cb216928cd9b6d9cca87f68199aab97"


def write(tmp_path: Path, name: str = "snapshot.jsonl.gz") -> Path:
    path = tmp_path / name
    write_snapshot(fixture.mini_records(), path, release=RELEASE)
    return path


# AC-3


def test_two_writes_give_identical_bytes(tmp_path: Path) -> None:
    first = write(tmp_path, "a.jsonl.gz")
    second = write(tmp_path / "other", "b.jsonl.gz")
    assert first.read_bytes() == second.read_bytes()


def test_the_input_order_does_not_matter(tmp_path: Path) -> None:
    shuffled = fixture.mini_records()
    random.Random(1).shuffle(shuffled)
    path = tmp_path / "shuffled.jsonl.gz"
    write_snapshot(shuffled, path, release=RELEASE)
    assert path.read_bytes() == write(tmp_path).read_bytes()


def test_records_are_sorted_by_kind_then_uri(tmp_path: Path) -> None:
    lines = gzip.decompress(write(tmp_path).read_bytes()).decode("utf-8").splitlines()
    keys = [(json.loads(line)["kind"], json.loads(line)["uri"]) for line in lines]
    assert keys == sorted(keys)
    assert keys[0][0] == "occupation"
    assert keys[-1][0] == "skill"


def test_the_payload_is_utf8_with_unix_line_endings_and_canonical_lines(tmp_path: Path) -> None:
    payload = gzip.decompress(write(tmp_path).read_bytes())
    assert b"\r" not in payload
    assert payload.endswith(b"\n")
    text = payload.decode("utf-8")
    assert "pénztáros" in text
    ordered = sorted(fixture.mini_records(), key=lambda r: (r.kind, r.uri))
    assert text == "".join(record_to_line(r) + "\n" for r in ordered)


def test_the_gzip_header_has_no_name_and_no_time(tmp_path: Path) -> None:
    data = write(tmp_path, "some name.jsonl.gz").read_bytes()
    assert data[:2] == b"\x1f\x8b"
    assert data[3] == 0  # no flags: no FNAME, no FEXTRA, no FCOMMENT
    assert data[4:8] == b"\x00\x00\x00\x00"  # MTIME
    assert data[8] == 2  # maximum compression (level 9)


def test_the_manifest_describes_the_written_file(tmp_path: Path) -> None:
    path = tmp_path / "snapshot.jsonl.gz"
    manifest = write_snapshot(fixture.mini_records(), path, release=RELEASE)
    data = path.read_bytes()
    assert manifest.release == RELEASE
    assert manifest.sha256 == hashlib.sha256(data).hexdigest()
    assert manifest.size_bytes == len(data)
    assert manifest.occupations == fixture.OCCUPATION_COUNT
    assert manifest.skills == fixture.SKILL_COUNT


def test_writing_over_an_existing_file_replaces_it_and_leaves_no_temporary_file(
    tmp_path: Path,
) -> None:
    path = tmp_path / "snapshot.jsonl.gz"
    path.write_bytes(b"old")
    write_snapshot(fixture.mini_records(), path, release=RELEASE)
    assert path.read_bytes() != b"old"
    assert [p.name for p in tmp_path.iterdir()] == ["snapshot.jsonl.gz"]


def test_duplicate_records_are_refused_and_nothing_is_written(tmp_path: Path) -> None:
    records = fixture.mini_records()
    path = tmp_path / "snapshot.jsonl.gz"
    with pytest.raises(SnapshotError, match="ismétlődő"):
        write_snapshot([*records, records[0]], path, release=RELEASE)
    assert list(tmp_path.iterdir()) == []


def test_a_kind_and_a_uri_pair_is_the_identity_not_the_uri_alone(tmp_path: Path) -> None:
    skill = Skill.model_validate({"uri": "u", "preferred_label": {"hu": "a"}})
    occupation = Occupation.model_validate(
        {"uri": "u", "preferred_label": {"hu": "b"}, "esco_code": "1"}
    )
    manifest = write_snapshot([skill, occupation], tmp_path / "s.jsonl.gz", release=RELEASE)
    assert (manifest.occupations, manifest.skills) == (1, 1)


def test_the_records_read_back_equal_the_records_written(tmp_path: Path) -> None:
    path = write(tmp_path)
    expected = sorted(fixture.mini_records(), key=lambda r: (r.kind, r.uri))
    assert read_snapshot(path) == expected


# AC-4 (negative)


def test_the_right_hash_is_accepted(tmp_path: Path) -> None:
    path = tmp_path / "snapshot.jsonl.gz"
    manifest = write_snapshot(fixture.mini_records(), path, release=RELEASE)
    assert len(read_snapshot(path, expected_sha256=manifest.sha256)) == 31


def test_a_wrong_hash_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SnapshotError, match="ellenőrző összeg"):
        read_snapshot(write(tmp_path), expected_sha256="0" * 64)


def test_a_truncated_gzip_is_refused(tmp_path: Path) -> None:
    path = write(tmp_path)
    path.write_bytes(path.read_bytes()[:-40])
    with pytest.raises(SnapshotError, match="sérült"):
        read_snapshot(path)


def test_a_file_that_is_not_gzip_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "plain.jsonl.gz"
    path.write_text("nem gzip\n", encoding="utf-8")
    with pytest.raises(SnapshotError, match="sérült"):
        read_snapshot(path)


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SnapshotError, match="nem olvasható"):
        read_snapshot(tmp_path / "missing.jsonl.gz")


def test_an_invalid_line_is_refused_with_its_number(tmp_path: Path) -> None:
    path = tmp_path / "bad.jsonl.gz"
    path.write_bytes(gzip.compress(b'{"kind":"skill","uri":"u"}\n'))
    with pytest.raises(SnapshotError, match=r"1\. sor"):
        read_snapshot(path)


def test_invalid_json_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "bad.jsonl.gz"
    path.write_bytes(gzip.compress(b"not json\n"))
    with pytest.raises(SnapshotError, match=r"1\. sor"):
        read_snapshot(path)


def test_the_content_hash_of_the_fixture_is_the_same_on_every_platform(tmp_path: Path) -> None:
    manifest = write_snapshot(fixture.mini_records(), tmp_path / "s.jsonl.gz", release="v1.2.1")

    assert manifest.content_sha256 == GOLDEN
    assert manifest.sha256 != manifest.content_sha256
