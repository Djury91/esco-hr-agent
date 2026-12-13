"""Normalising one raw ESCO document into a T-02 record (T-09, AC-1..AC-4)."""

import copy
import json
import random
from typing import Any

import pytest

from esco_hr_agent.esco.models import Occupation, Skill, record_to_line
from esco_hr_agent.esco.normalise import IngestError, normalise_concept

OCCUPATION_URI = "http://data.europa.eu/esco/occupation/00000000-0000-0000-0000-000000000101"
SKILL_URIS = [
    f"http://data.europa.eu/esco/skill/00000000-0000-0000-0000-00000000020{n}" for n in range(1, 6)
]
OTHER_LANGUAGES = ("de", "fr", "no", "bg", "ar", "en-us")
TYPE_URI = "http://data.europa.eu/esco/skill-type/"
REUSE_URI = "http://data.europa.eu/esco/skill-reuse-level/"


def link(uri: str) -> dict[str, str]:
    return {"href": f"https://ec.europa.eu/esco/api/resource/concept?uri={uri}", "uri": uri}


def text(literal: str) -> dict[str, str]:
    return {"literal": literal, "mimetype": "plain/text"}


def raw_doc(kind: str = "skill", **changes: Any) -> dict[str, Any]:
    """A raw resource document: Hungarian and English texts plus other languages as noise."""
    is_skill = kind == "skill"
    doc: dict[str, Any] = {
        "className": "Skill" if is_skill else "Occupation",
        "uri": SKILL_URIS[0] if is_skill else OCCUPATION_URI,
        "status": "released",
        "preferredLabel": {"hu": "főzés", "en": "cooking"},
        "alternativeLabel": {"hu": ["konyhai munka"], "en": ["kitchen work", "cookery"]},
        "description": {"hu": text("Ételek készítése."), "en": text("Preparing food.")},
        "_links": {},
    }
    for language in OTHER_LANGUAGES:
        doc["preferredLabel"][language] = f"label-{language}"
        doc["alternativeLabel"][language] = [f"alt-{language}"]
        doc["description"][language] = text(f"description-{language}")
    if is_skill:
        doc["_links"]["hasSkillType"] = [link(TYPE_URI + "skill")]
        doc["_links"]["hasReuseLevel"] = [link(REUSE_URI + "sector-specific")]
    else:
        doc["code"] = "5120.1.2"
        doc["_links"]["hasEssentialSkill"] = [link(SKILL_URIS[0])]
        doc["_links"]["hasOptionalSkill"] = [link(SKILL_URIS[1])]
    doc.update(changes)
    return doc


def skill_of(**changes: Any) -> Skill:
    record = normalise_concept("skill", raw_doc("skill", **changes))
    assert isinstance(record, Skill)
    return record


def occupation_of(**changes: Any) -> Occupation:
    record = normalise_concept("occupation", raw_doc("occupation", **changes))
    assert isinstance(record, Occupation)
    return record


def without(mapping: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {k: v for k, v in mapping.items() if k not in keys}


# AC-1 ------------------------------------------------------------------------------------------


def test_only_hungarian_and_english_survive_from_28_languages() -> None:
    record = skill_of()

    line = record_to_line(record)
    assert not any(f"-{language}" in line for language in OTHER_LANGUAGES)
    assert record.preferred_label.hu == "főzés"
    assert record.preferred_label.en == "cooking"
    assert record.alt_labels.hu == ["konyhai munka"]
    assert record.alt_labels.en == ["cookery", "kitchen work"]
    assert record.description.hu == "Ételek készítése."
    assert record.description.en == "Preparing food."
    assert record.status == "released"


def test_the_english_variant_en_us_never_replaces_en() -> None:
    record = skill_of()

    assert record.preferred_label.en == "cooking"
    assert "label-en-us" not in record_to_line(record)


def test_a_missing_english_label_is_not_filled_from_en_us() -> None:
    labels = without(raw_doc()["preferredLabel"], "en")

    record = skill_of(preferredLabel=labels)

    assert record.preferred_label.en is None
    assert record.preferred_label.hu == "főzés"
    assert record.lang_fallback == []


def test_hidden_labels_are_always_empty() -> None:
    hidden = {"hu": ["rejtett"], "en": ["hidden"]}

    record = skill_of(hiddenLabel=hidden)

    assert record.hidden_labels.hu == []
    assert record.hidden_labels.en == []


def test_the_raw_document_is_not_changed() -> None:
    doc = raw_doc("occupation")
    before = copy.deepcopy(doc)

    normalise_concept("occupation", doc)

    assert doc == before


def test_a_document_of_the_other_kind_is_refused() -> None:
    with pytest.raises(IngestError, match="Occupation"):
        normalise_concept("skill", raw_doc("occupation"))


@pytest.mark.parametrize("uri", [None, "", "  ", 7])
def test_a_document_without_a_usable_uri_is_refused(uri: Any) -> None:
    with pytest.raises(IngestError, match="URI"):
        normalise_concept("skill", raw_doc(uri=uri))


@pytest.mark.parametrize("field", ["preferredLabel", "alternativeLabel", "description"])
def test_a_text_field_of_the_wrong_shape_is_refused(field: str) -> None:
    with pytest.raises(IngestError):
        normalise_concept("skill", raw_doc("skill", **{field: ["not", "a", "language", "map"]}))


def test_a_description_entry_of_the_wrong_shape_is_refused() -> None:
    description = {**raw_doc()["description"], "hu": "bare string"}

    with pytest.raises(IngestError, match="description"):
        normalise_concept("skill", raw_doc(description=description))


# AC-2: the Hungarian text is missing, the English one takes its place, and it is marked ------


def test_a_missing_hungarian_description_is_replaced_by_the_english_one_and_marked() -> None:
    description = without(raw_doc()["description"], "hu")

    record = skill_of(description=description)

    assert record.description.hu == "Preparing food."
    assert record.description.en == "Preparing food."
    assert record.lang_fallback == ["description"]


def test_a_whitespace_only_hungarian_description_counts_as_missing() -> None:
    description = {**raw_doc()["description"], "hu": text(" \t\n ")}

    record = skill_of(description=description)

    assert record.description.hu == "Preparing food."
    assert record.lang_fallback == ["description"]


def test_a_missing_hungarian_label_is_replaced_by_the_english_one_and_marked() -> None:
    labels = without(raw_doc()["preferredLabel"], "hu")

    record = skill_of(preferredLabel=labels)

    assert record.preferred_label.hu == "cooking"
    assert record.preferred_label.en == "cooking"
    assert "preferred_label" in record.lang_fallback


def test_a_whitespace_only_hungarian_label_counts_as_missing() -> None:
    labels = {**raw_doc()["preferredLabel"], "hu": "   "}

    record = skill_of(preferredLabel=labels)

    assert record.preferred_label.hu == "cooking"
    assert "preferred_label" in record.lang_fallback


def test_a_whitespace_only_english_label_is_missing_and_not_an_empty_string() -> None:
    labels = {**raw_doc()["preferredLabel"], "en": " "}

    record = skill_of(preferredLabel=labels)

    assert record.preferred_label.en is None


def test_an_untranslated_concept_takes_the_english_alternative_labels_too_and_marks_them() -> None:
    labels = without(raw_doc()["preferredLabel"], "hu")
    descriptions = without(raw_doc()["description"], "hu")
    alternatives = without(raw_doc()["alternativeLabel"], "hu")

    record = skill_of(
        preferredLabel=labels, description=descriptions, alternativeLabel=alternatives
    )

    assert record.alt_labels.hu == record.alt_labels.en == ["cookery", "kitchen work"]
    assert record.lang_fallback == ["preferred_label", "alt_labels", "description"]


def test_no_hungarian_alternative_labels_is_normal_and_is_not_a_fallback() -> None:
    alternatives = without(raw_doc()["alternativeLabel"], "hu")

    record = skill_of(alternativeLabel=alternatives)

    assert record.alt_labels.hu == []
    assert record.alt_labels.en == ["cookery", "kitchen work"]
    assert record.lang_fallback == []


def test_a_missing_label_in_both_languages_is_an_error() -> None:
    labels = {
        lang: v for lang, v in raw_doc()["preferredLabel"].items() if lang not in ("hu", "en")
    }

    with pytest.raises(IngestError, match=SKILL_URIS[0]):
        normalise_concept("skill", raw_doc(preferredLabel=labels))


def test_en_us_cannot_rescue_a_concept_without_hungarian_and_english_labels() -> None:
    labels = {"en-us": "cooking (US)", "de": "Kochen"}

    with pytest.raises(IngestError):
        normalise_concept("skill", raw_doc(preferredLabel=labels))


def test_a_missing_description_in_both_languages_stays_empty_without_a_mark() -> None:
    record = skill_of(description={"de": text("Kochen")})

    assert record.description.hu is None
    assert record.description.en is None
    assert record.lang_fallback == []


def test_a_present_hungarian_text_is_never_marked() -> None:
    assert skill_of().lang_fallback == []
    assert occupation_of().lang_fallback == []


def test_the_marks_are_listed_in_one_fixed_order() -> None:
    labels = without(raw_doc()["preferredLabel"], "hu")
    descriptions = without(raw_doc()["description"], "hu")
    alternatives = without(raw_doc()["alternativeLabel"], "hu")

    record = skill_of(
        description=descriptions, preferredLabel=labels, alternativeLabel=alternatives
    )

    assert record.lang_fallback == [
        "preferred_label",
        "alt_labels",
        "description",
    ]


# Alternative labels: blanks, duplicates, the preferred label --------------------------------


def test_alternative_labels_are_stripped_deduplicated_and_sorted() -> None:
    alternatives = {"hu": ["b", " a ", "a", "", "  ", "b"], "en": ["z", "Z", "z"]}

    record = skill_of(alternativeLabel=alternatives)

    assert record.alt_labels.hu == ["a", "b"]
    assert record.alt_labels.en == ["Z", "z"]


def test_an_alternative_label_equal_to_the_preferred_one_is_dropped() -> None:
    alternatives = {"hu": ["főzés", "konyhai munka"], "en": [" cooking ", "cookery"]}

    record = skill_of(alternativeLabel=alternatives)

    assert record.alt_labels.hu == ["konyhai munka"]
    assert record.alt_labels.en == ["cookery"]


def test_a_non_text_alternative_label_is_refused() -> None:
    with pytest.raises(IngestError):
        normalise_concept("skill", raw_doc(alternativeLabel={"hu": ["ok", 3], "en": []}))


def test_the_text_of_a_label_loses_only_its_edge_whitespace() -> None:
    labels = {"hu": "  vevők  kiszolgálása\n", "en": "serve customers"}

    assert skill_of(preferredLabel=labels).preferred_label.hu == "vevők  kiszolgálása"


# AC-3: essential wins --------------------------------------------------------------------------


def test_a_skill_listed_as_essential_and_optional_is_essential_only() -> None:
    links = {
        "hasEssentialSkill": [link(SKILL_URIS[0]), link(SKILL_URIS[2])],
        "hasOptionalSkill": [link(SKILL_URIS[1]), link(SKILL_URIS[2])],
    }

    record = occupation_of(_links=links)

    assert record.essential_skills == [SKILL_URIS[0], SKILL_URIS[2]]
    assert record.optional_skills == [SKILL_URIS[1]]


def test_a_skill_listed_twice_in_one_list_appears_once() -> None:
    links = {
        "hasEssentialSkill": [link(SKILL_URIS[0]), link(SKILL_URIS[0])],
        "hasOptionalSkill": [link(SKILL_URIS[1]), link(SKILL_URIS[1]), link(SKILL_URIS[1])],
    }

    record = occupation_of(_links=links)

    assert record.essential_skills == [SKILL_URIS[0]]
    assert record.optional_skills == [SKILL_URIS[1]]


def test_an_optional_only_duplicate_of_an_essential_skill_leaves_no_optional_entry() -> None:
    links = {"hasEssentialSkill": [link(SKILL_URIS[3])], "hasOptionalSkill": [link(SKILL_URIS[3])]}

    record = occupation_of(_links=links)

    assert record.essential_skills == [SKILL_URIS[3]]
    assert record.optional_skills == []


# AC-4: codes and links -------------------------------------------------------------------------


def test_the_esco_code_and_the_isco_code_are_carried() -> None:
    record = occupation_of(code="2512.1.3")

    assert record.esco_code == "2512.1.3"
    assert record.isco_code == "2512"
    assert record.uri == OCCUPATION_URI


def test_an_esco_code_without_a_four_digit_isco_prefix_gives_no_isco_code() -> None:
    record = occupation_of(code="X12")

    assert record.esco_code == "X12"
    assert record.isco_code is None


@pytest.mark.parametrize("code", [None, "", "  ", 5120])
def test_an_occupation_without_a_usable_code_is_refused(code: Any) -> None:
    with pytest.raises(IngestError, match="code"):
        normalise_concept("occupation", raw_doc("occupation", code=code))


def test_the_linked_skill_uris_are_sorted_whatever_the_raw_order() -> None:
    uris = [SKILL_URIS[4], SKILL_URIS[0], SKILL_URIS[3], SKILL_URIS[1]]
    shuffled = list(uris)
    random.Random(1).shuffle(shuffled)

    first = occupation_of(_links={"hasEssentialSkill": [link(u) for u in uris]})
    second = occupation_of(_links={"hasEssentialSkill": [link(u) for u in shuffled]})

    assert first.essential_skills == sorted(uris)
    assert record_to_line(first) == record_to_line(second)


def test_an_occupation_without_skill_links_has_empty_lists() -> None:
    record = occupation_of(_links={})

    assert record.essential_skills == []
    assert record.optional_skills == []


@pytest.mark.parametrize("entry", [{"href": "x"}, {"uri": 5}, "http://x", None])
def test_a_malformed_skill_link_is_refused(entry: Any) -> None:
    with pytest.raises(IngestError, match="hasEssentialSkill"):
        normalise_concept(
            "occupation", raw_doc("occupation", _links={"hasEssentialSkill": [entry]})
        )


def test_a_skill_link_list_that_is_not_a_list_is_refused() -> None:
    with pytest.raises(IngestError):
        normalise_concept(
            "occupation", raw_doc("occupation", _links={"hasOptionalSkill": link(SKILL_URIS[0])})
        )


def test_skill_type_and_reuse_level_come_from_the_links() -> None:
    record = skill_of(
        _links={
            "hasSkillType": [link(TYPE_URI + "knowledge")],
            "hasReuseLevel": [link(REUSE_URI + "cross-sector")],
        }
    )

    assert record.skill_type == "knowledge"
    assert record.reuse_level == "cross-sector"


def test_a_skill_without_type_links_has_neither() -> None:
    record = skill_of(_links={})

    assert record.skill_type is None
    assert record.reuse_level is None


def test_an_unknown_skill_type_is_refused() -> None:
    with pytest.raises(IngestError, match="skill-type"):
        normalise_concept("skill", raw_doc(_links={"hasSkillType": [link(TYPE_URI + "attitude")]}))


def test_two_skill_types_are_refused() -> None:
    links = {"hasSkillType": [link(TYPE_URI + "skill"), link(TYPE_URI + "knowledge")]}

    with pytest.raises(IngestError, match="hasSkillType"):
        normalise_concept("skill", raw_doc(_links=links))


def test_the_record_is_valid_json_with_the_t02_fields_only() -> None:
    line = record_to_line(occupation_of())

    assert set(json.loads(line)) == {
        "alt_labels",
        "description",
        "esco_code",
        "essential_skills",
        "hidden_labels",
        "isco_code",
        "kind",
        "lang_fallback",
        "optional_skills",
        "preferred_label",
        "status",
        "uri",
    }
