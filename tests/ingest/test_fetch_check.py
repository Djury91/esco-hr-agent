"""The offline check of a raw ESCO folder and its exit code (T-08, AC-8, AC-9)."""

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import httpx
import pytest
from support.esco_api import OCCUPATIONS, SKILLS, FakeEsco, download

from esco_hr_agent.esco import fetch, raw_check
from esco_hr_agent.ingest import cli


def uuid_of(uri: str) -> str:
    return uri.rsplit("/", 1)[-1]


def skill_file(out: Path, uri: str = SKILLS[0]) -> Path:
    return out / "skill" / f"{uuid_of(uri)}.json"


def failing(out: Path) -> set[str]:
    """Names of the checks that fail on the folder."""
    return {r.name for r in raw_check.run_checks(out) if not r.ok}


def snapshot_tree(out: Path) -> dict[str, tuple[int, int]]:
    """Relative path -> (size, modification time in ns) of every file and folder."""
    return {
        p.relative_to(out).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in [out, *out.rglob("*")]
    }


def refresh_manifest(out: Path) -> None:
    """Make the manifest match the files again, so a test isolates one other defect."""
    path = out / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["files"] = {
        p.relative_to(out).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in fetch.raw_files(out)
    }
    path.write_text(json.dumps(manifest), encoding="utf-8")


@pytest.fixture
def downloaded(tmp_path: Path) -> Path:
    download(tmp_path)
    return tmp_path


# AC-8 ------------------------------------------------------------------------------------------


def test_a_clean_download_passes_every_check(downloaded: Path) -> None:
    results = raw_check.run_checks(downloaded)

    assert [r.name for r in results if not r.ok] == []
    assert {r.name for r in results} >= {
        "enumeration.occupation",
        "enumeration.skill",
        "files.valid",
        "concepts.occupation",
        "concepts.skill",
        "labels.occupation",
        "labels.skill",
        "links.exist_in_release",
        "links.have_files",
        "manifest.sha256",
    }
    assert raw_check.check(downloaded) is True


def test_the_check_writes_nothing(downloaded: Path) -> None:
    before = snapshot_tree(downloaded)

    raw_check.check(downloaded)
    cli.main(["check", "--out", str(downloaded)])

    assert snapshot_tree(downloaded) == before


def test_the_check_needs_no_network(downloaded: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("the check must not open a connection")

    monkeypatch.setattr(httpx.AsyncClient, "send", forbidden)
    monkeypatch.setattr(httpx.Client, "send", forbidden)

    assert raw_check.check(downloaded) is True


def test_a_folder_that_does_not_exist_fails(tmp_path: Path) -> None:
    assert raw_check.check(tmp_path / "nothing") is False


# AC-9 ------------------------------------------------------------------------------------------


def test_one_changed_byte_fails_the_hash_check(downloaded: Path) -> None:
    path = skill_file(downloaded)
    raw = path.read_bytes()
    path.write_bytes(raw.replace(b"[en]", b"[eX]", 1))
    json.loads(path.read_bytes())

    assert failing(downloaded) == {"manifest.sha256"}
    assert raw_check.check(downloaded) is False


def test_an_extra_file_fails(downloaded: Path) -> None:
    (downloaded / "skill" / "stray.json").write_text("{}", encoding="utf-8")

    assert "manifest.sha256" in failing(downloaded)
    assert "files.valid" in failing(downloaded)


def test_an_extra_file_of_any_name_fails(downloaded: Path) -> None:
    (downloaded / "search" / "occupation" / "notes.txt").write_text("x", encoding="utf-8")

    assert "manifest.sha256" in failing(downloaded)


def test_a_copy_of_a_concept_under_a_new_name_fails(downloaded: Path) -> None:
    source = skill_file(downloaded)
    (downloaded / "skill" / "00000000-0000-0000-0000-00000000ffff.json").write_bytes(
        source.read_bytes()
    )
    refresh_manifest(downloaded)

    assert failing(downloaded) == {"files.valid"}


def test_a_missing_concept_file_fails(downloaded: Path) -> None:
    skill_file(downloaded, SKILLS[3]).unlink()

    assert {"manifest.sha256", "concepts.skill", "links.have_files"} <= failing(downloaded)


def test_a_missing_search_page_fails(downloaded: Path) -> None:
    (downloaded / "search" / "skill" / "page-0001.json").unlink()

    assert "enumeration.skill" in failing(downloaded)
    assert "manifest.sha256" in failing(downloaded)


def test_a_linked_skill_that_is_not_in_the_release_fails(tmp_path: Path) -> None:
    fake = FakeEsco()
    ghost = SKILLS[0][:-4] + "beef"
    fake.docs[OCCUPATIONS[0]]["_links"]["hasOptionalSkill"].append({"uri": ghost, "href": "x"})
    download(tmp_path, fake)

    assert failing(tmp_path) == {"links.exist_in_release", "links.have_files"}
    assert raw_check.check(tmp_path) is False


def test_a_linked_skill_without_a_raw_file_fails(tmp_path: Path) -> None:
    def gone(request: httpx.Request) -> httpx.Response | None:
        if request.url.params.get("uri") == SKILLS[2]:
            return httpx.Response(404, json={"message": "gone"})
        return None

    download(tmp_path, FakeEsco(hook=gone))

    assert failing(tmp_path) == {"concepts.skill", "links.have_files"}


def test_a_concept_without_a_hungarian_label_fails(tmp_path: Path) -> None:
    fake = FakeEsco()
    del fake.docs[SKILLS[1]]["preferredLabel"]["hu"]
    download(tmp_path, fake)

    assert failing(tmp_path) == {"labels.skill"}


def test_a_concept_with_a_blank_english_label_fails(tmp_path: Path) -> None:
    fake = FakeEsco()
    fake.docs[OCCUPATIONS[2]]["preferredLabel"]["en"] = "  "
    download(tmp_path, fake)

    assert failing(tmp_path) == {"labels.occupation"}


def test_a_cut_off_file_fails_even_with_a_matching_manifest(downloaded: Path) -> None:
    path = skill_file(downloaded)
    path.write_bytes(path.read_bytes()[:50])
    refresh_manifest(downloaded)

    assert "files.valid" in failing(downloaded)


def test_a_file_that_describes_another_concept_fails(downloaded: Path) -> None:
    skill_file(downloaded, SKILLS[0]).write_bytes(skill_file(downloaded, SKILLS[1]).read_bytes())
    refresh_manifest(downloaded)

    assert "files.valid" in failing(downloaded)


def test_a_total_that_the_listing_does_not_reach_fails(downloaded: Path) -> None:
    page = downloaded / "search" / "skill" / "page-0001.json"
    doc = json.loads(page.read_text(encoding="utf-8"))
    doc["_embedded"]["results"] = doc["_embedded"]["results"][:1]
    page.write_text(json.dumps(doc), encoding="utf-8")
    refresh_manifest(downloaded)

    assert failing(downloaded) == {
        "enumeration.skill",
        "concepts.skill",
        "links.exist_in_release",
    }


def test_a_manifest_of_another_release_fails(downloaded: Path) -> None:
    path = downloaded / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["release"] = "v1.2.0"
    path.write_text(json.dumps(manifest), encoding="utf-8")

    assert failing(downloaded) == {"manifest.sha256"}


def test_a_missing_manifest_fails(downloaded: Path) -> None:
    (downloaded / "manifest.json").unlink()

    assert failing(downloaded) == {"manifest.sha256"}


# Exit code -------------------------------------------------------------------------------------


def test_the_exit_code_is_zero_only_for_a_clean_folder(
    downloaded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["check", "--out", str(downloaded)]) == 0
    out = capsys.readouterr().out
    assert "FAIL" not in out and "PASS" in out

    skill_file(downloaded).write_bytes(skill_file(downloaded).read_bytes() + b" ")

    assert cli.main(["check", "--out", str(downloaded)]) == 1
    assert "FAIL  manifest.sha256" in capsys.readouterr().out


def test_the_default_folder_comes_from_the_data_directory_setting(
    downloaded: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path_factory.mktemp("data")
    target = data / "raw" / "esco" / "v1.2.1"
    target.parent.mkdir(parents=True)
    shutil.copytree(downloaded, target)
    monkeypatch.setenv("DATA_DIR", str(data))

    assert cli.main(["check"]) == 0


def test_a_manifest_entry_outside_the_folder_counts_as_a_missing_file(downloaded: Path) -> None:
    outside = downloaded.parent / "outside-secret.json"
    outside.write_text("{}", encoding="utf-8")
    path = downloaded / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["files"]["../outside-secret.json"] = hashlib.sha256(b"{}").hexdigest()
    path.write_text(json.dumps(manifest), encoding="utf-8")

    assert failing(downloaded) == {"manifest.sha256"}
