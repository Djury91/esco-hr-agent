"""The text of one ESCO concept in each of the three indexes (DESIGN 6.3).

One concept is one document in every index. The skill type and the relations are metadata, never
text (they carry no retrieval signal). The dense text keeps the exact shape the embedder was
measured with (E1, `labels_desc`), so a change here changes every vector and the fitted
thresholds: re-ingest and re-fit before touching it.
"""

from collections.abc import Iterable

from esco_hr_agent.esco.models import Occupation, Skill

PASSAGE_PREFIX = "passage: "


def dense_text(record: Occupation | Skill) -> str:
    """`passage: ` + Hungarian labels, Hungarian description, then the English labels."""
    hu = _labels_line(record.preferred_label.hu, record.alt_labels.hu)
    en = _labels_line(record.preferred_label.en, record.alt_labels.en)
    description = record.description.hu or ""
    # An absent description leaves an empty line: collapse it, as the measured documents did.
    return PASSAGE_PREFIX + f"{hu}\n{description}\n{en}".replace("\n\n", "\n")


def bm25_hu_text(record: Occupation | Skill) -> str:
    """The Hungarian labels and the Hungarian description, one per line."""
    labels = _labels_line(record.preferred_label.hu, record.alt_labels.hu)
    return "\n".join(part for part in (labels, record.description.hu or "") if part)


def bm25_en_text(record: Occupation | Skill) -> str:
    """The English preferred and alternative labels (the English description did not help)."""
    return _labels_line(record.preferred_label.en, record.alt_labels.en)


def _labels_line(preferred: str | None, alternatives: Iterable[str]) -> str:
    return "; ".join(label for label in (preferred, *alternatives) if label)
