"""T-11 AC-9 (manual): the real e5-small model file.

Run with `uv run poe test-manual` (marker `embed`). The files must be in `data/models` (the
`ingest` downloads them); a missing or damaged file fails the test, it is never skipped. About
a minute on the reference machine.
"""

import socket
import unicodedata
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest
from support.esco import COOK, DEVELOPER, mini_records

from esco_hr_agent.esco.models import Occupation
from esco_hr_agent.retrieval.documents import dense_text
from esco_hr_agent.retrieval.embedder import QUERY_THREADS, OnnxE5Embedder
from esco_hr_agent.retrieval.model_files import verify_model_files

pytestmark = pytest.mark.embed

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
# The vectors of spike E1 (read only, git-ignored): 450 benchmark queries, batch size 1, 4 threads.
SPIKE_QUERIES = DATA_DIR / "index" / "e1" / "e5-small-fp32" / "queries.npz"
# Measured on the reference machine: 0.0 for 450 queries and 400 documents. The margin is for a
# CPU whose kernels round differently; the thresholds (tau_low 0.835 to 0.856) are far coarser.
TOLERANCE = 1e-5
Floats = npt.NDArray[np.float32]


@pytest.fixture(scope="module")
def embedder() -> OnnxE5Embedder:
    verify_model_files(DATA_DIR)
    return OnnxE5Embedder.from_files(DATA_DIR, threads=QUERY_THREADS)


def _occupation_documents() -> tuple[list[str], list[str]]:
    occupations = sorted(
        (r for r in mini_records() if isinstance(r, Occupation)), key=lambda r: r.uri
    )
    return [r.uri for r in occupations], [dense_text(r) for r in occupations]


def test_a_cook_query_is_closest_to_the_cook_occupation(embedder: OnnxE5Embedder) -> None:
    uris, documents = _occupation_documents()
    query = embedder.embed_queries(["szakács"])
    passages = embedder.embed_passages(documents)
    assert query.shape == (1, 384)
    assert passages.shape == (len(documents), 384)
    assert np.allclose(np.linalg.norm(np.vstack([query, passages]), axis=1), 1.0, atol=1e-5)
    scores = dict(zip(uris, (passages @ query[0]).tolist(), strict=True))
    assert scores[COOK] > scores[DEVELOPER]
    assert max(scores, key=lambda uri: scores[uri]) == COOK


def test_the_vectors_are_those_the_thresholds_were_fitted_on(embedder: OnnxE5Embedder) -> None:
    if not SPIKE_QUERIES.is_file():
        pytest.skip(f"A spike E1 gyorsítótára nincs meg: {SPIKE_QUERIES}")
    cached = np.load(SPIKE_QUERIES)
    texts, reference = [str(t) for t in cached["texts"]], cached["vec"]
    assert len(texts) == 450
    assert np.abs(embedder.embed_queries(texts) - reference).max() < TOLERANCE


def test_decomposed_accents_give_the_same_vector(embedder: OnnxE5Embedder) -> None:
    text = "Éjjeliőr és ÁRVÍZTŰRŐ tükörfúrógép-szerelő"
    composed = embedder.embed_queries([unicodedata.normalize("NFC", text)])
    decomposed = embedder.embed_queries([unicodedata.normalize("NFD", text)])
    assert np.array_equal(composed, decomposed)


def test_soft_hyphens_do_not_change_the_vector(embedder: OnnxE5Embedder) -> None:
    clean = embedder.embed_passages(["fejlesztőmérnök szakács"])
    pasted = embedder.embed_passages(["fejlesztő­mérnök szak­ács"])
    assert np.array_equal(clean, pasted)


@pytest.mark.parametrize("text", ["", "   \n\t "])
def test_an_empty_or_blank_text_gives_a_finite_unit_vector(
    embedder: OnnxE5Embedder, text: str
) -> None:
    for vector in (embedder.embed_queries([text])[0], embedder.embed_passages([text])[0]):
        assert np.isfinite(vector).all()
        assert np.linalg.norm(vector) == pytest.approx(1.0, abs=1e-5)


def test_an_empty_list_gives_an_empty_matrix(embedder: OnnxE5Embedder) -> None:
    assert embedder.embed_queries([]).shape == (0, 384)
    assert embedder.embed_passages([]).shape == (0, 384)


def test_only_the_first_512_tokens_count(embedder: OnnxE5Embedder) -> None:
    body = "alma körte szilva " * 400
    first = embedder.embed_passages([body])
    second = embedder.embed_passages([body + " és még egy hosszú, soha nem látott farok"])
    assert np.array_equal(first, second)


def test_padding_to_a_longer_text_does_not_change_a_vector(embedder: OnnxE5Embedder) -> None:
    short = "szakács"
    long = "konyhai alapanyagok előkészítése és ételek elkészítése " * 40
    alone = embedder.embed_queries([short])[0]
    padded = embedder.embed_queries([short, long])[0]
    assert np.abs(alone - padded).max() < TOLERANCE


def test_a_sorted_batch_returns_the_rows_in_the_original_order(embedder: OnnxE5Embedder) -> None:
    _, documents = _occupation_documents()
    together = embedder.embed_passages(documents, batch_size=2)
    for text, row in zip(documents, together, strict=True):
        assert np.abs(embedder.embed_passages([text])[0] - row).max() < TOLERANCE


def test_one_instance_can_be_shared_by_several_threads(embedder: OnnxE5Embedder) -> None:
    queries = ["szakács", "pincér", "szoftverfejlesztő", "pénztáros", "cook", "waiter"] * 4
    expected = [embedder.embed_queries([q])[0] for q in queries]
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda q: embedder.embed_queries([q])[0], queries))
    for want, got in zip(expected, results, strict=True):
        assert np.abs(want - got).max() < TOLERANCE


@pytest.fixture
def no_python_sockets(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a network connection was attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    yield


@pytest.mark.usefixtures("no_python_sockets")
def test_embedding_and_loading_open_no_python_socket() -> None:
    """Covers Python's sockets only; native code is not seen here (see the T-11 log)."""
    fresh = OnnxE5Embedder.from_files(DATA_DIR, threads=QUERY_THREADS)
    assert fresh.embed_queries(["szakács"]).shape == (1, 384)
