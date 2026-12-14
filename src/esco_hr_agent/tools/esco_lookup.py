"""`esco_lookup`: the catalogue record of a URI, whichever kind it is (DESIGN 7)."""

from esco_hr_agent.esco.catalogue import Catalogue, UnknownUri
from esco_hr_agent.esco.models import Occupation, Skill


def esco_lookup(uri: str, catalogue: Catalogue) -> Occupation | Skill:
    """The occupation or skill record of `uri`; an unknown URI raises `UnknownUri`."""
    if catalogue.exists(uri, "occupation"):
        return catalogue.get_occupation(uri)
    if catalogue.exists(uri, "skill"):
        return catalogue.get_skill(uri)
    raise UnknownUri(uri)
