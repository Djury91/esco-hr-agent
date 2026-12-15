"""`candidate_positions`: which candidate does the message name? (T-33, Q118, DESIGN 4.3).

The function reads the masked message with a closed word list and returns the 1-based positions
of the named candidates, each once, in the order of the message. It does not know how many CVs
exist: that is the `plan` node's business. The model has no say in it.

The word list of the card: a letter ("B jelölt"), an ordinal word ("a második jelölt /
önéletrajz"), a number with a full stop ("2. jelölt"), "cv-2"; inflected, without accents and
in capitals too. Words that only look like a name must give nothing.
"""

import time
import unicodedata

import pytest

from esco_hr_agent.graph.candidate_ref import candidate_positions

# --- the forms of the card --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Az interjút a B jelölttel szeretném", (2,)),
        ("a C jelöltet hívjuk be", (3,)),
        ("a D jelölt jöjjön", (4,)),
        ("az E jelöltnek írunk", (5,)),
        ("az A jelölttel kezdjük", (1,)),
        ("Interjú a B jelölthöz", (2,)),
    ],
    ids=repr,
)
def test_a_letter_before_the_word_jelolt_names_the_candidate(
    message: str, expected: tuple[int, ...]
) -> None:
    assert candidate_positions(message) == expected


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("a második jelölttel", (2,)),
        ("a második önéletrajz alapján", (2,)),
        ("az első jelölt", (1,)),
        ("a harmadik önéletrajzzal", (3,)),
        ("a negyedik jelöltet", (4,)),
        ("az ötödik jelölt", (5,)),
    ],
    ids=repr,
)
def test_an_ordinal_word_names_the_candidate(message: str, expected: tuple[int, ...]) -> None:
    assert candidate_positions(message) == expected


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("a 2. jelölttel", (2,)),
        ("Interjú a 3. jelölttel", (3,)),
        ("1. jelölt", (1,)),
        ("az 5. jelöltet", (5,)),
    ],
    ids=repr,
)
def test_a_number_with_a_full_stop_names_the_candidate(
    message: str, expected: tuple[int, ...]
) -> None:
    assert candidate_positions(message) == expected


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("a cv-2 legyen", (2,)),
        ("cv-1", (1,)),
        ("Interjút kérek: cv-3, jövő héten", (3,)),
        ("CV-2", (2,)),
    ],
    ids=repr,
)
def test_the_cv_label_names_the_candidate(message: str, expected: tuple[int, ...]) -> None:
    assert candidate_positions(message) == expected


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("a masodik jelolttel", (2,)),
        ("az elso jelolt", (1,)),
        ("a harmadik onéletrajz", (3,)),
        ("a B jelolttel", (2,)),
        ("az otodik jelolt", (5,)),
    ],
    ids=repr,
)
def test_the_words_work_without_accents(message: str, expected: tuple[int, ...]) -> None:
    assert candidate_positions(message) == expected


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("A MÁSODIK JELÖLTTEL", (2,)),
        ("AZ ELSŐ ÖNÉLETRAJZ", (1,)),
        ("A B JELÖLTTEL", (2,)),
        ("CV-2", (2,)),
        ("A 3. JELÖLTET", (3,)),
        ("A MASODIK JELOLTTEL", (2,)),
    ],
    ids=repr,
)
def test_the_words_work_in_capitals(message: str, expected: tuple[int, ...]) -> None:
    assert candidate_positions(message) == expected


# --- the letter A and the article "a" -----------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Interjú A jelölttel", (1,)),
        ("az A jelölttel", (1,)),
        ("Az A jelölttel kezdjük", (1,)),
        ("AZ A JELÖLTTEL", (1,)),
        ("az E jelölttel", (5,)),
        ("a b jelölttel", (2,)),
        ("a d jelöltet", (4,)),
        ("A jelölttel szeretnék interjút", ()),
        ("Szakácsot keresek. A jelölttel jövő héten beszélnék.", ()),
        ("Szakácsot keresek!\nA jelölttel beszélnék", ()),
        ("INTERJÚT SZERETNÉK A JELÖLTTEL", ()),
        ("az a jelölt, aki tud főzni", ()),
        ("e jelölttel", ()),
        ("A B jelölttel", (2,)),
        ("A második jelölttel", (2,)),
    ],
    ids=repr,
)
def test_the_article_is_not_the_first_candidate(message: str, expected: tuple[int, ...]) -> None:
    """ "A jelölttel" at the start of a sentence is "with the candidate": with several CVs the
    answer asks back, which is cheaper than an interview with the wrong person."""
    assert candidate_positions(message) == expected


# --- more than one name, repetition, order ----------------------------------------------------


def test_two_candidates_are_returned_in_the_order_of_the_message() -> None:
    assert candidate_positions("a C jelölt vagy az A jelölt") == (3, 1)
    assert candidate_positions("az A jelölt és a B jelölt") == (1, 2)


def test_a_candidate_named_twice_is_returned_once() -> None:
    message = "a B jelölttel, vagyis a második jelölttel, azaz cv-2 és a 2. jelölt"

    assert candidate_positions(message) == (2,)


def test_the_first_appearance_decides_the_place_of_a_repeated_name() -> None:
    assert candidate_positions("a B jelölt, a C jelölt, megint a B jelölt") == (2, 3)


def test_accents_written_as_separate_characters_are_read_too() -> None:
    """A text copied on a Mac has "o" and a combining mark for "ö"."""
    message = unicodedata.normalize("NFD", "a második jelölttel")

    assert message != "a második jelölttel"
    assert candidate_positions(message) == (2,)


def test_the_result_is_a_tuple_of_ints() -> None:
    result = candidate_positions("a B jelölttel")

    assert isinstance(result, tuple)
    assert all(type(position) is int for position in result)


# --- two names before one noun, and names that are ruled out ------------------------------------


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("a B és C jelölttel", (2, 3)),
        ("az A és B jelölttel", (1, 2)),
        ("A és B jelölttel beszélnék", (1, 2)),
        ("A, B vagy C jelölt", (1, 2, 3)),
        ("a B vagy a C jelölttel", (2, 3)),
        ("a b és a c jelölt", (2, 3)),
        ("B és A jelölttel", (2, 1)),
        ("B ÉS A JELÖLTTEL", (2, 1)),
        ("B/C jelölt", (2, 3)),
        ("az első és a második jelölttel", (1, 2)),
        ("az első vagy harmadik önéletrajz", (1, 3)),
        ("a 2. és 3. jelölt", (2, 3)),
        ("a 2., 3. jelölt", (2, 3)),
        ("a 2 és 3. jelölttel", (2, 3)),
        ("az 1-2. jelölt", (1, 2)),
        ("az 1–2. jelölttel", (1, 2)),
        ("cv-2 és cv-3", (2, 3)),
    ],
    ids=repr,
)
def test_every_name_of_a_list_is_found(message: str, expected: tuple[int, ...]) -> None:
    """One name of two would start the interview with a person the user did not choose alone."""
    assert candidate_positions(message) == expected


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Interjút kérek, de ne a B jelölttel", ()),
        ("nem a B jelölttel, hanem a C jelölttel", (3,)),
        ("a B jelölt helyett a C jelölttel", (3,)),
        ("mindenkivel, kivéve a 2. jelöltet", ()),
        ("mindenkivel a második jelölt kivételével", ()),
        ("nem az A és B jelölttel", ()),
        ("nem cv-2, hanem cv-3", (3,)),
        ("a B jelölttel, nem kedden", (2,)),
        ("a B jelölttel nem kedden, hanem szerdán", (2,)),
    ],
    ids=repr,
)
def test_a_name_that_is_ruled_out_is_not_the_candidate(
    message: str, expected: tuple[int, ...]
) -> None:
    assert candidate_positions(message) == expected


@pytest.mark.parametrize(
    "message",
    [
        "az első két jelölt",
        "az első 2 jelölt",
        "2-3 jelölt",
        "a B kategóriás és C jogosítványos jelölt",
        "az első interjú a jelölttel",
        "második, vagyis utolsó jelölt",
    ],
    ids=repr,
)
def test_a_word_between_the_name_and_the_noun_breaks_the_name(message: str) -> None:
    assert candidate_positions(message) == ()


# --- what must give nothing -------------------------------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "",
        "   ",
        "\n\t",
        "Szakácsot keresek az éttermembe",
        "Interjút szeretnék jövő héten kedden",
        "a jelölt",
        "a jelölt tapasztalata",
        "Milyen kérdéseket tegyek fel a jelöltnek?",
        "B kategóriás jogosítvány",
        "B kategóriás jogosítvánnyal rendelkező jelölt kell",
        "a 2. emeleten van az iroda",
        "a második műszakban dolgozik",
        "az első héten",
        "a harmadik emeleti iroda",
        "2 év tapasztalat",
        "B2 szintű nyelvtudás",
        "cv",
        "cv-",
        "cv-x",
        "a cv-vel kapcsolatban",
        "0. jelölt",
    ],
    ids=repr,
)
def test_words_that_only_look_like_a_name_give_nothing(message: str) -> None:
    assert candidate_positions(message) == ()


def test_a_name_inside_another_word_is_not_a_name() -> None:
    assert candidate_positions("Bjelölt") == ()
    assert candidate_positions("xcv-2y") == ()


def test_a_placeholder_of_the_masking_is_not_a_name() -> None:
    assert candidate_positions("Interjú [NÉV_1] jelölttel, [EMAIL_2] címen") == ()


# --- no state ---------------------------------------------------------------------------------


def test_the_same_message_gives_the_same_answer_every_time() -> None:
    message = "a második jelölttel"

    assert candidate_positions(message) == candidate_positions(message) == (2,)


# --- long input is linear ---------------------------------------------------------------------

_BIG = 200_000
_BUDGET_S = 5.0


@pytest.mark.parametrize(
    "message",
    [
        " " * _BIG + "a B jelölttel",
        "x" * _BIG + " a második jelölttel",
        "jelölt " * (_BIG // 7),
        "B " * (_BIG // 2),
        "cv-" * (_BIG // 3),
        "2. " * (_BIG // 3),
        "második " * (_BIG // 8),
        "a B jelölt " * (_BIG // 11),
        "B és " * (_BIG // 5) + "C jelölt",
        "A, " * (_BIG // 3) + "B jelölt",
        "́" * _BIG + "B jelölt",
    ],
    ids=[
        "spaces",
        "long-word",
        "jelolt-repeated",
        "letter-repeated",
        "cv-repeated",
        "number-repeated",
        "ordinal-repeated",
        "name-repeated",
        "list-with-words",
        "list-with-commas",
        "combining-marks",
    ],
)
def test_a_very_long_message_is_read_in_linear_time(message: str) -> None:
    started = time.perf_counter()

    result = candidate_positions(message)

    assert time.perf_counter() - started < _BUDGET_S
    assert isinstance(result, tuple)
    assert len(set(result)) == len(result)


def test_a_name_at_the_end_of_a_long_message_is_still_found() -> None:
    assert candidate_positions("x " * 50_000 + "a második jelölttel") == (2,)
