"""T-24 AC-9: `esco_lookup(uri, catalogue)` gives the record of an occupation or a skill.

The expected records are read from the fixture file, not from the catalogue code.
"""

import pytest
from support.esco import COOK, COOK_ESSENTIAL, SKILL_FALLBACK, UNKNOWN_URI, mini_records

from esco_hr_agent.esco.catalogue import Catalogue, UnknownUri
from esco_hr_agent.esco.models import Occupation, Skill
from esco_hr_agent.tools.esco_lookup import esco_lookup

RECORDS = {record.uri: record for record in mini_records()}


def test_ac9_an_occupation_uri_gives_the_occupation_record(esco_catalogue: Catalogue) -> None:
    record = esco_lookup(COOK, esco_catalogue)

    assert isinstance(record, Occupation)
    assert record == RECORDS[COOK]
    assert record.essential_skills == list(COOK_ESSENTIAL)


def test_ac9_a_skill_uri_gives_the_skill_record_without_naming_the_kind(
    esco_catalogue: Catalogue,
) -> None:
    record = esco_lookup(COOK_ESSENTIAL[0], esco_catalogue)

    assert isinstance(record, Skill)
    assert record == RECORDS[COOK_ESSENTIAL[0]]


def test_ac9_the_record_keeps_the_marks_of_a_missing_hungarian_text(
    esco_catalogue: Catalogue,
) -> None:
    record = esco_lookup(SKILL_FALLBACK, esco_catalogue)

    assert isinstance(record, Skill)
    assert "preferred_label" in record.lang_fallback


def test_ac9_every_record_of_the_catalogue_is_found(esco_catalogue: Catalogue) -> None:
    for uri, expected in RECORDS.items():
        assert esco_lookup(uri, esco_catalogue) == expected, uri


@pytest.mark.parametrize(
    "uri",
    [
        UNKNOWN_URI,
        "",
        " ",
        COOK + " ",
        COOK.upper(),
        COOK.rsplit("/", 1)[0],
        "szakács",
        "TITOK-nincs-ilyen",
    ],
    ids=["unknown", "empty", "blank", "trailing space", "upper case", "no id", "a label", "text"],
)
def test_ac9_an_unknown_uri_raises_unknown_uri_and_names_the_uri(
    esco_catalogue: Catalogue, uri: str
) -> None:
    with pytest.raises(UnknownUri) as caught:
        esco_lookup(uri, esco_catalogue)

    assert caught.value.uri == uri
