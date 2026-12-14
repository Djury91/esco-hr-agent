"""T-26 AC-7, AC-8, AC-9: the question of the occupation and "módosítom"."""

from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

from ui.ui_rig import (
    BASE_URI,
    COOK_URI,
    ESCO_PAGE,
    THREAD,
    WAITER_URI,
    FakeApi,
    default_options,
    detail,
    final_event,
    interrupt_event,
    node_start,
    open_app,
    option,
    plan_view,
    ready_body,
    sidebar_button,
    standard_run,
)

QUESTION = "Melyik foglalkozásra gondoltál\\?"


def values(elements: Any) -> list[str]:
    return [element.value for element in elements]


def asking(options: list[Any] | None = None) -> tuple[FakeApi, AppTest]:
    """A page that has sent a message and got the question back."""
    api = FakeApi()
    api.messages.append([node_start("select_occupation"), interrupt_event(options)])
    app = open_app(api)
    app.chat_input[0].set_value("szakácsot keresek").run()
    assert not app.exception
    return api, app


def continue_button(app: AppTest) -> Any:
    (found,) = [b for b in app.button if b.label == "Folytatás"]
    return found


# --- AC-7: five options and "none" --------------------------------------------------------------


def test_ac7_the_question_has_five_options_and_none_and_no_default() -> None:
    _, app = asking()

    (radio,) = app.radio
    assert len(radio.options) == 6
    assert radio.value is None
    assert radio.options[-1] == "Egyik sem ezek közül"
    assert continue_button(app).disabled
    assert QUESTION in values(app.markdown)


def test_ac7_each_option_shows_the_name_the_isco_code_the_first_sentence_and_the_link() -> None:
    _, app = asking()

    radio = app.radio[0]
    assert radio.options[0] == "szakács · ISCO-kód: 5120"
    assert radio.options[1] == "pincér · ISCO-kód: 5131"
    captions = list(radio.proto.captions)
    assert captions[0] == f"Ételeket készít\\. [Megnyitás az ESCO oldalán]({ESCO_PAGE}{COOK_URI})"
    assert captions[1].startswith("Vendéget szolgál ki\\. [Megnyitás az ESCO oldalán](https://")
    assert captions[-1] == ""


def test_ac7_picking_an_option_enables_the_button_and_it_calls_resume() -> None:
    api, app = asking()
    api.resumes.append(standard_run("Szakács lett."))

    app.radio[0].set_value(WAITER_URI).run()
    assert not continue_button(app).disabled
    continue_button(app).click().run()

    (sent,) = api.sent("POST", "/resume")
    assert sent.path == f"/v1/runs/{THREAD}/resume"
    assert sent.json == {"clarify": {"choice": WAITER_URI}}
    assert not app.radio
    assert values(app.chat_message[-1].markdown) == ["Szakács lett\\."]
    assert values(app.chat_message[-2].markdown) == ["pincér"]


def test_ac7_none_of_them_sends_none() -> None:
    api, app = asking()
    api.resumes.append([final_event("Nem találtam.", status="no_result")])

    app.radio[0].set_value("none").run()
    continue_button(app).click().run()

    assert api.sent("POST", "/resume")[0].json == {"clarify": {"choice": "none"}}
    assert not app.radio


def test_ac7_without_none_in_the_payload_there_is_no_none_option() -> None:
    api = FakeApi()
    event = interrupt_event()
    event[1]["payload"]["allow_none"] = False
    api.messages.append([event])
    app = open_app(api)
    app.chat_input[0].set_value("x").run()

    assert len(app.radio[0].options) == 5


def test_ac7_the_options_come_in_the_order_of_the_payload() -> None:
    options = list(reversed(default_options()))
    _, app = asking(options)

    assert [o.split(" · ")[0] for o in app.radio[0].options[:-1]] == [
        "cukrász",
        "konyhai kisegítő",
        "séf",
        "pincér",
        "szakács",
    ]


def test_ac7_an_english_name_is_marked() -> None:
    _, app = asking([option(COOK_URI, "cook", lang="en", isco="5120")])

    assert app.radio[0].options[0] == "cook · ISCO-kód: 5120 · angol megnevezés"


def test_ac7_an_option_without_a_uri_or_a_name_is_left_out_and_a_bad_link_is_not_a_link() -> None:
    options: list[Any] = [
        option(COOK_URI, "szakács", link="javascript:alert(1)"),
        {"label": "nincs uri"},
        {"uri": BASE_URI + "x"},
        "nem objektum",
        option(WAITER_URI, "pincér", link="https://esco.ec.europa.eu.evil.test/x"),
    ]
    _, app = asking(options)

    radio = app.radio[0]
    assert [o.split(" · ")[0] for o in radio.options] == [
        "szakács",
        "pincér",
        "Egyik sem ezek közül",
    ]
    assert all("](" not in caption for caption in radio.proto.captions)


def test_ac7_a_question_with_nothing_to_choose_does_not_crash() -> None:
    api = FakeApi()
    event = interrupt_event([])
    event[1]["payload"]["allow_none"] = False
    api.messages.append([event])
    app = open_app(api)

    app.chat_input[0].set_value("x").run()

    assert not app.exception
    assert not app.radio


def test_ac7_the_radio_is_disabled_while_the_choice_is_being_sent() -> None:
    api, app = asking()
    states: list[bool] = []
    from ui.ui_rig import live_tree

    api.between = lambda chunk: states.append(live_tree().radio[0].disabled)

    app.radio[0].set_value(COOK_URI).run()
    continue_button(app).click().run()

    assert states and all(states)


def test_ac7_a_second_question_is_a_fresh_radio_with_no_choice() -> None:
    api, app = asking()
    api.resumes.append([interrupt_event([option(COOK_URI, "szakács")])])

    app.radio[0].set_value(COOK_URI).run()
    continue_button(app).click().run()

    assert len(app.radio) == 1
    assert app.radio[0].value is None
    assert continue_button(app).disabled


def test_ac7_a_new_message_closes_an_unanswered_question() -> None:
    api, app = asking()
    api.messages.append(standard_run("Új keresés."))

    app.chat_input[0].set_value("inkább valami más").run()

    assert not app.radio
    assert api.sent("POST", "/messages")[-1].json == {"message": "inkább valami más"}


# --- AC-9: a refused choice stays open ----------------------------------------------------------


def test_ac9_a_422_on_the_resume_shows_an_error_and_keeps_the_question_open() -> None:
    api, app = asking()
    api.resumes.append(detail(422, [{"loc": ["clarify", "choice"], "type": "not_offered"}]))

    app.radio[0].set_value(COOK_URI).run()
    continue_button(app).click().run()

    assert not app.exception
    assert any("nem szerepelt a felajánlott lehetőségek között" in e for e in values(app.error))
    assert len(app.radio) == 1
    assert app.radio[0].value == COOK_URI
    assert not continue_button(app).disabled
    assert not app.chat_input[0].disabled


def test_ac9_the_choice_can_be_sent_again_after_a_refusal() -> None:
    api, app = asking()
    api.resumes.extend(
        [detail(422, [{"loc": ["clarify"], "type": "not_asked"}]), standard_run("Kész.")]
    )

    app.radio[0].set_value(COOK_URI).run()
    continue_button(app).click().run()
    continue_button(app).click().run()

    assert len(api.sent("POST", "/resume")) == 2
    assert not app.error
    assert not app.radio


def test_a_run_that_waits_for_no_answer_drops_the_question() -> None:
    api, app = asking()
    api.resumes.append(detail(409, "A futás nem vár válaszra."))

    app.radio[0].set_value(COOK_URI).run()
    continue_button(app).click().run()

    assert any("A futás nem vár válaszra" in e for e in values(app.error))
    assert not app.radio
    assert len(api.sleeps) == 0


@pytest.mark.parametrize("status", [500, 503])
def test_a_server_error_on_the_resume_keeps_the_question_so_the_user_can_try_again(
    status: int,
) -> None:
    api, app = asking()
    api.resumes.append(detail(status, "Belső hiba történt."))

    app.radio[0].set_value(COOK_URI).run()
    continue_button(app).click().run()

    assert app.error
    assert len(app.radio) == 1 and not continue_button(app).disabled


# --- AC-8: "módosítom" --------------------------------------------------------------------------

MESSAGE = "szakácsot keresek"


def exact_match() -> tuple[FakeApi, AppTest]:
    """An exact match: the occupation is taken without a question."""
    api = FakeApi(ready=ready_body(), occupation_uri=COOK_URI)
    api.plans.append(plan_view("job_profile"))
    api.messages.append(standard_run("Szakács."))
    app = open_app(api)
    app.chat_input[0].set_value(MESSAGE).run()
    assert not app.exception
    return api, app


def revise_button(app: AppTest) -> Any:
    (found,) = [b for b in app.button if b.label == "Módosítom"]
    return found


def test_ac8_an_exact_match_asks_nothing_but_offers_to_change_it() -> None:
    _, app = exact_match()

    assert not app.radio
    assert "**Kiválasztott foglalkozás:** szakács" in values(app.markdown)
    assert not revise_button(app).disabled


def test_ac8_the_button_starts_a_new_run_with_the_old_message_the_old_intent_and_reselect() -> None:
    api, app = exact_match()
    api.messages.append([interrupt_event()])

    revise_button(app).click().run()

    last = api.sent("POST", "/messages")[-1].json
    assert last == {"message": MESSAGE, "intent_hint": "job_profile", "reselect": True}
    assert "Módosítom" not in last["message"]
    assert len(app.radio[0].options) == 6


def test_ac8_the_label_of_the_button_is_never_sent_as_the_message() -> None:
    api, app = exact_match()

    revise_button(app).click().run()

    assert [r.json["message"] for r in api.sent("POST", "/messages")] == [MESSAGE, MESSAGE]


def test_ac8_the_intent_of_the_last_run_is_the_hint() -> None:
    api, app = exact_match()
    api.plans.append(plan_view("cv_match"))
    api.messages.append(standard_run("Illesztés."))
    sidebar_button(app, "CV-k illesztése").click().run()

    revise_button(app).click().run()

    assert api.sent("POST", "/messages")[-1].json["intent_hint"] == "cv_match"


def test_ac8_the_new_choice_replaces_the_occupation_and_the_message_that_gave_it() -> None:
    api, app = exact_match()
    api.messages.append([interrupt_event()])
    api.resumes.append(standard_run("Pincér."))
    revise_button(app).click().run()
    api.occupation_uri = WAITER_URI
    api.occupation_label = "pincér"

    app.radio[0].set_value(WAITER_URI).run()
    continue_button(app).click().run()

    assert "**Kiválasztott foglalkozás:** pincér" in values(app.markdown)
    assert not [b for b in app.sidebar.button if b.label == "CV-k illesztése: szakács"]


def test_ac8_a_refused_reselect_is_a_message_not_a_crash() -> None:
    api, app = exact_match()
    api.messages.append(detail(422, [{"loc": ["reselect"], "type": "no_earlier_choice"}]))

    revise_button(app).click().run()

    assert any("korábbi választásod" in e for e in values(app.error))
    assert not app.exception


def test_ac8_no_button_before_there_is_an_occupation() -> None:
    app = open_app(FakeApi())

    assert not [b for b in app.button if b.label == "Módosítom"]
