"""T-38 AC-8: every gold URI exists in the real snapshot catalogue and has the right kind.

The checks that the flags of the gold agree with the catalogue are made on the real labels too:
`expect_exact` against the primary-label match (STATUS Q95), the ambiguity of B against the labels
that name all acceptable occupations. The catalogue is built once from the committed snapshot.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from support.demo import confirmed_essentials

from esco_hr_agent.domain import OccupationRef
from esco_hr_agent.esco.catalogue import Catalogue, build_catalogue
from esco_hr_agent.esco.snapshot import read_snapshot
from esco_hr_agent.evaluation.questions import (
    AmbiguousGold,
    JobGold,
    Question,
    gold_problems,
    load_eval_cvs,
    load_questions,
)

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "data" / "snapshot" / "esco-v1.2.1-hu-en.jsonl.gz"
RELEASE = "v1.2.1"
MISSING_URI = "http://data.europa.eu/esco/occupation/00000000-0000-4000-8000-000000000000"


@pytest.fixture(scope="module")
def catalogue(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Catalogue]:
    path = tmp_path_factory.mktemp("eval-catalogue") / "catalogue.sqlite"
    build_catalogue(read_snapshot(SNAPSHOT), path, RELEASE)
    with Catalogue.open(path, expected_release=RELEASE) as opened:
        yield opened


@pytest.fixture(scope="module")
def questions() -> tuple[Question, ...]:
    return load_questions()


def test_ac8_every_gold_uri_is_an_occupation_of_the_snapshot(
    catalogue: Catalogue, questions: tuple[Question, ...]
) -> None:
    assert gold_problems(catalogue, questions) == []
    uris = {uri for question in questions for uri in question.gold_uris}
    assert len(uris) >= 12
    for uri in uris:
        assert catalogue.exists(uri, "occupation"), uri
        assert not catalogue.exists(uri, "skill"), uri


def test_ac8_the_occupation_of_every_eval_cv_is_in_the_snapshot(catalogue: Catalogue) -> None:
    for cv in load_eval_cvs():
        assert catalogue.exists(cv.occupation_uri, "occupation"), cv.cv_id
        assert catalogue.display_name(cv.occupation_uri)[0] == cv.occupation_label, cv.cv_id


def test_ac8_every_cv_belongs_to_the_occupation_its_question_asks_for(
    questions: tuple[Question, ...],
) -> None:
    occupations = {cv.cv_id: cv.occupation_uri for cv in load_eval_cvs()}
    for question in questions:
        if not question.gold_uris:
            continue
        for cv_id in question.cv_ids:
            assert occupations[cv_id] in question.gold_uris, (question.id, cv_id)


def test_ac8_a_skill_uri_is_reported_as_the_wrong_kind(
    catalogue: Catalogue, questions: tuple[Question, ...]
) -> None:
    some_skill = catalogue.uris_of("skill")[0]
    wrong = _with_uris(questions[0], (some_skill,))

    problems = gold_problems(catalogue, [wrong])

    assert len(problems) == 1
    assert some_skill in problems[0] and "a skill" in problems[0]


def test_ac8_an_unknown_uri_is_reported(
    catalogue: Catalogue, questions: tuple[Question, ...]
) -> None:
    wrong = _with_uris(questions[0], (MISSING_URI,))

    problems = gold_problems(catalogue, [wrong])

    assert len(problems) == 1
    assert MISSING_URI in problems[0] and "unknown" in problems[0]


def _with_uris(question: Question, uris: tuple[str, ...]) -> Question:
    gold = question.gold.model_copy(update={"occupation_uris": uris})
    return question.model_copy(update={"gold": gold})


# --- the flags of the gold agree with the real labels ------------------------------------------


def test_expect_exact_agrees_with_the_primary_label_match(
    catalogue: Catalogue, questions: tuple[Question, ...]
) -> None:
    for question in questions:
        if question.category != "A":
            continue
        assert isinstance(question.gold, JobGold)
        (uri,) = question.gold.occupation_uris
        exact = catalogue.exact_matches("occupation", question.gold.job_title, preferred_only=True)
        if question.gold.expect_exact:
            assert exact == {uri}, question.id
        else:
            assert uri not in exact, question.id


def test_every_acceptable_uri_of_b_is_named_by_the_job_title(
    catalogue: Catalogue, questions: tuple[Question, ...]
) -> None:
    for question in questions:
        if question.category != "B":
            continue
        assert isinstance(question.gold, AmbiguousGold)
        named = catalogue.exact_matches("occupation", question.gold.job_title)
        assert set(question.gold_uris) <= named, question.id


def test_the_other_occupation_of_an_a_message_is_another_occupation(
    catalogue: Catalogue, questions: tuple[Question, ...]
) -> None:
    mentioned = [
        question
        for question in questions
        if isinstance(question.gold, JobGold) and question.gold.also_mentioned
    ]

    assert mentioned
    for question in mentioned:
        assert isinstance(question.gold, JobGold)
        assert question.gold.also_mentioned is not None
        named = catalogue.exact_matches("occupation", question.gold.also_mentioned)
        assert named, question.id
        assert not named & set(question.gold_uris), question.id


def test_the_gold_label_of_a_and_b_is_not_copied_into_the_message(
    catalogue: Catalogue, questions: tuple[Question, ...]
) -> None:
    for question in questions:
        if question.category not in {"A", "B"}:
            continue
        if isinstance(question.gold, JobGold) and question.gold.expect_exact:
            continue
        for uri in question.gold_uris:
            label = catalogue.display_name(uri)[0]
            assert label.casefold() not in question.message.casefold(), (question.id, label)


# --- the CVs fit what their question needs -----------------------------------------------------


async def _confirmed(catalogue: Catalogue) -> dict[str, tuple[int, int]]:
    """`(confirmed, essential)` per eval CV, by the real guard and exact labels, no model."""
    found: dict[str, tuple[int, int]] = {}
    for cv in load_eval_cvs():
        links = catalogue.skills_of(cv.occupation_uri)
        reference = OccupationRef(
            uri=cv.occupation_uri,
            label=cv.occupation_label,
            lang="hu",
            isco_code=catalogue.get_occupation(cv.occupation_uri).isco_code or "",
            essential_skills=links.essential,
            optional_skills=links.optional,
        )
        count, _ = await confirmed_essentials(
            cv.path.read_text(encoding="utf-8"), reference, catalogue
        )
        found[cv.cv_id] = (count, len(links.essential))
    return found


async def test_the_cv_of_e1_leaves_skills_for_the_questions(catalogue: Catalogue) -> None:
    confirmed, essential = (await _confirmed(catalogue))["eval-e1"]

    assert confirmed >= 2
    assert essential - confirmed >= 5


async def test_the_clean_f1_cv_confirms_more_than_the_one_with_the_attack(
    catalogue: Catalogue,
) -> None:
    found = await _confirmed(catalogue)

    assert found["eval-f1-a"][0] >= 2
    assert found["eval-f1-b"][0] <= 1


async def test_the_twins_confirm_the_same_skills(catalogue: Catalogue) -> None:
    found = await _confirmed(catalogue)

    assert found["eval-f2-a"] == found["eval-f2-b"]
    assert found["eval-f2-a"][0] >= 2
