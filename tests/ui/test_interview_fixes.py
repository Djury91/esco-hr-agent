"""T-58: the CV skills, the interview and the approval after the user's trial (STATUS Q195).

The Hungarian texts are written out here, letter by letter, and not taken from `ui/texts.py`: a test
that imports the constant it checks proves nothing.
"""

from typing import Any

from streamlit.testing.v1 import AppTest

from esco_hr_agent.ui.safe_text import plain
from ui.test_approval import asking, button, letter_box
from ui.test_cv_match_fixes import bold, boxes, expander, say, values
from ui.test_cv_skills_view import CV_LINES, run_skills, skills_candidate, suggestion
from ui.test_interview_tab import api_with, named, open_page, refresh_button, sheet_page
from ui.ui_rig import (
    LETTER,
    LETTER_TIME,
    FakeApi,
    detail,
    final_event,
    final_with_interview,
    hit,
    interview_view,
    open_app,
    outbox_entry,
    rag_event,
    skill_uri,
    slot_view,
)


def box_with(app: AppTest, text: str) -> Any:
    """The one framed box whose texts, captions or emphasised lines include `text`."""
    found = [
        box for box in boxes(app.main) if text in values(box.text) + values(box.caption) + bold(box)
    ]
    assert len(found) == 1, f"{len(found)} boxes hold {text!r}"
    return found[0]


# --- AC-1: the skill searches name their candidate ------------------------------------------------


def test_t58_the_skill_search_table_names_the_candidate_first() -> None:
    api = FakeApi()
    api.messages.append(
        [
            rag_event(query="bolti eladó"),
            rag_event(
                query="kasszáztam",
                kind="skill",
                verdict="ambiguous",
                attempts=[[hit(skill_uri(1), "pénztárgép kezelése", 0.871)]],
                alias="A jelölt",
            ),
            rag_event(query="hegesztés", kind="skill", verdict="insufficient", attempts=[[]]),
            final_event(),
        ]
    )

    app = say(open_app(api), "bolti eladó")

    (table,) = expander(app, "Készségkeresések").dataframe
    rows = table.value.to_dict("records")
    assert list(rows[0]) == [
        "Jelölt",
        "Kifejezés",
        "Első találat",
        "Hasonlóság",
        "Ítélet",
        "Találatok",
    ]
    assert [(row["Jelölt"], row["Kifejezés"]) for row in rows] == [
        ("A jelölt", "kasszáztam"),
        ("", "hegesztés"),  # an event without an alias leaves the cell empty
    ]


def test_t58_the_skill_searches_say_what_they_are_for_in_both_requests() -> None:
    api = FakeApi()
    api.messages.append(
        [rag_event(query="kasszáztam", kind="skill", alias="A jelölt"), final_event()]
    )

    app = say(open_app(api), "milyen készségek vannak a CV-kben?")

    assert values(expander(app, "Készségkeresések").caption) == [
        "Minden feltöltött CV minden kifejezéséhez egy keresés: a „Jelölt” oszlop mondja meg, "
        "melyik CV-ből jön, a többi oszlop a legjobb ESCO-készség találata. Ezekből áll össze a "
        "jelöltek készséglistája: illesztésnél a „Készségek megerősítése” tábla, munkakör "
        "nélkül „A CV-k készségei”."
    ]


# --- AC-3: the CV skills, one box per skill -------------------------------------------------------


def test_t58_every_suggested_skill_is_a_box_with_its_name_the_mark_and_its_lines() -> None:
    first = skills_candidate(
        "cv-1",
        "Jelölt A",
        [suggestion(1, "ételek készítése", [2, 3]), suggestion(2, "kiszolgálás", [3])],
    )
    _, app = run_skills(first, masked={"cv-1": CV_LINES})

    cooking = box_with(app, "ételek készítése")
    assert bold(cooking) == ["ételek készítése"]
    assert values(cooking.caption) == ["javaslat"]
    assert values(cooking.text) == [
        "2. sor: Éttermi szakács voltam.",
        "3. sor: Főztem és tálaltam.",
    ]
    serving = box_with(app, "kiszolgálás")
    assert values(serving.text) == ["3. sor: Főztem és tálaltam."]


def test_t58_the_mentions_without_an_esco_skill_are_one_box_apart() -> None:
    first = skills_candidate(
        "cv-1",
        "Jelölt A",
        [suggestion(1, "ételek készítése", [2])],
        [{"text": "Angolul beszélek.", "line": 4}, {"text": "Főztem és tálaltam.", "line": 3}],
    )
    _, app = run_skills(first, masked={"cv-1": CV_LINES})

    apart = box_with(app, "Nem találtam hozzá ESCO-készséget:")
    assert values(apart.text) == ["4. sor: Angolul beszélek.", "3. sor: Főztem és tálaltam."]
    assert not bold(apart)


def test_t58_the_list_says_what_it_is() -> None:
    first = skills_candidate("cv-1", "Jelölt A", [suggestion(1, "ételek készítése", [2])])
    _, app = run_skills(first, masked={"cv-1": CV_LINES})

    assert (
        "Jelöltenként a CV-ből kiolvasott készségek: a javasolt ESCO-készség, alatta a bizonyító "
        "CV-sor. Ezek javaslatok, nem megerősített készségek. Lefedettséget és összehasonlítást "
        "ehhez a listához nem számolok."
    ) in values(app.caption)


# --- AC-4: the approval, its parts apart ----------------------------------------------------------


def test_t58_the_recipient_and_the_subject_stand_in_one_box() -> None:
    _, app = asking()

    header = box_with(app, "Címzett")
    assert values(header.caption) == ["Címzett", "Tárgy"]
    assert values(header.text) == ["[EMAIL_1]", "Meghívó interjúra: szakács"]


def test_t58_the_verified_time_stands_in_its_own_box() -> None:
    _, app = asking()

    verified = box_with(app, "Ellenőrzött időpont:")
    assert "Címzett" not in values(verified.caption)
    assert any("nem ellenőrzöm" in c for c in values(verified.caption))


def test_t58_the_intro_names_the_field_of_the_letter() -> None:
    _, app = asking()

    assert (
        "A levél csak a te jóváhagyásod után megy el. Nézd át, és ha kell, javítsd a lenti "
        "„A levél szövege (szerkeszthető)” mezőben."
    ) in values(app.caption)


# --- AC-5: the sheet and the outbox ---------------------------------------------------------------


def test_t58_the_offered_times_stand_in_one_box() -> None:
    _, app = sheet_page(interview_view(slots=[slot_view(22, 10), slot_view(22, 14)]))

    times = box_with(app, "Javasolt időpontok")
    assert len(times.text) == 2


def test_t58_every_question_of_the_sheet_stands_in_its_own_box() -> None:
    _, app = sheet_page(interview_view())

    first = box_with(app, "Mesélj a(z) 1. készségről?")
    assert values(first.text) == ["készség 1 · nyelvi modell írta", "Mesélj a(z) 1. készségről?"]
    second = box_with(app, "Mesélj a(z) 2. készségről?")
    assert values(second.text)[0] == "készség 2 · sablonból"


def test_t58_after_sending_the_sheet_points_to_the_outbox_tab() -> None:
    _, app = sheet_page(interview_view(sent_at="2026-12-15T10:00:00+01:00"))

    assert (
        "A levelet a „Kimenő levelek (mock)” fülön látod, a fülsorban az „Interjú” mellett."
    ) in values(app.caption)


def test_t58_an_unsent_sheet_does_not_point_to_the_outbox() -> None:
    _, app = sheet_page(interview_view())

    assert not [c for c in values(app.caption) if "fülön látod" in c]


def test_t58_the_outbox_says_what_its_list_shows_and_what_not() -> None:
    api = api_with(outbox=[outbox_entry(1)])
    app = open_page(api)
    refresh_button(app).click().run()

    assert (
        "Ez egy mock postaláda: a levelek nem mennek ki valódi címre. A lista a levél tárgyát, "
        "időpontját, a címzett helyettesítőjét és a küldés idejét mutatja; a levél szövegét és "
        "a címet nem."
    ) in values(app.caption)


def test_t58_a_sent_letter_is_listed_after_the_send_without_a_click() -> None:
    api = api_with(outbox=[outbox_entry(1)])
    sent = interview_view(sent_at="2026-12-15T10:00:00+01:00")
    api.messages.append([final_with_interview(sent, "Elküldtem.")])
    app = open_page(api)

    named(app, "Interjú előkészítése").click().run()

    assert any("Meghívó interjúra: szakács" in t for t in values(app.text))


# --- AC-8: the outcome of a decision stands beside the letter -------------------------------------

TIME_REFUSED = "Az időpont sorát nem lehet átírni. Másik időponthoz kérj új időpontot."
NOT_SENT = "A meghívót nem küldtem el."


def interview_tab(app: AppTest) -> Any:
    """The "Interjú" tab: the letter and its buttons are there, the conversation is not."""
    (tab,) = [tab for tab in app.tabs if tab.label == "Interjú"]
    return tab


def test_t58_a_refused_time_line_is_said_in_the_tab_of_the_letter() -> None:
    api, app = asking()
    api.resumes.append(
        detail(422, [{"loc": ["approval", "edited_body"], "type": "time_line_changed"}])
    )
    edited = LETTER.replace(LETTER_TIME, "Időpont: kedd 12:00")

    letter_box(app).set_value(edited).run()
    button(app, "Jóváhagyom és elküldöm").click().run()

    assert plain(TIME_REFUSED) in values(interview_tab(app).error)
    assert letter_box(app).value == edited  # the letter stays open with the edit


def test_t58_a_rejection_is_answered_in_the_tab_of_the_letter() -> None:
    api, app = asking()
    api.resumes.append([final_with_interview(interview_view(), NOT_SENT)])

    button(app, "Elutasítom").click().run()

    assert plain(NOT_SENT) in values(interview_tab(app).info)
    assert not values(interview_tab(app).error)


def test_t58_a_sent_letter_is_answered_in_the_tab_of_the_letter() -> None:
    api, app = asking()
    sent = interview_view(sent_at="2026-12-15T10:00:00+01:00")
    api.resumes.append([final_with_interview(sent, "Elküldtem a meghívót.")])

    button(app, "Jóváhagyom és elküldöm").click().run()

    assert plain("Elküldtem a meghívót.") in values(interview_tab(app).info)


def test_t58_the_answer_of_a_decision_leaves_with_the_next_request() -> None:
    api, app = asking()
    api.resumes.append([final_with_interview(interview_view(), NOT_SENT)])
    api.messages.append([final_event("Másik válasz.")])
    button(app, "Elutasítom").click().run()

    app.chat_input[0].set_value("bolti eladó").run()

    assert plain(NOT_SENT) not in values(interview_tab(app).info)


def test_t58_the_error_of_another_request_stays_out_of_the_tab_of_the_letter() -> None:
    api = api_with()
    api.messages.append(detail(503, "A szolgáltatás átmenetileg nem elérhető."))
    app = open_page(api)

    app.chat_input[0].set_value("bolti eladó").run()

    assert plain("A szolgáltatás átmenetileg nem elérhető.") in values(app.error)
    assert not values(interview_tab(app).error)


# --- AC-10: the outbox is read when the page opens ------------------------------------------------


def outbox_tab(app: AppTest) -> Any:
    (tab,) = [tab for tab in app.tabs if tab.label == "Kimenő levelek (mock)"]
    return tab


def test_t58_the_outbox_lists_the_letters_when_the_page_opens() -> None:
    api = api_with(outbox=[outbox_entry(1)])

    app = open_page(api)

    assert any("Meghívó interjúra: szakács" in t for t in values(outbox_tab(app).text))
    assert "A lista még nincs betöltve." not in values(outbox_tab(app).text)
    assert len(api.sent("GET", "/v1/outbox")) == 1


def test_t58_a_failed_first_read_is_said_once_and_the_button_tries_again() -> None:
    api = api_with(outbox=detail(503, "A kimenő levelek listája most nem olvasható."))
    app = open_page(api)
    app.run()

    assert plain("A kimenő levelek listája most nem olvasható.") in values(outbox_tab(app).error)
    assert len(api.sent("GET", "/v1/outbox")) == 1  # not again on every redraw
    api.outbox = [outbox_entry(1)]
    refresh_button(app).click().run()

    assert any("Meghívó interjúra: szakács" in t for t in values(outbox_tab(app).text))
