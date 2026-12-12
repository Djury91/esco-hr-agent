"""Output schemas of the L1 cases (frozen with the fixtures; hashed in MANIFEST.json).

They mirror the structured outputs planned in docs/DESIGN.md §4.2 and §8. The same Pydantic model
validates the answer and, as a JSON schema, is passed to Ollama's ``format`` field.
"""

from __future__ import annotations

import copy
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Skill(_Strict):
    mention: str = Field(min_length=1)
    evidence: str = Field(min_length=1)
    hu_term: str = Field(min_length=1)
    en_term: str = Field(min_length=1)


class Extraction(_Strict):
    skills: list[Skill] = Field(max_length=25)


Weekday = Literal["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
Intent = Literal["job_profile", "cv_match", "cv_skills", "interview_prep", "out_of_scope"]


class Constraints(_Strict):
    weekday: Weekday | None
    part_of_day: Literal["morning", "afternoon"] | None
    week: Literal["this_week", "next_week"] | None


class Plan(_Strict):
    intent: Intent
    job_title: str | None
    job_text: str | None
    target_candidate: str | None
    constraints: Constraints


class Rewrite(_Strict):
    terms_hu: list[str] = Field(min_length=1, max_length=5)
    terms_en: list[str] = Field(min_length=1, max_length=5)


def questions_model(skill_uris: list[str]) -> type[BaseModel]:
    """Interview questions: exactly one item per given URI; the URI is an enum (code decides)."""
    uri_type: Any = Literal[tuple(skill_uris)]
    question = create_model(
        "Question",
        __config__=ConfigDict(extra="forbid"),
        skill_uri=(uri_type, ...),
        question=(str, Field(min_length=1)),
    )
    n = len(skill_uris)
    return create_model(
        "Questions",
        __config__=ConfigDict(extra="forbid"),
        questions=(list[question], Field(min_length=n, max_length=n)),  # type: ignore[valid-type]
    )


def model_for(prompt: str, skill_uris: list[str] | None = None) -> type[BaseModel] | None:
    """The output model of a prompt; ``None`` for free-text prompts."""
    if prompt == "extract_skills.v1":
        return Extraction
    if prompt == "plan.v1":
        return Plan
    if prompt == "rewrite_query.v1":
        return Rewrite
    if prompt == "interview_questions.v1":
        return questions_model(skill_uris or [])
    return None


def ollama_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema with every ``$ref`` inlined (keeps Ollama's grammar converter on safe ground)."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].rsplit("/", 1)[-1]
                return resolve(copy.deepcopy(defs[name]))
            return {k: resolve(v) for k, v in node.items()}
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node

    resolved: dict[str, Any] = resolve(schema)
    return resolved
