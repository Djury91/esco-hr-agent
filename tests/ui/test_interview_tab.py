"""T-36 AC-4, AC-5, AC-6, AC-9, AC-10: the interview settings, the sheet and the outbox tab.

The settings live in the sidebar and go out only with the "Interjú előkészítése" button, which is
the one request that carries an `intent_hint` (typed text never does). The names of the calendars
come from `GET /v1/interviewers`; the page knows no name of its own.
"""

from typing import Any

from streamlit.testing.v1 import AppTest

from esco_hr_agent.api.schemas import MAX_INTERVIEWERS
from esco_hr_agent.ui.safe_text import plain
from esco_hr_agent.ui.state import STATE_KEY, CvEntry, InterviewSettings, Occupation, UiData
from ui.ui_rig import (
    ALL_FEATURES,
    COOK_URI,
    SESSION,
    FakeApi,
    detail,
    essential,
    final_with_interview,
    interview_view,
    markdown_surfaces,
    open_app,
    outbox_entry,
    page_text,
    question_view,
    ready_body,
    skill_uri,
)

CALENDARS = ["Teszt Aladár", "Minta Beáta", "Példa Csaba"]
SKILLS = [
    (1, "zöldség vágása"),
    (2, "alapanyagok kezelése"),
    (3, "étel főzése"),
    (4, "Éttermi higiénia"),
    (5, "tálalás"),
    (6, "recept olvasása"),
    (7, "árukészlet kezelése"),
]
#: the first five by name, the accents and the case left out of the comparison
FIRST_FIVE = [2, 7, 3, 4, 6]
INTERVIEW_MESSAGE = "Készítsd elő az interjút a kiválasztott foglalkozáshoz."
NOT_FOUND = "nem találtam rá bizonyítékot a CV-ben"


def values(elements: Any) -> list[str]:
    return [element.value for element in elements]


def api_with(**changes: Any) -> FakeApi:
    api = FakeApi(
        ready=ready_body(features=ALL_FEATURES),
        occupation_uri=COOK_URI,
        interviewers=CALENDARS,
        essential_skills=[essential(n, label) for n, label in SKILLS],
    )
    for name, value in changes.items():
        setattr(api, name, value)
    return api


def open_page(api: FakeApi, *, cvs: int = 1, data: UiData | None = None) -> AppTest:
    """The page with a chosen occupation (with its skills) and `cvs` uploaded CVs in the memory."""
    app = open_app(api, run=False)
    occupation = Occupation(COOK_URI, "szakács", "hu", tuple((skill_uri(n), t) for n, t in SKILLS))
    app.session_state[STATE_KEY] = data or UiData(
        session_id=SESSION,
        cvs=[CvEntry(f"cv-{n}", f"Jelölt {chr(64 + n)}", 0) for n in range(1, cvs + 1)],
        occupation=occupation,
        occupation_message="szakácsot keresek",
    )
    app.run()
    assert not app.exception
    return app


def named(app: AppTest, start: str) -> Any:
    (found,) = [b for b in app.sidebar.button if b.label.startswith(start)]
    return found


def refresh_button(app: AppTest) -> Any:
    return next(b for b in app.button if b.label == "Lista frissítése")


def selector(app: AppTest, label: str) -> Any:
    (found,) = [m for m in app.sidebar.multiselect if m.label == label]
    return found


def interview_body(api: FakeApi) -> dict[str, Any]:
    body: dict[str, Any] = api.sent("POST", "/messages")[-1].json
    return body


# --- AC-4: the calendars, the duration, the highlights ------------------------------------------


def test_ac4_the_calendars_come_from_the_interviewers_endpoint() -> None:
    api = api_with(interviewers=["Egyedi Név", "Másik Név"])
    app = open_page(api)

    assert selector(app, "Interjúztatói naptárak").options == ["Egyedi Név", "Másik Név"]
    assert len(api.sent("GET", "/v1/interviewers")) == 1


def test_ac4_the_choice_goes_into_the_request_with_the_duration() -> None:
    api = api_with()
    app = open_page(api)

    selector(app, "Interjúztatói naptárak").set_value(CALENDARS[:2]).run()
    (duration,) = [n for n in app.sidebar.number_input if n.label == "Az interjú hossza (perc)"]
    assert duration.value == 60
    duration.set_value(90).run()
    named(app, "Interjú előkészítése").click().run()

    options = interview_body(api)["interview_options"]
    assert options["interviewers"] == CALENDARS[:2]
    assert options["duration_min"] == 90
    assert interview_body(api)["intent_hint"] == "interview_prep"
    assert interview_body(api)["message"] == INTERVIEW_MESSAGE


def test_ac4_the_highlights_default_to_the_first_five_required_skills_by_name() -> None:
    api = api_with()
    app = open_page(api)

    box = selector(app, "Kiemelt készségek (legfeljebb 5)")
    assert box.value == [skill_uri(n) for n in FIRST_FIVE]
    assert [box.format_func(v) for v in box.value][:2] == [
        "alapanyagok kezelése",
        "árukészlet kezelése",
    ]
    named(app, "Interjú előkészítése").click().run()

    assert interview_body(api)["interview_options"]["highlighted"] == [
        skill_uri(n) for n in FIRST_FIVE
    ]


def test_ac4_a_chosen_highlight_replaces_the_default() -> None:
    api = api_with()
    app = open_page(api)

    selector(app, "Kiemelt készségek (legfeljebb 5)").set_value([skill_uri(1), skill_uri(5)]).run()
    named(app, "Interjú előkészítése").click().run()

    assert interview_body(api)["interview_options"]["highlighted"] == [skill_uri(1), skill_uri(5)]


def test_ac4_the_settings_are_in_the_sidebar_only_when_the_interview_works() -> None:
    api = api_with(ready=ready_body(features=["cv_match", "job_profile"]))
    app = open_page(api)

    assert not app.sidebar.multiselect
    assert not app.sidebar.number_input
    assert not api.sent("GET", "/v1/interviewers")


def test_ac4_calendars_that_cannot_be_read_are_said_and_asked_again_on_request() -> None:
    api = api_with(interviewers=None)
    app = open_page(api)

    assert "A naptárak listáját most nem tudtam lekérni." in values(app.sidebar.caption)
    app.run()
    assert len(api.sent("GET", "/v1/interviewers")) == 1  # not asked again on every run
    api.interviewers = CALENDARS
    named(app, "Naptárak újra lekérése").click().run()

    assert len(api.sent("GET", "/v1/interviewers")) == 2
    assert selector(app, "Interjúztatói naptárak").options == CALENDARS


def test_ac4_an_untouched_default_without_skills_sends_the_plain_button_body() -> None:
    api = api_with(essential_skills=[])
    app = open_page(api)
    app.session_state[STATE_KEY].occupation = Occupation(COOK_URI, "szakács", "hu")
    app.run()

    named(app, "Interjú előkészítése").click().run()

    assert interview_body(api) == {"message": INTERVIEW_MESSAGE, "intent_hint": "interview_prep"}


def test_q199_the_pickers_have_a_hungarian_placeholder_and_no_select_all() -> None:
    """The first browser check (STATUS Q136, Q199) found Streamlit's own English "Choose options"
    and "Select all" in these pickers; "Select all" also chose every calendar in one click."""
    app = open_page(api_with(), cvs=2)

    for label in ("Interjúztatói naptárak", "Kiemelt készségek (legfeljebb 5)"):
        picker = selector(app, label)
        assert picker.proto.placeholder == "Válassz egyet vagy többet"
        assert not picker.proto.select_all
    (pick,) = [s for s in app.sidebar.selectbox if s.label == "Az interjú jelöltje"]
    assert pick.proto.placeholder == "Válassz egyet"


def test_ac4_several_cvs_need_a_chosen_candidate_and_only_that_one_is_sent() -> None:
    api = api_with()
    app = open_page(api, cvs=2)

    assert named(app, "Interjú előkészítése").disabled
    assert any("válaszd ki" in c for c in values(app.sidebar.caption))
    (pick,) = [s for s in app.sidebar.selectbox if s.label == "Az interjú jelöltje"]
    assert pick.value is None
    pick.set_value("cv-2").run()
    assert not named(app, "Interjú előkészítése").disabled
    named(app, "Interjú előkészítése").click().run()

    assert interview_body(api)["cv_ids"] == ["cv-2"]


def test_ac4_one_cv_needs_no_choice_and_no_cv_ids() -> None:
    api = api_with()
    app = open_page(api, cvs=1)

    assert not [s for s in app.sidebar.selectbox if s.label == "Az interjú jelöltje"]
    named(app, "Interjú előkészítése").click().run()

    assert "cv_ids" not in interview_body(api)


def test_ac4_typed_text_carries_no_interview_options() -> None:
    api = api_with()
    app = open_page(api)

    app.chat_input[0].set_value("kérdezz a főzésről").run()

    assert set(interview_body(api)) == {"message"}


# --- AC-5: at most five highlights ---------------------------------------------------------------


def test_q136_the_calendars_stop_where_the_api_stops() -> None:
    app = open_page(api_with())

    box = selector(app, "Interjúztatói naptárak")

    assert box.proto.max_selections == MAX_INTERVIEWERS == 5


def test_ac5_the_selector_stops_at_five_and_five_go_out() -> None:
    api = api_with()
    app = open_page(api)
    box = selector(app, "Kiemelt készségek (legfeljebb 5)")
    assert box.proto.max_selections == 5

    five = [skill_uri(n) for n in (1, 2, 3, 4, 5)]
    box.set_value(five).run()
    named(app, "Interjú előkészítése").click().run()

    assert interview_body(api)["interview_options"]["highlighted"] == five


def test_ac5_streamlit_itself_refuses_a_sixth_selection() -> None:
    app = open_page(api_with())

    six = [skill_uri(n) for n in (1, 2, 3, 4, 5, 6)]
    selector(app, "Kiemelt készségek (legfeljebb 5)").set_value(six).run()

    assert app.exception


def test_ac5_a_sixth_highlight_never_reaches_the_request() -> None:
    settings = InterviewSettings(highlighted=[skill_uri(n) for n in range(1, 8)])

    assert settings.extras()["interview_options"]["highlighted"] == [
        skill_uri(n) for n in range(1, 6)
    ]
    repeated = InterviewSettings(highlighted=[skill_uri(1)] * 6 + [skill_uri(2)])
    assert repeated.extras()["interview_options"]["highlighted"] == [skill_uri(1), skill_uri(2)]


# --- AC-6 and the sheet --------------------------------------------------------------------------


def sheet_page(interview: dict[str, Any] | None, *, cvs: int = 1) -> tuple[FakeApi, AppTest]:
    api = api_with()
    api.messages.append([final_with_interview(interview)])
    app = open_page(api, cvs=cvs)
    named(app, "Interjú előkészítése").click().run()
    assert not app.exception
    return api, app


def test_ac6_every_question_shows_who_wrote_it() -> None:
    _, app = sheet_page(interview_view())

    shown = values(app.text)
    assert "Mesélj a(z) 1. készségről?" in shown
    assert any(line.endswith("nyelvi modell írta") for line in shown)
    assert any(line.endswith("sablonból") for line in shown)


def test_ac6_a_skill_without_evidence_in_the_cv_says_so() -> None:
    _, app = sheet_page(interview_view(), cvs=1)

    assert values(app.caption).count(NOT_FOUND) == 2


def test_ac6_without_a_cv_the_questions_are_not_said_to_lack_evidence() -> None:
    _, app = sheet_page(interview_view(), cvs=0)

    assert NOT_FOUND not in page_text(app)


def test_ac4_the_sheet_says_how_many_pending_skills_have_no_question() -> None:
    _, app = sheet_page(interview_view(pending_count=3))

    assert "3 kötelező készségre nem készült kérdés, mert a döntésük még függőben van." in values(
        app.text
    )


def test_ac4_no_pending_skill_no_note() -> None:
    _, app = sheet_page(interview_view(pending_count=0))

    assert not [t for t in values(app.text) if "nem készült kérdés" in t]


def test_the_sheet_shows_the_alias_the_day_and_the_times_and_marks_a_sent_letter() -> None:
    sent = interview_view(
        day_confirmation="Így értettem: kedd.", sent_at="2026-12-15T10:00:00+01:00"
    )
    _, app = sheet_page(sent)

    shown = values(app.text)
    assert "Így értettem: kedd." in shown
    assert any("2026. december 22., kedd 10:00–11:00" in t for t in shown)
    assert any(t.startswith("A levelet elküldtem") for t in shown)
    assert any("Jelölt A" in h for h in values(app.subheader))


def test_the_sheet_of_a_run_without_questions_says_so() -> None:
    _, app = sheet_page(interview_view(questions=[], slots=[]))

    assert "Ehhez az interjúhoz most nincs kérdés." in values(app.text)


def test_the_foreign_texts_of_the_sheet_are_plain() -> None:
    attack = "![x](http://evil.test/p.png) [x](javascript:alert(1)) :red[boo]"
    view = interview_view(
        alias=attack,
        questions=[{**question_view(1), "skill_label": attack, "question": attack}],
        day_confirmation=attack,
    )
    _, app = sheet_page(view)

    for surface in markdown_surfaces(app):
        for token in ("![", "](javascript", ":red["):
            assert token not in surface
    assert attack in values(app.text)


# --- AC-9: the outbox tab ------------------------------------------------------------------------


def test_ac9_the_two_tabs_are_there_when_the_interview_works() -> None:
    app = open_page(api_with())

    assert [tab.label for tab in app.tabs] == ["Interjú", "Kimenő levelek (mock)"]


def test_ac9_no_tabs_when_there_is_no_interview() -> None:
    app = open_page(api_with(ready=ready_body(features=["cv_match", "job_profile"])))

    assert not app.tabs


def test_ac9_the_list_is_read_when_the_page_opens_and_not_on_every_run() -> None:
    api = api_with(outbox=[outbox_entry(1), outbox_entry(2, "Másik tárgy")])
    app = open_page(api)

    assert len(api.sent("GET", "/v1/outbox")) == 1  # at open (T-58 AC-10)
    app.run()
    assert len(api.sent("GET", "/v1/outbox")) == 1  # a redraw does not read it again
    refresh_button(app).click().run()

    assert len(api.sent("GET", "/v1/outbox")) == 2
    shown = values(app.text)
    assert any(
        "Meghívó interjúra: szakács" in t and "2026. december 22., kedd 10:00–11:00" in t
        for t in shown
    )
    assert any("Másik tárgy" in t for t in shown)
    assert all("@" not in t for t in shown)
    assert sum("[EMAIL_1]" in t for t in shown) == 2


def test_ac9_an_empty_outbox_and_a_failing_one_are_told() -> None:
    api = api_with(outbox=[])
    app = open_page(api)
    refresh = refresh_button(app)

    refresh.click().run()
    assert "Még nem küldtem el levelet." in values(app.text)

    api.outbox = detail(
        503, "A kimenő levelek listája most nem olvasható. Kérlek próbáld újra később."
    )
    refresh_button(app).click().run()
    assert plain(
        "A kimenő levelek listája most nem olvasható. Kérlek próbáld újra később."
    ) in values(app.error)
    assert not app.exception


def test_ac9_the_list_is_read_again_after_a_letter_was_sent() -> None:
    api = api_with(outbox=[outbox_entry(1)])
    sent = interview_view(sent_at="2026-12-15T10:00:00+01:00")
    api.messages.append([final_with_interview(sent, "Elküldtem.")])
    app = open_page(api)
    read_at_open = len(api.sent("GET", "/v1/outbox"))

    named(app, "Interjú előkészítése").click().run()

    assert len(api.sent("GET", "/v1/outbox")) == read_at_open + 1
    assert any("Meghívó interjúra: szakács" in t for t in values(app.text))


def test_ac9_a_subject_of_the_outbox_is_plain_text() -> None:
    attack = "![x](http://evil.test/p.png) :red[boo]"
    api = api_with(outbox=[outbox_entry(1, attack)])
    app = open_page(api)
    refresh_button(app).click().run()

    assert any(attack in t for t in values(app.text))
    for surface in markdown_surfaces(app):
        assert "![" not in surface


# --- AC-10: the four quick buttons -------------------------------------------------------


def test_ac10_all_four_quick_buttons_work_when_the_service_has_all_four_functions() -> None:
    app = open_page(api_with())

    labels = {
        b.label.split(":")[0]: b.disabled
        for b in app.sidebar.button
        if b.key and b.key.startswith("quick-")
    }
    assert labels == {
        "Kit keresel?": False,
        "CV-k illesztése": False,
        "CV-k készségei": False,
        "Interjú előkészítése": False,
    }


def test_ac10_a_missing_function_keeps_its_button_disabled() -> None:
    app = open_page(api_with(ready=ready_body(features=["cv_match", "job_profile", "cv_skills"])))

    assert named(app, "Interjú előkészítése").disabled
    assert not named(app, "CV-k készségei").disabled


def test_ac10_the_occupation_rule_stays() -> None:
    app = open_app(FakeApi(ready=ready_body(features=ALL_FEATURES)))

    assert named(app, "CV-k illesztése").disabled
    assert named(app, "Interjú előkészítése").disabled
    assert not named(app, "CV-k készségei").disabled
    assert not named(app, "Kit keresel?").disabled


def test_the_calendar_names_are_plain_text_in_the_sidebar() -> None:
    attack = "![x](http://evil.test/p.png) :red[boo]"
    app = open_page(api_with(interviewers=[attack]))

    for surface in markdown_surfaces(app):
        assert "![" not in surface
        assert ":red[" not in surface


def test_a_failing_request_for_the_calendars_is_not_a_crash() -> None:
    api = api_with(interviewers=None)
    app = open_page(api)

    assert not app.exception
    assert len(api.sent("GET", "/v1/interviewers")) == 1
