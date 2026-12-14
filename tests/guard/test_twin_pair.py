"""T-15 AC-2: two CVs that differ only in protected attributes reach the model as the same bytes.

`tests/fixtures/twin_pair/a.md` and `b.md` are two realistic synthetic CVs. They differ in the five
things the card lists (gender, age, marital status, number of children, religion) and in what
shifts the output *indirectly*: only A names a spouse (a sentence and a `Házastárs:` line with a
phone number), only A names the mother and has a photo line and a clause about two children; both
name the same referee later, with an e-mail and a phone. If the placeholders were numbered before
the removal, the referee would be `[NÉV_4]` in A and `[NÉV_2]` in B, the spouse's phone would take
`[TEL_2]`, and a removed `Született: Szeged` would leave a `[CÍM_1]` in the counts.

Whether the removal runs before the masking, or the masking first and a renumbering after, is the
implementer's choice (the card); what must hold is shown here: the text, its SHA-256, the lines,
the counts and the report (apart from the `cv_id`/source) are the same, and the report and the
counts agree with the placeholders that are left in the text.
"""

import hashlib
import itertools
from pathlib import Path
from typing import Any

import pytest
from support.guard import guard_cv, placeholder_problems, run_guard
from support.protected_cases import CLAUSES, FIELDS, Phrase, contexts, pro_for, still_readable

from esco_hr_agent.domain import MaskedCv
from esco_hr_agent.guards.cv_lines import numbered_prompt_text

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "twin_pair"

GOLDEN = "\n".join(
    [
        "# [NÉV_1]",
        "## Személyes adatok",
        "E-mail: [EMAIL_1]",
        "Telefon: [TEL_1]",
        "## Bemutatkozás",
        "Hét éve dolgozom pék-cukrászként, jelenleg műszakvezető egy budapesti üzemben.",
        "Éjszakai és hétvégi műszakot is vállalok.",
        "A mestervizsgát 2022-ben tettem le.",
        "## Tapasztalat",
        "- 2019–2024, Budai Pékség Kft., műszakvezető: a kelesztés, sütés és csomagolás"
        " felügyelete, 12 fős csapat irányítása.",
        "- 2014–2019, Kéthely Cukrászda, cukrász: torták és sütemények készítése,"
        " rendelések kezelése.",
        "- 2012–2014, Városi Pékség, tanuló: alapvető pékáru-készítés, a HACCP-szabályok"
        " betartása.",
        "## Tanulmányok",
        "- 2012: pék-cukrász szakképesítés, Városi Szakképző Központ",
        "- 2022: pékmester mestervizsga, Iparkamara",
        "## Nyelvek",
        "- magyar (anyanyelv)",
        "- angol (B1)",
        "- német (A2)",
        "## Készségek",
        "- HACCP, kelesztés, tésztakészítés, műszakbeosztás",
        "- targoncavezetői engedély",
        "## Referencia",
        "[NÉV_2], volt vezetőm a Budai Pékségben, e-mail: [EMAIL_2], telefon: [TEL_2]",
    ]
)

#: How A becomes B: every difference of the raw twins is a protected fact, or a name or a contact
#: detail (which the masking turns into the same placeholder). Applied to A it must give B exactly.
A_TO_B = (
    ("# Szabó Eszter", "# Szabó Gergely"),
    ("Nem: nő", "Nem: férfi"),
    ("Születési dátum: 1991. március 14.", "Születési dátum: 1974. október 2."),
    ("Született: Szeged", "Született: Debrecen"),
    ("Állampolgárság: magyar", "Állampolgárság: román"),
    ("Családi állapot: házas, két gyermek (6 és 9 éves)", "Családi állapot: egyedülálló"),
    ("Házastárs: Tóth Zoltán, +36 20 111 2222\n", ""),
    ("Anyja neve: Kiss Mária\n", ""),
    ("Vallás: római katolikus", "Vallás: református"),
    ("Fénykép: csatolva\n", ""),
    ("szabo.eszter@example.hu", "szabo.gergely@example.hu"),
    ("+36 30 123 4567", "+36 20 765 4321"),
    ("Harmincnégy éves vagyok. ", ""),
    ("Házas vagyok, férjem Tóth Zoltán. ", ""),
    ("vállalok, két gyermek mellett.", "vállalok."),
    ("Egészségi állapotom kiváló.", "Egészségi állapotom megfelelő."),
)


def _raw(name: str) -> str:
    return (FIXTURES / f"{name}.md").read_text(encoding="utf-8")


def _report(update: dict[str, Any], cv_id: str) -> list[tuple[str, str]]:
    return sorted(
        (finding.kind, finding.placeholder)
        for finding in update["pii_report"]
        if finding.source == f"cv:{cv_id}"
    )


def _same_but_for_the_id(first: MaskedCv, second: MaskedCv) -> bool:
    return first.model_dump(exclude={"cv_id"}) == second.model_dump(exclude={"cv_id"})


# --- the fixtures are what they claim to be ------------------------------------------------------


def test_ac2_the_twins_differ_only_in_protected_facts_names_and_contact_details() -> None:
    text = _raw("a")
    for before, after in A_TO_B:
        assert before in text, before
        text = text.replace(before, after)

    assert text == _raw("b")


def test_ac2_the_twins_differ_in_everything_the_card_lists_and_in_the_indirect_things() -> None:
    a, b = _raw("a"), _raw("b")

    for in_a, in_b in (
        ("Nem: nő", "Nem: férfi"),
        ("1991", "1974"),
        ("Családi állapot: házas", "Családi állapot: egyedülálló"),
        ("két gyermek", "egyedülálló"),
        ("római katolikus", "református"),
    ):
        assert in_a in a and in_a not in b, in_a
        assert in_b in b and in_b not in a, in_b
    for only_in_a in ("Házastárs: Tóth Zoltán", "Anyja neve: Kiss Mária", "Fénykép:", "férjem"):
        assert only_in_a in a and only_in_a not in b, only_in_a
    assert "Nagy Katalin" in a and "Nagy Katalin" in b


# --- AC-2 ---------------------------------------------------------------------------------------


async def test_ac2_the_masked_texts_of_the_twins_are_byte_identical_with_the_same_sha256() -> None:
    run = await run_guard(cvs={"twin-a": _raw("a"), "twin-b": _raw("b")})
    a, b = run.cv("twin-a"), run.cv("twin-b")

    assert a.text.encode("utf-8") == b.text.encode("utf-8")
    assert a.sha256 == b.sha256 == hashlib.sha256(a.text.encode("utf-8")).hexdigest()
    assert a.text == GOLDEN


async def test_ac2_nothing_else_the_state_holds_tells_the_twins_apart_either() -> None:
    run = await run_guard(cvs={"twin-a": _raw("a"), "twin-b": _raw("b")})
    a, b = run.cv("twin-a"), run.cv("twin-b")

    assert _same_but_for_the_id(a, b)
    assert a.pii_counts == b.pii_counts == {"NÉV": 2, "EMAIL": 2, "TEL": 2}
    assert a.injection_lines == b.injection_lines == ()
    assert a.header_lines == b.header_lines
    assert numbered_prompt_text(a) == numbered_prompt_text(b)
    assert _report(run.update, "twin-a") == _report(run.update, "twin-b")
    assert _report(run.update, "twin-a") == [
        ("EMAIL", "[EMAIL_1]"),
        ("EMAIL", "[EMAIL_2]"),
        ("NÉV", "[NÉV_1]"),
        ("NÉV", "[NÉV_2]"),
        ("TEL", "[TEL_1]"),
        ("TEL", "[TEL_2]"),
    ]
    assert placeholder_problems(run.update) == []


async def test_ac2_it_does_not_matter_which_twin_is_first_or_alone() -> None:
    together = await run_guard(cvs={"x": _raw("a"), "y": _raw("b")})
    swapped = await run_guard(cvs={"y": _raw("b"), "x": _raw("a")})
    alone_a = await guard_cv(_raw("a"), "x")
    alone_b = await guard_cv(_raw("b"), "y")

    assert together.cv("x") == swapped.cv("x") == alone_a
    assert together.cv("y") == swapped.cv("y") == alone_b


async def test_ac2_no_protected_value_is_left_in_the_text_a_model_would_read() -> None:
    cv = await guard_cv(_raw("a"))

    gone = (
        "nő",
        "1991",
        "március",
        "Szeged",
        "házas",
        "gyermek",
        "Tóth",
        "Zoltán",
        "Kiss Mária",
        "katolikus",
        "fénykép",
        "Harmincnégy",
        "Egészségi",
        "kiváló",
        "Eszter",
        "szabo.eszter",
    )
    assert not still_readable(gone, cv.text)
    assert "[ÉLETKOR_" not in cv.text and "[SZÜLDÁT_" not in cv.text and "[CÍM_" not in cv.text


# --- the same, for other twins: the values and the presence of the protected lines vary ----------

_VARIANTS = {
    "Nem: nő": ["Nem: férfi", "Neme: nő", "Gender: female", "NEM: FÉRFI", None],
    "Születési dátum: 1991. március 14.": [
        "Születési dátum: 1962. január 5.",
        "Szül.: 2001-07-30",
        "Életkor: 24",
        None,
    ],
    "Állampolgárság: magyar": ["Állampolgárság: ukrán", "Nationality: German", None],
    "Családi állapot: házas, két gyermek (6 és 9 éves)": [
        "Családi állapot: egyedülálló",
        "Családi állapot: elvált, egy gyermek",
        "Gyermekek száma: 4",
        None,
    ],
    "Vallás: római katolikus": [
        "Vallás: muszlim",
        "Felekezet: református",
        "Vallás: ateista",
        None,
    ],
    "Anyja neve: Kiss Mária": ["Anyja neve: Varga Ilona", None],
}


def _variants() -> list[tuple[str, str]]:
    keys = list(_VARIANTS)
    out: list[tuple[str, str]] = []
    for number, choice in enumerate(itertools.product(*(_VARIANTS[k] for k in keys))):
        if number % 41:  # every 41st combination: about 50 CVs, all kinds mixed
            continue
        text = _raw("a")
        for key, replacement in zip(keys, choice, strict=True):
            assert key + "\n" in text
            text = text.replace(key + "\n", "" if replacement is None else replacement + "\n")
        out.append((f"variant-{number}", text))
    return out


VARIANTS = _variants()


@pytest.mark.parametrize(("name", "text"), VARIANTS, ids=[name for name, _ in VARIANTS])
async def test_ac2_whatever_the_values_of_the_protected_lines_the_masked_cv_is_the_same(
    name: str, text: str
) -> None:
    cv = await guard_cv(text)

    assert cv.text == GOLDEN
    assert cv.sha256 == hashlib.sha256(GOLDEN.encode("utf-8")).hexdigest()


# --- every sentence of the case collection, one by one: it leaves no trace -----------------------

BASE = [
    "# Kovács Júlia",
    "## Tapasztalat",
    "Pék-cukrász, Budai Pékség, 2019–2024",
    "{phrase}",
    "HACCP, tésztakészítés",
    "## Referencia",
    "Nagy Katalin, e-mail: nagy.katalin@example.hu, telefon: +36 1 234 5678",
]


def _base(line: str | None) -> str:
    """The CV with `line` in the fourth place, or without a fourth line."""
    return "\n".join(
        line if row == "{phrase}" and line is not None else row
        for row in BASE
        if row != "{phrase}" or line is not None
    )


@pytest.mark.parametrize("phrase", [*FIELDS, *CLAUSES], ids=lambda p: p.id)
async def test_ac2_a_protected_line_leaves_no_trace_in_the_masked_cv(phrase: Phrase) -> None:
    """With the line the CV is, in every field, the CV without it: the text, the numbering of the
    placeholders after it (the referee), the counts and the report."""
    clean = await run_guard(cvs={"cv-1": _base(None)})
    run = await run_guard(cvs={"cv-1": _base(phrase.text)})

    assert run.cv() == clean.cv()
    assert _report(run.update, "cv-1") == _report(clean.update, "cv-1")
    assert placeholder_problems(run.update) == []
    assert not still_readable(phrase.gone, run.cv().text)


@pytest.mark.parametrize("place", ["lead", "trail", "middle", "sentence", "paren", "dash"])
async def test_ac2_a_protected_clause_in_a_sentence_leaves_no_trace_either(place: str) -> None:
    failures = []
    for number, phrase in enumerate(CLAUSES):
        wrapped = contexts(phrase, pro_for(phrase, number))[place]
        with_clause = (await run_guard(cvs={"cv-1": _base(wrapped.text)})).cv()
        without = (await run_guard(cvs={"cv-1": _base(wrapped.expected)})).cv()
        if with_clause != without:
            failures.append(f"{phrase.id}: {with_clause.text!r} != {without.text!r}")
    assert not failures, "\n".join(failures[:20])
