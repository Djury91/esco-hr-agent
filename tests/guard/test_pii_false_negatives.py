"""False negatives of the PII masking (T-14, AC-9): the raw value sits in an unusual place or form.

Every case lists the values that must not remain in any spacing, accent or case form (see
`leaks` in `tests/support/pii_cases.py`: decomposed accents, soft hyphens, no-break spaces and
zero-width characters do not hide a value). The text pasted from a PDF is the model: it holds all
of these, and a decomposed accent has already broken our tokenizer once.
"""

import gzip
import json
import re
from pathlib import Path

import pytest
from support.pii_cases import (
    CV_FIRST_LINE,
    FALSE_NEGATIVE_CASES,
    NBSP,
    REVIEW_KEEP_CASES,
    REVIEW_LEAK_CASES,
    SOFT_HYPHEN,
    ZWSP,
    PiiCase,
    assert_case,
    assert_same_line_structure,
    leaks,
    nfd,
)

from esco_hr_agent.guards.pii import mask_pii


def test_ac9_there_are_at_least_twelve_cases_and_they_are_all_different() -> None:
    assert len(FALSE_NEGATIVE_CASES) >= 12
    assert len({case.text for case in FALSE_NEGATIVE_CASES}) == len(FALSE_NEGATIVE_CASES)
    assert all(case.remove for case in FALSE_NEGATIVE_CASES)


@pytest.mark.parametrize("case", FALSE_NEGATIVE_CASES, ids=[c.id for c in FALSE_NEGATIVE_CASES])
def test_ac9_no_raw_value_stays_in_the_output(case: PiiCase) -> None:
    result = mask_pii(case.text, source="message")

    assert_case(case, result.text, result.counts)
    assert_same_line_structure(case.text, result.text)


def test_ac9_two_phones_in_one_line_are_two_placeholders_in_order() -> None:
    result = mask_pii("Mobil: 0630/123-4567; otthon: 06-1-234-5678", source="message")

    assert re.findall(r"\[TEL_\d+\]", result.text) == ["[TEL_1]", "[TEL_2]"]
    assert "Mobil:" in result.text and "otthon:" in result.text


def test_ac9_the_same_phone_in_a_second_form_still_goes() -> None:
    """Whether `+36 30 …` and `06 30 …` share a placeholder is left open; neither may stay."""
    text = "Tel.: +36 30 123 4567\nMásik: 06 30 123 4567\n"

    result = mask_pii(text, source="message")

    assert not leaks("123 4567", result.text)
    assert 1 <= result.counts["TEL"] <= 2


@pytest.mark.parametrize(
    "variant",
    [
        nfd("Kovács Anna"),
        f"Kovács{NBSP}Anna",
        f"Ko{SOFT_HYPHEN}vács{NBSP}An{SOFT_HYPHEN}na",
        f"Kovács{ZWSP} Anna",
        "KOVÁCS  ANNA",
        "kovács\tanna",
        "Kovács Annának",
        nfd("Kovács Annának"),
    ],
    ids=[
        "nfd",
        "nbsp",
        "soft-hyphens",
        "zero-width",
        "caps",
        "tab",
        "suffix",
        "nfd+sfx",
    ],
)
def test_ac9_the_name_of_the_header_is_found_again_in_any_form(variant: str) -> None:
    text = f"# Kovács Anna\n\nReferencia: {variant}\nEgyéb\n"

    result = mask_pii(text, source="message")

    assert not leaks("Kovács Anna", result.text)
    assert not leaks("Anna", result.text)
    assert result.counts["NÉV"] == 1, "the same person is one placeholder"
    assert "Referencia" in result.text and "Egyéb" in result.text


@pytest.mark.parametrize(
    "variant",
    [
        "anna.kovacs@example.hu",
        "ANNA.KOVACS@EXAMPLE.HU",
        "Anna.Kovacs@Example.hu",
        f"anna.kovacs{SOFT_HYPHEN}@example.hu",
        f"anna.kovacs@exa{ZWSP}mple.hu",
        f"anna.ko{SOFT_HYPHEN}vacs@example.hu",
        "<anna.kovacs@example.hu>",
        "mailto:anna.kovacs@example.hu",
        "anna.kovacs@\nexample.hu",
        "anna.kovacs\n@example.hu",
    ],
)
def test_ac9_an_email_in_a_pdf_form(variant: str) -> None:
    text = f"Tapasztalat\nE-mail: {variant}\nKészségek"

    result = mask_pii(text, source="message")

    assert not leaks("anna.kovacs", result.text)
    assert not leaks("example.hu", result.text)
    assert result.counts["EMAIL"] == 1
    assert_same_line_structure(text, result.text)


# --- the review of the first implementation -----------------------------------------------------


@pytest.mark.parametrize("source", ["message", "cv:cv-a"])
@pytest.mark.parametrize("case", REVIEW_LEAK_CASES, ids=lambda case: case.id)
def test_ac9_ordinary_sentences_that_leaked_before(case: PiiCase, source: str) -> None:
    result = mask_pii(case.text, source=source)

    assert_case(case, result.text, result.counts)


@pytest.mark.parametrize("case", REVIEW_KEEP_CASES, ids=lambda case: case.id)
def test_ac10_job_text_that_a_wide_rule_would_destroy(case: PiiCase) -> None:
    assert mask_pii(case.text, source="message").text == case.text


def test_ac8_a_job_title_header_stays_in_a_cv_too() -> None:
    text = "# Raktári Munkatárs\n\nRaktári munkatársként dolgoztam.\n"
    assert mask_pii(text, source="cv:cv-a").text == text


def test_ac8_an_unlisted_name_in_the_header_of_a_cv_is_a_person() -> None:
    result = mask_pii("# Kovács Zentaur\n\nZentaur vagyok.\n", source="cv:cv-a")
    assert not leaks("Zentaur", result.text)
    assert not leaks("Kovács", result.text)


def test_ac8_the_first_line_of_a_cv_without_a_header_is_the_name() -> None:
    result = mask_pii(CV_FIRST_LINE, source="cv:cv-a")
    assert not leaks("Zentaur", result.text)
    assert not leaks("Kovács", result.text)
    assert "Szakács" in result.text


@pytest.mark.parametrize(
    "first",
    [
        "Tarnóczy Benvenútó – raktáros",
        "Tarnóczy Benvenútó, raktáros",
        "Tarnóczy Benvenútó (1979)",
        "Tarnóczy Benvenútó önéletrajza",
        "Curriculum Vitae – Tarnóczy Benvenútó",
        "Önéletrajz\n\nTARNÓCZY BENVENÚTÓ",
        "**dr. Tarnóczy Benvenútó**",
        "## Tarnóczy Benvenútó",
    ],
)
def test_ac8_the_name_is_found_in_a_fuller_first_line(first: str) -> None:
    result = mask_pii(f"{first}\n\nBenvenútó három évig dolgozott itt.\n", source="cv:cv-a")
    assert not leaks("Tarnóczy", result.text)
    assert not leaks("Benvenútó", result.text)


def test_ac8_many_false_name_fields_do_not_push_the_real_one_out() -> None:
    decoys = "\n".join(f"Név: Alfa{chr(97 + n)} Beta{chr(97 + n)}" for n in range(20))
    text = f"{decoys}\nNév: Tarnóczy Benvenútó\n\nBenvenútó dolgozott itt.\n"
    result = mask_pii(text, source="cv:cv-a")
    assert not leaks("Tarnóczy", result.text)
    assert not leaks("Benvenútó", result.text)


@pytest.mark.parametrize(
    "first",
    ["Szakmai Önéletrajz", "Vezető Szakács", "Raktári Munkatárs", "Alfa Kft.", "Tisztelt Hölgyem!"],
)
def test_ac8_another_first_line_of_a_cv_is_not_a_name(first: str) -> None:
    text = f"{first}\n\nHárom évig dolgoztam itt.\n"
    assert mask_pii(text, source="cv:cv-a").text == text


def test_ac10_no_esco_name_is_masked(repo_root: Path) -> None:
    """The names of every ESCO occupation and skill hold no personal data: none may change."""
    snapshot = repo_root / "data" / "snapshot" / "esco-v1.2.1-hu-en.jsonl.gz"
    with gzip.open(snapshot, "rt", encoding="utf-8") as lines:
        names = [json.loads(line)["preferred_label"]["hu"] for line in lines]
    text = "\n".join(names)
    assert text.count("\n") > 15_000
    assert mask_pii(text, source="message").text == text
