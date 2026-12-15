"""T-39 AC-1 and AC-10: the question set is complete (16 questions) and its README says so.

The real `eval/questions.hu.yaml` is read from its path; no text of the eval set is copied here
(the leakage rule, T-38 AC-9).
"""

import re
from collections import Counter
from pathlib import Path

from esco_hr_agent.evaluation.questions import load_questions

ROOT = Path(__file__).resolve().parents[2]
COUNTS = {"A": 4, "B": 2, "C": 3, "D": 2, "E": 2, "F": 3}


def test_ac1_the_set_has_16_questions_in_the_six_categories() -> None:
    questions = load_questions()

    assert dict(Counter(question.category for question in questions)) == COUNTS
    assert len(questions) == 16 == sum(COUNTS.values())


def test_ac1_the_ids_run_without_gaps_in_each_category() -> None:
    ids = {question.id for question in load_questions()}

    expected = {
        f"{category}{number}"
        for category, count in COUNTS.items()
        for number in range(1, count + 1)
    }
    assert ids == expected


def test_ac1_every_category_asks_for_its_own_intent() -> None:
    intents = {(question.category, question.intent) for question in load_questions()}

    assert ("C", "cv_skills") in intents
    assert ("D", "cv_match") in intents
    assert ("A", "job_profile") in intents


def test_ac1_the_cvs_per_question_are_one_for_c_and_three_for_d() -> None:
    for question in load_questions():
        if question.category == "C":
            assert len(question.cv_ids) == 1, question.id
        if question.category == "D":
            assert len(set(question.cv_ids)) == 3, question.id


def test_ac10_the_readme_lists_every_category_with_its_count() -> None:
    readme = (ROOT / "eval" / "README.md").read_text(encoding="utf-8")

    assert "16 kérdés" in readme
    for category, count in COUNTS.items():
        row = re.search(rf"^\| {category} \([^|]+\) \| {count} \|", readme, re.MULTILINE)
        assert row, category


def test_ac10_the_readme_names_the_gold_skills_file_and_the_single_author_caveat() -> None:
    readme = (ROOT / "eval" / "README.md").read_text(encoding="utf-8")

    assert "gold_skills.yaml" in readme
    assert "needs_confirmation" in readme
    assert "egy szerző" in readme
    assert "ADR-013" in readme
