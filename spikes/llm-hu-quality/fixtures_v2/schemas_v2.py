"""Output schema of the v2 extraction variant (frozen with fixtures_v2; hashed in MANIFEST.json).

The model returns a line number instead of a free-text evidence quote; code takes the evidence
from that line, so evidence is verbatim by construction (the model proposes, the code decides).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SkillRef(_Strict):
    line: int = Field(ge=1)
    hu_term: str = Field(min_length=1)
    en_term: str = Field(min_length=1)


class ExtractionV2(_Strict):
    skills: list[SkillRef] = Field(max_length=20)


def numbered(cv: str) -> tuple[str, dict[int, str]]:
    """Number the non-empty CV lines: returns the prompt text and line number -> line text."""
    lines: dict[int, str] = {}
    out = []
    n = 0
    for raw in cv.strip().split("\n"):
        if not raw.strip():
            out.append("")
            continue
        n += 1
        lines[n] = raw
        out.append(f"{n}| {raw}")
    return "\n".join(out), lines
