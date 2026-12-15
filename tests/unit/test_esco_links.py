"""The portal link of an ESCO concept URI (DESIGN 11.1, 11.2): only occupations and skills."""

import pytest

from esco_hr_agent.esco.links import esco_link, portal_link

OCCUPATION = "http://data.europa.eu/esco/occupation/90f75f67-495d-49fa-ab57-2f320e251d7e"
SKILL = "http://data.europa.eu/esco/skill/0a2d3ff0-9b2d-4e2c-8d0f-2b7c5a3c1a1e"


def test_an_occupation_uri_gives_its_portal_page() -> None:
    assert portal_link(OCCUPATION) == esco_link("occupation", OCCUPATION)


def test_a_skill_uri_gives_its_portal_page() -> None:
    assert portal_link(SKILL) == esco_link("skill", SKILL)


@pytest.mark.parametrize(
    "uri",
    [
        None,
        "",
        "http://data.europa.eu/esco/isco/C2512",
        "https://data.europa.eu/esco/skill/0a2d3ff0",
        "http://data.europa.eu/esco/skill/",
        "http://data.europa.eu/esco/skill/a b",
        "http://data.europa.eu/esco/skill/a?x=1",
        "http://data.europa.eu/esco/skill/a#x",
        "http://data.europa.eu/esco/skill/a)",
        "http://evil.example/esco/skill/0a2d3ff0",
        "javascript:alert(1)",
        "http://data.europa.eu/esco/skill/" + "a" * 200,
        "http://data.europa.eu/esco/occupation/x\nhttp://evil.example",
    ],
    ids=repr,
)
def test_anything_else_gives_no_link(uri: str | None) -> None:
    """A link is made only from a URI that cannot carry anything but a concept id."""
    assert portal_link(uri) is None
