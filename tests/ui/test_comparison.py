"""T-27 AC-10, AC-10b, AC-11: when there is a number and a comparison, and when not.

The UI computes no coverage and no order: both come from the fake API, as the real one sends them
(`None` while a required row waits or a CV was not read to the end). What is tested here is what the
page does with them: it shows a number only for a candidate with nothing waiting, a table only when
every candidate has one, and it names the candidate that keeps the table back. The sentences are
written out here, letter by letter.
"""

from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

from esco_hr_agent.ui.comparison import (
    blockers,
    comparison_rows,
    percent,
    standing,
    waiting_rows,
)
from esco_hr_agent.ui.confirmations import widget_key
from esco_hr_agent.ui.state import TableState
from ui.ui_rig import (
    COOK_URI,
    FakeApi,
    candidate_view,
    confirmations_answer,
    masked_body,
    memory,
    open_table,
    plan_view,
    skill_row,
    skill_uri,
)

COVERAGE = "Megerősített bizonyíték:"


def rows(*, confirmed: int = 0, not_found: int = 0, pending: int = 0) -> list[dict[str, Any]]:
    """Required rows, in this order: confirmed, pending, not found; one optional row each."""
    found = [skill_row(n, state="confirmed", lines=[1]) for n in range(1, confirmed + 1)]
    start = confirmed
    waiting = [skill_row(start + n, state="pending", lines=[2]) for n in range(1, pending + 1)]
    start += pending
    missing = [skill_row(start + n, state="not_found") for n in range(1, not_found + 1)]
    optional = [skill_row(90, required=False, state="confirmed", lines=[3])]
    return [*found, *waiting, *missing, *optional]


def decided(cv_id: str, alias: str, matched: int, total: int) -> dict[str, Any]:
    coverage = round(matched / total, 3)
    return candidate_view(
        cv_id, alias, rows(confirmed=matched, not_found=total - matched), coverage=coverage
    )


def waiting(cv_id: str, alias: str, count: int) -> dict[str, Any]:
    return candidate_view(cv_id, alias, rows(confirmed=1, pending=count, not_found=1))


def ranking(*entries: tuple[str, str, float, int, bool]) -> list[dict[str, Any]]:
    return [
        {"cv_id": cv, "alias": alias, "coverage": coverage, "rank": rank, "tied": tied}
        for cv, alias, coverage, rank, tied in entries
    ]


def shown(app: AppTest) -> list[str]:
    return [element.value for element in app.text]


def table_rows(app: AppTest) -> list[dict[str, Any]]:
    (frame,) = app.dataframe
    return list(frame.value.to_dict("records"))


def numbers_on_the_page(app: AppTest) -> list[str]:
    return [v for v in shown(app) if COVERAGE in v or "%" in v]


# --- AC-10: no number and no table while a required row waits ------------------------------------


def test_ac10_while_a_row_waits_there_is_no_number_no_table_and_the_waiting_one_is_named() -> None:
    app = open_table(FakeApi(), [decided("cv-a", "A jelölt", 3, 4), waiting("cv-b", "B jelölt", 5)])

    assert "B jelölt: még 5 sor vár döntésre, ezért nem hasonlítom össze a jelölteket." in shown(
        app
    )
    assert len(app.dataframe) == 0
    assert "Összehasonlítás" in [s.value for s in app.subheader]


def test_ac10_the_number_of_a_candidate_with_nothing_waiting_shows_and_the_others_have_none() -> (
    None
):
    app = open_table(FakeApi(), [decided("cv-a", "A jelölt", 3, 4), waiting("cv-b", "B jelölt", 5)])

    assert numbers_on_the_page(app) == ["Megerősített bizonyíték: 3 / 4 kötelező készségre (75%)."]


def test_ac10_every_waiting_candidate_is_named_in_upload_order() -> None:
    app = open_table(FakeApi(), [waiting("cv-a", "A jelölt", 2), waiting("cv-b", "B jelölt", 7)])

    reasons = [v for v in shown(app) if "nem hasonlítom össze" in v]

    assert reasons == [
        "A jelölt: még 2 sor vár döntésre, ezért nem hasonlítom össze a jelölteket.",
        "B jelölt: még 7 sor vár döntésre, ezért nem hasonlítom össze a jelölteket.",
    ]
    assert numbers_on_the_page(app) == []


def test_ac10_a_number_that_comes_with_a_waiting_row_is_not_believed() -> None:
    broken = candidate_view("cv-a", "A jelölt", rows(confirmed=1, pending=2), coverage=0.5)
    answer = ranking(("cv-a", "A jelölt", 0.5, 1, True), ("cv-b", "B jelölt", 0.5, 1, True))
    app = open_table(FakeApi(), [broken, decided("cv-b", "B jelölt", 1, 2)], comparison=answer)

    assert numbers_on_the_page(app) == ["Megerősített bizonyíték: 1 / 2 kötelező készségre (50%)."]
    assert len(app.dataframe) == 0
    assert "A jelölt: még 2 sor vár döntésre, ezért nem hasonlítom össze a jelölteket." in shown(
        app
    )


def test_ac10_an_answer_with_a_comparison_while_a_row_waits_is_not_shown() -> None:
    answer = ranking(("cv-a", "A jelölt", 0.75, 1, False), ("cv-b", "B jelölt", 0.5, 2, False))
    candidates = [decided("cv-a", "A jelölt", 3, 4), waiting("cv-b", "B jelölt", 1)]

    app = open_table(FakeApi(), candidates, comparison=answer)

    assert len(app.dataframe) == 0


def test_ac10_one_candidate_alone_has_a_coverage_when_decided_and_no_comparison_section() -> None:
    app = open_table(FakeApi(), [decided("cv-a", "A jelölt", 1, 2)])

    assert numbers_on_the_page(app) == ["Megerősített bizonyíték: 1 / 2 kötelező készségre (50%)."]
    assert not [s for s in app.subheader if s.value == "Összehasonlítás"]
    assert len(app.dataframe) == 0


def test_ac10_the_table_appears_when_the_save_that_decides_the_last_row_comes_back() -> None:
    api = FakeApi()
    app = open_table(api, [decided("cv-a", "A jelölt", 3, 4), waiting("cv-b", "B jelölt", 1)])
    assert len(app.dataframe) == 0
    table = memory(app).table
    assert table is not None
    uri = skill_uri(2)
    app.radio(key=widget_key(table, "decision", "cv-b", uri)).set_value("has_not").run()
    api.saves.append(
        confirmations_answer(
            [decided("cv-a", "A jelölt", 3, 4), decided("cv-b", "B jelölt", 1, 2)],
            comparison=ranking(
                ("cv-a", "A jelölt", 0.75, 1, False), ("cv-b", "B jelölt", 0.5, 2, False)
            ),
        )
    )

    app.button(key=widget_key(memory(app).table, "save-all", "")).click().run()  # type: ignore[arg-type]

    assert not app.exception
    assert [row["Jelölt"] for row in table_rows(app)] == ["A jelölt", "B jelölt"]


# --- AC-10b: a half-read CV, a CV without a skill, a CV that was not assessed --------------------


def half_read(*, pending: int = 0, unread: tuple[int, ...] = (2, 5, 9)) -> dict[str, Any]:
    return candidate_view(
        "cv-b",
        "B jelölt",
        rows(confirmed=1, pending=pending, not_found=2),
        status="partial",
        unread=unread,
    )


def test_ac10b_a_half_read_cv_has_no_number_after_the_decisions_and_the_sentence_says_why() -> None:
    app = open_table(FakeApi(), [decided("cv-a", "A jelölt", 3, 4), half_read()])

    assert (
        "Az önéletrajz 3 sorát nem tudtam feldolgozni, ezért a lefedettséget nem számolom ki. "
        "A sorokat megjelöltem a szövegben."
    ) in shown(app)
    assert numbers_on_the_page(app) == ["Megerősített bizonyíték: 3 / 4 kötelező készségre (75%)."]


def test_ac10b_the_comparison_names_the_candidate_that_was_not_read_to_the_end() -> None:
    answer = ranking(("cv-a", "A jelölt", 0.75, 1, False))
    app = open_table(FakeApi(), [decided("cv-a", "A jelölt", 3, 4), half_read()], comparison=answer)

    reasons = [v for v in shown(app) if "nem hasonlítom össze" in v]

    assert reasons == [
        "B jelölt: az önéletrajzot nem olvastam végig, ezért nem hasonlítom össze a jelölteket."
    ]
    assert len(app.dataframe) == 0


def test_ac10b_the_lines_that_were_not_processed_are_marked_in_the_cv() -> None:
    api = FakeApi()
    api.masked["cv-b"] = masked_body("cv-b", [f"sor {n}" for n in range(1, 10)])
    app = open_table(api, [decided("cv-a", "A jelölt", 3, 4), half_read()])

    text = next(v for v in shown(app) if v.startswith("1   sor 1") and "[nem dolgoztam fel]" in v)

    marked = [line.split()[0] for line in text.splitlines() if line.endswith("[nem dolgoztam fel]")]
    assert marked == ["2", "5", "9"]


def test_ac10b_a_half_read_cv_with_a_waiting_row_says_that_rows_wait_first() -> None:
    app = open_table(FakeApi(), [decided("cv-a", "A jelölt", 3, 4), half_read(pending=2)])

    assert "B jelölt: még 2 sor vár döntésre, ezért nem hasonlítom össze a jelölteket." in shown(
        app
    )
    assert not [v for v in shown(app) if "nem tudtam feldolgozni" in v]


def test_ac10b_a_partial_status_without_unread_lines_still_has_no_number() -> None:
    odd = half_read(unread=())

    app = open_table(FakeApi(), [decided("cv-a", "A jelölt", 3, 4), odd])

    assert (
        "Az önéletrajzot nem tudtam végigolvasni, ezért a lefedettséget nem számolom ki."
        in shown(app)
    )


def test_ac10b_a_cv_with_no_skill_says_so_and_blocks_the_comparison_by_name() -> None:
    nothing = candidate_view("cv-b", "B jelölt", rows(not_found=3))

    app = open_table(FakeApi(), [decided("cv-a", "A jelölt", 3, 4), nothing])

    assert (
        "Ebből az önéletrajzból nem sikerült készséget kinyernem, ezért nincs lefedettségi szám."
        in shown(app)
    )
    assert (
        "B jelölt: nem találtam benne készséget, ezért nem hasonlítom össze a jelölteket."
        in shown(app)
    )
    assert len(app.dataframe) == 0
    assert numbers_on_the_page(app) == ["Megerősített bizonyíték: 3 / 4 kötelező készségre (75%)."]


@pytest.mark.parametrize("status", ["unreadable", "llm_error"])
def test_ac10b_a_cv_that_was_not_assessed_offers_a_new_match_and_blocks_the_comparison(
    status: str,
) -> None:
    api = FakeApi()
    broken = candidate_view("cv-b", "B jelölt", [], status=status)
    app = open_table(api, [decided("cv-a", "A jelölt", 3, 4), broken])

    assert "Ezt az önéletrajzot nem tudtam kiértékelni, ezért nincs hozzá lista." in shown(app)
    assert "B jelölt: nem sikerült kiértékelni, ezért nem hasonlítom össze a jelölteket." in shown(
        app
    )
    assert len(app.dataframe) == 0
    api.messages.append(
        [("final", {"thread_id": "t", "status": "done", "answer": {"text": "x"}, "errors": []})]
    )
    api.plans.append(plan_view("cv_match"))

    app.button(key="new-match-cv-b").click().run()

    (sent,) = api.sent("POST", "/messages")
    assert sent.json["intent_hint"] == "cv_match"


# --- AC-11: the table ----------------------------------------------------------------------------


def test_ac11_the_table_is_in_the_order_of_the_answer_with_rank_coverage_and_optional_skills() -> (
    None
):
    first = decided("cv-a", "A jelölt", 3, 4)
    second = candidate_view(
        "cv-b",
        "B jelölt",
        [*rows(confirmed=2, not_found=2)[:-1], skill_row(90, required=False)],
        coverage=0.5,
    )
    answer = ranking(("cv-a", "A jelölt", 0.75, 1, False), ("cv-b", "B jelölt", 0.5, 2, False))

    app = open_table(FakeApi(), [second, first], comparison=answer)

    assert table_rows(app) == [
        {
            "Helyezés": "1.",
            "Jelölt": "A jelölt",
            "Kötelező lefedettség": "3 / 4 (75%)",
            "Opcionális (megvan / összes)": "1 / 1",
        },
        {
            "Helyezés": "2.",
            "Jelölt": "B jelölt",
            "Kötelező lefedettség": "2 / 4 (50%)",
            "Opcionális (megvan / összes)": "0 / 1",
        },
    ]


def test_ac11_equal_coverage_is_a_tie_and_the_next_rank_skips() -> None:
    candidates = [
        decided("cv-a", "A jelölt", 2, 4),
        decided("cv-b", "B jelölt", 2, 4),
        decided("cv-c", "C jelölt", 1, 4),
    ]
    answer = ranking(
        ("cv-a", "A jelölt", 0.5, 1, True),
        ("cv-b", "B jelölt", 0.5, 1, True),
        ("cv-c", "C jelölt", 0.25, 3, False),
    )

    app = open_table(FakeApi(), candidates, comparison=answer)

    assert [row["Helyezés"] for row in table_rows(app)] == [
        "1. (holtverseny)",
        "1. (holtverseny)",
        "3.",
    ]


def test_ac11_the_optional_skills_are_next_to_the_coverage_and_decide_nothing() -> None:
    plain_one = candidate_view("cv-a", "A jelölt", rows(confirmed=1, not_found=1), coverage=0.5)
    rich = candidate_view(
        "cv-b",
        "B jelölt",
        [
            *rows(confirmed=1, not_found=1)[:-1],
            *[skill_row(80 + n, required=False, state="confirmed", lines=[1]) for n in range(5)],
        ],
        coverage=0.5,
    )
    answer = ranking(("cv-a", "A jelölt", 0.5, 1, True), ("cv-b", "B jelölt", 0.5, 1, True))

    app = open_table(FakeApi(), [plain_one, rich], comparison=answer)

    table = table_rows(app)
    assert [row["Opcionális (megvan / összes)"] for row in table] == ["1 / 1", "5 / 5"]
    assert [row["Helyezés"] for row in table] == ["1. (holtverseny)"] * 2


def test_ac11_there_is_no_summary_written_by_a_model_and_no_button_that_asks_for_one() -> None:
    answer = ranking(("cv-a", "A jelölt", 0.75, 1, False), ("cv-b", "B jelölt", 0.5, 2, False))
    api = FakeApi()
    app = open_table(
        api,
        [decided("cv-a", "A jelölt", 3, 4), decided("cv-b", "B jelölt", 2, 4)],
        comparison=answer,
    )

    labels = [b.label.lower() for b in app.button]

    assert not [label for label in labels if "összefoglal" in label or "magyaráz" in label]
    assert api.sent("POST", "/messages") == []
    assert (
        "Az opcionális készségek csak tájékoztatnak, a sorrendet nem befolyásolják. "
        "A döntést te hozod."
    ) in [c.value for c in app.caption]


def test_ac11_the_table_has_no_chart_no_metric_and_no_colour() -> None:
    answer = ranking(("cv-a", "A jelölt", 0.75, 1, False), ("cv-b", "B jelölt", 0.5, 2, False))
    app = open_table(
        FakeApi(),
        [decided("cv-a", "A jelölt", 3, 4), decided("cv-b", "B jelölt", 2, 4)],
        comparison=answer,
    )

    assert not app.metric
    assert COOK_URI not in str(app.main)


# --- the pure parts ------------------------------------------------------------------------------


def test_the_standing_of_a_candidate_names_the_first_reason_that_applies() -> None:
    assert standing(candidate_view("c", "a", [], status="llm_error")) == "blocked"
    assert standing(candidate_view("c", "a", [], status="unreadable")) == "blocked"
    assert standing(waiting("c", "a", 1)) == "waiting"
    assert standing(candidate_view("c", "a", rows(pending=1), status="partial")) == "waiting"
    assert standing(decided("c", "a", 1, 2)) == "ready"
    assert standing(candidate_view("c", "a", rows(not_found=1))) == "no_skill"
    assert standing(candidate_view("c", "a", rows(not_found=1), status="partial")) == "unread"
    assert standing(candidate_view("c", "a", rows(not_found=1), unread=[3])) == "unread"
    broken = candidate_view("c", "a", rows(pending=1), coverage=0.5)
    assert standing(broken) == "waiting"


def test_an_optional_row_that_waits_is_not_a_waiting_row() -> None:
    optional = skill_row(1, required=False, state="pending", lines=[1])
    assert waiting_rows(candidate_view("c", "a", [optional])) == 0


def test_a_coverage_of_a_wrong_type_is_no_number() -> None:
    odd = candidate_view("c", "a", rows(confirmed=1))
    for value in ("0.5", True, None):
        odd["gap"]["essential_coverage"] = value
        assert standing(odd) == "no_skill"
    odd["gap"]["essential_coverage"] = 0
    assert standing(odd) == "ready"


def test_the_blockers_are_one_sentence_per_candidate_in_order() -> None:
    candidates = [
        waiting("a", "A jelölt", 4),
        decided("b", "B jelölt", 1, 2),
        candidate_view("c", "C jelölt", [], status="llm_error"),
    ]

    assert blockers(candidates) == [
        "A jelölt: még 4 sor vár döntésre, ezért nem hasonlítom össze a jelölteket.",
        "C jelölt: nem sikerült kiértékelni, ezért nem hasonlítom össze a jelölteket.",
    ]
    assert blockers([decided("b", "B jelölt", 1, 2), decided("d", "D jelölt", 2, 2)]) == []


def test_the_rows_of_the_table_follow_the_answer_and_skip_nothing() -> None:
    table = TableState.of(
        COOK_URI,
        [decided("a", "A jelölt", 1, 2)],
        ranking(("a", "A jelölt", 0.5, 1, False), ("zz", "Ismeretlen", 0.1, 2, False)),
        [],
    )

    cells = comparison_rows(table)

    assert [row["Jelölt"] for row in cells] == ["A jelölt", "Ismeretlen"]
    assert cells[1]["Kötelező lefedettség"] == ""


@pytest.mark.parametrize(
    ("matched", "total", "expected"),
    [(0, 5, 0), (1, 3, 33), (2, 3, 67), (10, 26, 38), (1, 8, 13), (5, 5, 100), (0, 0, 0)],
)
def test_the_percent_is_a_whole_number_rounded_half_up(
    matched: int, total: int, expected: int
) -> None:
    assert percent(matched, total) == expected


def test_with_every_number_but_no_comparison_from_the_api_the_page_says_so() -> None:
    """The API leaves the order out only while something waits; if it is missing anyway, the
    section says that there is none instead of showing an empty header."""
    app = open_table(
        FakeApi(), [decided("cv-a", "A jelölt", 1, 2), decided("cv-b", "B jelölt", 2, 2)]
    )

    assert len(app.dataframe) == 0
    assert "Az összehasonlítás most nem érhető el." in shown(app)
