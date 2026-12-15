"""T-45 AC-2: the job texts are made of templates and ESCO descriptions, not of the eval set."""

import random
import re
import unicodedata
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml

from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.loadtest import jobtexts
from esco_hr_agent.loadtest.jobtexts import BUILT_IN_SEEDS, OccupationSeed, job_text

EVAL_QUESTIONS = Path(__file__).resolve().parents[2] / "eval" / "questions.hu.yaml"
MIN_LINE = 20
RUN_WORDS = 7


def _squeeze(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def _pieces(text: str) -> Iterator[str]:
    """The lines and the sentences of a text that are long enough to be a copy."""
    for line in text.splitlines():
        for piece in (line, *re.split(r"(?<=[.!?])\s+", line)):
            if len(piece.strip()) >= MIN_LINE:
                yield _squeeze(piece)


def _runs(text: str) -> set[tuple[str, ...]]:
    words = re.findall(r"\w+", _squeeze(text))
    return {tuple(words[i : i + RUN_WORDS]) for i in range(len(words) - RUN_WORDS + 1)}


def _eval_messages() -> list[str]:
    entries = yaml.safe_load(EVAL_QUESTIONS.read_text(encoding="utf-8"))
    return [str(entry["message"]) for entry in entries]


def _generated(count: int = 300) -> list[str]:
    rng = random.Random(7)
    return [job_text(rng.choice(BUILT_IN_SEEDS), rng) for _ in range(count)]


def test_no_generated_text_shares_a_line_or_a_sentence_with_an_eval_message() -> None:
    messages = _eval_messages()
    assert len(messages) >= 10
    eval_pieces = {piece for message in messages for piece in _pieces(message)}
    assert len(eval_pieces) >= 20

    shared = {piece for text in _generated() for piece in _pieces(text)} & eval_pieces

    assert shared == set()


def test_no_generated_text_shares_seven_words_in_a_row_with_an_eval_message() -> None:
    eval_runs = set().union(*(_runs(message) for message in _eval_messages()))

    generated = set().union(*(_runs(text) for text in _generated()))

    assert generated & eval_runs == set()


def test_the_leak_check_sees_a_copied_sentence() -> None:
    message = _eval_messages()[0]
    sentence = next(piece for piece in _pieces(message))

    assert sentence in {piece for text in [message] for piece in _pieces(text)}
    assert sentence in set(_pieces("Egyéb szöveg.\n" + sentence.upper()))


def test_a_text_holds_the_title_and_the_description_of_its_seed() -> None:
    seed = OccupationSeed("kisjátékos címke", "Ez egy kitalált leírás, amely egyedi.")

    text = job_text(seed, random.Random(1))

    assert "kisjátékos címke" in text
    assert "Ez egy kitalált leírás, amely egyedi." in text


def test_the_same_random_source_gives_the_same_text() -> None:
    assert job_text(BUILT_IN_SEEDS[0], random.Random(5)) == job_text(
        BUILT_IN_SEEDS[0], random.Random(5)
    )


def test_the_templates_vary_and_use_every_seed() -> None:
    texts = {job_text(BUILT_IN_SEEDS[0], random.Random(n)) for n in range(40)}

    assert len(texts) >= 4
    assert len({seed.label for seed in BUILT_IN_SEEDS}) == len(BUILT_IN_SEEDS) >= 10
    assert all(seed.description.strip() for seed in BUILT_IN_SEEDS)


def test_the_seeds_of_a_catalogue_are_its_hungarian_occupations(
    esco_catalogue: Catalogue,
) -> None:
    seeds = jobtexts.occupation_seeds(esco_catalogue, limit=3)

    assert 1 <= len(seeds) <= 3
    assert all(seed.label and seed.description for seed in seeds)
    assert seeds == jobtexts.occupation_seeds(esco_catalogue, limit=3)


def test_a_description_is_cut_to_whole_sentences_within_the_limit() -> None:
    first = "Az első mondat rövid."
    long = "Egy " + "nagyon " * 60 + "hosszú mondat."

    assert jobtexts._short(f"{first} {long}") == first
    assert jobtexts._short(f"  {first}\n  Második   mondat. ") == f"{first} Második mondat."
    assert jobtexts._short(long) == ""
    assert jobtexts._short("") == ""


@pytest.mark.parametrize("seed", BUILT_IN_SEEDS, ids=lambda seed: seed.label)
def test_a_built_in_description_is_one_short_line(seed: OccupationSeed) -> None:
    assert "\n" not in seed.description
    assert len(seed.description) <= jobtexts._MAX_DESCRIPTION_CHARS
