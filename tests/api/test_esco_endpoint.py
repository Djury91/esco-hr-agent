"""T-24 AC-10, AC-11, AC-12: `GET /v1/esco/{kind}?uri=`, the catalogue behind the ESCO links.

The expected texts are read from the fixture records (`support.esco.mini_records`), not from the
catalogue code. The cook has a skill without a Hungarian name (`food allergens`, the third optional
one), which is the case of AC-12.
"""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from support.assess import S1, S2, S7, S8, S9
from support.esco import COOK, SKILL_FALLBACK, SKILL_UNTYPED, UNKNOWN_URI, WAITER, mini_records

from api.api_rig import World
from api.run_rig import calm
from esco_hr_agent.esco.models import Occupation, Skill

RECORDS = {record.uri: record for record in mini_records()}
LINK = "https://esco.ec.europa.eu/hu/classification/{kind}?uri={uri}"
COMMON = {
    "uri",
    "kind",
    "label",
    "display_lang",
    "preferred_label",
    "alt_labels",
    "description",
    "lang_fallback",
    "esco_link",
}
OCCUPATION_ONLY = {"isco_code", "essential_skills", "optional_skills"}
SKILL_ONLY = {"skill_type", "reuse_level"}


@pytest.fixture
def client(world: World) -> Iterator[TestClient]:
    with calm(world) as running_client:
        yield running_client


def _get(client: TestClient, kind: str, uri: str) -> Response:
    return client.get(f"/v1/esco/{kind}", params={"uri": uri})


def _reference(uri: str) -> dict[str, Any]:
    """How the endpoint lists a skill of an occupation: its URI, label to show and language."""
    record = RECORDS[uri]
    english = "preferred_label" in record.lang_fallback
    return {"uri": uri, "label": record.preferred_label.hu, "lang": "en" if english else "hu"}


# --- AC-10: both kinds ---------------------------------------------------------------------------


def test_ac10_an_occupation_comes_with_its_labels_description_skills_and_link(
    client: TestClient,
) -> None:
    record = RECORDS[COOK]
    assert isinstance(record, Occupation)

    response = _get(client, "occupation", COOK)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert response.json() == {
        "uri": COOK,
        "kind": "occupation",
        "label": "szakács",
        "display_lang": "hu",
        "preferred_label": {"hu": "szakács", "en": "cook"},
        "alt_labels": {"hu": ["főszakács", "konyhai szakács"], "en": ["chef", "kitchen cook"]},
        "description": record.description.model_dump(),
        "lang_fallback": [],
        "esco_link": LINK.format(kind="occupation", uri=COOK),
        "isco_code": "5120",
        "essential_skills": [_reference(uri) for uri in record.essential_skills],
        "optional_skills": [_reference(uri) for uri in record.optional_skills],
    }
    assert [s["uri"] for s in response.json()["essential_skills"]][:2] == [S1, S2]


def test_ac10_a_skill_comes_with_its_type_and_reuse_level_and_no_occupation_fields(
    client: TestClient,
) -> None:
    record = RECORDS[S1]
    assert isinstance(record, Skill)

    response = _get(client, "skill", S1)

    assert response.status_code == 200
    assert response.json() == {
        "uri": S1,
        "kind": "skill",
        "label": "ételek elkészítése",
        "display_lang": "hu",
        "preferred_label": {"hu": "ételek elkészítése", "en": "prepare dishes"},
        "alt_labels": {"hu": ["étel készítése"], "en": ["cook dishes"]},
        "description": record.description.model_dump(),
        "lang_fallback": [],
        "esco_link": LINK.format(kind="skill", uri=S1),
        "skill_type": "skill",
        "reuse_level": "sector-specific",
    }


@pytest.mark.parametrize(
    ("kind", "uri", "own"),
    [("occupation", COOK, OCCUPATION_ONLY), ("skill", S1, SKILL_ONLY)],
)
def test_ac10_the_fields_are_the_common_ones_and_those_of_the_kind(
    client: TestClient, kind: str, uri: str, own: set[str]
) -> None:
    body = _get(client, kind, uri).json()

    assert set(body) == COMMON | own


def test_ac10_a_skill_without_type_and_reuse_level_has_the_fields_with_nothing_in_them(
    client: TestClient,
) -> None:
    body = _get(client, "skill", SKILL_UNTYPED).json()

    assert body["skill_type"] is None and body["reuse_level"] is None
    assert body["label"] == "hibakeresés"


def test_ac10_the_link_names_the_kind_of_the_record_and_its_uri(client: TestClient) -> None:
    for kind, uri in (("occupation", WAITER), ("skill", S7), ("skill", S8)):
        link = _get(client, kind, uri).json()["esco_link"]

        assert link == f"https://esco.ec.europa.eu/hu/classification/{kind}?uri={uri}"


# --- AC-11: what is refused ----------------------------------------------------------------------


def test_ac11_an_unknown_uri_is_404_and_a_known_one_is_not(client: TestClient) -> None:
    assert _get(client, "skill", S1).status_code == 200  # the control: the route is there
    for kind in ("skill", "occupation"):
        response = _get(client, kind, UNKNOWN_URI)

        assert response.status_code == 404, kind
        assert response.headers["content-type"].startswith("application/json")
        assert response.json()["detail"] != "Not Found"  # ours, not the one of a missing route


@pytest.mark.parametrize(("kind", "uri"), [("skill", COOK), ("occupation", S1)])
def test_ac11_a_uri_of_the_other_kind_is_404(client: TestClient, kind: str, uri: str) -> None:
    assert _get(client, "occupation" if kind == "skill" else "skill", uri).status_code == 200

    response = _get(client, kind, uri)

    assert response.status_code == 404


@pytest.mark.parametrize("kind", ["concept", "Occupation", "skills", "occupations", "0"])
def test_ac11_a_kind_that_is_not_occupation_or_skill_is_422(client: TestClient, kind: str) -> None:
    response = _get(client, kind, COOK)

    assert response.status_code == 422
    assert all(set(problem) == {"loc", "type"} for problem in response.json()["detail"])


def test_ac11_a_request_without_a_uri_is_422(client: TestClient) -> None:
    response = client.get("/v1/esco/skill")

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["query", "uri"]


def test_ac11_a_service_that_is_not_ready_is_503(world: World) -> None:
    (world.index_dir / "catalogue.sqlite").unlink()
    with calm(world, ready=False) as client:
        response = _get(client, "skill", S1)

        assert response.status_code == 503
        assert "katalógus" in response.json()["detail"]


# --- AC-12: the label in another language ---------------------------------------------------------


def test_ac12_a_skill_without_a_hungarian_name_is_shown_in_english_and_says_so(
    client: TestClient,
) -> None:
    response = _get(client, "skill", SKILL_FALLBACK)

    body = response.json()
    assert response.status_code == 200
    assert (body["label"], body["display_lang"]) == ("food allergens", "en")
    assert "preferred_label" in body["lang_fallback"]
    assert set(body["lang_fallback"]) == {"preferred_label", "alt_labels", "description"}
    assert body["preferred_label"]["en"] == "food allergens"


def test_ac12_the_list_of_an_occupation_marks_the_english_name_of_its_skill(
    client: TestClient,
) -> None:
    body = _get(client, "occupation", COOK).json()

    assert body["optional_skills"][-1] == {"uri": S9, "label": "food allergens", "lang": "en"}
    assert {s["lang"] for s in body["essential_skills"]} == {"hu"}
    assert _get(client, "skill", S1).json()["display_lang"] == "hu"
