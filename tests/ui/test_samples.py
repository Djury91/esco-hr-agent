"""The reader of the demo CV manifest (`src/esco_hr_agent/samples.py`), used by the UI and T-37."""

from pathlib import Path

import pytest

from esco_hr_agent.samples import (
    SampleError,
    default_samples_dir,
    load_samples,
    read_sample_text,
)

REAL = default_samples_dir()


def write_manifest(directory: Path, body: str) -> Path:
    (directory / "manifest.yaml").write_text(body, encoding="utf-8")
    return directory


ENTRY = """
- cv_id: cv-x
  file: cv-x.md
  title: Teszt Elek, szakács
  occupation_uri: http://data.europa.eu/esco/occupation/x
  occupation_label: szakács
  group: null
  fit: strong
  note: Egy megjegyzés.
"""


def test_the_six_demo_cvs_load_in_the_order_of_the_manifest() -> None:
    samples = load_samples(REAL)

    assert [s.cv_id for s in samples] == [f"cv-0{n}" for n in range(1, 7)]
    assert samples[0].group == "bolti-eladó"
    assert samples[3].group is None
    assert all(read_sample_text(REAL, sample).strip() for sample in samples)


def test_the_folder_can_be_set_by_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SAMPLE_CVS_DIR", "C:/elsewhere")
    assert default_samples_dir() == Path("C:/elsewhere")


@pytest.mark.parametrize(
    "body",
    [
        "not: a list",
        "- just a string",
        ENTRY.replace("file: cv-x.md\n", ""),
        ENTRY.replace("group: null", "group: 5"),
        ENTRY + ENTRY,
        ": : :",
    ],
)
def test_a_bad_manifest_is_a_sample_error(tmp_path: Path, body: str) -> None:
    with pytest.raises(SampleError):
        load_samples(write_manifest(tmp_path, body))


def test_a_missing_manifest_is_a_sample_error(tmp_path: Path) -> None:
    with pytest.raises(SampleError):
        load_samples(tmp_path)


def test_a_file_name_that_leaves_the_folder_is_refused(tmp_path: Path) -> None:
    (tmp_path / "secret.md").write_text("titok", encoding="utf-8")
    inner = tmp_path / "cvs"
    inner.mkdir()
    (sample,) = load_samples(write_manifest(inner, ENTRY.replace("cv-x.md", "../secret.md")))

    with pytest.raises(SampleError):
        read_sample_text(inner, sample)


def test_a_missing_sample_file_is_a_sample_error(tmp_path: Path) -> None:
    (sample,) = load_samples(write_manifest(tmp_path, ENTRY))

    with pytest.raises(SampleError):
        read_sample_text(tmp_path, sample)
