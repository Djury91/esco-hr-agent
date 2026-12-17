"""T-26 AC-3, AC-4, AC-14: the sidebar: CVs, samples, the model, the quick buttons."""

from pathlib import Path
from typing import Any

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from esco_hr_agent.samples import default_samples_dir, load_samples, read_sample_text
from ui.ui_rig import (
    COOK_URI,
    SESSION,
    FakeApi,
    detail,
    final_event,
    open_app,
    page_text,
    plan_view,
    ready_body,
)

MATCH = "Illeszd a feltöltött önéletrajzokat a kiválasztott foglalkozáshoz."
SKILLS = "Mutasd meg, milyen készségek szerepelnek a feltöltött önéletrajzokban."
INTERVIEW = "Készítsd elő az interjút a kiválasztott foglalkozáshoz."
ALL_FEATURES = ["cv_match", "cv_skills", "interview_prep", "job_profile"]


def values(elements: Any) -> list[str]:
    return [element.value for element in elements]


def named(app: AppTest, start: str) -> Any:
    (found,) = [b for b in app.sidebar.button if b.label.startswith(start)]
    return found


def say(app: AppTest, text: str) -> AppTest:
    app.chat_input[0].set_value(text).run()
    assert not app.exception
    return app


def with_occupation(
    features: list[str] | None = None, label: str = "szakács"
) -> tuple[FakeApi, AppTest]:
    """A page whose session has chosen an occupation (the first message did it)."""
    api = FakeApi(
        ready=ready_body(features=features or ALL_FEATURES),
        occupation_uri=COOK_URI,
        occupation_label=label,
    )
    api.plans.append(plan_view("job_profile"))
    api.messages.append([final_event("Szakács.")])
    app = open_app(api)
    say(app, "szakácsot keresek")
    return api, app


# --- the model and the profile ------------------------------------------------------------------


def test_ac3_the_running_model_and_the_hardware_profile_are_shown() -> None:
    digest = "68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7"
    body = ready_body(mock=False, model={"label": "gemma3:4b-it-q4_K_M", "digest": digest})
    app = open_app(FakeApi(ready=body | {"hw_profile": "low"}))

    texts = values(app.sidebar.text)
    assert f"Modell: gemma3:4b-it-q4_K_M ({digest[:12]})" in texts
    assert "Hardverprofil: low" in texts


# --- CVs ----------------------------------------------------------------------------------------


def test_ac3_pasted_text_is_uploaded_as_it_is_and_the_estimate_is_shown() -> None:
    api = FakeApi()
    app = open_app(api)
    text = "Kiss Éva\nEladó voltam, ő és ű."

    app.sidebar.text_area[0].set_value(text).run()
    named(app, "Beillesztett").click().run()

    (sent,) = api.sent("POST", "/cvs")
    assert sent.text == text
    assert sent.headers["content-type"] == "text/plain; charset=utf-8"
    assert "Jelölt A (becsült feldolgozási idő: kb. 2 perc)" in values(app.sidebar.text)
    assert not app.sidebar.text_area[0].value  # the box is empty again


def test_ac3_a_cv_that_is_in_the_cache_says_so() -> None:
    api = FakeApi()
    api.upload = lambda request: httpx.Response(
        201, json={"cv_id": "cv-9", "alias": "Jelölt Z", "pages": 1, "estimated_seconds": 0}
    )
    app = open_app(api)

    app.sidebar.text_area[0].set_value("szöveg").run()
    named(app, "Beillesztett").click().run()

    assert "Jelölt Z (előre feldolgozva, nem kell rá várni)" in values(app.sidebar.text)  # T-57


def test_ac3_an_empty_text_cannot_be_added() -> None:
    api = FakeApi()
    app = open_app(api)
    assert named(app, "Beillesztett").disabled

    app.sidebar.text_area[0].set_value("   \n ").run()

    assert named(app, "Beillesztett").disabled
    assert api.sent("POST", "/cvs") == []


def test_ac3_a_text_file_is_uploaded_and_its_name_goes_nowhere() -> None:
    api = FakeApi()
    app = open_app(api)
    name = "Kovács János önéletrajza.txt"

    app.sidebar.file_uploader[0].set_value([(name, "Önéletrajz\nő".encode(), "text/plain")]).run()

    (sent,) = api.sent("POST", "/cvs")
    assert sent.text == "Önéletrajz\nő"
    assert "Kovács" not in repr(api.requests) and "Kovács" not in page_text(app)
    assert "Jelölt A (becsült feldolgozási idő: kb. 2 perc)" in values(app.sidebar.text)
    app.run()
    assert len(api.sent("POST", "/cvs")) == 1  # the same file is not sent again


def test_ac3_a_file_with_a_bom_is_read_without_it() -> None:
    api = FakeApi()
    app = open_app(api)

    app.sidebar.file_uploader[0].set_value([("a.txt", b"\xef\xbb\xbfSzia", "text/plain")]).run()

    assert api.sent("POST", "/cvs")[0].text == "Szia"


def test_ac3_a_file_that_is_not_utf8_is_refused_in_hungarian() -> None:
    api = FakeApi()
    app = open_app(api)

    app.sidebar.file_uploader[0].set_value(
        [("a.txt", b"\xe1rv\xedzt\xfbr\xf5", "text/plain")]
    ).run()

    assert not app.exception
    assert "A fájl nem UTF\\-8 kódolású szöveg\\." in values(app.error)
    assert api.sent("POST", "/cvs") == []


def test_ac3_several_files_are_several_cvs() -> None:
    api = FakeApi()
    app = open_app(api)

    app.sidebar.file_uploader[0].set_value(
        [("a.txt", b"egy", "text/plain"), ("b.txt", b"ketto", "text/plain")]
    ).run()

    assert [r.text for r in api.sent("POST", "/cvs")] == ["egy", "ketto"]
    assert [t for t in values(app.sidebar.text) if t.startswith("Jelölt")] == [
        "Jelölt A (becsült feldolgozási idő: kb. 2 perc)",
        "Jelölt B (becsült feldolgozási idő: kb. 2 perc)",
    ]


def test_ac3_the_demo_samples_come_from_the_manifest_and_are_uploaded() -> None:
    api = FakeApi()
    app = open_app(api)
    directory = default_samples_dir()
    samples = load_samples(directory)

    assert app.sidebar.selectbox[0].options == [s.title for s in samples]
    app.sidebar.selectbox[0].select(samples[3].cv_id).run()
    named(app, "Minta hozzáadása").click().run()

    (sent,) = api.sent("POST", "/cvs")
    assert sent.text == read_sample_text(directory, samples[3])
    assert "cv-04" not in repr(api.requests) and ".md" not in repr(api.requests)
    # T-57: the list names the sample, so the user knows which letter it got
    listed = f"Jelölt A: {samples[3].title} (minta; becsült feldolgozási idő: kb. 2 perc)"
    assert listed in values(app.sidebar.text)


def test_ac3_a_sample_shows_its_note() -> None:
    app = open_app(FakeApi())
    first = load_samples(default_samples_dir())[0]

    assert any(
        first.note.split(";")[0].replace(".", "\\.") in c for c in values(app.sidebar.caption)
    )


@pytest.mark.parametrize(
    ("response", "text"),
    [
        (detail(413, "A kérés törzse legfeljebb 1 MB lehet."), "legfeljebb 1 MB"),
        (detail(415, "Csak text/plain vagy application/json tartalom fogadható."), "text\\/plain"),
        (detail(422, "A CV szövege nem UTF-8 kódolású."), "nem UTF"),
        (detail(422, "Egy munkamenetbe legfeljebb 6 CV tölthető fel."), "legfeljebb 6 CV"),
        (detail(422, [{"loc": ["text"], "type": "missing"}]), "nem fogadta el"),
        (detail(500, "Belső hiba történt."), "belső hibát"),
        (detail(503, "A szolgáltatás még nem kész."), "még nem kész"),
    ],
)
def test_ac3_every_upload_refusal_is_a_message_and_the_page_works_after(
    response: httpx.Response, text: str
) -> None:
    api = FakeApi()
    api.upload = lambda request: response
    app = open_app(api)

    app.sidebar.text_area[0].set_value("szöveg").run()
    named(app, "Beillesztett").click().run()

    assert not app.exception
    assert any(text in error for error in values(app.error))
    assert not app.chat_input[0].disabled
    assert not named(app, "Minta hozzáadása").disabled
    assert not [t for t in values(app.sidebar.text) if t.startswith("Jelölt")]


def test_ac3_an_expired_session_on_upload_opens_a_new_one_and_says_so() -> None:
    api = FakeApi()
    app = open_app(api)
    app.sidebar.text_area[0].set_value("egy").run()
    named(app, "Beillesztett").click().run()
    api.upload = lambda request: detail(404, "Ismeretlen vagy lejárt munkamenet.")

    app.sidebar.text_area[0].set_value("kettő").run()
    named(app, "Beillesztett").click().run()

    assert any(
        "újat nyitottam" in error and "újra fel kell tölteni" in error
        for error in values(app.error)
    )
    assert not [t for t in values(app.sidebar.text) if t.startswith("Jelölt")]


def test_the_new_session_button_erases_the_session_and_the_conversation() -> None:
    api = FakeApi()
    app = open_app(api)
    app.sidebar.text_area[0].set_value("egy").run()
    named(app, "Beillesztett").click().run()
    say(app, "szakács")

    named(app, "Új munkamenet").click().run()

    assert [(r.method, r.path) for r in api.requests][-1] == ("DELETE", f"/v1/sessions/{SESSION}")
    assert not app.chat_message
    assert not [t for t in values(app.sidebar.text) if t.startswith("Jelölt")]
    say(app, "újra")
    assert len(api.sent("POST", "/v1/sessions")) == 2


# --- the quick buttons: AC-3, AC-4, AC-14 -------------------------------------------------------


def test_ac4_the_functions_the_slice_does_not_have_are_disabled_and_say_why() -> None:
    app = open_app(FakeApi())

    skills, interview = named(app, "CV-k készségei"), named(app, "Interjú előkészítése")

    assert skills.disabled and interview.disabled
    captions = values(app.sidebar.caption)
    assert captions.count("Ez a gomb ebben a változatban még nem működik.") == 2
    assert not named(app, "Kit keresel?").disabled


def test_ac14_the_match_and_interview_buttons_wait_for_an_occupation() -> None:
    app = open_app(FakeApi(ready=ready_body(features=ALL_FEATURES)))

    assert named(app, "CV-k illesztése").disabled
    assert named(app, "Interjú előkészítése").disabled
    assert not named(app, "CV-k készségei").disabled
    needs = "Előbb válassz foglalkozást: írd le, milyen munkakört keresel."
    assert values(app.sidebar.caption).count(needs) == 2


def test_ac14_after_the_choice_the_button_names_the_occupation() -> None:
    _, app = with_occupation()

    match = named(app, "CV-k illesztése")

    assert not match.disabled
    assert match.label == "CV-k illesztése: szakács"
    assert "szakács" in match.help
    assert not named(app, "Interjú előkészítése").disabled


def test_ac14_the_match_button_sends_the_fixed_text_with_its_hint() -> None:
    api, app = with_occupation()
    api.messages.append([final_event("Illesztés.")])

    named(app, "CV-k illesztése").click().run()

    assert api.sent("POST", "/messages")[-1].json == {"message": MATCH, "intent_hint": "cv_match"}
    assert [m.name for m in app.chat_message][-2:] == ["user", "assistant"]


def test_ac14_the_other_buttons_send_their_fixed_text_and_hint() -> None:
    api, app = with_occupation()

    named(app, "CV-k készségei").click().run()
    named(app, "Interjú előkészítése").click().run()

    assert [r.json for r in api.sent("POST", "/messages")[1:]] == [
        {"message": SKILLS, "intent_hint": "cv_skills"},
        {"message": INTERVIEW, "intent_hint": "interview_prep"},
    ]


def test_ac14_typed_text_never_carries_a_hint() -> None:
    api, app = with_occupation()

    say(app, "inkább pincért keresek")

    assert api.sent("POST", "/messages")[-1].json == {"message": "inkább pincért keresek"}


def test_ac14_a_button_does_not_send_what_is_typed_in_the_job_box() -> None:
    api, app = with_occupation()
    named(app, "Kit keresel?").click().run()
    app.sidebar.text_area[1].set_value("pincért keresek").run()

    named(app, "CV-k illesztése").click().run()

    assert api.sent("POST", "/messages")[-1].json == {"message": MATCH, "intent_hint": "cv_match"}


def test_ac14_the_job_button_opens_a_box_and_sends_its_content_with_the_hint() -> None:
    api = FakeApi()
    app = open_app(api)
    assert len(app.sidebar.text_area) == 1

    named(app, "Kit keresel?").click().run()
    box = app.sidebar.text_area[1]
    assert box.label == "Az állás leírása"
    assert named(app, "Keresés indítása").disabled

    box.set_value("Bolti eladót keresünk, hétvégi műszakkal.").run()
    named(app, "Keresés indítása").click().run()

    assert api.sent("POST", "/messages")[0].json == {
        "message": "Bolti eladót keresünk, hétvégi műszakkal.",
        "intent_hint": "job_profile",
    }
    assert len(app.sidebar.text_area) == 1  # the box closed


def test_ac14_an_empty_job_box_sends_nothing() -> None:
    api = FakeApi()
    app = open_app(api)
    named(app, "Kit keresel?").click().run()

    app.sidebar.text_area[1].set_value("  \n ").run()

    assert named(app, "Keresés indítása").disabled
    assert api.sent("POST", "/messages") == []


def test_ac4_a_server_without_job_profile_disables_the_job_button_too() -> None:
    app = open_app(FakeApi(ready=ready_body(features=["cv_match"])))

    assert named(app, "Kit keresel?").disabled


def test_the_quick_buttons_are_disabled_while_the_service_is_not_ready() -> None:
    body = ready_body(ready=False, reasons=["Még ellenőrzöm: az index."])
    app = open_app(FakeApi(ready=body, ready_status=503))

    assert all(b.disabled for b in app.sidebar.button if b.label != "Új munkamenet")


def test_an_occupation_without_a_name_in_the_catalogue_still_enables_the_buttons() -> None:
    api, app = with_occupation()
    del api
    assert named(app, "CV-k illesztése").label.startswith("CV-k illesztése: ")
    assert "Ismeretlen" not in page_text(app)


def test_the_name_of_the_occupation_is_asked_once_per_uri() -> None:
    api, app = with_occupation()
    api.messages.append([final_event("Még egyszer.")])

    say(app, "mégegyszer")

    assert len(api.sent("GET", "/occupation")) == 1


def test_an_english_name_is_marked() -> None:
    api = FakeApi(ready=ready_body(features=ALL_FEATURES), occupation_uri=COOK_URI)
    api.occupation_label, api.occupation_lang = "cook", "en"
    app = open_app(api)

    say(app, "szakács")

    selected = [m for m in app.main.markdown if "Kiválasztott foglalkozás" in m.value]
    assert selected[0].value == "**Kiválasztott foglalkozás:** cook (angol megnevezés)"


def test_a_path_that_is_a_directory_does_not_hide_the_sidebar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SAMPLE_CVS_DIR", str(tmp_path))
    app = open_app(FakeApi())

    assert not app.exception
    assert "A bemutató önéletrajzok most nem érhetők el." in values(app.sidebar.caption)
    assert not app.sidebar.selectbox


def test_the_job_description_sent_is_the_one_in_the_box_when_the_button_is_pressed() -> None:
    """The box and the button can change in one round trip; the text sent is the latest one."""
    api = FakeApi()
    app = open_app(api)
    named(app, "Kit keresel?").click().run()
    app.sidebar.text_area[1].set_value("régi szöveg").run()

    app.sidebar.text_area[1].set_value("új szöveg")
    app.button(key="job-send").click().run()

    assert [r.json["message"] for r in api.sent("POST", "/messages")] == ["új szöveg"]
