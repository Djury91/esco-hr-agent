"""T-41 AC-8 to AC-11: the report refuses a no-measurement, carries the context and the baseline of
every number, refuses a number without a baseline, and prints the sheet for the human scoring."""

from pathlib import Path
from typing import Any

import pytest
from eval_rig import job_question, match_question
from metric_rig import (
    S1,
    S2,
    asked,
    measure,
    result_of,
    run_record,
    skills_question,
)
from support.esco import COOK, WAITER

from esco_hr_agent.evaluation import cli
from esco_hr_agent.evaluation.metrics import NotAMeasurement, RunMetrics
from esco_hr_agent.evaluation.records import (
    ConfirmationRecord,
    CvBefore,
    GoldSkillState,
    write_result,
    write_run,
)
from esco_hr_agent.evaluation.report import (
    SHEET_FILE,
    MissingBaseline,
    build_report,
    build_sample_sheet,
    describe,
)

QUESTIONS = [
    job_question("A1"),
    job_question("A2"),
    match_question("D1", {"cv-a": (S1,), "cv-b": (S2,)}, [("cv-a",), ("cv-b",)]),
    skills_question(),
]
_ANSWER = {
    "text": "A szakács ételt készít [1].",
    "sections": [{"title": "Feladatok", "text": "Főz [1]."}],
    "citations": [
        {
            "number": 1,
            "text": "ételek készítése",
            "uri": "http://data.europa.eu/esco/skill/00000000-0000-0000-0000-000000000009",
        }
    ],
    "dropped_count": 1,
}


def _before(pending: int) -> CvBefore:
    return CvBefore(
        row_count=pending,
        pending_count=pending,
        required_pending_count=0,
        gold=[GoldSkillState(uri=S1, match="exact", state="confirmed")],
        off_gold=[],
    )


def _results(*, hit: bool = True, extracted: int = 1, d_ok: bool = True) -> list[Any]:
    confirmation = ConfirmationRecord(
        occupation_uri=COOK,
        items=[],
        gold_without_line=[],
        rejected=[],
        candidates=[
            {"cv_id": "cv-a", "gap": {"essential_matched": [S1]}},
            {"cv_id": "cv-b", "gap": {"essential_matched": [S2] if d_ok else []}},
        ],
        comparison=[
            {"cv_id": "cv-a", "rank": 1, "tied": False},
            {"cv_id": "cv-b", "rank": 2, "tied": False},
        ],
        warnings=[],
    )
    offer = asked([COOK], COOK) if hit else asked([WAITER], None)
    return [
        result_of(QUESTIONS[0], clarification=offer, answer=_ANSWER),
        result_of(QUESTIONS[1], clarification=asked([COOK], COOK)),
        result_of(
            QUESTIONS[2],
            confirmation=confirmation,
            before_confirmation={"cv-a": _before(4), "cv-b": _before(6)},
        ),
        result_of(
            QUESTIONS[3],
            candidates=[
                {"cv_id": "x", "suggested": [{"uri": u} for u in (S1, S2)[:extracted]], "rows": []}
            ],
        ),
    ]


def _run(run_id: str = "base-1", *, backend: str = "ollama", **kwargs: Any) -> RunMetrics:
    results = [r.model_copy(update={"source": backend}) for r in _results(**kwargs)]
    return measure(QUESTIONS, results, run=run_record(run_id=run_id, backend=backend))


# --- AC-8 ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("backend", ["mock", "oracle"])
def test_ac8_a_no_measurement_run_gives_no_number_and_the_reason_is_named(backend: str) -> None:
    run = _run("mock-1", backend=backend)

    with pytest.raises(NotAMeasurement) as raised:
        build_report([run], run_set="x", first_measurement=True)

    message = str(raised.value)
    assert "NEM mérés" in message and "mock-1" in message and backend in message


def test_ac8_one_marked_run_among_good_ones_refuses_the_whole_report() -> None:
    runs = [_run("base-1"), _run("base-2", backend="mock")]

    with pytest.raises(NotAMeasurement, match="base-2"):
        build_report(runs, run_set="x", first_measurement=True)


def test_ac8_a_marked_baseline_run_is_refused_too_before_anything_is_said_of_its_gaps() -> None:
    one = [_results()[0].model_copy(update={"source": "mock"})]
    thin = measure(QUESTIONS[:1], one, run=run_record(run_id="mock-0", backend="mock"))

    with pytest.raises(NotAMeasurement, match="mock-0"):
        build_report([_run()], run_set="x", baseline_run=thin)


# --- AC-9 ---------------------------------------------------------------------------------------


def _report(**kwargs: Any) -> str:
    return build_report([_run()], run_set="alap", first_measurement=True, **kwargs)


def test_ac9_every_rate_has_its_count_and_wilson_interval() -> None:
    text = _report()

    assert "1/4 (25,0%) [4,6; 69,9]" in text
    assert "2/2 (100,0%) [34,2; 100,0]" in text


def test_ac9_the_context_of_the_run_stands_in_the_report() -> None:
    text = _report()

    for expected in (
        "base-1",
        "sha256:teszt",
        "teszt-modell",
        "teszt-4mag",
        "42",
        "gold_oracle_reviewer",
    ):
        assert expected in text
    assert "# Értékelő jelentés: alap" in text


def test_ac9_the_reference_baselines_are_written_with_their_numbers() -> None:
    text = _report()

    for expected in (
        "50,6%",
        "75,6%",
        "[68,9; 81,7]",
        "73,8%",
        "16,2 sor",
        "49,0%",
        "71,0%",
        "[62,0; 80,0]",
    ):
        assert expected in text


def test_ac9_the_hit3_goal_stands_next_to_the_hit5_baseline() -> None:
    line = next(line for line in _report().splitlines() if "hit@3" in line and line.startswith("|"))

    assert "≥ 80%" in line and "75,6%" in line and "hit@5" in line


def test_ac9_the_upper_bound_of_the_confirmation_and_the_pii_limit_are_stated() -> None:
    text = _report()

    assert "felső korlát" in text and "11.3" in text
    assert "maszkolt CV" in text and "nem a promptokon" in text


def test_the_limits_say_which_gold_was_labelled_twice() -> None:
    """STATUS Q182-Q184: the C and D gold is what two people saw proven after the blind second
    labelling; the gold of the other categories is still one author's reading."""
    limits = _report().split("## Hatókör és korlátok", 1)[1].split("\n## ", 1)[0]

    assert "vak második címkézés nincs" not in limits
    assert "C és D" in limits and "két címkéző" in limits and "egyeztetes.md" in limits
    assert "egy szerző olvasata" in limits and "felső becslés" in limits


def test_ac9_a_metric_with_an_expectation_shows_it_as_the_baseline() -> None:
    row = next(line for line in _report().splitlines() if line.startswith("| lefedettség"))

    assert "elvárás: 100%" in row


def test_ac9_a_metric_without_data_says_no_data_and_no_percentage() -> None:
    text = build_report([_run(extracted=0)], run_set="x", first_measurement=True)

    row = next(line for line in text.splitlines() if "kinyerés: pontosság" in line)
    assert "nincs adat" in row and "%" not in row.split("|")[3]


def test_ac9_three_runs_show_three_values_and_the_agreement_per_question() -> None:
    runs = [_run("base-1"), _run("base-2", hit=False), _run("base-3")]

    text = build_report(runs, run_set="alap", first_measurement=True)

    row = next(line for line in text.splitlines() if line.startswith("| A1 | occupation.hit1"))
    assert [cell.strip() for cell in row.split("|")[3:-1]] == ["1/1", "0/1", "1/1", "eltérő"]
    assert text.count("Hardverprofil (") == 3
    same = next(line for line in text.splitlines() if line.startswith("| A2 | occupation.hit1"))
    assert same.rstrip().endswith("azonos |")


def test_ac9_a_comparison_with_a_baseline_run_names_the_regression() -> None:
    base = _run("base-1")
    worse = _run("cand-1", hit=True, d_ok=False)

    text = build_report([worse], run_set="x", baseline_run=base)

    assert "REGRESSZIÓ" in text and "cand-1 az alapfutáshoz (base-1)" in text


def test_ac9_the_gold_off_skipped_and_missing_lists_are_printed() -> None:
    results = _results()
    results[3] = result_of(
        QUESTIONS[3],
        candidates=[
            {"cv_id": "x", "suggested": [{"uri": S1}, {"uri": "off"}], "drops": {"no_line": 2}}
        ],
    )
    results[1] = result_of(QUESTIONS[1], status="skipped", status_note="nem mérhető ma")
    run = measure(QUESTIONS[:4], results[:4], run=run_record())

    text = build_report([run], run_set="x", first_measurement=True)

    assert "goldon kívüli találat" in text and "off" in text
    assert "elvetett kinyert említés, ok `no_line`: 2" in text
    assert "A2: kihagyva (NEM mérés): nem mérhető ma" in text


def test_ac9_an_empty_list_section_says_there_is_nothing_to_list() -> None:
    text = _report()

    assert "## Listák\n\nNincs tétel." in text


# --- AC-10 --------------------------------------------------------------------------------------


def test_ac10_a_metric_without_a_baseline_is_an_error_that_names_it() -> None:
    with pytest.raises(MissingBaseline) as raised:
        build_report([_run()], run_set="x")

    assert any("router" in name for name in raised.value.names)
    assert "Alapvonal nélküli" in str(raised.value)


def test_ac10_an_earlier_run_gives_the_baseline_and_is_printed_with_its_value() -> None:
    text = build_report([_run("cand-1")], run_set="x", baseline_run=_run("base-1"))

    row = next(line for line in text.splitlines() if "router: a szándék pontossága" in line)
    assert "base-1: 2/2 (100,0%)" in row


def test_ac10_a_baseline_run_that_lacks_the_metric_does_not_cover_it() -> None:
    thin = measure(QUESTIONS[:1], _results()[:1], run=run_record(run_id="thin"))

    with pytest.raises(MissingBaseline):
        build_report([_run("cand-1")], run_set="x", baseline_run=thin)


def test_ac10_a_baseline_run_that_has_no_data_for_the_metric_is_no_baseline() -> None:
    empty = measure(QUESTIONS, _results(extracted=0), run=run_record(run_id="base-0"))

    with pytest.raises(MissingBaseline) as raised:
        build_report([_run("cand-1")], run_set="x", baseline_run=empty)

    assert any("pontosság" in name for name in raised.value.names)


def test_ac10_the_first_measurement_is_a_declared_choice_and_is_written_in_the_report() -> None:
    text = build_report([_run()], run_set="x", first_measurement=True)

    assert "első mérés: ez a futás az alapvonal" in text


def test_ac10_a_metric_with_no_data_needs_no_baseline() -> None:
    results = _results(extracted=0)
    run = measure(QUESTIONS, results, run=run_record())
    reference = measure(QUESTIONS, _results(), run=run_record(run_id="base-0"))

    text = build_report([run], run_set="x", baseline_run=reference)

    assert "nincs adat" in text


# --- AC-11 --------------------------------------------------------------------------------------


def _sheet() -> str:
    return build_sample_sheet([_run()], run_set="alap")


def test_ac11_the_sheet_lists_each_answer_with_its_cited_facts_and_says_it_needs_a_human() -> None:
    text = _sheet()

    assert "emberi pontozást igényel" in text
    assert "A szakács ételt készít [1]." in text and "[1] ételek készítése" in text
    assert "Hű a tényekhez: [ ] igen [ ] nem" in text
    assert "forrás nélküli tagmondat" in text and "mértékegység" in text


def test_ac11_no_automatic_number_is_given_for_faithfulness_or_language() -> None:
    text = _report()

    assert (
        "hűség"
        not in text.split("## Mérőszámok kategóriánként")[1].split("## Kérdésenként")[0].lower()
    )


# --- T-54: the sheet in a file of its own (STATUS Q201) ------------------------------------------


def test_t54_the_report_points_to_the_sheet_and_does_not_hold_it() -> None:
    """The sheet of three runs made the report of the run set larger than the 500 KB limit of the
    repository (540 009 bytes, 90% the sheet); the report now names the file beside it."""
    text = _report()

    assert SHEET_FILE == "mintalap.md"
    assert f"[`{SHEET_FILE}`]({SHEET_FILE})" in text
    assert "emberi pontozást igényel" in text
    assert "Hű a tényekhez" not in text
    assert "A szakács ételt készít [1]." not in text


def test_t54_the_sheet_names_its_run_set_and_its_runs() -> None:
    text = _sheet()

    assert text.startswith("# Emberi mintalap: alap\n")
    assert "### base-1, A1" in text


def test_t54_a_no_measurement_gets_no_sheet() -> None:
    with pytest.raises(NotAMeasurement):
        build_sample_sheet([_run("oracle-1", backend="oracle")], run_set="x")


# --- describe -----------------------------------------------------------------------------------


def test_describe_shows_count_mean_and_the_absence_of_data() -> None:
    run = _run()

    assert describe(run.metric("occupation.mrr", "A")) == "1,00 (Σ 2, n = 2)"  # type: ignore[arg-type]
    assert describe(run.metric("answer.dropped", "A")) == "1 (n = 2)"  # type: ignore[arg-type]
    empty = _run(extracted=0).metric("extraction.precision", "C")
    assert empty is not None and describe(empty) == "nincs adat"


# --- the command --------------------------------------------------------------------------------


def _write_run(root: Path, run_id: str, backend: str) -> None:
    """A run folder as the runner writes it: the result has the run's backend as its source and
    the fingerprint of its question over the real CVs and gold skills."""
    from esco_hr_agent.evaluation.questions import load_eval_cvs, load_gold_skills, load_questions
    from esco_hr_agent.evaluation.records import question_fingerprint

    folder = root / run_id
    write_run(folder, run_record(run_id=run_id, backend=backend))
    first = load_questions()[0]
    cvs = {cv.cv_id: cv.path.read_text(encoding="utf-8") for cv in load_eval_cvs()}
    sha = question_fingerprint(first, cvs, load_gold_skills())
    write_result(folder, result_of(first, answer=_ANSWER, source=backend, question_sha256=sha))


def test_the_report_command_refuses_a_marked_run_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_run(tmp_path, "oracle-1", "oracle")

    code = cli.main(
        ["report", "--run-set", "set", "--runs", "oracle-1", "--results-dir", str(tmp_path)]
    )

    assert code == 2
    assert "NEM mérés" in capsys.readouterr().err
    assert not (tmp_path / "set" / "report.md").exists()
    assert not (tmp_path / "set" / SHEET_FILE).exists()


def test_the_report_command_writes_the_report_of_a_real_run_set(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_run(tmp_path, "base-1", "ollama")

    code = cli.main(
        [
            "report",
            "--run-set",
            "set",
            "--runs",
            "base-1",
            "--first-measurement",
            "--results-dir",
            str(tmp_path),
        ]
    )

    assert code == 0
    text = (tmp_path / "set" / "report.md").read_text(encoding="utf-8")
    assert "# Értékelő jelentés: set" in text and "base-1" in text
    assert "nincs eredményfájl (nem futott)" in text
    sheet = (tmp_path / "set" / SHEET_FILE).read_text(encoding="utf-8")
    assert sheet.startswith("# Emberi mintalap: set\n")
    assert "Hű a tényekhez" in sheet and "Hű a tényekhez" not in text
    assert f"({SHEET_FILE})" in text


def test_the_report_command_without_the_first_measurement_flag_names_the_missing_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_run(tmp_path, "base-1", "ollama")

    code = cli.main(
        ["report", "--run-set", "set", "--runs", "base-1", "--results-dir", str(tmp_path)]
    )

    assert code == 2 and "Alapvonal nélküli" in capsys.readouterr().err


def test_the_report_command_names_a_run_folder_that_does_not_exist(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.main(
        ["report", "--run-set", "set", "--runs", "nincs", "--results-dir", str(tmp_path)]
    )

    assert code == 2 and "run.json" in capsys.readouterr().err
