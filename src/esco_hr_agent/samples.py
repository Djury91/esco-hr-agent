"""The built-in synthetic CVs: the reader of `data/synthetic/cvs/manifest.yaml` (T-25, T-26).

The UI offers them in its sidebar and the cache warm-up (T-37) loads them, so one reader serves
both. It imports only `yaml` and the standard library: the UI image has nothing else.
"""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

MANIFEST_NAME = "manifest.yaml"
SAMPLES_DIR_ENV = "SAMPLE_CVS_DIR"


class SampleError(ValueError):
    """The manifest or a sample file cannot be used; the message names the problem, no content."""


@dataclass(frozen=True)
class Sample:
    """One entry of the manifest."""

    cv_id: str
    file: str
    title: str
    occupation_uri: str
    occupation_label: str
    group: str | None
    fit: str
    note: str


def default_samples_dir() -> Path:
    """`SAMPLE_CVS_DIR` if set, else the folder of the repository checkout."""
    configured = os.environ.get(SAMPLES_DIR_ENV)
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[2] / "data" / "synthetic" / "cvs"


def load_samples(directory: Path) -> tuple[Sample, ...]:
    """The samples of the manifest in its order; `SampleError` on anything unexpected."""
    try:
        document = yaml.safe_load((directory / MANIFEST_NAME).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise SampleError(f"The manifest cannot be read ({type(error).__name__}).") from None
    if not isinstance(document, list):
        raise SampleError("The manifest must be a list of samples.")
    samples = tuple(_sample_of(entry) for entry in document)
    if len({sample.cv_id for sample in samples}) != len(samples):
        raise SampleError("The manifest repeats a cv_id.")
    return samples


def read_sample_text(directory: Path, sample: Sample) -> str:
    """The text of the sample file; a name that leaves the folder is refused."""
    if Path(sample.file).name != sample.file:
        raise SampleError("A sample file must be a plain file name.")
    try:
        return (directory / sample.file).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise SampleError(f"A sample file cannot be read ({type(error).__name__}).") from None


def _sample_of(entry: Any) -> Sample:
    if not isinstance(entry, dict):
        raise SampleError("Every sample of the manifest must be a mapping.")
    group = entry.get("group")
    if group is not None and not isinstance(group, str):
        raise SampleError("The group of a sample must be text or null.")
    return Sample(
        cv_id=_text(entry, "cv_id"),
        file=_text(entry, "file"),
        title=_text(entry, "title"),
        occupation_uri=_text(entry, "occupation_uri"),
        occupation_label=_text(entry, "occupation_label"),
        group=group,
        fit=_text(entry, "fit"),
        note=_text(entry, "note"),
    )


def _text(entry: dict[str, Any], name: str) -> str:
    value = entry.get(name)
    if not isinstance(value, str) or not value:
        raise SampleError(f"A sample of the manifest lacks the text field {name}.")
    return value
