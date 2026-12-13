"""Building the snapshot from a raw folder or another source, reading it back (T-09, AC-7, AC-8).

The raw fixture `tests/fixtures/esco_raw_mini/` was written by the T-08 fetcher against the fake
API (`tests/support/esco_api.py`): 3 occupations and 5 skills with 28 languages each. The cook
lists "food safety" as essential and as optional; the fourth skill has no Hungarian description.
"""

import gzip
import hashlib
import json
import os
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from support import esco as mini
from support.esco_api import OCCUPATIONS, SKILLS

from esco_hr_agent.esco import normalise, snapshot, snapshot_build, source
from esco_hr_agent.esco.models import Kind, Occupation, Skill
from esco_hr_agent.esco.normalise import IngestError
from esco_hr_agent.esco.snapshot import SnapshotError, SnapshotManifest
from esco_hr_agent.esco.snapshot_build import build_snapshot, snapshot_paths
from esco_hr_agent.esco.source import RawDirSource, SnapshotSource, Source
from esco_hr_agent.ingest import cli

RAW_FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "esco_raw_mini"
RELEASE = "v1.2.1"
RAW_COUNTS: dict[Kind, int] = {"occupation": 3, "skill": 5}
FIFTH_SKILL = SKILLS[3][:-3] + "205"
COOK, WAITER, DEVELOPER = OCCUPATIONS


class ListSource:
    """A third source that needs nothing from the build: just a release and records."""

    def __init__(self, records: list[Occupation | Skill], release: str = RELEASE) -> None:
        self.release = release
        self._records = records

    def records(self) -> Iterator[Occupation | Skill]:
        yield from self._records


@pytest.fixture
def raw(tmp_path: Path) -> Path:
    """A private copy of the raw fixture that a test may damage."""
    target = tmp_path / "raw"
    shutil.copytree(RAW_FIXTURE, target)
    return target


def refresh_manifest(raw_dir: Path) -> None:
    """Make the raw manifest match the files again, so a test isolates one other defect."""
    path = raw_dir / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["files"] = {
        p.relative_to(raw_dir).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(raw_dir.rglob("*.json"))
        if p != path
    }
    path.write_text(json.dumps(manifest), encoding="utf-8")


def raw_records() -> list[Occupation | Skill]:
    return list(RawDirSource(RAW_FIXTURE).records())


def tree(directory: Path) -> dict[str, bytes]:
    """Every file and folder under the directory (a folder is `b"<dir>"`) with its bytes."""
    return {
        p.relative_to(directory).as_posix(): p.read_bytes() if p.is_file() else b"<dir>"
        for p in sorted(directory.rglob("*"))
    }


def build(directory: Path, src: Source | None = None) -> snapshot_build.BuildResult:
    return build_snapshot(src or RawDirSource(RAW_FIXTURE), directory, expected_counts=RAW_COUNTS)


class Killed(BaseException):
    """Stands in for a process kill: not an `Exception`, so nothing in the build catches it."""


# RawDirSource: the raw folder through the check and the normaliser ------------------------------


def test_the_raw_source_gives_normalised_records() -> None:
    records = {r.uri: r for r in raw_records()}

    assert sum(isinstance(r, Occupation) for r in records.values()) == 3
    assert sum(isinstance(r, Skill) for r in records.values()) == 5
    cook = records[COOK]
    assert isinstance(cook, Occupation)
    assert cook.preferred_label.hu == "szakács"
    assert cook.esco_code == "5120.1"
    assert cook.isco_code == "5120"
    assert cook.essential_skills == sorted([SKILLS[0], SKILLS[2]])
    assert cook.optional_skills == [SKILLS[1]]
    assert RawDirSource(RAW_FIXTURE).release == RELEASE


def test_a_missing_hungarian_description_is_marked_in_the_built_records() -> None:
    marked = [r for r in raw_records() if r.lang_fallback]

    assert [r.uri for r in marked] == [SKILLS[3]]
    assert marked[0].lang_fallback == ["description"]
    assert marked[0].description.hu == marked[0].description.en


def test_the_records_come_in_one_order_whatever_the_file_system_gives() -> None:
    uris = [r.uri for r in raw_records()]

    assert uris == [*sorted(OCCUPATIONS), *sorted([*SKILLS, FIFTH_SKILL])]


def test_the_raw_source_reads_one_document_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    real = normalise.normalise_concept

    def counting(kind: Kind, doc: dict[str, Any]) -> Occupation | Skill:
        calls.append(doc["uri"])
        return real(kind, doc)

    monkeypatch.setattr(source, "normalise_concept", counting)

    iterator = RawDirSource(RAW_FIXTURE).records()
    next(iterator)

    assert len(calls) == 1


def test_a_damaged_raw_folder_is_refused_before_a_record_is_made(raw: Path) -> None:
    victim = next((raw / "skill").glob("*.json"))
    victim.write_bytes(victim.read_bytes() + b" ")

    with pytest.raises(IngestError, match=r"manifest\.sha256"):
        list(RawDirSource(raw).records())


def test_a_raw_folder_that_does_not_exist_is_refused(tmp_path: Path) -> None:
    with pytest.raises(IngestError, match="nyers"):
        list(RawDirSource(tmp_path / "nothing").records())


def test_a_raw_folder_of_another_release_is_refused(raw: Path) -> None:
    with pytest.raises(IngestError, match=r"manifest\.sha256"):
        list(RawDirSource(raw, "v1.2.0").records())


def test_a_link_to_a_skill_outside_the_release_is_refused_even_with_a_matching_manifest(
    raw: Path,
) -> None:
    path = raw / "occupation" / f"{COOK.rsplit('/', 1)[-1]}.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    ghost = SKILLS[0][:-4] + "beef"
    doc["_links"]["hasOptionalSkill"].append({"uri": ghost, "href": "x"})
    path.write_text(json.dumps(doc), encoding="utf-8")
    refresh_manifest(raw)

    with pytest.raises(IngestError, match="links"):
        list(RawDirSource(raw).records())


def test_the_check_does_not_write_into_the_raw_folder(raw: Path) -> None:
    before = tree(raw)

    list(RawDirSource(raw).records())

    assert tree(raw) == before


# AC-7: build_snapshot --------------------------------------------------------------------------


def test_the_manifest_names_the_release_the_counts_and_the_hashes(tmp_path: Path) -> None:
    result = build(tmp_path / "out")

    file_bytes = result.snapshot_path.read_bytes()
    assert result.snapshot_path.name == "esco-v1.2.1-hu-en.jsonl.gz"
    assert result.manifest_path.name == "esco-v1.2.1-hu-en.manifest.json"
    manifest = SnapshotManifest.model_validate_json(result.manifest_path.read_bytes())
    assert manifest == result.manifest
    assert manifest.release == RELEASE
    assert (manifest.occupations, manifest.skills) == (3, 5)
    assert manifest.sha256 == hashlib.sha256(file_bytes).hexdigest()
    assert manifest.size_bytes == len(file_bytes)
    assert manifest.content_sha256 == hashlib.sha256(gzip.decompress(file_bytes)).hexdigest()


def test_the_manifest_file_has_no_time_no_path_and_unix_line_endings(tmp_path: Path) -> None:
    result = build(tmp_path / "out")

    text = result.manifest_path.read_bytes()
    assert set(json.loads(text)) == set(SnapshotManifest.model_fields)
    assert text.endswith(b"\n") and b"\r" not in text
    assert str(tmp_path).encode() not in text
    assert str(tmp_path).replace("\\", "\\\\").encode() not in text
    assert b"/" not in text and b"\\" not in text


def test_the_snapshot_content_is_lf_only_and_free_of_local_paths(tmp_path: Path) -> None:
    result = build(tmp_path / "out")

    content = gzip.decompress(result.snapshot_path.read_bytes())
    assert b"\r" not in content and content.endswith(b"\n")
    assert str(tmp_path).encode() not in content
    assert len(content.splitlines()) == 8


def test_two_runs_give_the_same_bytes(tmp_path: Path) -> None:
    first = build(tmp_path / "one")
    second = build(tmp_path / "two")

    assert first.snapshot_path.read_bytes() == second.snapshot_path.read_bytes()
    assert first.manifest_path.read_bytes() == second.manifest_path.read_bytes()


def test_a_second_run_into_the_same_folder_changes_nothing(tmp_path: Path) -> None:
    build(tmp_path)
    before = tree(tmp_path)

    build(tmp_path)

    assert tree(tmp_path) == before


def test_the_order_of_the_source_does_not_matter(tmp_path: Path) -> None:
    records = raw_records()

    forward = build(tmp_path / "forward", ListSource(records))
    backward = build(tmp_path / "backward", ListSource(list(reversed(records))))

    assert forward.manifest == backward.manifest
    assert (tmp_path / "forward").joinpath(forward.snapshot_path.name).read_bytes() == (
        (tmp_path / "backward").joinpath(backward.snapshot_path.name).read_bytes()
    )


def test_the_report_of_the_build_comes_back_with_the_manifest(tmp_path: Path) -> None:
    result = build(tmp_path)

    assert result.report.counts == RAW_COUNTS
    assert result.report.fallbacks["skill"]["description"] == 1


def test_the_output_folder_is_created(tmp_path: Path) -> None:
    result = build(tmp_path / "a" / "b")

    assert result.snapshot_path.parent == tmp_path / "a" / "b"


def test_the_default_counts_are_those_of_the_full_release(tmp_path: Path) -> None:
    with pytest.raises(IngestError, match="darabszám"):
        build_snapshot(RawDirSource(RAW_FIXTURE), tmp_path)

    assert list(tmp_path.iterdir()) == []


# AC-7: a failed or interrupted build leaves the earlier snapshot alone -------------------------


@pytest.fixture
def earlier(tmp_path: Path) -> Path:
    """A folder with a good snapshot that every failing build below must leave as it is."""
    directory = tmp_path / "snapshot"
    build(directory)
    return directory


def test_a_count_mismatch_writes_nothing_and_keeps_the_earlier_snapshot(earlier: Path) -> None:
    before = tree(earlier)

    with pytest.raises(IngestError, match="darabszám"):
        build_snapshot(
            RawDirSource(RAW_FIXTURE), earlier, expected_counts={"occupation": 4, "skill": 5}
        )

    assert tree(earlier) == before


def test_a_dangling_link_writes_nothing_and_keeps_the_earlier_snapshot(earlier: Path) -> None:
    records = [r for r in raw_records() if r.uri != SKILLS[0]]
    before = tree(earlier)

    with pytest.raises(IngestError, match=SKILLS[0]):
        build_snapshot(ListSource(records), earlier, expected_counts={"occupation": 3, "skill": 4})

    assert tree(earlier) == before


def test_a_source_that_fails_half_way_keeps_the_earlier_snapshot(earlier: Path) -> None:
    class Failing:
        release = RELEASE

        def records(self) -> Iterator[Occupation | Skill]:
            yield from raw_records()[:2]
            raise IngestError("a forrás félúton leállt")

    before = tree(earlier)

    with pytest.raises(IngestError, match="félúton"):
        build_snapshot(Failing(), earlier, expected_counts=RAW_COUNTS)

    assert tree(earlier) == before


def test_a_full_disk_while_writing_is_an_ingest_error_and_keeps_the_earlier_snapshot(
    earlier: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_args: object, **_kwargs: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(snapshot_build, "write_snapshot", full)
    before = tree(earlier)

    with pytest.raises(IngestError, match="írható"):
        build(earlier)

    assert tree(earlier) == before


def test_a_kill_while_writing_leaves_neither_a_new_file_nor_a_leftover(
    earlier: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = snapshot.write_snapshot

    def killed(*args: Any, **kwargs: Any) -> SnapshotManifest:
        real(*args, **kwargs)
        raise Killed

    monkeypatch.setattr(snapshot_build, "write_snapshot", killed)
    before = tree(earlier)

    with pytest.raises(Killed):
        build(earlier)

    assert tree(earlier) == before


def refuse_manifest_move(monkeypatch: pytest.MonkeyPatch, manifest_name: str) -> None:
    """Make moving a new manifest into place fail, as a program holding the file open would."""
    real = os.replace

    def replace(source_path: Any, target: Any) -> None:
        if Path(source_path).name == manifest_name and Path(target).name == manifest_name:
            raise PermissionError(13, "Permission denied")
        real(source_path, target)

    monkeypatch.setattr(os, "replace", replace)


def test_a_failure_between_the_two_moves_puts_the_earlier_files_back(
    earlier: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    refuse_manifest_move(monkeypatch, "esco-v1.2.1-hu-en.manifest.json")
    before = tree(earlier)

    with pytest.raises(IngestError, match="írható"):
        build_snapshot(
            ListSource(mini.mini_records()), earlier, expected_counts={"occupation": 5, "skill": 26}
        )

    assert tree(earlier) == before


def test_a_failure_between_the_two_moves_of_a_first_build_leaves_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    refuse_manifest_move(monkeypatch, "esco-v1.2.1-hu-en.manifest.json")

    with pytest.raises(IngestError, match="írható"):
        build(tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_a_staging_folder_left_by_a_killed_build_is_removed_by_the_next_one(
    tmp_path: Path,
) -> None:
    foreign = tmp_path / ".build-cache"  # somebody else's folder next to a mistyped `--out`
    foreign.mkdir()
    leftover = tmp_path / ".esco-snapshot-build-killed"
    leftover.mkdir()
    (leftover / "esco-v1.2.1-hu-en.jsonl.gz").write_bytes(b"half")
    other = tmp_path / "keep-me"
    other.mkdir()

    build(tmp_path)

    assert not leftover.exists()
    assert foreign.is_dir()
    assert other.is_dir()


def test_a_failed_first_build_creates_nothing(tmp_path: Path) -> None:
    with pytest.raises(IngestError):
        build_snapshot(
            RawDirSource(RAW_FIXTURE),
            tmp_path / "out",
            expected_counts={"occupation": 4, "skill": 5},
        )

    assert not (tmp_path / "out").exists()


# AC-8: the sources -----------------------------------------------------------------------------


def built(directory: Path) -> snapshot_build.BuildResult:
    return build(directory)


def test_the_snapshot_source_gives_back_the_built_records(tmp_path: Path) -> None:
    result = built(tmp_path)

    snapshot = SnapshotSource(result.snapshot_path, result.manifest_path)

    assert snapshot.release == RELEASE
    assert list(snapshot.records()) == sorted(raw_records(), key=lambda r: (r.kind, r.uri))


def test_a_snapshot_rebuilt_from_a_snapshot_has_the_same_content(tmp_path: Path) -> None:
    first = built(tmp_path / "first")

    second = build(tmp_path / "second", SnapshotSource(first.snapshot_path, first.manifest_path))

    assert second.manifest == first.manifest
    assert second.snapshot_path.read_bytes() == first.snapshot_path.read_bytes()


def test_any_object_with_a_release_and_records_is_a_source(tmp_path: Path) -> None:
    result = build(tmp_path, ListSource(raw_records()))

    assert result.manifest.occupations == 3


def test_the_mini_release_of_the_other_fixture_builds_too(tmp_path: Path) -> None:
    result = build_snapshot(
        ListSource(mini.mini_records()), tmp_path, expected_counts={"occupation": 5, "skill": 26}
    )

    assert (result.manifest.occupations, result.manifest.skills) == (5, 26)


def test_a_changed_snapshot_byte_is_refused(tmp_path: Path) -> None:
    result = built(tmp_path)
    data = bytearray(result.snapshot_path.read_bytes())
    data[len(data) // 2] ^= 0xFF
    result.snapshot_path.write_bytes(bytes(data))

    with pytest.raises(SnapshotError, match="ellenőrző összeg"):
        list(SnapshotSource(result.snapshot_path, result.manifest_path).records())


def test_a_cut_off_snapshot_is_refused(tmp_path: Path) -> None:
    result = built(tmp_path)
    result.snapshot_path.write_bytes(result.snapshot_path.read_bytes()[:-20])

    with pytest.raises(SnapshotError):
        list(SnapshotSource(result.snapshot_path, result.manifest_path).records())


def test_a_manifest_with_another_hash_is_refused(tmp_path: Path) -> None:
    result = built(tmp_path)
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    manifest["sha256"] = "0" * 64
    result.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(SnapshotError, match="ellenőrző összeg"):
        list(SnapshotSource(result.snapshot_path, result.manifest_path).records())


def test_a_manifest_with_other_counts_is_refused(tmp_path: Path) -> None:
    result = built(tmp_path)
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    manifest["skills"] += 1
    result.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(SnapshotError, match="darabszám"):
        list(SnapshotSource(result.snapshot_path, result.manifest_path).records())


@pytest.mark.parametrize("content", [None, "not json", '{"release": "v1.2.1"}'])
def test_a_missing_or_broken_manifest_is_refused(tmp_path: Path, content: str | None) -> None:
    result = built(tmp_path)
    if content is None:
        result.manifest_path.unlink()
    else:
        result.manifest_path.write_text(content, encoding="utf-8")

    with pytest.raises(SnapshotError, match="manifest"):
        SnapshotSource(result.snapshot_path, result.manifest_path)


def test_a_missing_snapshot_file_is_refused(tmp_path: Path) -> None:
    result = built(tmp_path)
    result.snapshot_path.unlink()

    with pytest.raises(SnapshotError):
        list(SnapshotSource(result.snapshot_path, result.manifest_path).records())


def test_the_snapshot_paths_follow_the_release(tmp_path: Path) -> None:
    snapshot_path, manifest_path = snapshot_paths(tmp_path, "v1.2.1")

    assert snapshot_path == tmp_path / "esco-v1.2.1-hu-en.jsonl.gz"
    assert manifest_path == tmp_path / "esco-v1.2.1-hu-en.manifest.json"


# The command ------------------------------------------------------------------------------------


@pytest.fixture
def fixture_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    """The command checks the full release; this lets it accept the 3 + 5 fixture."""
    monkeypatch.setattr(snapshot_build, "EXPECTED_COUNTS", RAW_COUNTS)


def run(*arguments: str) -> int:
    return cli.main(["snapshot", *arguments])


@pytest.mark.usefixtures("fixture_counts")
def test_the_command_builds_the_snapshot_and_reports(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"

    code = run("--raw", str(RAW_FIXTURE), "--out", str(out))

    printed = capsys.readouterr()
    manifest = SnapshotManifest.model_validate_json(
        (out / "esco-v1.2.1-hu-en.manifest.json").read_bytes()
    )
    assert code == 0
    assert manifest.sha256 in printed.out and manifest.content_sha256 in printed.out
    assert "Nyelvi lefedettség" in printed.out
    assert "80,0%" in printed.out  # 4 of the 5 skills have a Hungarian description
    assert "description=1" in printed.out
    assert printed.err == ""


@pytest.mark.usefixtures("fixture_counts")
def test_the_default_folders_come_from_the_data_directory_setting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "data"
    shutil.copytree(RAW_FIXTURE, data / "raw" / "esco" / RELEASE)
    monkeypatch.setenv("DATA_DIR", str(data))

    assert run() == 0

    assert (data / "snapshot" / "esco-v1.2.1-hu-en.jsonl.gz").is_file()


def test_the_full_release_counts_stop_the_command_with_a_short_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = run("--raw", str(RAW_FIXTURE), "--out", str(tmp_path / "out"))

    printed = capsys.readouterr()
    assert code == 2
    assert printed.err.startswith("HIBA: ")
    assert "darabszám" in printed.err
    assert "Traceback" not in printed.out + printed.err
    assert len(printed.err.splitlines()) <= 3
    assert not (tmp_path / "out").exists() or not list((tmp_path / "out").iterdir())


@pytest.mark.usefixtures("fixture_counts")
def test_a_damaged_raw_folder_stops_the_command_and_keeps_the_earlier_snapshot(
    tmp_path: Path, raw: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    assert run("--raw", str(raw), "--out", str(out)) == 0
    capsys.readouterr()
    before = tree(out)
    victim = next((raw / "skill").glob("*.json"))
    victim.write_bytes(victim.read_bytes() + b" ")

    code = run("--raw", str(raw), "--out", str(out))

    printed = capsys.readouterr()
    assert code == 2
    assert printed.err.startswith("HIBA: ") and "manifest.sha256" in printed.err
    assert "Traceback" not in printed.out + printed.err
    assert tree(out) == before


def test_a_missing_raw_folder_stops_the_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = run("--raw", str(tmp_path / "nothing"), "--out", str(tmp_path / "out"))

    printed = capsys.readouterr()
    assert code == 2
    assert printed.err.startswith("HIBA: ")
    assert "Traceback" not in printed.out + printed.err


@pytest.mark.usefixtures("fixture_counts")
def test_an_output_path_that_is_a_file_stops_the_command_without_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")

    code = run("--raw", str(RAW_FIXTURE), "--out", str(blocker))

    printed = capsys.readouterr()
    assert code == 2
    assert printed.err.startswith("HIBA: ")
    assert "Traceback" not in printed.out + printed.err
    assert blocker.read_text(encoding="utf-8") == "x"
