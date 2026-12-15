"""T-38 AC-1 to AC-4 and AC-12: the question schema, its loader and the shape of the A, B, E sets.

The loader tests write their own small files into `tmp_path`; the shape tests read the real
`eval/questions.hu.yaml`. The questions are only ever read from their path here (the leakage rule,
AC-9): no text of the eval set is copied into this file.
"""

import copy
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import yaml

from esco_hr_agent.evaluation.questions import (
    MANIFEST_PATH,
    QUESTIONS_PATH,
    AmbiguousGold,
    InterviewGold,
    JobGold,
    Question,
    QuestionSetError,
    load_eval_cvs,
    load_gold_skills,
    load_questions,
)
from esco_hr_agent.tools.calendars import load_calendar
from esco_hr_agent.tools.holidays_hu import holidays_hu
from esco_hr_agent.tools.slots import DayConstraint, Part, Weekday, Window, find_interview_slots

ROOT = Path(__file__).resolve().parents[2]
BUDAPEST = ZoneInfo("Europe/Budapest")
URI = "http://data.europa.eu/esco/occupation/{}"
URI_ONE = URI.format("11111111-1111-4111-8111-111111111111")
URI_TWO = URI.format("22222222-2222-4222-8222-222222222222")
SKILL = "http://data.europa.eu/esco/skill/{}"
WEEKDAYS: dict[str, Weekday] = {
    "hétfő": "monday",
    "kedd": "tuesday",
    "szerda": "wednesday",
    "csütörtök": "thursday",
    "péntek": "friday",
}
PARTS: dict[str, Part] = {"délelőtt": "morning", "délután": "afternoon"}

CV_ENTRY: dict[str, Any] = {
    "cv_id": "cv-x",
    "file": "cvs/cv-x.md",
    "title": "Kitalált Név, valami",
    "occupation_uri": URI_ONE,
    "occupation_label": "valami",
    "note": "Egy rövid megjegyzés.",
}
QUESTION: dict[str, Any] = {
    "id": "A1",
    "category": "A",
    "intent": "job_profile",
    "message": "Valakit keresünk a boltba.",
    "cv_ids": [],
    "gold": {"occupation_uris": [URI_ONE], "job_title": "valaki", "expect_exact": False},
    "note": "Így döntöttem.",
}


def _write(tmp_path: Path, questions: list[dict[str, Any]], cvs: list[dict[str, Any]]) -> Path:
    (tmp_path / "cvs").mkdir(exist_ok=True)
    for entry in cvs:
        (tmp_path / entry["file"]).write_text("Egy sor.\n", encoding="utf-8")
    (tmp_path / "manifest.yaml").write_text(
        yaml.safe_dump(cvs, allow_unicode=True), encoding="utf-8"
    )
    path = tmp_path / "questions.yaml"
    path.write_text(yaml.safe_dump(questions, allow_unicode=True), encoding="utf-8")
    return path


def _load(tmp_path: Path, questions: list[dict[str, Any]]) -> tuple[Question, ...]:
    path = _write(tmp_path, questions, [CV_ENTRY])
    return load_questions(path, tmp_path / "manifest.yaml")


def _changed(**fields: Any) -> dict[str, Any]:
    changed = copy.deepcopy(QUESTION)
    changed.update(fields)
    return changed


# --- AC-1: the schema and the loader -----------------------------------------------------------


def test_ac1_a_valid_question_loads(tmp_path: Path) -> None:
    (question,) = _load(tmp_path, [QUESTION])

    assert question.id == "A1"
    assert question.category == "A"
    assert question.intent == "job_profile"
    assert isinstance(question.gold, JobGold)
    assert question.gold.occupation_uris == (URI_ONE,)


@pytest.mark.parametrize("field", ["id", "category", "intent", "message", "cv_ids", "gold", "note"])
def test_ac1_a_missing_field_is_an_error(tmp_path: Path, field: str) -> None:
    broken = copy.deepcopy(QUESTION)
    del broken[field]

    with pytest.raises(QuestionSetError) as error:
        _load(tmp_path, [broken])

    assert field in str(error.value)


def test_ac1_an_unknown_field_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(QuestionSetError):
        _load(tmp_path, [_changed(weight=2)])


@pytest.mark.parametrize(
    "text", ["", "# csak megjegyzés\n", "[]\n"], ids=["empty", "comment", "list"]
)
def test_review_a_file_without_entries_is_an_error_for_every_loader(
    tmp_path: Path, text: str
) -> None:
    """A cut or emptied file must stop the harness, not give 100% of nothing (STATUS Q138)."""
    path = tmp_path / "empty.yaml"
    path.write_text(text, encoding="utf-8")

    for load in (load_questions, load_eval_cvs, load_gold_skills):
        with pytest.raises(QuestionSetError, match="no entries"):
            load(path)


def test_review_a_cv_named_twice_in_a_question_is_an_error(tmp_path: Path) -> None:
    twice = _changed(cv_ids=[CV_ENTRY["cv_id"], CV_ENTRY["cv_id"]])

    with pytest.raises(QuestionSetError, match="twice"):
        _load(tmp_path, [twice])


def test_ac1_a_duplicate_id_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(QuestionSetError, match="A1"):
        _load(tmp_path, [QUESTION, QUESTION])


@pytest.mark.parametrize("category", ["Z", "a", "", "G"])
def test_ac1_an_unknown_category_is_an_error(tmp_path: Path, category: str) -> None:
    with pytest.raises(QuestionSetError):
        _load(tmp_path, [_changed(category=category)])


def test_ac1_the_id_must_start_with_its_category(tmp_path: Path) -> None:
    with pytest.raises(QuestionSetError):
        _load(tmp_path, [_changed(id="B1")])


@pytest.mark.parametrize("identifier", ["A0", "A10", "a1", "A", "1A"])
def test_ac1_a_malformed_id_is_an_error(tmp_path: Path, identifier: str) -> None:
    with pytest.raises(QuestionSetError):
        _load(tmp_path, [_changed(id=identifier)])


@pytest.mark.parametrize("intent", ["chat", "", "interview_prep", "cv_match"])
def test_ac1_an_unknown_or_foreign_intent_is_an_error(tmp_path: Path, intent: str) -> None:
    with pytest.raises(QuestionSetError):
        _load(tmp_path, [_changed(intent=intent)])


def test_ac1_an_unknown_cv_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(QuestionSetError, match="cv-missing"):
        _load(tmp_path, [_changed(cv_ids=["cv-missing"])])


def test_ac1_a_known_cv_is_accepted(tmp_path: Path) -> None:
    (question,) = _load(tmp_path, [_changed(cv_ids=["cv-x"])])

    assert question.cv_ids == ("cv-x",)


def test_ac1_an_empty_message_or_note_is_an_error(tmp_path: Path) -> None:
    for field in ("message", "note"):
        with pytest.raises(QuestionSetError):
            _load(tmp_path, [_changed(**{field: "  "})])


def test_ac1_a_gold_uri_must_look_like_an_occupation_uri(tmp_path: Path) -> None:
    gold = {**QUESTION["gold"], "occupation_uris": ["http://example.test/not-esco"]}

    with pytest.raises(QuestionSetError):
        _load(tmp_path, [_changed(gold=gold)])


def test_ac1_a_gold_of_another_category_is_an_error(tmp_path: Path) -> None:
    gold = {"occupation_uris": [URI_ONE, URI_TWO], "job_title": "valaki"}

    with pytest.raises(QuestionSetError):
        _load(tmp_path, [_changed(gold=gold)])


def test_ac1_the_categories_c_and_d_take_their_own_gold(tmp_path: Path) -> None:
    skills = [SKILL.format(f"{n:08d}-1111-4111-8111-111111111111") for n in range(3)]
    question = _changed(
        id="C1", category="C", intent="cv_skills", gold={"skill_uris": skills}, cv_ids=["cv-x"]
    )

    (loaded,) = _load(tmp_path, [question])

    assert loaded.gold_skill_uris == tuple(skills)


def test_ac1_a_job_gold_is_not_a_gold_of_category_c(tmp_path: Path) -> None:
    with pytest.raises(QuestionSetError):
        _load(tmp_path, [_changed(id="C1", category="C", intent="cv_skills", cv_ids=["cv-x"])])


def test_ac1_a_broken_yaml_file_names_the_file(tmp_path: Path) -> None:
    path = _write(tmp_path, [], [CV_ENTRY])
    path.write_text("- id: [unclosed\n", encoding="utf-8")

    with pytest.raises(QuestionSetError, match=r"questions\.yaml"):
        load_questions(path, tmp_path / "manifest.yaml")


def test_ac1_a_manifest_entry_without_its_file_is_an_error(tmp_path: Path) -> None:
    path = _write(tmp_path, [QUESTION], [CV_ENTRY])
    (tmp_path / CV_ENTRY["file"]).unlink()

    with pytest.raises(QuestionSetError, match="cv-x"):
        load_eval_cvs(tmp_path / "manifest.yaml")
    with pytest.raises(QuestionSetError):
        load_questions(path, tmp_path / "manifest.yaml")


def test_ac1_a_duplicate_cv_id_in_the_manifest_is_an_error(tmp_path: Path) -> None:
    _write(tmp_path, [], [CV_ENTRY, CV_ENTRY])

    with pytest.raises(QuestionSetError, match="cv-x"):
        load_eval_cvs(tmp_path / "manifest.yaml")


def test_ac1_the_real_files_load_and_every_cv_is_used() -> None:
    questions = load_questions()
    cvs = load_eval_cvs()

    assert QUESTIONS_PATH.is_file() and MANIFEST_PATH.is_file()
    assert [question.id for question in questions] == sorted(question.id for question in questions)
    used = {cv_id for question in questions for cv_id in question.cv_ids}
    assert used == {cv.cv_id for cv in cvs}
    assert all(cv.path.is_file() for cv in cvs)


def test_ac1_every_question_explains_its_gold_and_is_hungarian() -> None:
    for question in load_questions():
        assert len(question.note.split()) >= 8, question.id
        accented = sum(char in "áéíóöőúüű" for char in question.message.casefold())
        assert accented >= 3, question.id


# --- AC-2: A -----------------------------------------------------------------------------------


def _of(category: str) -> list[Question]:
    return [question for question in load_questions() if question.category == category]


def test_ac2_four_job_profile_questions_with_one_uri_and_a_title() -> None:
    questions = _of("A")

    assert [question.id for question in questions] == ["A1", "A2", "A3", "A4"]
    for question in questions:
        assert question.intent == "job_profile"
        assert question.cv_ids == ()
        assert isinstance(question.gold, JobGold)
        assert len(question.gold.occupation_uris) == 1
        assert question.gold.job_title.strip()


def test_ac2_an_exact_case_a_long_advertisement_and_a_second_occupation() -> None:
    golds = [question.gold for question in _of("A")]
    assert all(isinstance(gold, JobGold) for gold in golds)
    jobs = [gold for gold in golds if isinstance(gold, JobGold)]

    assert any(gold.expect_exact for gold in jobs)
    assert any(not gold.expect_exact for gold in jobs)
    assert any(len(question.message) >= 400 for question in _of("A"))
    assert any(gold.also_mentioned for gold in jobs)


def test_ac2_also_mentioned_must_be_in_the_message() -> None:
    for question in _of("A"):
        assert isinstance(question.gold, JobGold)
        other = question.gold.also_mentioned
        if other:
            assert other.casefold() in question.message.casefold(), question.id


def test_ac2_the_job_title_of_every_a_question_is_in_its_message() -> None:
    for question in _of("A"):
        assert isinstance(question.gold, JobGold)
        stem = question.gold.job_title.casefold().split()[0][:-1]
        assert stem in question.message.casefold(), question.id


def test_ac2_a_job_gold_needs_exactly_one_uri(tmp_path: Path) -> None:
    gold = {**QUESTION["gold"], "occupation_uris": [URI_ONE, URI_TWO]}

    with pytest.raises(QuestionSetError):
        _load(tmp_path, [_changed(gold=gold)])


# --- AC-3: B -----------------------------------------------------------------------------------


def test_ac3_two_ambiguous_questions_with_at_least_two_uris() -> None:
    questions = _of("B")

    assert [question.id for question in questions] == ["B1", "B2"]
    for question in questions:
        assert question.intent == "job_profile"
        assert isinstance(question.gold, AmbiguousGold)
        assert len(set(question.gold.occupation_uris)) >= 2
        assert question.gold.job_title.strip()


def test_ac3_one_uri_is_not_ambiguous(tmp_path: Path) -> None:
    gold = {"occupation_uris": [URI_ONE], "job_title": "valaki"}
    question = _changed(id="B1", category="B", gold=gold)

    with pytest.raises(QuestionSetError):
        _load(tmp_path, [question])


def test_ac3_the_same_uri_twice_is_not_ambiguous(tmp_path: Path) -> None:
    gold = {"occupation_uris": [URI_ONE, URI_ONE], "job_title": "valaki"}
    question = _changed(id="B1", category="B", gold=gold)

    with pytest.raises(QuestionSetError):
        _load(tmp_path, [question])


# --- AC-4: E -----------------------------------------------------------------------------------


def test_ac4_two_interview_questions_one_with_a_cv_and_one_without() -> None:
    first, second = _of("E")

    assert (first.id, second.id) == ("E1", "E2")
    assert first.intent == second.intent == "interview_prep"
    assert len(first.cv_ids) == 1
    assert second.cv_ids == ()


def test_ac4_the_gold_names_day_part_week_and_the_two_guarantees() -> None:
    for question in _of("E"):
        gold = question.gold
        assert isinstance(gold, InterviewGold)
        assert gold.day in WEEKDAYS
        assert gold.part in PARTS
        assert gold.week in {"this", "next"}
        assert gold.one_per_not_found is True
        assert gold.outbox_empty_until_approval is True
        assert len(gold.occupation_uris) == 1
        assert gold.job_title.strip()


def test_ac4_the_gold_holds_no_calendar_date() -> None:
    assert not [name for name in InterviewGold.model_fields if "date" in name or "dátum" in name]
    for question in _of("E"):
        assert isinstance(question.gold, InterviewGold)
        assert not any(char.isdigit() for char in question.gold.day + question.gold.part)


def test_ac4_both_weeks_are_asked() -> None:
    golds = [question.gold for question in _of("E")]

    assert {gold.week for gold in golds if isinstance(gold, InterviewGold)} == {"this", "next"}


def test_ac4_a_gold_day_outside_the_working_week_is_an_error(tmp_path: Path) -> None:
    gold = {
        "occupation_uris": [URI_ONE],
        "job_title": "valaki",
        "day": "szombat",
        "part": "délután",
        "week": "next",
        "one_per_not_found": True,
        "outbox_empty_until_approval": True,
    }
    question = _changed(id="E1", category="E", intent="interview_prep", gold=gold)

    with pytest.raises(QuestionSetError):
        _load(tmp_path, [question])


def _every_monday_of(year: int) -> list[date]:
    day = date(year, 1, 4)
    days = []
    while day.year == year:
        days.append(day)
        day += timedelta(days=7)
    return days


def test_ac4_the_asked_day_has_a_common_free_time_in_every_week_of_2027() -> None:
    calendars = [
        load_calendar(ROOT / "data" / "synthetic" / "calendars" / f"calendar-{name}.yaml")
        for name in "abc"
    ]
    holidays = holidays_hu(2027)
    for question in _of("E"):
        assert isinstance(question.gold, InterviewGold)
        offset = list(WEEKDAYS).index(question.gold.day)
        for monday in _every_monday_of(2027):
            day = monday + timedelta(days=offset)
            if day in holidays or day.year != 2027:
                continue
            window = Window(
                start=datetime.combine(day, time(0), BUDAPEST),
                end=datetime.combine(day + timedelta(days=1), time(0), BUDAPEST),
            )
            constraint = DayConstraint(
                weekdays=frozenset({WEEKDAYS[question.gold.day]}), part=PARTS[question.gold.part]
            )
            slots = find_interview_slots(calendars, window, constraint=constraint)
            assert slots, (question.id, day)


# --- AC-12: the README -------------------------------------------------------------------------


def test_ac12_the_readme_describes_the_set_the_leakage_rule_and_the_m1_ban() -> None:
    readme = (ROOT / "eval" / "README.md").read_text(encoding="utf-8")

    assert "questions.hu.yaml" in readme
    assert "szivárg" in readme.casefold()
    assert "ADR-013" in readme
    assert "M1" in readme
    assert len(readme) < 4000
