"""The ESCO snapshot that lives in the repository (T-09, AC-9, AC-11).

These tests read the committed files, so they run in every `poe check` and in CI. They never
rebuild the snapshot and never compare gzip bytes: the compressed bytes depend on the zlib build,
so the content is identified by `content_sha256` (T-02).
"""

import gzip
import hashlib
from pathlib import Path

import pytest

from esco_hr_agent.esco.catalogue import Catalogue, build_catalogue, normalise_label
from esco_hr_agent.esco.models import Occupation, Skill
from esco_hr_agent.esco.snapshot import SnapshotManifest, read_snapshot
from esco_hr_agent.esco.snapshot_build import snapshot_paths
from esco_hr_agent.esco.verify import EXPECTED_COUNTS, verify

RELEASE = "v1.2.1"
TYPED_WITH_OTHER_HYPHENS = 200  # at least: names that ESCO writes with a non-breaking hyphen
SIZE_LIMIT_BYTES = 20 * 1000 * 1000  # STATUS Q7
FOOTER = (
    "Ez a szolgáltatás az Európai Bizottság ESCO osztályozását használja. "
    "Az adatok a v1.2.1 kiadás magyar és angol nyelvű, átalakított részhalmazai."
)


@pytest.fixture(scope="module")
def snapshot_dir() -> Path:
    return Path(__file__).resolve().parent.parent.parent / "data" / "snapshot"


@pytest.fixture(scope="module")
def manifest(snapshot_dir: Path) -> SnapshotManifest:
    _, manifest_path = snapshot_paths(snapshot_dir, RELEASE)
    return SnapshotManifest.model_validate_json(manifest_path.read_bytes())


@pytest.fixture(scope="module")
def records(snapshot_dir: Path, manifest: SnapshotManifest) -> list[Occupation | Skill]:
    snapshot_path, _ = snapshot_paths(snapshot_dir, RELEASE)
    return read_snapshot(snapshot_path, expected_sha256=manifest.sha256)


# AC-9 ------------------------------------------------------------------------------------------


def test_the_snapshot_is_small_enough_for_the_repository(snapshot_dir: Path) -> None:
    snapshot_path, _ = snapshot_paths(snapshot_dir, RELEASE)

    assert 0 < snapshot_path.stat().st_size < SIZE_LIMIT_BYTES


def test_the_file_matches_the_hashes_and_the_size_of_the_manifest(
    snapshot_dir: Path, manifest: SnapshotManifest
) -> None:
    snapshot_path, _ = snapshot_paths(snapshot_dir, RELEASE)
    data = snapshot_path.read_bytes()

    assert manifest.release == RELEASE
    assert hashlib.sha256(data).hexdigest() == manifest.sha256
    assert len(data) == manifest.size_bytes
    assert hashlib.sha256(gzip.decompress(data)).hexdigest() == manifest.content_sha256


def test_the_manifest_counts_are_those_of_release_v1_2_1(manifest: SnapshotManifest) -> None:
    assert manifest.occupations == EXPECTED_COUNTS["occupation"] == 3039
    assert manifest.skills == EXPECTED_COUNTS["skill"] == 13939


def test_the_snapshot_holds_exactly_the_expected_concepts(
    records: list[Occupation | Skill],
) -> None:
    assert sum(isinstance(r, Occupation) for r in records) == 3039
    assert sum(isinstance(r, Skill) for r in records) == 13939
    assert len({r.uri for r in records}) == len(records)
    assert [(r.kind, r.uri) for r in records] == sorted((r.kind, r.uri) for r in records)


def test_the_snapshot_passes_the_verification_of_the_build(
    records: list[Occupation | Skill],
) -> None:
    report = verify(records)

    assert report.counts == EXPECTED_COUNTS
    for coverage in report.coverage.values():
        assert coverage.hu_label == coverage.total
        assert coverage.hu_description == coverage.total
    assert report.linked_skills > 0


def test_there_are_no_hidden_labels(
    records: list[Occupation | Skill],
) -> None:
    assert all(not r.hidden_labels.hu and not r.hidden_labels.en for r in records)


def test_the_bytes_are_free_of_windows_line_endings(snapshot_dir: Path) -> None:
    snapshot_path, manifest_path = snapshot_paths(snapshot_dir, RELEASE)

    content = gzip.decompress(snapshot_path.read_bytes())
    assert b"\r" not in content and content.endswith(b"\n")
    manifest_bytes = manifest_path.read_bytes()
    assert b"\r" not in manifest_bytes and manifest_bytes.endswith(b"\n")


def test_the_manifest_carries_no_path_and_no_time(snapshot_dir: Path) -> None:
    _, manifest_path = snapshot_paths(snapshot_dir, RELEASE)

    text = manifest_path.read_text(encoding="utf-8")
    assert "\\" not in text and "/" not in text
    assert set(SnapshotManifest.model_validate_json(text).model_dump()) == set(
        SnapshotManifest.model_fields
    )


# AC-11 -----------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def readme(snapshot_dir: Path) -> str:
    raw = (snapshot_dir / "README.md").read_bytes()
    assert b"\r" not in raw
    return raw.decode("utf-8")


def test_the_readme_carries_the_attribution_text_of_the_design_word_for_word(readme: str) -> None:
    assert FOOTER in readme


def test_the_readme_says_that_this_is_a_transformed_subset(readme: str) -> None:
    assert "átalakított" in readme
    assert "részhalmaz" in readme
    assert "magyar" in readme and "angol" in readme


def test_the_readme_names_the_release_the_source_and_the_licence_basis(readme: str) -> None:
    assert "v1.2.1" in readme
    assert "https://ec.europa.eu/esco/api" in readme
    assert "2011/833/EU" in readme


def test_the_readme_gives_the_commands_to_rebuild(readme: str) -> None:
    assert "uv run poe ingest fetch" in readme
    assert "uv run poe ingest snapshot --raw data/raw/esco/v1.2.1" in readme
    assert "content_sha256" in readme


def test_the_readme_is_short(readme: str) -> None:
    assert len(readme.splitlines()) <= 60


def test_every_hungarian_name_matches_when_it_is_typed_with_a_plain_hyphen(
    records: list[Occupation | Skill],
) -> None:
    names = [record.preferred_label.hu for record in records]
    special = [name for name in names if "\u2011" in name]

    assert len(special) >= TYPED_WITH_OTHER_HYPHENS
    for name in special:
        assert normalise_label(name) == normalise_label(name.replace("\u2011", "-"))


def test_every_occupation_has_an_essential_skill(records: list[Occupation | Skill]) -> None:
    """The coverage is a share of the essential skills, so it needs at least one (T-19, T-21)."""
    occupations = [record for record in records if isinstance(record, Occupation)]

    assert len(occupations) == EXPECTED_COUNTS["occupation"]
    assert [o.uri for o in occupations if not o.essential_skills] == []


def test_the_paired_occupation_names_of_the_real_catalogue(
    records: list[Occupation | Skill], tmp_path: Path
) -> None:
    """STATUS Q97 on the real data: one half of the pair is enough, unless it is ambiguous."""
    path = tmp_path / "catalogue.sqlite"
    build_catalogue(records, path, RELEASE)
    with Catalogue.open(path, expected_release=RELEASE) as catalogue:

        def names(text: str) -> list[str]:
            found = catalogue.exact_matches("occupation", text, preferred_only=True)
            return [catalogue.display_name(uri)[0] for uri in found]

        assert names("pincér") == names("pincérnő") == ["pincér/pincérnő"]
        assert names("szülésznő") == ["szülész/szülésznő"]
        assert names("házigazda") == ["házigazda/háziasszony"]
        assert names("titkár") == []  # also a name of "igazgatási asszisztens"
        assert names("hostess") == []  # also a name of three other occupations
