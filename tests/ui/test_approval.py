"""T-36 AC-1, AC-2, AC-3, AC-11 and the Q133 rule: the approval sheet of the invitation letter.

The page shows the draft the server offered (`interrupt`, `type="approval"`), the confirmed day, the
offered times and the one time the code has checked, apart from the letter. A click resumes the run
with the hash of the draft that is on the page; the page never computes a hash or an address.
"""

from typing import Any

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from esco_hr_agent.api.schemas import MAX_EDITED_BODY
from esco_hr_agent.ui import chat
from esco_hr_agent.ui.safe_text import plain
from esco_hr_agent.ui.state import STATE_KEY, Pending, UiData
from ui.ui_rig import (
    ALL_FEATURES,
    DAY_CONFIRMATION,
    DRAFT_HASH,
    LETTER,
    LETTER_TIME,
    PLAIN_TYPES,
    THREAD,
    FakeApi,
    approval_event,
    approval_payload,
    detail,
    final_event,
    live_tree,
    markdown_surfaces,
    node_start,
    open_app,
    page_text,
    ready_body,
    slot_view,
)

APPROVE = "Jóváhagyom és elküldöm"
REJECT = "Elutasítom"
LETTER_LABEL = "A levél szövege (szerkeszthető)"
TIME_CHANGED = "Az időpont sorát nem lehet átírni. Másik időponthoz kérj új időpontot."


def values(elements: Any) -> list[str]:
    return [element.value for element in elements]


def asking(**changes: Any) -> tuple[FakeApi, AppTest]:
    """A page that has sent a message and got the approval sheet back."""
    api = FakeApi(ready=ready_body(features=ALL_FEATURES))
    api.messages.append([node_start("approve_and_send"), approval_event(**changes)])
    app = open_app(api)
    app.chat_input[0].set_value("interjút kérek").run()
    assert not app.exception
    return api, app


def button(app: AppTest, label: str) -> Any:
    (found,) = [b for b in app.button if b.label == label]
    return found


def letter_box(app: AppTest) -> Any:
    (found,) = [box for box in app.text_area if box.label == LETTER_LABEL]
    return found


def approval_of(api: FakeApi) -> dict[str, Any]:
    (sent,) = api.sent("POST", "/resume")
    assert sent.path == f"/v1/runs/{THREAD}/resume"
    approval: dict[str, Any] = sent.json["approval"]
    assert set(sent.json) == {"approval"}
    return approval


# --- AC-1: what the sheet shows ------------------------------------------------------------------


def test_ac1_the_sheet_shows_the_letter_the_day_the_times_and_the_two_buttons() -> None:
    _, app = asking()

    assert letter_box(app).value == LETTER
    assert "Meghívó interjúra: szakács" in values(app.text)
    assert DAY_CONFIRMATION in values(app.text)
    assert not button(app, APPROVE).disabled
    assert not button(app, REJECT).disabled
    shown = " ".join(values(app.text))
    assert "2026. december 22., kedd 10:00–11:00 (Kiss Anna)" in shown


def test_ac1_at_most_three_offered_times_are_listed() -> None:
    slots = [slot_view(22, 10), slot_view(22, 14), slot_view(23, 9), slot_view(24, 9)]
    _, app = asking(slots=slots)

    listed = [
        t
        for t in values(app.text)
        if "2026. december" in t and "Időpont" not in t and "Így" not in t and t != SLOT_TEXT
    ]  # the verified time of the letter (SLOT_TEXT) is not an offered one
    assert len(listed) == 3
    assert not any("december 24" in t for t in listed)


def test_ac1_the_questions_of_the_sheet_are_listed_with_their_source() -> None:
    _, app = asking()

    shown = values(app.text)
    assert "Mesélj a(z) 1. készségről?" in shown
    assert "Mesélj a(z) 2. készségről?" in shown
    assert any("nyelvi modell" in line for line in shown)
    assert any("sablon" in line for line in shown)


# --- the verified time, apart from the letter (STATUS Q133) --------------------------------------


def test_q133_the_verified_time_is_shown_next_to_the_letter_and_apart_from_it() -> None:
    _, app = asking()

    assert LETTER_TIME in values(app.text)  # its own element, not only inside the text area
    assert any("Ellenőrzött időpont" in line for line in values(app.subheader) + values(app.text))
    assert any("nem ellenőrzöm" in c for c in values(app.caption))


def test_q133_an_edit_does_not_change_the_verified_time() -> None:
    _, app = asking()
    edited = LETTER + "\n\nTalálkozunk szerdán 12-kor."

    letter_box(app).set_value(edited).run()

    assert LETTER_TIME in values(app.text)
    assert "szerdán" not in " ".join(values(app.text))
    assert letter_box(app).value == edited


def test_q133_without_a_verified_time_the_approve_button_is_disabled() -> None:
    draft = {key: value for key, value in approval_payload()["draft"].items() if key != "slot"} | {
        "body": "Tisztelt Jelentkező!\n\nIdőpontot később írunk."
    }
    _, app = asking(draft=draft)

    assert button(app, APPROVE).disabled
    assert not button(app, REJECT).disabled
    assert any("ellenőrzött időpont" in w for w in values(app.warning))


SLOT_TEXT = "2026. december 22., kedd 10:00–11:00"


def test_q136_the_slot_of_the_payload_is_the_verified_time_and_the_line_is_shown_too() -> None:
    draft = approval_payload()["draft"] | {"slot": slot_view(23, 9)}
    _, app = asking(draft=draft)

    shown = values(app.text)
    assert "2026. december 23., szerda 09:00–10:00" in shown  # the slot, not a line of the text
    assert LETTER_TIME in shown  # the line the server keeps as it is
    assert not button(app, APPROVE).disabled


def test_q136_without_a_slot_the_time_line_is_the_verified_time() -> None:
    draft = {key: value for key, value in approval_payload()["draft"].items() if key != "slot"}
    _, app = asking(draft=draft)

    assert LETTER_TIME in values(app.text)
    assert SLOT_TEXT not in values(app.text)
    assert not button(app, APPROVE).disabled


def test_q136_with_a_slot_and_no_time_line_the_letter_can_still_go() -> None:
    draft = approval_payload()["draft"] | {"body": "Tisztelt Jelentkező!\n\nVárjuk."}
    _, app = asking(draft=draft)

    assert SLOT_TEXT in values(app.text)
    assert not button(app, APPROVE).disabled


def test_q136_a_broken_slot_is_no_verified_time() -> None:
    draft = approval_payload()["draft"] | {
        "slot": {"start": "kedd", "end": None},
        "body": "Tisztelt Jelentkező!\n\nVárjuk.",
    }
    _, app = asking(draft=draft)

    assert button(app, APPROVE).disabled


def test_q136_the_letter_box_stops_where_the_api_stops() -> None:
    _, app = asking()

    assert letter_box(app).proto.max_chars == MAX_EDITED_BODY == 5000


def test_q136_a_longer_draft_is_never_cut_by_the_box() -> None:
    body = LETTER + "\n" + "x" * MAX_EDITED_BODY
    _, app = asking(draft=approval_payload()["draft"] | {"body": body})

    assert letter_box(app).proto.max_chars == len(body)
    button(app, APPROVE).click().run()
    assert app.session_state  # the page is still there


def test_q136_a_broken_stream_after_approve_reads_the_outbox_again() -> None:
    api, app = asking()
    api.resumes.append([node_start("approve_and_send")])  # no final: the line broke
    read_at_open = len(api.sent("GET", "/v1/outbox"))  # the page reads it at open (T-58)

    button(app, APPROVE).click().run()

    assert not app.exception
    assert len(api.sent("GET", "/v1/outbox")) == read_at_open + 1


def test_q136_a_reject_that_breaks_does_not_read_the_outbox() -> None:
    api, app = asking()
    api.resumes.append([node_start("approve_and_send")])
    read_at_open = len(api.sent("GET", "/v1/outbox"))  # the page reads it at open (T-58)

    button(app, REJECT).click().run()

    assert len(api.sent("GET", "/v1/outbox")) == read_at_open


# --- AC-2: what a click sends --------------------------------------------------------------------


def test_ac2_approve_sends_the_hash_of_the_shown_draft_and_no_edited_body() -> None:
    api, app = asking()
    api.resumes.append([final_event("Elküldtem.")])

    button(app, APPROVE).click().run()

    assert approval_of(api) == {
        "decision": "approve",
        "draft_hash": DRAFT_HASH,
        "edited_body": None,
    }
    assert not [b for b in app.button if b.label == APPROVE]
    assert values(app.chat_message[-1].markdown) == ["Elküldtem\\."]


def test_ac2_the_hash_comes_from_the_payload_whatever_it_is() -> None:
    other = "ff" * 32
    draft = approval_payload()["draft"] | {"draft_hash": other}
    api, app = asking(draft=draft)
    api.resumes.append([final_event("Elküldtem.")])

    button(app, APPROVE).click().run()

    assert approval_of(api)["draft_hash"] == other


def test_ac2_an_edited_letter_goes_as_edited_body_with_the_same_hash() -> None:
    api, app = asking()
    api.resumes.append([final_event("Elküldtem.")])
    edited = LETTER.replace("Üdvözlettel: a HR-csapat", "Üdvözlettel: Nagy Béla, HR")

    letter_box(app).set_value(edited).run()
    button(app, APPROVE).click().run()

    assert approval_of(api) == {
        "decision": "approve",
        "draft_hash": DRAFT_HASH,
        "edited_body": edited,
    }


def test_ac2_a_text_changed_back_to_the_original_is_not_an_edit() -> None:
    api, app = asking()
    api.resumes.append([final_event("Elküldtem.")])

    letter_box(app).set_value(LETTER + "x").run()
    letter_box(app).set_value(LETTER).run()
    button(app, APPROVE).click().run()

    assert approval_of(api)["edited_body"] is None


def test_ac2_reject_sends_reject_with_the_hash_and_never_a_text() -> None:
    api, app = asking()
    api.resumes.append([final_event("Nem küldtem el.")])

    letter_box(app).set_value(LETTER + " módosítva").run()
    button(app, REJECT).click().run()

    assert approval_of(api) == {"decision": "reject", "draft_hash": DRAFT_HASH, "edited_body": None}


def test_ac2_the_click_is_a_line_of_the_conversation() -> None:
    api, app = asking()
    api.resumes.append([final_event("Elküldtem.")])

    button(app, APPROVE).click().run()

    assert values(app.chat_message[-2].markdown) == ["Jóváhagyom és elküldöm a meghívót\\."]


# --- AC-3: refused values, a sheet that is not loaded, a double click ----------------------------


@pytest.mark.parametrize(
    ("kind", "loc", "message"),
    [
        ("time_line_changed", "edited_body", TIME_CHANGED),
        (
            "hash_mismatch",
            "draft_hash",
            "Ez a piszkozat már nem érvényes. Kérj új levelet az „Interjú előkészítése” gombbal.",
        ),
        ("empty", "edited_body", "A levél szövege nem lehet üres."),
        (
            "not_encodable",
            "edited_body",
            "A levél olyan karaktert tartalmaz, amelyet nem tudok elküldeni.",
        ),
    ],
)
def test_ac3_a_refused_approval_says_why_and_the_sheet_stays_open(
    kind: str, loc: str, message: str
) -> None:
    api, app = asking()
    api.resumes.append(detail(422, [{"loc": ["approval", loc], "type": kind}]))
    edited = LETTER.replace(LETTER_TIME, "Időpont: kedd 12:00")

    letter_box(app).set_value(edited).run()
    button(app, APPROVE).click().run()

    assert not app.exception
    assert plain(message) in values(app.error)
    assert letter_box(app).value == edited  # the edit is not lost
    assert not button(app, APPROVE).disabled
    assert LETTER_TIME in values(app.text)
    assert len(api.sent("POST", "/resume")) == 1


def test_ac3_a_refused_approval_can_be_sent_again_after_a_fix() -> None:
    api, app = asking()
    api.resumes.append(
        detail(422, [{"loc": ["approval", "edited_body"], "type": "time_line_changed"}])
    )
    api.resumes.append([final_event("Elküldtem.")])

    letter_box(app).set_value(LETTER.replace(LETTER_TIME, "Időpont: máskor")).run()
    button(app, APPROVE).click().run()
    letter_box(app).set_value(LETTER).run()
    button(app, APPROVE).click().run()

    assert [r.json["approval"]["edited_body"] for r in api.sent("POST", "/resume")][-1] is None
    assert not app.error
    assert not [b for b in app.button if b.label == APPROVE]


def test_ac3_a_run_that_waits_for_nothing_closes_the_sheet() -> None:
    api, app = asking()
    api.resumes.append(detail(409, "A futás nem vár válaszra."))

    button(app, APPROVE).click().run()

    assert plain("A futás nem vár válaszra.") in values(app.error)
    assert not [b for b in app.button if b.label == APPROVE]


@pytest.mark.parametrize("draft", [{}, {"body": LETTER}, {"body": LETTER, "draft_hash": ""}])
def test_ac3_without_a_loaded_draft_no_button_can_send(draft: Any) -> None:
    api, app = asking(draft=draft)

    assert not [b for b in app.button if b.label == APPROVE and not b.disabled]
    assert not [b for b in app.button if b.label == REJECT and not b.disabled]
    assert any("még nem töltődött be" in w for w in values(app.warning))
    assert not api.sent("POST", "/resume")


def test_ac3_an_approval_without_a_draft_object_is_a_broken_event_and_opens_no_sheet() -> None:
    api, app = asking(draft=None)

    assert not [b for b in app.button if b.label in (APPROVE, REJECT)]
    assert any("Váratlan hiba" in e for e in values(app.error))
    assert app.session_state[STATE_KEY].approval is None
    assert not api.sent("POST", "/resume")


def test_ac3_the_request_function_sends_nothing_without_a_draft_or_for_another_hash() -> None:
    nothing = UiData(thread_id=THREAD, approval=None)
    chat.request_approval(nothing, "approve", DRAFT_HASH, None)
    assert nothing.pending is None and not nothing.busy

    blank = UiData(thread_id=THREAD, approval=approval_payload(draft={}))
    chat.request_approval(blank, "approve", "", None)
    assert blank.pending is None

    stale = UiData(thread_id=THREAD, approval=approval_payload())
    chat.request_approval(stale, "approve", "ab" * 32, None)
    assert stale.pending is None and not stale.busy


def test_ac3_two_clicks_queue_one_continuation() -> None:
    data = UiData(thread_id=THREAD, approval=approval_payload())

    chat.request_approval(data, "approve", DRAFT_HASH, None)
    first = data.pending
    chat.request_approval(data, "approve", DRAFT_HASH, None)
    chat.request_approval(data, "reject", DRAFT_HASH, None)

    assert first is not None and data.pending is first and data.busy
    assert first == Pending(
        "resume",
        {"approval": {"decision": "approve", "draft_hash": DRAFT_HASH, "edited_body": None}},
    )
    assert len(data.messages) == 1


def test_ac3_while_the_continuation_runs_both_buttons_and_the_letter_are_disabled() -> None:
    api, app = asking()
    api.resumes.append([final_event("Elküldtem.")])
    seen: list[tuple[bool, bool, bool]] = []

    def watch(chunk: int) -> None:
        tree = live_tree()
        approve = [b for b in tree.button if b.label == APPROVE]
        reject = [b for b in tree.button if b.label == REJECT]
        box = [t for t in tree.text_area if t.label == LETTER_LABEL]
        seen.append((approve[0].disabled, reject[0].disabled, box[0].disabled))

    api.between = watch
    button(app, APPROVE).click().run()

    assert seen
    assert all(state == (True, True, True) for state in seen)
    assert len(api.sent("POST", "/resume")) == 1


# --- AC-11 and a missing address -----------------------------------------------------------------


def test_ac11_the_sheet_shows_the_placeholder_and_never_an_address() -> None:
    api, app = asking()
    api.resumes.append([final_event("Elküldtem.")])
    shown = page_text(app)

    assert "[EMAIL_1]" in values(app.text)
    assert "@" not in shown.replace("[EMAIL_1]", "")
    button(app, APPROVE).click().run()
    assert b"@" not in api.sent("POST", "/resume")[0].body


def test_ac11_without_an_address_the_sheet_says_so_and_the_approve_button_is_disabled() -> None:
    _, app = asking(has_recipient=False)

    assert button(app, APPROVE).disabled
    assert not button(app, REJECT).disabled
    assert letter_box(app).value == LETTER  # the text can still be copied
    assert any("nincs e-mail-cím" in w for w in values(app.warning))


# --- foreign text ---------------------------------------------------------------------------------

ATTACK = "![x](http://evil.test/p.png) [x](javascript:alert(1)) $x$ :red[boo] www.evil.test"


def test_the_texts_of_the_sheet_are_plain_text() -> None:
    draft = approval_payload()["draft"] | {"subject": ATTACK, "recipient_placeholder": ATTACK}
    question = {
        "skill_uri": "u",
        "skill_label": ATTACK,
        "question": ATTACK,
        "source": "llm",
    }
    _, app = asking(
        draft=draft,
        alias=ATTACK,
        questions=[question],
        day_confirmation=ATTACK,
        slots=[{**slot_view(), "participants": [ATTACK]}],
    )

    assert not app.exception
    for surface in markdown_surfaces(app, PLAIN_TYPES | {"text_area"}):
        for token in ("![", "](javascript", "](http://evil", "$x$", ":red[", "www.evil"):
            assert token not in surface
    assert ATTACK in values(app.text)


# --- the page after the run goes on --------------------------------------------------------------


def test_the_sheet_leaves_when_a_new_message_starts_a_new_run() -> None:
    api, app = asking()
    api.messages.append([final_event("Másik.")])

    app.chat_input[0].set_value("más kérdés").run()

    assert not [b for b in app.button if b.label == APPROVE]


def test_a_broken_connection_on_approve_keeps_the_sheet() -> None:
    api, app = asking()
    api.resumes.append(httpx.Response(500, json={"detail": "x"}))

    button(app, APPROVE).click().run()

    assert not app.exception
    assert app.error
    assert not button(app, APPROVE).disabled
