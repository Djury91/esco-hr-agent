"""`job_title_in_text`: is the job title the model picked out in the user's message (AC-18)?"""

import pytest

from esco_hr_agent.graph.job_title import job_title_in_text


@pytest.mark.parametrize(
    ("job_title", "text"),
    [
        ("szakács", "Szakácsot keresek"),
        ("szakács", "Szakácsra van szükségünk az étterembe"),
        ("szakács", "szakácsokat keresünk"),
        ("szakács", "SZAKÁCSOT KERESEK"),
        ("Szakács", "szakácsot keresek"),
        ("szakács", "Keresünk „szakácsot”, azonnali kezdéssel."),
        ("pénztáros", "Két pénztárost keresünk"),
        ("szoftverfejlesztő", "szoftverfejlesztővel dolgoznánk"),
        # the stemmer cuts "pincért" to "pinc"; a plain accusative needs no stemmer
        ("pincér", "Két pincért keresünk"),
        # the adjective does not hide the job that is named as well
        ("orvos", "Orvosi rendelőbe orvost keresek"),
        # the same letters, with the accent as a separate character
        ("pék", "Pe\u0301ket keresek"),
        ("szakács", "Szakácsot keresünk egy 40 fős étterembe, főzés, beszerzés, HACCP"),
    ],
)
def test_an_inflected_form_of_the_title_is_in_the_text(job_title: str, text: str) -> None:
    assert job_title_in_text(job_title, text)


@pytest.mark.parametrize(
    ("job_title", "text"),
    [
        # the title is only the beginning of a longer, compound word
        ("pék", "pékségbe eladót keresek"),
        ("szakács", "szakácsképző iskolát keresek"),
        # an adjective made of the title names another job
        ("vezető", "vezetői asszisztenst keresek"),
        ("orvos", "orvosi asszisztenst keresek"),
        ("programozó", "programozói gépkezelőt keresünk"),
        # the model named another job than the one in the message
        ("szakács", "Pékségbe eladót keresek"),
        ("pénztáros", "Szoftverfejlesztőt keresek"),
        ("szakács", ""),
    ],
)
def test_a_title_that_is_not_in_the_text_is_not_found(job_title: str, text: str) -> None:
    assert not job_title_in_text(job_title, text)


@pytest.mark.parametrize(
    ("job_title", "text", "expected"),
    [
        # every word of the title must be in the text, not only one of them
        ("bolti eladó", "Egy boltba bolti eladót keresek", True),
        ("bolti eladó", "eladót keresek a boltba", True),
        ("bolti eladó", "eladót keresek", False),
        ("bolti eladó", "bolti dolgozót keresek", False),
    ],
)
def test_every_word_of_a_title_must_be_in_the_text(
    job_title: str, text: str, expected: bool
) -> None:
    assert job_title_in_text(job_title, text) is expected


def test_a_known_limit_a_negated_title_still_counts_as_found() -> None:
    """The check looks at words, not at the meaning; pinned, so that a change is noticed."""
    assert job_title_in_text("szakács", "Nem szakácsot, hanem pincért keresek")


@pytest.mark.parametrize("job_title", ["", "   ", "\n"])
def test_a_title_without_words_leaves_nothing_to_check(job_title: str) -> None:
    assert job_title_in_text(job_title, "Szakácsot keresek")
