"""T-11 AC-1 and AC-8: the hash embedder, the model-free stand-in for tests of T-12 and T-13."""

import os
import subprocess
import sys
import unicodedata

import numpy as np
import pytest

from esco_hr_agent.retrieval.embedder import Embedder, HashEmbedder


def _cos(embedder: HashEmbedder, query: str, passage: str) -> float:
    return float(embedder.embed_queries([query])[0] @ embedder.embed_passages([passage])[0])


def test_the_hash_embedder_has_the_fields_of_the_protocol() -> None:
    embedder: Embedder = HashEmbedder()
    assert embedder.dim == 384
    assert isinstance(embedder.model_id, str)
    assert isinstance(embedder.revision, str)
    assert isinstance(embedder.precision, str)
    assert embedder.model_id != "intfloat/multilingual-e5-small"


def test_the_dimension_is_a_parameter() -> None:
    assert HashEmbedder(dim=64).embed_queries(["szakács"]).shape == (1, 64)


@pytest.mark.parametrize("dim", [0, -1])
def test_a_dimension_below_one_is_an_error(dim: int) -> None:
    with pytest.raises(ValueError, match="dim"):
        HashEmbedder(dim=dim)


def test_vectors_are_float32_unit_vectors_with_one_row_per_text() -> None:
    result = HashEmbedder().embed_passages(["szakács a konyhában", "pincér", "", "  "])
    assert result.shape == (4, 384)
    assert result.dtype == np.float32
    assert np.allclose(np.linalg.norm(result, axis=1), 1.0, atol=1e-6)


def test_the_same_text_gives_the_same_vector() -> None:
    first = HashEmbedder().embed_queries(["szakács főz"])
    second = HashEmbedder().embed_queries(["szakács főz"])
    assert np.array_equal(first, second)


def test_the_vector_is_the_same_in_another_process() -> None:
    """Python's built-in `hash` changes with every process; this one must not."""
    code = (
        "from esco_hr_agent.retrieval.embedder import HashEmbedder;"
        "v = HashEmbedder().embed_queries(['szakács főz']);"
        "print(v[0, :384].tobytes().hex())"
    )
    other = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PYTHONHASHSEED": "12345", "PYTHONIOENCODING": "utf-8"},
    ).stdout.strip()
    assert other == HashEmbedder().embed_queries(["szakács főz"])[0].tobytes().hex()


def test_texts_with_shared_words_are_closer_than_strangers() -> None:
    embedder = HashEmbedder()
    related = _cos(embedder, "szakács főz konyhában", "szakács dolgozik konyhában")
    strangers = _cos(embedder, "szakács főz konyhában", "programozó fejleszt szoftvert")
    assert related > strangers
    assert related > 0.3
    assert strangers < 0.1


def test_the_order_of_the_words_does_not_matter() -> None:
    embedder = HashEmbedder()
    assert _cos(embedder, "szakács főz", "főz szakács") == pytest.approx(1.0, abs=1e-6)


def test_case_and_accent_forms_do_not_matter() -> None:
    embedder = HashEmbedder()
    nfc = unicodedata.normalize("NFC", "Szakács")
    nfd = unicodedata.normalize("NFD", "szakács")
    assert _cos(embedder, nfc, nfd) == pytest.approx(1.0, abs=1e-6)


def test_the_passage_prefix_is_dropped_and_the_roles_give_the_same_vector() -> None:
    embedder = HashEmbedder()
    plain = embedder.embed_passages(["szakács"])
    assert np.array_equal(plain, embedder.embed_passages(["passage: szakács"]))
    assert np.array_equal(plain, embedder.embed_queries(["szakács"]))


def test_an_empty_list_gives_an_empty_matrix() -> None:
    embedder = HashEmbedder()
    assert embedder.embed_queries([]).shape == (0, 384)
    assert embedder.embed_passages([]).shape == (0, 384)


def test_the_batch_size_makes_no_difference_and_is_checked() -> None:
    embedder = HashEmbedder()
    texts = ["a b", "c", "d e f"]
    assert np.array_equal(
        embedder.embed_passages(texts, batch_size=1), embedder.embed_passages(texts)
    )
    with pytest.raises(ValueError, match="batch_size"):
        embedder.embed_passages(texts, batch_size=0)
