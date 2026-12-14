"""Types of the CV extraction: what the model may answer and what the code hands on (T-16).

`ExtractionLines` is the model's answer (ADR-013, decision 1): a line number and two terms per
skill, never a quote. `ExtractionResult` is the checked outcome; it is frozen and survives a JSON
round trip, because the extraction cache (T-17) stores it.
"""

from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from esco_hr_agent.llm.base import LlmCallRecord

#: the most skills one call may list; also the `maxItems` of the schema sent to Ollama
MAX_ITEMS: Final = 15

ExtractionStatus = Literal["ok", "partial", "llm_error", "unreadable"]
DropReason = Literal["invalid_line", "placeholder", "injection", "duplicate"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class SkillRef(_Strict):
    """One skill the model found: the line it cites, the Hungarian term and its English twin."""

    line: int = Field(ge=1)
    hu_term: str
    en_term: str

    @field_validator("hu_term", "en_term")
    @classmethod
    def _not_blank(cls, term: str) -> str:
        if not term.strip():
            raise ValueError("a term cannot be blank")
        return term


class ExtractionLines(_Strict):
    """The whole answer of `extract_skills.v3`."""

    skills: list[SkillRef] = Field(max_length=MAX_ITEMS)


class ExtractedMention(_Strict):
    """A kept skill. `text` is the CV's own line, copied by code; the model never writes it."""

    line: int
    text: str
    hu_term: str
    en_term: str


class ExtractionResult(_Strict):
    """What `extract` returns.

    `unread_lines` are the lines the model never looked at (the lines of a failed continuation
    call, or what a full second answer left uncited). `drops` counts the items the code threw
    away, by reason; `calls` holds the record of every model call, failed and repaired ones too.
    """

    status: ExtractionStatus
    mentions: tuple[ExtractedMention, ...]
    unread_lines: tuple[int, ...]
    drops: dict[DropReason, int]
    calls: tuple[LlmCallRecord, ...]
