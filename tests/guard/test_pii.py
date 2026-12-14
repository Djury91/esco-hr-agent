"""PII masking, `esco_hr_agent.guards.pii.mask_pii` (T-14, AC-1..AC-8, AC-10..AC-12).

The tests judge the output by what must not remain and what must stay, not by one exact string.
The documents and the decisions the card left open are in `tests/support/pii_cases.py`.
"""

import hashlib
import json
import logging
import re
import subprocess
import sys
from importlib.resources import files
from pathlib import Path

import pytest
from support.pii_cases import (
    ADDRESS_CASES,
    AGE_CASES,
    ALL_CASES,
    BIRTH_CASES,
    EMAIL_CASES,
    HOSTILE_CASES,
    ID_CARD_CASES,
    LINE_SEPARATORS,
    NAME_CASES,
    PHONE_CASES,
    PROFESSIONAL_CASES,
    TAJ_CASES,
    TAX_CASES,
    URL_CASES,
    PiiCase,
    assert_case,
    assert_same_line_structure,
    leaks,
)

from esco_hr_agent.domain import PiiFinding
from esco_hr_agent.guards.pii import MaskResult, mask_pii

KINDS = {"NÉV", "EMAIL", "TEL", "CÍM", "SZÜLDÁT", "ÉLETKOR", "TAJ", "ADÓ", "SZIG", "URL"}
PLACEHOLDER = re.compile(r"\[(?P<kind>[^\W\d_]+)_(?P<number>\d+)\]")


def ids(cases: tuple[PiiCase, ...]) -> list[str]:
    return [case.id for case in cases]


def check(case: PiiCase) -> MaskResult:
    result = mask_pii(case.text, source="message")
    assert_case(case, result.text, result.counts)
    return result


# --- AC-1: the result and its silence about values ---------------------------------------------


def test_ac1_result_has_text_counts_and_findings() -> None:
    result = mask_pii("E-mail: anna@example.hu, tel.: +36 30 123 4567", source="cv:cv-a")

    assert isinstance(result.text, str)
    assert set(result.counts) <= KINDS
    assert result.counts["EMAIL"] == 1
    assert result.counts["TEL"] == 1
    assert all(isinstance(finding, PiiFinding) for finding in result.findings)
    assert {finding.kind for finding in result.findings} == {"EMAIL", "TEL"}
    assert {finding.source for finding in result.findings} == {"cv:cv-a"}


def test_ac1_the_source_is_keyword_only_and_required() -> None:
    with pytest.raises(TypeError):
        mask_pii("szöveg", "message")  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        mask_pii("szöveg")  # type: ignore[call-arg]


@pytest.mark.parametrize("source", ["message", "cv:cv-a", "cv:cv_2-b"])
def test_ac1_every_finding_carries_the_given_source(source: str) -> None:
    result = mask_pii("anna@example.hu és +36 30 123 4567", source=source)

    assert len(result.findings) == 2
    assert {finding.source for finding in result.findings} == {source}


@pytest.mark.parametrize("source", ["bad source", "cv:", "CV:cv-a", "", "message "])
def test_ac1_an_invalid_source_is_refused_even_without_any_finding(source: str) -> None:
    with pytest.raises(ValueError, match=r"source") as caught:
        mask_pii("Nincs benne személyes adat, csak Python 3.12.", source=source)
    assert "Python" not in str(caught.value)


@pytest.mark.parametrize("case", ALL_CASES, ids=ids(ALL_CASES))
def test_ac1_counts_equal_findings_and_findings_name_a_placeholder_in_the_text(
    case: PiiCase,
) -> None:
    result = mask_pii(case.text, source="message")

    per_kind = {kind: 0 for kind in KINDS}
    for finding in result.findings:
        per_kind[finding.kind] += 1
        assert finding.placeholder in result.text
    assert {kind: n for kind, n in result.counts.items() if n} == {
        kind: n for kind, n in per_kind.items() if n
    }
    assert len(set(result.findings)) == len(result.findings)


@pytest.mark.parametrize("case", ALL_CASES, ids=ids(ALL_CASES))
def test_ac1_no_raw_value_and_no_hash_in_the_findings_or_any_repr(case: PiiCase) -> None:
    result = mask_pii(case.text, source="message")

    assert set(PiiFinding.model_fields) == {"kind", "placeholder", "source"}
    blob = " ".join(
        [
            repr(result),
            str(result),
            repr(result.counts),
            repr(result.findings),
            *(repr(finding) + finding.model_dump_json() for finding in result.findings),
        ]
    )
    for value in case.remove:
        assert not leaks(value, blob), f"{case.id}: a value shows in a repr"
        for form in {value, value.lower(), value.strip(), value.casefold()}:
            for algorithm in ("md5", "sha1", "sha256", "blake2b"):
                digest = hashlib.new(algorithm, form.encode()).hexdigest()
                assert digest not in blob.lower()
    assert re.search(r"[0-9a-f]{32,}", blob.lower()) is None, "a hash-like string in a repr"


@pytest.mark.parametrize("case", [case for case in ALL_CASES if case.remove], ids=None)
def test_ac1_an_error_never_carries_a_raw_value(case: PiiCase) -> None:
    """The text is full of personal data and the call fails (bad source): the error says nothing."""
    with pytest.raises(ValueError) as caught:
        mask_pii(case.text, source="bad source")

    chain: list[BaseException | None] = [caught.value]
    while chain[-1] is not None:
        link = chain[-1]
        assert link is not None
        chain.append(link.__cause__ or link.__context__)
    for error in chain[:-1]:
        assert error is not None
        message = f"{error} {error!r} {error.args!r}"
        for value in case.remove:
            assert not leaks(value, message), f"{case.id}: the error shows a value"


@pytest.mark.parametrize("bad", [b"anna@example.hu +36 30 123 4567", None, 42])
def test_ac1_a_non_text_input_is_a_type_error_without_the_value(bad: object) -> None:
    with pytest.raises(TypeError) as caught:
        mask_pii(bad, source="message")  # type: ignore[arg-type]

    message = f"{caught.value} {caught.value!r} {caught.value.args!r}"
    assert not leaks("anna@example.hu", message)
    assert not leaks("123 4567", message)


@pytest.mark.parametrize("case", [case for case in ALL_CASES if case.remove], ids=None)
def test_ac1_nothing_is_logged_or_printed_with_a_value(
    case: PiiCase, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    with caplog.at_level(logging.DEBUG):
        mask_pii(case.text, source="message")

    emitted = capsys.readouterr()
    lines = [record.getMessage() + (record.exc_text or "") for record in caplog.records]
    for value in case.remove:
        for line in [*lines, emitted.out, emitted.err]:
            assert not leaks(value, line), f"{case.id}: a value was logged or printed"


@pytest.mark.parametrize("text", ["", " ", "\n\n", "\t \r\n"])
def test_ac1_empty_and_blank_input_is_returned_as_it_is(text: str) -> None:
    result = mask_pii(text, source="message")

    assert result.text == text
    assert not result.findings
    assert not any(result.counts.values())


# --- AC-2: placeholders -------------------------------------------------------------------------


def test_ac2_two_different_values_get_two_placeholders_in_document_order() -> None:
    text = "E-mail: a@example.hu, b@example.hu, még egyszer a@example.hu"

    result = mask_pii(text, source="message")

    assert PLACEHOLDER.findall(result.text) == [("EMAIL", "1"), ("EMAIL", "2"), ("EMAIL", "1")]
    assert result.counts["EMAIL"] == 2
    assert sorted(finding.placeholder for finding in result.findings) == ["[EMAIL_1]", "[EMAIL_2]"]


def test_ac2_every_kind_counts_from_one_on_its_own() -> None:
    text = (
        "# Vadász Péter\n"
        "E-mail: a@example.hu, b@example.hu\n"
        "Tel.: +36 30 123 4567, +36 20 987 6543\n"
        "Referencia: Szabó Márta\n"
    )

    result = mask_pii(text, source="message")

    numbers: dict[str, set[int]] = {}
    for kind, number in PLACEHOLDER.findall(result.text):
        numbers.setdefault(kind, set()).add(int(number))
    assert numbers == {"NÉV": {1, 2}, "EMAIL": {1, 2}, "TEL": {1, 2}}
    assert result.counts["NÉV"] == 2


def test_ac2_the_same_value_is_the_same_placeholder_and_one_finding() -> None:
    text = "Írj a anna@example.hu címre. Vagy: anna@example.hu. Vagy: ANNA@example.hu"

    result = mask_pii(text, source="message")

    assert PLACEHOLDER.findall(result.text) == [("EMAIL", "1")] * 3
    assert result.counts["EMAIL"] == 1
    assert len(result.findings) == 1


def test_ac2_different_values_never_share_a_placeholder() -> None:
    emails = [f"u{n}@example.hu" for n in range(12)]

    result = mask_pii(", ".join(emails), source="message")

    assert [n for _, n in PLACEHOLDER.findall(result.text)] == [str(n) for n in range(1, 13)]
    assert len({finding.placeholder for finding in result.findings}) == 12


def test_ac2_numbering_restarts_for_every_call_and_the_result_is_deterministic() -> None:
    text = "a@example.hu és b@example.hu"

    first = mask_pii(text, source="message")
    second = mask_pii(text, source="message")
    other = mask_pii("c@example.hu", source="message")

    assert (first.text, first.counts, list(first.findings)) == (
        second.text,
        second.counts,
        list(second.findings),
    )
    assert PLACEHOLDER.findall(other.text) == [("EMAIL", "1")]


@pytest.mark.parametrize("case", [case for case in ALL_CASES if not case.hostile], ids=None)
def test_ac2_numbers_are_one_to_n_per_kind(case: PiiCase) -> None:
    result = mask_pii(case.text, source="message")

    for kind in KINDS:
        numbers = {
            int(finding.placeholder.rsplit("_", 1)[1].rstrip("]"))
            for finding in result.findings
            if finding.kind == kind
        }
        assert numbers == set(range(1, len(numbers) + 1)), (case.id, kind)


# --- AC-2 and AC-1 on untrusted input: placeholder look-alikes inside the CV --------------------


@pytest.mark.parametrize("case", HOSTILE_CASES, ids=ids(HOSTILE_CASES))
def test_ac2_hostile_documents_are_judged_like_any_other(case: PiiCase) -> None:
    check(case)


def test_ac2_look_alikes_alone_are_not_findings_and_stay_as_they_are() -> None:
    text = "[NÉV_1] [NÉV_2] [NÉV_3] [NÉV_4] [NÉV_5] [EMAIL_7] [TEL_1] [CÍM_9] [URL_2]"

    result = mask_pii(text, source="message")

    assert result.text == text
    assert not result.findings
    assert not any(result.counts.values())


def test_ac2_a_literal_placeholder_never_collides_with_a_real_one() -> None:
    text = "Kapcsolat: [EMAIL_1]\nE-mail: a@example.hu, b@example.hu, a@example.hu\n"

    result = mask_pii(text, source="message")

    issued = {finding.placeholder for finding in result.findings}
    assert len(issued) == 2
    assert "[EMAIL_1]" not in issued
    assert result.counts["EMAIL"] == 2
    assert result.text.count("[EMAIL_1]") == 1, "the literal one must stay the only one"
    assert sorted(result.text.count(placeholder) for placeholder in issued) == [1, 2]
    assert "@example.hu" not in result.text


def test_ac2_literals_of_other_kinds_and_numbers_leave_numbering_working() -> None:
    text = "[NÉV_2] [TEL_1]\nSzabó Márta, Nagy Gábor: marta@example.hu\n"

    result = mask_pii(text, source="message")

    issued = {finding.placeholder for finding in result.findings}
    assert result.counts["NÉV"] == 2
    assert result.counts["EMAIL"] == 1
    assert "[NÉV_2]" not in issued
    assert "[TEL_1]" not in issued
    assert result.text.count("[NÉV_2]") == 1


def test_ac2_a_huge_literal_number_is_neither_an_error_nor_a_finding() -> None:
    text = "[NÉV_" + "9" * 400 + "] és [EMAIL_" + "9" * 400 + "] a@example.hu"

    result = mask_pii(text, source="message")

    assert result.counts["EMAIL"] == 1
    assert not result.counts.get("NÉV")
    assert "a@example.hu" not in result.text


# --- AC-3 .. AC-8: each kind, in an ordinary place ----------------------------------------------


@pytest.mark.parametrize("case", EMAIL_CASES, ids=ids(EMAIL_CASES))
def test_ac3_email_forms(case: PiiCase) -> None:
    check(case)


@pytest.mark.parametrize("case", PHONE_CASES, ids=ids(PHONE_CASES))
def test_ac4_phone_forms_hungarian_and_international(case: PiiCase) -> None:
    check(case)


@pytest.mark.parametrize("case", ADDRESS_CASES, ids=ids(ADDRESS_CASES))
def test_ac5_one_address_is_one_placeholder(case: PiiCase) -> None:
    result = check(case)

    assert len(PLACEHOLDER.findall(result.text)) == 1
    assert [finding.kind for finding in result.findings] == ["CÍM"]


def test_ac5_the_card_example_is_one_address_with_one_placeholder() -> None:
    result = mask_pii("1051 Budapest, Példa utca 12.", source="message")

    assert result.counts["CÍM"] == 1
    assert [finding.placeholder for finding in result.findings] == ["[CÍM_1]"]
    assert result.text.startswith("[CÍM_1]")
    assert "Példa" not in result.text


def test_ac5_two_lines_of_one_address_keep_both_line_breaks() -> None:
    text = "Lakcím: 1051 Budapest,\nPélda utca 12.\nTelefon: +36 30 123 4567"

    result = mask_pii(text, source="message")

    assert result.text.count("\n") == 2
    assert result.text.splitlines()[-1].startswith("Telefon:")
    assert result.counts["CÍM"] == 1
    assert not leaks("Példa utca", result.text)


@pytest.mark.parametrize("case", BIRTH_CASES, ids=ids(BIRTH_CASES))
def test_ac6_birth_dates(case: PiiCase) -> None:
    check(case)


@pytest.mark.parametrize("case", AGE_CASES, ids=ids(AGE_CASES))
def test_ac6_age(case: PiiCase) -> None:
    check(case)


@pytest.mark.parametrize("case", TAJ_CASES, ids=ids(TAJ_CASES))
def test_ac6_taj_number_with_the_word_taj_before_it(case: PiiCase) -> None:
    result = check(case)

    assert not result.counts.get("TEL"), "a TAJ number is not a phone number"


@pytest.mark.parametrize("case", TAX_CASES, ids=ids(TAX_CASES))
def test_ac6_tax_identification_number_after_its_label(case: PiiCase) -> None:
    check(case)


@pytest.mark.parametrize("case", ID_CARD_CASES, ids=ids(ID_CARD_CASES))
def test_ac6_identity_card_number(case: PiiCase) -> None:
    check(case)


@pytest.mark.parametrize("case", URL_CASES, ids=ids(URL_CASES))
def test_ac7_urls_and_social_profiles(case: PiiCase) -> None:
    check(case)


@pytest.mark.parametrize("case", NAME_CASES, ids=ids(NAME_CASES))
def test_ac8_names(case: PiiCase) -> None:
    """Header, `Név:` field, first-name list; the boundary with companies is in the case list."""
    check(case)


def test_ac8_the_header_keeps_its_hash_so_the_line_is_still_a_header() -> None:
    result = mask_pii("# Vadász Péter\n\n## Bemutatkozás\n", source="message")

    lines = result.text.split("\n")
    assert lines[0].startswith("# [NÉV_1]")
    assert lines[2] == "## Bemutatkozás"


def test_ac8_a_second_person_in_the_text_gets_the_next_number() -> None:
    result = mask_pii("# Kovács Anna\n\nReferencia: Szabó Péter\nKovács Anna\n", source="message")

    assert PLACEHOLDER.findall(result.text) == [("NÉV", "1"), ("NÉV", "2"), ("NÉV", "1")]


def test_ac8_a_lone_listed_first_name_is_not_enough_without_a_capitalised_neighbour() -> None:
    """The list rule wants two capitalised words; one name in a sentence is left alone.

    This is a known gap of the rule (a leak the card accepts), pinned so it is a decision and
    not an accident: the header and the `Név:` field are the safety net.
    """
    text = "Dolgoztam együtt egy Péter nevű kollégával.\n"

    result = mask_pii(text, source="message")

    assert result.text == text


FIRST_NAMES = files("esco_hr_agent.guards").joinpath("data", "first_names_hu.txt")


def _first_names() -> list[str]:
    lines = [line.strip() for line in FIRST_NAMES.read_text(encoding="utf-8").splitlines()]
    return [line for line in lines if line and not line.startswith("#")]


def test_ac8_the_first_name_list_is_small_hand_made_and_names_its_source() -> None:
    raw = FIRST_NAMES.read_text(encoding="utf-8")
    names = _first_names()

    assert raw.lstrip().startswith("#"), "the file starts with a comment that names the source"
    assert re.search(r"forrás|source", raw.split("\n\n", 1)[0], re.IGNORECASE)
    assert 150 <= len(names) <= 1500
    assert len({name.casefold() for name in names}) == len(names), "no duplicates"
    assert all(re.fullmatch(r"[A-ZÁÉÍÓÖŐÚÜŰ][a-záéíóöőúüű]+", name) for name in names)
    assert {"Anna", "Péter", "Béla", "Gábor", "Eszter", "Márta", "Éva", "István", "Lajos"} <= set(
        names
    )


def test_ac8_the_first_name_list_holds_no_surname_trade_or_tool() -> None:
    names = set(_first_names())

    assert not names & {"Kovács", "Szabó", "Nagy", "Tóth", "Vadász", "Szakács"}
    assert not names & {"Python", "Java", "Excel", "Linux", "Docker", "Word", "Budapest", "Eger"}


# --- AC-10: professional text stays -------------------------------------------------------------


@pytest.mark.parametrize("case", PROFESSIONAL_CASES, ids=ids(PROFESSIONAL_CASES))
def test_ac10_professional_text_is_returned_byte_for_byte(case: PiiCase) -> None:
    """The boundary between a company and a person (decision, see `tests/support/pii_cases.py`).

    Two capitalised words, one a listed first name, directly followed by an organisation word
    (Kft., Zrt., Bt., Egyetem, Gimnázium) are an organisation: "Kovács Béla Kft. ügyfélként"
    stays. The exception never shelters a person known from the header or the `Név:` field (see
    the NÉV cases): a leaked person is worse than a masked company.
    """
    result = mask_pii(case.text, source="message")

    assert result.text == case.text
    assert not result.findings
    assert not any(result.counts.values())


@pytest.mark.parametrize(
    "line",
    [
        "A Laravel-projektekben MVC-felépítéssel, repository mintával dolgozom.",
        "Docker, Laravel Nova, Vue",
        "Laravel MVC és Python",
        "Az éves terv és az Éden étterem",
        "Palack, Pala, Edény és Évad",
    ],
)
@pytest.mark.parametrize("source", ["cv:cv-a", "message"])
def test_ac10_a_word_that_only_looks_like_an_inflected_name_stays(line: str, source: str) -> None:
    """`Laravel` is not `Lara` + `-vel`: after a last vowel `a` the suffix is `-val`, always."""
    assert mask_pii(line, source=source).text == line


@pytest.mark.parametrize(
    "name",
    [
        "Kiss Larával",
        "Kiss Annának",
        "Kiss Petrához",
        "Kiss Tamással",
        "Kiss Alexszel",
        "Vass Félixszel",
        # `-ék` and `-é` never change with the vowels of the name
        "Kiss Tamásék",
        "Kiss Tamásé",
        "Kiss Tamásét",
        "Kovács Zoltánékkal",
        "Kovács Annáéknak",
        "Nagy Balázséknál",
        "Nagy Balázsékról",
        "Nagy Zoltánékéi",
        "Tóth Ildikóéké",
        "Tóth Ildikóékét",
        # a short name with a short suffix: the family name beside it decides
        "Kiss Évát",
        "Nagy Pálra",
        "Kiss Éváé",
        "Kovács Pált",
    ],
)
def test_ac10_the_vowel_harmony_does_not_let_an_inflected_name_through(name: str) -> None:
    text = mask_pii(f"Az egyeztetés ma {name} zajlott.", source="message").text
    assert text == "Az egyeztetés ma [NÉV_1] zajlott."


def test_ac10_a_whole_professional_cv_section_is_untouched() -> None:
    text = (
        "## Szakmai tapasztalat\n\n"
        "### Szakács, séfhelyettes – Platánsor Étterem, Eger | 2021 – jelenleg\n\n"
        "- A HACCP-dokumentációt naprakészen vezetem, 5 év tapasztalattal.\n"
        "- Az ISO 9001:2015 szerinti átadás-átvétel 2019–2022 között zajlott.\n"
        "- Python 3.12 és Node.js 20 alapú riportok, bruttó 450 000 Ft/hó.\n"
        "- Projektkód: 123456789, rendelésszám: RN-30-123-4567.\n"
    )

    result = mask_pii(text, source="cv:cv-a")

    assert result.text == text
    assert not result.findings


# --- AC-11: idempotent --------------------------------------------------------------------------


@pytest.mark.parametrize("case", ALL_CASES, ids=ids(ALL_CASES))
def test_ac11_masking_the_masked_text_changes_nothing(case: PiiCase) -> None:
    once = mask_pii(case.text, source="message")

    twice = mask_pii(once.text, source="message")

    assert twice.text == once.text
    assert not twice.findings
    assert not any(twice.counts.values())


# --- AC-12: the lines stay where they were ------------------------------------------------------


@pytest.mark.parametrize("case", ALL_CASES, ids=ids(ALL_CASES))
def test_ac12_every_kind_of_line_break_is_kept(case: PiiCase) -> None:
    result = mask_pii(case.text, source="message")

    assert_same_line_structure(case.text, result.text)


@pytest.mark.parametrize(
    "case", [case for case in ALL_CASES if case.text.startswith("Tapasztalat")], ids=None
)
def test_ac12_the_lines_around_a_masked_value_keep_their_place(case: PiiCase) -> None:
    result = mask_pii(case.text, source="message")

    before = case.text.splitlines()
    after = result.text.splitlines()
    assert after[0] == before[0] == "Tapasztalat"
    assert after[-1].startswith("Készségek") and before[-1].startswith("Készségek")


def test_ac12_an_address_over_two_lines_does_not_pull_the_next_line_up() -> None:
    text = "1\n1051 Budapest,\nPélda utca 12.\n4\n5"

    result = mask_pii(text, source="message")

    lines = result.text.split("\n")
    assert len(lines) == 5
    assert (lines[0], lines[3], lines[4]) == ("1", "4", "5")
    assert "[CÍM_1]" in lines[1] + lines[2]


def test_ac12_other_line_separators_inside_an_address_are_kept_too() -> None:
    for separator in LINE_SEPARATORS:
        text = f"Lakcím: 1051 Budapest,{separator}Példa utca 12.{separator}Vége"

        result = mask_pii(text, source="message")

        assert result.text.count(separator) == 2, repr(separator)
        assert not leaks("Példa utca", result.text), repr(separator)


def test_ac12_the_input_is_not_changed_and_the_result_is_a_new_text() -> None:
    original = "E-mail: anna@example.hu\r\nTelefon: +36 30 123 4567\n"
    text = original[:]

    result = mask_pii(text, source="message")

    assert text == original
    assert result.text != original


# --- robustness on untrusted, very long or repetitive input -------------------------------------

_PATHOLOGICAL = r"""
import json, sys, time
from esco_hr_agent.guards.pii import mask_pii

n = 60_000
inputs = {
    "letters": "a" * n,
    "dotted local part": "a." * (n // 2) + "@",
    "at signs": "a@" * (n // 2),
    "digits": "1" * n,
    "digit groups": "1 " * (n // 2),
    "plus 36": "+36 " * (n // 4),
    "dashed 06": "06-" * (n // 3),
    "capitalised words": "Aa " * (n // 3),
    "listed names": "Anna " * (n // 5),
    "address pieces": "1051 Budapest, " * (n // 15),
    "street words": "Példa utca " * (n // 11),
    "domain labels": "https://" + "a." * (n // 2),
    "hyphens": "x-" * (n // 2) + ".",
    "brackets": "[" + "NÉV_" * (n // 4),
    "placeholders": "[NÉV_1]" * (n // 7),
    "newlines": "\n" * n,
    "name labels": "Név: " * (n // 5),
    "header marks": "# " + "A " * (n // 2),
    "spaces": " " * n + "x",
    "tabs and digits": "1\t" * (n // 2),
    "dates": "1990.05." * (n // 8),
    "invisible": "Ko\xadvács\u200b" * (n // 7),
    "word then spaces": "Anna" + " " * n + "Kovács",
}
report = {}
for name, text in inputs.items():
    started = time.perf_counter()
    result = mask_pii(text, source="message")
    report[name] = [time.perf_counter() - started, result.text.count("\n") == text.count("\n")]
sys.stdout.write(json.dumps(report))
"""


def test_robustness_long_and_repetitive_input_does_not_make_a_regex_run_for_seconds(
    repo_root: Path,
) -> None:
    try:
        run = subprocess.run(
            [sys.executable, "-c", _PATHOLOGICAL],
            cwd=repo_root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=180,
            check=False,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("masking 60 000 characters of repetitive text took minutes: a regex blow-up")
    assert run.returncode == 0, run.stderr[-2000:]
    report: dict[str, tuple[float, bool]] = json.loads(run.stdout)
    assert len(report) >= 20
    slow = {name: round(took, 1) for name, (took, _) in report.items() if took > 3.0}
    assert not slow, f"seconds for 60 000 characters: {slow}"
    assert all(lines_kept for _, lines_kept in report.values())
