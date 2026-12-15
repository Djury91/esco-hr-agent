"""The link of an ESCO record on the public portal (DESIGN 11.1, 11.2)."""

import re
from typing import Final, cast

from esco_hr_agent.esco.models import Kind

_PORTAL = "https://esco.ec.europa.eu/hu/classification"
#: a concept URI of an occupation or a skill; the id has no character that could end a link
_CONCEPT: Final = re.compile(r"http://data\.europa\.eu/esco/(occupation|skill)/[A-Za-z0-9-]{1,64}")


def esco_link(kind: Kind, uri: str) -> str:
    """The portal page of the record; the URI follows `?uri=` as it is."""
    return f"{_PORTAL}/{kind}?uri={uri}"


def portal_link(uri: str | None) -> str | None:
    """The portal page of an occupation or skill URI; `None` for anything else."""
    match = _CONCEPT.fullmatch(uri) if uri else None
    return None if match is None else esco_link(cast(Kind, match[1]), match[0])
