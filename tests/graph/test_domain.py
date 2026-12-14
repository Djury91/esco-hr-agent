"""The shared models of `esco_hr_agent.domain` (T-05, AC-2, AC-10 and AC-13)."""

import math
import subprocess
import sys
from datetime import UTC, datetime
from typing import Any, get_args

import pytest
from pydantic import BaseModel, ValidationError
from support.graph_state import COOK, SHA, SKILL_1, masked_cv

from esco_hr_agent.domain import (
    MAX_CANDIDATES,
    Answer,
    AnswerSection,
    ApprovalDecision,
    CandidateAssessment,
    CandidateTask,
    ChatRequest,
    Citation,
    Clarification,
    Comparison,
    ComparisonRow,
    Confirmation,
    ErrorEvent,
    InputStatus,
    Intent,
    InterviewOptions,
    InterviewPack,
    InterviewQuestion,
    InvitationDraft,
    MaskedCv,
    Mention,
    OccupationOption,
    OccupationRef,
    PiiFinding,
    Plan,
    RunStatus,
    SchedulingConstraints,
    SendReceipt,
    SkillGapResult,
    SkillRow,
    Slot,
    candidate_alias,
)

# A recognisable fake personal value: it must never be echoed by an error message.
SECRET = "Teszt Elek teszt.elek@example.test"
NOON = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)

# Every model of the contract with the smallest valid arguments.
MINIMAL: list[tuple[type[BaseModel], dict[str, Any]]] = [
    (
        Confirmation,
        {"cv_id": "cv-1", "occupation_uri": COOK, "skill_uri": SKILL_1, "decision": "has"},
    ),
    (InterviewOptions, {}),
    (ChatRequest, {"message_ref": "msg-1"}),
    (InputStatus, {"status": "ok"}),
    (PiiFinding, {"kind": "NÉV", "placeholder": "[NÉV_1]", "source": "message"}),
    (MaskedCv, {"cv_id": "cv-1", "lines": {1: "sor"}, "sha256": SHA}),
    (SchedulingConstraints, {}),
    (Plan, {"intent": "cv_skills", "source": "llm"}),
    (OccupationRef, {"uri": COOK, "label": "szakács", "lang": "hu", "isco_code": "5120"}),
    (
        OccupationOption,
        {"uri": COOK, "label": "szakács", "lang": "hu", "isco_code": "5120", "summary": "x"},
    ),
    (Clarification, {"question": "Melyik?", "options": ()}),
    (
        Mention,
        {"line": 1, "text": "sor", "hu_term": "a", "en_term": "b", "verdict": "exact"},
    ),
    (
        SkillRow,
        {"uri": SKILL_1, "label": "x", "lang": "hu", "required": True, "state": "pending"},
    ),
    (SkillGapResult, {}),
    (CandidateAssessment, {"cv_id": "cv-1", "alias": "A jelölt", "status": "ok"}),
    (
        CandidateTask,
        {"cv_id": "cv-1", "alias": "A jelölt", "cv": masked_cv("cv-1"), "mode": "skills_only"},
    ),
    (Slot, {"start": NOON, "end": NOON, "participants": ("Teszt Anna",)}),
    (
        InvitationDraft,
        {
            "draft_id": "d",
            "cv_id": None,
            "subject": "s",
            "body": "b",
            "recipient_placeholder": "[NÉV_1]",
            "slot": Slot(start=NOON, end=NOON, participants=("Teszt Anna",)),
            "draft_hash": "h",
        },
    ),
    (
        InterviewQuestion,
        {"skill_uri": SKILL_1, "skill_label": "x", "question": "q", "source": "llm"},
    ),
    (InterviewPack, {"candidate_alias": "A jelölt"}),
    (ApprovalDecision, {"decision": "approve", "draft_hash": "h"}),
    (SendReceipt, {"sent_at": NOON, "outbox_id": "o", "draft_hash": "h"}),
    (
        ComparisonRow,
        {"cv_id": "cv-1", "alias": "A jelölt", "coverage": 0.5, "rank": 1, "tied": False},
    ),
    (Comparison, {"rows": ()}),
    (AnswerSection, {"title": "t", "text": "x"}),
    (Citation, {"number": 1, "text": "x"}),
    (Answer, {"text": "x"}),
    (ErrorEvent, {"code": "c", "node": "plan", "message": "m", "fatal": False}),
]
IDS = [model.__name__ for model, _ in MINIMAL]


# --- the closed sets ------------------------------------------------------------------------


def test_the_intent_set_is_the_allowed_set_of_the_design() -> None:
    """AC-10: the labels the model may propose."""
    assert set(get_args(Intent)) == {
        "job_profile",
        "cv_match",
        "cv_skills",
        "interview_prep",
        "out_of_scope",
    }


def test_the_run_statuses_are_the_five_of_the_design() -> None:
    """AC-1."""
    assert set(get_args(RunStatus)) == {
        "done",
        "no_result",
        "needs_input",
        "unavailable",
        "rejected",
    }


@pytest.mark.parametrize(
    ("position", "alias"),
    [(0, "A jelölt"), (1, "B jelölt"), (2, "C jelölt"), (3, "D jelölt"), (4, "E jelölt")],
)
def test_the_alias_of_the_nth_candidate(position: int, alias: str) -> None:
    """AC-3 (alias), AC-2."""
    assert candidate_alias(position) == alias


@pytest.mark.parametrize("position", [-1, 5, 26, 1000])
def test_an_alias_outside_the_five_candidates_is_an_error(position: int) -> None:
    assert MAX_CANDIDATES == 5
    with pytest.raises(ValueError):
        candidate_alias(position)


# --- AC-2: the contract of every model ------------------------------------------------------


@pytest.mark.parametrize(("model", "arguments"), MINIMAL, ids=IDS)
def test_every_model_is_built_from_its_minimal_fields_and_is_frozen(
    model: type[BaseModel], arguments: dict[str, Any]
) -> None:
    """AC-2: `frozen=True`; the optional fields have defaults."""
    value = model(**arguments)

    assert value == model(**arguments)
    field = next(iter(model.model_fields))
    with pytest.raises(ValidationError):
        setattr(value, field, getattr(value, field))


@pytest.mark.parametrize(("model", "arguments"), MINIMAL, ids=IDS)
def test_every_model_refuses_an_unknown_field(
    model: type[BaseModel], arguments: dict[str, Any]
) -> None:
    """AC-2: `extra="forbid"`."""
    with pytest.raises(ValidationError):
        model(**arguments, unexpected_field=1)


@pytest.mark.parametrize(("model", "arguments"), MINIMAL, ids=IDS)
def test_the_error_of_every_model_never_holds_the_refused_value(
    model: type[BaseModel], arguments: dict[str, Any]
) -> None:
    """AC-13: `hide_input_in_errors` (the value may be personal data)."""
    with pytest.raises(ValidationError) as unknown:
        model(**arguments, unexpected_field=SECRET)
    assert SECRET not in str(unknown.value)
    assert SECRET not in repr(unknown.value)
    if arguments:
        first = next(iter(arguments))
        wrong = {**arguments, first: [SECRET, 123]}
        with pytest.raises(ValidationError) as mistyped:
            model(**wrong)
        assert SECRET not in str(mistyped.value)
        assert SECRET not in repr(mistyped.value)


def test_a_chat_request_has_the_defaults_of_the_contract() -> None:
    request = ChatRequest(message_ref="msg-1")

    assert request.message_ref == "msg-1"
    assert request.cv_ids == ()
    assert request.session_occupation_uri is None
    assert request.confirmations == ()
    assert request.intent_hint is None
    assert request.interview_options is None
    assert request.reselect is False


def test_a_chat_request_carries_no_raw_message_field() -> None:
    """The raw message never reaches the state (DESIGN 5.1): only its reference."""
    assert "message" not in ChatRequest.model_fields
    with pytest.raises(ValidationError):
        ChatRequest.model_validate({"message_ref": "msg-1", "message": "szakácsot keresek"})


def test_a_chat_request_takes_the_sequences_as_tuples() -> None:
    request = ChatRequest.model_validate(
        {"message_ref": "m", "cv_ids": ["a", "b"], "confirmations": []}
    )

    assert request.cv_ids == ("a", "b")
    assert isinstance(request.cv_ids, tuple)
    assert isinstance(request.confirmations, tuple)


@pytest.mark.parametrize("hint", ["delete_all", "", "JOB_PROFILE"])
def test_an_intent_hint_outside_the_allowed_set_is_refused(hint: str) -> None:
    """AC-10."""
    with pytest.raises(ValidationError):
        ChatRequest.model_validate({"message_ref": "m", "intent_hint": hint})


def test_the_interview_options_defaults() -> None:
    options = InterviewOptions()

    assert options.interviewers == ()
    assert options.duration_min == 60
    assert options.highlighted == ()


def test_a_confirmation_has_the_two_decisions_and_an_optional_line() -> None:
    has = Confirmation(cv_id="c", occupation_uri=COOK, skill_uri=SKILL_1, decision="has_not")

    assert has.line is None
    with pytest.raises(ValidationError):
        Confirmation.model_validate(
            {"cv_id": "c", "occupation_uri": COOK, "skill_uri": SKILL_1, "decision": "maybe"}
        )


def test_a_masked_cv_has_the_defaults_and_its_text_follows_the_line_numbers() -> None:
    cv = MaskedCv(cv_id="c", lines={3: "harmadik", 1: "első", 2: "második"}, sha256=SHA)

    assert cv.text == "első\nmásodik\nharmadik"
    assert cv.injection_lines == ()
    assert cv.header_lines == ()
    assert cv.pii_counts == {}
    assert cv.char_count == 0
    assert "text" not in MaskedCv.model_fields
    with pytest.raises(ValidationError):
        MaskedCv.model_validate({"cv_id": "c", "lines": {}, "sha256": SHA, "text": "x"})


def test_a_masked_cv_with_no_line_has_an_empty_text() -> None:
    assert MaskedCv(cv_id="c", lines={}, sha256=SHA).text == ""


def test_a_plan_has_the_defaults_and_a_required_source() -> None:
    plan = Plan(intent="job_profile", source="fallback")

    assert plan.job_title is None
    assert plan.target_candidate is None
    assert plan.constraints is None
    assert plan.subtasks == ()
    assert plan.source == "fallback"
    with pytest.raises(ValidationError):
        Plan.model_validate({"intent": "job_profile"})
    with pytest.raises(ValidationError):
        Plan.model_validate({"intent": "job_profile", "source": "model"})


@pytest.mark.parametrize("label", ["delete_all", "", "JOB_PROFILE", "job_profile "])
def test_a_plan_refuses_an_intent_outside_the_allowed_set(label: str) -> None:
    """AC-10: the model's label is data, only the allowed set gets through."""
    with pytest.raises(ValidationError):
        Plan.model_validate({"intent": label, "source": "llm"})


def test_the_scheduling_constraints_default_to_nothing_and_refuse_odd_values() -> None:
    nothing = SchedulingConstraints()

    assert (nothing.weekday, nothing.part_of_day, nothing.week) == (None, None, None)
    ok = SchedulingConstraints(weekday="sunday", part_of_day="morning", week="this_week")
    assert ok.weekday == "sunday"
    for field, value in [("weekday", "funday"), ("part_of_day", "night"), ("week", "last_week")]:
        with pytest.raises(ValidationError):
            SchedulingConstraints.model_validate({field: value})


def test_the_small_value_types_have_their_defaults() -> None:
    ref = OccupationRef(uri=COOK, label="szakács", lang="hu", isco_code="5120")
    row = SkillRow(uri=SKILL_1, label="x", lang="hu", required=False, state="not_found")

    assert (ref.essential_skills, ref.optional_skills) == ((), ())
    assert (row.origin, row.evidence_lines) == (None, ())
    assert Clarification(question="?", options=()).choice is None
    assert Citation(number=1, text="x").uri is None
    with pytest.raises(ValidationError):
        SkillRow.model_validate(
            {"uri": "u", "label": "x", "lang": "hu", "required": True, "state": "maybe"}
        )


def test_an_assessment_and_a_task_have_the_defaults_of_the_contract() -> None:
    assessment = CandidateAssessment(cv_id="c", alias="A jelölt", status="llm_error")
    task = CandidateTask(cv_id="c", alias="A jelölt", cv=masked_cv("c"), mode="skills_only")

    assert assessment.mentions == ()
    assert assessment.rows == ()
    assert assessment.unmatched == ()
    assert assessment.unread_lines == ()
    assert assessment.drops == {}
    assert assessment.gap is None
    assert task.occupation is None
    assert task.confirmations == ()
    with pytest.raises(ValidationError):
        CandidateAssessment.model_validate({"cv_id": "c", "alias": "A jelölt", "status": "done"})
    with pytest.raises(ValidationError):
        CandidateTask.model_validate(
            {"cv_id": "c", "alias": "A jelölt", "cv": masked_cv("c"), "mode": "everything"}
        )


def test_the_interview_pack_defaults() -> None:
    pack = InterviewPack(candidate_alias="A jelölt")

    assert pack.questions == ()
    assert pack.pending_count == 0
    assert pack.fallback_reason is None
    assert pack.day_confirmation is None
    assert pack.slots == ()
    assert pack.draft is None


def test_the_error_event_needs_all_four_fields() -> None:
    event = ErrorEvent(code="llm_unavailable", node="plan", message="x", fatal=True)

    assert event.fatal is True
    with pytest.raises(ValidationError):
        ErrorEvent.model_validate({"code": "c", "node": "plan", "message": "m"})


def test_an_answer_counts_its_dropped_sentences_and_takes_no_count_as_input() -> None:
    plain = Answer(text="x")
    dropped = Answer(text="x", dropped=("nincs forrás", "nem ellenőrizhető"))

    assert plain.dropped_count == 0
    assert dropped.dropped_count == 2
    assert plain.sections == ()
    assert plain.citations == ()
    assert plain.comparison is None
    assert "dropped_count" not in Answer.model_fields
    with pytest.raises(ValidationError):
        Answer.model_validate({"text": "x", "dropped_count": 3})


# --- AC-13: the guards ----------------------------------------------------------------------


def test_a_skill_gap_has_no_coverage_by_default() -> None:
    gap = SkillGapResult()

    assert gap.essential_coverage is None
    assert gap.essential_matched == ()
    assert gap.essential_pending == ()
    assert gap.essential_not_found == ()
    assert gap.optional_matched == ()
    assert gap.optional_pending == ()
    assert gap.optional_not_found == ()
    assert gap.unknown_skills == ()


@pytest.mark.parametrize("coverage", [0.0, 0.5, 1.0])
def test_the_coverage_is_allowed_when_no_essential_skill_is_pending(coverage: float) -> None:
    gap = SkillGapResult(essential_matched=(SKILL_1,), essential_coverage=coverage)

    assert gap.essential_coverage == coverage


@pytest.mark.parametrize("coverage", [0.0, 0.5, 1.0])
def test_no_coverage_while_an_essential_skill_is_pending(coverage: float) -> None:
    """AC-13 (guarantee): a number before the human decision would mislead (DESIGN 11.3)."""
    with pytest.raises(ValidationError):
        SkillGapResult(essential_pending=(SKILL_1,), essential_coverage=coverage)


def test_a_pending_essential_skill_without_coverage_is_the_normal_state() -> None:
    gap = SkillGapResult(essential_pending=(SKILL_1,), essential_coverage=None)

    assert gap.essential_coverage is None
    assert gap.essential_pending == (SKILL_1,)


def test_an_optional_pending_skill_does_not_block_the_coverage() -> None:
    gap = SkillGapResult(optional_pending=(SKILL_1,), essential_coverage=0.5)

    assert gap.essential_coverage == 0.5


@pytest.mark.parametrize("coverage", [-0.1, 1.1, -1.0, 2.0, math.nan, math.inf, -math.inf])
def test_the_coverage_lies_between_zero_and_one(coverage: float) -> None:
    with pytest.raises(ValidationError):
        SkillGapResult(essential_coverage=coverage)


def test_the_gap_guard_also_holds_when_built_from_a_dict() -> None:
    with pytest.raises(ValidationError):
        SkillGapResult.model_validate({"essential_pending": [SKILL_1], "essential_coverage": 0.3})


@pytest.mark.parametrize(
    "kind", ["NÉV", "EMAIL", "TEL", "CÍM", "SZÜLDÁT", "ÉLETKOR", "TAJ", "ADÓ", "SZIG", "URL"]
)
@pytest.mark.parametrize("number", [1, 12])
def test_a_pii_finding_takes_a_placeholder_of_its_kind(kind: str, number: int) -> None:
    finding = PiiFinding.model_validate(
        {"kind": kind, "placeholder": f"[{kind}_{number}]", "source": "cv:cv-1"}
    )

    assert finding.placeholder == f"[{kind}_{number}]"
    assert finding.source == "cv:cv-1"


def test_a_pii_finding_from_the_message_and_no_value_field() -> None:
    finding = PiiFinding(kind="EMAIL", placeholder="[EMAIL_1]", source="message")

    assert set(PiiFinding.model_fields) == {"kind", "placeholder", "source"}
    assert finding.source == "message"
    with pytest.raises(ValidationError):
        PiiFinding.model_validate(
            {"kind": "EMAIL", "placeholder": "[EMAIL_1]", "source": "message", "value": SECRET}
        )


@pytest.mark.parametrize(
    "placeholder",
    [
        SECRET,
        "Teszt Elek",
        "teszt.elek@example.test",
        "+36 30 123 4567",
        "[Teszt_1]",  # a name in the bracket form: still a raw value
        "[NÉV]",
        "[NÉV_]",
        "[NÉV_x]",
        "NÉV_1",
        "[NÉV_1",
        " [NÉV_1]",
        "[NÉV_1] ",
        "[NÉV_1]\n",  # the trailing newline that `$` lets through
        "[NÉV_1] Teszt Elek",
        "[NÉV_1][NÉV_2]",
        "",
    ],
)
def test_a_pii_finding_refuses_anything_but_a_bracketed_placeholder(placeholder: str) -> None:
    """AC-13 (guarantee): the raw value never becomes the placeholder."""
    with pytest.raises(ValidationError) as caught:
        PiiFinding.model_validate({"kind": "NÉV", "placeholder": placeholder, "source": "message"})

    assert SECRET not in str(caught.value)
    assert "Teszt Elek" not in str(caught.value)
    assert "teszt.elek" not in str(caught.value)


def test_a_pii_finding_refuses_the_placeholder_of_another_kind() -> None:
    with pytest.raises(ValidationError):
        PiiFinding(kind="NÉV", placeholder="[EMAIL_1]", source="message")


@pytest.mark.parametrize("source", ["", "cv:", "cv", "Teszt Elek", "message ", "cv:Teszt Elek"])
def test_a_pii_finding_refuses_a_source_that_is_not_the_message_or_a_cv_id(source: str) -> None:
    with pytest.raises(ValidationError) as caught:
        PiiFinding(kind="NÉV", placeholder="[NÉV_1]", source=source)

    assert "Teszt Elek" not in str(caught.value)


def test_a_pii_finding_refuses_an_unknown_kind() -> None:
    with pytest.raises(ValidationError):
        PiiFinding.model_validate(
            {"kind": "SZEMÉLY", "placeholder": "[SZEMÉLY_1]", "source": "message"}
        )


def test_the_guard_messages_do_not_echo_the_value_in_json_input_either() -> None:
    with pytest.raises(ValidationError) as caught:
        PiiFinding.model_validate_json(
            '{"kind": "NÉV", "placeholder": "Teszt Elek", "source": "message"}'
        )

    assert "Teszt Elek" not in str(caught.value)
    assert "Teszt Elek" not in repr(caught.value)


def test_the_shared_models_do_not_load_the_graph_library() -> None:
    """`guards/`, `tools/` and `api/` use `domain`; they must not pull LangGraph in with it."""
    code = "import sys, esco_hr_agent.domain; sys.exit('langgraph.graph' in sys.modules)"

    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
