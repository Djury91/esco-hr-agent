"""T-26 AC-2 to AC-6, AC-10, AC-11, AC-13: the page, driven by `AppTest` over a fake API.

The text of the footer and of the MOCK badge is written out here, letter by letter, and not taken
from `ui/texts.py`: a test that imports the constant it checks proves nothing.
"""

from typing import Any

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from ui.ui_rig import (
    COOK_URI,
    SESSION,
    THREAD,
    FakeApi,
    candidate_event,
    detail,
    error_event,
    final_event,
    hit,
    live_tree,
    llm_call,
    node_end,
    node_start,
    open_app,
    plan_view,
    rag_event,
    ready_body,
    standard_run,
)

FOOTER_1 = (
    "Ez a szolgáltatás az Európai Bizottság ESCO osztályozását használja. "
    "Az adatok a v1.2.1 kiadás magyar és angol nyelvű, átalakított részhalmazai."
)
#: a citation as the API sends it: the concept URI and its page on the portal, written out
OCCUPATION_URI = COOK_URI
OCCUPATION_LINK = f"https://esco.ec.europa.eu/hu/classification/occupation?uri={COOK_URI}"
FOOTER_2 = "Mesterséges intelligenciával dolgozó döntéstámogató eszköz. A döntést ember hozza."


def values(elements: Any) -> list[str]:
    return [element.value for element in elements]


def say(app: AppTest, text: str) -> AppTest:
    app.chat_input[0].set_value(text).run()
    assert not app.exception
    return app


def answers(app: AppTest) -> list[str]:
    return [m.markdown[0].value for m in app.chat_message if m.name == "assistant"]


def has_badge(app: AppTest) -> bool:
    return any("MOCK" in warning for warning in values(app.warning))


def refuse(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError(f"All connection attempts failed for {request.url}")


# --- AC-10: the MOCK badge ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "status"),
    [
        (ready_body(), 200),
        (ready_body(ready=False, reasons=["Még ellenőrzöm: az index."]), 503),
        ({k: v for k, v in ready_body().items() if k != "mock"}, 200),
    ],
)
def test_ac10_a_mock_service_is_marked_on_every_page(body: dict[str, Any], status: int) -> None:
    app = open_app(FakeApi(ready=body, ready_status=status))

    assert has_badge(app)


def test_ac10_a_real_model_has_no_badge() -> None:
    assert not has_badge(open_app(FakeApi(ready=ready_body(mock=False))))


def test_ac10_the_badge_stays_through_a_run_and_an_error() -> None:
    api = FakeApi()
    api.messages.extend([[node_start("plan"), error_event()], standard_run()])
    app = open_app(api)

    for text in ("egy", "kettő"):
        say(app, text)
        assert has_badge(app)


def test_ac10_there_is_no_control_that_could_hide_it() -> None:
    app = open_app(FakeApi())

    labels = [b.label for b in app.button] + [c.label for c in app.checkbox]
    assert not [label for label in labels if "MOCK" in label or "jelzés" in label.lower()]
    assert not app.toggle


# --- AC-11: the footer --------------------------------------------------------------------------


def test_ac11_the_footer_is_verbatim() -> None:
    captions = values(open_app(FakeApi()).caption)

    assert FOOTER_1 in captions
    assert FOOTER_2 in captions


@pytest.mark.parametrize(
    "api",
    [
        FakeApi(ready=refuse),
        FakeApi(
            ready=ready_body(ready=False, reasons=["Még ellenőrzöm: az index."]), ready_status=503
        ),
    ],
)
def test_ac11_the_footer_is_there_when_the_service_is_down_or_not_ready(api: FakeApi) -> None:
    captions = values(open_app(api).caption)

    assert FOOTER_1 in captions
    assert FOOTER_2 in captions


# --- AC-13: an API that is not there ------------------------------------------------------------


def test_ac13_an_unreachable_api_is_a_hungarian_message_and_a_retry_button() -> None:
    app = open_app(FakeApi(ready=refuse))

    assert not app.exception
    assert any("nem érhető el" in error for error in values(app.error))
    assert [b.label for b in app.button] == ["Újrapróbálom"]
    assert not app.chat_input


def test_ac13_the_retry_button_finds_the_api_when_it_is_back() -> None:
    api = FakeApi(ready=refuse)
    app = open_app(api)
    api.ready = ready_body()

    app.button[0].click().run()

    assert not app.error
    assert app.chat_input


def test_a_service_that_is_not_ready_says_why_and_takes_no_input() -> None:
    reasons = ["Még ellenőrzöm: a katalógus.", "A Qdrant nem érhető el."]
    app = open_app(FakeApi(ready=ready_body(ready=False, reasons=reasons), ready_status=503))

    warning = " ".join(values(app.warning))
    assert "A szolgáltatás még nem kész" in warning
    assert "katalógus" in warning and "Qdrant" in warning
    assert app.chat_input[0].disabled
    assert all(b.disabled for b in app.button if b.label != "Új munkamenet")


def test_a_ready_answer_is_not_asked_for_again_on_every_click() -> None:
    api = FakeApi()
    app = open_app(api)

    say(app, "egy")
    say(app, "kettő")

    assert len(api.sent("GET", "/ready")) == 1


# --- AC-2: the chat -----------------------------------------------------------------------------


def test_ac2_a_message_goes_to_the_session_and_the_answer_comes_after_the_final_event() -> None:
    api = FakeApi()
    api.messages.append(standard_run("Ezt találtam."))
    app = open_app(api)

    say(app, "szakácsot keresek")

    assert [r.path for r in api.requests if r.method == "POST"] == [
        "/v1/sessions",
        f"/v1/sessions/{SESSION}/messages",
    ]
    roles = [m.name for m in app.chat_message]
    assert roles == ["user", "assistant"]
    assert values(app.chat_message[0].markdown) == ["szakácsot keresek"]
    assert answers(app) == ["Ezt találtam\\."]


def test_ac2_the_answer_is_not_shown_word_by_word() -> None:
    api = FakeApi()
    seen: list[str] = []
    answer = "Ezt találtam."
    api.messages.append(standard_run(answer))

    def watch(chunk: int) -> None:
        tree = live_tree()
        seen.append(" ".join(str(m.value) for m in tree.markdown) + f"|{len(tree.chat_message)}")

    api.between = watch
    app = open_app(api)
    say(app, "szakácsot keresek")

    assert len(seen) == 7
    assert all("Ezt" not in state and state.endswith("|1") for state in seen)
    assert answers(app) == ["Ezt találtam\\."]


@pytest.mark.parametrize(
    ("status", "note"),
    [
        ("no_result", "Erre most nincs találat."),
        ("unavailable", "A szolgáltatás most nem tudott válaszolni."),
        ("needs_input", "A válaszhoz még kell valami tőled."),
        ("rejected", "Ezt a kérést nem dolgoztam fel."),
    ],
)
def test_ac2_the_status_of_the_answer_gets_a_note(status: str, note: str) -> None:
    api = FakeApi()
    api.messages.append([final_event("Nincs.", status=status)])
    app = open_app(api)

    say(app, "valami")

    assert note in values(app.chat_message[1].caption)


def test_ac2_a_done_answer_has_no_note_and_dropped_sentences_are_told() -> None:
    api = FakeApi()
    api.messages.append([final_event("Kész.", dropped_count=2)])
    app = open_app(api)

    say(app, "valami")

    captions = values(app.chat_message[1].caption)
    assert captions == ["Néhány mondatot kihagytam, mert nem tudtam hivatkozással ellenőrizni."]


def test_ac2_an_error_event_shows_its_text() -> None:
    api = FakeApi()
    api.messages.append([node_start("plan"), error_event("A nyelvi modell nem elérhető.")])
    app = open_app(api)

    say(app, "valami")

    assert values(app.chat_message[1].error) == ["A nyelvi modell nem elérhető\\."]


def test_ac2_the_notes_of_the_run_and_the_citations_are_shown() -> None:
    api = FakeApi()
    final = final_event(
        "Szöveg.",
        citations=[
            {"number": 1, "text": "szakács", "uri": OCCUPATION_URI, "esco_link": OCCUPATION_LINK},
            {"number": 2, "text": "másik", "uri": None, "esco_link": None},
            # a link that is not on the portal is never offered, whatever the API says
            {"number": 3, "text": "harmadik", "uri": OCCUPATION_URI, "esco_link": OCCUPATION_URI},
        ],
    )
    final[1]["errors"] = [
        {"code": "unknown_uri", "node": "compose", "message": "Egy tétel kimaradt.", "fatal": False}
    ]
    api.messages.append([final])
    app = open_app(api)

    say(app, "valami")

    message = app.chat_message[1]
    assert "Egy tétel kimaradt\\." in values(message.caption)
    assert values(message.markdown)[-3:] == [
        "\\[1\\] szakács",
        "\\[2\\] másik",
        "\\[3\\] harmadik",
    ]
    (button,) = message.get("link_button")
    assert button.proto.url == OCCUPATION_LINK


def test_ac2_a_second_message_is_a_second_run_of_the_same_session() -> None:
    api = FakeApi()
    app = open_app(api)

    say(app, "egy")
    say(app, "kettő")

    assert len(api.sent("POST", "/v1/sessions")) == 1
    assert [r.json["message"] for r in api.sent("POST", "/messages")] == ["egy", "kettő"]
    assert [m.name for m in app.chat_message] == ["user", "assistant", "user", "assistant"]


# --- AC-5: the steps panel ----------------------------------------------------------------------


def test_ac5_the_steps_panel_has_the_plan_and_the_nodes_in_order() -> None:
    api = FakeApi()
    api.plans.append(plan_view(subtasks=("Foglalkozás keresése", "Válasz írása")))
    api.messages.append(
        [
            node_start("guard_input"),
            node_end("guard_input", elapsed_ms=4),
            node_start("plan"),
            node_end(
                "plan",
                elapsed_ms=2100,
                calls=[llm_call(queue_ms=250, server_errors=[(503, 800)])],
                prompt_tokens=300,
                output_tokens=40,
                retries=1,
            ),
            node_start("compose_answer"),
            node_end("compose_answer", elapsed_ms=9),
            final_event(),
        ]
    )
    app = open_app(api)

    say(app, "szakács")

    assert "Terv" in values(app.caption)
    assert [t for t in values(app.text) if t[0].isdigit()] == [
        "1. Foglalkozás keresése",
        "2. Válasz írása",
    ]
    steps = app.dataframe[0].value
    assert list(steps["Lépés"]) == ["Bemenet ellenőrzése", "Tervezés", "Válasz összeállítása"]
    assert list(steps["Idő (ms)"]) == ["4", "2100", "9"]
    plan = steps.iloc[1]
    assert (plan["LLM-hívás"], plan["Token (be / ki)"], plan["Várakozás (ms)"]) == (
        "1",
        "300 / 40",
        "250",
    )
    assert (plan["Újrapróbálás"], plan["5xx hiba"]) == ("1", "503 (800 ms)")


def test_ac5_the_send_branches_show_one_row_per_candidate() -> None:
    api = FakeApi()
    api.messages.append(
        [
            node_start("assess_candidate"),
            node_start("assess_candidate"),
            candidate_event("Jelölt B"),
            node_end("assess_candidate"),
            candidate_event("Jelölt A"),
            node_end("assess_candidate"),
            final_event(),
        ]
    )
    app = open_app(api)

    say(app, "szakács")

    assert list(app.dataframe[0].value["Lépés"]) == [
        "Jelölt értékelése: Jelölt B",
        "Jelölt értékelése: Jelölt A",
    ]


def test_ac5_the_plan_is_asked_for_when_the_node_after_it_starts_and_again_until_it_is_there() -> (
    None
):
    api = FakeApi()
    api.plans.extend([None, None, plan_view()])
    asked: list[int] = []
    api.between = lambda chunk: asked.append(len(api.sent("GET", f"/v1/runs/{THREAD}")))
    api.messages.append(
        [
            node_start("plan"),  # 0
            node_end("plan"),  # 1: the plan is not in the checkpoint yet; do not ask now
            node_start("compose_answer"),  # 2: ask
            node_end("compose_answer"),  # 3: ask again
            final_event(),  # 4: ask again, the plan is there
        ]
    )
    app = open_app(api)

    say(app, "szakács")

    assert asked == [0, 0, 0, 1, 2]
    assert len(api.sent("GET", f"/v1/runs/{THREAD}")) == 3
    assert "1. Keresés" in values(app.text)


def test_ac5_while_the_plan_is_not_known_the_panel_says_so_and_after_the_run_it_does_not() -> None:
    api = FakeApi()
    notes: list[list[str]] = []
    api.between = lambda chunk: notes.append(values(live_tree().caption))
    api.messages.append(
        [node_start("plan"), node_end("plan"), node_start("compose_answer"), final_event()]
    )
    app = open_app(api)

    say(app, "szakács")

    assert all("Készül a terv…" in captions for captions in notes[2:])
    assert "Készül a terv…" not in values(app.caption)
    assert len(api.sent("GET", f"/v1/runs/{THREAD}")) == 3


def test_ac5_a_failed_plan_request_does_not_spoil_the_answer() -> None:
    api = FakeApi()
    api.run_view = lambda request: detail(500, "Belső hiba történt.")
    app = open_app(api)

    say(app, "szakács")

    assert answers(app) == ["Ez a válasz\\."]
    assert not app.error


# --- AC-6: the RAG panel ------------------------------------------------------------------------


def test_ac6_the_rag_panel_shows_queries_hits_verdict_and_retries() -> None:
    api = FakeApi()
    api.messages.append(
        [
            rag_event(
                query="szakács",
                verdict="ambiguous",
                attempts=[
                    [],
                    [hit(COOK_URI, "szakács", 0.9124), hit("http://x/2", "cook", None, lang="en")],
                ],
            ),
            final_event(),
        ]
    )
    app = open_app(api)

    say(app, "szakács")

    texts_ = values(app.text)
    assert "foglalkozás: szakács" in texts_
    assert "2. kísérlet: szakács | angolul: cook" in texts_  # T-56: the same text once
    assert "Ítélet: megerősítésre vár" in texts_
    assert "Újrapróbálások száma: 1" in texts_
    assert "Hasonlóság, nem valószínűség." in values(app.caption)
    hits = app.dataframe[-1].value
    assert list(hits["Rang"]) == ["1", "2"]
    assert list(hits["Név"]) == ["szakács", "cook"]
    assert list(hits["URI"]) == [COOK_URI, "http://x/2"]
    assert list(hits["Hasonlóság (koszinusz)"]) == ["0,912", "csak kulcsszavas találat"]
    assert list(hits["Nyelv"]) == ["hu", "en"]


@pytest.mark.parametrize(
    ("verdict", "text"),
    [
        ("exact", "pontos egyezés"),
        ("ambiguous", "megerősítésre vár"),
        ("insufficient", "nincs megbízható egyezés"),
    ],
)
def test_ac6_the_verdict_is_in_hungarian(verdict: str, text: str) -> None:
    api = FakeApi()
    api.messages.append([rag_event(verdict=verdict), final_event()])
    app = open_app(api)

    say(app, "szakács")

    assert f"Ítélet: {text}" in values(app.text)


def test_the_panels_say_so_before_the_first_run() -> None:
    app = open_app(FakeApi())

    assert "Még nem indult lépés." in values(app.caption)
    assert "Még nem volt keresés." in values(app.caption)


def test_a_new_run_clears_the_panels_of_the_old_one() -> None:
    api = FakeApi()
    api.messages.append(
        [rag_event(query="régi"), node_start("plan"), node_end("plan"), final_event()]
    )
    api.messages.append([node_start("guard_input"), node_end("guard_input"), final_event()])
    app = open_app(api)

    say(app, "egy")
    say(app, "kettő")

    assert "foglalkozás: régi" not in values(app.text)
    assert list(app.dataframe[0].value["Lépés"]) == ["Bemenet ellenőrzése"]
