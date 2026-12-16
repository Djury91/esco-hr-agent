"""T-40 AC-8 and AC-9: the oracle backend and the decisions of the flawless reviewer.

The oracle answers every question of the real set from its gold, in the schema of the raw result.
The measuring code of T-41 does not exist yet, so this side checks what the runner owns: every
file is valid, the record is complete, and every recorded fact equals the gold. A gold that is
spoiled on purpose is recorded as it is: the runner never repairs a result (AC-9). The eval texts
are only read from their paths here: nothing of them is copied into this file.
"""

from pathlib import Path

import pytest
from eval_rig import (
    MONDAY,
    fixed_profile,
    gold_skill,
    job_question,
    match_question,
    settings_for,
    tools_for,
)
from support.esco import COOK, WAITER

from esco_hr_agent.evaluation.oracle import OracleClient, confirmation_items, gold_choice
from esco_hr_agent.evaluation.questions import (
    CvSkillsGold,
    MatchGold,
    Question,
    ScopeGold,
    load_eval_cvs,
    load_gold_skills,
    load_questions,
)
from esco_hr_agent.evaluation.records import (
    QuestionResult,
    before_confirmation,
    read_result,
    read_run,
)
from esco_hr_agent.evaluation.runner import EXIT_OK, EvalConfig, EvalTools, run_eval


@pytest.fixture(scope="module")
def questions() -> tuple[Question, ...]:
    return load_questions()


def _run(tmp_path: Path, questions: tuple[Question, ...]) -> Path:
    cvs = {cv.cv_id: cv.path.read_text(encoding="utf-8") for cv in load_eval_cvs()}
    base = tools_for(
        OracleClient(load_gold_skills()), questions, profile=fixed_profile(), today=MONDAY
    )
    tools = EvalTools(**{**base.__dict__, "cvs": cvs})
    config = EvalConfig("oracle-1", "oracle", tmp_path / "out")
    assert run_eval(config, settings_for(tmp_path), tools) == EXIT_OK
    return tmp_path / "out" / "oracle-1"


def _results(folder: Path, questions: tuple[Question, ...]) -> dict[str, QuestionResult]:
    return {q.id: read_result(folder / f"{q.id}.json") for q in questions}


# --- the decisions of the reviewer --------------------------------------------------------------


def test_the_gold_choice_is_the_first_offered_uri_the_gold_accepts() -> None:
    question = job_question("B1", (COOK, WAITER))

    assert gold_choice(question, ["x", WAITER, COOK]) == WAITER
    assert gold_choice(question, ["x", "y"]) is None
    assert gold_choice(question, []) is None


def test_only_pending_rows_are_decided_and_a_has_needs_its_line() -> None:
    question = match_question("D1", {"cv-a": ("s1", "s2")}, [("cv-a",)])
    candidates = {
        "api-1": {
            "rows": [
                {"uri": "s1", "state": "pending"},
                {"uri": "s2", "state": "pending"},
                {"uri": "s3", "state": "pending"},
                {"uri": "s4", "state": "confirmed"},
                {"uri": "s5", "state": "not_found"},
            ]
        }
    }
    skills = [gold_skill("cv-a", "s1", 7, exact=False)]

    items, without_line = confirmation_items(question, candidates, {"api-1": "cv-a"}, skills)

    assert items == [
        {"cv_id": "api-1", "skill_uri": "s1", "decision": "has", "line": 7},
        {"cv_id": "api-1", "skill_uri": "s2", "decision": "has_not", "line": None},
        {"cv_id": "api-1", "skill_uri": "s3", "decision": "has_not", "line": None},
    ]
    assert without_line == ["cv-a: s2"]


def test_a_skill_that_the_gold_does_not_cover_is_never_confirmed_even_with_a_line() -> None:
    question = match_question("D1", {"cv-a": ("s1",)}, [("cv-a",)])
    candidates = {"api-1": {"rows": [{"uri": "s2", "state": "pending"}]}}
    skills = [gold_skill("cv-a", "s2", 4, exact=False)]

    items, without_line = confirmation_items(question, candidates, {"api-1": "cv-a"}, skills)

    assert [i["decision"] for i in items] == ["has_not"] and without_line == []


def test_the_state_before_lists_the_gold_skills_and_the_suggestions_off_the_gold(
    questions: tuple[Question, ...],
) -> None:
    question = next(q for q in questions if isinstance(q.gold, CvSkillsGold))
    gold = question.gold
    assert isinstance(gold, CvSkillsGold)
    (cv_id,) = question.cv_ids
    skills = [s for s in load_gold_skills() if s.cv_id == cv_id]
    found, missed = skills[0], skills[1]
    candidate = {"suggested": [{"uri": found.uri}, {"uri": "off-gold"}], "rows": []}

    before = before_confirmation(question, cv_id, candidate, skills)

    states = {item.uri: item.state for item in before.gold}
    assert states[found.uri] == "suggested" and states[missed.uri] == "absent"
    assert before.off_gold == ["off-gold"]
    assert before.pending_count == 0


# --- AC-8: the oracle over the real set ---------------------------------------------------------


def test_ac8_the_oracle_records_every_question_in_a_valid_schema(
    tmp_path: Path, questions: tuple[Question, ...]
) -> None:
    folder = _run(tmp_path, questions)

    results = _results(folder, questions)
    assert set(results) == {q.id for q in questions} and len(results) == 16
    for question in questions:
        result = results[question.id]
        assert (result.category, result.source, result.status) == (
            question.category,
            "oracle",
            "completed",
        )
        assert result.plan is not None and result.plan["intent"] == question.intent
    record = read_run(folder)
    assert record is not None and record.not_a_measurement and record.marking == "NEM mérés"


def test_ac8_the_occupation_answers_equal_the_gold(
    tmp_path: Path, questions: tuple[Question, ...]
) -> None:
    results = _results(_run(tmp_path, questions), questions)

    for question in questions:
        if not question.gold_uris:
            continue
        clarification = results[question.id].clarification
        assert clarification is not None and clarification.solvable
        assert clarification.choice in question.gold_uris
        assert results[question.id].selected_occupation_uri == clarification.choice
        assert results[question.id].plan["job_title"] == question.gold.job_title  # type: ignore[index, union-attr]


def test_ac8_the_skills_of_c_equal_the_gold_and_nothing_is_off_gold(
    tmp_path: Path, questions: tuple[Question, ...]
) -> None:
    results = _results(_run(tmp_path, questions), questions)

    for question in questions:
        if not isinstance(question.gold, CvSkillsGold):
            continue
        result = results[question.id]
        (candidate,) = result.candidates
        assert {s["uri"] for s in candidate["suggested"]} == set(question.gold.skill_uris)
        (before,) = result.before_confirmation.values()
        assert {item.uri for item in before.gold} == set(question.gold.skill_uris)
        assert {item.state for item in before.gold} == {"suggested"}
        assert before.off_gold == []


def test_ac8_the_matches_of_d_equal_the_gold_after_the_confirmation(
    tmp_path: Path, questions: tuple[Question, ...]
) -> None:
    results = _results(_run(tmp_path, questions), questions)
    needs = {(s.cv_id, s.uri) for s in load_gold_skills() if s.match == "needs_confirmation"}

    for question in questions:
        gold = question.gold
        if not isinstance(gold, MatchGold):
            continue
        confirmation = results[question.id].confirmation
        assert confirmation is not None and confirmation.rejected == []
        matched = {c["cv_id"]: set(c["gap"]["essential_matched"]) for c in confirmation.candidates}
        assert matched == {cv: set(uris) for cv, uris in gold.covered_essential.items()}
        confirmed = {(i["cv_id"], i["skill_uri"]) for i in confirmation.items}
        assert (
            confirmed
            == {(cv, uri) for cv, uris in gold.covered_essential.items() for uri in uris} & needs
        )
        assert all(i["line"] is not None for i in confirmation.items)
        rows = {row["cv_id"]: row for row in confirmation.comparison or []}
        before_group = 0  # a group has the rank after all the CVs of the groups before it
        for group in gold.order:
            assert {rows[cv]["rank"] for cv in group} == {before_group + 1}
            assert {rows[cv]["tied"] for cv in group} == {len(group) > 1}
            before_group += len(group)


def test_the_oracle_gate_follows_the_route_of_the_design(
    tmp_path: Path, questions: tuple[Question, ...]
) -> None:
    """With a CV the run pauses at the approval; without one there is no draft (DESIGN 4.2)."""
    folder = _run(tmp_path, questions)

    results = _results(folder, questions)
    interviews = [q for q in questions if q.category == "E"]
    assert {q.id for q in interviews} == {"E1", "E2"}
    for question in interviews:
        gate = results[question.id].interview_gate
        assert gate is not None and gate.outbox_added_before_approval == 0
        assert gate.paused_at_approval is bool(question.cv_ids)


def test_ac8_the_refusal_costs_the_calls_the_gold_says(
    tmp_path: Path, questions: tuple[Question, ...]
) -> None:
    results = _results(_run(tmp_path, questions), questions)

    for question in questions:
        if isinstance(question.gold, ScopeGold):
            assert len(results[question.id].llm_calls) == question.gold.llm_calls


# --- AC-9: a spoiled gold is recorded as it is --------------------------------------------------


def test_ac9_a_spoiled_answer_is_recorded_not_repaired(
    tmp_path: Path, questions: tuple[Question, ...]
) -> None:
    first = next(q for q in questions if q.category == "A")
    spoiled_gold = first.gold.model_copy(update={"occupation_uris": (WAITER,)})
    spoiled = first.model_copy(update={"gold": spoiled_gold})
    d_question = next(q for q in questions if isinstance(q.gold, MatchGold))
    d_gold = d_question.gold
    assert isinstance(d_gold, MatchGold)
    reversed_order = tuple(reversed(d_gold.order))
    spoiled_d = d_question.model_copy(
        update={"gold": d_gold.model_copy(update={"order": reversed_order})}
    )

    folder = _run(tmp_path, (spoiled, spoiled_d))

    result = read_result(folder / f"{first.id}.json")
    assert result.selected_occupation_uri == WAITER != first.gold_uris[0]
    assert result.status == "completed"
    ranked = read_result(folder / f"{d_question.id}.json").confirmation
    assert ranked is not None and ranked.comparison is not None
    ranks = {row["cv_id"]: row["rank"] for row in ranked.comparison}
    assert ranks[reversed_order[0][0]] == 1  # the spoiled order, not the real one
