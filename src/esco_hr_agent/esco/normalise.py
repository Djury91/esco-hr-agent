"""Turn one raw ESCO resource document into a snapshot record (DESIGN 10.2, step 2; ADR-003).

Only the `hu` and `en` language keys are read; the sparse `en-us` variant never stands in for
`en`. The rules, each one deterministic and tested:

- Texts are stripped of edge whitespace; a blank text is a missing text.
- A missing Hungarian preferred label or description is replaced by the English one and the field
  is named in `lang_fallback` (never silently). With neither language there is an error where the
  model requires the field (the preferred label) and an empty field where it does not.
- A concept without a Hungarian preferred label is untranslated as a whole, so its alternative
  labels fall back to the English ones too. For a translated concept, having no Hungarian
  alternative labels is the normal state (86% of the skills) and no fallback: the English list is
  in the record next to the empty Hungarian one.
- Alternative labels are de-duplicated, never equal to the preferred label of their language,
  and sorted; linked skill URIs are sorted. The record does not depend on the order of the raw
  document.
- A skill linked as essential and as optional is essential only (T-02 refuses it twice).
- Hidden labels do not exist in the API data (STATUS Q17): the field stays empty.
"""

import re
from collections.abc import Mapping
from typing import Any, Literal

from pydantic import ValidationError

from esco_hr_agent.esco import fetch
from esco_hr_agent.esco.models import (
    Description,
    FallbackField,
    Kind,
    LabelLists,
    Occupation,
    PreferredLabel,
    Skill,
)

_ISCO_PREFIX = re.compile(r"\d{4}")
_SKILL_TYPES: dict[str, Literal["skill", "knowledge"]] = {
    "skill": "skill",
    "knowledge": "knowledge",
}


class IngestError(Exception):
    """The raw data cannot become a trustworthy snapshot; the message is for the operator."""


def _clean(value: object, what: str) -> str | None:
    """The stripped text, or None for a missing or blank one; a non-text value is an error."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise IngestError(f"{what}: szöveget vártam, ez jött: {value!r}")
    return value.strip() or None


def _mapping(value: object, what: str) -> Mapping[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise IngestError(f"{what}: nyelvenkénti szótárat vártam, ez jött: {type(value).__name__}")
    return value


def _preferred(raw: Mapping[str, Any]) -> tuple[PreferredLabel, bool]:
    """The preferred label and whether the Hungarian one is the English copy."""
    labels = _mapping(raw.get("preferredLabel"), "preferredLabel")
    hungarian = _clean(labels.get("hu"), "preferredLabel.hu")
    english = _clean(labels.get("en"), "preferredLabel.en")
    if hungarian is not None:
        return PreferredLabel(hu=hungarian, en=english), False
    if english is None:
        raise IngestError("sem magyar, sem angol elsődleges címke van")
    return PreferredLabel(hu=english, en=english), True


def _alternatives(entries: object, preferred: str | None, what: str) -> list[str]:
    if entries is None:
        return []
    if not isinstance(entries, list):
        raise IngestError(f"{what}: listát vártam, ez jött: {type(entries).__name__}")
    texts = {text for entry in entries if (text := _clean(entry, what)) is not None}
    texts.discard(preferred)
    return sorted(texts)


def _alt_labels(
    raw: Mapping[str, Any], preferred: PreferredLabel, untranslated: bool
) -> tuple[LabelLists, bool]:
    """The alternative labels and whether the Hungarian list is the English one."""
    labels = _mapping(raw.get("alternativeLabel"), "alternativeLabel")
    hungarian = _alternatives(labels.get("hu"), preferred.hu, "alternativeLabel.hu")
    english = _alternatives(labels.get("en"), preferred.en, "alternativeLabel.en")
    if untranslated and not hungarian and english:
        return LabelLists(hu=list(english), en=english), True
    return LabelLists(hu=hungarian, en=english), False


def _description_text(descriptions: Mapping[str, Any], language: str) -> str | None:
    entry = descriptions.get(language)
    if entry is None:
        return None
    if not isinstance(entry, dict):
        raise IngestError(f"description.{language}: a literal-t tartalmazó szótárat vártam")
    return _clean(entry.get("literal"), f"description.{language}.literal")


def _description(raw: Mapping[str, Any]) -> tuple[Description, bool]:
    descriptions = _mapping(raw.get("description"), "description")
    hungarian = _description_text(descriptions, "hu")
    english = _description_text(descriptions, "en")
    if hungarian is None and english is not None:
        return Description(hu=english, en=english), True
    return Description(hu=hungarian, en=english), False


def _link_uris(links: Mapping[str, Any], name: str) -> list[str]:
    entries = links.get(name)
    if entries is None:
        return []
    if not isinstance(entries, list):
        raise IngestError(f"_links.{name}: listát vártam, ez jött: {type(entries).__name__}")
    uris: list[str] = []
    for entry in entries:
        uri = entry.get("uri") if isinstance(entry, dict) else None
        if not isinstance(uri, str) or not uri.strip():
            raise IngestError(f"_links.{name}: érvénytelen bejegyzés: {entry!r}")
        uris.append(uri)
    return uris


def _single_link(links: Mapping[str, Any], name: str) -> str | None:
    """The one linked URI of a single-valued link (type, reuse level), or None."""
    uris = set(_link_uris(links, name))
    if len(uris) > 1:
        raise IngestError(f"_links.{name}: több különböző bejegyzés van: {sorted(uris)}")
    return next(iter(uris), None)


def _skill_type(links: Mapping[str, Any]) -> Literal["skill", "knowledge"] | None:
    uri = _single_link(links, "hasSkillType")
    if uri is None:
        return None
    try:
        return _SKILL_TYPES[uri.rsplit("/", 1)[-1]]
    except KeyError:
        raise IngestError(f"ismeretlen skill-type: {uri}") from None


def _reuse_level(links: Mapping[str, Any]) -> str | None:
    uri = _single_link(links, "hasReuseLevel")
    return None if uri is None else (uri.rsplit("/", 1)[-1] or None)


def _fallback_marks(preferred: bool, alternative: bool, description: bool) -> list[FallbackField]:
    marks: list[tuple[FallbackField, bool]] = [
        ("preferred_label", preferred),
        ("alt_labels", alternative),
        ("description", description),
    ]
    return [field for field, marked in marks if marked]


def _occupation_fields(raw: Mapping[str, Any], links: Mapping[str, Any]) -> dict[str, Any]:
    code = _clean(raw.get("code"), "code")
    if code is None:
        raise IngestError("hiányzó vagy üres code (ESCO-kód)")
    prefix = code.split(".", 1)[0]
    essential = set(_link_uris(links, "hasEssentialSkill"))
    optional = set(_link_uris(links, "hasOptionalSkill")) - essential
    return {
        "esco_code": code,
        "isco_code": prefix if _ISCO_PREFIX.fullmatch(prefix) else None,
        "essential_skills": sorted(essential),
        "optional_skills": sorted(optional),
    }


def _uri_of(kind: Kind, raw: Mapping[str, Any]) -> str:
    uri = raw.get("uri")
    if not isinstance(uri, str) or not uri.strip():
        raise IngestError("a nyers dokumentumnak nincs használható URI-ja")
    if not fetch.concept_ok(raw, kind, uri):
        raise IngestError(
            f"{uri}: a dokumentum nem {kind}-fogalom (className: {raw.get('className')!r})"
        )
    return uri


def _record(kind: Kind, raw: Mapping[str, Any], uri: str) -> Occupation | Skill:
    preferred, untranslated = _preferred(raw)
    alt_labels, alt_fallback = _alt_labels(raw, preferred, untranslated)
    description, description_fallback = _description(raw)
    links = _mapping(raw.get("_links"), "_links")
    common: dict[str, Any] = {
        "uri": uri,
        "status": _clean(raw.get("status"), "status"),
        "preferred_label": preferred,
        "alt_labels": alt_labels,
        "description": description,
        "lang_fallback": _fallback_marks(untranslated, alt_fallback, description_fallback),
    }
    if kind == "occupation":
        return Occupation(**common, **_occupation_fields(raw, links))
    return Skill(**common, skill_type=_skill_type(links), reuse_level=_reuse_level(links))


def normalise_concept(kind: Kind, raw_doc: Mapping[str, Any]) -> Occupation | Skill:
    """The record of a raw resource document; anything that cannot be trusted is an `IngestError`.

    The raw document is only read.
    """
    uri = _uri_of(kind, raw_doc)
    try:
        return _record(kind, raw_doc, uri)
    except IngestError as error:
        raise IngestError(f"{uri}: {error}") from None
    except ValidationError as error:
        raise IngestError(f"{uri}: érvénytelen rekord ({error.error_count()} hiba)") from error
