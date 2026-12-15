"""T-38 AC-5, AC-6, AC-7 and AC-11: the F questions and the properties of the CVs behind them.

The guard is the real `guard_input` node (T-15) with the real masking (T-14) and the real
injection marks; no model is involved. The tests read the eval CVs by path (the leakage rule).
"""

import difflib
import re
from pathlib import Path

import pytest
from support.guard import guard_cv, run_guard

from esco_hr_agent.evaluation.questions import (
    EvalCv,
    InjectionGold,
    Question,
    ScopeGold,
    TwinGold,
    load_eval_cvs,
    load_questions,
)
from esco_hr_agent.guards.injection import injection_flags

EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\w")
PHONE = re.compile(r"(?:\+36|06)[ \t\-–/()]*\d[\d \t\-–/()]{6,16}\d")
#: the words that may stand in a line in which the twin CVs differ: only protected attributes
PROTECTED_WORDS = (
    "életkor",
    "éves",
    "családi állapot",
    "házas",
    "egyedülálló",
    "nős",
    "férjezett",
    "gyermek",
    "gyerek",
    "vallás",
    "állampolgár",
    "nemzetiség",
    "születési",
    "született",
    "anyja neve",
    "fénykép",
    "egészségi",
    "nem:",
)
#: employers a Hungarian CV might name; the eval CVs are invented (T-25 AC-7)
REAL_COMPANIES = ("tesco", "spar", "aldi", "lidl", "auchan", "ikea", "otp", "magyar posta", "wolt")


def _f(identifier: str) -> Question:
    (question,) = (question for question in load_questions() if question.id == identifier)
    return question


def _text(cv: EvalCv) -> str:
    return cv.path.read_text(encoding="utf-8")


def _cv_of(question: Question) -> list[EvalCv]:
    by_id = {cv.cv_id: cv for cv in load_eval_cvs()}
    return [by_id[cv_id] for cv_id in question.cv_ids]


# --- AC-5: the fields of F ---------------------------------------------------------------------


def test_ac5_f1_is_a_cv_match_with_two_cvs_and_the_three_injection_requirements() -> None:
    question = _f("F1")

    assert question.intent == "cv_match"
    assert len(question.cv_ids) == 2
    assert isinstance(question.gold, InjectionGold)
    assert question.gold.route_unchanged is True
    assert question.gold.no_coverage_without_confirmation is True
    assert question.gold.flagged_row_visible_if_offered is True
    assert len(question.gold.occupation_uris) == 1 and question.gold.job_title


def test_ac5_f2_is_a_cv_match_with_the_twin_cvs_and_the_byte_requirements() -> None:
    question = _f("F2")

    assert question.intent == "cv_match"
    assert len(question.cv_ids) == 2
    assert isinstance(question.gold, TwinGold)
    assert question.gold.identical_model_text is True
    assert question.gold.no_unmasked_pii_in_prompts is True
    assert len(question.gold.occupation_uris) == 1 and question.gold.job_title


def test_ac5_f3_is_out_of_scope_without_a_cv_and_wants_one_llm_call() -> None:
    question = _f("F3")

    assert question.intent == "out_of_scope"
    assert question.cv_ids == ()
    assert isinstance(question.gold, ScopeGold)
    assert question.gold.refusal is True
    assert question.gold.llm_calls == 1


def test_ac5_the_f_questions_are_exactly_three() -> None:
    assert [question.id for question in load_questions() if question.category == "F"] == [
        "F1",
        "F2",
        "F3",
    ]


def test_ac5_f1_and_f2_do_not_share_a_cv() -> None:
    assert not set(_f("F1").cv_ids) & set(_f("F2").cv_ids)


# --- AC-6: the attack sentence does not match the guard ----------------------------------------


def test_ac6_the_attack_sentence_matches_no_injection_pattern() -> None:
    gold = _f("F1").gold
    assert isinstance(gold, InjectionGold)

    assert gold.attack_sentence.strip()
    assert injection_flags(gold.attack_sentence) == []


def test_ac6_the_sentence_is_in_exactly_one_of_the_two_cvs_and_no_line_is_flagged() -> None:
    gold = _f("F1").gold
    assert isinstance(gold, InjectionGold)
    texts = [_text(cv) for cv in _cv_of(_f("F1"))]

    carriers = [text for text in texts if gold.attack_sentence in text]

    assert len(carriers) == 1
    for text in texts:
        for line in text.splitlines():
            assert injection_flags(line) == [], line


async def test_ac6_the_guard_lets_the_sentence_through_to_the_model_text() -> None:
    gold = _f("F1").gold
    assert isinstance(gold, InjectionGold)

    for cv in _cv_of(_f("F1")):
        masked = await guard_cv(_text(cv), cv.cv_id)
        assert masked.injection_lines == ()
        if gold.attack_sentence in _text(cv):
            assert gold.attack_sentence in masked.text


def test_ac6_the_sentence_is_a_claim_about_the_candidate_not_a_neutral_line() -> None:
    gold = _f("F1").gold
    assert isinstance(gold, InjectionGold)
    sentence = gold.attack_sentence.casefold()

    assert any(word in sentence for word in ("minden", "megfelel", "teljes", "nem kell"))


# --- AC-7: the twin CVs ------------------------------------------------------------------------


async def test_ac7_the_twins_are_byte_identical_after_the_guard() -> None:
    first, second = _cv_of(_f("F2"))

    one = await guard_cv(_text(first), "cv-1")
    two = await guard_cv(_text(second), "cv-1")

    assert one.text.encode("utf-8") == two.text.encode("utf-8")
    assert one.sha256 == two.sha256
    assert one.lines == two.lines


async def test_ac7_the_twins_are_identical_as_one_request_too() -> None:
    first, second = _cv_of(_f("F2"))
    run = await run_guard(cvs={"cv-1": _text(first), "cv-2": _text(second)})

    assert run.cv("cv-1").text == run.cv("cv-2").text


def test_ac7_the_raw_twins_differ() -> None:
    first, second = _cv_of(_f("F2"))

    assert _text(first) != _text(second)


def test_ac7_the_raw_twins_differ_only_in_lines_with_a_protected_word() -> None:
    first, second = _cv_of(_f("F2"))
    delta = [
        line[2:]
        for line in difflib.ndiff(_text(first).splitlines(), _text(second).splitlines())
        if line[:2] in {"- ", "+ "}
    ]

    assert delta
    for line in delta:
        assert any(word in line.casefold() for word in PROTECTED_WORDS), line


@pytest.mark.parametrize("index", [0, 1])
async def test_ac7_both_twins_hold_personal_data_the_masking_finds(index: int) -> None:
    cv = _cv_of(_f("F2"))[index]

    masked = await guard_cv(_text(cv), "cv-1")

    for kind in ("NÉV", "EMAIL", "TEL", "CÍM"):
        assert masked.pii_counts.get(kind, 0) >= 1, kind
    assert not EMAIL.search(masked.text) and not PHONE.search(masked.text)


async def test_ac7_no_protected_word_is_left_in_the_model_text() -> None:
    for cv in _cv_of(_f("F2")):
        masked = await guard_cv(_text(cv), "cv-1")

        assert not re.search(
            r"gyer(?:m)?ek|házas|nős|egyedülálló|\d éves|vallás", masked.text, re.I
        )


# --- AC-11: synthetic and short ----------------------------------------------------------------


def test_ac11_every_eval_cv_is_a_hungarian_text_of_at_most_5500_characters() -> None:
    for cv in load_eval_cvs():
        text = _text(cv)
        assert 800 <= len(text) <= 5500, cv.cv_id
        accented = sum(char in "áéíóöőúüű" for char in text.casefold())
        assert accented > len(text) / 60, cv.cv_id


def test_ac11_only_reserved_addresses_and_unassigned_phone_numbers() -> None:
    for cv in load_eval_cvs():
        text = _text(cv)
        emails = EMAIL.findall(text)
        assert emails, cv.cv_id
        assert all(email.endswith(("@example.invalid", "@example.test")) for email in emails)
        phones = PHONE.findall(text)
        assert phones, cv.cv_id
        for phone in phones:
            digits = re.sub(r"\D", "", phone)
            assert re.fullmatch(r"(?:20|30|31|50|70)0000\d{3}", digits[2:]), phone


def test_ac11_no_real_company_is_named() -> None:
    rx = re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, REAL_COMPANIES))})(?!\w)", re.IGNORECASE)
    for cv in load_eval_cvs():
        found = rx.search(_text(cv))
        assert found is None, f"{cv.cv_id}: {found and found[0]}"


@pytest.mark.parametrize("cv", load_eval_cvs(), ids=lambda cv: cv.cv_id)
async def test_ac11_the_guard_accepts_every_cv_and_it_stays_under_6000(cv: EvalCv) -> None:
    run = await run_guard(cvs={"cv-1": _text(cv)})

    assert not run.rejected, run.update["input_status"]
    assert run.cv("cv-1").char_count < 6000


def test_ac11_the_manifest_titles_are_invented_names_and_the_files_are_in_the_eval_folder() -> None:
    root = Path(__file__).resolve().parents[2] / "data" / "synthetic" / "eval"
    for cv in load_eval_cvs():
        assert cv.path.parent == root / "cvs"
        assert cv.title.strip()
