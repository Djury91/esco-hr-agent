"""The tables and the fixed answers of `compose_answer` (T-21): AC-6 to AC-9, AC-11 and AC-12.

The graph is run end to end on the mini catalogue (and the invented occupations of
`support/compose.py`) with the scripted mock LLM. A direct state is used only for what a run cannot
reach: an unknown URI in a row or in an occupation. The wording that the card quotes (the coverage
sentence, the interview question, the sentence of AC-9) is compared word for word; every other
text is compared by its facts: names, numbers, URIs, order.
"""

import re
from pathlib import Path
from typing import Any

import pytest
from support.assess import (
    EXTRACT,
    S1,
    S2,
    S3,
    S4,
    S5,
    S6,
    CvCase,
    case_of,
    headers_only_cv,
    hobby,
    kitchen_cv,
    spread_cv,
)
from support.compose import (
    ALIASES,
    ENGLISH_ONLY,
    ENGLISH_ONLY_NAME,
    MID22,
    NARROW3,
    OTHER_UNKNOWN_SKILL,
    TITLES,
    UNKNOWN_OCCUPATION,
    UNKNOWN_SKILL,
    WIDE26,
    WIDE_SKILLS,
    coverage_line,
    decided,
    interview_question,
    kitchens,
    lines_of,
    match_run,
    names_candidate,
    profile_run,
    recompose,
    section_texts,
    summary_requests,
    titles,
    unknown_uris,
    waiting_sentence,
    whole_request,
)
from support.compose_routes import ROUTES, SUMMARY_DOWN, Route
from support.esco import COOK, COOK_ESSENTIAL, COOK_OPTIONAL, SKILL_FALLBACK, SKILL_FALLBACK_LABEL
from support.graph import SUMMARY, make_graph_rig, values_of
from support.graph_state import plan_of
from support.matching import has, has_not
from support.rag import found

import esco_hr_agent
from esco_hr_agent.domain import (
    Answer,
    CandidateAssessment,
    ChatRequest,
    OccupationRef,
    SkillRow,
)
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.graph import messages
from esco_hr_agent.graph.nodes.compose import make_compose_answer
from esco_hr_agent.graph.state import AgentState
from esco_hr_agent.llm.base import LlmUnavailable
from esco_hr_agent.llm.mock import MockBackend
from esco_hr_agent.tools.compare import CandidateGap, compare_candidates

ENGLISH_MARK = "(angol megnevezés)"
COMPARISON = "nem hasonlítom össze"
TIE = "holtverseny"


def _label(catalogue: Catalogue, uri: str) -> str:
    return catalogue.display_name(uri)[0]


def _candidate(result: dict[str, Any], position: int) -> CandidateAssessment:
    candidate: CandidateAssessment = result["candidates"][position]
    return candidate


def waiting_five(cv_id: str, tag: str) -> CvCase:
    """A CV with one mention that offers five skills: five rows wait for a decision."""
    line = (f"Az alapanyagokkal és a konyhával is foglalkoztam ({tag})", "várakozó", "waiting")
    return case_of(cv_id, tag, [line])


WAITING_FIVE = {"várakozó": found(S1, S2, S3, S4, S5)}


# --- AC-6: only URIs of the catalogue reach the answer ----------------------------------------


async def test_ac6_an_unknown_skill_uri_is_left_out_of_the_profile_and_reported(
    compose_catalogue: Catalogue,
) -> None:
    rig, result = await profile_run(compose_catalogue)
    occupation = result["selected_occupation"]
    doctored = occupation.model_copy(
        update={
            "essential_skills": (*occupation.essential_skills, UNKNOWN_SKILL),
            "optional_skills": (OTHER_UNKNOWN_SKILL, *occupation.optional_skills),
        }
    )

    update = await recompose(rig, result, selected_occupation=doctored)

    answer, errors = update["answer"], update["errors"]
    assert update["status"] == "done"
    assert UNKNOWN_SKILL not in answer.text and OTHER_UNKNOWN_SKILL not in answer.text
    # every real skill is still in the table
    assert all(uri in answer.text for uri in (*COOK_ESSENTIAL, *COOK_OPTIONAL))
    assert unknown_uris(answer.text, compose_catalogue) == []
    assert errors
    assert {error.code for error in errors} == {messages.ERROR_UNKNOWN_URI}
    assert messages.ERROR_UNKNOWN_URI == "unknown_uri"
    assert all(not error.fatal and error.node == "compose_answer" for error in errors)
    assert all(UNKNOWN_SKILL not in error.message for error in errors)
    # the model never saw an unknown URI, or any URI
    assert all("://" not in whole_request(request) for request in summary_requests(rig.backend))
    assert [
        uri
        for uri in answer.citations
        if uri.uri is not None and not compose_catalogue.exists(uri.uri)
    ] == []


async def test_ac6_the_error_of_an_unknown_uri_has_a_fixed_text(
    compose_catalogue: Catalogue,
) -> None:
    rig, result = await profile_run(compose_catalogue)
    occupation = result["selected_occupation"]
    messages_seen = []
    for unknown in (UNKNOWN_SKILL, OTHER_UNKNOWN_SKILL):
        doctored = occupation.model_copy(
            update={"essential_skills": (unknown, *occupation.essential_skills)}
        )
        update = await recompose(rig, result, selected_occupation=doctored)
        (error,) = update["errors"]
        assert (error.code, error.fatal) == ("unknown_uri", False)
        messages_seen.append(error.message)

    # the text does not depend on the URI and does not contain it
    assert len(set(messages_seen)) == 1 and messages_seen[0].strip()
    assert UNKNOWN_SKILL not in messages_seen[0] and OTHER_UNKNOWN_SKILL not in messages_seen[0]


async def test_ac6_an_unknown_uri_in_a_candidate_row_is_left_out_of_the_table(
    compose_catalogue: Catalogue,
) -> None:
    cases = kitchens("alfa", "beta")
    rig, result = await match_run(compose_catalogue, cases, confirmations=decided(*cases))
    first, second = result["candidates"]
    ghost = SkillRow(
        uri=UNKNOWN_SKILL, label="Kitalált-készség-xy", lang="hu", required=True, state="not_found"
    )
    doctored = first.model_copy(update={"rows": (ghost, *first.rows)})

    update = await recompose(rig, result, candidates=[doctored, second])

    answer = update["answer"]
    assert update["status"] == "done"
    assert UNKNOWN_SKILL not in answer.text and "Kitalált-készség-xy" not in answer.text
    assert unknown_uris(answer.text, compose_catalogue) == []
    alfa = section_texts(answer)["A jelölt"]
    # the real rows are all there, and the number does not count the left-out one
    assert all(uri in alfa for uri in COOK_ESSENTIAL)
    assert coverage_line(2, 6, 33) in alfa
    (error,) = update["errors"]
    assert (error.code, error.fatal) == ("unknown_uri", False)
    assert UNKNOWN_SKILL not in error.message
    assert answer.comparison is not None


@pytest.mark.parametrize("route", ["profile", "match"])
async def test_ac6_an_unknown_occupation_ends_in_the_general_unavailable_answer(
    compose_catalogue: Catalogue, route: str
) -> None:
    if route == "profile":
        rig, result = await profile_run(compose_catalogue)
    else:
        cases = kitchens("alfa", "beta")
        rig, result = await match_run(compose_catalogue, cases, confirmations=decided(*cases))
    unknown = OccupationRef(
        uri=UNKNOWN_OCCUPATION, label="Kitalált foglalkozás", lang="hu", isco_code="0000"
    )
    asked = len(summary_requests(rig.backend))

    update = await recompose(rig, result, selected_occupation=unknown)

    assert update["answer"].text == messages.GENERAL_UNAVAILABLE
    assert update["status"] == "unavailable"
    assert update["answer"].sections == () and update["answer"].comparison is None
    assert UNKNOWN_OCCUPATION not in update["answer"].text
    # nothing to summarise: no model call
    assert len(summary_requests(rig.backend)) == asked


async def test_ac6_every_uri_of_every_answer_is_in_the_catalogue(
    compose_catalogue: Catalogue, tmp_path: Path
) -> None:
    for route in ROUTES:
        result, _ = await route.run(compose_catalogue, tmp_path)
        answer: Answer = result["answer"]
        assert unknown_uris(answer.text, compose_catalogue) == [], route.name
        assert all(
            citation.uri is None or compose_catalogue.exists(citation.uri)
            for citation in answer.citations
        ), route.name


# --- AC-7: the profile ------------------------------------------------------------------------


async def test_ac7_the_profile_has_the_name_the_isco_code_the_uri_the_description_and_the_tables(
    compose_catalogue: Catalogue,
) -> None:
    _, result = await profile_run(compose_catalogue)

    answer = result["answer"]
    sections = section_texts(answer)
    head = sections[messages.SECTION_OCCUPATION]
    assert "szakács" in head and "5120" in head and COOK in head
    assert "A szakács a konyhában ételeket készít, és gondoskodik az élelmiszer-biztonságról." in (
        answer.text
    )
    for title, uris in (
        (messages.SECTION_ESSENTIAL, COOK_ESSENTIAL),
        (messages.SECTION_OPTIONAL, COOK_OPTIONAL),
    ):
        for uri in uris:
            (line,) = [line for line in lines_of(sections[title]) if uri in line]
            assert _label(compose_catalogue, uri) in line
    assert all(uri not in sections[messages.SECTION_OPTIONAL] for uri in COOK_ESSENTIAL)
    assert all(uri not in sections[messages.SECTION_ESSENTIAL] for uri in COOK_OPTIONAL)
    assert ENGLISH_MARK not in head and ENGLISH_MARK not in sections[messages.SECTION_ESSENTIAL]


async def test_ac7_a_skill_without_a_hungarian_name_is_marked_as_english(
    compose_catalogue: Catalogue,
) -> None:
    _, result = await profile_run(compose_catalogue)

    optional = lines_of(section_texts(result["answer"])[messages.SECTION_OPTIONAL])

    marked = [line for line in optional if ENGLISH_MARK in line]
    assert len(marked) == 1
    assert SKILL_FALLBACK in marked[0] and SKILL_FALLBACK_LABEL in marked[0]


async def test_ac7_an_occupation_without_a_hungarian_name_is_marked_as_english(
    compose_catalogue: Catalogue,
) -> None:
    _, result = await profile_run(
        compose_catalogue,
        message=f"{ENGLISH_ONLY_NAME.capitalize()} munkatársat keresek",
        title=ENGLISH_ONLY_NAME,
    )

    head = section_texts(result["answer"])[messages.SECTION_OCCUPATION]

    assert result["selected_occupation"].uri == ENGLISH_ONLY
    assert result["selected_occupation"].lang == "en"
    (name_line,) = [line for line in lines_of(head) if ENGLISH_ONLY_NAME in line]
    assert ENGLISH_MARK in name_line


# --- AC-8: a candidate with a number ----------------------------------------------------------


def _template_of_the_waiting_kitchen_cv(case: CvCase, catalogue: Catalogue) -> str:
    """The text of T-19 for the reference CV with its offered skill still waiting."""
    none = "nem találtam rá bizonyítékot a CV-ben"
    uris = COOK_ESSENTIAL
    rows = [
        f"- {_label(catalogue, uris[0])} ({uris[0]}): megerősítve, "
        f"a CV {case.line('Ételek')}. sora alapján",
        f"- {_label(catalogue, uris[1])} ({uris[1]}): {none}",
        f"- {_label(catalogue, uris[2])} ({uris[2]}): megerősítve, "
        f"a CV {case.line('Konyhai')}. sora alapján",
        f"- {_label(catalogue, uris[3])} ({uris[3]}): {none}",
        f"- {_label(catalogue, uris[4])} ({uris[4]}): megerősítésre vár, "
        f"a CV {case.line('áruátvétel')}. sora lehet rá bizonyíték",
        f"- {_label(catalogue, uris[5])} ({uris[5]}): {none}",
    ]
    return "\n".join(
        [
            f"Kötelező készségek: 2 megerősítve, 1 megerősítésre vár, 3 esetben {none}.",
            "A megerősítésre váró készségekről még nincs döntés: nézd meg a megadott sorokat, "
            "és döntsd el, hogy bizonyítják-e a készséget.",
            *rows,
        ]
    )


async def test_ac8_a_finished_candidate_shows_its_number_while_another_still_waits(
    compose_catalogue: Catalogue,
) -> None:
    cases = kitchens("alfa", "beta")
    _, result = await match_run(compose_catalogue, cases, confirmations=decided(cases[0]))

    sections = section_texts(result["answer"])

    alfa, beta = sections["A jelölt"], sections["B jelölt"]
    assert coverage_line(2, 6, 33) in alfa
    # the number stands where the counts stood
    assert re.search(r"Kötelező készségek: \d+ megerősítve", alfa) is None
    assert "megerősítésre vár" not in alfa
    # the other candidate keeps the template of T-19, and no number
    assert beta == _template_of_the_waiting_kitchen_cv(cases[1], compose_catalogue)
    assert "%" not in beta


async def test_ac8_every_skill_without_evidence_has_the_interview_question_below_it(
    compose_catalogue: Catalogue,
) -> None:
    cases = kitchens("alfa", "beta")
    line = cases[1].line("áruátvétel")
    confirmations = (
        has_not(S5, cv_id="cv-alfa"),
        # beta has all six: S1 and S3 by the exact match, the rest by the user
        has(S5, line, cv_id="cv-beta"),
        has(S2, 2, cv_id="cv-beta"),
        has(S4, 2, cv_id="cv-beta"),
        has(S6, 2, cv_id="cv-beta"),
    )
    _, result = await match_run(compose_catalogue, cases, confirmations=confirmations)

    sections = section_texts(result["answer"])

    alfa, beta = lines_of(sections["A jelölt"]), lines_of(sections["B jelölt"])
    not_found = (S2, S4, S5, S6)
    for uri in not_found:
        (at,) = [index for index, text in enumerate(alfa) if uri in text]
        assert interview_question(_label(compose_catalogue, uri)) in alfa[at + 1], uri
    for uri in (S1, S3):
        (at,) = [index for index, text in enumerate(alfa) if uri in text]
        assert "Dolgozott már" not in alfa[at + 1], uri
    assert sum("Dolgozott már" in text for text in alfa) == len(not_found)
    # the candidate with every skill has the number and no question
    assert coverage_line(6, 6, 100) in sections["B jelölt"]
    assert not any("Dolgozott már" in text for text in beta)
    assert all(uri in sections["B jelölt"] for uri in COOK_ESSENTIAL)


@pytest.mark.parametrize(
    ("occupation", "matched", "total", "percent"),
    [
        (WIDE26, 10, 26, 38),  # the card's own example
        (MID22, 10, 22, 45),  # 10 / 22 is 45.45; the coverage 0.455 rounded again would be 46
        (MID22, 21, 22, 95),  # 95.45; from the coverage 0.955 it would be 96
        (NARROW3, 2, 3, 67),
    ],
    ids=["10 of 26", "10 of 22", "21 of 22", "2 of 3"],
)
async def test_ac8_the_percentage_is_made_from_the_two_counts(
    compose_catalogue: Catalogue, occupation: str, matched: int, total: int, percent: int
) -> None:
    title = TITLES[occupation]
    case = case_of("cv-alfa", "alfa", [hobby("alfa")])
    confirmations = [
        has(WIDE_SKILLS[number], 2, cv_id="cv-alfa", occupation=occupation)
        for number in range(matched)
    ]

    _, result = await match_run(
        compose_catalogue,
        [case],
        confirmations=confirmations,
        message=f"{title.capitalize()} munkatársat keresek",
        title=title,
        scripted={title: found(occupation)},
    )

    candidate = _candidate(result, 0)
    section = section_texts(result["answer"])["A jelölt"]
    assert candidate.gap is not None and len(candidate.gap.essential_matched) == matched
    assert len(candidate.gap.essential_matched) + len(candidate.gap.essential_not_found) == total
    assert coverage_line(matched, total, percent) in section
    others = {percent - 1, percent + 1} - {percent}
    assert not any(f"({other}%)" in section for other in others)
    assert section.count("Dolgozott már") == total - matched


def _unread_candidates() -> dict[str, CvCase]:
    return {
        "half-read": spread_cv(
            "cv-beta", "beta", total=5, page_lines=[(2, 4)], then=LlmUnavailable("down")
        ),
        "lines left over": spread_cv("cv-beta", "beta", total=7, page_lines=[(2,), (4,), (6,)]),
        "no skill found": CvCase(
            "cv-beta", "beta", kitchen_cv("x", "beta").lines, ('{"skills": []}',)
        ),
        "not assessed": CvCase(
            "cv-beta", "beta", kitchen_cv("x", "beta").lines, (LlmUnavailable("down"),)
        ),
        "unreadable": headers_only_cv("cv-beta", "beta"),
    }


@pytest.mark.parametrize("kind", list(_unread_candidates()))
async def test_ac8_a_candidate_that_was_not_read_to_the_end_never_shows_a_number(
    compose_catalogue: Catalogue, kind: str
) -> None:
    whole = kitchen_cv("cv-alfa", "alfa")
    unread = _unread_candidates()[kind]

    _, result = await match_run(compose_catalogue, [whole, unread], confirmations=decided(whole))

    sections = section_texts(result["answer"])
    assert coverage_line(2, 6, 33) in sections["A jelölt"]
    assert "%" not in sections["B jelölt"]
    assert "kötelező készségre van megerősített bizonyíték" not in sections["B jelölt"]
    assert "Dolgozott már" not in sections["B jelölt"]
    assert result["answer"].comparison is None


# --- AC-8b: the comparison --------------------------------------------------------------------


def _row_of(section: str, letter: str) -> str:
    """The first line of the section that names the candidate."""
    return next(line for line in lines_of(section) if names_candidate(line, letter))


async def test_ac8b_the_comparison_is_ordered_by_coverage_and_a_tie_is_marked(
    compose_catalogue: Catalogue,
) -> None:
    cases = kitchens("alfa", "beta", "gamma", "delta")
    line = cases[0].line("áruátvétel")
    confirmations = (
        has_not(S5, cv_id="cv-alfa"),  # alfa: 2 of 6
        has(S5, line, cv_id="cv-beta"),  # beta: 4 of 6
        has(S2, 2, cv_id="cv-beta"),
        has(S5, line, cv_id="cv-gamma"),  # gamma: 3 of 6
        has(S5, line, cv_id="cv-delta"),  # delta: 4 of 6, a tie with beta
        has(S2, 2, cv_id="cv-delta"),
    )
    _, result = await match_run(compose_catalogue, cases, confirmations=confirmations)

    answer = result["answer"]
    candidates = result["candidates"]
    assert [candidate.alias for candidate in candidates] == list(ALIASES[:4])
    gaps = [CandidateGap(cv_id=c.cv_id, alias=c.alias, gap=c.gap) for c in candidates]
    assert answer.comparison == compare_candidates(gaps)
    assert answer.comparison is not None
    rows = answer.comparison.rows
    # most covered first; the tie in upload order; the candidates themselves stay in upload order
    assert [row.alias for row in rows] == ["B jelölt", "D jelölt", "C jelölt", "A jelölt"]
    assert [(row.rank, row.tied) for row in rows] == [(1, True), (1, True), (3, False), (4, False)]
    assert titles(answer) == [
        messages.SECTION_OCCUPATION,
        messages.SECTION_COMPARISON,
        *ALIASES[:4],
    ]
    comparison = section_texts(answer)[messages.SECTION_COMPARISON]
    at = [
        next(i for i, line in enumerate(lines_of(comparison)) if names_candidate(line, letter))
        for letter in "BDCA"
    ]
    assert at == sorted(at) and len(set(at)) == 4
    shown = {"B": (4, 67), "D": (4, 67), "C": (3, 50), "A": (2, 33)}
    for letter, (matched, percent) in shown.items():
        row = _row_of(comparison, letter)
        assert f"{percent}%" in row or f"{matched} / 6" in row, row
        assert (TIE in row.casefold()) == (letter in "BD"), row
    # the sentence about the order: only the confirmed essential skills count, the user decides
    assert "megerősített kötelező készség" in comparison
    assert "döntés" in comparison
    assert COMPARISON not in answer.text
    sections = section_texts(answer)
    assert coverage_line(4, 6, 67) in sections["B jelölt"]
    assert coverage_line(2, 6, 33) in sections["A jelölt"]


async def test_ac8b_equal_coverage_keeps_the_upload_order_and_marks_every_candidate(
    compose_catalogue: Catalogue,
) -> None:
    cases = kitchens("alfa", "beta", "gamma")
    _, result = await match_run(compose_catalogue, cases, confirmations=decided(*cases))

    answer = result["answer"]

    assert answer.comparison is not None
    assert [row.alias for row in answer.comparison.rows] == list(ALIASES[:3])
    assert [(row.rank, row.tied) for row in answer.comparison.rows] == [(1, True)] * 3
    comparison = section_texts(answer)[messages.SECTION_COMPARISON]
    for letter in "ABC":
        assert TIE in _row_of(comparison, letter).casefold()


async def test_ac8b_one_candidate_has_no_comparison(compose_catalogue: Catalogue) -> None:
    case = kitchen_cv("cv-alfa", "alfa")
    _, result = await match_run(compose_catalogue, [case], confirmations=decided(case))

    answer = result["answer"]

    assert answer.comparison is None
    assert titles(answer) == [messages.SECTION_OCCUPATION, "A jelölt"]
    assert coverage_line(2, 6, 33) in answer.text
    assert COMPARISON not in answer.text


# --- AC-9: no comparison while a row waits ----------------------------------------------------


@pytest.mark.parametrize(
    ("position", "rows"), [(0, 1), (1, 5), (2, 1), (3, 1), (4, 1)], ids=list("ABCDE")
)
async def test_ac9_one_waiting_candidate_is_named_with_the_article_and_the_real_count(
    compose_catalogue: Catalogue, position: int, rows: int
) -> None:
    tags = ("alfa", "beta", "gamma", "delta", "omega")
    cases = kitchens(*tags)
    if rows == 5:
        cases[position] = waiting_five(f"cv-{tags[position]}", tags[position])
    done = [case for index, case in enumerate(cases) if index != position]
    _, result = await match_run(
        compose_catalogue,
        cases,
        confirmations=decided(*done),
        scripted=WAITING_FIVE,
    )

    answer = result["answer"]
    letter = "ABCDE"[position]

    assert answer.comparison is None
    assert result["status"] == "done"
    assert titles(answer) == [messages.SECTION_OCCUPATION, messages.SECTION_COMPARISON, *ALIASES]
    assert section_texts(answer)[messages.SECTION_COMPARISON].strip() == waiting_sentence(
        letter, rows
    )
    assert answer.text.count(COMPARISON) == 1
    # the others have finished: their numbers stand
    sections = section_texts(answer)
    for index, alias in enumerate(ALIASES):
        assert (coverage_line(2, 6, 33) in sections[alias]) == (index != position), alias


async def test_ac9_several_waiting_candidates_are_all_named_with_their_own_count(
    compose_catalogue: Catalogue,
) -> None:
    cases = [kitchen_cv("cv-alfa", "alfa"), kitchen_cv("cv-beta", "beta")]
    cases.append(waiting_five("cv-gamma", "gamma"))
    _, result = await match_run(
        compose_catalogue,
        cases,
        confirmations=decided(cases[1]),
        scripted=WAITING_FIVE,
    )

    answer = result["answer"]

    comparison = section_texts(answer)[messages.SECTION_COMPARISON]
    assert answer.comparison is None
    assert re.search(r"(?<!\w)A jelöltnél még 1 sor", comparison)
    assert re.search(r"(?<!\w)C jelöltnél még 5 sor", comparison)
    assert COMPARISON in comparison
    assert not names_candidate(comparison, "B")


@pytest.mark.parametrize("kind", list(_unread_candidates()))
async def test_ac9_a_candidate_without_a_number_is_named_as_the_cause(
    compose_catalogue: Catalogue, kind: str
) -> None:
    whole = kitchen_cv("cv-alfa", "alfa")
    unread = _unread_candidates()[kind]
    _, result = await match_run(compose_catalogue, [whole, unread], confirmations=decided(whole))

    answer = result["answer"]

    comparison = section_texts(answer)[messages.SECTION_COMPARISON]
    assert answer.comparison is None
    assert names_candidate(comparison, "B")
    assert not names_candidate(comparison, "A")
    assert COMPARISON in comparison
    # no row waits for a decision: the cause is another one
    assert "vár döntésre" not in comparison


async def test_ac9_both_reasons_are_named_if_rows_wait_and_lines_are_unread(
    compose_catalogue: Catalogue,
) -> None:
    """The user would decide on the rows and still get no number: the sentence says it before."""
    whole = kitchen_cv("cv-alfa", "alfa")
    unread = _unread_candidates()["half-read"]
    _, result = await match_run(
        compose_catalogue,
        [whole, unread],
        confirmations=decided(whole),
        scripted={"beta-2-1": found(S5)},
    )

    beta = result["candidates"][1]
    assert beta.unread_lines and beta.gap is not None and beta.gap.essential_pending
    comparison = section_texts(result["answer"])[messages.SECTION_COMPARISON]
    rows = len(beta.gap.essential_pending)
    assert comparison == (
        f"A B jelöltnél még {rows} sor vár döntésre, és a CV-jét nem tudtam teljesen feldolgozni, "
        f"ezért {COMPARISON} a jelölteket."
    )


@pytest.mark.parametrize("kind", ["waiting", *_unread_candidates()])
async def test_ac9_a_single_candidate_has_no_such_sentence(
    compose_catalogue: Catalogue, kind: str
) -> None:
    case = kitchen_cv("cv-beta", "beta") if kind == "waiting" else _unread_candidates()[kind]

    _, result = await match_run(compose_catalogue, [case])

    answer = result["answer"]
    assert answer.comparison is None
    assert messages.SECTION_COMPARISON not in titles(answer)
    assert COMPARISON not in answer.text


# --- AC-11: the fixed answers are written once ------------------------------------------------


@pytest.mark.parametrize("route", [r for r in ROUTES if r.text is not None], ids=repr)
async def test_ac11_an_answer_without_a_result_is_one_text_of_messages_and_its_status(
    compose_catalogue: Catalogue, tmp_path: Path, route: Route
) -> None:
    result, _ = await route.run(compose_catalogue, tmp_path)

    answer = result["answer"]
    assert answer.text == route.text
    assert result["status"] == route.status
    assert (answer.sections, answer.citations, answer.dropped) == ((), (), ())
    assert answer.comparison is None


def test_ac11_the_texts_are_written_in_messages_and_nowhere_else() -> None:
    texts = [
        messages.NO_MATCH_HEAD,
        messages.GENERAL_UNAVAILABLE,
        messages.NOT_UNDERSTOOD,
        messages.NOT_AVAILABLE,
        messages.REJECTED,
        messages.SUMMARY_UNAVAILABLE,
    ]
    source = Path(esco_hr_agent.__file__).parent
    files = {path: path.read_text(encoding="utf-8") for path in source.rglob("*.py")}

    for text in texts:
        holders = sorted(path.name for path, content in files.items() if text in content)
        assert holders == ["messages.py"], (text, holders)


# --- AC-12: one answer, one event, one status -------------------------------------------------


def _compose_events(values: dict[str, Any]) -> list[Any]:
    return [event for event in values["trace"] if event.node == "compose_answer"]


@pytest.mark.parametrize("route", ROUTES, ids=repr)
async def test_ac12_every_run_has_exactly_one_compose_event_and_a_status(
    compose_catalogue: Catalogue, tmp_path: Path, route: Route
) -> None:
    result, rig = await route.run(compose_catalogue, tmp_path)

    stored = await values_of(rig.graph)
    for values in (result, stored):
        assert len(_compose_events(values)) == 1
        assert values["trace"][-1].node == "compose_answer"
        assert values["status"] == route.status
        assert values["answer"].text.strip()


async def test_ac12_the_summary_call_is_recorded_in_the_one_event_also_when_it_fails(
    compose_catalogue: Catalogue,
) -> None:
    _, fine = await profile_run(compose_catalogue)
    _, down = await profile_run(compose_catalogue, SUMMARY_DOWN[:])

    (fine_event,) = _compose_events(fine)
    (down_event,) = _compose_events(down)

    assert [(c.prompt_name, c.outcome) for c in fine_event.llm_calls] == [(SUMMARY, "ok")]
    assert [(c.prompt_name, c.outcome) for c in down_event.llm_calls] == [(SUMMARY, "unavailable")]
    assert down["status"] == "done"
    # no other node of the run asked for the summary
    others = [e for e in down["trace"] if e.node != "compose_answer"]
    assert all(call.prompt_name != SUMMARY for event in others for call in event.llm_calls)


def _thin_states() -> dict[str, AgentState]:
    request = ChatRequest(message_ref="msg-1")
    return {
        "only the request": {"request": request},
        "a profile without an occupation": {
            "request": request,
            "plan": plan_of("job_profile", "szakács"),
        },
    }


@pytest.mark.parametrize("name", ["only the request", "a profile without an occupation"])
async def test_ac12_a_thin_state_still_ends_in_an_answer_with_a_status_and_no_model_call(
    compose_catalogue: Catalogue, name: str
) -> None:
    backend = MockBackend.from_responses({})
    rig = make_graph_rig(compose_catalogue, backend=backend)
    state = _thin_states()[name]

    update = await make_compose_answer(rig.deps)(state)

    assert update["status"] == "unavailable"
    assert update["answer"].text == messages.GENERAL_UNAVAILABLE
    assert len(update["trace"]) == 1 and update["trace"][0].node == "compose_answer"
    assert backend.calls == []
    assert EXTRACT not in {request.prompt_name for request in backend.calls}
    assert TITLES  # the names of the invented occupations are the tests' own


def test_ac12_the_summary_script_of_the_routes_is_not_what_decides() -> None:
    """A guard on the table itself: the summary is scripted for every route that has a call."""
    assert {route.calls.get(SUMMARY, 0) for route in ROUTES} == {0, 1}
    assert all(route.calls.get(SUMMARY, 0) <= 1 for route in ROUTES)
