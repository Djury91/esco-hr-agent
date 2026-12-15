"""The fixes of the package 16 review (STATUS Q158–Q165): each test fails on the code before them.

F1 a later part never overwrites a measured question with a skip; F2 the server's extraction cache
is read, not claimed, and a cache hit taints the run; F3 a digest that changes during a part taints
the run; F4 the runs of a set share their setup; F5 a metric the candidate lacks stays in the
comparison; F6 a result belongs to the backend of its run; F7 a result belongs to the question of
today (fingerprint); F8 the job title matches by words; F9 the unstemmed index is the product's
index with `stem=False`; F10 every offered occupation is kept; F11 a degraded retrieval stops the
measurement; F12 the names of runs are checked; Q142 the answer counts its drops by reason.
"""

import asyncio
import itertools
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
import Stemmer
from api.api_rig import World, build_world
from api.run_rig import calm, plans_for, scripted
from eval_rig import (
    MONDAY,
    THURSDAY,
    Recorder,
    eval_client,
    fixed_profile,
    interview_question,
    job_question,
    kitchen_cvs,
    kitchen_gold,
    settings_for,
    tools_for,
)
from metric_rig import measure, result_of, run_record, stamped
from support.esco import COOK, WAITER

from esco_hr_agent.api.schemas import AnswerView
from esco_hr_agent.domain import Answer
from esco_hr_agent.evaluation import cli
from esco_hr_agent.evaluation.client import EvalClient, _Walk
from esco_hr_agent.evaluation.compare import compare_runs
from esco_hr_agent.evaluation.metrics import (
    MeasureContext,
    NotAMeasurement,
    measure_results,
    measure_run,
    titles_match,
)
from esco_hr_agent.evaluation.questions import Question
from esco_hr_agent.evaluation.records import (
    NO_SERVER,
    QuestionResult,
    question_fingerprint,
    read_result,
    read_run,
)
from esco_hr_agent.evaluation.report import build_report
from esco_hr_agent.evaluation.retrieval_eval import Query, evaluate_retrieval
from esco_hr_agent.evaluation.runner import EXIT_OK, EXIT_STOPPED, EvalConfig, run_eval
from esco_hr_agent.graph.nodes.select import OCCUPATION_CHOICE
from esco_hr_agent.retrieval.base import RetrievalOutput, ToolUnavailable
from esco_hr_agent.retrieval.bm25 import Bm25Index, Tokenizer
from esco_hr_agent.ui.client import ApiClient

# --- helpers --------------------------------------------------------------------------------------


class _Answers:
    """A backend whose result for each question can be shaped by the test."""

    def __init__(self, **fields: Any) -> None:
        self.asked: list[str] = []
        self._fields = fields

    def answer(self, question: Question, cvs: Mapping[str, str]) -> QuestionResult:
        self.asked.append(question.id)
        return QuestionResult(
            question_id=question.id,
            category=question.category,
            source=self._fields.get("source", "mock"),
            status="completed",
            llm_calls=self._fields.get("llm_calls", []),
        )


def _run(
    tmp_path: Path,
    backend: Any,
    questions: Sequence[Question],
    *,
    run_backend: str = "mock",
    today: Any = MONDAY,
    stack: Mapping[str, Any] | None = None,
    lines: list[str] | None = None,
    profile: Any = None,
    categories: tuple[str, ...] = (),
) -> int:
    settings = settings_for(tmp_path, "ollama" if run_backend == "ollama" else "mock")
    tools = tools_for(
        backend,
        questions,
        profile=profile or fixed_profile(settings.llm_digest),
        today=today,
        lines=lines,
        stack=stack if stack is not None else {"extraction_cache": "off"},
    )
    config = EvalConfig("base-1", run_backend, tmp_path / "out", categories)  # type: ignore[arg-type]
    return run_eval(config, settings, tools)


def _folder(tmp_path: Path) -> Path:
    return tmp_path / "out" / "base-1"


# --- F1: a later part keeps what an earlier part measured -----------------------------------------


def test_f1_a_thursday_part_keeps_the_e2_that_monday_measured(tmp_path: Path) -> None:
    e2 = interview_question("E2", day="csütörtök", week="this")
    assert _run(tmp_path, Recorder(), [e2], today=MONDAY) == EXIT_OK
    assert read_result(_folder(tmp_path) / "E2.json").status == "completed"
    recorder, lines = Recorder(), list[str]()

    code = _run(tmp_path, recorder, [e2], today=THURSDAY, lines=lines)

    assert code == EXIT_OK and recorder.asked == []
    assert read_result(_folder(tmp_path) / "E2.json").status == "completed"
    record = read_run(_folder(tmp_path))
    assert record is not None and record.skipped == []
    assert any("korábbi rész már mérte" in line for line in lines)


def test_f1_a_question_skipped_on_thursday_and_measured_on_monday_is_no_longer_listed(
    tmp_path: Path,
) -> None:
    e2 = interview_question("E2", day="csütörtök", week="this")
    assert _run(tmp_path, Recorder(), [e2], today=THURSDAY) == EXIT_OK
    record = read_run(_folder(tmp_path))
    assert record is not None and [s.question_id for s in record.skipped] == ["E2"]

    assert _run(tmp_path, Recorder(), [e2], today=MONDAY) == EXIT_OK

    record = read_run(_folder(tmp_path))
    assert record is not None and record.skipped == []
    assert read_result(_folder(tmp_path) / "E2.json").status == "completed"


# --- F2: the cache of the server is read, and a hit taints the run --------------------------------


def test_f2_a_real_run_does_not_start_when_the_server_cache_is_on_or_unknown(
    tmp_path: Path,
) -> None:
    for stack, shown in (({"extraction_cache": "on"}, "on"), ({}, "nem olvasható")):
        recorder, lines = _Answers(source="ollama"), list[str]()

        code = _run(
            tmp_path, recorder, [job_question()], run_backend="ollama", stack=stack, lines=lines
        )

        assert code == EXIT_STOPPED and recorder.asked == []
        assert any("nem kikapcsolt" in line and shown in line for line in lines)
    assert read_run(_folder(tmp_path)) is None


def test_f2_run_json_says_what_the_server_said_not_a_constant(tmp_path: Path) -> None:
    assert _run(tmp_path, _Answers(), [job_question()], stack={"extraction_cache": "on"}) == 0
    record = read_run(_folder(tmp_path))
    assert record is not None and record.extraction_cache == "on"  # a mock run may, but says so


def test_f2_an_oracle_run_names_that_no_server_was_asked(tmp_path: Path) -> None:
    settings = settings_for(tmp_path)
    tools = tools_for(Recorder(), [job_question()], profile=fixed_profile(), stack=None)
    run_eval(EvalConfig("oracle", "oracle", tmp_path / "out"), settings, tools)
    record = read_run(tmp_path / "out" / "oracle")
    assert record is not None and record.extraction_cache == NO_SERVER


def test_f2_a_cache_hit_in_a_real_run_taints_it_and_the_report_refuses_it(
    tmp_path: Path,
) -> None:
    backend = _Answers(source="ollama", llm_calls=[{"node": "plan", "cache_hit": True}])
    question = job_question()
    lines: list[str] = []

    _run(tmp_path, backend, [question], run_backend="ollama", lines=lines)

    record = read_run(_folder(tmp_path))
    assert record is not None and any("gyorsítótár" in taint for taint in record.taints)
    measured = measure_run(_folder(tmp_path), MeasureContext([question], {}))
    assert measured.taints
    with pytest.raises(NotAMeasurement, match="szennyezett"):
        build_report([measured], run_set="base", first_measurement=True)


# --- F3: a digest that changes during a part taints the run ---------------------------------------


def test_f3_a_digest_that_changes_during_a_part_is_written_into_run_json(tmp_path: Path) -> None:
    settings = settings_for(tmp_path, "ollama")
    reads = itertools.chain([settings.llm_digest], itertools.repeat("c" * 64))

    def drifting() -> dict[str, Any]:
        return {"cpu": "test", "model": {"digest": next(reads)}}

    code = _run(
        tmp_path,
        _Answers(source="ollama"),
        [job_question()],
        run_backend="ollama",
        profile=drifting,
    )

    assert code == EXIT_STOPPED
    record = read_run(_folder(tmp_path))
    assert record is not None and any("c" * 64 in taint for taint in record.taints)


# --- F4: the runs of a set share their setup; first measurement or baseline, not both -------------


def test_f4_runs_of_a_set_with_another_seed_or_profile_are_refused() -> None:
    question = job_question()
    base = measure([question], [result_of(question)], run=run_record(run_id="base-1"))
    for changes in ({"seed": 7}, {"hardware_profile": {"cpu": "other"}}):
        other = measure(
            [question], [result_of(question)], run=run_record(run_id="base-2", **changes)
        )
        with pytest.raises(NotAMeasurement, match="ismétlései"):
            build_report([base, other], run_set="base", first_measurement=True)


def test_f4_first_measurement_and_a_baseline_run_together_are_refused() -> None:
    question = job_question()
    base = measure([question], [result_of(question)])
    with pytest.raises(ValueError, match="együtt nem adható"):
        build_report([base], run_set="base", baseline_run=base, first_measurement=True)


# --- F5: a metric the candidate lacks stays in the comparison -------------------------------------


def test_f5_a_base_metric_missing_in_the_candidate_is_a_row_that_cannot_be_compared() -> None:
    question = job_question()
    base = measure([question], [result_of(question)], run=run_record(run_id="base-1"))
    candidate = base.model_copy(update={"run_id": "qwen3", "metrics": base.metrics[1:]})

    comparison = compare_runs(base, candidate)

    gone = base.metrics[0]
    row = next(r for r in comparison.rows if (r.key, r.category) == (gone.key, gone.category))
    assert row.direction == "not_comparable" and row.candidate.n == 0
    assert any("csak az alapfutásban" in item for item in comparison.differences)


# --- F6: a result belongs to the backend of its run -----------------------------------------------


def test_f6_a_part_with_another_backend_is_refused(tmp_path: Path) -> None:
    assert _run(tmp_path, Recorder(), [job_question("A1")], categories=("A",)) == EXIT_OK
    lines: list[str] = []
    settings = settings_for(tmp_path)
    tools = tools_for(Recorder(), [job_question("A1")], profile=fixed_profile(), lines=lines)

    code = run_eval(EvalConfig("base-1", "oracle", tmp_path / "out"), settings, tools)

    assert code == EXIT_STOPPED
    assert any("nem keverhet hátteret" in line for line in lines)


def test_f6_a_result_of_another_source_is_refused() -> None:
    question = job_question()
    with pytest.raises(NotAMeasurement, match="mock háttérből"):
        measure([question], [result_of(question, source="mock")])


# --- F7: a result belongs to the question of today ------------------------------------------------


def test_f7_an_unknown_question_in_a_run_is_a_hungarian_refusal_not_a_key_error() -> None:
    question = job_question("A1")
    stray = result_of(job_question("A2"))
    with pytest.raises(NotAMeasurement, match="ismeretlen kérdés"):
        measure_results(run_record(), [stray], MeasureContext([question], {}))


def test_f7_a_result_of_a_changed_question_or_gold_is_refused_not_rescored() -> None:
    before = job_question("A1", uris=(COOK,))
    after = job_question("A1", uris=(WAITER,))
    recorded = stamped([result_of(before)], MeasureContext([before], {}))

    assert measure([before], recorded).scores  # the same question: measured
    with pytest.raises(NotAMeasurement, match="újra kell futtatni"):
        measure([after], recorded)


def test_f7_a_real_result_without_a_fingerprint_is_refused() -> None:
    question = job_question()
    with pytest.raises(NotAMeasurement, match="ujjlenyomata"):
        measure_results(run_record(), [result_of(question)], MeasureContext([question], {}))


def test_f7_the_runner_stamps_every_result_with_the_fingerprint_of_its_question(
    tmp_path: Path,
) -> None:
    question = job_question()
    _run(tmp_path, Recorder(), [question])

    result = read_result(_folder(tmp_path) / "A1.json")

    assert result.question_sha256 == question_fingerprint(question, {}, ())


def test_f7_the_fingerprint_sees_the_gold_skills_and_the_cv_text_but_not_the_note() -> None:
    alfa, beta = kitchen_cvs()
    question, skills = kitchen_gold(alfa, beta)
    cvs = {alfa.cv_id: alfa.raw, beta.cv_id: beta.raw}
    sha = question_fingerprint(question, cvs, skills)

    assert question_fingerprint(question, cvs, skills[1:]) != sha
    assert question_fingerprint(question, {**cvs, alfa.cv_id: alfa.raw + "x"}, skills) != sha
    crlf = {k: v.replace("\n", "\r\n") for k, v in cvs.items()}
    assert question_fingerprint(question, crlf, skills) == sha
    renoted = question.model_copy(update={"note": "más indoklás"})
    assert question_fingerprint(renoted, cvs, skills) == sha


# --- F8: the job title matches by words -----------------------------------------------------------


@pytest.mark.parametrize(
    ("found", "gold", "expected"),
    [
        ("ács", "szakács", False),
        ("szakács", "ács", False),
        ("titkárnő", "titkár", True),
        ("céges recepciós", "recepciós", True),
        ("recepciósnak", "recepciós", True),
        ("gyógyszertári asszisztens", "asszisztens", True),
        ("nő", "titkárnő", False),
    ],
)
def test_f8_a_piece_inside_a_word_is_no_match(found: str, gold: str, expected: bool) -> None:
    assert titles_match(found, gold) is expected


# --- F9: the unstemmed index is the product's index with stem=False -------------------------------


def test_f9_the_unstemmed_tokens_are_the_product_tokens_before_the_stemmer() -> None:
    text = "Szakácsot keresünk a konyhára, aki ételeket készít és sütöget"
    plain = Tokenizer("hu", stem=False)(text)

    assert Stemmer.Stemmer("hungarian").stemWords(plain) == Tokenizer("hu")(text)
    assert plain != Tokenizer("hu")(text)


def test_f9_an_unstemmed_index_cannot_be_saved(tmp_path: Path) -> None:
    index = Bm25Index.build([], "hu", stem=False)
    with pytest.raises(ValueError, match="nem menthető"):
        index.save(tmp_path / "x.npz")


# --- F10: every offered occupation is kept --------------------------------------------------------


class _TwoRounds:
    """The resume answers the first choice with a second question of the occupation."""

    def resume(self, thread_id: str, body: Mapping[str, Any]) -> list[dict[str, Any]]:
        return [_ask(["http://example.org/third"])]


def _ask(uris: Sequence[str]) -> dict[str, Any]:
    options = [{"uri": uri, "label": uri} for uri in uris]
    return {
        "event": "interrupt",
        "data": {"thread_id": "t", "type": OCCUPATION_CHOICE, "payload": {"options": options}},
    }


def test_f10_the_clarification_keeps_the_offers_of_every_round() -> None:
    client = EvalClient(_TwoRounds(), [], source="mock")  # type: ignore[arg-type]
    walk = _Walk()
    walk.thread_id = "t"

    clarification, _ = client._clarify(walk, job_question(), _ask([COOK, WAITER]))

    assert clarification is not None and not clarification.solvable
    assert [o.uri for o in clarification.offered] == [COOK, WAITER, "http://example.org/third"]


# --- F11: a degraded retrieval stops the measurement ----------------------------------------------


class _Degraded:
    async def retrieve(self, *args: Any, **kwargs: Any) -> RetrievalOutput:
        return RetrievalOutput(hits=(), degraded=True)


def test_f11_a_degraded_answer_stops_the_retrieval_evaluation_and_is_no_miss() -> None:
    query = Query(set_name="hu", id="q1", text="szakács", gold=(COOK,), kind="occupation")
    with pytest.raises(ToolUnavailable, match="degraded"):
        evaluate_retrieval(
            "weighted",
            "occupation",
            [query],
            lambda _v: _Degraded(),
            is_leak=lambda _k, _t: False,
        )
    assert asyncio.iscoroutinefunction(_Degraded.retrieve)


# --- F12: the names of runs are checked -----------------------------------------------------------


def test_f12_run_names_are_trimmed_deduplicated_and_checked() -> None:
    assert cli.run_names(" base-1, base-2 ,base-1,") == ["base-1", "base-2"]
    for bad in ("../x", "a/b", "..", "", " , "):
        with pytest.raises(ValueError):
            cli.run_names(bad)


def test_f12_the_report_command_refuses_a_path_as_a_run(tmp_path: Path) -> None:
    code = cli.report_main(
        ["--run-set", "base", "--runs", "../../etc", "--results-dir", str(tmp_path)]
    )
    assert code == EXIT_STOPPED and not (tmp_path / "base").exists()


def test_f2_the_cli_refuses_a_server_whose_cache_is_not_off() -> None:
    ready = {"ready": True, "mock": False}
    assert "nem kikapcsolt" in str(cli.ready_problem(ready, "ollama"))
    on = {**ready, "stack": {"extraction_cache": "on"}}
    assert "nem kikapcsolt" in str(cli.ready_problem(on, "ollama"))
    off = {**ready, "stack": {"extraction_cache": "off"}}
    assert cli.ready_problem(off, "ollama") is None


# --- Q142: the answer counts its drops by reason, and the report shows the rate -------------------


def test_q142_the_answer_view_gives_the_drops_by_reason_and_the_kept_sentences() -> None:
    answer = Answer(text="x", dropped=("no_citation", "truncated", "no_citation"), kept=4)

    view = AnswerView.of(answer)

    assert view.dropped_count == 3 and view.kept_count == 4
    assert view.dropped_reasons == {"no_citation": 2, "truncated": 1}


def test_q142_the_report_lists_the_drop_rate_per_reason() -> None:
    question = job_question()
    answer = {
        "text": "Válasz.",
        "sections": [],
        "citations": [],
        "dropped_count": 1,
        "dropped_reasons": {"no_citation": 1},
        "kept_count": 3,
    }
    run = measure([question], [result_of(question, answer=answer)])

    assert run.answer_drops == {"no_citation": 1} and run.answer_kept == 3
    text = build_report([run], run_set="base", first_measurement=True)
    assert "elejtett válaszmondat, ok `no_citation`: 1 / 4 mondat (25" in text


# --- the weakest point: the client's real output goes through the measuring -----------------------


@pytest.fixture
def world(tmp_path: Path) -> World:
    return build_world(tmp_path)


def test_weakest_the_output_of_the_eval_client_is_measured_with_real_tallies(world: World) -> None:
    alfa, beta = kitchen_cvs()
    question, skills = kitchen_gold(alfa, beta)
    cvs = {alfa.cv_id: alfa.raw, beta.cv_id: beta.raw}
    scripted(world, plans=plans_for("cv_match"), cvs=[alfa, beta])
    with calm(world) as served:
        client, _ = eval_client(served, skills)
        result = client.answer(question, cvs)

    context = MeasureContext([question], cvs, skills)
    stamped_result = result.model_copy(
        update={"question_sha256": question_fingerprint(question, cvs, skills)}
    )
    run = measure_results(run_record(backend="mock"), [stamped_result], context)

    measured = {(m.key, m.category): m for m in run.metrics if m.n > 0}
    assert measured, "the client's output gave no tally at all"
    assert any(key.startswith("router.") for key, _ in measured)
    assert any(category == "D" and not key.startswith("router.") for key, category in measured)
    assert isinstance(client, EvalClient) and isinstance(ApiClient, type)


# --- Q158: one process at a time in the folder of a run, a mock run too ---------------------------


def test_q158_a_mock_run_does_not_start_while_another_process_works_on_the_same_run(
    tmp_path: Path,
) -> None:
    from esco_hr_agent.evaluation.runner import RUN_LOCK
    from esco_hr_agent.loadtest.runguard import RunLock

    recorder, lines = Recorder(), list[str]()
    folder = _folder(tmp_path)
    with RunLock(folder / RUN_LOCK, "base-1", real_model=True):
        code = _run(tmp_path, recorder, [job_question()], lines=lines)

    assert code == EXIT_STOPPED and recorder.asked == []
    assert not (folder / RUN_LOCK).exists()
    assert _run(tmp_path, Recorder(), [job_question()]) == EXIT_OK
