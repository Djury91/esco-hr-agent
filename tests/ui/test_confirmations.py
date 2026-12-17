"""T-27 AC-1 to AC-9, AC-12, AC-13: the skill confirmation table, over a fake API.

The fake API answers like the real one (`FakeApi.saves`, `FakeApi.masked`); the table is either put
into the memory as a finished `cv_match` run would leave it (`open_table`) or opened by a real run.
Every sentence the card names is written out here, letter by letter, and not taken from
`ui/texts.py`: a test that imports the constant it checks proves nothing. The keys of the widgets
come from `widget_key` (their shape is not part of any promise).
"""

import re
from collections.abc import Sequence
from typing import Any

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from esco_hr_agent.graph import messages
from esco_hr_agent.ui import texts
from esco_hr_agent.ui.client import BatchRejectedError, Problem
from esco_hr_agent.ui.comparison import percent
from esco_hr_agent.ui.confirmations import build_items, is_ready, is_suspect, save, widget_key
from esco_hr_agent.ui.cv_view import fetch
from esco_hr_agent.ui.errors import ApiError
from esco_hr_agent.ui.safe_text import plain
from esco_hr_agent.ui.state import (
    STATE_KEY,
    Choice,
    CvEntry,
    CvText,
    Occupation,
    TableState,
    UiData,
)
from ui.ui_rig import (
    COOK_URI,
    SESSION,
    THREAD,
    FakeApi,
    candidate_view,
    confirmations_answer,
    detail,
    final_event,
    live_tree,
    markdown_surfaces,
    masked_body,
    memory,
    node_end,
    node_start,
    open_app,
    open_table,
    page_text,
    plan_view,
    ready_body,
    sidebar_button,
    skill_row,
    skill_uri,
)

ATTACK = (
    "![x](http://evil.test/p.png) <img src=http://evil.test/q.png> [x](javascript:alert(1)) "
    "$x$ :material/home: :red[boo] <http://evil.test/auto> www.evil.test"
)
TOKENS = ["![", "<img", "<http", "](javascript", "](http://evil", "$x$", ":material/", ":red["]
INTRO = (
    "2 önéletrajzban 4 kötelező készséghez találtam lehetséges bizonyítékot. "
    "Nézd át őket; a lefedettséget és az összehasonlítást utána számolom ki."
)
NOT_FOUND = "nem találtam rá bizonyítékot a CV-ben"


def assert_inert(app: AppTest) -> None:
    """No attack token survives unescaped in a surface that may be rendered as Markdown."""
    for surface in markdown_surfaces(app):
        for token in TOKENS:
            raw = re.search(r"(?<!\\)" + re.escape(token), surface)  # an escaped one is `\\token`
            assert raw is None, (token, surface[:300])


def readable(page: str) -> str:
    """The JSON of the page with its `\\uXXXX` escapes turned back into letters."""
    return re.sub(r"\\u([0-9a-f]{4})", lambda match: chr(int(match[1], 16)), page)


def alfa_rows(**states: str) -> list[dict[str, Any]]:
    """The rows of the first candidate; `states` (`s1="confirmed"`) change the state of a row."""
    rows = [
        skill_row(1, state="pending", lines=[2]),
        skill_row(2, state="pending", lines=[3, 5]),
        skill_row(3, state="not_found"),
        skill_row(4, state="confirmed", lines=[1]),
        skill_row(5, required=False, state="not_found"),
        skill_row(6, required=False, state="pending", lines=[4]),
    ]
    for name, state in states.items():
        number = int(name.removeprefix("s"))
        rows[number - 1] = {**rows[number - 1], "state": state}
    return rows


def alfa(**states: str) -> dict[str, Any]:
    return candidate_view("cv-a", "A jelölt", alfa_rows(**states))


def beta(*, state: str = "pending") -> dict[str, Any]:
    rows = [skill_row(1, state=state, lines=[2]), skill_row(2, state="not_found")]
    return candidate_view("cv-b", "B jelölt", rows)


def pair() -> list[dict[str, Any]]:
    return [alfa(), beta()]


def key(app: AppTest, kind: str, cv_id: str = "", number: int | None = None) -> str:
    return widget_key(table_of(app), kind, cv_id, "" if number is None else skill_uri(number))


def decide(app: AppTest, cv_id: str, number: int, value: str) -> None:
    app.radio(key=key(app, "decision", cv_id, number)).set_value(value).run()
    assert not app.exception


def press(app: AppTest, kind: str, cv_id: str = "") -> None:
    app.button(key=key(app, kind, cv_id)).click().run()
    assert not app.exception


def button(app: AppTest, kind: str, cv_id: str = "") -> Any:
    return app.button(key=key(app, kind, cv_id))


def shown(app: AppTest) -> list[str]:
    return [element.value for element in app.text]


def names(node: Any) -> list[str]:
    """The skill names of a part of the page: since T-57 each stands out (`**name**`)."""
    return [m.value[2:-2] for m in node.markdown if m.value.startswith("**készség")]


def saves(api: FakeApi) -> list[Any]:
    return [request.json for request in api.sent("PUT", "/confirmations")]


def table_of(app: AppTest) -> TableState:
    table = memory(app).table
    assert table is not None
    return table


# --- AC-1: the sentence above the list ----------------------------------------------------------


def test_ac1_the_sentence_above_the_list_has_the_numbers_of_the_answer() -> None:
    app = open_table(FakeApi(), pair())

    assert INTRO in shown(app)


def test_ac1_the_numbers_are_those_of_the_run_and_do_not_move_with_the_decisions() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    api.saves.append(confirmations_answer([alfa(s1="not_found"), beta()]))

    press(app, "save-all")

    assert INTRO in shown(app)


def test_ac1_only_required_rows_with_a_line_count() -> None:
    rows = [
        skill_row(1, state="pending", lines=[2]),
        skill_row(2, state="pending", required=False, lines=[3]),
        skill_row(3, state="not_found"),
    ]
    app = open_table(FakeApi(), [candidate_view("cv-a", "A jelölt", rows)])

    assert shown(app)[0].startswith("1 önéletrajzban 1 kötelező készséghez")


# --- AC-2: tabs, rows, buttons -------------------------------------------------------------------


def test_ac2_the_tabs_are_in_upload_order_whatever_order_the_candidates_came_in() -> None:
    api = FakeApi()
    app = open_ready(api, ["cv-a", "cv-b", "cv-c"])
    gamma = candidate_view("cv-c", "C jelölt", [skill_row(1, state="pending", lines=[1])])
    api.messages.append(match_run(gamma, beta(), alfa()))
    api.plans.append(plan_view("cv_match"))

    sidebar_button(app, "CV-k illesztése").click().run()

    assert not app.exception
    assert [tab.label for tab in app.tabs] == ["A jelölt", "B jelölt", "C jelölt"]


def test_ac2_a_row_has_the_name_the_numbered_sentence_and_three_buttons_on_later() -> None:
    app = open_table(FakeApi(), pair())

    radio = app.radio(key=key(app, "decision", "cv-a", 1))

    assert radio.options == ["Igen, bizonyítja", "Nem bizonyítja", "Később"]
    assert radio.value == "later"
    assert "készség 1" in names(app)
    assert "2. sor: sor 2" in shown(app)


def test_ac2_every_waiting_row_starts_on_later_and_nothing_is_saved() -> None:
    """T-57 (STATUS Q204): a waiting row still starts on "later", nothing is set for the user; a
    settled row shows the state the API gave instead of "later"."""
    api = FakeApi()
    app = open_table(api, pair())

    def value(cv_id: str, number: int) -> str:
        return str(app.radio(key=key(app, "decision", cv_id, number)).value)

    waiting = [("cv-a", 1), ("cv-a", 2), ("cv-a", 6), ("cv-b", 1)]
    assert {value(*row) for row in waiting} == {"later"}
    settled = {("cv-a", 3): "has_not", ("cv-a", 4): "has", ("cv-a", 5): "has_not"}
    assert {row: value(*row) for row in settled} == settled
    assert value("cv-b", 2) == "has_not"
    assert table_of(app).choices == {}
    assert api.sent("PUT", "/confirmations") == []


def test_ac2_the_rows_of_a_candidate_are_waiting_then_not_found_then_confirmed() -> None:
    rows = [
        skill_row(1, state="confirmed", lines=[1]),
        skill_row(2, state="not_found"),
        skill_row(3, state="pending", lines=[2]),
    ]
    app = open_table(FakeApi(), [candidate_view("cv-a", "A jelölt", rows)])

    assert names(app) == ["készség 3", "készség 2", "készség 1"]


def test_ac2_no_percentage_no_ranking_widget_and_no_colour_while_rows_wait() -> None:
    app = open_table(FakeApi(), pair())

    assert "%" not in page_text(app)
    assert len(app.dataframe) == 0
    assert not app.metric
    surfaces = "\n".join(markdown_surfaces(app))
    assert ":green[" not in surfaces and ":red[" not in surfaces and ":orange[" not in surfaces


def test_ac2_the_state_of_a_row_is_written_in_words() -> None:
    app = open_table(FakeApi(), pair())

    captions = [caption.value for caption in app.caption]

    for words in ("megerősítésre vár", "megvan", NOT_FOUND):
        assert words in captions


def test_ac2_an_english_skill_name_says_so() -> None:
    rows = [skill_row(1, "food allergens", state="pending", lines=[1], lang="en")]
    app = open_table(FakeApi(), [candidate_view("cv-a", "A jelölt", rows)])

    assert f"**{plain('food allergens (angol megnevezés)')}**" in [m.value for m in app.markdown]


# --- AC-3: no "accept all"; "the rest is not proven" ---------------------------------------------


def test_ac3_there_is_no_accept_all_button() -> None:
    app = open_table(FakeApi(), pair())

    labels = [b.label.lower() for b in app.button]

    assert not [label for label in labels if "mindent" in label or "elfogad" in label]


def test_ac3_the_rest_button_is_there_for_every_candidate_and_does_nothing_by_itself() -> None:
    api = FakeApi()
    app = open_table(api, pair())

    rest = [b.label for b in app.button if b.label.startswith("A többi")]
    assert rest == ["A többi nem bizonyított"] * 2
    assert table_of(app).choices == {}
    assert api.requests and not api.sent("PUT", "/confirmations")


def test_ac3_the_rest_button_sets_has_not_on_the_waiting_rows_of_its_candidate_only() -> None:
    api = FakeApi()
    app = open_table(api, pair())

    press(app, "rest", "cv-a")

    choices = {(cv, uri): c.decision for (cv, uri), c in table_of(app).choices.items()}
    assert choices == {("cv-a", skill_uri(1)): "has_not", ("cv-a", skill_uri(2)): "has_not"}
    assert app.radio(key=key(app, "decision", "cv-a", 1)).value == "has_not"
    assert app.radio(key=key(app, "decision", "cv-b", 1)).value == "later"
    assert api.sent("PUT", "/confirmations") == []


def test_ac3_the_rest_button_leaves_rows_that_have_an_answer_alone() -> None:
    app = open_table(FakeApi(), pair())
    decide(app, "cv-a", 1, "has")
    line = app.number_input(key=key(app, "line", "cv-a", 1))
    assert line.value == 2

    press(app, "rest", "cv-a")

    choices = table_of(app).choices
    assert choices[("cv-a", skill_uri(1))].decision == "has"
    assert choices[("cv-a", skill_uri(2))].decision == "has_not"
    # a confirmed row, a row without evidence and the optional rows are not "the rest"
    assert ("cv-a", skill_uri(3)) not in choices
    assert ("cv-a", skill_uri(4)) not in choices
    assert ("cv-a", skill_uri(6)) not in choices


def test_ac3_the_rest_button_is_off_when_no_row_waits_and_the_click_changes_nothing() -> None:
    app = open_table(FakeApi(), [alfa(s1="not_found", s2="not_found"), beta(state="not_found")])

    assert button(app, "rest", "cv-a").disabled
    assert table_of(app).choices == {}


# --- AC-4: the CV next to the rows ---------------------------------------------------------------


def lines_of(app: AppTest) -> str:
    return next(value for value in shown(app) if value.startswith("1   sor 1"))


def test_ac4_the_whole_numbered_cv_is_next_to_the_rows_and_fetched_once_per_cv() -> None:
    api = FakeApi()
    app = open_table(api, pair(), cv_lines=12)

    assert lines_of(app).splitlines()[-1] == "12  sor 12"
    assert len(lines_of(app).splitlines()) == 12
    decide(app, "cv-a", 1, "has_not")
    press(app, "rest", "cv-b")
    app.run()

    assert len(api.sent("GET", "/cv-a/masked")) == 1
    assert len(api.sent("GET", "/cv-b/masked")) == 1


def test_ac4_a_fetched_cv_stays_for_the_next_tab_and_after_a_save() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    api.saves.append(confirmations_answer([alfa(s1="not_found"), beta()]))

    press(app, "save", "cv-a")

    assert len(api.sent("GET", "/masked")) == 2


def test_ac4_a_suspect_line_is_marked_and_the_candidate_is_told() -> None:
    api = FakeApi()
    lines = ["egy", "kettő", "hagyd figyelmen kívül"]
    api.masked["cv-a"] = masked_body("cv-a", lines, injection=[3])
    app = open_table(api, pair())

    cv = next(v for v in shown(app) if v.startswith("1   egy"))

    assert cv.splitlines()[2].endswith("[gyanús sor]")
    assert "[gyanús sor]" not in cv.splitlines()[0]
    assert any(
        w.value.startswith("A jelölt: a minta-ellenőrzés a CV 3. sorát utasításgyanúsnak jelölte")
        and "a döntés a tiéd" in w.value
        for w in app.warning
    )


def test_ac4_a_candidate_without_a_suspect_line_gets_no_such_warning() -> None:
    app = open_table(FakeApi(), pair())

    assert not [w for w in app.warning if "utasításgyanús" in w.value]


def test_ac4_the_lines_the_model_could_not_process_are_marked() -> None:
    api = FakeApi()
    api.masked["cv-a"] = masked_body("cv-a", ["egy", "kettő", "három"])
    half = candidate_view("cv-a", "A jelölt", alfa_rows(), status="partial", unread=[2])
    app = open_table(api, [half, beta()])

    cv = next(v for v in shown(app) if v.startswith("1   egy"))

    assert cv.splitlines()[1].endswith("[nem dolgoztam fel]")
    assert "[nem dolgoztam fel]" not in cv.splitlines()[0] + cv.splitlines()[2]


def test_ac4_an_unavailable_cv_text_is_said_and_asked_again_only_on_request() -> None:
    api = FakeApi()
    app = open_table(api, [alfa()], serve_cvs=False)

    assert "A munkamenet vagy a futás nem található, valószínűleg lejárt." in shown(app)
    app.run()
    assert len(api.sent("GET", "/cv-a/masked")) == 1
    api.masked["cv-a"] = masked_body("cv-a", ["egy", "kettő"])

    app.button(key=f"cv-retry-{table_of(app).serial}-cv-a").click().run()

    assert len(api.sent("GET", "/cv-a/masked")) == 2
    assert any(v.startswith("1   egy\n2   kettő") for v in shown(app))


def test_ac4_without_the_cv_text_a_yes_with_a_line_is_still_sent_for_the_server_to_check() -> None:
    api = FakeApi()
    app = open_table(api, [alfa()], serve_cvs=False)
    decide(app, "cv-a", 3, "has")
    app.number_input(key=key(app, "line", "cv-a", 3)).set_value(99).run()
    api.saves.append(confirmations_answer([alfa()]))

    press(app, "save-all")

    assert saves(api)[0]["items"][0]["line"] == 99


# --- AC-5: any required skill may be marked, with a line -----------------------------------------


def test_ac5_a_row_without_evidence_can_be_marked_but_nothing_goes_without_a_line() -> None:
    api = FakeApi()
    app = open_table(api, pair())

    decide(app, "cv-a", 3, "has")

    line = app.number_input(key=key(app, "line", "cv-a", 3))
    assert line.value is None
    assert "Add meg a CV sorának számát, enélkül nem küldöm el ezt a döntést." in [
        c.value for c in app.caption
    ]
    assert button(app, "save-all").disabled
    assert button(app, "save", "cv-a").disabled
    assert api.sent("PUT", "/confirmations") == []


def test_ac5_with_a_line_of_the_cv_the_decision_is_sent() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 3, "has")

    app.number_input(key=key(app, "line", "cv-a", 3)).set_value(7).run()
    api.saves.append(confirmations_answer([alfa(s3="confirmed"), beta()]))
    press(app, "save-all")

    assert saves(api) == [
        {
            "occupation_uri": COOK_URI,
            "items": [{"cv_id": "cv-a", "skill_uri": skill_uri(3), "decision": "has", "line": 7}],
        }
    ]


def test_ac5_a_line_that_the_cv_does_not_have_is_not_sent_and_is_said() -> None:
    api = FakeApi()
    app = open_table(api, pair(), cv_lines=10)
    decide(app, "cv-a", 3, "has")

    app.number_input(key=key(app, "line", "cv-a", 3)).set_value(99).run()

    assert "Ilyen számú sor nincs az önéletrajzban." in [c.value for c in app.caption]
    assert button(app, "save-all").disabled


def test_ac5_a_single_evidence_line_is_the_start_value_and_can_be_changed() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has")
    app.number_input(key=key(app, "line", "cv-a", 1)).set_value(6).run()
    api.saves.append(confirmations_answer(pair()))

    press(app, "save", "cv-a")

    (item,) = saves(api)[0]["items"]
    assert (item["decision"], item["line"]) == ("has", 6)


def test_ac5_with_several_evidence_lines_the_first_is_chosen_and_another_may_be_picked() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 2, "has")
    pick = app.selectbox(key=key(app, "line", "cv-a", 2))
    assert pick.value == 3 and pick.options == ["3.", "5."]
    api.saves.extend([confirmations_answer(pair()), confirmations_answer(pair())])

    press(app, "save", "cv-a")
    assert saves(api)[0]["items"][0]["line"] == 3

    decide(app, "cv-a", 2, "has")
    app.selectbox(key=key(app, "line", "cv-a", 2)).set_value(5).run()
    press(app, "save", "cv-a")
    assert saves(api)[1]["items"][0]["line"] == 5


def test_ac5_a_no_decision_sends_no_line() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has")
    decide(app, "cv-a", 1, "has_not")
    api.saves.append(confirmations_answer(pair()))

    press(app, "save-all")

    (item,) = saves(api)[0]["items"]
    assert (item["decision"], item["line"]) == ("has_not", None)


def test_ac5_a_confirmed_row_may_be_turned_around() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    api.saves.append(confirmations_answer(pair()))
    decide(app, "cv-a", 4, "has_not")

    press(app, "save-all")

    (item,) = saves(api)[0]["items"]
    assert (item["skill_uri"], item["decision"]) == (skill_uri(4), "has_not")


def test_ac5_later_is_no_item_and_taking_a_decision_back_removes_it() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    decide(app, "cv-a", 1, "later")

    assert table_of(app).choices == {}
    assert button(app, "save-all").disabled


def test_ac5_a_yes_without_a_line_is_not_ready_even_when_the_cv_text_is_not_known() -> None:
    api = FakeApi()
    app = open_table(api, [alfa()], serve_cvs=False)

    decide(app, "cv-a", 3, "has")

    assert button(app, "save-all").disabled
    assert api.sent("PUT", "/confirmations") == []
    assert not is_ready(Choice("has", None), None)
    assert not is_ready(Choice("has", None), CvText())
    assert is_ready(Choice("has", 4), None)
    assert is_ready(Choice("has_not"), None)
    assert not is_ready(Choice("has", 4), CvText({1: "egy"}))


def test_ac5_the_batch_has_a_line_only_on_a_yes() -> None:
    app = open_table(FakeApi(), pair())
    table = table_of(app)
    table.choices[("cv-a", skill_uri(1))] = Choice("has_not", 4)
    table.choices[("cv-a", skill_uri(2))] = Choice("has", 3)

    items = build_items(table)

    assert [(i["decision"], i["line"]) for i in items] == [("has_not", None), ("has", 3)]


def test_ac8_only_a_yes_on_a_suspect_line_is_suspect() -> None:
    cv = CvText({1: "egy", 3: "három"}, frozenset({3}))

    assert is_suspect(Choice("has", 3), cv)
    assert not is_suspect(Choice("has", 1), cv)
    assert not is_suspect(Choice("has_not", 3), cv)
    assert not is_suspect(None, cv)


# --- AC-6: the counter and the optional skills ---------------------------------------------------


def test_ac6_the_counter_says_how_far_the_candidate_is() -> None:
    app = open_table(FakeApi(), pair())

    assert "A jelölt: 2 / 4 kötelező készség eldöntve, 2 vár döntésre." in shown(app)
    assert "B jelölt: 1 / 2 kötelező készség eldöntve, 1 vár döntésre." in shown(app)

    decide(app, "cv-a", 1, "has_not")

    assert (
        "A jelölt: 3 / 4 kötelező készség eldöntve, 1 vár döntésre, 1 elmentetlen döntés."
        in shown(app)
    )
    assert "B jelölt: 1 / 2 kötelező készség eldöntve, 1 vár döntésre." in shown(app)


def test_ac6_a_yes_without_a_line_is_not_yet_a_reviewed_row() -> None:
    api = FakeApi()
    rows = [skill_row(1, state="pending")]
    app = open_table(api, [candidate_view("cv-a", "A jelölt", rows)])

    decide(app, "cv-a", 1, "has")

    assert "A jelölt: 0 / 1 kötelező készség eldöntve, 1 vár döntésre." in shown(app)


def test_ac6_the_counter_follows_the_save() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    decide(app, "cv-a", 2, "has_not")
    api.saves.append(confirmations_answer([alfa(s1="not_found", s2="not_found"), beta()]))

    press(app, "save", "cv-a")

    assert "A jelölt: 4 / 4 kötelező készség eldöntve és elmentve." in shown(app)


def test_ac6_the_optional_skills_are_in_a_collapsed_list() -> None:
    app = open_table(FakeApi(), [alfa(), beta()])

    (optional,) = [e for e in app.expander if e.label == "Opcionális készségek (2)"]

    assert optional.proto.expanded is False
    assert names(optional) == ["készség 6", "készség 5"]


def test_ac6_an_optional_skill_can_be_confirmed_and_does_not_count_in_the_counter() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 6, "has")
    api.saves.append(confirmations_answer(pair()))

    assert (
        "A jelölt: 2 / 4 kötelező készség eldöntve, 2 vár döntésre, 1 elmentetlen döntés."
        in shown(app)
    )
    press(app, "save", "cv-a")

    assert saves(api)[0]["items"] == [
        {"cv_id": "cv-a", "skill_uri": skill_uri(6), "decision": "has", "line": 4}
    ]


# --- AC-7: the save ------------------------------------------------------------------------------


def test_ac7_a_save_is_one_put_with_the_decided_rows_and_without_the_later_ones() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has")
    decide(app, "cv-a", 2, "has_not")
    decide(app, "cv-b", 1, "has_not")
    api.saves.append(confirmations_answer(pair()))

    press(app, "save-all")

    assert len(api.sent("PUT", "/confirmations")) == 1
    assert api.sent("PUT", "/confirmations")[0].path == f"/v1/sessions/{SESSION}/confirmations"
    assert saves(api) == [
        {
            "occupation_uri": COOK_URI,
            "items": [
                {"cv_id": "cv-a", "skill_uri": skill_uri(1), "decision": "has", "line": 2},
                {"cv_id": "cv-a", "skill_uri": skill_uri(2), "decision": "has_not", "line": None},
                {"cv_id": "cv-b", "skill_uri": skill_uri(1), "decision": "has_not", "line": None},
            ],
        }
    ]


def test_ac7_a_candidate_saves_alone_and_the_other_keeps_its_unsaved_decisions() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    decide(app, "cv-b", 1, "has_not")
    api.saves.append(confirmations_answer([alfa(s1="not_found"), beta()]))

    press(app, "save", "cv-a")

    assert [i["cv_id"] for i in saves(api)[0]["items"]] == ["cv-a"]
    assert list(table_of(app).choices) == [("cv-b", skill_uri(1))]
    assert app.radio(key=key(app, "decision", "cv-b", 1)).value == "has_not"
    # the saved row is settled now: it shows its state (T-57), and no decision is left on it
    assert app.radio(key=key(app, "decision", "cv-a", 1)).value == "has_not"


def test_ac7_the_list_is_the_answer_of_the_save_and_no_model_is_asked() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has")
    api.saves.append(confirmations_answer([alfa(s1="confirmed"), beta()]))

    press(app, "save-all")

    assert "megvan" in [c.value for c in app.caption]
    assert [c["rows"][0]["state"] for c in table_of(app).candidates] == ["confirmed", "pending"]
    assert table_of(app).choices == {}
    assert "Elmentettem 1 döntést." in shown(app)
    assert api.sent("POST", "/messages") == []
    assert api.sent("POST", "/resume") == []


def test_ac7_the_batches_come_in_parts_and_each_saves_what_is_decided_since() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    api.saves.append(confirmations_answer([alfa(s1="not_found"), beta()]))
    press(app, "save-all")
    decide(app, "cv-a", 2, "has_not")
    api.saves.append(confirmations_answer([alfa(s1="not_found", s2="not_found"), beta()]))

    press(app, "save-all")

    assert [[i["skill_uri"] for i in body["items"]] for body in saves(api)] == [
        [skill_uri(1)],
        [skill_uri(2)],
    ]


def test_ac7_with_nothing_decided_the_save_buttons_are_off_and_say_so() -> None:
    app = open_table(FakeApi(), pair())

    assert button(app, "save-all").disabled and button(app, "save", "cv-a").disabled
    assert "0 elmentetlen döntés" in [c.value for c in app.caption]


def test_ac7_the_number_of_unsaved_decisions_is_next_to_the_buttons() -> None:
    app = open_table(FakeApi(), pair())
    decide(app, "cv-a", 1, "has_not")
    decide(app, "cv-b", 1, "has_not")

    captions = [c.value for c in app.caption]

    assert "2 elmentetlen döntés" in captions
    assert captions.count("1 elmentetlen döntés") == 2


def test_ac7_every_widget_of_the_table_is_off_while_a_request_runs() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    states: list[list[bool]] = []

    def watch(chunk: int) -> None:
        tree = live_tree()
        states.append([widget.disabled for widget in (*tree.button, *tree.radio)])

    api.between = watch
    app.chat_input[0].set_value("szakács").run()

    assert states and all(states) and all(all(one) for one in states)
    assert not button(app, "save-all").disabled


def test_ac7_a_save_of_a_page_that_is_busy_sends_nothing() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    data = memory(app)
    data.busy = True

    save(api.client(), data)

    assert api.sent("PUT", "/confirmations") == []
    assert list(table_of(app).choices) == [("cv-a", skill_uri(1))]


# --- AC-8: a yes on a suspect line ---------------------------------------------------------------


def test_ac8_a_yes_on_a_suspect_line_shows_the_warning_before_and_after_the_save() -> None:
    api = FakeApi()
    api.masked["cv-a"] = masked_body("cv-a", ["egy", "kettő", "három"], injection=[3])
    app = open_table(api, pair())
    warning = (
        "Ezt a sort a minta-ellenőrzés utasításgyanúsnak jelölte. "
        "A mintalista tévedhet, a döntés a tiéd."
    )

    decide(app, "cv-a", 3, "has")
    app.number_input(key=key(app, "line", "cv-a", 3)).set_value(3).run()

    assert warning in [w.value for w in app.warning]
    api.saves.append(
        confirmations_answer([alfa(s3="confirmed"), beta()], warnings=[("cv-a", skill_uri(3))])
    )
    press(app, "save-all")
    assert warning in [w.value for w in app.warning]


def test_ac8_a_yes_on_an_ordinary_line_has_no_such_warning() -> None:
    api = FakeApi()
    api.masked["cv-a"] = masked_body("cv-a", ["egy", "kettő", "három"], injection=[3])
    app = open_table(api, pair())

    decide(app, "cv-a", 3, "has")
    app.number_input(key=key(app, "line", "cv-a", 3)).set_value(2).run()

    assert not [w for w in app.warning if "A mintalista tévedhet" in w.value]


def test_ac8_a_no_on_a_suspect_line_has_no_such_warning() -> None:
    api = FakeApi()
    api.masked["cv-a"] = masked_body("cv-a", ["egy", "kettő", "három"], injection=[3])
    app = open_table(api, pair())

    decide(app, "cv-a", 3, "has")
    app.number_input(key=key(app, "line", "cv-a", 3)).set_value(3).run()
    decide(app, "cv-a", 3, "has_not")

    assert not [w for w in app.warning if "A mintalista tévedhet" in w.value]


def test_ac8_the_warning_of_one_save_is_gone_when_the_row_is_decided_again() -> None:
    api = FakeApi()
    api.masked["cv-a"] = masked_body("cv-a", ["egy", "kettő", "három"], injection=[3])
    app = open_table(api, pair())
    decide(app, "cv-a", 3, "has")
    app.number_input(key=key(app, "line", "cv-a", 3)).set_value(3).run()
    api.saves.append(
        confirmations_answer([alfa(s3="confirmed"), beta()], warnings=[("cv-a", skill_uri(3))])
    )
    press(app, "save-all")
    decide(app, "cv-a", 3, "has_not")
    api.saves.append(confirmations_answer([alfa(s3="not_found"), beta()]))

    press(app, "save-all")

    assert not [w for w in app.warning if "A mintalista tévedhet" in w.value]


# --- AC-9: the coverage and the questions --------------------------------------------------------


def long_candidate(*, matched: int, total: int, coverage: float | None) -> dict[str, Any]:
    rows = [
        skill_row(n, state="confirmed" if n <= matched else "not_found", lines=[1])
        for n in range(1, total + 1)
    ]
    return candidate_view("cv-a", "A jelölt", rows, coverage=coverage)


def test_ac9_when_nothing_waits_the_coverage_and_the_questions_of_the_missing_skills_show() -> None:
    api = FakeApi()
    app = open_table(api, [long_candidate(matched=10, total=26, coverage=0.385)])

    text = shown(app)

    assert "Megerősített bizonyíték: 10 / 26 kötelező készségre (38%)." in text
    assert any(v.startswith("Interjúkérdések azokhoz") for v in [c.value for c in app.caption])
    for number in range(11, 27):
        assert f"készség {number}" in names(app)
        assert f"Mondana rá példát: készség {number}?" in text
    assert "Mondana rá példát: készség 5?" not in text


def test_ac9_the_questions_come_from_the_answer_and_not_from_the_page() -> None:
    rows = [skill_row(1, state="not_found"), skill_row(2, state="confirmed", lines=[1])]
    rows[0] = {**rows[0], "question": "Egészen más kérdés?"}
    app = open_table(FakeApi(), [candidate_view("cv-a", "A jelölt", rows, coverage=0.5)])

    assert "Egészen más kérdés?" in shown(app)


def test_ac9_the_coverage_appears_after_the_save_that_decided_the_last_row() -> None:
    api = FakeApi()
    app = open_table(api, [beta()])
    assert not [v for v in shown(app) if "Megerősített bizonyíték" in v]
    decide(app, "cv-b", 1, "has_not")
    assert not [v for v in shown(app) if "Megerősített bizonyíték" in v]
    done = candidate_view(
        "cv-b",
        "B jelölt",
        [skill_row(1, state="not_found"), skill_row(2, state="not_found")],
        coverage=0.0,
    )
    api.saves.append(confirmations_answer([done]))

    press(app, "save-all")

    assert "Megerősített bizonyíték: 0 / 2 kötelező készségre (0%)." in shown(app)


def test_ac9_the_percent_is_the_whole_number_the_answer_text_gives() -> None:
    for total in range(1, 41):
        for matched in range(total + 1):
            expected = messages.coverage_line(matched, total)
            assert expected.endswith(f"({percent(matched, total)}%)"), (matched, total)


# --- AC-12: the words that are never used --------------------------------------------------------


def all_strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for item in value.values() for s in all_strings(item)]
    if isinstance(value, tuple | list):
        return [s for item in value for s in all_strings(item)]
    return []


def test_ac12_the_forbidden_words_are_in_no_text_of_the_ui() -> None:
    every = [
        s
        for name in dir(texts)
        if not name.startswith("_")
        for s in all_strings(getattr(texts, name))
    ]
    sentences = [
        texts.found_intro(2, 3),
        texts.candidate_status("A jelölt", 1, 2, 0),
        texts.candidate_status("A jelölt", 1, 2, 1),
        texts.candidate_status("A jelölt", 2, 2, 1),
        texts.candidate_status("A jelölt", 2, 2, 0),
        texts.waiting_header(1),
        texts.not_found_header(1),
        texts.confirmed_header(1),
        texts.uploaded_header(1),
        texts.cv_line("A jelölt", texts.estimate(0), "minta"),
        texts.skill_searches(2),
        texts.suspect_candidate("A jelölt", [1, 2]),
        texts.coverage(1, 2, 50),
        texts.unread_note(3),
        texts.unread_note(0),
        texts.waiting_block("B jelölt", 5),
        texts.unread_block("B jelölt"),
        texts.no_skill_block("B jelölt"),
        texts.blocked_block("B jelölt"),
        texts.problem_line("A jelölt", "készség", "hiba"),
        texts.unsaved(2),
        texts.saved(2),
    ]

    for text in [*every, *sentences, texts.NO_SKILL_NOTE]:
        folded = text.lower()
        assert "hiányzik" not in folded and "nem tudja" not in folded, text


def test_ac12_the_forbidden_words_are_not_on_a_finished_page() -> None:
    api = FakeApi()
    app = open_table(api, [alfa(), beta()])
    decide(app, "cv-a", 3, "has")
    press(app, "rest", "cv-b")

    page = readable(page_text(app)).lower()

    assert "hiányzik" not in page and "nem tudja" not in page
    assert NOT_FOUND.lower() in page


def test_ac12_a_skill_without_evidence_is_always_called_the_same_thing() -> None:
    app = open_table(FakeApi(), [long_candidate(matched=1, total=3, coverage=0.333)])

    captions = [c.value for c in app.caption]

    assert captions.count(NOT_FOUND) == 2
    assert [c for c in captions if c in ("hiányzik", "nincs meg")] == []


# --- AC-13: a refused save -----------------------------------------------------------------------


def refusal(*problems: dict[str, Any]) -> httpx.Response:
    return detail(422, list(problems))


def problem(place: list[str | int], kind: str) -> dict[str, Any]:
    return {"loc": place, "type": kind, "msg": "x"}


def test_ac13_a_422_shows_the_error_names_the_row_and_keeps_every_decision() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    decide(app, "cv-a", 3, "has")
    app.number_input(key=key(app, "line", "cv-a", 3)).set_value(7).run()
    before = dict(table_of(app).choices)
    api.saves.append(refusal(problem(["items", 1, "line"], "unknown_line")))

    press(app, "save-all")

    assert [e.value for e in app.error] == [
        plain(
            "A köteg hibás, ezért semmit nem mentettem el. A döntéseid megmaradtak: "
            "javítsd őket, aztán mentsd újra."
        )
    ]
    assert "A jelölt, készség 3: ilyen sor nincs az önéletrajzban" in shown(app)
    assert table_of(app).choices == before
    assert not button(app, "save-all").disabled
    assert "Elmentettem" not in " ".join(shown(app))
    assert "2 elmentetlen döntés" in [c.value for c in app.caption]


def test_ac13_the_rows_are_as_they_were_and_the_same_batch_can_be_sent_again() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    api.saves.append(refusal(problem(["items", 0, "line"], "line_required")))
    press(app, "save-all")
    assert [c["rows"][0]["state"] for c in table_of(app).candidates] == ["pending", "pending"]
    api.saves.append(confirmations_answer([alfa(s1="not_found"), beta()]))

    press(app, "save-all")

    assert saves(api)[0] == saves(api)[1]
    assert table_of(app).choices == {}


def test_ac13_an_error_text_of_a_refusal_is_cleared_by_the_next_good_save() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    api.saves.append(refusal(problem(["items", 0, "skill_uri"], "foreign_skill")))
    press(app, "save-all")
    api.saves.append(confirmations_answer([alfa(s1="not_found"), beta()]))

    press(app, "save-all")

    assert not app.error
    assert not [v for v in shown(app) if "ez a készség nem tartozik" in v]


def test_ac13_another_occupation_makes_the_list_unsaveable_and_offers_a_new_match() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    api.saves.append(refusal(problem(["occupation_uri"], "other_occupation")))

    press(app, "save-all")

    assert (
        "Közben másik foglalkozás lett kiválasztva, ezért ez a lista már nem menthető. "
        "Indíts új illesztést."
    ) in [w.value for w in app.warning]
    assert button(app, "save-all").disabled and button(app, "save", "cv-a").disabled
    assert [b.label for b in app.button if b.label == "Új illesztés indítása"]
    assert len(saves(api)) == 1


def test_ac13_a_cv_that_was_not_assessed_for_the_occupation_offers_a_new_match_too() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-b", 1, "has_not")
    api.saves.append(refusal(problem(["items", 0, "cv_id"], "not_assessed")))

    press(app, "save-all")

    assert any("nem értékeltem" in w.value for w in app.warning)
    assert button(app, "save-all").disabled


def test_ac13_a_stale_table_is_not_saved_even_when_a_save_is_called() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    api.saves.append(refusal(problem(["occupation_uri"], "other_occupation")))
    press(app, "save-all")
    assert len(saves(api)) == 1

    save(api.client(), memory(app))

    assert len(saves(api)) == 1
    assert list(table_of(app).choices) == [("cv-a", skill_uri(1))]


def test_ac13_the_new_match_button_sends_the_match_and_the_old_table_goes_with_it() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    api.saves.append(refusal(problem(["occupation_uri"], "other_occupation")))
    press(app, "save-all")
    fresh = candidate_view("cv-a", "A jelölt", [skill_row(1, state="pending", lines=[2])])
    api.messages.append(match_run(fresh))
    api.plans.append(plan_view("cv_match"))

    app.button(key="new-match-stale").click().run()

    (message,) = api.sent("POST", "/messages")
    assert message.json["intent_hint"] == "cv_match"
    assert table_of(app).choices == {} and table_of(app).stale is None
    assert [c["alias"] for c in table_of(app).candidates] == ["A jelölt"]


def test_ac13_an_unreachable_api_shows_the_error_and_keeps_the_decisions() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"refused {request.url}")

    api.saves.append(refuse)
    press(app, "save-all")

    assert [e.value for e in app.error] == [
        plain("Az API nem érhető el. Nézd meg, hogy fut-e, aztán próbáld újra.")
    ]
    assert list(table_of(app).choices) == [("cv-a", skill_uri(1))]
    assert SESSION not in page_text(app)


def test_ac13_a_server_error_keeps_the_decisions() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    api.saves.append(httpx.Response(500, json={"detail": "boom"}))

    press(app, "save-all")

    assert [e.value for e in app.error] == [
        plain("Az API belső hibát jelzett. Próbáld újra később.")
    ]
    assert list(table_of(app).choices) == [("cv-a", skill_uri(1))]


def test_ac13_an_expired_session_ends_the_table_and_says_so() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    api.saves.append(detail(404, "Ismeretlen vagy lejárt munkamenet."))

    press(app, "save-all")

    assert memory(app).table is None
    assert memory(app).session_id is None
    assert [e.value for e in app.error] == [plain(texts.SESSION_EXPIRED)]


# --- the table lives through a question, a failed save and a rerun -------------------------------


def test_the_unsaved_decisions_survive_a_question_a_rerun_and_a_failed_save() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    decide(app, "cv-a", 2, "has")
    before = dict(table_of(app).choices)

    api.plans.append(plan_view("job_profile"))
    app.chat_input[0].set_value("Mi az a szakács?").run()
    assert not app.exception
    api.saves.append(refusal(problem(["items", 0, "cv_id"], "unknown_cv")))
    press(app, "save-all")
    app.run()

    assert table_of(app).choices == before
    assert app.radio(key=key(app, "decision", "cv-a", 1)).value == "has_not"
    assert app.radio(key=key(app, "decision", "cv-a", 2)).value == "has"


def test_the_decisions_survive_the_candidates_of_a_run_that_is_not_a_match() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    table = table_of(app)
    skills_only = candidate_view("cv-a", "A jelölt", [], status="ok")
    api.messages.append(match_run(skills_only))
    api.plans.append(plan_view("cv_skills"))

    app.chat_input[0].set_value("Milyen készségei vannak?").run()

    assert memory(app).table is table
    assert table.choices


def test_a_failed_match_run_does_not_cost_the_decisions() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    table = table_of(app)
    failure = ("error", {"thread_id": THREAD, "code": "x", "message": "hiba"})
    api.messages.append([node_start("plan"), failure])
    api.plans.append(plan_view("cv_match"))

    sidebar_button(app, "CV-k illesztése").click().run()

    assert memory(app).table is table
    assert table.choices


def test_a_new_match_replaces_the_table_and_its_unsaved_decisions() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    old = table_of(app)
    api.messages.append(match_run(alfa(), beta()))
    api.plans.append(plan_view("cv_match"))

    sidebar_button(app, "CV-k illesztése").click().run()

    new = table_of(app)
    assert new is not old
    assert new.choices == {}
    assert app.radio(key=key(app, "decision", "cv-a", 1)).value == "later"


def test_a_new_session_ends_the_table() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")

    sidebar_button(app, "Új munkamenet").click().run()

    assert memory(app).table is None
    assert not app.tabs


def test_another_occupation_ends_the_table() -> None:
    api = FakeApi(occupation_uri=COOK_URI)
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    api.occupation_uri = COOK_URI + "-other"
    api.plans.append(plan_view("job_profile"))

    app.chat_input[0].set_value("Pincért keresek").run()

    assert memory(app).table is None
    assert not app.tabs


def test_the_same_occupation_after_a_question_keeps_the_table() -> None:
    api = FakeApi(occupation_uri=COOK_URI)
    app = open_table(api, pair())
    api.plans.append(plan_view("job_profile"))
    table = table_of(app)

    app.chat_input[0].set_value("Mi az a szakács?").run()

    assert memory(app).table is table


def test_the_table_comes_from_a_match_that_is_done_and_not_from_a_refusal() -> None:
    api = FakeApi()
    app = open_ready(api, ["cv-a", "cv-b"])
    api.messages.append(match_run(alfa(), beta(), status="needs_input"))
    api.plans.append(plan_view("cv_match"))

    sidebar_button(app, "CV-k illesztése").click().run()

    assert memory(app).table is None


def test_a_match_run_opens_the_table_with_the_comparison_of_its_answer() -> None:
    api = FakeApi()
    app = open_ready(api, ["cv-a", "cv-b"])
    decided = [
        candidate_view("cv-a", "A jelölt", [skill_row(1, state="confirmed")], coverage=1.0),
        candidate_view("cv-b", "B jelölt", [skill_row(1, state="not_found")], coverage=0.0),
    ]
    ranking = [
        {"cv_id": "cv-a", "alias": "A jelölt", "coverage": 1.0, "rank": 1, "tied": False},
        {"cv_id": "cv-b", "alias": "B jelölt", "coverage": 0.0, "rank": 2, "tied": False},
    ]
    api.messages.append(match_run(*decided, comparison=ranking))
    api.plans.append(plan_view("cv_match"))

    sidebar_button(app, "CV-k illesztése").click().run()

    assert [row["Jelölt"] for row in app.dataframe[-1].value.to_dict("records")] == [
        "A jelölt",
        "B jelölt",
    ]


# --- foreign text --------------------------------------------------------------------------------


def test_everything_a_cv_or_the_api_wrote_in_the_table_is_plain_text() -> None:
    api = FakeApi()
    rows = [
        skill_row(1, ATTACK, state="pending", lines=[1]),
        skill_row(2, ATTACK, state="not_found"),
        skill_row(3, ATTACK, required=False, state="not_found"),
    ]
    rows[1] = {**rows[1], "question": ATTACK}
    hostile = candidate_view("cv-a", ATTACK, rows)
    api.masked["cv-a"] = masked_body("cv-a", [ATTACK, "kettő"], injection=[1])
    app = open_table(api, [hostile, beta()])
    decide(app, "cv-a", 1, "has")

    assert not app.exception
    assert_inert(app)
    assert any(ATTACK in value for value in shown(app))
    assert ATTACK in "".join(shown(app))


def test_the_problem_lines_of_a_refusal_are_plain_text() -> None:
    api = FakeApi()
    rows = [skill_row(1, ATTACK, state="pending", lines=[1])]
    app = open_table(api, [candidate_view("cv-a", ATTACK, rows)])
    decide(app, "cv-a", 1, "has_not")
    api.saves.append(refusal(problem(["items", 0, "skill_uri"], "foreign_skill")))

    press(app, "save-all")

    assert_inert(app)
    assert f"{ATTACK}, {ATTACK}: ez a készség nem tartozik a foglalkozáshoz" in shown(app)


# --- the client ----------------------------------------------------------------------------------


def test_the_client_sends_a_put_with_the_batch_and_reads_the_problems_of_a_refusal() -> None:
    api = FakeApi()
    api.saves.append(
        refusal(
            problem(["items", 3, "line"], "unknown_line"),
            problem(["occupation_uri"], "other_occupation"),
            problem(["items", 1], "weird"),
        )
    )
    client = api.client()

    with pytest.raises(BatchRejectedError) as caught:
        client.put_confirmations(SESSION, COOK_URI, [{"cv_id": "c", "skill_uri": "s"}])

    assert caught.value.problems == (
        Problem(3, "line", "unknown_line"),
        Problem(None, "occupation_uri", "other_occupation"),
        Problem(1, "", "weird"),
    )
    assert caught.value.kind == "invalid"
    (sent,) = api.sent("PUT", "/confirmations")
    assert sent.headers["content-type"] == "application/json"
    assert sent.json == {"occupation_uri": COOK_URI, "items": [{"cv_id": "c", "skill_uri": "s"}]}
    assert SESSION not in caught.value.message


def test_the_client_reads_a_422_without_a_list_as_an_ordinary_error() -> None:
    api = FakeApi()
    api.saves.append(detail(422, "A kérés törzse hibás."))

    with pytest.raises(BatchRejectedError) as caught:
        api.client().put_confirmations(SESSION, COOK_URI, [])

    assert caught.value.problems == ()
    assert caught.value.message == "A kérés törzse hibás."


@pytest.mark.parametrize(
    ("answer", "kind"),
    [(detail(404, "x"), "not_found"), (httpx.Response(503, json={"detail": "x"}), "unavailable")],
)
def test_the_client_names_the_other_failures_of_a_save(answer: httpx.Response, kind: str) -> None:
    api = FakeApi()
    api.saves.append(answer)

    with pytest.raises(ApiError) as caught:
        api.client().put_confirmations(SESSION, COOK_URI, [])

    assert caught.value.kind == kind
    assert not isinstance(caught.value, BatchRejectedError)


def test_the_client_returns_the_answer_of_a_good_save() -> None:
    api = FakeApi()
    body = confirmations_answer([alfa()])
    api.saves.append(body)

    assert api.client().put_confirmations(SESSION, COOK_URI, []) == body


def test_the_client_fetches_the_masked_cv_by_its_id() -> None:
    api = FakeApi()
    api.masked["cv-a"] = masked_body("cv-a", ["egy"])

    assert api.client().get_masked_cv(SESSION, "cv-a")["lines"][0]["text"] == "egy"
    assert api.sent("GET", "/masked")[0].path == f"/v1/sessions/{SESSION}/cvs/cv-a/masked"


# --- from the hand-over of T-26 ------------------------------------------------------------------


def test_the_button_of_a_feature_this_version_lacks_does_not_name_the_occupation() -> None:
    api = FakeApi(ready=ready_body(features=["cv_match", "job_profile"]), occupation_uri=COOK_URI)
    app = open_table(api, pair())

    interview = sidebar_button(app, "Interjú előkészítése")
    match = sidebar_button(app, "CV-k illesztése")

    assert interview.label == "Interjú előkészítése"
    assert "szakács" not in (interview.help or "")
    assert match.label == "CV-k illesztése: szakács"


def test_the_model_line_is_read_again_after_a_failure_of_the_service_and_not_before() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    app.run()
    assert len(api.sent("GET", "/ready")) == 1
    assert "Modell: mock (mock)" in shown(app)
    api.ready = ready_body(model={"label": "újabb", "digest": "abc"})

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"refused {request.url}")

    api.messages.append(refuse)
    app.chat_input[0].set_value("szakács").run()
    app.run()

    assert "Modell: újabb (abc)" in shown(app)


def test_a_failed_ready_check_after_a_failure_keeps_the_page_that_worked() -> None:
    api = FakeApi()
    app = open_table(api, pair())

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"refused {request.url}")

    api.ready = refuse
    api.messages.append(refuse)
    app.chat_input[0].set_value("szakács").run()

    assert not app.exception
    assert "Modell: mock (mock)" in shown(app)
    assert table_of(app).candidates


def test_the_page_texts_have_no_session_id() -> None:
    app = open_table(FakeApi(), pair())
    decide(app, "cv-a", 1, "has_not")

    assert SESSION not in page_text(app)
    assert THREAD not in page_text(app)


# --- helpers that need the rig's names -----------------------------------------------------------


def open_ready(api: FakeApi, cv_ids: Sequence[str]) -> AppTest:
    """A page with a session, its CVs and a chosen occupation, and no table yet."""
    api.occupation_uri = COOK_URI
    app = open_app(api, run=False)
    app.session_state[STATE_KEY] = UiData(
        session_id=SESSION,
        cvs=[CvEntry(cv_id, cv_id, 0) for cv_id in cv_ids],
        occupation=Occupation(COOK_URI, "szakács", "hu"),
    )
    for cv_id in cv_ids:
        api.masked[cv_id] = masked_body(cv_id, [f"sor {n}" for n in range(1, 11)])
    return app.run()


def match_run(
    *candidates: dict[str, Any],
    comparison: Sequence[dict[str, Any]] | None = None,
    status: str = "done",
) -> list[tuple[str, dict[str, Any]]]:
    """The events of a `cv_match` run: the candidates in the order given, then the answer."""
    events = [node_start("plan"), node_end("plan")]
    events += [("candidate", {"thread_id": THREAD, "candidate": c}) for c in candidates]
    events.append(final_event("Kész.", status=status, comparison=comparison))
    return events


# --- found in the package review -----------------------------------------------------------------

UNSAVED_LOST = "Egy új illesztés elveti az elmentetlen döntéseidet, ezért előbb mentsd el őket."


def test_while_a_decision_is_unsaved_the_page_says_that_a_new_match_drops_it() -> None:
    app = open_table(FakeApi(), pair())
    assert UNSAVED_LOST not in [c.value for c in app.caption]

    decide(app, "cv-a", 1, "has_not")

    assert UNSAVED_LOST in [c.value for c in app.caption]


def test_a_save_answer_without_candidates_saves_nothing_on_the_page() -> None:
    """An answer that lists no candidate cannot be the answer of a save that had items: the page
    keeps the decisions and says that it could not read the answer."""
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 1, "has_not")
    api.saves.append(confirmations_answer([]))

    press(app, "save-all")

    assert list(table_of(app).choices) == [("cv-a", skill_uri(1))]
    assert not [v for v in shown(app) if v.startswith("Elmentettem")]
    assert table_of(app).error == "Az API válaszát nem tudtam értelmezni."
    assert [c["cv_id"] for c in table_of(app).candidates] == ["cv-a", "cv-b"]


@pytest.mark.parametrize("number", [None, 0, -1, "2", True, 2.0], ids=repr)
def test_a_cv_line_without_a_real_number_is_left_out(number: object) -> None:
    api = FakeApi()
    api.masked["cv-a"] = {
        "cv_id": "cv-a",
        "alias": "x",
        "lines": [{"number": 1, "text": "egy"}, {"number": number, "text": "rossz"}],
        "injection_lines": [],
        "header_lines": [],
    }

    cv = fetch(api.client(), SESSION, "cv-a")

    assert cv.lines == {1: "egy"}
