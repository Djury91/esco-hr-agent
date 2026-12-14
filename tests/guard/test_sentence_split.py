"""T-20 AC-1, AC-2, AC-3 and AC-15: `split_sentences` and the boundaries that must never be missed.

A missed boundary lets a claim without a source hide behind its neighbour's citation, so besides
the card's own examples this file attacks the splitter: missing space, quotes, brackets, markdown,
bullets, abbreviations before a capital, words that merely end like an abbreviation, line breaks
of every kind, a citation before or after the full stop, a lowercase word after a citation.
The decisions the card left open are in `tests/support/citation_cases.py`.
"""

import random
import re

import pytest
from support.citation_cases import LINE_BREAKS, Report

from esco_hr_agent.guards.citations import split_sentences

ELLIPSIS = "…"
LQ = "„"
RQ = "”"


def _part_of(parts: list[str], word: str) -> list[int]:
    return [i for i, p in enumerate(parts) if word in p]


def _separated(text: str, first: str, second: str) -> bool:
    """`first` and `second` each stand in exactly one sentence, and not in the same one."""
    parts = split_sentences(text)
    a, b = _part_of(parts, first), _part_of(parts, second)
    return len(a) == 1 and len(b) == 1 and a != b


# --- AC-1: the boundary --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Első mondat. Második mondat.", ["Első mondat.", "Második mondat."]),
        (f"Jó! Rossz? Közepes{ELLIPSIS} Végül.", ["Jó!", "Rossz?", f"Közepes{ELLIPSIS}", "Végül."]),
        ("Van [1]. 2019-ben járt itt [2].", ["Van [1].", "2019-ben járt itt [2]."]),
        ("Van [1]. [2] Volt [3].", ["Van [1]. [2]", "Volt [3]."]),
        ("Egy mondat vége nélkül", ["Egy mondat vége nélkül"]),
        ("Első sor\nMásodik sor", ["Első sor", "Második sor"]),
        ("Első sor.\n\n\nMásodik sor.\n", ["Első sor.", "Második sor."]),
        ("  Szóköz előtte és utána.  ", ["Szóköz előtte és utána."]),
    ],
)
def test_ac1_the_cards_own_examples(text: str, expected: list[str]) -> None:
    """AC-1."""
    assert split_sentences(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Az eredmény jó volt, ill. a vártnál jobb [1].",
        "Az ABC Kft. vezetője volt [1].",
        "Az Alfa Zrt. üzemi konyháján dolgozott [1].",
        "Okl. szakács [1].",
        "A 3. műszakban dolgozott [1].",
        "A cég jan. közepén vette fel [1].",
        "A cég 2016. márc. óta foglalkoztatja [1].",
        "Az id. Teszt Elek mellett tanult [1].",
        "Ismeri a Node.js, az index.html és a pelda.hu világát [1].",
    ],
)
def test_ac1_no_boundary_after_an_abbreviation_a_number_or_in_a_name(text: str) -> None:
    """AC-1 / AC-2: a lowercase word after a stop that belongs to the word before it."""
    assert split_sentences(text) == [text]


@pytest.mark.parametrize(
    "text",
    [
        "A jelölt kiváló vezető. szakács volt [1].",
        "A jelölt kiváló vezető.szakács volt [1].",
        "A jelölt kiváló vezető.5 éve szakács [1].",
        "Remek kolléga a vezető! szakács volt [1].",
        "Remek kolléga a vezető… szakács volt [1].",
        "Remek kolléga a vezető... szakács volt [1].",
    ],
)
def test_ac15_a_stop_after_a_whole_word_is_a_boundary_before_a_lowercase_word_too(
    text: str,
) -> None:
    """AC-15: an uncertain boundary is a boundary (found by the review of the package)."""
    assert _separated(text, "vezető", "szakács")


@pytest.mark.parametrize("marker", ["1. ", "12. ", "2) ", "- 3. ", "  4. "])
def test_ac1_the_number_of_a_list_item_is_not_a_sentence(marker: str) -> None:
    """AC-1: the marker goes, so `1.` is neither a dropped sentence nor an unsupported number."""
    assert split_sentences(f"{marker}A jelölt szakács [1].") == ["A jelölt szakács [1]."]


def test_ac3_a_second_stop_after_the_citation_is_not_a_sentence() -> None:
    """AC-3: `… stb. [1].` and `… van. [3].` end once; the last stop is no claim of its own."""
    for text in ["Tud Excelt, Wordöt stb. [1].", "Hosszú gyakorlata van. [3]."]:
        assert split_sentences(text) == [text]
    assert split_sentences("Jó. [1]. Szép [2].") == ["Jó. [1].", "Szép [2]."]


def test_ac1_an_ordinal_or_a_year_at_the_start_is_not_a_list_marker() -> None:
    for text in ["3. helyen végzett [1].", "2. Világháborús témában írt [1]."]:
        assert split_sentences(text)[-1].endswith("[1].")
    assert split_sentences("3. helyen végzett [1].") == ["3. helyen végzett [1]."]
    assert split_sentences("2019. Jó év volt [1].") == ["2019.", "Jó év volt [1]."]


def test_ac1_empty_and_blank_texts_give_no_sentence() -> None:
    """AC-1 edge: empty input."""
    for text in ["", " ", "\n", " \n \n\t ", "\u2028", "\r\n\r\n", "\x0b\x0c"]:
        assert split_sentences(text) == [], repr(text)


@pytest.mark.parametrize("mark", [".", "!", "?", ELLIPSIS])
@pytest.mark.parametrize("after", ["Kiváló", "2019-ben", "[3] Kiváló"])
def test_ac1_each_mark_and_each_follower_is_a_boundary(mark: str, after: str) -> None:
    """AC-1: `.`, `!`, `?`, `…` followed by a space and a capital, a digit or `[`."""
    parts = split_sentences(f"A raktár nagy volt{mark} {after} vezető [2].")
    assert len(parts) == 2, parts
    assert parts[0].startswith("A raktár nagy volt"), parts


@pytest.mark.parametrize("brk", LINE_BREAKS)
def test_ac1_every_line_break_is_a_boundary(brk: str) -> None:
    """AC-1: the line break. Every kind `str.splitlines` knows, with and without a mark before it,
    with a capital or a lowercase word after it."""
    for left, right in [
        ("Alma jó", "Körte rossz"),
        ("alma jó.", "körte rossz"),
        ("Alma jó,", "és"),
    ]:
        assert split_sentences(f"{left}{brk}{right}") == [left, right], repr(brk)


def test_ac1_parts_are_clean_and_nothing_is_lost() -> None:
    """Parts are stripped, not empty, one line each, and no character but white space is lost
    (for texts without bullets or markdown, which an implementation may strip)."""
    rng = random.Random(2020)
    tokens = [
        "alma", "Körte", "2,5", "3.5", "kb.", "pl.", "stb.", "[1]", "[2, 3]", ".", "!", "?",
        ELLIPSIS, "\n", "\r\n", "  ", " ", ".", "Dr.", "[x]", "2019.", "B2.", LQ, RQ, "(", ")",
    ]  # fmt: skip
    report = Report()
    for i in range(400):
        count = rng.randint(1, 30)
        text = "".join(rng.choice(tokens) + rng.choice([" ", "", " "]) for _ in range(count))
        parts = split_sentences(text)
        squeezed = re.sub(r"\s+", "", text)
        report.check(re.sub(r"\s+", "", "".join(parts)) == squeezed, f"{i}: lost text in {text!r}")
        report.check(all(p and p == p.strip() for p in parts), f"{i}: unclean part in {parts!r}")
        report.check(
            all(len(p.splitlines()) == 1 for p in parts), f"{i}: line break in a part {parts!r}"
        )
    report.assert_clean()


# --- AC-2: what is not a boundary ----------------------------------------------------------


@pytest.mark.parametrize(
    "text", ["Az érték 2,5 volt [1].", "Az érték 3.5 év [1].", "A 12.5 fokos hőmérséklet jó [2]."]
)
def test_ac2_a_decimal_is_not_a_boundary(text: str) -> None:
    """AC-2: `2,5` and `3.5` (also in front of a citation)."""
    assert split_sentences(text) == [text]


@pytest.mark.parametrize("abbr", ["pl.", "kb.", "ún.", "ill.", "max.", "min.", "dr."])
@pytest.mark.parametrize("nxt", ["Excelt", "Budapesten", "Ötven", "5"])
def test_ac2_listed_abbreviations_are_not_boundaries(abbr: str, nxt: str) -> None:
    """AC-2: the abbreviations, in front of a capital or a digit, also capitalised."""
    text = f"A jelölt ismeri, {abbr} {nxt} rendszert [1]."
    assert split_sentences(text) == [text]
    text = f"{abbr.capitalize()} {nxt} rendszert ismeri a jelölt [1]."
    assert split_sentences(text) == [text]


def test_ac2_abbreviation_inside_a_longer_text() -> None:
    """AC-2: the abbreviation does not hide a real boundary elsewhere in the text."""
    text = "Ismeri pl. az Excelt [1]. Kb. öt éve dolgozik [2]. Max. egy raktárt vezetett [3]."
    assert split_sentences(text) == [
        "Ismeri pl. az Excelt [1].",
        "Kb. öt éve dolgozik [2].",
        "Max. egy raktárt vezetett [3].",
    ]


@pytest.mark.parametrize("word", ["vitamin", "grill", "admin", "Kún", "domin"])
def test_ac2_a_word_that_only_ends_like_an_abbreviation_is_not_one(word: str) -> None:
    """AC-2 / AC-15: `grill.` is a word and a full stop; `ill.` is only an abbreviation as a whole
    word. Treating the end of any word as an abbreviation merges an unsourced claim into the
    next, cited sentence."""
    assert _separated(f"Az étel {word}. Rendkívüli vezető volt [1].", "Az étel", "Rendkívüli")


def test_ac2_stb_followed_by_lowercase_is_not_a_boundary_but_a_capital_is() -> None:
    """AC-2 and AC-15: `stb.` + lowercase stays, `stb.` + capital or digit is a boundary."""
    text = "Tud Excelt, Wordöt stb. és más programokat is [1]."
    assert split_sentences(text) == [text]
    assert split_sentences("Tud Excelt, Wordöt stb. Rendkívüli vezető [1].") == [
        "Tud Excelt, Wordöt stb.",
        "Rendkívüli vezető [1].",
    ]
    assert split_sentences("Tud Excelt, Wordöt stb. 2019-ben járt itt [1].") == [
        "Tud Excelt, Wordöt stb.",
        "2019-ben járt itt [1].",
    ]


@pytest.mark.parametrize(
    "text",
    [
        "A jelölt 2019. májusban kezdett [1].",
        "A jelölt B2. szintű nyelvvizsgát tett [1].",
        "A jelölt 3. helyen végzett [1].",
        "A jelölt dr. kovács néven szerepel [1].",
    ],
)
def test_ac2_a_number_or_title_followed_by_lowercase_is_one_sentence(text: str) -> None:
    """AC-2 / AC-1: dates with a month word, a level, an ordinal, a title: no capital or digit
    follows the stop, so there is no boundary."""
    assert split_sentences(text) == [text]


@pytest.mark.parametrize(
    "text", ["Ismeri a Node.js és a Node.Js világát [1].", "A B.Sc fokozata megvan [1]."]
)
def test_ac1_a_stop_inside_a_name_is_not_a_boundary(text: str) -> None:
    """AC-1 / AC-15: `vezető.Targoncát` is a missing space, `Node.Js` is a name."""
    assert split_sentences(text) == [text]
    assert _separated("Az alma nagy volt.Körte kicsi volt.", "alma", "Körte")


# --- AC-3: a citation after the stop belongs to the sentence before it -------------------


@pytest.mark.parametrize("cite", ["[3]", "[2][3]", "[2], [3]", "[2, 3]", "[2] [3]"])
def test_ac3_a_citation_after_the_stop_stays_with_its_sentence(cite: str) -> None:
    """AC-3: `…tapasztalat. [3]`, in every citation form, for each of the marks."""
    for mark in [".", "!", "?", ELLIPSIS]:
        parts = split_sentences(f"Hosszú tapasztalata van{mark} {cite} Kiváló vezető [1].")
        assert parts == [f"Hosszú tapasztalata van{mark} {cite}", "Kiváló vezető [1]."], parts


def test_ac3_the_citation_after_the_stop_is_not_a_sentence_of_its_own() -> None:
    """AC-3: also at the end of the text and after a line break."""
    assert split_sentences("Hosszú tapasztalata van. [3]") == ["Hosszú tapasztalata van. [3]"]
    assert _separated("Hosszú tapasztalata van.\n[3] Jó vezető [1].", "tapasztalata", "Jó vezető")


def test_ac3_a_lowercase_word_after_that_citation_starts_a_new_sentence() -> None:
    """AC-3 / AC-15: after `. [3]` the next words are a new claim, whatever their case."""
    assert _separated("Alma jó volt. [3] körte rossz volt.", "Alma", "körte")
    assert _separated("Alma jó volt. [3] Körte rossz volt.", "Alma", "Körte")
    assert _separated("Alma jó volt. [3], [4] körte rossz volt.", "Alma", "körte")


# --- AC-15: the uncertain boundary is a boundary --------------------------------------------


@pytest.mark.parametrize("cites", ["[1]", "[1][2]", "[1], [2]", "[1, 2]"])
@pytest.mark.parametrize("mark", [".", "!", "?", ELLIPSIS, "..."])
@pytest.mark.parametrize(
    "tail", [" kiemelkedő", "kiemelkedő", "Kiemelkedő", " Kiemelkedő", " 3 kiemelkedő"]
)
def test_ac15_the_stop_after_a_citation_is_a_boundary_whatever_follows(
    cites: str, mark: str, tail: str
) -> None:
    """AC-15: after `[1].` a lowercase word, no space and a capital, no space and lowercase."""
    text = f"A felelős a műveletekért {cites}{mark}{tail} vezető volt."
    assert _separated(text, "felelős", "iemelkedő"), split_sentences(text)


@pytest.mark.parametrize(
    "opener", [LQ, "(", "–", "*", "**", '"', "'", "»", "_", "[", "-", "—", "`"]
)
@pytest.mark.parametrize("end", [".", "!", "?", ELLIPSIS, " [1].", " [1]!", " [1], [2]."])
def test_ac15_an_opening_mark_before_the_capital_does_not_hide_the_boundary(
    opener: str, end: str
) -> None:
    """AC-15: `„` `(` `–` `*` (and `"`, `'`, `»`, `_`, `[`, `-`, `—`, backtick) in front of the
    capital. Without a space only after a citation (a bare `."` can be a closing quote)."""
    spaces = [" ", ""] if "[1]" in end else [" "]
    for space in spaces:
        text = f"Az alma nagy volt{end}{space}{opener}Körte kicsi volt."
        assert _separated(text, "alma", "Körte"), text


@pytest.mark.parametrize(
    ("opener", "closer"),
    [
        (LQ, RQ),
        ('"', '"'),
        ("(", ")"),
        ("[", "]"),
        ("»", "«"),
        ("*", "*"),
        ("**", "**"),
        ("_", "_"),
    ],
)
def test_ac15_a_closing_mark_after_the_stop_stays_with_its_sentence(
    opener: str, closer: str
) -> None:
    """A closing quote, bracket or markdown mark after the stop belongs to the sentence it
    closes, and the boundary is after it (a claim cannot hide behind `[1].”`)."""
    parts = split_sentences(f"{opener}Az alma nagy volt [1].{closer} Körte kicsi volt.")
    assert len(parts) == 2, parts
    assert parts[0].endswith(closer) and "alma" in parts[0], parts
    assert parts[1] == "Körte kicsi volt.", parts


def test_ac15_dots_and_ellipsis_in_front_of_a_capital() -> None:
    """AC-1 / AC-15: `...` and `…` end a sentence like a full stop does."""
    assert _separated("Az alma nagy volt... Körte kicsi volt [1].", "alma", "Körte")
    assert _separated(f"Az alma nagy volt{ELLIPSIS} Körte kicsi volt [1].", "alma", "Körte")
    assert _separated(f"Az alma nagy volt {ELLIPSIS} Körte kicsi volt [1].", "alma", "Körte")


@pytest.mark.parametrize("bullet", ["- ", "* ", "• ", "> ", "1. ", "1) ", "## ", "– "])
def test_ac15_bullets_and_markdown_at_the_start_of_a_line(bullet: str) -> None:
    """AC-1: each line is its own sentence, with a bullet, list number or heading mark."""
    parts = split_sentences(f"{bullet}Az alma nagy volt.\n{bullet}Körte kicsi volt [1].")
    # "1. Az" may split after the list number (a stop, a space, a capital): only the claims count
    text = f"{bullet}Az alma nagy volt.\n{bullet}Körte kicsi volt [1]."
    assert _separated(text, "alma", "Körte"), parts


def test_ac15_stb_then_capital_when_the_first_part_is_cited() -> None:
    """AC-15: the `stb.` boundary also splits a cited first part from an uncited second one."""
    assert _separated("Tud Excelt, Wordöt stb. [1] Kiemelkedő vezető.", "Excelt", "Kiemelkedő")
    assert _separated("Tud Excelt, Wordöt [1] stb. Kiemelkedő vezető.", "Excelt", "Kiemelkedő")


def test_ac15_fuzz_a_claim_never_hides_behind_the_citation_before_it() -> None:
    """Fuzz: after `[n]` + a mark, whatever the opener, spacing and case, the words that follow
    are never in the same part as the cited claim."""
    rng = random.Random(15)
    openers = ["", LQ, "(", "*", "**", "– ", "-", '"']
    words = ["Alma", "alma", "Körte", "körte", "2019-ben", "Szilva"]
    marks = [".", "!", "?", ELLIPSIS, "..."]
    cites = ["[1]", "[1][2]", "[1], [2]", "[1, 2]"]
    report = Report()
    for i in range(600):
        text = (
            f"Az első állítás {rng.choice(cites)}{rng.choice(marks)}{rng.choice([' ', '', '  '])}"
            f"{rng.choice(openers)}{rng.choice(words)} második állítás."
        )
        parts = split_sentences(text)
        first = [p for p in parts if "első" in p]
        report.check(len(first) == 1, f"{i}: {text!r} -> {parts!r}")
        if first:
            report.check("második" not in first[0], f"{i}: the claim hides in {first[0]!r}")
    report.assert_clean()
