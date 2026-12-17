"""T-57: the CV match screen after the user's trial (STATUS Q195, Q204).

The Hungarian texts are written out here, letter by letter, and not taken from `ui/texts.py`: a test
that imports the constant it checks proves nothing.
"""

from typing import Any

import httpx
from streamlit.testing.v1 import AppTest

from esco_hr_agent.samples import default_samples_dir, load_samples
from esco_hr_agent.ui.state import STATE_KEY, Choice, CvEntry, UiData
from ui.test_confirmations import alfa, beta, button, decide, key, pair, press, shown, table_of
from ui.ui_rig import (
    SKILL_URI,
    FakeApi,
    candidate_view,
    confirmations_answer,
    final_event,
    hit,
    open_app,
    open_table,
    rag_event,
    skill_row,
    skill_uri,
)

THREE = ["Igen, bizonyítja", "Nem bizonyítja", "Később"]
TWO = ["Igen, bizonyítja", "Nem bizonyítja"]
QUESTION = "Bizonyítja a CV ezt a készséget?"


def values(elements: Any) -> list[str]:
    return [element.value for element in elements]


def say(app: AppTest, text: str) -> AppTest:
    app.chat_input[0].set_value(text).run()
    assert not app.exception
    return app


def bold(node: Any) -> list[str]:
    """The emphasised lines of a part of the page, without the stars."""
    return [m.value[2:-2] for m in node.markdown if m.value.startswith("**")]


def expander(app: AppTest, start: str) -> Any:
    (found,) = [e for e in app.main.expander if e.label.startswith(start)]
    return found


def blocks(node: Any) -> list[Any]:
    """Every block under `node`, depth first."""
    found: list[Any] = []

    def walk(part: Any) -> None:
        for child in getattr(part, "children", {}).values():
            if type(child).__name__ == "Block":
                found.append(child)
            walk(child)

    walk(node)
    return found


def boxes(node: Any) -> list[Any]:
    """The framed blocks that grow with their content (`st.container(border=True)`)."""
    return [
        block
        for block in blocks(node)
        if block.proto.flex_container.border and block.proto.height_config.use_content
    ]


def scrolled(node: Any) -> list[Any]:
    """The blocks of a fixed height, which scroll inside (`st.container(height=...)`)."""
    return [block for block in blocks(node) if block.proto.height_config.pixel_height > 0]


# --- AC-1: a settled row shows its state, a waiting row starts on "later" -------------------------


def test_t57_a_waiting_row_starts_on_later_with_three_choices() -> None:
    app = open_table(FakeApi(), pair())

    radio = app.radio(key=key(app, "decision", "cv-a", 1))

    assert radio.options == THREE
    assert radio.value == "later"


def test_t57_a_settled_row_shows_its_state_with_two_choices_and_nothing_is_unsaved() -> None:
    app = open_table(FakeApi(), pair())

    found = app.radio(key=key(app, "decision", "cv-a", 4))  # confirmed
    missing = app.radio(key=key(app, "decision", "cv-a", 3))  # not found
    optional = app.radio(key=key(app, "decision", "cv-a", 5))  # optional, not found

    assert (found.options, found.value) == (TWO, "has")
    assert (missing.options, missing.value) == (TWO, "has_not")
    assert (optional.options, optional.value) == (TWO, "has_not")
    assert app.radio(key=key(app, "decision", "cv-a", 6)).options == THREE  # optional, waiting
    assert table_of(app).choices == {}
    assert button(app, "save-all").disabled


def test_t57_turning_a_settled_row_is_a_decision_and_turning_it_back_is_none() -> None:
    app = open_table(FakeApi(), pair())

    decide(app, "cv-a", 4, "has_not")
    assert table_of(app).choices == {("cv-a", skill_uri(4)): Choice("has_not")}
    decide(app, "cv-a", 4, "has")
    assert table_of(app).choices == {}

    decide(app, "cv-a", 3, "has")
    assert table_of(app).choices[("cv-a", skill_uri(3))].decision == "has"
    decide(app, "cv-a", 3, "has_not")
    assert table_of(app).choices == {}


def test_t57_a_settled_row_turned_around_is_saved_like_any_decision() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    decide(app, "cv-a", 4, "has_not")
    api.saves.append(confirmations_answer([alfa(s4="not_found"), beta()]))

    press(app, "save-all")

    (sent,) = api.sent("PUT", "/confirmations")
    assert sent.json["items"] == [
        {"cv_id": "cv-a", "skill_uri": skill_uri(4), "decision": "has_not", "line": None}
    ]


# --- AC-2: the rows stand in groups --------------------------------------------------------------


def test_t57_the_waiting_rows_are_open_on_top_and_the_settled_ones_are_folded() -> None:
    app = open_table(FakeApi(), [alfa()])

    assert [e.label for e in app.main.expander] == [
        "Nem találtam rá bizonyítékot a CV-ben (1)",
        "Megvan (1)",
        "Opcionális készségek (2)",
    ]
    assert all(e.proto.expanded is False for e in app.main.expander)
    assert "Döntésre vár (2)" in bold(app.main)
    folded = {name for e in app.main.expander for name in bold(e)}
    assert "készség 1" not in folded and "készség 2" not in folded
    assert bold(expander(app, "Nem találtam")) == ["készség 3"]
    assert bold(expander(app, "Megvan")) == ["készség 4"]
    assert bold(expander(app, "Opcionális")) == ["készség 6", "készség 5"]


def test_t57_a_decided_row_stays_in_its_group_until_the_save() -> None:
    app = open_table(FakeApi(), [alfa()])

    decide(app, "cv-a", 1, "has_not")

    assert "Döntésre vár (2)" in bold(app.main)
    assert "készség 1" not in {name for e in app.main.expander for name in bold(e)}


def test_t57_without_a_waiting_row_the_group_says_so() -> None:
    app = open_table(FakeApi(), [alfa(s1="not_found", s2="confirmed")])

    assert "Döntésre vár (0)" in bold(app.main)
    assert "Nincs döntésre váró sor." in values(app.caption)


def test_t57_the_settled_groups_say_what_to_do_with_them() -> None:
    app = open_table(FakeApi(), [alfa()])

    assert values(expander(app, "Megvan").caption)[0] == (
        "Ezekkel nincs teendőd. Ha nem értesz egyet, fordítsd át, és mentsd el."
    )
    assert values(expander(app, "Nem találtam").caption)[0] == (
        "Ezekkel nincs teendőd. Ha a CV mégis bizonyítja valamelyiket, válaszd az „Igen”-t, és "
        "add meg a sor számát."
    )


# --- AC-3: the status line ---------------------------------------------------------------------


def test_t57_the_status_line_follows_the_decisions_and_the_save() -> None:
    api = FakeApi()
    app = open_table(api, pair())
    assert "A jelölt: 2 / 4 kötelező készség eldöntve, 2 vár döntésre." in shown(app)
    assert "B jelölt: 1 / 2 kötelező készség eldöntve, 1 vár döntésre." in shown(app)

    decide(app, "cv-a", 1, "has_not")
    assert (
        "A jelölt: 3 / 4 kötelező készség eldöntve, 1 vár döntésre, 1 elmentetlen döntés."
        in shown(app)
    )

    decide(app, "cv-a", 2, "has_not")
    assert "A jelölt: 4 / 4 kötelező készség eldöntve, 2 elmentetlen döntés: mentsd el." in shown(
        app
    )

    api.saves.append(confirmations_answer([alfa(s1="not_found", s2="not_found"), beta()]))
    press(app, "save", "cv-a")
    assert "A jelölt: 4 / 4 kötelező készség eldöntve és elmentve." in shown(app)
    assert "B jelölt: 1 / 2 kötelező készség eldöntve, 1 vár döntésre." in shown(app)


def test_t57_a_settled_row_turned_around_shows_in_the_status_line() -> None:
    app = open_table(FakeApi(), [alfa(s1="not_found", s2="not_found")])
    assert "A jelölt: 4 / 4 kötelező készség eldöntve és elmentve." in shown(app)

    decide(app, "cv-a", 4, "has_not")

    assert "A jelölt: 4 / 4 kötelező készség eldöntve, 1 elmentetlen döntés: mentsd el." in shown(
        app
    )


def test_t57_the_old_counter_is_gone() -> None:
    app = open_table(FakeApi(), pair())

    assert not [line for line in shown(app) if "átnézve" in line]


# --- AC-4: a row is a box with a question; the questions of the result too ----------------------


def test_t57_a_row_is_a_box_with_the_name_its_lines_and_the_question() -> None:
    app = open_table(FakeApi(), [alfa()])

    radio = app.radio(key=key(app, "decision", "cv-a", 1))
    assert radio.label == QUESTION
    first = boxes(app.main)[0]
    assert bold(first) == ["készség 1"]
    assert values(first.text) == ["2. sor: sor 2"]
    assert [r.label for r in first.radio] == [QUESTION]


def test_t57_the_rows_and_the_cv_scroll_side_by_side_and_the_panels_keep_their_height() -> None:
    app = open_table(FakeApi(), [alfa()])

    heights = [block.proto.height_config.pixel_height for block in scrolled(app.main)]

    # the two panels on the right, then the rows and the CV of the candidate
    assert len(heights) == 4
    assert heights[2] == heights[3]
    rows_pane, cv_pane = scrolled(app.main)[2:]
    assert bold(rows_pane)[0] == "Döntésre vár (2)"
    assert values(cv_pane.text)[0].startswith("1   sor 1")


def test_t57_every_question_of_the_result_stands_in_its_own_box_under_its_skill() -> None:
    rows = [
        skill_row(1, state="confirmed", lines=[1]),
        skill_row(2, state="not_found"),
        skill_row(3, state="not_found"),
    ]
    app = open_table(FakeApi(), [candidate_view("cv-a", "A jelölt", rows, coverage=0.333)])

    asked = [box for box in boxes(app.main) if box.text and "Mondana" in box.text[0].value]

    assert [(bold(box), values(box.text)) for box in asked] == [
        (["készség 2"], ["Mondana rá példát: készség 2?"]),
        (["készség 3"], ["Mondana rá példát: készség 3?"]),
    ]


# --- AC-5: the skill searches of the RAG panel --------------------------------------------------


def test_t57_the_skill_searches_are_one_table_in_a_folded_part() -> None:
    api = FakeApi()
    skill_hits = [
        hit(SKILL_URI + "s-1", "pénztárgép kezelése", 0.871),
        hit(SKILL_URI + "s-2", "árufeltöltés", None),
    ]
    api.messages.append(
        [
            rag_event(query="bolti eladó"),
            rag_event(query="kasszáztam", kind="skill", verdict="ambiguous", attempts=[skill_hits]),
            rag_event(query="hegesztés", kind="skill", verdict="insufficient", attempts=[[]]),
            final_event(),
        ]
    )

    app = say(open_app(api), "bolti eladó")

    part = expander(app, "Készségkeresések")
    assert part.label == "Készségkeresések a CV-k kifejezéseire (2)"
    assert part.proto.expanded is False
    (table,) = part.dataframe
    assert table.value.to_dict("records") == [
        {
            "Kifejezés": "kasszáztam",
            "Első találat": "pénztárgép kezelése",
            "Hasonlóság": "0,871",
            "Ítélet": "megerősítésre vár",
            "Találatok": "2",
        },
        {
            "Kifejezés": "hegesztés",
            "Első találat": "",
            "Hasonlóság": "",
            "Ítélet": "nincs megbízható egyezés",
            "Találatok": "0",
        },
    ]
    assert values(part.caption)[0] == (
        "Soronként a CV egy kifejezése és a legjobb ESCO-készség találata. A „Készségek "
        "megerősítése” tábla ezekből áll össze."
    )
    # the occupation search is shown as before, outside the folded part
    assert "foglalkozás: bolti eladó" in values(app.text)
    assert "készség: kasszáztam" not in values(app.text)


def test_t57_without_a_skill_search_there_is_no_folded_part() -> None:
    api = FakeApi()
    api.messages.append([rag_event(query="szakács"), final_event()])

    app = say(open_app(api), "szakács")

    assert not [e for e in app.main.expander if e.label.startswith("Készségkeresések")]


# --- AC-6: the sidebar and the explanations -------------------------------------------------------


def paste(app: AppTest, text: str) -> None:
    app.sidebar.text_area[0].set_value(text).run()
    (add,) = [b for b in app.sidebar.button if b.label.startswith("Beillesztett")]
    add.click().run()
    assert not app.exception


def test_t57_a_cv_in_the_cache_says_that_it_needs_no_waiting_and_why() -> None:
    api = FakeApi()
    api.upload = lambda request: httpx.Response(
        201, json={"cv_id": "cv-9", "alias": "A jelölt", "pages": 1, "estimated_seconds": 0}
    )
    app = open_app(api)

    paste(app, "szöveg")

    assert "A jelölt (előre feldolgozva, nem kell rá várni)" in values(app.sidebar.text)
    assert (
        "Az „előre feldolgozva” önéletrajz készségei már a gyorsítótárban vannak (a bemutató "
        "önéletrajzokat előre feldolgoztuk), ezért nem kell rá várni."
        in values(app.sidebar.caption)
    )


def test_t57_the_list_counts_the_cvs_against_the_limit_and_explains_the_letters() -> None:
    app = open_app(FakeApi())

    paste(app, "egy")
    paste(app, "kettő")

    captions = values(app.sidebar.caption)
    assert "Feltöltött önéletrajzok (2 / 5)" in captions
    assert (
        "A betűjelet a feltöltés sorrendje adja. A nevet és az elérhetőséget a rendszer kitakarja "
        "a modell elől, és a jelölteket betűjellel hasonlítja össze, hogy a név, a nem vagy az "
        "életkor ne befolyásolja. A valódi név csak a meghívó küldésekor kerül vissza, a "
        "jóváhagyásod után." in captions
    )


def test_t57_at_five_cvs_the_add_buttons_are_off_and_say_why() -> None:
    api = FakeApi()
    app = open_app(api, run=False)
    app.session_state[STATE_KEY] = UiData(
        session_id="sess-SECRET-abc123",
        cvs=[CvEntry(f"cv-{n}", f"{letter} jelölt", 120) for n, letter in enumerate("ABCDE")],
    )
    app.run()

    labels = ("Minta hozzáadása", "Beillesztett szöveg hozzáadása")
    assert all(b.disabled for b in app.sidebar.button if b.label in labels)
    assert app.sidebar.text_area[0].disabled
    assert (
        "Elérted a legfeljebb 5 önéletrajzot. Újat az „Új munkamenet” után adhatsz hozzá."
        in values(app.sidebar.caption)
    )


def test_t57_a_sample_names_itself_in_the_list() -> None:
    api = FakeApi()
    app = open_app(api)
    sample = load_samples(default_samples_dir())[0]

    app.sidebar.selectbox[0].select(sample.cv_id).run()
    (add,) = [b for b in app.sidebar.button if b.label == "Minta hozzáadása"]
    add.click().run()

    assert f"Jelölt A: {sample.title} (minta; becsült feldolgozási idő: kb. 2 perc)" in values(
        app.sidebar.text
    )


def test_t57_the_samples_are_explained() -> None:
    app = open_app(FakeApi())

    assert (
        "Kitalált (szintetikus) önéletrajzok a kipróbáláshoz, valódi személyes adat nélkül. A "
        "„Minta hozzáadása” úgy tölti fel a kiválasztottat, mintha te töltötted volna fel."
        in values(app.sidebar.caption)
    )


def test_t57_the_table_and_the_optional_skills_are_explained() -> None:
    app = open_table(FakeApi(), [alfa()])

    assert (
        "A rendszer a CV sorait a foglalkozás kötelező készségeihez illesztette, de ezek csak "
        "javaslatok. A „Döntésre vár” sorokban te döntöd el, hogy a CV hivatkozott sora "
        "bizonyítja-e a készséget; a többi sorral nincs teendőd, csak ha nem értesz egyet. A "
        "rendszer a döntéseidből nem tanul. A lefedettséget és az összehasonlítást csak a "
        "megerősített bizonyítékból számolom, a mentés után." in values(app.caption)
    )
    assert values(expander(app, "Opcionális").caption)[0] == (
        "Az opcionális készségek nem kötelezők, ezért nem kell átnézni őket, és a jelöltek "
        "sorrendjét sem változtatják: így egy át nem nézett sor senkit nem sorol hátrébb. Az "
        "összehasonlító tábla „Opcionális” oszlopában jelöltenként látod, hány van meg belőlük."
    )
