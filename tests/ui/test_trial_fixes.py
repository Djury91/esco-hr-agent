"""T-56: the fixes after the user's trial of the page (STATUS Q195, Q203).

The Hungarian texts are written out here, letter by letter, and not taken from `ui/texts.py`: a test
that imports the constant it checks proves nothing.
"""

from typing import Any

from streamlit.testing.v1 import AppTest

from esco_hr_agent.ui.panels import SessionUsage, attempt_line
from esco_hr_agent.ui.safe_text import ZERO_WIDTH_SPACE, plain, plain_with_esco_links
from ui.ui_rig import (
    COOK_URI,
    FakeApi,
    final_event,
    interrupt_event,
    llm_call,
    node_end,
    node_start,
    open_app,
    plan_view,
    rag_event,
    ready_body,
    standard_run,
)

#: concept URIs in the shape of the real ones (the rig's short ids are not ESCO ids)
OCCUPATION = "http://data.europa.eu/esco/occupation/a256838b-0843-4ad2-a2fb-4531f94e63d8"
SKILL = "http://data.europa.eu/esco/skill/0e8d16c9-e2db-4862-ac06-1567f01ef806"
PORTAL = "https://esco.ec.europa.eu/hu/classification/"
OCCUPATION_PAGE = f"{PORTAL}occupation?uri={OCCUPATION}"
SKILL_PAGE = f"{PORTAL}skill?uri={SKILL}"
RETRY_NOTE = (
    "Újrapróbálás csak a foglalkozás keresésénél van: ha az első keresés nem talál megbízható "
    "egyezést, a modell átfogalmazza. Ugyanaz a keresés mindig ugyanazt a listát adja."
)


def values(elements: Any) -> list[str]:
    return [element.value for element in elements]


def say(app: AppTest, text: str) -> AppTest:
    app.chat_input[0].set_value(text).run()
    assert not app.exception
    return app


def in_order(app: AppTest) -> list[Any]:
    """Every element of the main area, in the order the page shows them (depth first)."""
    found: list[Any] = []

    def walk(node: Any) -> None:
        found.append(node)
        children = getattr(node, "children", {})
        for key in sorted(children):
            walk(children[key])

    walk(app.main)
    return found


def place(nodes: list[Any], kind: str, contains: str = "") -> int:
    """The place of the last element of `kind` whose value holds `contains`."""
    places = [
        number
        for number, node in enumerate(nodes)
        if node.type == kind and contains in _shown(node)
    ]
    assert places, (kind, contains)
    return places[-1]


def _shown(node: Any) -> str:
    """What an element shows: a button its label, anything else its value."""
    return str(node.label if node.type == "button" else getattr(node, "value", ""))


# --- AC-1: the line of an attempt ---------------------------------------------------------------


def test_t56_an_attempt_whose_texts_are_the_same_shows_the_text_once() -> None:
    query = {"raw": "szakács", "hu": "szakács", "en": "szakács"}

    assert attempt_line(1, query) == "1. kísérlet: szakács"


def test_t56_an_attempt_with_an_english_text_shows_it_as_english() -> None:
    query = {"raw": "villanyszerelés", "hu": "villanyszerelés", "en": "electrical wiring"}

    assert attempt_line(1, query) == "1. kísérlet: villanyszerelés | angolul: electrical wiring"


def test_t56_a_rewritten_attempt_is_marked_as_rewritten() -> None:
    query = {"raw": "konyhai dolgozó", "hu": "szakács főző", "en": "cook chef"}

    assert attempt_line(2, query) == "2. kísérlet (átfogalmazva): szakács főző | angolul: cook chef"


def test_t56_an_odd_attempt_does_not_raise() -> None:
    assert attempt_line(1, {"raw": 5, "hu": None}) == "1. kísérlet: "


def test_t56_the_rag_panel_shows_an_occupation_search_once() -> None:
    api = FakeApi()
    name, search = rag_event(query="szakács")
    search["attempts"][0]["query"]["en"] = "szakács"
    api.messages.append([(name, search), final_event()])

    app = say(open_app(api), "szakács")

    texts_ = values(app.text)
    assert "1. kísérlet: szakács" in texts_
    assert not [text for text in texts_ if "| hu:" in text or "| en:" in text]


# --- AC-2: when a search is retried -------------------------------------------------------------


def test_t56_the_rag_panel_says_when_a_search_is_retried() -> None:
    api = FakeApi()
    api.messages.append([rag_event(query="a"), rag_event(query="b", kind="skill"), final_event()])

    app = say(open_app(api), "szakács")

    assert values(app.caption).count(RETRY_NOTE) == 1


def test_t56_before_the_first_search_there_is_no_note_of_retries() -> None:
    assert RETRY_NOTE not in values(open_app(FakeApi()).caption)


# --- AC-3: the chosen occupation stands where the question comes ----------------------------------


def chosen() -> tuple[FakeApi, AppTest]:
    """An exact match: the occupation is taken without a question (as in T-26 AC-8)."""
    api = FakeApi(ready=ready_body(), occupation_uri=COOK_URI)
    api.plans.append(plan_view("job_profile"))
    api.messages.append(standard_run("Ez a szakács profilja."))
    return api, say(open_app(api), "szakácsot keresek")


def test_t56_the_chosen_occupation_stands_under_the_conversation_above_the_question() -> None:
    api, app = chosen()
    nodes = in_order(app)
    assert place(nodes, "markdown", "Kiválasztott foglalkozás") > place(
        nodes, "markdown", "Ez a szakács profilja"
    )

    api.messages.append([node_start("select_occupation"), interrupt_event()])
    (revise,) = [b for b in app.button if b.label == "Módosítom"]
    revise.click().run()

    nodes = in_order(app)
    line = place(nodes, "markdown", "Kiválasztott foglalkozás")
    assert place(nodes, "markdown", "Módosítom a kiválasztott foglalkozást") < line
    assert line < place(nodes, "button", "Módosítom") < place(nodes, "radio")


# --- AC-4: the steps of the last request and the sum of the session ------------------------------


def test_t56_the_usage_adds_the_top_level_steps_and_leaves_the_subgraph_out() -> None:
    usage = SessionUsage()

    usage.add(node_end("plan", calls=[llm_call()], prompt_tokens=100, output_tokens=20)[1])
    usage.add(
        node_end(
            "formulate_query",
            "resolve_occupation",
            calls=[llm_call()],
            prompt_tokens=50,
            output_tokens=5,
        )[1]
    )
    usage.add(
        node_end("resolve_occupation", calls=[llm_call()], prompt_tokens=50, output_tokens=5)[1]
    )

    assert (usage.llm_calls, usage.prompt_tokens, usage.output_tokens) == (2, 150, 25)
    assert usage.seen


def test_t56_an_odd_step_end_adds_nothing_and_does_not_raise() -> None:
    usage = SessionUsage()

    usage.add({"llm_calls": "x", "prompt_tokens": None, "output_tokens": "5"})

    assert (usage.llm_calls, usage.prompt_tokens, usage.output_tokens) == (0, 0, 0)


def test_t56_the_steps_panel_shows_the_last_request_and_the_sum_of_the_session() -> None:
    api = FakeApi()
    app = open_app(api)
    assert not [t for t in values(app.text) if t.startswith("A munkamenet eddig")]

    say(app, "egy")
    say(app, "kettő")

    assert "A legutóbbi kérés lépései." in values(app.caption)
    assert list(app.dataframe[0].value["Lépés"]) == [
        "Bemenet ellenőrzése",
        "Tervezés",
        "Válasz összeállítása",
    ]
    assert "A munkamenet eddig: 2 LLM-hívás, 200 / 40 token (bemenet / kimenet)" in values(app.text)


def test_t56_a_new_session_starts_the_sum_again() -> None:
    api = FakeApi()
    app = say(open_app(api), "egy")

    (new,) = [b for b in app.sidebar.button if b.label == "Új munkamenet"]
    new.click().run()
    assert not [t for t in values(app.text) if t.startswith("A munkamenet eddig")]
    say(app, "kettő")

    assert "A munkamenet eddig: 1 LLM-hívás, 100 / 20 token (bemenet / kimenet)" in values(app.text)


# --- AC-5: one button per ESCO page --------------------------------------------------------------


def test_t56_the_sources_of_one_page_share_one_button_that_names_it() -> None:
    api = FakeApi()
    citations = [
        {
            "number": 1,
            "text": "A foglalkozás neve",
            "uri": OCCUPATION,
            "esco_link": OCCUPATION_PAGE,
        },
        {"number": 2, "text": "A leírása", "uri": OCCUPATION, "esco_link": OCCUPATION_PAGE},
        {"number": 5, "text": "Kötelező készség: főz", "uri": SKILL, "esco_link": SKILL_PAGE},
        {"number": 9, "text": "A készségek száma", "uri": OCCUPATION, "esco_link": OCCUPATION_PAGE},
    ]
    api.messages.append([final_event("Szöveg.", citations=citations)])

    message = say(open_app(api), "valami").chat_message[1]

    assert values(message.markdown)[-4:] == [
        "\\[1\\] A foglalkozás neve",
        "\\[2\\] A leírása",
        plain("[5] Kötelező készség: főz"),
        "\\[9\\] A készségek száma",
    ]
    buttons = [(b.proto.label, b.proto.url) for b in message.get("link_button")]
    assert buttons == [
        ("Megnyitás az ESCO oldalán (foglalkozás; források: 1, 2, 9)", OCCUPATION_PAGE),
        ("Megnyitás az ESCO oldalán (készség; források: 5)", SKILL_PAGE),
    ]


# --- AC-6: the ESCO addresses of the answer are links ---------------------------------------------


def test_t56_an_esco_address_becomes_a_link_to_its_hungarian_page() -> None:
    shown = plain_with_esco_links(f"ESCO: {OCCUPATION}\n- főz ({SKILL})")

    assert shown == (
        plain("ESCO: ")
        + f"[{OCCUPATION}]({OCCUPATION_PAGE})"
        + plain("\n- főz (")
        + f"[{SKILL}]({SKILL_PAGE})"
        + plain(")")
    )


def test_t56_the_link_has_no_invisible_character_to_copy() -> None:
    shown = plain_with_esco_links(f"ESCO: {OCCUPATION}")

    link = shown[shown.index("[") :]
    assert ZERO_WIDTH_SPACE not in link


def test_t56_any_other_address_stays_text() -> None:
    for text in (
        "http://evil.test/esco/occupation/a256838b",
        "https://data.europa.eu/esco/occupation/x",
        "http://data.europa.eu/esco/isco/C2512",
        "http://data.europa.eu/esco/occupation/" + "a" * 65,
        "[x](http://data.europa.eu/esco/occupation/abc)",
    ):
        if "[x]" in text:
            assert plain_with_esco_links(text).startswith("\\[x\\]\\(")
        else:
            assert plain_with_esco_links(text) == plain(text), text


def test_t56_the_answer_shows_the_esco_address_as_a_link() -> None:
    api = FakeApi()
    api.messages.append([final_event(f"Foglalkozás:\nNév: szakács\nESCO: {OCCUPATION}")])

    message = say(open_app(api), "valami").chat_message[1]

    (answer,) = [text for text in values(message.markdown) if "Név" in text]
    assert f"[{OCCUPATION}]({OCCUPATION_PAGE})" in answer
