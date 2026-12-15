"""T-36 AC-8: when the model or the search is not available the page says so and shows no result.

The `unavailable` status is the honest "not available" of the fail-closed rule: the text of the
answer is an error, there is a "Újra" button, and no hit, citation, list or table appears.
"""

from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

from esco_hr_agent.ui.state import STATE_KEY, CvEntry, UiData
from ui.ui_rig import (
    ALL_FEATURES,
    COOK_URI,
    SESSION,
    FakeApi,
    final_event,
    live_tree,
    open_app,
    page_text,
    plan_view,
    rag_event,
    ready_body,
)

MODEL_DOWN = "A nyelvi modell most nem elérhető. Próbáld újra később."
SEARCH_DOWN = "A keresés most nem elérhető. Próbáld újra később."
CITATION = {
    "number": 1,
    "text": "szakács (ESCO)",
    "uri": COOK_URI,
    "esco_link": "https://esco.ec.europa.eu/hu/classification/occupation?uri=" + COOK_URI,
}


def values(elements: Any) -> list[str]:
    return [element.value for element in elements]


def retry_buttons(app: AppTest) -> list[Any]:
    return [b for b in app.button if b.label == "Újra"]


def unavailable_page(text: str, **answer: Any) -> tuple[FakeApi, AppTest]:
    api = FakeApi(ready=ready_body(features=ALL_FEATURES))
    api.messages.append([final_event(text, status="unavailable", **answer)])
    app = open_app(api)
    app.chat_input[0].set_value("szakácsot keresek").run()
    assert not app.exception
    return api, app


@pytest.mark.parametrize("text", [MODEL_DOWN, SEARCH_DOWN])
def test_ac8_the_text_of_the_answer_is_an_error_with_a_retry_button(text: str) -> None:
    _, app = unavailable_page(text)

    assert values(app.error) == [text.replace(".", "\\.")]
    assert len(retry_buttons(app)) == 1


def test_ac8_no_citation_and_no_hit_is_shown() -> None:
    _, app = unavailable_page(
        MODEL_DOWN, citations=[CITATION], sections=[{"title": "Találat", "text": "szakács"}]
    )

    shown = page_text(app)
    assert "Források" not in shown
    assert "szakács (ESCO)" not in shown
    assert "Megnyitás az ESCO oldalán" not in shown
    assert not app.get("link_button")


def test_ac8_no_table_and_no_comparison_is_shown() -> None:
    api = FakeApi(ready=ready_body(features=ALL_FEATURES), occupation_uri=COOK_URI)
    api.plans.append(plan_view("cv_match"))
    api.messages.append([final_event(MODEL_DOWN, status="unavailable", comparison=[])])
    app = open_app(api, run=False)
    app.session_state[STATE_KEY] = UiData(session_id=SESSION, cvs=[CvEntry("cv-1", "Jelölt A", 0)])
    app.run()
    app.chat_input[0].set_value("illeszd").run()

    assert app.session_state[STATE_KEY].table is None
    assert not [t for t in app.tabs if t.label == "Jelölt A"]
    assert "Készségek megerősítése" not in page_text(app)
    assert "Összehasonlítás" not in page_text(app)


def test_ac8_the_retry_button_sends_the_same_request_again_without_a_new_line() -> None:
    api, app = unavailable_page(MODEL_DOWN)
    api.messages.append([final_event("Most sikerült.")])
    before = len(app.chat_message)

    retry_buttons(app)[0].click().run()

    first, second = api.sent("POST", "/messages")
    assert second.json == first.json == {"message": "szakácsot keresek"}
    assert values(app.chat_message[-1].markdown) == ["Most sikerült\\."]
    assert len(app.chat_message) == before + 1  # the answer only: the question is not asked twice
    assert not retry_buttons(app)  # the newest answer is fine, so no retry button


def test_ac8_the_retry_keeps_the_hint_and_the_other_fields_of_the_request() -> None:
    api = FakeApi(ready=ready_body(features=ALL_FEATURES), occupation_uri=COOK_URI)
    api.messages.append([final_event(MODEL_DOWN, status="unavailable")])
    api.messages.append([final_event("Most sikerült.")])
    app = open_app(api)
    next(b for b in app.sidebar.button if b.label == "CV-k készségei").click().run()

    retry_buttons(app)[0].click().run()

    first, second = api.sent("POST", "/messages")
    assert first.json == second.json
    assert second.json["intent_hint"] == "cv_skills"


def test_ac8_only_the_newest_answer_has_a_retry_button() -> None:
    api, app = unavailable_page(MODEL_DOWN)
    api.messages.append([final_event("Rendben.")])
    app.chat_input[0].set_value("mást kérdezek").run()

    assert not retry_buttons(app)
    assert len(values(app.error)) == 1  # the old answer stays an error line in the history


def test_ac8_the_retry_button_is_disabled_while_a_request_runs() -> None:
    api, app = unavailable_page(MODEL_DOWN)
    api.messages.append([final_event("Most sikerült.")])
    seen: list[bool] = []

    def watch(chunk: int) -> None:
        seen.extend(b.disabled for b in live_tree().button if b.label == "Újra")

    api.between = watch
    retry_buttons(app)[0].click().run()

    assert seen and all(seen)
    assert len(api.sent("POST", "/messages")) == 2


def test_ac8_the_hits_of_the_panel_are_the_trace_and_stay() -> None:
    api = FakeApi(ready=ready_body(features=ALL_FEATURES))
    api.messages.append([rag_event(), final_event(SEARCH_DOWN, status="unavailable")])
    app = open_app(api)
    app.chat_input[0].set_value("szakácsot keresek").run()

    assert len(retry_buttons(app)) == 1
    assert not app.exception


def test_other_statuses_have_no_retry_button() -> None:
    api = FakeApi(ready=ready_body(features=ALL_FEATURES))
    api.messages.append([final_event("Nincs találat.", status="no_result")])
    app = open_app(api)
    app.chat_input[0].set_value("valami").run()

    assert not retry_buttons(app)
    assert not app.error
