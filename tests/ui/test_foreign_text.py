"""T-26 (foreign text): nothing the model, a CV, the catalogue or the API wrote is Markdown.

The same attack string goes into every field a run can fill. The checks read the protobuf of every
element of the page, so they cover the places that are easy to forget: button labels and help
texts, radio options and their captions, alerts, captions, chat messages, the sidebar. A `text`
element and a table cell are plain by construction; those only have to show the string as it is.
"""

import re
from typing import Any

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from esco_hr_agent.ui.safe_text import plain
from ui.ui_rig import (
    COOK_URI,
    FakeApi,
    candidate_event,
    detail,
    error_event,
    final_event,
    hit,
    interrupt_event,
    markdown_surfaces,
    node_start,
    open_app,
    option,
    plan_view,
    rag_event,
    ready_body,
    sidebar_button,
)

ATTACK = (
    "![x](http://evil.test/p.png) <img src=http://evil.test/q.png> [x](javascript:alert(1)) "
    "$x$ :material/home: :red[boo] <http://evil.test/auto> www.evil.test"
)
TOKENS = [
    "![",
    "<img",
    "<http",
    "](javascript",
    "](http://evil",
    "$x$",
    ":material/",
    ":red[",
    "http://evil",
    "www.evil",
]
LEGIT_LINK = "](https://esco.ec.europa.eu/"


def assert_inert(app: AppTest) -> None:
    """No attack token survives in a surface that may be rendered as Markdown."""
    assert not app.exception
    for surface in markdown_surfaces(app):
        shown = surface.replace(LEGIT_LINK, "")
        for token in TOKENS:
            raw = re.search(r"(?<!\\)" + re.escape(token), shown)  # an escaped one is `\\token`
            assert raw is None, (token, shown[:300])


def values(elements: Any) -> list[str]:
    return [element.value for element in elements]


def say(app: AppTest, text: str = "valami") -> AppTest:
    app.chat_input[0].set_value(text).run()
    return app


def test_the_checker_catches_markdown() -> None:
    """A control: the same check fails for a page that does render the attack as Markdown."""
    page = AppTest.from_string(
        "import streamlit as st\nst.markdown('![x](http://evil.test/p.png)')"
    )
    page.run()

    with pytest.raises(AssertionError):
        assert_inert(page)


def test_an_answer_with_its_citations_and_notes_is_inert() -> None:
    api = FakeApi()
    final = final_event(
        ATTACK,
        citations=[{"number": 1, "text": ATTACK, "uri": "javascript:alert(1)"}],
    )
    final[1]["errors"] = [{"code": "x", "node": "n", "message": ATTACK, "fatal": False}]
    api.messages.append([final])
    app = say(open_app(api))

    assert_inert(app)
    assert plain(ATTACK) in values(app.chat_message[1].markdown)
    assert not app.chat_message[1].get("link_button")


def test_an_error_event_is_inert() -> None:
    api = FakeApi()
    api.messages.append([node_start("plan"), error_event(ATTACK)])
    app = say(open_app(api))

    assert_inert(app)
    assert plain(ATTACK) in values(app.chat_message[1].error)


def test_the_detail_of_a_refusal_is_inert() -> None:
    api = FakeApi()
    api.messages.append(detail(413, ATTACK))
    app = say(open_app(api))

    assert_inert(app)
    assert plain(ATTACK) in values(app.error)


def test_the_panels_show_the_attack_as_text_and_in_tables() -> None:
    api = FakeApi()
    api.plans.append(plan_view(subtasks=(ATTACK,)))
    api.messages.append(
        [
            rag_event(query=ATTACK, attempts=[[hit(COOK_URI, ATTACK, 0.9)]]),
            candidate_event(ATTACK),
            node_start("assess_candidate"),
            candidate_event(ATTACK),
            final_event(),
        ]
    )
    app = say(open_app(api))

    assert_inert(app)
    assert f"1. {ATTACK}" in values(app.text)
    assert f"foglalkozás: {ATTACK}" in values(app.text)
    assert list(app.dataframe[-1].value["Név"]) == [ATTACK]


def test_the_question_of_the_occupation_is_inert_in_its_labels_and_captions() -> None:
    api = FakeApi()
    options = [
        option(COOK_URI, ATTACK, isco=ATTACK, summary=ATTACK, link="javascript:alert(1)"),
        option(COOK_URI + "2", "jó", link="https://esco.ec.europa.eu/hu/x?uri=u"),
    ]
    event = interrupt_event(options)
    event[1]["payload"]["question"] = ATTACK
    api.messages.append([event])
    app = say(open_app(api))

    assert_inert(app)
    assert plain(ATTACK) in app.radio[0].options[0]
    assert plain(ATTACK) in app.radio[0].proto.captions[0]
    assert app.radio[0].proto.captions[1].endswith("](https://esco.ec.europa.eu/hu/x?uri=u)")


def test_the_name_of_the_chosen_occupation_is_inert_in_the_buttons_and_the_line() -> None:
    api = FakeApi(
        ready=ready_body(features=["cv_match", "interview_prep", "job_profile"]),
        occupation_uri=COOK_URI,
        occupation_label=ATTACK,
    )
    api.plans.append(plan_view())
    app = say(open_app(api))

    assert_inert(app)
    match = sidebar_button(app, "CV-k illesztése")
    assert match.label == f"CV-k illesztése: {plain(ATTACK)}"
    assert plain(ATTACK) in match.help


def test_the_alias_of_a_cv_and_the_model_name_are_plain_text() -> None:
    api = FakeApi(ready=ready_body(model={"label": ATTACK, "digest": "x"}, hw_profile=ATTACK))
    api.upload = lambda request: httpx.Response(
        201, json={"cv_id": "c", "alias": ATTACK, "pages": 1, "estimated_seconds": 120}
    )
    app = open_app(api)
    app.sidebar.text_area[0].set_value("szöveg").run()
    sidebar_button(app, "Beillesztett").click().run()

    assert_inert(app)
    texts = values(app.sidebar.text)
    assert f"{ATTACK} (becsült feldolgozási idő: kb. 2 perc)" in texts
    assert f"Modell: {ATTACK} (x)" in texts
    assert f"Hardverprofil: {ATTACK}" in texts


def test_the_reasons_of_a_service_that_is_not_ready_are_inert() -> None:
    body = ready_body(ready=False, reasons=[ATTACK])
    app = open_app(FakeApi(ready=body, ready_status=503))

    assert_inert(app)
    assert any(plain(ATTACK) in w for w in values(app.warning))


def test_an_unreachable_error_text_is_inert() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(ATTACK)

    app = open_app(FakeApi(ready=down))

    assert_inert(app)
    assert ATTACK not in " ".join(values(app.error))
