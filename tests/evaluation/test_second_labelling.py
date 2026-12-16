"""The blind second labelling of the C and D gold (STATUS Q137, Q182-Q184).

The rules of reading a cell, the outcome of a decision, Cohen's kappa, and the committed state: the
sheet covers every gold skill of C and D, and every gold skill is one the second person also saw
proven (Q183, Q184). The eval texts are only read from their paths here (the leakage rule).
"""

import json
from pathlib import Path

import pytest

from esco_hr_agent.evaluation.questions import GoldSkill, load_gold_skills, load_questions
from esco_hr_agent.evaluation.second_labelling import (
    SECOND_LABELLING_DIR,
    Candidate,
    Cell,
    Row,
    SheetCv,
    agreement,
    load_answers,
    load_key,
    main,
    off_sheet,
    parse_cell,
    render,
    rows,
)

SKILL = "http://data.europa.eu/esco/skill/{:08d}-1111-4111-8111-111111111111"


@pytest.mark.parametrize(
    ("raw", "cell"),
    [
        ("", Cell("empty")),
        ("   ", Cell("empty")),
        ("-", Cell("none")),
        (" \\- ", Cell("none")),
        ("–", Cell("none")),
        ("—", Cell("none")),
        ("9", Cell("lines", frozenset({9}))),
        ("13, 14", Cell("lines", frozenset({13, 14}))),
        ("6,8,11,12", Cell("lines", frozenset({6, 8, 11, 12}))),
        ("16?", Cell("lines", frozenset({16}), unsure=True)),
        ("?", Cell("none", unsure=True)),
    ],
)
def test_a_cell_is_read_as_lines_none_or_empty(raw: str, cell: Cell) -> None:
    assert parse_cell(raw) == cell


@pytest.mark.parametrize("raw", ["igen", "12x", "9;10", "n/a"])
def test_an_unreadable_cell_is_an_error(raw: str) -> None:
    with pytest.raises(ValueError, match="unreadable"):
        parse_cell(raw)


def test_a_line_with_a_question_mark_is_a_yes_but_stays_marked() -> None:
    cell = parse_cell("12?")

    assert cell.proven and cell.unsure
    assert cell.text() == "12?"


def _row(gold_line: int | None, raw: str) -> Row:
    return Row(
        question="C1", cv_id="cv-a", n=1, label="x", gold_line=gold_line, cell=parse_cell(raw)
    )


@pytest.mark.parametrize(
    ("gold_line", "raw", "outcome"),
    [
        (9, "9", "agree"),
        (9, "8, 9", "agree"),
        (9, "9?", "agree"),
        (9, "8", "other_line"),
        (9, "-", "not_proven"),
        (9, "?", "not_proven"),
        (None, "9", "added"),
        (None, "9?", "added"),
        (None, "-", "both_no"),
        (None, "", "empty"),
        (9, "", "empty"),
    ],
)
def test_the_outcome_of_a_decision(gold_line: int | None, raw: str, outcome: str) -> None:
    assert _row(gold_line, raw).outcome == outcome


def test_kappa_of_a_known_table() -> None:
    # 10 decisions: gold yes 5, second yes 5, 8 the same -> observed 0.8, expected 0.5, kappa 0.6
    table = [(1, "1")] * 4 + [(1, "-")] + [(None, "1")] + [(None, "-")] * 4
    result = agreement([_row(g, raw) for g, raw in table], unsure_is_yes=True)

    assert (result.same, result.total) == (8, 10)
    assert result.kappa == pytest.approx(0.6)


def test_the_strict_reading_counts_a_question_mark_as_no() -> None:
    found = [_row(1, "1?"), _row(None, "-")]

    assert agreement(found, unsure_is_yes=True).same == 2
    assert agreement(found, unsure_is_yes=False).same == 1


def test_empty_cells_are_left_out_of_the_agreement() -> None:
    result = agreement([_row(1, "1"), _row(None, "-"), _row(None, "")], unsure_is_yes=True)

    assert result.total == 2 and result.kappa == pytest.approx(1.0)


def test_the_answers_must_have_exactly_the_rows_of_the_sheet() -> None:
    key = [
        SheetCv(
            "C1", "cv-a", (Candidate(1, SKILL.format(1), "x"), Candidate(2, SKILL.format(2), "y"))
        )
    ]

    with pytest.raises(ValueError, match="exactly the rows"):
        rows(key, [], {"cv-a": {1: Cell("none")}})
    with pytest.raises(ValueError, match="exactly the rows"):
        rows(key, [], {})


def test_a_gold_skill_missing_from_the_sheet_is_named() -> None:
    key = [SheetCv("C1", "cv-a", (Candidate(1, SKILL.format(1), "x"),))]
    gold = [
        GoldSkill(cv_id="cv-a", uri=SKILL.format(1), label="x", line=3, match="exact"),
        GoldSkill(cv_id="cv-a", uri=SKILL.format(2), label="y", line=4, match="exact"),
        GoldSkill(cv_id="cv-z", uri=SKILL.format(3), label="z", line=5, match="exact"),
    ]

    assert off_sheet(key, gold) == ["cv-a: y"]


def test_the_report_names_both_readings_and_every_decision_that_matters() -> None:
    found = [_row(9, "9?"), _row(9, "8"), _row(9, "-"), _row(None, "4"), _row(None, "-")]

    report = render(found)

    assert "a „?” igen (Q182): 3/5" in report and "szigorúan, a „?” nem: 2/5" in report
    for title in ("ugyanazzal a sorral (marad): 1", "Q183: marad, a gold sorával): 1"):
        assert title in report
    assert "(Q137: kikerül): 1" in report and "(Q184: nem kerül be): 1" in report
    assert "gold 9. sor, a második címkéző: 9?" in report
    assert "zavaró készség): 1" in report


def test_the_command_prints_the_report_and_refuses_a_bad_input(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    key = tmp_path / "items.json"
    key.write_text(
        json.dumps(
            {
                "cvs": [
                    {
                        "question": "C1",
                        "cv_id": "cv-a",
                        "candidates": [{"n": 1, "uri": SKILL.format(1), "label": "x"}],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    gold = tmp_path / "gold.yaml"
    gold.write_text(
        f"- cv_id: cv-a\n  uri: {SKILL.format(1)}\n  label: x\n  line: 3\n  match: exact\n",
        encoding="utf-8",
    )
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps({"cv-a": {"1": "3"}}), encoding="utf-8")

    assert main([str(answers), str(key), str(gold)]) == 0
    assert "ugyanazzal a sorral (marad): 1" in capsys.readouterr().out

    answers.write_text(json.dumps({"cv-a": {"1": "igen"}}), encoding="utf-8")
    assert main([str(answers), str(key), str(gold)]) == 2
    assert "unreadable" in capsys.readouterr().err
    assert main([str(answers)]) == 2


# --- the committed state -------------------------------------------------------------------------


def _c_and_d_cvs() -> set[str]:
    return {
        cv
        for question in load_questions()
        if question.category in {"C", "D"}
        for cv in question.cv_ids
    }


def test_the_sheet_holds_every_c_and_d_cv_and_every_gold_skill_of_them() -> None:
    key = load_key()

    assert {cv.cv_id for cv in key} == _c_and_d_cvs()
    assert off_sheet(key, load_gold_skills()) == []


def test_the_committed_answers_cover_the_sheet() -> None:
    found = rows(load_key(), load_gold_skills(), load_answers())

    assert len(found) == sum(len(cv.candidates) for cv in load_key())
    assert sum(row.cell.kind == "empty" for row in found) <= 1


def test_every_gold_skill_is_one_the_second_person_saw_proven() -> None:
    """Q183, Q184: the gold of C and D is what both people saw proven, whichever line each named."""
    found = rows(load_key(), load_gold_skills(), load_answers())

    assert [row for row in found if row.gold_line is not None and not row.cell.proven] == []


def test_the_report_of_the_reconciliation_is_committed_with_its_numbers() -> None:
    report = (SECOND_LABELLING_DIR / "egyeztetes.md").read_text(encoding="utf-8")

    assert "Cohen-féle kappa 0,85" in report and "kappa 0,73" in report
    assert "(Q137: kikerül): 3" in report
    assert "(Q183: marad, a gold sorával): 3" in report
    assert "(Q184: nem kerül be): 7" in report
