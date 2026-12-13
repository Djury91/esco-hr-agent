"""ESCO record types: the schema of one snapshot line (DESIGN 10.2, ADR-003).

Only the `hu` and `en` languages are kept. When a Hungarian field is missing, the English text
takes its place and the field name is listed in `lang_fallback`, so a consumer can always tell
(DESIGN 10.2: never silently). Hidden labels do not exist in the API data (STATUS Q17), so the
field is there but stays empty.
"""

import json
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

Kind = Literal["occupation", "skill"]
FallbackField = Literal["preferred_label", "alt_labels", "description"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PreferredLabel(_Frozen):
    """The primary label; the Hungarian one is always present (possibly a fallback copy)."""

    hu: str = Field(min_length=1)
    en: str | None = None


class Description(_Frozen):
    """A concept description per language; a missing one is `None`."""

    hu: str | None = None
    en: str | None = None


class LabelLists(_Frozen):
    """Label lists per language (alternative or hidden labels)."""

    hu: list[str] = Field(default_factory=list)
    en: list[str] = Field(default_factory=list)


class _Concept(_Frozen):
    uri: str = Field(min_length=1)
    status: str | None = None
    preferred_label: PreferredLabel
    alt_labels: LabelLists = Field(default_factory=LabelLists)
    hidden_labels: LabelLists = Field(default_factory=LabelLists)
    description: Description = Field(default_factory=Description)
    lang_fallback: list[FallbackField] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_fallback(self) -> Self:
        if "preferred_label" in self.lang_fallback and self.preferred_label.hu != (
            self.preferred_label.en
        ):
            raise ValueError("preferred_label is in lang_fallback but hu differs from en")
        return self


class Occupation(_Concept):
    """An ESCO occupation with its essential and optional skills (URIs)."""

    kind: Literal["occupation"] = "occupation"
    esco_code: str
    isco_code: str | None = None
    essential_skills: list[str] = Field(default_factory=list)
    optional_skills: list[str] = Field(default_factory=list)


class Skill(_Concept):
    """An ESCO skill or knowledge concept."""

    kind: Literal["skill"] = "skill"
    skill_type: Literal["skill", "knowledge"] | None = None
    reuse_level: str | None = None


Record = Annotated[Occupation | Skill, Field(discriminator="kind")]

_RECORD_ADAPTER: TypeAdapter[Occupation | Skill] = TypeAdapter(Record)


def parse_record(line: str | bytes) -> Occupation | Skill:
    """Parse one JSON line; an unknown `kind` or a missing `uri` is a validation error."""
    return _RECORD_ADAPTER.validate_json(line)


def record_to_line(record: Occupation | Skill) -> str:
    """The canonical JSON text of a record: sorted keys, compact, UTF-8 characters as they are."""
    return json.dumps(
        record.model_dump(mode="json"), sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
