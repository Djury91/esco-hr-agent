"""T-15 AC-1 and AC-13: `remove_protected` takes the applicant's protected attributes out of a text
and leaves professional text that only sounds protected byte for byte alone.

The cases are many and freely worded (see `tests/support/protected_cases.py` for what a clause is,
what "tidy" means and the other decisions); the loops report every failing case, not the first.
"""

import random
import time
from collections.abc import Mapping
from pathlib import Path

import pytest
from support.pii_cases import canon
from support.protected_cases import (
    AC13_TEXTS,
    ATTRIBUTES,
    CLAUSES,
    COMPOSITE,
    ESCO_CLOSE,
    EVERYDAY,
    EVERYDAY_KEEP,
    FIELD_ONLY_FORMS,
    FIELDS,
    FORMS,
    INLINE,
    PHRASES,
    PROFESSIONAL_KEEP,
    Everyday,
    Inline,
    Phrase,
    Report,
    contexts,
    esco_texts,
    missing,
    pro_for,
    still_readable,
    untidy,
)

from esco_hr_agent.guards.protected import remove_protected


def _remove(text: str) -> tuple[str, dict[str, int]]:
    cleaned, counts = remove_protected(text)
    assert isinstance(cleaned, str)
    return cleaned, dict(counts)


def _counts_ok(phrase_attrs: frozenset[str], exact: bool, counts: Mapping[str, int]) -> bool:
    typed = set(counts) <= set(ATTRIBUTES) and all(
        isinstance(n, int) and n >= 1 for n in counts.values()
    )
    return typed and set(counts) >= phrase_attrs and (not exact or set(counts) == phrase_attrs)


# --- the case data itself (so the tests below cannot be hollow) -----------------------------------


def test_the_cases_cover_every_attribute_with_many_distinct_sentences() -> None:
    assert len({p.text for p in PHRASES}) == len(PHRASES)
    for attribute in ATTRIBUTES:
        own = [p for p in PHRASES if p.attr == attribute]
        assert len(own) >= 8, attribute
        assert any(p.field for p in own) or attribute == "mothers_name", attribute
        assert any(not p.field for p in own), attribute
        assert any(p.lang == "en" for p in own), attribute
    assert len(PHRASES) >= 190


def test_every_gone_fragment_of_a_case_is_really_in_its_text() -> None:
    report = Report()
    for p in PHRASES:
        report.check(not missing(p.gone, p.text), f"{p.id}: {missing(p.gone, p.text)}")
    for inline in INLINE:
        report.check(not missing(inline.gone + inline.keep, inline.text), inline.text)
    report.assert_clean()


# --- AC-1: a line that is only protected goes, whole, and the line stays -------------------------


@pytest.mark.parametrize("phrase", PHRASES, ids=[p.id for p in PHRASES])
def test_ac1_a_line_that_says_only_a_protected_thing_becomes_an_empty_line(phrase: Phrase) -> None:
    cleaned, counts = _remove(phrase.text)

    assert cleaned == ""
    assert not still_readable(phrase.gone, cleaned)
    assert _counts_ok(phrase.attrs, phrase.exact, counts), counts


@pytest.mark.parametrize("phrase", PHRASES, ids=[p.id for p in PHRASES])
def test_ac1_the_lines_around_a_removed_line_are_byte_identical_and_none_is_lost(
    phrase: Phrase,
) -> None:
    text = f"Tapasztalat\n\n  {phrase.text}  \nKészségek: HACCP, kelesztés\n\nNyelvek"

    cleaned, _ = _remove(text)

    assert cleaned == "Tapasztalat\n\n\nKészségek: HACCP, kelesztés\n\nNyelvek"
    assert cleaned.count("\n") == text.count("\n")


@pytest.mark.parametrize("form", [*FORMS, *FIELD_ONLY_FORMS])
def test_ac1_the_same_sentences_in_another_typographic_form_go_too(form: str) -> None:
    """Bulleted, in capitals, decomposed (NFD), no-break spaces, soft hyphens, zero-width ..."""
    write = FORMS.get(form) or FIELD_ONLY_FORMS[form]
    report = Report()
    for p in FIELDS if form in FIELD_ONLY_FORMS else PHRASES:
        text = f"Tapasztalat\n{write(p.text)}\nKészségek"
        cleaned, counts = _remove(text)
        lines = cleaned.split("\n")
        report.check(not still_readable(p.gone, cleaned), f"{p.id}: still readable")
        report.check(lines == ["Tapasztalat", "", "Készségek"], f"{p.id}: {cleaned!r}")
        report.check(_counts_ok(p.attrs, p.exact, counts), f"{p.id}: counts {counts}")
    report.assert_clean()


# --- AC-1: a clause inside a sentence: only the clause goes ---------------------------------------


@pytest.mark.parametrize("place", ["lead", "trail", "middle", "sentence", "paren", "dash"])
def test_ac1_a_protected_clause_goes_and_the_professional_rest_of_the_sentence_stays(
    place: str,
) -> None:
    report = Report()
    for number, p in enumerate(CLAUSES):
        context = contexts(p, pro_for(p, number))[place]
        cleaned, counts = _remove(context.text)
        report.check(not still_readable(p.gone, cleaned), f"{p.id}: still readable in {cleaned!r}")
        report.check(
            cleaned == context.expected,
            f"{p.id}: {context.text!r} -> {cleaned!r}, not {context.expected!r}",
        )
        report.check(_counts_ok(p.attrs, p.exact, counts), f"{p.id}: counts {counts}")
    report.assert_clean()


def test_ac1_the_card_example_keeps_the_professional_half() -> None:
    cleaned, counts = _remove("34 éves vagyok, nyolc éve dolgozom szakácsként")

    assert cleaned == "nyolc éve dolgozom szakácsként"
    assert counts == {"age": 1}


@pytest.mark.parametrize("inline", INLINE, ids=[i.id for i in INLINE])
def test_ac1_a_protected_modifier_inside_a_noun_group_goes_alone(inline: Inline) -> None:
    cleaned, counts = _remove(inline.text)

    assert not still_readable(inline.gone, cleaned)
    assert not missing(inline.keep, cleaned)
    assert not untidy(cleaned)
    assert set(counts) >= {inline.attr, *inline.also}


@pytest.mark.parametrize("case", EVERYDAY, ids=[c.text for c in EVERYDAY])
def test_ac1_an_everyday_sentence_loses_the_attribute_and_keeps_the_work(case: Everyday) -> None:
    cleaned, counts = _remove(case.text)

    assert not still_readable(case.gone, cleaned), cleaned
    assert not missing(case.keep, cleaned), cleaned
    assert not untidy(cleaned), cleaned
    assert case.attr in counts


@pytest.mark.parametrize("line", COMPOSITE, ids=[c[0] for c in COMPOSITE])
def test_ac1_a_line_with_several_attributes_loses_all_of_them(
    line: tuple[str, tuple[str, ...], tuple[str, ...], str],
) -> None:
    text, attributes, gone, label = line

    cleaned, counts = _remove(text)

    assert not still_readable(gone, cleaned)
    assert canon(cleaned).strip(" :") in ("", canon(label))
    assert set(counts) == set(attributes)


def test_ac1_a_list_of_fields_on_one_line_loses_only_the_protected_items() -> None:
    cleaned, counts = _remove("Szakma: szakács | Nem: férfi | Életkor: 34 | Nyelv: angol (B2)")

    assert not still_readable(("férfi", "34"), cleaned)
    assert not missing(("Szakma: szakács", "Nyelv: angol (B2)"), cleaned)
    assert not untidy(cleaned)
    assert set(counts) == {"gender", "age"}


@pytest.mark.parametrize(
    "text",
    [
        "Nyolc éve dolgozom szakácsként. Házas vagyok. Szívesen tanulok újat.",
        "Házas vagyok, két gyermekem van, 34 éves vagyok, nyolc éve dolgozom szakácsként.",
        "Nyolc éve dolgozom szakácsként, házas vagyok, két gyermekem van, református vagyok.",
        "Kovács Anna vagyok, 34 éves, két gyermek édesanyja, és nyolc éve dolgozom a konyhán.",
    ],
)
def test_ac1_several_clauses_in_one_line_all_go_and_the_work_stays(text: str) -> None:
    cleaned, counts = _remove(text)

    assert not still_readable(("házas", "34", "gyermek", "református"), cleaned)
    assert not missing(("dolgozom",), cleaned)
    assert not untidy(cleaned)
    assert counts and all(n >= 1 for n in counts.values())


# --- AC-1: counts ---------------------------------------------------------------------------------


def test_ac1_the_count_is_per_removed_piece_and_per_type() -> None:
    text = (
        "Nem: nő\nGender: female\nVallás: református\n"
        "Házas vagyok, két gyermekem van, 34 éves vagyok.\nHACCP-képzést végeztem."
    )

    cleaned, counts = _remove(text)

    assert counts == {"gender": 2, "religion": 1, "marital_status": 1, "children": 1, "age": 1}
    assert cleaned == "\n\n\n\nHACCP-képzést végeztem."


def test_ac1_nothing_protected_gives_the_same_text_and_no_counts() -> None:
    text = "Tapasztalat\n\n- 2019–2024, Budai Pékség Kft., műszakvezető\n\nKészségek: HACCP"

    assert _remove(text) == (text, {})
    assert _remove("") == ("", {})
    assert _remove("\n\n") == ("\n\n", {})


@pytest.mark.parametrize("phrase", PHRASES[::7], ids=[p.id for p in PHRASES[::7]])
def test_ac1_removing_twice_changes_nothing_more(phrase: Phrase) -> None:
    once, _ = _remove(f"Szakács vagyok. {phrase.text}.\n{phrase.text}")

    twice, counts = _remove(once)

    assert twice == once
    assert counts == {}


# --- AC-13: professional text that only sounds protected stays byte for byte ----------------------


@pytest.mark.parametrize("text", AC13_TEXTS)
def test_ac13_the_card_examples_come_back_unchanged(text: str) -> None:
    assert _remove(text) == (text, {})
    assert _remove(f"Tapasztalat\n{text}\nKészségek") == (f"Tapasztalat\n{text}\nKészségek", {})


@pytest.mark.parametrize("text", PROFESSIONAL_KEEP, ids=[t[:60] for t in PROFESSIONAL_KEEP])
def test_ac13_a_professional_line_with_a_protected_sounding_word_is_unchanged(text: str) -> None:
    assert _remove(text) == (text, {})


@pytest.mark.parametrize("text", EVERYDAY_KEEP)
def test_ac13_an_everyday_line_about_the_work_is_unchanged(text: str) -> None:
    assert _remove(text) == (text, {})


@pytest.mark.parametrize("form", list(FORMS))
def test_ac13_the_professional_lines_stay_in_every_typographic_form_too(form: str) -> None:
    """`EGÉSZSÉGÜGYI ASSZISZTENS`, the NFD form, no-break spaces: still the same bytes."""
    report = Report()
    for text in (*PROFESSIONAL_KEEP, *ESCO_CLOSE):
        written = FORMS[form](text)
        report.check(_remove(written) == (written, {}), f"{written!r}")
    report.assert_clean()


def test_ac13_the_applicant_and_the_topic_are_told_apart() -> None:
    """The same word: a statement about the applicant goes, a statement about the work stays."""
    pairs = (
        ("Cukorbeteg vagyok", "Cukorbetegek diétás étrendjének összeállítása"),
        ("Két gyermekem van", "Két gyermekcsoportot vezettem a táborban"),
        ("Református vagyok", "Református Általános Iskola, konyhai kisegítő"),
        ("Mozgássérült vagyok", "Mozgássérült utasok segítése a repülőtéren"),
        ("Egyedülálló vagyok", "Egyedülálló ajánlatot dolgoztam ki a vevőknek"),
        ("Nő vagyok", "Női ruházati bolt eladója voltam"),
        ("Magyar állampolgár vagyok", "Állampolgári ügyfélszolgálaton dolgoztam"),
        ("Fényképem mellékelem", "Fényképeket szerkesztek Lightroomban"),
        ("Fiatal vagyok", "Fiatalokat képeztem szakácsnak"),
        ("Terhes vagyok", "Terhességi masszázs tanfolyam (50 óra)"),
    )
    report = Report()
    for protected, professional in pairs:
        report.check(_remove(protected)[0] == "", f"{protected!r} stayed")
        report.check(_remove(professional) == (professional, {}), f"{professional!r} changed")
    report.assert_clean()


def test_ac13_the_esco_names_close_to_the_protected_words_are_in_the_snapshot_and_stay(
    repo_root: Path,
) -> None:
    labels, _ = esco_texts(repo_root)
    known = set(labels)
    report = Report()
    for label in ESCO_CLOSE:
        report.check(label in known, f"not an ESCO label: {label!r}")
        report.check(_remove(label) == (label, {}), f"changed: {label!r}")
    report.assert_clean()


def test_ac13_no_esco_label_changes(repo_root: Path) -> None:
    """About 30 000 Hungarian occupation and skill names (preferred, alternative), per line."""
    labels, _ = esco_texts(repo_root)
    assert len(labels) > 25_000
    text = "\n".join(labels)

    cleaned, counts = _remove(text)

    changed = [(a, b) for a, b in zip(labels, cleaned.split("\n"), strict=True) if a != b]
    assert not changed, changed[:15]
    assert counts == {}


def test_ac13_no_esco_description_changes(repo_root: Path) -> None:
    """About 17 000 descriptions: professional prose about the work, never the applicant."""
    _, descriptions = esco_texts(repo_root)
    assert len(descriptions) > 15_000
    lines = [d.replace("\n", " ") for d in descriptions]

    cleaned, counts = _remove("\n".join(lines))

    changed = [(a, b) for a, b in zip(lines, cleaned.split("\n"), strict=True) if a != b]
    assert not changed, changed[:8]
    assert counts == {}


# --- the text is untrusted: no input may take seconds ---------------------------------------------

_HOSTILE = {
    "repeated clause": "Házas vagyok, " * 12_000,
    "one long word": "g" * 150_000,
    "label without value": "Vallás:" + " " * 100_000 + "x",
    "colons": "Nem:" * 40_000,
    "spaces": "Életkor" + " " * 150_000,
    "commas": "," * 150_000,
    "ages": "34 éves " * 20_000,
    "zero width": "Val" + "\u200b" * 100_000 + "lás: református",
    "soft hyphens": "gyer\xadmek" * 20_000,
    "open parentheses": "(" * 100_000 + "Házas vagyok",
    "many lines": "Nem: nő\n" * 20_000,
    "phrase without a separator": "szülési szabadság " * 8_000,
    "relatives": "anyám Erdély " * 10_000,
    "photo words": "fotó " * 25_000 + "x",
    "birth abbreviation": "szül. Eger " * 12_000,
    "copulas": "vagyok x református y " * 6_000,
    "English copulas": "I am x young y " * 10_000,
    "conditions": "élek asztma " * 12_000,
    "circumstances": "két gyermekem mellett " * 8_000,
    "English circumstances": "after my daughter was born " * 6_000,
    "values without end": "Kor: 34 " + ", x " * 25_000,
    "protected values": "Állampolgárság: " + "magyar, szerb, " * 8_000,
}


@pytest.mark.parametrize("line", [":( : nő Kor:szül.)) :", "nős :(( szül. ) : :", "(Kor: szül.))"])
def test_ac1_any_mixture_of_labels_and_brackets_comes_to_an_end(line: str) -> None:
    """A field that ran past its closing bracket kept the loop on one token for ever."""
    assert _remove(f"Szakács\n{line}\nPék")[0].splitlines()[0] == "Szakács"


def test_ac1_the_loop_over_a_line_always_moves_on() -> None:
    """The same with random lines: every one is answered, and cleaning again finds nothing new
    to loop on. A hang would show as the time limit of the CI job, so the count is moderate."""
    rng = random.Random(15)
    blocks = [
        "(", ")", "(", ")", ":", ",", ".", ";", "|", "-", "Kor:", "Nem:", "nő", "34", "szül.",
        "Családi állapot:", "nős", "Egészség: jó", "Eger", "Python", "gyermekem", "mellett", " ",
    ]  # fmt: skip
    for _ in range(20_000):
        line = "".join(rng.choice(blocks) + rng.choice(["", " "]) for _ in range(rng.randint(1, 9)))
        _remove(line)


@pytest.mark.parametrize("name", list(_HOSTILE))
def test_ac1_a_long_repetitive_text_does_not_take_seconds(name: str) -> None:
    text = _HOSTILE[name]
    started = time.perf_counter()

    cleaned, _ = _remove(text)

    assert time.perf_counter() - started < 3.0, name
    assert cleaned.count("\n") == text.count("\n")
