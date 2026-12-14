"""The link of an ESCO record on the public portal (DESIGN 11.1, 11.2)."""

from esco_hr_agent.esco.models import Kind

_PORTAL = "https://esco.ec.europa.eu/hu/classification"


def esco_link(kind: Kind, uri: str) -> str:
    """The portal page of the record; the URI follows `?uri=` as it is."""
    return f"{_PORTAL}/{kind}?uri={uri}"
