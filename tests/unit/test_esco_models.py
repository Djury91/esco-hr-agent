"""ESCO record models and the synthetic fixture (T-02, AC-1, AC-2)."""

import gzip
import json
import unicodedata
from pathlib import Path

import pytest
from pydantic import ValidationError
from support import esco as fixture

from esco_hr_agent.esco.models import Occupation, Skill, parse_record, record_to_line
from esco_hr_agent.esco.snapshot import write_snapshot


def make_skill(**overrides: object) -> Skill:
    data: dict[str, object] = {
        "uri": "http://data.europa.eu/esco/skill/x",
        "preferred_label": {"hu": "főzés", "en": "cooking"},
    }
    return Skill.model_validate({**data, **overrides})


def by_uri() -> dict[str, Occupation | Skill]:
    return {record.uri: record for record in fixture.mini_records()}


# AC-1


def test_occupation_has_the_design_fields() -> None:
    occupation = Occupation.model_validate(
        {
            "uri": "http://data.europa.eu/esco/occupation/x",
            "status": "released",
            "preferred_label": {"hu": "szakács", "en": "cook"},
            "alt_labels": {"hu": ["főszakács"], "en": ["chef"]},
            "description": {"hu": "Ételt készít.", "en": "Prepares food."},
            "esco_code": "5120.1",
            "isco_code": "5120",
            "essential_skills": ["a"],
            "optional_skills": ["b"],
        }
    )
    assert occupation.kind == "occupation"
    assert occupation.preferred_label.hu == "szakács"
    assert occupation.alt_labels.en == ["chef"]
    assert occupation.description.hu == "Ételt készít."
    assert (occupation.esco_code, occupation.isco_code) == ("5120.1", "5120")
    assert occupation.essential_skills == ["a"]
    assert occupation.optional_skills == ["b"]


def test_skill_has_the_design_fields() -> None:
    skill = make_skill(skill_type="knowledge", reuse_level="transversal")
    assert skill.kind == "skill"
    assert skill.skill_type == "knowledge"
    assert skill.reuse_level == "transversal"
    assert make_skill().skill_type is None


def test_hidden_labels_are_empty_by_default() -> None:
    skill = make_skill()
    assert skill.hidden_labels.hu == []
    assert skill.hidden_labels.en == []


def test_lang_fallback_defaults_to_empty_and_lists_field_names() -> None:
    assert make_skill().lang_fallback == []
    skill = make_skill(
        preferred_label={"hu": "cooking", "en": "cooking"}, lang_fallback=["preferred_label"]
    )
    assert skill.lang_fallback == ["preferred_label"]


def test_lang_fallback_rejects_an_unknown_field_name() -> None:
    with pytest.raises(ValidationError):
        make_skill(lang_fallback=["uri"])


def test_preferred_label_fallback_must_really_be_a_copy_of_the_english_label() -> None:
    with pytest.raises(ValidationError, match="lang_fallback"):
        make_skill(lang_fallback=["preferred_label"])


def test_a_record_needs_a_hungarian_preferred_label() -> None:
    with pytest.raises(ValidationError):
        make_skill(preferred_label={"hu": "", "en": "cooking"})


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        make_skill(colour="red")


# AC-2


def test_a_record_round_trips_through_its_json_line() -> None:
    for record in fixture.mini_records():
        assert parse_record(record_to_line(record)) == record


def test_the_json_line_is_canonical() -> None:
    line = record_to_line(make_skill())
    assert "\n" not in line
    assert " " not in line.replace("főzés", "")
    assert json.loads(line) == make_skill().model_dump(mode="json")
    keys = list(json.loads(line))
    assert keys == sorted(keys)


def test_non_ascii_characters_are_written_as_they_are() -> None:
    assert "főzés" in record_to_line(make_skill())


def test_unknown_kind_is_a_validation_error() -> None:
    line = record_to_line(make_skill()).replace('"kind":"skill"', '"kind":"qualification"')
    with pytest.raises(ValidationError):
        parse_record(line)


def test_missing_kind_is_a_validation_error() -> None:
    data = make_skill().model_dump(mode="json")
    del data["kind"]
    with pytest.raises(ValidationError):
        parse_record(json.dumps(data))


@pytest.mark.parametrize("uri", [None, ""])
def test_missing_uri_is_a_validation_error(uri: str | None) -> None:
    data = make_skill().model_dump(mode="json")
    if uri is None:
        del data["uri"]
    else:
        data["uri"] = uri
    with pytest.raises(ValidationError):
        parse_record(json.dumps(data))


# The fixture: ten later cards rely on these properties.


def test_fixture_counts_and_size() -> None:
    records = fixture.mini_records()
    assert sum(isinstance(r, Occupation) for r in records) == fixture.OCCUPATION_COUNT == 5
    assert sum(isinstance(r, Skill) for r in records) == fixture.SKILL_COUNT >= 24
    assert fixture.FIXTURE_PATH.stat().st_size < 20_000


def test_fixture_is_in_canonical_snapshot_form(tmp_path: Path) -> None:
    """The file equals what `write_snapshot` would write: sorted, canonical lines, LF."""
    target = tmp_path / "s.jsonl.gz"
    write_snapshot(fixture.mini_records(), target, release=fixture.MINI_RELEASE)
    expected = gzip.decompress(target.read_bytes())
    assert fixture.FIXTURE_PATH.read_bytes().replace(b"\r\n", b"\n") == expected


def test_fixture_uris_are_invented() -> None:
    for uri, record in by_uri().items():
        assert uri.startswith(f"http://data.europa.eu/esco/{record.kind}/fixture-")


def test_fixture_has_an_occupation_with_six_to_ten_essential_and_three_to_five_optional() -> None:
    occupations = [r for r in fixture.mini_records() if isinstance(r, Occupation)]
    assert any(
        6 <= len(o.essential_skills) <= 10 and 3 <= len(o.optional_skills) <= 5 for o in occupations
    )
    cook = by_uri()[fixture.COOK]
    assert isinstance(cook, Occupation)
    assert len(cook.essential_skills) == 6
    assert len(cook.optional_skills) == 3
    assert tuple(cook.essential_skills) == fixture.COOK_ESSENTIAL
    assert tuple(cook.optional_skills) == fixture.COOK_OPTIONAL


def test_fixture_relations_point_to_existing_skills_and_never_overlap() -> None:
    records = by_uri()
    for record in records.values():
        if isinstance(record, Occupation):
            linked = record.essential_skills + record.optional_skills
            assert len(set(linked)) == len(linked)
            assert all(isinstance(records.get(uri), Skill) for uri in linked)


def test_fixture_every_skill_belongs_to_an_occupation() -> None:
    linked = {
        uri
        for r in fixture.mini_records()
        if isinstance(r, Occupation)
        for uri in r.essential_skills + r.optional_skills
    }
    skills = {r.uri for r in fixture.mini_records() if isinstance(r, Skill)}
    assert skills == linked


def test_fixture_has_a_skill_without_hungarian_texts() -> None:
    skill = by_uri()[fixture.SKILL_FALLBACK]
    assert isinstance(skill, Skill)
    assert skill.lang_fallback == ["preferred_label", "alt_labels", "description"]
    assert skill.preferred_label.hu == skill.preferred_label.en == fixture.SKILL_FALLBACK_LABEL
    assert skill.alt_labels.hu == skill.alt_labels.en
    assert skill.description.hu == skill.description.en
    others = [r for r in fixture.mini_records() if r.uri != fixture.SKILL_FALLBACK]
    assert all(r.lang_fallback == [] for r in others)


def test_fixture_has_a_label_shared_by_two_skills() -> None:
    first = by_uri()[fixture.SKILL_SERVE_CUSTOMERS]
    second = by_uri()[fixture.SKILL_INFORM_CUSTOMERS]
    assert fixture.SKILL_SHARED_LABEL in first.alt_labels.hu
    assert fixture.SKILL_SHARED_LABEL in second.alt_labels.hu
    assert first.preferred_label.hu != second.preferred_label.hu


def test_fixture_occupation_alt_label_is_another_occupations_preferred_label() -> None:
    shop = by_uri()[fixture.SHOP_ASSISTANT]
    cashier = by_uri()[fixture.CASHIER]
    assert fixture.OCCUPATION_SHARED_LABEL in shop.alt_labels.hu
    assert cashier.preferred_label.hu == fixture.OCCUPATION_SHARED_LABEL


def test_fixture_has_an_untyped_skill() -> None:
    skill = by_uri()[fixture.SKILL_UNTYPED]
    assert isinstance(skill, Skill)
    assert skill.skill_type is None
    assert skill.reuse_level is None


def test_fixture_hungarian_texts_are_normalised_and_keep_their_accents() -> None:
    texts: list[str] = []
    for record in fixture.mini_records():
        texts += [record.preferred_label.hu, record.description.hu or ""]
        texts += record.alt_labels.hu
    assert all(unicodedata.normalize("NFC", text) == text for text in texts)
    joined = " ".join(texts)
    for word in ("pincér", "szoftverfejlesztő", "számlák", "tányérra", "ételek", "pénztáros"):
        assert word in joined
