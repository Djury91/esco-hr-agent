"""Check the normalised records before a snapshot is written (DESIGN 10.2, step 3).

A wrong count, a link to a skill that is not in the release, a repeated URI or a record without a
Hungarian preferred label stops the build with an `IngestError`; nothing is written afterwards.
The language coverage table is part of the report, to compare with spike S1.
"""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import get_args

from esco_hr_agent.esco.models import FallbackField, Kind, Occupation, Skill
from esco_hr_agent.esco.normalise import IngestError

# Release v1.2.1 (spike S1: the search with `selectedVersion` reports these totals).
EXPECTED_COUNTS: Mapping[Kind, int] = {"occupation": 3039, "skill": 13939}

_KINDS: tuple[Kind, ...] = get_args(Kind)
_FIELDS: tuple[FallbackField, ...] = get_args(FallbackField)
_KIND_NAME: dict[Kind, str] = {"occupation": "foglalkozás", "skill": "készség"}
_EXAMPLES = 3


@dataclass(frozen=True)
class Coverage:
    """How many records of a kind have Hungarian text of their own (not an English copy)."""

    total: int
    hu_label: int
    hu_description: int
    hu_alt_labels: int

    @staticmethod
    def _share(count: int, total: int) -> float:
        return count / total if total else 0.0

    @property
    def hu_label_share(self) -> float:
        return self._share(self.hu_label, self.total)

    @property
    def hu_description_share(self) -> float:
        return self._share(self.hu_description, self.total)

    @property
    def hu_alt_labels_share(self) -> float:
        return self._share(self.hu_alt_labels, self.total)


@dataclass(frozen=True)
class VerifyReport:
    counts: dict[Kind, int]
    linked_skills: int
    coverage: dict[Kind, Coverage]
    fallbacks: dict[Kind, dict[FallbackField, int]]


def _check_record(record: Occupation | Skill) -> None:
    if not record.preferred_label.hu.strip():
        raise IngestError(f"{record.uri}: hiányzik a magyar elsődleges címke")


def _check_links(occupation: Occupation) -> None:
    links = [*occupation.essential_skills, *occupation.optional_skills]
    repeated = sorted(uri for uri, number in Counter(links).items() if number > 1)
    if repeated:
        raise IngestError(
            f"{occupation.uri}: a készség többször szerepel (kötelezőként és/vagy "
            f"opcionálisként): {repeated[0]}"
        )


def _check_counts(counts: Mapping[Kind, int], expected: Mapping[Kind, int]) -> None:
    wrong = [
        f"{_KIND_NAME[kind]}: {counts[kind]} van, {expected[kind]} kellene"
        for kind in _KINDS
        if counts[kind] != expected[kind]
    ]
    if wrong:
        raise IngestError("Hibás darabszám: " + "; ".join(wrong) + ".")


def _check_integrity(links: Iterable[tuple[str, list[str]]], skill_uris: set[str]) -> set[str]:
    """Every linked URI must be a skill of the release; the distinct linked URIs come back."""
    linked: set[str] = set()
    dangling: list[tuple[str, str]] = []
    for occupation_uri, uris in links:
        linked.update(uris)
        dangling += [(occupation_uri, uri) for uri in uris if uri not in skill_uris]
    if dangling:
        examples = ", ".join(f"{uri} ({owner})" for owner, uri in dangling[:_EXAMPLES])
        raise IngestError(
            f"{len(dangling)} kapcsolat olyan készségre mutat, ami nincs a kiadásban: {examples}"
        )
    return linked


@dataclass
class _Tally:
    total: int = 0
    hu_label: int = 0
    hu_description: int = 0
    hu_alt_labels: int = 0

    def add(self, record: Occupation | Skill) -> None:
        marks = record.lang_fallback
        self.total += 1
        self.hu_label += "preferred_label" not in marks
        self.hu_description += record.description.hu is not None and "description" not in marks
        self.hu_alt_labels += bool(record.alt_labels.hu) and "alt_labels" not in marks

    def coverage(self) -> Coverage:
        return Coverage(self.total, self.hu_label, self.hu_description, self.hu_alt_labels)


def verify(
    records: Iterable[Occupation | Skill], expected_counts: Mapping[Kind, int] = EXPECTED_COUNTS
) -> VerifyReport:
    """Check the records (read once) and report counts, coverage and fallbacks."""
    seen: set[str] = set()
    counts: Counter[Kind] = Counter()
    tallies = {kind: _Tally() for kind in _KINDS}
    fallbacks = {kind: dict.fromkeys(_FIELDS, 0) for kind in _KINDS}
    skill_uris: set[str] = set()
    links: list[tuple[str, list[str]]] = []
    for record in records:
        if record.uri in seen:
            raise IngestError(f"Ismétlődő URI: {record.uri}")
        seen.add(record.uri)
        _check_record(record)
        counts[record.kind] += 1
        tallies[record.kind].add(record)
        for field in record.lang_fallback:
            fallbacks[record.kind][field] += 1
        if isinstance(record, Skill):
            skill_uris.add(record.uri)
        else:
            _check_links(record)
            links.append((record.uri, [*record.essential_skills, *record.optional_skills]))
    _check_counts({kind: counts[kind] for kind in _KINDS}, expected_counts)
    linked = _check_integrity(links, skill_uris)
    return VerifyReport(
        counts={kind: counts[kind] for kind in _KINDS},
        linked_skills=len(linked),
        coverage={kind: tallies[kind].coverage() for kind in _KINDS},
        fallbacks=fallbacks,
    )
