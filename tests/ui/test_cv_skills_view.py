"""T-36 AC-7: the result of `cv_skills`: a list per candidate, every skill a suggestion.

The list has the skills the CV mentions, the CV lines that evidence them and the ESCO skill that is
proposed. It has no decision widget, no coverage and no comparison: nothing is confirmed.
"""

from typing import Any

from streamlit.testing.v1 import AppTest

from esco_hr_agent.ui import texts
from esco_hr_agent.ui.safe_text import plain
from esco_hr_agent.ui.state import STATE_KEY, CvEntry, UiData
from ui.ui_rig import (
    ALL_FEATURES,
    SESSION,
    FakeApi,
    final_event,
    markdown_surfaces,
    masked_body,
    open_app,
    plan_view,
    ready_body,
    skill_uri,
)

SKILLS_MESSAGE = "Mutasd meg, milyen készségek szerepelnek a feltöltött önéletrajzokban."


def values(elements: Any) -> list[str]:
    return [element.value for element in elements]


def names(app: AppTest) -> list[str]:
    """The emphasised skill names of the list (T-58), as `plain` wrote them."""
    return [m.value[2:-2] for m in app.markdown if m.value.startswith("**")]


def suggestion(number: int, label: str, lines: list[int], *, exact: bool = True) -> dict[str, Any]:
    return {"uri": skill_uri(number), "label": label, "lang": "hu", "lines": lines, "exact": exact}


def skills_candidate(
    cv_id: str,
    alias: str,
    suggested: list[dict[str, Any]],
    unmatched: list[dict[str, Any]] | None = None,
    *,
    status: str = "ok",
) -> dict[str, Any]:
    return {
        "cv_id": cv_id,
        "alias": alias,
        "status": status,
        "unread_lines": [],
        "drops": {},
        "rows": [],
        "gap": None,
        "suggested": suggested,
        "unmatched": unmatched or [],
    }


def candidate_events(*candidates: dict[str, Any]) -> list[Any]:
    thread = f"{SESSION}:1"
    return [("candidate", {"thread_id": thread, "candidate": c}) for c in candidates]


def run_skills(
    *candidates: dict[str, Any],
    masked: dict[str, list[str]] | None = None,
    plan: str | None = "cv_skills",
) -> tuple[FakeApi, AppTest]:
    """The page after the "CV-k készségei" button, with the candidates the run streamed. With
    `plan=None` the plan of the run cannot be read."""
    api = FakeApi(ready=ready_body(features=ALL_FEATURES))
    if plan is not None:
        api.plans.append(plan_view(plan))
    api.messages.append([*candidate_events(*candidates), final_event("Itt vannak a készségek.")])
    for cv_id, lines in (masked or {}).items():
        api.masked[cv_id] = masked_body(cv_id, lines)
    app = open_app(api, run=False)
    app.session_state[STATE_KEY] = UiData(
        session_id=SESSION,
        cvs=[CvEntry(c["cv_id"], c["alias"], 0) for c in candidates],
    )
    app.run()
    (button,) = [b for b in app.sidebar.button if b.label == "CV-k készségei"]
    button.click().run()
    assert not app.exception
    return api, app


CV_LINES = ["Kiss Éva", "Éttermi szakács voltam.", "Főztem és tálaltam.", "Angolul beszélek."]


def test_ac7_the_list_has_each_suggested_skill_with_its_evidence_line_and_javaslat() -> None:
    first = skills_candidate(
        "cv-1",
        "Jelölt A",
        [suggestion(1, "ételek készítése", [2]), suggestion(2, "kiszolgálás", [3], exact=False)],
    )
    _, app = run_skills(first, masked={"cv-1": CV_LINES})

    shown = values(app.text)
    # T-58: the name is emphasised in its own box, the mark is a caption under it
    assert names(app) == ["ételek készítése", "kiszolgálás"]
    assert values(app.caption).count("javaslat") == 2
    assert "2. sor: Éttermi szakács voltam." in shown
    assert "3. sor: Főztem és tálaltam." in shown
    assert any("Jelölt A" in h for h in values(app.subheader))


def test_ac7_a_mention_without_an_esco_skill_is_listed_apart() -> None:
    first = skills_candidate(
        "cv-1",
        "Jelölt A",
        [suggestion(1, "ételek készítése", [2])],
        [{"text": "Angolul beszélek.", "line": 4}],
    )
    _, app = run_skills(first, masked={"cv-1": CV_LINES})

    assert "Nem találtam hozzá ESCO-készséget:" in values(app.caption)
    assert "4. sor: Angolul beszélek." in values(app.text)


def test_ac7_there_is_one_list_per_candidate() -> None:
    first = skills_candidate("cv-1", "Jelölt A", [suggestion(1, "ételek készítése", [2])])
    second = skills_candidate("cv-2", "Jelölt B", [suggestion(2, "kiszolgálás", [3])])
    _, app = run_skills(first, second, masked={"cv-1": CV_LINES, "cv-2": CV_LINES})

    headers = values(app.subheader)
    assert [h for h in headers if "Jelölt" in h] == ["Jelölt A", "Jelölt B"]
    assert "kiszolgálás" in names(app)


def test_ac7_nothing_is_confirmed_nothing_is_counted() -> None:
    first = skills_candidate("cv-1", "Jelölt A", [suggestion(1, "ételek készítése", [2])])
    api, app = run_skills(first, masked={"cv-1": CV_LINES})

    assert not app.radio
    assert not [b for b in app.button if b.label in ("Döntések mentése", "Igen, bizonyítja")]
    assert not [b for b in app.button if b.label.startswith("Minden jelölt")]
    shown = " ".join(values(app.text) + values(app.caption) + values(app.markdown))
    assert "Megerősített bizonyíték" not in shown
    assert "%" not in shown
    assert not [t for t in app.tabs if t.label == "Jelölt A"]
    assert app.session_state[STATE_KEY].table is None
    assert not api.sent("PUT", "/confirmations")
    assert any("javaslat" in c and "nem megerősített" in c for c in values(app.caption))


def test_ac7_without_the_cv_text_the_line_numbers_still_show() -> None:
    first = skills_candidate("cv-1", "Jelölt A", [suggestion(1, "ételek készítése", [2, 3])])
    _, app = run_skills(first)  # the masked CV is not served: 404

    shown = values(app.text)
    assert "2. sor" in shown and "3. sor" in shown
    assert not app.exception


def test_ac7_the_masked_cv_is_asked_once_per_candidate() -> None:
    first = skills_candidate("cv-1", "Jelölt A", [suggestion(1, "ételek készítése", [2])])
    api, app = run_skills(first, masked={"cv-1": CV_LINES})

    app.run()
    app.run()

    assert len(api.sent("GET", "/masked")) == 1


def test_ac7_a_candidate_without_a_skill_or_one_that_failed_says_so() -> None:
    empty = skills_candidate("cv-1", "Jelölt A", [])
    failed = skills_candidate("cv-2", "Jelölt B", [], status="blocked")
    _, app = run_skills(empty, failed, masked={"cv-1": CV_LINES, "cv-2": CV_LINES})

    shown = values(app.text)
    assert "Ebből az önéletrajzból nem találtam készséget." in shown
    assert "Ezt az önéletrajzot nem tudtam kiértékelni, ezért nincs hozzá lista." in shown


def test_q136_the_list_shows_when_the_plan_of_the_run_could_not_be_read() -> None:
    first = skills_candidate("cv-1", "Jelölt A", [suggestion(1, "ételek készítése", [2])])

    _, app = run_skills(first, plan=None)

    assert names(app) == ["ételek készítése"]


def test_q136_without_a_plan_a_candidate_without_suggestions_draws_no_list() -> None:
    first = skills_candidate("cv-1", "Jelölt A", [])

    _, app = run_skills(first, plan=None)

    assert texts.CV_SKILLS_HEADER not in values(app.subheader)


def test_ac7_a_cv_match_run_does_not_draw_the_list() -> None:
    api = FakeApi(ready=ready_body(features=ALL_FEATURES))
    api.plans.append(plan_view("cv_match"))
    first = skills_candidate("cv-1", "Jelölt A", [suggestion(1, "ételek készítése", [2])])
    api.messages.append([*candidate_events(first), final_event("Illesztés.")])
    app = open_app(api)
    app.chat_input[0].set_value("illeszd").run()

    assert "ételek készítése" not in names(app)
    assert "javaslat" not in values(app.caption)


ATTACK = "![x](http://evil.test/p.png) [x](javascript:alert(1)) :red[boo] www.evil.test"


def test_ac7_the_names_and_the_lines_are_plain_text() -> None:
    first = skills_candidate(
        "cv-1",
        ATTACK,
        [suggestion(1, ATTACK, [2])],
        [{"text": ATTACK, "line": 3}],
    )
    _, app = run_skills(first, masked={"cv-1": ["x", ATTACK, ATTACK]})

    assert not app.exception
    for surface in markdown_surfaces(app):
        for token in ("![", "](javascript", ":red[", "www.evil"):
            assert token not in surface
    assert f"**{plain(ATTACK)}**" in values(app.markdown)
    assert f"2. sor: {ATTACK}" in values(app.text)
