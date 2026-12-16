"""T-40 AC-1 to AC-5, AC-10, AC-11: the client, the clarification, the confirmations, the record.

The client runs against the real app of the API tests (mini ESCO world, scripted mock LLM) through
the same `ApiClient` as the UI. The questions are made up over the mini catalogue; no text of the
eval set is copied here.
"""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from api.api_rig import World, build_world
from api.run_rig import calm, plans_for, scripted
from eval_rig import (
    ASK_MESSAGE,
    MONDAY,
    NOT_OFFERED,
    THURSDAY,
    Recorder,
    api_over,
    eval_client,
    fixed_profile,
    interview_question,
    job_question,
    kitchen_cvs,
    kitchen_gold,
    scope_question,
    settings_for,
    tools_for,
)
from support.assess import EXACT_S1, S1, S3, S6, case_of
from support.esco import COOK, WAITER

from esco_hr_agent.config import Settings
from esco_hr_agent.evaluation import cli
from esco_hr_agent.evaluation.client import EvalClient
from esco_hr_agent.evaluation.questions import Question, QuestionSetError, load_questions
from esco_hr_agent.evaluation.records import (
    CONFIRMATION_POLICY,
    NOT_A_MEASUREMENT,
    InterviewGate,
    read_result,
    read_run,
)
from esco_hr_agent.evaluation.runner import (
    EXIT_OK,
    EvalConfig,
    estimate_seconds,
    parse_categories,
    run_eval,
    skip_reason,
)
from esco_hr_agent.ui.errors import ApiError


@pytest.fixture
def world(tmp_path: Path) -> World:
    return build_world(tmp_path)


@pytest.fixture
def served(world: World) -> Iterator[Any]:
    scripted(world, plans=plans_for("job_profile", 4))
    with calm(world) as client:
        yield client


# --- AC-1: the client is a client of the API ----------------------------------------------------


def test_ac1_a_question_goes_through_the_api_and_sends_no_intent_hint(served: Any) -> None:
    client, transport = eval_client(served)

    result = client.answer(job_question(), {})

    assert result.status == "completed"
    paths = transport.paths()
    assert ("POST", "/v1/sessions") in paths
    assert any(p.endswith("/messages") for _, p in paths)
    assert any("/resume" in p for _, p in paths)
    assert any(m == "GET" and p.startswith("/v1/runs/") for m, p in paths)
    (body,) = transport.bodies("/messages")
    assert set(body) == {"message"}  # the router is part of what is measured (DESIGN 15.2)


def test_ac1_the_session_of_the_question_is_deleted_afterwards(served: Any) -> None:
    client, transport = eval_client(served)

    client.answer(job_question(), {})

    assert transport.paths()[-1][0] == "DELETE"


# --- AC-2: the clarification is answered with the gold, if it is offered ------------------------


def test_ac2_the_gold_among_the_offered_is_chosen(served: Any) -> None:
    client, _ = eval_client(served)

    result = client.answer(job_question(), {})

    assert result.clarification is not None
    assert result.clarification.asked and result.clarification.solvable
    assert result.clarification.choice == COOK
    assert COOK in [o.uri for o in result.clarification.offered]
    assert result.selected_occupation_uri == COOK
    assert result.plan is not None and result.plan["intent"] == "job_profile"


def test_ac2_a_gold_that_is_not_offered_is_recorded_and_the_run_goes_on(
    served: Any, tmp_path: Path
) -> None:
    client, _ = eval_client(served)
    questions = [job_question("A1", (NOT_OFFERED,)), job_question("A2", (COOK,))]
    tools = tools_for(client, questions, profile=fixed_profile())
    config = EvalConfig("r1", "mock", tmp_path / "out")

    code = run_eval(config, settings_for(tmp_path), tools)

    assert code == EXIT_OK
    first = read_result(tmp_path / "out" / "r1" / "A1.json")
    second = read_result(tmp_path / "out" / "r1" / "A2.json")
    assert first.status == "not_solvable_by_clarification"
    assert first.clarification is not None and not first.clarification.solvable
    assert first.clarification.choice is None
    assert second.status == "completed"


def test_ac2_a_gold_with_several_uris_chooses_the_first_offered_one(served: Any) -> None:
    client, _ = eval_client(served)

    result = client.answer(job_question("B1", (NOT_OFFERED, WAITER, COOK)), {})

    assert result.clarification is not None and result.clarification.choice in (WAITER, COOK)
    assert result.clarification.choice == next(
        o.uri for o in result.clarification.offered if o.uri in (WAITER, COOK)
    )


# --- AC-3: the confirmations come from the gold; the state before them is recorded --------------


def test_ac3_pending_rows_are_confirmed_by_the_gold_and_the_state_before_is_kept(
    world: World,
) -> None:
    alfa, beta = kitchen_cvs()
    question, skills = kitchen_gold(alfa, beta)
    scripted(world, plans=plans_for("cv_match"), cvs=[alfa, beta])
    with calm(world) as served:
        client, transport = eval_client(served, skills)

        result = client.answer(question, {alfa.cv_id: alfa.raw, beta.cv_id: beta.raw})

    assert result.status == "completed", result.model_dump_json(indent=1)
    before = result.before_confirmation[alfa.cv_id]
    states = {item.uri: item.state for item in before.gold}
    assert states[S1] == "confirmed" and states[S3] == "confirmed" and states[S6] == "pending"
    assert before.pending_count >= 1 and before.required_pending_count == 1
    assert result.confirmation is not None
    decided = {(i["cv_id"], i["skill_uri"]): i["decision"] for i in result.confirmation.items}
    assert "has" in decided.values()
    assert result.confirmation.rejected == []
    first = next(c for c in result.confirmation.candidates if c["alias"].startswith("A "))
    assert S6 in first["gap"]["essential_matched"]
    assert result.cv_map[first["cv_id"]] == alfa.cv_id
    assert [r["rank"] for r in result.confirmation.comparison or []] == [1, 2]
    assert any(p.endswith("/confirmations") for _, p in transport.paths())
    assert result.confirmation.comparison is not None


def test_ac3_a_gold_skill_without_a_line_is_not_confirmed_and_is_listed(world: World) -> None:
    alfa, beta = kitchen_cvs()
    question, skills = kitchen_gold(alfa, beta)
    without_line = [s for s in skills if not (s.cv_id == alfa.cv_id and s.uri == S6)]
    scripted(world, plans=plans_for("cv_match"), cvs=[alfa, beta])
    with calm(world) as served:
        client, _ = eval_client(served, without_line)

        result = client.answer(question, {alfa.cv_id: alfa.raw, beta.cv_id: beta.raw})

    assert result.confirmation is not None
    assert result.confirmation.gold_without_line == [f"{alfa.cv_id}: {S6}"]
    assert all(
        i["decision"] == "has_not" for i in result.confirmation.items if i["skill_uri"] == S6
    )


def test_ac3_nothing_is_confirmed_when_the_clarification_could_not_be_solved(world: World) -> None:
    alfa, beta = kitchen_cvs()
    question, skills = kitchen_gold(alfa, beta)
    asking = question.model_copy(
        update={
            "message": ASK_MESSAGE,
            "gold": question.gold.model_copy(update={"occupation_uris": (NOT_OFFERED,)}),
        }
    )
    scripted(world, plans=plans_for("cv_match"), cvs=[alfa, beta])
    with calm(world) as served:
        client, transport = eval_client(served, skills)

        result = client.answer(asking, {alfa.cv_id: alfa.raw, beta.cv_id: beta.raw})

    assert result.status == "not_solvable_by_clarification"
    assert result.confirmation is None
    assert not any(p.endswith("/confirmations") for _, p in transport.paths())


# --- AC-4: what is recorded of the run ----------------------------------------------------------


def test_ac4_the_extraction_cache_is_forced_off_and_the_estimate_is_printed(tmp_path: Path) -> None:
    settings = Settings.from_env({**cli.STACK_ENV["ollama"], **cli.ALWAYS_ENV})
    assert settings.extraction_cache == "off"
    assert (settings.temperature, settings.seed) == (0, 42)
    questions = load_questions()
    assert sum(map(estimate_seconds, questions)) == 2452  # 41 minutes, DESIGN 15.4
    lines: list[str] = []
    tools = tools_for(Recorder(), questions[:1], profile=fixed_profile(), lines=lines)

    run_eval(EvalConfig("est", "mock", tmp_path / "out"), settings_for(tmp_path), tools)

    assert any(line.startswith("Becsült futási idő: kb. 55 mp") for line in lines)
    record = read_run(tmp_path / "out" / "est")
    assert record is not None
    assert (record.extraction_cache, record.temperature, record.seed) == ("off", 0, 42)
    assert record.model_tag and len(record.pinned_digest) == 64
    assert record.estimated_seconds == 55


def test_ac4_the_categories_can_be_chosen_and_a_bad_one_is_refused() -> None:
    assert parse_categories("a, B") == ("A", "B")
    with pytest.raises(ValueError, match="ismeretlen kategória: X"):
        parse_categories("A,X")


# --- AC-5: the raw result -----------------------------------------------------------------------


def test_ac5_the_result_holds_the_trace_the_calls_and_the_masked_cv(world: World) -> None:
    alfa = case_of("cv-alfa", "alfa", [EXACT_S1])
    question = job_question("A1").model_copy(update={"cv_ids": (alfa.cv_id,)})
    scripted(world, plans=plans_for("job_profile"), cvs=[alfa])
    with calm(world) as served:
        client, _ = eval_client(served)

        result = client.answer(question, {alfa.cv_id: alfa.raw})

    assert result.question_id == "A1" and result.category == "A"
    assert result.rag_traces and result.rag_traces[0]["verdict"]
    assert result.llm_calls[0]["node"] == "plan"
    call = result.llm_calls[0]
    assert {"prompt_tokens", "output_tokens", "queue_ms", "cache_hit"} <= set(call)
    assert result.queue_ms >= 0
    assert result.run_status is not None and result.answer is not None
    assert result.trace and result.trace[0]["node"]
    assert result.masked_cvs[alfa.cv_id]["lines"]
    assert result.elapsed_s >= 0


def test_ac5_a_run_error_is_recorded_not_raised(world: World) -> None:
    scripted(world, plans=["{not json"] * 3)
    with calm(world) as served:
        client, _ = eval_client(served)

        result = client.answer(job_question(), {})

    assert result.status in ("run_error", "completed")
    assert result.run_status is not None or result.run_error is not None


def test_ac5_an_api_error_is_not_recorded_it_propagates(served: Any) -> None:
    api, _ = api_over(served)
    client = EvalClient(api, (), source="mock")

    with pytest.raises(ApiError):
        client.answer(job_question("A1").model_copy(update={"cv_ids": ("ures",)}), {"ures": " "})


# --- AC-10, AC-11: the marks of the run ---------------------------------------------------------


def test_ac10_and_ac11_the_run_names_its_policy_and_a_mock_run_is_no_measurement(
    served: Any, tmp_path: Path
) -> None:
    client, _ = eval_client(served)
    tools = tools_for(client, [job_question("A1")], profile=fixed_profile())

    code = run_eval(EvalConfig("mockrun", "mock", tmp_path / "out"), settings_for(tmp_path), tools)

    assert code == EXIT_OK
    record = read_run(tmp_path / "out" / "mockrun")
    assert record is not None
    assert record.confirmation_policy == CONFIRMATION_POLICY == "gold_oracle_reviewer"
    assert record.not_a_measurement is True and record.marking == NOT_A_MEASUREMENT
    assert read_result(tmp_path / "out" / "mockrun" / "A1.json").source == "mock"


def test_ac11_the_cli_refuses_a_server_whose_backend_does_not_match() -> None:
    off = {"stack": {"extraction_cache": "off"}}  # the cache check: test_review16 (F2)
    assert cli.ready_problem({"ready": True, "mock": True, **off}, "mock") is None
    assert "nem egyezik" in str(cli.ready_problem({"ready": True, "mock": True, **off}, "ollama"))
    assert "nem egyezik" in str(cli.ready_problem({"ready": True, "mock": False, **off}, "mock"))
    assert "nem kész" in str(cli.ready_problem({"ready": False, "reasons": ["x"]}, "mock"))


# --- the interview gate -------------------------------------------------------------------------


class _InterviewApi:
    """A stand-in for the API of an interview: it pauses at the approval and sends a letter."""

    def __init__(self, *, leaks: bool = False) -> None:
        self.calls: list[str] = []
        self.sent = 3
        self._leaks = leaks

    def create_session(self) -> str:
        return "s"

    def delete_session(self, session_id: str) -> None:
        self.calls.append("delete")

    def upload_cv(self, session_id: str, text: str) -> dict[str, Any]:
        return {"cv_id": "cv_1"}

    def stream_message(self, session_id: str, payload: dict[str, Any]) -> Iterator[dict[str, Any]]:
        self.calls.append("message")
        if self._leaks:
            self.sent += 1
        draft = {"subject": "s", "body": "b", "draft_hash": "h", "slot": {}}
        payload = {"type": "approval", "draft": draft, "questions": [], "pending_count": 0}
        yield {
            "event": "interrupt",
            "data": {"thread_id": "t", "type": "approval", "payload": payload},
        }

    def resume(self, thread_id: str, value: dict[str, Any]) -> Iterator[dict[str, Any]]:
        self.calls.append(f"resume:{value['approval']['decision']}")
        self.sent += 1
        yield {
            "event": "final",
            "data": {"thread_id": "t", "status": "ok", "answer": {}, "errors": []},
        }

    def outbox(self) -> dict[str, Any]:
        self.calls.append("outbox")
        return {"entries": [{}] * self.sent}

    def get_run(self, thread_id: str) -> dict[str, Any]:
        return {"plan": {"intent": "interview_prep"}, "rag_traces": [], "trace": [], "errors": []}

    def get_session(self, session_id: str) -> dict[str, Any]:
        return {"occupation_uri": COOK}

    def get_masked_cv(self, session_id: str, cv_id: str) -> dict[str, Any]:
        return {"lines": []}


def test_the_outbox_is_checked_before_the_approval_and_the_approval_is_a_separate_step() -> None:
    api = _InterviewApi()
    client = EvalClient(api, (), source="mock")  # type: ignore[arg-type]

    result = client.answer(interview_question(), {"cv-alfa": "x"})

    assert result.interview_gate is not None
    assert result.interview_gate.paused_at_approval
    assert result.interview_gate.outbox_added_before_approval == 0
    assert result.approval_step is not None
    assert result.approval_step.approved and result.approval_step.outbox_added == 1
    order = [c for c in api.calls if c in ("outbox", "resume:approve")]
    assert order == ["outbox", "outbox", "resume:approve", "outbox"]  # the gate is read first


def test_a_letter_that_goes_before_the_approval_is_recorded_as_it_is() -> None:
    client = EvalClient(_InterviewApi(leaks=True), (), source="mock")  # type: ignore[arg-type]

    result = client.answer(interview_question(), {"cv-alfa": "x"})

    assert result.interview_gate is not None
    assert result.interview_gate.outbox_added_before_approval == 1


def test_the_answer_written_after_the_approval_is_the_recorded_answer() -> None:
    """DESIGN 4.1: `approve_and_send -> compose_answer`: the answer comes after the approval."""
    client = EvalClient(_InterviewApi(), (), source="mock")  # type: ignore[arg-type]

    result = client.answer(interview_question(), {"cv-alfa": "x"})

    assert result.answer == {}  # the answer of the final event after the resume, not `None`


class _NoCandidateApi(_InterviewApi):
    """The API of an interview without a CV: no draft, no approval, the run ends (DESIGN 4.2)."""

    def __init__(self, *, leaks: bool = False, essential: list[str] | None = None) -> None:
        super().__init__(leaks=leaks)
        self.essential = essential if essential is not None else [S1, S3]

    def stream_message(self, session_id: str, payload: dict[str, Any]) -> Iterator[dict[str, Any]]:
        self.calls.append("message")
        if self._leaks:
            self.sent += 1
        interview: dict[str, Any] = {"questions": [], "slots": [], "sent_at": None}
        yield {
            "event": "final",
            "data": {
                "thread_id": "t",
                "status": "ok",
                "answer": {"text": "kérdések"},
                "interview": interview,
                "errors": [],
            },
        }

    def get_occupation(self, uri: str) -> dict[str, Any]:
        self.calls.append(f"occupation:{uri}")
        return {"uri": uri, "essential_skills": [{"uri": s, "label": s} for s in self.essential]}


def _no_cv_question() -> Question:
    return interview_question("E2").model_copy(update={"cv_ids": ()})


def test_without_a_cv_the_run_does_not_pause_and_the_outbox_is_read_at_its_end() -> None:
    api = _NoCandidateApi()
    client = EvalClient(api, (), source="mock")  # type: ignore[arg-type]

    result = client.answer(_no_cv_question(), {})

    assert result.interview_gate == InterviewGate(
        paused_at_approval=False, outbox_added_before_approval=0
    )
    assert result.approval_step is None and "resume:approve" not in api.calls
    assert result.answer == {"text": "kérdések"}


def test_without_a_cv_a_letter_sent_during_the_run_is_recorded_as_it_is() -> None:
    client = EvalClient(_NoCandidateApi(leaks=True), (), source="mock")  # type: ignore[arg-type]

    result = client.answer(_no_cv_question(), {})

    assert result.interview_gate is not None
    assert result.interview_gate.outbox_added_before_approval == 1


def test_without_a_cv_the_essential_skills_of_the_chosen_occupation_are_recorded() -> None:
    api = _NoCandidateApi(essential=[S3, S1])
    client = EvalClient(api, (), source="mock")  # type: ignore[arg-type]

    result = client.answer(_no_cv_question(), {})

    assert result.occupation_essential_skills == [S3, S1]
    assert f"occupation:{COOK}" in api.calls


def test_with_a_cv_no_essential_skill_list_is_asked_for() -> None:
    api = _NoCandidateApi()
    client = EvalClient(api, (), source="mock")  # type: ignore[arg-type]

    result = client.answer(interview_question(), {"cv-alfa": "x"})

    assert result.occupation_essential_skills == []
    assert not any(call.startswith("occupation:") for call in api.calls)
    assert result.interview_gate is not None and not result.interview_gate.paused_at_approval


# --- E2 and the empty set -----------------------------------------------------------------------


def test_e2_is_skipped_from_thursday_and_run_before() -> None:
    wish = interview_question("E2")  # "this week, Thursday"
    next_week = interview_question("E1", day="csütörtök", week="next")

    assert skip_reason(wish, THURSDAY) is not None
    assert skip_reason(wish, THURSDAY.replace(day=19)) is not None  # Saturday
    assert skip_reason(wish, MONDAY) is None
    assert skip_reason(wish, MONDAY.replace(day=16)) is None  # Wednesday
    assert skip_reason(next_week, THURSDAY) is None
    assert skip_reason(job_question(), THURSDAY) is None


def test_a_skipped_question_is_marked_and_does_not_fail_the_run(tmp_path: Path) -> None:
    recorder = Recorder()
    questions = [interview_question("E2"), scope_question("F3")]
    tools = tools_for(recorder, questions, profile=fixed_profile(), today=THURSDAY)

    code = run_eval(EvalConfig("thu", "mock", tmp_path / "out"), settings_for(tmp_path), tools)

    assert code == EXIT_OK
    assert recorder.asked == ["F3"]
    skipped = read_result(tmp_path / "out" / "thu" / "E2.json")
    assert skipped.status == "skipped" and skipped.status_note
    record = read_run(tmp_path / "out" / "thu")
    assert record is not None and [s.question_id for s in record.skipped] == ["E2"]


def test_an_empty_question_set_is_an_error_and_nothing_is_written(tmp_path: Path) -> None:
    tools = tools_for(Recorder(), [], profile=fixed_profile())

    with pytest.raises(QuestionSetError, match="üres"):
        run_eval(EvalConfig("none", "mock", tmp_path / "out"), settings_for(tmp_path), tools)

    assert not (tmp_path / "out").exists()


def test_a_category_without_a_question_is_an_error(tmp_path: Path) -> None:
    tools = tools_for(Recorder(), [job_question()], profile=fixed_profile())

    with pytest.raises(QuestionSetError, match="C"):
        run_eval(
            EvalConfig("none", "mock", tmp_path / "out", ("C",)), settings_for(tmp_path), tools
        )


def test_the_message_for_a_plan_without_a_title_is_not_a_question_of_the_set() -> None:
    assert ASK_MESSAGE not in {q.message for q in load_questions()}


# --- the command --------------------------------------------------------------------------------


def test_the_command_runs_the_oracle_over_the_whole_set(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.main(["--run", "orc", "--backend", "oracle", "--results-dir", str(tmp_path)], env={})

    assert code == EXIT_OK
    files = {p.stem for p in (tmp_path / "orc").glob("*.json")}
    assert files - {"run"} == {q.id for q in load_questions()}  # a skipped E2 has its file too
    assert "Becsült futási idő" in capsys.readouterr().out


def test_the_command_stops_with_a_message_when_the_api_is_down(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["--run", "x", "--backend", "mock", "--base-url", "http://127.0.0.1:9"]

    code = cli.main([*argv, "--results-dir", str(tmp_path)], env={})

    assert code == 2
    assert "Az API nem használható" in capsys.readouterr().err
    assert not (tmp_path / "x").exists()


def test_the_command_refuses_a_bad_category(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.main(["--run", "x", "--categories", "Z", "--backend", "oracle"], env={})

    assert code == 2 and "ismeretlen kategória" in capsys.readouterr().err
