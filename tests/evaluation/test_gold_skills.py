"""T-39 AC-2 to AC-6, AC-8 and AC-9: the gold skills of the C and D questions and their evidence.

The gold of C is a set of skill URIs of one CV, the gold of D the essential skills each of three
CVs proves and their order. `gold_skills.yaml` names, for every gold skill, the line of the CV that
proves it and whether the exact label match catches the line. The real snapshot catalogue and the
real guard and extraction chain (on the demo mock, no model) check all of it. The eval texts are
only read from their paths here (the leakage rule): nothing of them is copied into this file.
"""

import re
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from support.demo import confirmed_essentials
from support.guard import guard_cv

from esco_hr_agent.domain import OccupationRef
from esco_hr_agent.esco.catalogue import Catalogue, build_catalogue
from esco_hr_agent.esco.snapshot import read_snapshot
from esco_hr_agent.evaluation.questions import (
    CvSkillsGold,
    GoldSkill,
    MatchGold,
    Question,
    gold_problems,
    gold_skill_problems,
    load_eval_cvs,
    load_gold_skills,
    load_questions,
)
from esco_hr_agent.extraction.extract import extract
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.llm.demo_mock import DemoMockBackend

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "data" / "snapshot" / "esco-v1.2.1-hu-en.jsonl.gz"
RELEASE = "v1.2.1"
SKILL = "http://data.europa.eu/esco/skill/{:08d}-1111-4111-8111-111111111111"
MIN_ESSENTIAL = 8
MIN_SKILL_LINES = 10


@pytest.fixture(scope="module")
def catalogue(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Catalogue]:
    path = tmp_path_factory.mktemp("gold-skills-catalogue") / "catalogue.sqlite"
    build_catalogue(read_snapshot(SNAPSHOT), path, RELEASE)
    with Catalogue.open(path, expected_release=RELEASE) as opened:
        yield opened


def _of(category: str) -> list[Question]:
    return [question for question in load_questions() if question.category == category]


def _gold(question: Question) -> MatchGold:
    assert isinstance(question.gold, MatchGold)
    return question.gold


def _text(cv_id: str) -> str:
    (cv,) = (cv for cv in load_eval_cvs() if cv.cv_id == cv_id)
    return cv.path.read_text(encoding="utf-8")


def _match_gold(**fields: Any) -> dict[str, Any]:
    gold: dict[str, Any] = {
        "occupation_uris": [
            "http://data.europa.eu/esco/occupation/" + "1" * 8 + "-1111-4111-8111-" + "1" * 12
        ],
        "job_title": "valaki",
        "covered_essential": {
            "cv-a": [SKILL.format(1), SKILL.format(2), SKILL.format(3)],
            "cv-b": [SKILL.format(1), SKILL.format(2)],
            "cv-c": [SKILL.format(1)],
        },
        "order": [["cv-a"], ["cv-b"], ["cv-c"]],
    }
    return {**gold, **fields}


def _d_question(gold: dict[str, Any], cv_ids: list[str] | None = None) -> dict[str, Any]:
    return {
        "id": "D1",
        "category": "D",
        "intent": "cv_match",
        "message": "Három jelölt jelentkezett, melyik a legjobb?",
        "cv_ids": cv_ids or ["cv-a", "cv-b", "cv-c"],
        "gold": gold,
        "note": "Így döntöttem, mert a CV-sorok ezt bizonyítják.",
    }


# --- AC-2: C -----------------------------------------------------------------------------------


def test_ac2_three_cv_skill_questions_with_one_cv_each() -> None:
    questions = _of("C")

    assert [question.id for question in questions] == ["C1", "C2", "C3"]
    assert all(question.intent == "cv_skills" for question in questions)
    assert all(len(question.cv_ids) == 1 for question in questions)
    assert len({question.cv_ids for question in questions}) == 3


def test_ac2_the_gold_of_each_c_question_has_three_to_ten_distinct_uris() -> None:
    for question in _of("C"):
        assert isinstance(question.gold, CvSkillsGold)
        uris = question.gold.skill_uris
        assert 3 <= len(uris) <= 10, question.id
        assert len(set(uris)) == len(uris), question.id


@pytest.mark.parametrize("count", [0, 1, 2, 11])
def test_ac2_a_gold_of_the_wrong_size_is_an_error(count: int) -> None:
    with pytest.raises(ValidationError):
        CvSkillsGold(skill_uris=tuple(SKILL.format(n) for n in range(count)))


def test_ac2_the_size_limits_themselves_are_accepted() -> None:
    assert len(CvSkillsGold(skill_uris=tuple(SKILL.format(n) for n in range(3))).skill_uris) == 3
    assert len(CvSkillsGold(skill_uris=tuple(SKILL.format(n) for n in range(10))).skill_uris) == 10


def test_ac2_a_repeated_uri_is_an_error() -> None:
    with pytest.raises(ValidationError, match="twice"):
        CvSkillsGold(skill_uris=(SKILL.format(1), SKILL.format(2), SKILL.format(1)))


def test_ac2_an_occupation_uri_is_not_a_skill_uri() -> None:
    occupation = "http://data.europa.eu/esco/occupation/" + "1" * 8 + "-1111-4111-8111-" + "1" * 12

    with pytest.raises(ValidationError):
        CvSkillsGold(skill_uris=(SKILL.format(1), SKILL.format(2), occupation))


# --- AC-3 and AC-4: D --------------------------------------------------------------------------


def test_ac3_two_match_questions_with_three_cvs_and_one_occupation() -> None:
    questions = _of("D")

    assert [question.id for question in questions] == ["D1", "D2"]
    for question in questions:
        gold = _gold(question)
        assert question.intent == "cv_match"
        assert len(set(question.cv_ids)) == 3
        assert len(gold.occupation_uris) == 1
        assert set(gold.covered_essential) == set(question.cv_ids)
        assert sorted(cv for group in gold.order for cv in group) == sorted(question.cv_ids)


def test_ac3_the_cvs_of_a_d_question_are_not_listed_in_the_order_of_the_gold() -> None:
    for question in _of("D"):
        listed = tuple(cv for group in _gold(question).order for cv in group)
        assert question.cv_ids != listed, question.id


def test_ac4_one_question_has_three_different_coverages_and_the_other_a_tie() -> None:
    shapes = []
    for question in _of("D"):
        sizes = [len(uris) for uris in _gold(question).covered_essential.values()]
        shapes.append(sorted(Counter(sizes).values()))

    assert sorted(shapes) == [[1, 1, 1], [1, 2]]


def test_ac4_the_order_follows_the_counts_and_marks_the_tie_as_a_group() -> None:
    for question in _of("D"):
        gold = _gold(question)
        counts = [len(gold.covered_essential[group[0]]) for group in gold.order]
        assert counts == sorted(set(counts), reverse=True), question.id
        for group in gold.order:
            assert len({len(gold.covered_essential[cv]) for cv in group}) == 1, question.id
    assert sorted(len(group) for question in _of("D") for group in _gold(question).order) == [
        1,
        1,
        1,
        1,
        2,
    ]


def test_ac3_a_right_gold_has_no_problem() -> None:
    gold = MatchGold.model_validate(_match_gold())

    assert gold.problems(("cv-a", "cv-b", "cv-c")) == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"order": [["cv-a"], ["cv-b"]]}, "every CV exactly once"),
        ({"order": [["cv-a"], ["cv-b"], ["cv-c"], ["cv-a"]]}, "every CV exactly once"),
        ({"order": [["cv-b"], ["cv-a"], ["cv-c"]]}, "strictly descending"),
        ({"order": [["cv-a", "cv-b"], ["cv-c"]]}, "same number"),
        ({"order": [["cv-a"], ["cv-b", "cv-c"]]}, "same number"),
        ({"order": [["cv-a"], [], ["cv-b"], ["cv-c"]]}, "same number"),
        (
            {
                "covered_essential": {
                    "cv-a": [SKILL.format(1)],
                    "cv-b": [SKILL.format(2)],
                    "cv-c": [SKILL.format(3)],
                }
            },
            "strictly descending",
        ),
        (
            {
                "covered_essential": {
                    "cv-a": [SKILL.format(1), SKILL.format(1)],
                    "cv-b": [SKILL.format(1)],
                    "cv-c": [],
                }
            },
            "twice",
        ),
        ({"covered_essential": {"cv-a": [], "cv-b": [], "cv-x": []}}, "exactly the CVs"),
        (
            {"covered_essential": {"cv-a": [SKILL.format(1), SKILL.format(2)], "cv-b": []}},
            "exactly the CVs",
        ),
    ],
)
def test_ac3_a_wrong_order_or_coverage_is_reported(change: dict[str, Any], message: str) -> None:
    gold = MatchGold.model_validate(_match_gold(**change))

    problems = gold.problems(("cv-a", "cv-b", "cv-c"))

    assert any(message in problem for problem in problems), problems


def test_ac3_a_question_with_a_wrong_order_does_not_load() -> None:
    wrong = _d_question(_match_gold(order=[["cv-c"], ["cv-b"], ["cv-a"]]))

    with pytest.raises(ValidationError, match="descending"):
        Question.model_validate(wrong)
    assert Question.model_validate(_d_question(_match_gold())).id == "D1"


def test_ac3_a_match_gold_names_exactly_one_occupation() -> None:
    uri = "http://data.europa.eu/esco/occupation/"
    two = [
        uri + "1" * 8 + "-1111-4111-8111-" + "1" * 12,
        uri + "2" * 8 + "-2222-4222-8222-" + "2" * 12,
    ]

    with pytest.raises(ValidationError, match="exactly one"):
        MatchGold.model_validate(_match_gold(occupation_uris=two))


def test_ac3_a_d_question_needs_exactly_three_cvs() -> None:
    with pytest.raises(ValidationError, match="3 CV"):
        Question.model_validate(_d_question(_match_gold(), ["cv-a", "cv-b"]))


def test_ac3_a_c_question_needs_exactly_one_cv() -> None:
    gold = {"skill_uris": [SKILL.format(n) for n in range(3)]}
    question = {
        "id": "C1",
        "category": "C",
        "intent": "cv_skills",
        "message": "Milyen készségei vannak?",
        "cv_ids": ["cv-a", "cv-b"],
        "gold": gold,
        "note": "Így döntöttem, mert a sorok ezt írják.",
    }

    with pytest.raises(ValidationError, match="1 CV"):
        Question.model_validate(question)


# --- AC-5: the gold exists in the real snapshot ------------------------------------------------


def test_ac5_every_gold_skill_is_a_skill_and_the_gold_has_no_problem(catalogue: Catalogue) -> None:
    questions = load_questions()

    assert gold_problems(catalogue, questions) == []
    uris = {uri for question in _of("C") for uri in question.gold_skill_uris}
    assert len(uris) >= 25
    for uri in uris:
        assert catalogue.exists(uri, "skill"), uri
        assert not catalogue.exists(uri, "occupation"), uri


def test_ac5_the_covered_skills_of_d_are_essential_skills_of_its_occupation(
    catalogue: Catalogue,
) -> None:
    for question in _of("D"):
        gold = _gold(question)
        essential = set(catalogue.skills_of(gold.occupation_uris[0]).essential)
        assert len(essential) >= MIN_ESSENTIAL, question.id
        assert set(question.gold_skill_uris) <= essential, question.id
        assert all(gold.covered_essential.values()), question.id


def test_ac5_the_d_occupations_are_not_the_demo_or_the_m1_ones(catalogue: Catalogue) -> None:
    used = {
        uri
        for question in load_questions()
        if question.category != "D"
        for uri in question.gold_uris
    }

    for question in _of("D"):
        assert not set(question.gold_uris) & used, question.id
    assert len({question.gold_uris for question in _of("D")}) == 2


def _with_gold(question: Question, gold: Any) -> Question:
    return question.model_copy(update={"gold": gold})


def test_ac5_an_occupation_uri_among_the_gold_skills_is_reported(catalogue: Catalogue) -> None:
    question = _of("C")[0]
    occupation = _of("D")[0].gold_uris[0]
    assert isinstance(question.gold, CvSkillsGold)
    wrong = _with_gold(
        question, CvSkillsGold(skill_uris=(*question.gold.skill_uris[:2], SKILL.format(1)))
    )
    wrong_kind = question.gold.model_copy(
        update={"skill_uris": (*question.gold.skill_uris[:2], occupation)}
    )

    unknown = gold_problems(catalogue, [wrong])
    kind = gold_problems(catalogue, [_with_gold(question, wrong_kind)])

    assert len(unknown) == 1 and SKILL.format(1) in unknown[0] and "unknown" in unknown[0]
    assert len(kind) == 1 and occupation in kind[0] and "an occupation" in kind[0]


def test_ac5_an_optional_or_foreign_skill_among_the_covered_ones_is_reported(
    catalogue: Catalogue,
) -> None:
    question = _of("D")[0]
    gold = _gold(question)
    links = catalogue.skills_of(gold.occupation_uris[0])
    cv_id = question.cv_ids[0]
    optional = gold.model_copy(
        update={"covered_essential": {**gold.covered_essential, cv_id: (links.optional[0],)}}
    )
    foreign = gold.model_copy(
        update={"covered_essential": {**gold.covered_essential, cv_id: (SKILL.format(1),)}}
    )

    for wrong, uri in ((optional, links.optional[0]), (foreign, SKILL.format(1))):
        problems = gold_problems(catalogue, [_with_gold(question, wrong)])
        assert len(problems) == 1, problems
        assert uri in problems[0] and "not an essential skill" in problems[0]


def test_ac5_a_d_gold_with_an_unknown_occupation_reports_only_the_occupation(
    catalogue: Catalogue,
) -> None:
    question = _of("D")[0]
    missing = "http://data.europa.eu/esco/occupation/00000000-0000-4000-8000-000000000000"
    wrong = _with_gold(question, _gold(question).model_copy(update={"occupation_uris": (missing,)}))

    problems = gold_problems(catalogue, [wrong])

    assert len(problems) == 1 and missing in problems[0] and "unknown" in problems[0]


# --- AC-6: the evidence ------------------------------------------------------------------------


def test_ac6_the_evidence_file_and_the_gold_of_the_questions_agree() -> None:
    assert gold_skill_problems(load_questions(), load_gold_skills()) == []


def test_ac6_every_c_and_d_cv_has_evidence_entries_and_no_other_cv_has() -> None:
    entries = load_gold_skills()
    wanted = {
        cv
        for question in load_questions()
        if question.category in {"C", "D"}
        for cv in question.cv_ids
    }

    assert {entry.cv_id for entry in entries} == wanted
    assert len(wanted) == 9


def test_ac6_a_missing_changed_or_doubled_entry_is_reported() -> None:
    questions, entries = load_questions(), list(load_gold_skills())
    other = SKILL.format(7)

    dropped = gold_skill_problems(questions, entries[1:])
    swapped = gold_skill_problems(
        questions, [entries[0].model_copy(update={"uri": other}), *entries[1:]]
    )
    doubled = gold_skill_problems(questions, [*entries, entries[0]])
    stray = gold_skill_problems(
        questions, [*entries, entries[0].model_copy(update={"cv_id": "eval-e1"})]
    )

    assert len(dropped) == 1 and entries[0].cv_id in dropped[0]
    assert len(swapped) == 1 and entries[0].cv_id in swapped[0]
    assert len(doubled) == 1 and "two evidence entries" in doubled[0]
    assert len(stray) == 1 and "eval-e1" in stray[0]


def test_ac6_an_entry_that_is_not_in_the_schema_is_an_error(tmp_path: Path) -> None:
    from esco_hr_agent.evaluation.questions import QuestionSetError

    path = tmp_path / "gold_skills.yaml"
    path.write_text(
        "- cv_id: eval-c1\n  uri: nope\n  label: x\n  line: 0\n  match: maybe\n", encoding="utf-8"
    )

    with pytest.raises(QuestionSetError, match=r"gold_skills\.yaml, entry 1"):
        load_gold_skills(path)


def test_ac6_the_line_number_starts_at_one() -> None:
    fields = {"cv_id": "cv-a", "uri": SKILL.format(1), "label": "x", "match": "exact"}

    with pytest.raises(ValidationError):
        GoldSkill.model_validate({**fields, "line": 0})
    assert GoldSkill.model_validate({**fields, "line": 1}).line == 1


def line_problems(entry: GoldSkill, lines: dict[int, str]) -> list[str]:
    """What is wrong with the line an entry names: it does not exist or it is blank."""
    text = lines.get(entry.line)
    if text is None or not text.strip():
        return [f"{entry.cv_id}: line {entry.line} does not exist"]
    return []


def head(line: str) -> str:
    """The words of a line up to a colon, a semicolon or a dash: the skill the extraction reads."""
    return re.split(r"[:;]| [–—-] ", line, maxsplit=1)[0].strip(" .,;")


def match_problems(entry: GoldSkill, line: str, catalogue: Catalogue) -> list[str]:
    """Whether the exact label match catches the line as the entry says (`exact` or not)."""
    caught = entry.uri in catalogue.exact_matches("skill", head(line))
    if entry.match == "exact" and not caught:
        return [
            f"{entry.cv_id} line {entry.line}: marked exact, but the label match does not catch it"
        ]
    if entry.match == "needs_confirmation" and caught:
        return [
            f"{entry.cv_id} line {entry.line}: marked needs_confirmation, but the label is caught"
        ]
    return []


async def _numbered(cv_id: str) -> dict[int, str]:
    return dict((await guard_cv(_text(cv_id), cv_id)).lines)


async def test_ac6_every_evidence_line_exists_in_the_cv_as_the_guard_numbers_it() -> None:
    cache: dict[str, dict[int, str]] = {}
    for entry in load_gold_skills():
        lines = cache.setdefault(entry.cv_id, await _numbered(entry.cv_id))
        assert line_problems(entry, lines) == [], entry


def test_ac6_a_line_beyond_the_cv_or_a_blank_one_is_reported() -> None:
    entry = GoldSkill(cv_id="cv-a", uri=SKILL.format(1), label="x", line=3, match="exact")

    assert line_problems(entry, {1: "a", 2: "b"}) == ["cv-a: line 3 does not exist"]
    assert line_problems(entry, {1: "a", 2: "b", 3: "  "}) == ["cv-a: line 3 does not exist"]
    assert line_problems(entry, {3: "Valami"}) == []


async def test_ac6_the_label_of_every_entry_is_the_label_of_its_skill(catalogue: Catalogue) -> None:
    for entry in load_gold_skills():
        assert catalogue.display_name(entry.uri)[0] == entry.label, entry


async def test_ac9_the_marks_agree_with_the_label_match_for_every_entry(
    catalogue: Catalogue,
) -> None:
    cache: dict[str, dict[int, str]] = {}
    for entry in load_gold_skills():
        lines = cache.setdefault(entry.cv_id, await _numbered(entry.cv_id))
        assert match_problems(entry, lines[entry.line], catalogue) == [], entry


def test_ac9_the_check_sees_a_wrong_mark(catalogue: Catalogue) -> None:
    exact = next(e for e in load_gold_skills() if e.match == "exact")
    other = next(e for e in load_gold_skills() if e.match == "needs_confirmation")
    label_line = f"{exact.label[0].upper()}{exact.label[1:]}: valami történt."

    assert match_problems(exact, label_line, catalogue) == []
    assert len(match_problems(exact, "Valami egészen más történt.", catalogue)) == 1
    assert (
        len(match_problems(other.model_copy(update={"match": "exact"}), "Más szavak.", catalogue))
        == 1
    )
    assert (
        len(match_problems(other, label_line.replace(exact.label[0].upper(), "X", 1), catalogue))
        == 0
    )
    assert (
        len(
            match_problems(
                exact.model_copy(update={"match": "needs_confirmation"}), label_line, catalogue
            )
        )
        == 1
    )


def test_ac9_every_d_cv_holds_both_kinds_of_line() -> None:
    d_cvs = {cv for question in _of("D") for cv in question.cv_ids}
    entries = load_gold_skills()

    assert len(d_cvs) == 6
    for cv_id in d_cvs:
        assert {e.match for e in entries if e.cv_id == cv_id} == {"exact", "needs_confirmation"}


async def test_ac9_the_real_chain_confirms_exactly_the_exact_entries_of_each_d_cv(
    catalogue: Catalogue,
) -> None:
    entries = load_gold_skills()
    for question in _of("D"):
        uri = question.gold_uris[0]
        links = catalogue.skills_of(uri)
        reference = OccupationRef(
            uri=uri,
            label=catalogue.display_name(uri)[0],
            lang="hu",
            isco_code=catalogue.get_occupation(uri).isco_code or "",
            essential_skills=links.essential,
            optional_skills=links.optional,
        )
        for cv_id in question.cv_ids:
            confirmed, _ = await confirmed_essentials(_text(cv_id), reference, catalogue)
            exact = sum(1 for e in entries if e.cv_id == cv_id and e.match == "exact")
            assert confirmed == exact, cv_id


# --- AC-8: the CVs -----------------------------------------------------------------------------


async def test_ac8_every_c_and_d_cv_states_at_least_ten_skills_on_the_demo_extraction() -> None:
    wanted = {
        cv
        for question in load_questions()
        if question.category in {"C", "D"}
        for cv in question.cv_ids
    }
    for cv_id in sorted(wanted):
        masked = await guard_cv(_text(cv_id), cv_id)

        result = await extract(masked, LLMClient(DemoMockBackend()))

        assert len(result.mentions) >= MIN_SKILL_LINES, cv_id


def test_ac8_the_cvs_are_short_and_synthetic() -> None:
    wanted = {
        cv
        for question in load_questions()
        if question.category in {"C", "D"}
        for cv in question.cv_ids
    }
    for cv_id in wanted:
        text = _text(cv_id)
        assert len(text) <= 5500, cv_id
        assert "@example.invalid" in text, cv_id
