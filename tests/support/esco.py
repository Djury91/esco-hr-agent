"""Helpers for the synthetic ESCO fixture `tests/fixtures/esco_mini/snapshot.jsonl`.

The fixture has 5 occupations and 26 skills with invented URIs. The constants below name the
concepts that carry the properties other tests rely on. A catalogue returned by
`mini_catalogue` is open; close it (or use it in a `with` block), because an open SQLite file
cannot be deleted on Windows.
"""

from pathlib import Path

from esco_hr_agent.esco.catalogue import Catalogue, build_catalogue
from esco_hr_agent.esco.models import Occupation, Skill, parse_record

MINI_RELEASE = "v1.2.1"
FIXTURE_PATH = Path(__file__).resolve().parent.parent / "fixtures" / "esco_mini" / "snapshot.jsonl"

_OCCUPATION_URI = "http://data.europa.eu/esco/occupation/fixture-{:04d}"
_SKILL_URI = "http://data.europa.eu/esco/skill/fixture-{:04d}"

# Cook: 6 essential and 3 optional skills (essential 0001-0006, optional 0007-0009).
COOK = _OCCUPATION_URI.format(1)
WAITER = _OCCUPATION_URI.format(2)
DEVELOPER = _OCCUPATION_URI.format(3)
# The Hungarian alternative label "pénztáros" of the shop assistant is the preferred label of
# the cashier.
SHOP_ASSISTANT = _OCCUPATION_URI.format(4)
CASHIER = _OCCUPATION_URI.format(5)
OCCUPATION_SHARED_LABEL = "pénztáros"

# "vevők kiszolgálása" is an alternative Hungarian label of both skills.
SKILL_SERVE_CUSTOMERS = _SKILL_URI.format(10)
SKILL_INFORM_CUSTOMERS = _SKILL_URI.format(15)
SKILL_SHARED_LABEL = "vevők kiszolgálása"

# No Hungarian texts: preferred label, alternative labels and description fall back to English.
SKILL_FALLBACK = _SKILL_URI.format(9)
SKILL_FALLBACK_LABEL = "food allergens"

# A skill without a type and reuse level.
SKILL_UNTYPED = _SKILL_URI.format(26)

COOK_ESSENTIAL = tuple(_SKILL_URI.format(number) for number in range(1, 7))
COOK_OPTIONAL = tuple(_SKILL_URI.format(number) for number in (7, 8, 9))

OCCUPATION_COUNT = 5
SKILL_COUNT = 26
UNKNOWN_URI = "http://data.europa.eu/esco/skill/does-not-exist"


def mini_records() -> list[Occupation | Skill]:
    """The fixture records, sorted by `(kind, uri)` as in a snapshot."""
    text = FIXTURE_PATH.read_text(encoding="utf-8")
    return [parse_record(line) for line in text.splitlines() if line]


def mini_catalogue(tmp_path: Path) -> Catalogue:
    """Build the fixture catalogue under `tmp_path` and return it open (the caller closes it)."""
    path = tmp_path / "catalogue.sqlite"
    build_catalogue(mini_records(), path, MINI_RELEASE)
    return Catalogue.open(path, expected_release=MINI_RELEASE)
