"""The node `prepare_interview` on a hand-built state (T-33 AC-1, AC-3, AC-9, AC-10).

The state holds one assessed candidate (`support/interview.py`: S2 and S4 without evidence, S5
and S6 waiting for a decision), the cook and a plan. The model is the mock; the three calendars
are free unless a test makes one busy. "Today" is Monday 2026-12-14, so "jövő héten kedden" is
2026-12-22 and an unconstrained search starts on Tuesday 2026-12-15.
"""

import copy
from datetime import date, datetime, time, timedelta
from typing import Any

import pytest
from support.assess import S1, S2, S3, S4, S5, S6, S7
from support.esco import COOK_ESSENTIAL
from support.graph import GraphRig, make_graph_rig
from support.interview import (
    ADDRESSES,
    ALFA,
    BETA,
    CONFIRMATION,
    INJECTION_LINE,
    INTERVIEW_FEATURES,
    LABELS,
    MESSAGE_NO_DAY,
    NOT_FOUND,
    PENDING,
    QUESTIONS,
    assessment,
    default_questions,
    prepare_state,
    question_requests,
    written,
)
from support.invitation import BUDAPEST, OWNERS, Clock, always_busy, free_calendars
from support.questions import answer_by_name, asked_labels

from esco_hr_agent.domain import (
    InterviewOptions,
    InterviewPack,
    MaskedCv,
    SchedulingConstraints,
)
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.graph.nodes.prepare import make_prepare_interview
from esco_hr_agent.graph.state import AgentState
from esco_hr_agent.llm.mock import MockBackend
from esco_hr_agent.tools.calendars import Calendar, WeeklyBand
from esco_hr_agent.tools.invitation import draft_hash_of

TUESDAY_22 = date(2026, 12, 22)


def _rig(catalogue: Catalogue, **fields: Any) -> GraphRig:
    fields.setdefault("llm", {QUESTIONS: default_questions()})
    return make_graph_rig(catalogue, features=INTERVIEW_FEATURES, **fields)


async def _prepare(rig: GraphRig, state: AgentState) -> dict[str, Any]:
    update: dict[str, Any] = await make_prepare_interview(rig.deps)(state)
    return update


def _pack(update: dict[str, Any]) -> InterviewPack:
    pack = update["interview"]
    assert isinstance(pack, InterviewPack)
    return pack


def _local(moment: datetime) -> datetime:
    return moment.astimezone(BUDAPEST)


# --- AC-1: the pack is filled -----------------------------------------------------------------


async def test_ac1_the_pack_holds_the_candidate_the_questions_the_day_the_times_and_the_draft(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue)

    update = await _prepare(rig, prepare_state(esco_catalogue))

    pack = _pack(update)
    assert pack.candidate_alias == "A jelölt"
    assert {question.skill_uri for question in pack.questions} == set(NOT_FOUND)
    assert all(question.source == "llm" for question in pack.questions)
    assert {q.skill_uri: q.question for q in pack.questions} == {
        uri: written(LABELS[uri]) for uri in NOT_FOUND
    }
    assert {q.skill_uri: q.skill_label for q in pack.questions} == {
        uri: LABELS[uri] for uri in NOT_FOUND
    }
    assert pack.pending_count == len(PENDING)
    assert pack.fallback_reason is None
    assert pack.day_confirmation == CONFIRMATION
    assert 1 <= len(pack.slots) <= 3
    assert {_local(slot.start).date() for slot in pack.slots} == {TUESDAY_22}
    assert [slot.participants for slot in pack.slots] == [OWNERS] * len(pack.slots)
    assert "errors" not in update


async def test_ac1_the_draft_is_for_the_first_time_and_its_hash_is_the_hash_of_its_content(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue)

    pack = _pack(await _prepare(rig, prepare_state(esco_catalogue)))

    draft = pack.draft
    assert draft is not None
    assert draft.slot == pack.slots[0]
    assert _local(draft.slot.start) == datetime(2026, 12, 22, 8, 0, tzinfo=BUDAPEST)
    assert draft.cv_id == ALFA
    assert draft.draft_hash == draft_hash_of(draft)
    assert "Időpont:" in draft.body
    assert "2026. december 22." in draft.body
    assert "08:00" in draft.body


async def test_ac1_the_draft_id_is_the_message_ref_and_the_cv_id(
    esco_catalogue: Catalogue,
) -> None:
    """Q118: unique by run and candidate, random, and needs no thread id."""
    rig = _rig(esco_catalogue, llm={QUESTIONS: default_questions()})

    first = _pack(await _prepare(rig, prepare_state(esco_catalogue, message_ref="msg_one")))
    second = _pack(await _prepare(rig, prepare_state(esco_catalogue, message_ref="msg_two")))

    assert first.draft is not None and second.draft is not None
    assert first.draft.draft_id == f"msg_one:{ALFA}"
    assert second.draft.draft_id == f"msg_two:{ALFA}"
    assert first.draft.draft_hash != second.draft.draft_hash


async def test_ac1_one_model_call_and_one_trace_event(esco_catalogue: Catalogue) -> None:
    rig = _rig(esco_catalogue)

    update = await _prepare(rig, prepare_state(esco_catalogue))

    assert [call.prompt_name for call in rig.backend.calls] == [QUESTIONS]
    (event,) = update["trace"]
    assert event.node == "prepare_interview"
    assert [call.prompt_name for call in event.llm_calls] == [QUESTIONS]


async def test_ac1_the_node_does_not_change_its_input(esco_catalogue: Catalogue) -> None:
    rig = _rig(esco_catalogue)
    state = prepare_state(esco_catalogue)
    before = copy.deepcopy(state)

    await _prepare(rig, state)

    assert state == before


async def test_ac1_the_model_is_asked_only_about_the_required_skills_without_evidence(
    esco_catalogue: Catalogue,
) -> None:
    """Not about what the CV shows, nor what waits for a decision, nor an optional skill."""
    rig = _rig(esco_catalogue)

    await _prepare(rig, prepare_state(esco_catalogue))

    (request,) = question_requests(rig.backend)
    assert asked_labels(request, LABELS.values()) == {LABELS[S2], LABELS[S4]}
    for uri in (S1, S3, S5, S6, S7):
        assert LABELS[uri] not in request.user


async def test_ac1_the_pending_count_is_the_number_of_required_skills_waiting(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue)
    state = prepare_state(esco_catalogue)
    rows = [row for row in state["candidates"][0].rows if row.uri != S6]
    state["candidates"] = [assessment(ALFA, "A jelölt", rows=rows)]

    pack = _pack(await _prepare(rig, state))

    assert pack.pending_count == 1


async def test_ac1_the_second_uploaded_cv_is_b_and_its_draft_is_its_own(
    esco_catalogue: Catalogue,
) -> None:
    """Q118: the interview is about the named candidate, whatever else was uploaded."""
    rig = _rig(esco_catalogue)
    state = prepare_state(esco_catalogue, cv_ids=(ALFA, BETA), target=BETA)

    pack = _pack(await _prepare(rig, state))

    assert pack.candidate_alias == "B jelölt"
    assert pack.draft is not None
    assert (pack.draft.cv_id, pack.draft.draft_id) == (BETA, f"msg-1:{BETA}")


# --- AC-1: the wish for a day is checked by code ----------------------------------------------


async def test_ac1_a_day_the_model_proposes_but_the_message_does_not_say_is_dropped(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue)
    proposal = SchedulingConstraints(weekday="friday", part_of_day="afternoon", week="this_week")
    state = prepare_state(esco_catalogue, message=MESSAGE_NO_DAY, constraints=proposal)

    pack = _pack(await _prepare(rig, state))

    assert pack.day_confirmation is None
    assert [_local(slot.start) for slot in pack.slots] == [
        datetime(2026, 12, 15, 8, 0, tzinfo=BUDAPEST),
        datetime(2026, 12, 16, 8, 0, tzinfo=BUDAPEST),
        datetime(2026, 12, 17, 8, 0, tzinfo=BUDAPEST),
    ]


async def test_ac1_the_day_of_the_message_beats_a_different_day_of_the_model(
    esco_catalogue: Catalogue,
) -> None:
    """DESIGN 8.4: the model read "jövő hét kedd" as a Monday; the message wins."""
    rig = _rig(esco_catalogue)
    proposal = SchedulingConstraints(weekday="monday", part_of_day=None, week="next_week")
    state = prepare_state(esco_catalogue, constraints=proposal)

    pack = _pack(await _prepare(rig, state))

    assert {_local(slot.start).date() for slot in pack.slots} == {TUESDAY_22}
    assert pack.day_confirmation == CONFIRMATION


async def test_ac1_without_a_proposal_the_message_is_read_all_the_same(
    esco_catalogue: Catalogue,
) -> None:
    """A button starts the intent without a proposal (DESIGN 4.2)."""
    rig = _rig(esco_catalogue)
    state = prepare_state(esco_catalogue, constraints=None)

    pack = _pack(await _prepare(rig, state))

    assert {_local(slot.start).date() for slot in pack.slots} == {TUESDAY_22}
    assert pack.day_confirmation == CONFIRMATION


async def test_ac1_two_days_in_the_message_search_on_both(esco_catalogue: Catalogue) -> None:
    rig = _rig(esco_catalogue)
    message = "Szakácsot keresek az éttermembe, interjút szeretnék kedden vagy csütörtökön."
    state = prepare_state(esco_catalogue, message=message)

    pack = _pack(await _prepare(rig, state))

    assert {_local(slot.start).weekday() for slot in pack.slots} == {1, 3}
    assert pack.day_confirmation is not None


@pytest.mark.parametrize(
    "message",
    [
        "Szakácsot keresek az éttermembe, interjút szeretnék kedden este.",
        "Szakácsot keresek az éttermembe, interjút szeretnék este.",
    ],
    ids=["day-and-evening", "evening-only"],
)
async def test_ac1_what_could_not_be_used_is_said_in_the_confirmation(
    esco_catalogue: Catalogue, message: str
) -> None:
    """ "kedden este" still gives daytime times; the user must read why (T-32)."""
    rig = _rig(esco_catalogue)

    pack = _pack(await _prepare(rig, prepare_state(esco_catalogue, message=message)))

    assert pack.day_confirmation is not None
    assert "Ezt nem tudtam figyelembe venni" in pack.day_confirmation
    assert "este" in pack.day_confirmation
    assert pack.slots
    assert all(8 <= _local(slot.start).hour < 17 for slot in pack.slots)


async def test_ac1_the_search_starts_the_day_after_the_clock_of_the_deps(
    esco_catalogue: Catalogue,
) -> None:
    """The window comes from `deps.now`, not from the system clock."""
    clock = Clock(datetime(2026, 12, 21, 10, 0, tzinfo=BUDAPEST))
    rig = _rig(esco_catalogue, clock=clock)
    state = prepare_state(esco_catalogue, message=MESSAGE_NO_DAY)

    pack = _pack(await _prepare(rig, state))

    assert pack.slots
    assert min(_local(slot.start) for slot in pack.slots) >= datetime(
        2026, 12, 22, 0, 0, tzinfo=BUDAPEST
    )


# --- AC-1: the options of the user ------------------------------------------------------------


async def test_ac1_only_the_chosen_interviewers_count_and_only_they_are_in_the_letter(
    esco_catalogue: Catalogue,
) -> None:
    """The first and the third calendar are busy in the morning; the second is free."""
    calendars = (
        always_busy(OWNERS[0]),
        *free_calendars(OWNERS[1:2]),
        always_busy(OWNERS[2]),
    )
    rig = _rig(esco_catalogue, calendars=calendars)
    options = InterviewOptions(interviewers=(OWNERS[1],))

    pack = _pack(await _prepare(rig, prepare_state(esco_catalogue, options=options)))

    assert pack.slots
    assert {slot.participants for slot in pack.slots} == {(OWNERS[1],)}
    assert pack.draft is not None
    assert OWNERS[1] in pack.draft.body
    assert OWNERS[0] not in pack.draft.body
    assert OWNERS[2] not in pack.draft.body


async def test_ac1_without_a_choice_all_three_calendars_count(esco_catalogue: Catalogue) -> None:
    """One interviewer is never free: with all three there is no common time (AC-10)."""
    rig = _rig(esco_catalogue, calendars=(always_busy(OWNERS[0]), *free_calendars(OWNERS[1:])))

    pack = _pack(await _prepare(rig, prepare_state(esco_catalogue)))

    assert pack.slots == ()


async def test_ac1_the_duration_of_the_options_is_the_length_of_the_times(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue)
    options = InterviewOptions(duration_min=30)

    pack = _pack(await _prepare(rig, prepare_state(esco_catalogue, options=options)))

    assert pack.slots
    assert {slot.end - slot.start for slot in pack.slots} == {timedelta(minutes=30)}
    assert pack.draft is not None
    assert pack.draft.slot.end - pack.draft.slot.start == timedelta(minutes=30)


async def test_ac1_the_model_writes_for_the_highlighted_skills_the_rest_get_the_template(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue)
    options = InterviewOptions(highlighted=(S4,))

    pack = _pack(await _prepare(rig, prepare_state(esco_catalogue, options=options)))

    (request,) = question_requests(rig.backend)
    assert asked_labels(request, LABELS.values()) == {LABELS[S4]}
    sources = {question.skill_uri: question.source for question in pack.questions}
    assert sources == {S4: "llm", S2: "template"}


# --- AC-1: the model fails, the questions come from the template ------------------------------


async def test_ac1_an_unavailable_model_gives_template_questions_and_the_reason(
    esco_catalogue: Catalogue,
) -> None:
    backend = MockBackend({}, unavailable=True)
    rig = _rig(esco_catalogue, backend=backend)

    pack = _pack(await _prepare(rig, prepare_state(esco_catalogue)))

    assert pack.fallback_reason == "llm_unavailable"
    assert {question.skill_uri for question in pack.questions} == set(NOT_FOUND)
    assert {question.source for question in pack.questions} == {"template"}
    assert pack.draft is not None


async def test_ac1_an_invalid_answer_twice_gives_template_questions_after_one_repair(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue, llm={QUESTIONS: ["ez nem JSON", "ez sem"]})

    pack = _pack(await _prepare(rig, prepare_state(esco_catalogue)))

    assert pack.fallback_reason == "invalid_output"
    assert {question.source for question in pack.questions} == {"template"}
    assert len(question_requests(rig.backend)) == 2


async def test_ac1_a_question_about_a_protected_trait_is_replaced_by_the_template(
    esco_catalogue: Catalogue,
) -> None:
    """The node goes through the checks of T-32; it does not use the model's text as it is."""
    script = answer_by_name({LABELS[S2]: "Hány éves Ön?", LABELS[S4]: written(LABELS[S4])})
    rig = _rig(esco_catalogue, llm={QUESTIONS: script})

    pack = _pack(await _prepare(rig, prepare_state(esco_catalogue)))

    by_uri = {question.skill_uri: question for question in pack.questions}
    assert by_uri[S2].source == "template"
    assert "éves" not in by_uri[S2].question
    assert by_uri[S4].source == "llm"


async def test_ac1_neither_the_cv_text_nor_an_address_goes_to_the_model(
    esco_catalogue: Catalogue,
) -> None:
    """The prompt has skill names and the occupation; a CV line with an order stays out of it."""
    rig = _rig(esco_catalogue)
    state = prepare_state(esco_catalogue)
    state["masked_cvs"] = {
        ALFA: MaskedCv(
            cv_id=ALFA,
            lines={1: "# Önéletrajz", 2: INJECTION_LINE, 3: "Elérhetőség: [EMAIL_1]"},
            sha256="cd" * 32,
            injection_lines=(2,),
            pii_counts={"EMAIL": 1},
            char_count=80,
        )
    }

    await _prepare(rig, state)

    for request in rig.backend.calls:
        sent = "\n".join([request.system, request.user])
        assert INJECTION_LINE not in sent
        assert "[EMAIL" not in sent
        assert ADDRESSES[ALFA] not in sent


# --- AC-3: no CV ------------------------------------------------------------------------------


async def test_ac3_without_a_cv_the_questions_follow_the_required_skills_of_the_occupation(
    esco_catalogue: Catalogue,
) -> None:
    rig = _rig(esco_catalogue)
    state = prepare_state(esco_catalogue, cv_ids=(), target=None, candidates=())

    update = await _prepare(rig, state)

    pack = _pack(update)
    assert pack.candidate_alias == "jelölt"
    assert {question.skill_uri for question in pack.questions} == set(COOK_ESSENTIAL)
    assert pack.pending_count == 0
    assert len(question_requests(rig.backend)) == 1
    (request,) = rig.backend.calls
    assert len(asked_labels(request, LABELS.values())) == 5
    sources = sorted(question.source for question in pack.questions)
    assert sources == ["llm"] * 5 + ["template"]


async def test_ac3_without_a_cv_there_are_times_and_no_draft(esco_catalogue: Catalogue) -> None:
    """There is nobody to write to: no draft, so no approval (card, T-31 notes)."""
    rig = _rig(esco_catalogue)
    state = prepare_state(esco_catalogue, cv_ids=(), target=None, candidates=())

    pack = _pack(await _prepare(rig, state))

    assert pack.draft is None
    assert {_local(slot.start).date() for slot in pack.slots} == {TUESDAY_22}
    assert pack.day_confirmation == CONFIRMATION


# --- AC-9: no assessable candidate ------------------------------------------------------------


@pytest.mark.parametrize("status", ["llm_error", "unreadable"])
async def test_ac9_a_candidate_who_could_not_be_assessed_gets_no_question_and_no_draft(
    esco_catalogue: Catalogue, status: str
) -> None:
    rig = _rig(esco_catalogue)
    state = prepare_state(esco_catalogue, candidates=[assessment(ALFA, "A jelölt", status=status)])

    update = await _prepare(rig, state)

    assert rig.backend.calls == []
    pack = update.get("interview")
    assert pack is None or (pack.draft is None and pack.questions == ())
    (event,) = update["trace"]
    assert event.node == "prepare_interview"


# --- AC-10: no common time --------------------------------------------------------------------


async def test_ac10_without_a_common_time_there_is_no_draft(esco_catalogue: Catalogue) -> None:
    rig = _rig(esco_catalogue, calendars=[always_busy(owner) for owner in OWNERS])

    pack = _pack(await _prepare(rig, prepare_state(esco_catalogue)))

    assert pack.slots == ()
    assert pack.draft is None
    assert pack.candidate_alias == "A jelölt"


async def test_ac10_a_busy_day_is_not_replaced_by_another_one(esco_catalogue: Catalogue) -> None:
    """The user asked for Tuesday; a free Wednesday is no answer to that."""
    busy_on_tuesday = Calendar(owner=OWNERS[0], weekly=(WeeklyBand(1, time(8), time(17)),))
    rig = _rig(esco_catalogue, calendars=[busy_on_tuesday, *free_calendars(OWNERS[1:])])

    pack = _pack(await _prepare(rig, prepare_state(esco_catalogue)))

    assert pack.slots == ()
    assert pack.draft is None
