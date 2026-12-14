"""`GET /v1/esco/{kind}?uri=`: the catalogue record behind an ESCO link (DESIGN 11.1; T-24).

An unknown URI and a URI of the other kind are the same 404. The catalogue is read in a worker
thread, because it answers from a file.
"""

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException

from esco_hr_agent.api.deps import ReadyDeps
from esco_hr_agent.api.schemas import OccupationView, SkillRef, SkillView
from esco_hr_agent.esco.catalogue import Catalogue, UnknownUri
from esco_hr_agent.esco.links import esco_link
from esco_hr_agent.esco.models import Kind, Occupation
from esco_hr_agent.tools.esco_lookup import esco_lookup

router = APIRouter()
UNKNOWN_RECORD = "Ismeretlen ESCO-azonosító."


@router.get("/v1/esco/{kind}")
async def get_record(kind: Kind, uri: str, deps: ReadyDeps) -> OccupationView | SkillView:
    try:
        return await asyncio.to_thread(_view, deps.catalogue, kind, uri)
    except UnknownUri:
        raise HTTPException(status_code=404, detail=UNKNOWN_RECORD) from None


def _view(catalogue: Catalogue, kind: Kind, uri: str) -> OccupationView | SkillView:
    record = esco_lookup(uri, catalogue)
    if record.kind != kind:
        raise UnknownUri(uri, kind)
    label, language = catalogue.display_name(uri)
    common: dict[str, Any] = {
        "uri": uri,
        "label": label,
        "display_lang": language,
        "preferred_label": record.preferred_label,
        "alt_labels": record.alt_labels,
        "description": record.description,
        "lang_fallback": record.lang_fallback,
        "esco_link": esco_link(kind, uri),
    }
    if isinstance(record, Occupation):
        return OccupationView(
            **common,
            isco_code=record.isco_code,
            essential_skills=_refs(catalogue, record.essential_skills),
            optional_skills=_refs(catalogue, record.optional_skills),
        )
    return SkillView(**common, skill_type=record.skill_type, reuse_level=record.reuse_level)


def _refs(catalogue: Catalogue, uris: list[str]) -> list[SkillRef]:
    names = {uri: catalogue.display_name(uri) for uri in uris}
    return [SkillRef(uri=uri, label=names[uri][0], lang=names[uri][1]) for uri in uris]
