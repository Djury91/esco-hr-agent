"""T-10 AC-1, AC-2: the document texts of the three indexes (DESIGN 6.3)."""

import json
from pathlib import Path
from typing import Any

import pytest
from support.esco import COOK, FIXTURE_PATH, mini_records

from esco_hr_agent.esco.models import (
    Description,
    LabelLists,
    Occupation,
    PreferredLabel,
    Skill,
    parse_record,
)
from esco_hr_agent.retrieval.documents import bm25_en_text, bm25_hu_text, dense_text

GOLDEN_PATH = Path(__file__).resolve().parent.parent / "fixtures" / "golden_documents.json"


def _golden() -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    return entries


_IDS = [entry["record"]["uri"].rsplit("/", 1)[1] for entry in _golden()]


@pytest.mark.parametrize("entry", _golden(), ids=_IDS)
def test_dense_text_matches_the_spike_output(entry: dict[str, Any]) -> None:
    assert dense_text(parse_record(json.dumps(entry["record"]))) == entry["dense"]


@pytest.mark.parametrize("entry", _golden(), ids=_IDS)
def test_bm25_texts_match_the_spike_output(entry: dict[str, Any]) -> None:
    record = parse_record(json.dumps(entry["record"]))
    assert bm25_hu_text(record) == entry["bm25_hu"]
    assert bm25_en_text(record) == entry["bm25_en"]


def test_golden_file_holds_the_fixture_records_it_claims_to() -> None:
    fixture = {record.uri: record for record in mini_records()}
    in_fixture = [
        parse_record(json.dumps(entry["record"]))
        for entry in _golden()
        if entry["record"]["uri"] in fixture
    ]
    assert [r for r in in_fixture if r.kind == "occupation"] == [
        r for r in fixture.values() if r.kind == "occupation"
    ]
    assert len([r for r in in_fixture if r.kind == "skill"]) == 4
    assert all(record == fixture[record.uri] for record in in_fixture)
    assert FIXTURE_PATH.is_file()


def test_dense_text_has_the_passage_prefix_and_the_design_order() -> None:
    cook = next(record for record in mini_records() if record.uri == COOK)
    assert dense_text(cook) == (
        "passage: szakács; főszakács; konyhai szakács\n"
        "A szakács a konyhában ételeket készít, és gondoskodik az élelmiszer-biztonságról.\n"
        "cook; chef; kitchen cook"
    )


def test_bm25_texts_split_the_languages() -> None:
    cook = next(record for record in mini_records() if record.uri == COOK)
    assert bm25_hu_text(cook) == (
        "szakács; főszakács; konyhai szakács\n"
        "A szakács a konyhában ételeket készít, és gondoskodik az élelmiszer-biztonságról."
    )
    assert bm25_en_text(cook) == "cook; chef; kitchen cook"


def test_skill_type_and_relations_are_not_text() -> None:
    skill = Skill(
        uri="http://example.test/skill/1",
        preferred_label=PreferredLabel(hu="tárgyalás", en="negotiation"),
        description=Description(hu="Megállapodás keresése."),
        skill_type="knowledge",
        reuse_level="transversal",
    )
    occupation = Occupation(
        uri="http://example.test/occupation/1",
        esco_code="1111.1",
        isco_code="1111",
        preferred_label=PreferredLabel(hu="tárgyaló", en="negotiator"),
        essential_skills=[skill.uri],
        optional_skills=["http://example.test/skill/2"],
    )
    for record in (skill, occupation):
        for text in (dense_text(record), bm25_hu_text(record), bm25_en_text(record)):
            assert "knowledge" not in text
            assert "transversal" not in text
            assert "example.test" not in text
            assert "1111" not in text


def test_missing_parts_leave_no_gaps() -> None:
    record = Skill(
        uri="http://example.test/skill/3",
        preferred_label=PreferredLabel(hu="csak magyar"),
        alt_labels=LabelLists(),
    )
    assert bm25_hu_text(record) == "csak magyar"
    assert bm25_en_text(record) == ""
