"""The routers of the main graph (T-05, AC-6 to AC-10).

The first test group is a table: one case per row of the table in DESIGN 4.3, in the order of
the document. `DOC_ROWS` copies the first two columns and the target of each row, and a test
reads the document to prove that the copy is still true. The tests after the table are the
negative cases a plausible wrong implementation would fail.
"""

import copy
import itertools
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pytest
from langgraph.types import Send
from support.graph_state import (
    COOK,
    SKILL_1,
    SKILL_2,
    SKILL_3,
    WAITER,
    confirmation,
    error,
    interview_pack,
    make_state,
    masked_cv,
    occupation,
    rag_result,
    unchecked_plan,
)

from esco_hr_agent.domain import (
    CandidateTask,
    ChatRequest,
    Clarification,
    Confirmation,
    ErrorEvent,
    InputStatus,
    candidate_alias,
)
from esco_hr_agent.graph.routers import (
    candidate_sends,
    has_fatal_error,
    route_after_approve,
    route_after_assess,
    route_after_guard,
    route_after_plan,
    route_after_prepare,
    route_after_resolve,
    route_after_select,
)
from esco_hr_agent.graph.state import AgentState

Router = Callable[[AgentState], str | list[Send]]
ROUTERS: dict[str, Router] = {
    "route_after_guard": route_after_guard,
    "route_after_plan": route_after_plan,
    "route_after_resolve": route_after_resolve,
    "route_after_select": route_after_select,
    "route_after_assess": route_after_assess,
    "route_after_prepare": route_after_prepare,
    "route_after_approve": route_after_approve,
}
ROUTER_OF_NODE = {
    "guard_input": "route_after_guard",
    "plan": "route_after_plan",
    "resolve_occupation": "route_after_resolve",
    "select_occupation": "route_after_select",
    "assess_candidate": "route_after_assess",
    "prepare_interview": "route_after_prepare",
    "approve_and_send": "route_after_approve",
}
CVS = ("cv-a", "cv-b")
#: the CV an interview is about when the message names the second candidate (Q118)
TARGET = "cv-b"
BLANKS = ["", " ", "\t\n", chr(0xA0)]  # none of them is a job title
JOB = "szakács"

# The table of DESIGN 4.3: (from, condition, first target), copied from the document.
DOC_ROWS: list[tuple[str, str, str]] = [
    (
        "`guard_input`",
        '`input_status == "rejected"` (üres, túl hosszú, túl sok CV, olvashatatlan fájl)',
        "compose_answer",
    ),
    ("`guard_input`", "egyébként", "plan"),
    ("bármelyik", "végzetes hiba (`errors` bármelyik eleme `fatal`)", "compose_answer"),
    ("`plan`", "`intent == out_of_scope`", "compose_answer"),
    (
        "`plan`",
        "a szándékhoz hiányzik a CV vagy a munkakör, "
        "vagy az interjúhoz több CV közül nincs megnevezve a jelölt",
        "compose_answer",
    ),
    (
        "`plan`",
        "`job_profile`, vagy `cv_match` / `interview_prep` új munkakörnévvel (`job_title`)",
        "resolve_occupation",
    ),
    (
        "`plan`",
        "`cv_match` vagy `interview_prep`, nincs új munkakörnév, de van `session_occupation_uri`",
        "select_occupation",
    ),
    (
        "`plan`",
        "`request.reselect` („módosítom”), bármelyik fenti szándéknál",
        "resolve_occupation",
    ),
    ("`plan`", "`cv_skills`", "assess_candidate"),
    (
        "`resolve_occupation`",
        '`occupation_rag.verdict == "insufficient"` (az újrapróbálás után is)',
        "compose_answer",
    ),
    ("`resolve_occupation`", "`exact` vagy `ambiguous`", "select_occupation"),
    (
        "`select_occupation`",
        "a felhasználó az „egyik sem” lehetőséget választotta",
        "compose_answer",
    ),
    ("`select_occupation`", "`job_profile`", "compose_answer"),
    ("`select_occupation`", "`cv_match` CV-vel", "assess_candidate"),
    ("`select_occupation`", "`interview_prep` CV-vel", "assess_candidate"),
    ("`select_occupation`", "`interview_prep` CV nélkül", "prepare_interview"),
    ("`assess_candidate`", "`interview_prep`", "prepare_interview"),
    ("`assess_candidate`", "egyébként", "compose_answer"),
    (
        "`prepare_interview`",
        "nincs értékelhető jelölt, vagy nincs közös időpont",
        "compose_answer",
    ),
    ("`prepare_interview`", "van piszkozat", "approve_and_send"),
    ("`approve_and_send`", "mindig (jóváhagyva, elutasítva)", "compose_answer"),
]


@dataclass(frozen=True)
class Fan:
    """An expected fan-out: one `Send` to `assess_candidate` per CV, in this order and mode."""

    mode: Literal["skills_only", "match"]
    cv_ids: tuple[str, ...]


@dataclass(frozen=True)
class Case:
    """One state of one router and the route it must take; `row` counts from 1 in DESIGN 4.3."""

    row: int
    name: str
    router: str
    state: AgentState
    expected: str | Fan


def _guard_state(
    status: Literal["ok", "rejected"], errors: Sequence[ErrorEvent] = ()
) -> AgentState:
    state = make_state(intent=None, errors=errors)
    state["input_status"] = InputStatus(status=status, reason="A bemenet üres.")
    return state


def _resolve_state(
    verdict: Literal["exact", "ambiguous", "insufficient"], errors: Sequence[ErrorEvent] = ()
) -> AgentState:
    state = make_state(intent="job_profile", job_title=JOB, errors=errors)
    state["occupation_rag"] = rag_result(verdict)
    return state


def _prepare_state(
    *, draft: bool, slots: bool = True, errors: Sequence[ErrorEvent] = ()
) -> AgentState:
    state = make_state(intent="interview_prep", cv_ids=CVS, selected=occupation(), errors=errors)
    state["interview"] = interview_pack(with_draft=draft, with_slots=slots)
    return state


def normal_routes(errors: Sequence[ErrorEvent] = ()) -> dict[str, tuple[AgentState, str]]:
    """For each router a state whose route is NOT `compose_answer`, and that route."""
    return {
        "route_after_guard": (_guard_state("ok", errors), "plan"),
        "route_after_plan": (
            make_state(intent="job_profile", job_title=JOB, errors=errors),
            "resolve_occupation",
        ),
        "route_after_resolve": (_resolve_state("exact", errors), "select_occupation"),
        "route_after_select": (
            make_state(intent="interview_prep", selected=occupation(), errors=errors),
            "prepare_interview",
        ),
        "route_after_assess": (
            make_state(
                intent="interview_prep",
                cv_ids=CVS,
                selected=occupation(),
                errors=errors,
                target=TARGET,
            ),
            "prepare_interview",
        ),
        "route_after_prepare": (_prepare_state(draft=True, errors=errors), "approve_and_send"),
        "route_after_approve": (_prepare_state(draft=True, errors=errors), "compose_answer"),
    }


FATAL = error(fatal=True)
NOTE = error(fatal=False)

CASES: list[Case] = [
    # 1-2: guard_input
    Case(1, "rejected", "route_after_guard", _guard_state("rejected"), "compose_answer"),
    Case(2, "ok", "route_after_guard", _guard_state("ok"), "plan"),
    # 3: a fatal error, in the middle of the list, stops every router
    *[
        Case(3, router, router, state, "compose_answer")
        for router, (state, _) in normal_routes([NOTE, FATAL, NOTE]).items()
    ],
    # 4: out of scope
    Case(
        4,
        "out_of_scope",
        "route_after_plan",
        make_state(intent="out_of_scope", job_title=JOB, cv_ids=CVS, session_uri=COOK),
        "compose_answer",
    ),
    # 5: a CV or the job is missing
    Case(
        5,
        "cv_match-no-cv-title",
        "route_after_plan",
        make_state(intent="cv_match", job_title=JOB),
        "compose_answer",
    ),
    Case(
        5,
        "cv_match-no-cv-session",
        "route_after_plan",
        make_state(intent="cv_match", session_uri=COOK),
        "compose_answer",
    ),
    Case(
        5, "cv_skills-no-cv", "route_after_plan", make_state(intent="cv_skills"), "compose_answer"
    ),
    Case(
        5,
        "cv_match-no-job",
        "route_after_plan",
        make_state(intent="cv_match", cv_ids=CVS),
        "compose_answer",
    ),
    Case(
        5,
        "interview_prep-no-job-with-cv",
        "route_after_plan",
        make_state(intent="interview_prep", cv_ids=CVS),
        "compose_answer",
    ),
    Case(
        5,
        "interview_prep-no-job-no-cv",
        "route_after_plan",
        make_state(intent="interview_prep"),
        "compose_answer",
    ),
    # Q118: with several CVs the interview needs the named candidate, else the answer asks
    Case(
        5,
        "interview_prep-several-cvs-no-name-new-title",
        "route_after_plan",
        make_state(intent="interview_prep", job_title=JOB, cv_ids=CVS),
        "compose_answer",
    ),
    Case(
        5,
        "interview_prep-several-cvs-no-name-session",
        "route_after_plan",
        make_state(intent="interview_prep", cv_ids=CVS, session_uri=COOK),
        "compose_answer",
    ),
    Case(
        5,
        "interview_prep-several-cvs-no-name-reselect",
        "route_after_plan",
        make_state(intent="interview_prep", job_title=JOB, cv_ids=CVS, reselect=True),
        "compose_answer",
    ),
    # 6: a new search
    Case(
        6, "job_profile", "route_after_plan", make_state(intent="job_profile"), "resolve_occupation"
    ),
    Case(
        6,
        "job_profile-cv-session",
        "route_after_plan",
        make_state(intent="job_profile", cv_ids=CVS, session_uri=COOK),
        "resolve_occupation",
    ),
    Case(
        6,
        "cv_match-new-title",
        "route_after_plan",
        make_state(intent="cv_match", job_title=JOB, cv_ids=CVS),
        "resolve_occupation",
    ),
    Case(
        6,
        "interview_prep-new-title-no-cv",
        "route_after_plan",
        make_state(intent="interview_prep", job_title=JOB),
        "resolve_occupation",
    ),
    Case(
        6,
        "new-title-beats-session",
        "route_after_plan",
        make_state(intent="cv_match", job_title=JOB, cv_ids=CVS, session_uri=COOK),
        "resolve_occupation",
    ),
    Case(
        6,
        "interview_prep-new-title-named-candidate",
        "route_after_plan",
        make_state(intent="interview_prep", job_title=JOB, cv_ids=CVS, target=TARGET),
        "resolve_occupation",
    ),
    Case(
        6,
        "interview_prep-new-title-one-cv",
        "route_after_plan",
        make_state(intent="interview_prep", job_title=JOB, cv_ids=("cv-a",), target="cv-a"),
        "resolve_occupation",
    ),
    # 7: the earlier choice lives
    Case(
        7,
        "cv_match-session",
        "route_after_plan",
        make_state(intent="cv_match", cv_ids=CVS, session_uri=COOK),
        "select_occupation",
    ),
    Case(
        7,
        "interview_prep-session-cv",
        "route_after_plan",
        make_state(intent="interview_prep", cv_ids=CVS, session_uri=COOK, target=TARGET),
        "select_occupation",
    ),
    Case(
        7,
        "interview_prep-session-no-cv",
        "route_after_plan",
        make_state(intent="interview_prep", session_uri=COOK),
        "select_occupation",
    ),
    Case(
        7,
        "interview_prep-session-one-cv",
        "route_after_plan",
        make_state(intent="interview_prep", cv_ids=("cv-a",), session_uri=COOK, target="cv-a"),
        "select_occupation",
    ),
    # 8: "módosítom"
    Case(
        8,
        "job_profile",
        "route_after_plan",
        make_state(intent="job_profile", reselect=True),
        "resolve_occupation",
    ),
    Case(
        8,
        "cv_match-session",
        "route_after_plan",
        make_state(intent="cv_match", cv_ids=CVS, session_uri=COOK, reselect=True),
        "resolve_occupation",
    ),
    Case(
        8,
        "interview_prep-session",
        "route_after_plan",
        make_state(intent="interview_prep", session_uri=COOK, reselect=True),
        "resolve_occupation",
    ),
    Case(
        8,
        "interview_prep-session-named-candidate",
        "route_after_plan",
        make_state(
            intent="interview_prep", cv_ids=CVS, session_uri=COOK, reselect=True, target=TARGET
        ),
        "resolve_occupation",
    ),
    Case(
        8,
        "cv_match-title",
        "route_after_plan",
        make_state(intent="cv_match", job_title=JOB, cv_ids=CVS, reselect=True),
        "resolve_occupation",
    ),
    # 9: skills of the CVs only
    Case(
        9,
        "cv_skills",
        "route_after_plan",
        make_state(intent="cv_skills", cv_ids=CVS),
        Fan("skills_only", CVS),
    ),
    # 10-11: resolve_occupation
    Case(
        10, "insufficient", "route_after_resolve", _resolve_state("insufficient"), "compose_answer"
    ),
    Case(11, "exact", "route_after_resolve", _resolve_state("exact"), "select_occupation"),
    Case(11, "ambiguous", "route_after_resolve", _resolve_state("ambiguous"), "select_occupation"),
    # 12-16: select_occupation
    Case(
        12,
        "none-of-these",
        "route_after_select",
        make_state(intent="cv_match", cv_ids=CVS),
        "compose_answer",
    ),
    Case(
        13,
        "job_profile",
        "route_after_select",
        make_state(intent="job_profile", cv_ids=CVS, selected=occupation()),
        "compose_answer",
    ),
    Case(
        14,
        "cv_match",
        "route_after_select",
        make_state(intent="cv_match", cv_ids=CVS, selected=occupation()),
        Fan("match", CVS),
    ),
    Case(
        15,
        "interview_prep-named-candidate",
        "route_after_select",
        make_state(intent="interview_prep", cv_ids=CVS, selected=occupation(), target=TARGET),
        Fan("match", (TARGET,)),
    ),
    Case(
        15,
        "interview_prep-one-cv",
        "route_after_select",
        make_state(intent="interview_prep", cv_ids=("cv-a",), selected=occupation(), target="cv-a"),
        Fan("match", ("cv-a",)),
    ),
    Case(
        16,
        "interview_prep-no-cv",
        "route_after_select",
        make_state(intent="interview_prep", selected=occupation()),
        "prepare_interview",
    ),
    # 17-18: assess_candidate
    Case(
        17,
        "interview_prep",
        "route_after_assess",
        make_state(intent="interview_prep", cv_ids=CVS, selected=occupation()),
        "prepare_interview",
    ),
    Case(
        18,
        "cv_match",
        "route_after_assess",
        make_state(intent="cv_match", cv_ids=CVS, selected=occupation()),
        "compose_answer",
    ),
    Case(
        18,
        "cv_skills",
        "route_after_assess",
        make_state(intent="cv_skills", cv_ids=CVS),
        "compose_answer",
    ),
    # 19-20: prepare_interview
    Case(
        19,
        "no-draft-no-time",
        "route_after_prepare",
        _prepare_state(draft=False, slots=False),
        "compose_answer",
    ),
    Case(
        19,
        "no-draft-with-slots",
        "route_after_prepare",
        _prepare_state(draft=False, slots=True),
        "compose_answer",
    ),
    Case(
        19,
        "no-interview-at-all",
        "route_after_prepare",
        make_state(intent="interview_prep", cv_ids=CVS, selected=occupation()),
        "compose_answer",
    ),
    Case(20, "draft", "route_after_prepare", _prepare_state(draft=True), "approve_and_send"),
    # 21: approve_and_send
    Case(21, "with-draft", "route_after_approve", _prepare_state(draft=True), "compose_answer"),
    Case(
        21,
        "nothing-else",
        "route_after_approve",
        make_state(intent=None),
        "compose_answer",
    ),
]


# --- AC-6: the table ------------------------------------------------------------------------


def _doc_rows(design: str) -> list[tuple[str, str, str]]:
    """The rows of the table in section 4.3 of the document: from, condition, first target."""
    lines = design.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("### 4.3"))
    end = next(i for i, line in enumerate(lines) if line.startswith("### 4.4"))
    rows: list[tuple[str, str, str]] = []
    for line in lines[start:end]:
        if not line.startswith("| ") or line.startswith(("| Honnan", "|---")):
            continue
        source, condition, target = (cell.strip() for cell in line.strip().strip("|").split("|"))
        rows.append((source, condition, target.split("`")[1] if "`" in target else target))
    return rows


def test_the_copy_of_the_table_is_the_table_of_the_design(repo_root: Path) -> None:
    """AC-6: a reader compares `DOC_ROWS` with DESIGN 4.3; this test proves they are the same."""
    design = (repo_root / "docs" / "DESIGN.md").read_text(encoding="utf-8")

    assert _doc_rows(design) == DOC_ROWS


def test_every_row_of_the_table_has_a_case() -> None:
    assert {case.row for case in CASES} == set(range(1, len(DOC_ROWS) + 1))


def test_every_case_agrees_with_the_row_it_claims() -> None:
    """The case is for the router of the row's node and expects the row's target."""
    for case in CASES:
        source, _, target = DOC_ROWS[case.row - 1]
        if source != "bármelyik":
            assert ROUTER_OF_NODE[source.strip("`")] == case.router, case
        expected = "assess_candidate" if isinstance(case.expected, Fan) else case.expected
        assert expected == target, case


@pytest.mark.parametrize("case", CASES, ids=lambda case: f"row{case.row:02d}-{case.name}")
def test_the_route_of_every_row_of_design_4_3(case: Case) -> None:
    """AC-6, AC-7, AC-8, AC-9: each row, and the router does not touch the state."""
    before = copy.deepcopy(case.state)

    result = ROUTERS[case.router](case.state)

    assert case.state == before
    if isinstance(case.expected, str):
        assert result == case.expected
    else:
        assert isinstance(result, list)
        assert [send.node for send in result] == ["assess_candidate"] * len(case.expected.cv_ids)
        tasks = [send.arg for send in result]
        assert all(isinstance(task, CandidateTask) for task in tasks)
        assert [task.cv_id for task in tasks] == list(case.expected.cv_ids)
        assert {task.mode for task in tasks} == {case.expected.mode}


# --- AC-7: a fatal error --------------------------------------------------------------------


@pytest.mark.parametrize("router", ROUTERS)
@pytest.mark.parametrize(
    "errors",
    [
        [FATAL],
        [FATAL, NOTE, NOTE],
        [NOTE, FATAL, NOTE],
        [NOTE, NOTE, FATAL],
        [FATAL, FATAL],
    ],
    ids=["only", "first", "middle", "last", "two"],
)
def test_a_fatal_error_anywhere_in_the_list_stops_every_router(
    router: str, errors: list[ErrorEvent]
) -> None:
    state, _ = normal_routes(errors)[router]

    assert ROUTERS[router](state) == "compose_answer"


def test_a_fatal_error_replaces_even_a_fan_out_with_the_safe_route() -> None:
    state = make_state(intent="cv_skills", cv_ids=CVS, errors=[NOTE, FATAL])

    assert route_after_plan(state) == "compose_answer"
    state = make_state(intent="cv_match", cv_ids=CVS, selected=occupation(), errors=[FATAL, NOTE])
    assert route_after_select(state) == "compose_answer"


@pytest.mark.parametrize("router", ROUTERS)
@pytest.mark.parametrize("count", [1, 3])
def test_non_fatal_errors_stop_no_router(router: str, count: int) -> None:
    state, expected = normal_routes([NOTE] * count)[router]

    assert ROUTERS[router](state) == expected


def test_has_fatal_error_looks_at_every_element() -> None:
    assert has_fatal_error(make_state()) is False
    assert has_fatal_error(make_state(errors=[NOTE, NOTE])) is False
    assert has_fatal_error(make_state(errors=[FATAL])) is True
    assert has_fatal_error(make_state(errors=[NOTE, FATAL, NOTE])) is True
    assert has_fatal_error(make_state(errors=[NOTE, NOTE, FATAL])) is True
    state = make_state()
    state["errors"] = []
    assert has_fatal_error(state) is False


# --- AC-7: the plan ------------------------------------------------------------------------


def test_a_missing_plan_goes_to_the_answer() -> None:
    state = make_state(intent=None, cv_ids=CVS, session_uri=COOK)

    assert route_after_plan(state) == "compose_answer"


def test_a_job_profile_needs_no_cv_and_no_job_title() -> None:
    """The search text of a job profile is the whole masked message (DESIGN 4.2)."""
    assert route_after_plan(make_state(intent="job_profile")) == "resolve_occupation"
    assert (
        route_after_plan(make_state(intent="job_profile", job_title=None)) == "resolve_occupation"
    )


def test_an_interview_without_a_cv_is_valid_and_a_cv_match_without_a_cv_is_not() -> None:
    """The interview asks about the essential skills of the occupation, a match needs a CV."""
    interview_new = make_state(intent="interview_prep", job_title=JOB)
    interview_old = make_state(intent="interview_prep", session_uri=COOK)
    match_new = make_state(intent="cv_match", job_title=JOB)
    match_old = make_state(intent="cv_match", session_uri=COOK)

    assert route_after_plan(interview_new) == "resolve_occupation"
    assert route_after_plan(interview_old) == "select_occupation"
    assert route_after_plan(match_new) == "compose_answer"
    assert route_after_plan(match_old) == "compose_answer"


def test_a_cv_skills_run_needs_no_job_and_ignores_the_session_and_the_title() -> None:
    state = make_state(
        intent="cv_skills",
        job_title=JOB,
        cv_ids=CVS,
        session_uri=COOK,
        selected=occupation(),
        confirmations=[confirmation("cv-a")],
    )

    result = route_after_plan(state)

    assert result == [
        Send(
            "assess_candidate",
            CandidateTask(
                cv_id=cv_id,
                alias=candidate_alias(position),
                cv=masked_cv(cv_id),
                mode="skills_only",
            ),
        )
        for position, cv_id in enumerate(CVS)
    ]


# --- AC-8: the session choice, the new title and "módosítom" ---------------------------------


@pytest.mark.parametrize("title", BLANKS)
@pytest.mark.parametrize("intent", ["cv_match", "interview_prep"])
def test_a_blank_job_title_is_not_a_new_job_title_and_keeps_the_session_choice(
    intent: str, title: str
) -> None:
    state = make_state(intent=intent, job_title=title, cv_ids=CVS, session_uri=COOK, target=TARGET)

    assert route_after_plan(state) == "select_occupation"


@pytest.mark.parametrize("title", BLANKS)
@pytest.mark.parametrize("intent", ["cv_match", "interview_prep"])
def test_a_blank_job_title_without_a_session_choice_means_the_job_is_missing(
    intent: str, title: str
) -> None:
    state = make_state(intent=intent, job_title=title, cv_ids=CVS)

    assert route_after_plan(state) == "compose_answer"


@pytest.mark.parametrize("title", ["", "  "])
def test_a_job_profile_does_not_need_a_title_at_all(title: str) -> None:
    assert (
        route_after_plan(make_state(intent="job_profile", job_title=title)) == "resolve_occupation"
    )


def test_a_job_title_with_spaces_around_it_is_a_title() -> None:
    state = make_state(
        intent="cv_match", job_title="  szakács ", cv_ids=CVS, session_uri=COOK, target=TARGET
    )

    assert route_after_plan(state) == "resolve_occupation"


@pytest.mark.parametrize("intent", ["cv_match", "interview_prep"])
def test_a_new_title_beats_the_stored_choice(intent: str) -> None:
    with_both = make_state(
        intent=intent, job_title=JOB, cv_ids=CVS, session_uri=COOK, target=TARGET
    )
    session_only = make_state(intent=intent, cv_ids=CVS, session_uri=COOK, target=TARGET)

    assert route_after_plan(with_both) == "resolve_occupation"
    assert route_after_plan(session_only) == "select_occupation"


RESELECT_CASES = [
    (intent, session, with_cv, title)
    for intent, session, with_cv, title in itertools.product(
        ["job_profile", "cv_match", "interview_prep"],
        [None, COOK],
        [False, True],
        [None, JOB],
    )
    # a cv_match needs a CV; the two others only the job (a title or the stored choice)
    if (intent != "cv_match" or with_cv) and (intent == "job_profile" or session or title)
]


@pytest.mark.parametrize(("intent", "session", "with_cv", "title"), RESELECT_CASES)
def test_reselect_sends_all_three_intents_to_a_new_search(
    intent: str, session: str | None, with_cv: bool, title: str | None
) -> None:
    state = make_state(
        intent=intent,
        job_title=title,
        cv_ids=CVS if with_cv else (),
        session_uri=session,
        reselect=True,
        target=TARGET if with_cv and intent == "interview_prep" else None,
    )

    assert route_after_plan(state) == "resolve_occupation"


@pytest.mark.parametrize(("intent", "session", "with_cv", "title"), RESELECT_CASES)
def test_without_reselect_the_same_states_follow_the_title_and_the_session(
    intent: str, session: str | None, with_cv: bool, title: str | None
) -> None:
    state = make_state(
        intent=intent,
        job_title=title,
        cv_ids=CVS if with_cv else (),
        session_uri=session,
        target=TARGET if with_cv and intent == "interview_prep" else None,
    )

    expected = "resolve_occupation" if intent == "job_profile" or title else "select_occupation"
    assert route_after_plan(state) == expected


@pytest.mark.parametrize("session", [None, COOK])
@pytest.mark.parametrize("title", [None, JOB])
def test_missing_cvs_still_win_over_reselect_for_a_cv_match(
    session: str | None, title: str | None
) -> None:
    state = make_state(intent="cv_match", job_title=title, session_uri=session, reselect=True)

    assert route_after_plan(state) == "compose_answer"


@pytest.mark.parametrize("intent", ["cv_match", "interview_prep"])
def test_a_missing_job_still_wins_over_reselect(intent: str) -> None:
    """Without a title and without an earlier choice there is nothing to choose again."""
    state = make_state(intent=intent, cv_ids=CVS, reselect=True)

    assert route_after_plan(state) == "compose_answer"


def test_reselect_does_not_touch_cv_skills_and_out_of_scope() -> None:
    skills = make_state(intent="cv_skills", cv_ids=CVS, session_uri=COOK, reselect=True)
    scope = make_state(
        intent="out_of_scope", job_title=JOB, cv_ids=CVS, session_uri=COOK, reselect=True
    )

    fan = route_after_plan(skills)

    assert isinstance(fan, list)
    assert [send.node for send in fan] == ["assess_candidate", "assess_candidate"]
    assert route_after_plan(scope) == "compose_answer"


# --- AC-9: select, assess, prepare, approve ----------------------------------------------------


@pytest.mark.parametrize(
    "intent", ["job_profile", "cv_match", "cv_skills", "interview_prep", "out_of_scope"]
)
@pytest.mark.parametrize("with_cvs", [False, True])
def test_none_of_these_goes_to_the_answer_for_every_intent(intent: str, with_cvs: bool) -> None:
    """No `selected_occupation` (the user chose "egyik sem"): nothing runs on."""
    state = make_state(intent=intent, cv_ids=CVS if with_cvs else ())

    assert route_after_select(state) == "compose_answer"

    state["selected_occupation"] = None
    assert route_after_select(state) == "compose_answer"

    state.pop("selected_occupation")
    state["clarification"] = Clarification(question="Melyik?", options=(), choice="none")
    assert route_after_select(state) == "compose_answer"


def test_select_sends_each_cv_with_the_occupation_and_only_its_own_confirmations() -> None:
    """AC-6, AC-9: the whole task is compared, so nothing of another candidate may be in it."""
    other_mode = Confirmation(
        cv_id="cv-a", occupation_uri=COOK, skill_uri=SKILL_3, decision="has_not", line=None
    )
    confirmations = [
        confirmation("cv-a", COOK, SKILL_1),
        confirmation("cv-a", WAITER, SKILL_1),  # another occupation
        confirmation("cv-b", COOK, SKILL_2),
        confirmation("cv-c", COOK, SKILL_1),  # a CV that is not in the request
        confirmation("cv-a", COOK, SKILL_2, line=None),
        other_mode,
    ]
    state = make_state(
        intent="cv_match",
        cv_ids=("cv-b", "cv-a"),
        selected=occupation(),
        confirmations=confirmations,
    )

    result = route_after_select(state)

    assert result == [
        Send(
            "assess_candidate",
            CandidateTask(
                cv_id="cv-b",
                alias="A jelölt",
                cv=masked_cv("cv-b"),
                mode="match",
                occupation=occupation(),
                confirmations=(confirmations[2],),
            ),
        ),
        Send(
            "assess_candidate",
            CandidateTask(
                cv_id="cv-a",
                alias="B jelölt",
                cv=masked_cv("cv-a"),
                mode="match",
                occupation=occupation(),
                confirmations=(confirmations[0], confirmations[4], other_mode),
            ),
        ),
    ]


def test_select_in_an_interview_sends_only_the_named_candidate_in_match_mode() -> None:
    """Q118: one interview is about one candidate; the other CV is never read."""
    state = make_state(intent="interview_prep", cv_ids=CVS, selected=occupation(), target=TARGET)

    result = route_after_select(state)

    assert isinstance(result, list)
    assert [send.node for send in result] == ["assess_candidate"]
    (task,) = [send.arg for send in result]
    assert (task.cv_id, task.mode) == (TARGET, "match")
    assert task.occupation == occupation()


@pytest.mark.parametrize("target", [None, "cv-unknown"])
def test_an_interview_without_a_valid_candidate_never_fans_out(target: str | None) -> None:
    """Fail closed: the `plan` node asks first, so this state is a bug and must read no CV."""
    state = make_state(intent="interview_prep", cv_ids=CVS, selected=occupation(), target=target)

    assert route_after_select(state) == "compose_answer"


def test_the_alias_of_the_named_candidate_follows_the_upload_order() -> None:
    """Q118: "B jelölt" is the second upload, also when it is the only one that runs."""
    state = make_state(
        intent="interview_prep",
        cv_ids=("cv-c", "cv-a", "cv-b"),
        selected=occupation(),
        target="cv-a",
    )

    result = route_after_select(state)

    assert isinstance(result, list)
    assert [(send.arg.cv_id, send.arg.alias) for send in result] == [("cv-a", "B jelölt")]


def test_the_named_candidate_gets_only_her_own_confirmations() -> None:
    mine = confirmation("cv-b", COOK, SKILL_1)
    other = confirmation("cv-a", COOK, SKILL_1)
    state = make_state(
        intent="interview_prep",
        cv_ids=CVS,
        selected=occupation(),
        target=TARGET,
        confirmations=[other, mine],
    )

    result = route_after_select(state)

    assert isinstance(result, list)
    assert [send.arg.confirmations for send in result] == [(mine,)]


@pytest.mark.parametrize("with_title", [True, False])
def test_several_cvs_and_no_named_candidate_never_start_a_search(with_title: bool) -> None:
    """Q118 / DESIGN 4.3 row 5: the answer asks, and nothing runs on a CV that is not needed."""
    state = make_state(
        intent="interview_prep",
        job_title=JOB if with_title else None,
        cv_ids=("cv-a", "cv-b", "cv-c"),
        session_uri=None if with_title else COOK,
    )

    assert route_after_plan(state) == "compose_answer"


def test_the_name_is_not_needed_for_a_cv_match_or_without_a_cv() -> None:
    """Only an interview with several CVs asks who it is about."""
    assert (
        route_after_plan(make_state(intent="cv_match", job_title=JOB, cv_ids=CVS))
        == "resolve_occupation"
    )
    assert route_after_plan(make_state(intent="interview_prep", job_title=JOB)) == (
        "resolve_occupation"
    )


def test_select_for_a_cv_match_without_any_cv_does_not_fan_out_into_nothing() -> None:
    """An empty fan-out would end the run without an answer."""
    state = make_state(intent="cv_match", selected=occupation())

    assert route_after_select(state) == "compose_answer"


@pytest.mark.parametrize("route", [route_after_plan, route_after_select])
def test_a_cv_without_a_masked_text_is_an_error_not_a_vanished_candidate(
    route: Router,
) -> None:
    """AC-6: the guard has rejected such a request before; if it still arrives, it is loud."""
    plan_state = make_state(intent="cv_skills", cv_ids=CVS, with_masked_cvs=False)
    select_state = make_state(
        intent="cv_match", cv_ids=CVS, selected=occupation(), with_masked_cvs=False
    )
    state = plan_state if route is route_after_plan else select_state

    with pytest.raises(KeyError):
        route(state)


# --- the other routers: guard, resolve, assess, prepare, approve ------------------------------


@pytest.mark.parametrize("intent", ["interview_prep"])
def test_assess_goes_on_to_the_interview_only_for_interview_prep(intent: str) -> None:
    for other in ["job_profile", "cv_match", "cv_skills", "out_of_scope"]:
        assert route_after_assess(make_state(intent=other, cv_ids=CVS)) == "compose_answer"
    assert route_after_assess(make_state(intent=intent, cv_ids=CVS)) == "prepare_interview"


def test_prepare_needs_the_draft_itself_not_just_an_interview() -> None:
    questions_only = _prepare_state(draft=False, slots=True)

    assert route_after_prepare(questions_only) == "compose_answer"
    assert route_after_prepare(_prepare_state(draft=True, slots=True)) == "approve_and_send"


def test_approve_always_goes_to_the_answer() -> None:
    state = _prepare_state(draft=True)

    assert route_after_approve(state) == "compose_answer"
    state["errors"] = [NOTE]
    assert route_after_approve(state) == "compose_answer"


def test_a_missing_or_none_search_result_is_not_a_reliable_match() -> None:
    """Failing closed means the answer, never a selection."""
    state = make_state(intent="job_profile", job_title=JOB)

    assert route_after_resolve(state) == "compose_answer"
    state["occupation_rag"] = None
    assert route_after_resolve(state) == "compose_answer"


# --- AC-10: a label outside the allowed set ---------------------------------------------------

BAD_LABELS = ["delete_all", "", "JOB_PROFILE", "job_profile ", "cv_match; drop", None, 7]


@pytest.mark.parametrize("label", BAD_LABELS)
def test_route_after_plan_does_not_run_on_a_forbidden_label(label: object) -> None:
    state = make_state(
        plan=unchecked_plan(label),
        cv_ids=CVS,
        session_uri=COOK,
        selected=occupation(),
    )

    assert route_after_plan(state) == "compose_answer"


@pytest.mark.parametrize("label", BAD_LABELS)
def test_route_after_select_does_not_run_on_a_forbidden_label(label: object) -> None:
    state = make_state(plan=unchecked_plan(label), cv_ids=CVS, selected=occupation())

    assert route_after_select(state) == "compose_answer"


@pytest.mark.parametrize("label", BAD_LABELS)
def test_route_after_assess_does_not_run_on_a_forbidden_label(label: object) -> None:
    state = make_state(plan=unchecked_plan(label), cv_ids=CVS, selected=occupation())

    assert route_after_assess(state) == "compose_answer"


# --- the state is thin: only the request ------------------------------------------------------


@pytest.mark.parametrize("router", ROUTERS)
def test_a_state_with_only_the_request_never_raises(router: str) -> None:
    state: AgentState = {"request": ChatRequest(message_ref="msg-1")}

    result = ROUTERS[router](state)

    assert result == "compose_answer"  # also after the guard: no status means no check was made
    assert state == {"request": ChatRequest(message_ref="msg-1")}
    assert has_fatal_error(state) is False


# --- candidate_sends --------------------------------------------------------------------------


def _send(
    cv_id: str,
    position: int,
    mode: Literal["skills_only", "match"],
    *,
    with_occupation: bool = False,
    confirmations: tuple[Confirmation, ...] = (),
) -> Send:
    return Send(
        "assess_candidate",
        CandidateTask(
            cv_id=cv_id,
            alias=candidate_alias(position),
            cv=masked_cv(cv_id),
            mode=mode,
            occupation=occupation() if with_occupation else None,
            confirmations=confirmations,
        ),
    )


def test_one_send_per_cv_in_upload_order_and_not_in_alphabetical_order() -> None:
    state = make_state(intent="cv_skills", cv_ids=("cv-c", "cv-a", "cv-b"))

    result = candidate_sends(state, "skills_only")

    assert result == [
        _send("cv-c", 0, "skills_only"),
        _send("cv-a", 1, "skills_only"),
        _send("cv-b", 2, "skills_only"),
    ]
    assert all(isinstance(send, Send) for send in result)


def test_a_repeated_cv_id_is_sent_once_in_the_place_of_its_first_appearance() -> None:
    """The alias counts the distinct CVs, so there is no gap in the letters."""
    state = make_state(intent="cv_skills", cv_ids=("cv-a", "cv-b", "cv-a", "cv-c", "cv-b"))

    result = candidate_sends(state, "skills_only")

    tasks = [send.arg for send in result]
    assert [task.cv_id for task in tasks] == ["cv-a", "cv-b", "cv-c"]
    assert [task.alias for task in tasks] == ["A jelölt", "B jelölt", "C jelölt"]


def test_match_mode_keeps_only_the_confirmations_of_that_cv_and_that_occupation() -> None:
    mine = confirmation("cv-a", COOK, SKILL_1)
    mine_too = confirmation("cv-a", COOK, SKILL_2, line=None)
    hers = confirmation("cv-b", COOK, SKILL_1)
    other_occupation = confirmation("cv-a", WAITER, SKILL_1)
    stranger = confirmation("cv-z", COOK, SKILL_1)
    state = make_state(
        intent="cv_match",
        cv_ids=("cv-a", "cv-b", "cv-d"),
        selected=occupation(COOK),
        confirmations=[hers, other_occupation, mine, stranger, mine_too],
    )

    result = candidate_sends(state, "match")

    assert result == [
        _send("cv-a", 0, "match", with_occupation=True, confirmations=(mine, mine_too)),
        _send("cv-b", 1, "match", with_occupation=True, confirmations=(hers,)),
        _send("cv-d", 2, "match", with_occupation=True, confirmations=()),
    ]


def test_skills_only_mode_has_no_occupation_and_no_confirmations() -> None:
    state = make_state(
        intent="cv_skills",
        cv_ids=CVS,
        selected=occupation(),
        confirmations=[confirmation("cv-a"), confirmation("cv-b")],
    )

    result = candidate_sends(state, "skills_only")

    assert result == [_send("cv-a", 0, "skills_only"), _send("cv-b", 1, "skills_only")]
    assert all(send.arg.occupation is None for send in result)
    assert all(send.arg.confirmations == () for send in result)


def test_match_mode_without_a_chosen_occupation_is_an_error() -> None:
    state = make_state(intent="cv_match", cv_ids=CVS)

    with pytest.raises(ValueError, match="selected_occupation"):
        candidate_sends(state, "match")


def test_no_cv_means_no_send() -> None:
    assert candidate_sends(make_state(intent="cv_skills"), "skills_only") == []


@pytest.mark.parametrize("mode", ["skills_only", "match"])
@pytest.mark.parametrize("masked", ["absent", "empty", "partial"])
def test_a_cv_without_a_masked_text_is_a_key_error(
    mode: Literal["skills_only", "match"], masked: str
) -> None:
    """AC-6: a candidate must not disappear silently."""
    state = make_state(intent="cv_match", cv_ids=CVS, selected=occupation(), with_masked_cvs=False)
    if masked == "empty":
        state["masked_cvs"] = {}
    elif masked == "partial":
        state["masked_cvs"] = {"cv-a": masked_cv("cv-a")}

    with pytest.raises(KeyError):
        candidate_sends(state, mode)


def test_candidate_sends_does_not_modify_the_state() -> None:
    state = make_state(
        intent="cv_match",
        cv_ids=CVS,
        selected=occupation(),
        confirmations=[confirmation("cv-a")],
    )
    before = copy.deepcopy(state)

    candidate_sends(state, "match")
    candidate_sends(state, "skills_only")

    assert state == before
