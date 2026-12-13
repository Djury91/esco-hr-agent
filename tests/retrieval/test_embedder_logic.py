"""T-11 AC-1 to AC-3, AC-7: the ONNX embedder's own logic, with a fake session and tokenizer.

The fakes stand in for the model: a token is one word, its id is `len(word) + 1`, and the hidden
state of a real token is `(id, 1, 0, ...)`. The padded positions hold a huge value, so a pooling
that forgot the attention mask would show at once.
"""

import unicodedata
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import onnxruntime as ort
import pytest
from tokenizers import Tokenizer
from tokenizers.models import WordLevel

from esco_hr_agent.retrieval import embedder as embedder_module
from esco_hr_agent.retrieval.embedder import (
    INGEST_THREADS,
    QUERY_THREADS,
    Embedder,
    OnnxE5Embedder,
)
from esco_hr_agent.retrieval.model_files import E5_SMALL_FP32, ModelFileError, model_directory

DIM = 384
BOS, EOS = 0, 2
Floats = npt.NDArray[np.float32]


class FakeEncoding:
    def __init__(self, ids: list[int]) -> None:
        self.ids = ids


class FakeTokenizer:
    """One token per word between a start and an end token; records what it was asked."""

    def __init__(self) -> None:
        self.texts: list[str] = []
        self.padding_disabled = False
        self.truncation: int | None = None

    def no_padding(self) -> None:
        self.padding_disabled = True

    def enable_truncation(self, max_length: int) -> None:
        self.truncation = max_length

    def encode_batch(self, input: list[Any]) -> list[FakeEncoding]:
        self.texts += input
        return [FakeEncoding([BOS, *(len(w) + 1 for w in t.split()), EOS]) for t in input]


class FakeArg:
    def __init__(self, name: str) -> None:
        self.name = name


class FakeSession:
    """Returns the hidden states described in the module docstring and records every call."""

    def __init__(self, input_names: Sequence[str] = ("input_ids", "attention_mask")) -> None:
        self._input_names = list(input_names)
        self.feeds: list[dict[str, npt.NDArray[np.int64]]] = []

    def get_inputs(self) -> list[FakeArg]:
        return [FakeArg(name) for name in self._input_names]

    def get_outputs(self) -> list[FakeArg]:
        return [FakeArg("last_hidden_state")]

    def run(
        self, output_names: list[str], input_feed: dict[str, npt.NDArray[np.int64]]
    ) -> list[Floats]:
        assert output_names == ["last_hidden_state"]
        assert set(input_feed) <= set(self._input_names)
        self.feeds.append(input_feed)
        ids, mask = input_feed["input_ids"], input_feed["attention_mask"]
        hidden = np.zeros((*ids.shape, DIM), dtype=np.float32)
        hidden[:, :, 0] = ids
        hidden[:, :, 1] = 1
        hidden[mask == 0] = 1e6
        return [hidden]


def _embedder(
    session: FakeSession | None = None, tokenizer: FakeTokenizer | None = None
) -> tuple[OnnxE5Embedder, FakeSession, FakeTokenizer]:
    fake_session = session or FakeSession()
    fake_tokenizer = tokenizer or FakeTokenizer()
    return OnnxE5Embedder(fake_session, fake_tokenizer), fake_session, fake_tokenizer


def _expected(words: list[str]) -> Floats:
    """The mean pooled, normalised vector of one text: start and end token included."""
    ids = [BOS, *(len(w) + 1 for w in words), EOS]
    vector = np.zeros(DIM, dtype=np.float32)
    vector[0], vector[1] = float(np.mean(ids)), 1.0
    return vector / np.linalg.norm(vector)


# AC-1 --------------------------------------------------------------------------------------------


def test_the_embedder_describes_itself() -> None:
    embedder, _, _ = _embedder()
    assert embedder.model_id == "intfloat/multilingual-e5-small"
    assert embedder.revision == "614241f622f53c4eeff9890bdc4f31cfecc418b3"
    assert embedder.precision == "fp32"
    assert embedder.dim == 384


def test_the_onnx_embedder_satisfies_the_protocol() -> None:
    embedder: Embedder = _embedder()[0]
    assert embedder.dim == DIM


# AC-2 --------------------------------------------------------------------------------------------


def test_a_query_gets_the_query_prefix() -> None:
    embedder, _, tokenizer = _embedder()
    embedder.embed_queries(["szakács"])
    assert tokenizer.texts == ["query: szakács"]


def test_a_passage_gets_the_passage_prefix() -> None:
    embedder, _, tokenizer = _embedder()
    embedder.embed_passages(["szakács"])
    assert tokenizer.texts == ["passage: szakács"]


def test_a_passage_that_has_the_prefix_does_not_get_a_second_one() -> None:
    embedder, _, tokenizer = _embedder()
    both = embedder.embed_passages(["passage: szakács", "szakács"])
    assert tokenizer.texts == ["passage: szakács", "passage: szakács"]
    assert np.array_equal(both[0], both[1])


def test_a_query_that_looks_like_a_passage_still_gets_the_query_prefix() -> None:
    embedder, _, tokenizer = _embedder()
    embedder.embed_queries(["passage: x"])
    assert tokenizer.texts == ["query: passage: x"]


def test_the_vector_is_the_masked_mean_and_has_length_one() -> None:
    embedder, _, _ = _embedder()
    short, long = embedder.embed_passages(["a bb", "a bb ccc dddd eeeee"])
    assert np.allclose(short, _expected(["passage:", "a", "bb"]), atol=1e-6)
    assert np.allclose(long, _expected(["passage:", "a", "bb", "ccc", "dddd", "eeeee"]), atol=1e-6)
    assert np.allclose(np.linalg.norm([short, long], axis=1), 1.0, atol=1e-6)


def test_the_result_is_a_float32_matrix_with_one_row_per_text() -> None:
    embedder, _, _ = _embedder()
    result = embedder.embed_queries(["a", "b c", "d"])
    assert result.shape == (3, DIM)
    assert result.dtype == np.float32


def test_padding_is_off_and_truncation_is_512_tokens() -> None:
    _, _, tokenizer = _embedder()
    assert tokenizer.padding_disabled
    assert tokenizer.truncation == 512


def test_token_type_ids_are_sent_only_when_the_model_asks_for_them() -> None:
    without, with_types = (
        FakeSession(),
        FakeSession(("input_ids", "attention_mask", "token_type_ids")),
    )
    _embedder(without)[0].embed_queries(["a"])
    _embedder(with_types)[0].embed_queries(["a"])
    assert set(without.feeds[0]) == {"input_ids", "attention_mask"}
    assert set(with_types.feeds[0]) == {"input_ids", "attention_mask", "token_type_ids"}
    assert not with_types.feeds[0]["token_type_ids"].any()


def test_composed_and_decomposed_accents_reach_the_tokenizer_the_same() -> None:
    embedder, _, tokenizer = _embedder()
    text = "szakács éjjeliőr ÁRVÍZTŰRŐ"
    embedder.embed_queries([unicodedata.normalize("NFC", text)])
    embedder.embed_queries([unicodedata.normalize("NFD", text)])
    assert tokenizer.texts[0] == tokenizer.texts[1]


def test_soft_hyphens_are_removed_before_tokenizing() -> None:
    embedder, _, tokenizer = _embedder()
    embedder.embed_passages(["szak­ács"])
    assert tokenizer.texts == ["passage: szakács"]


def test_an_empty_list_gives_an_empty_matrix_without_calling_the_model() -> None:
    embedder, session, tokenizer = _embedder()
    for result in (embedder.embed_queries([]), embedder.embed_passages([])):
        assert result.shape == (0, DIM)
        assert result.dtype == np.float32
    assert session.feeds == []
    assert tokenizer.texts == []


@pytest.mark.parametrize("text", ["", "   \n\t "])
def test_an_empty_or_blank_text_still_gives_a_unit_vector(text: str) -> None:
    embedder, _, _ = _embedder()
    vector = embedder.embed_queries([text])[0]
    assert np.isfinite(vector).all()
    assert np.linalg.norm(vector) == pytest.approx(1.0)


# AC-3 --------------------------------------------------------------------------------------------


def test_passages_run_in_sorted_batches_and_come_back_in_the_original_order() -> None:
    texts = ["a b c d e", "a", "a b c", "a b", "a b c d", "a b c d e f"]
    embedder, session, _ = _embedder()
    result = embedder.embed_passages(texts, batch_size=4)
    # Prefix word, the words and two special tokens: 4, 5, 6, 7 tokens | 8, 9 tokens.
    assert [feed["input_ids"].shape for feed in session.feeds] == [(4, 7), (2, 9)]
    for row, text in zip(result, texts, strict=True):
        assert np.allclose(row, _expected(["passage:", *text.split()]), atol=1e-6)


def test_equally_long_texts_keep_their_order() -> None:
    embedder, session, _ = _embedder()
    embedder.embed_passages(["bb a", "a bb", "cc a"], batch_size=2)
    first = session.feeds[0]["input_ids"]
    assert first.tolist() == [[BOS, 9, 3, 2, EOS], [BOS, 9, 2, 3, EOS]]
    assert [len(feed["input_ids"]) for feed in session.feeds] == [2, 1]


def test_the_default_batch_is_32_texts() -> None:
    embedder, session, _ = _embedder()
    embedder.embed_passages([f"w{i}" for i in range(70)])
    assert [len(feed["input_ids"]) for feed in session.feeds] == [32, 32, 6]


def test_queries_are_also_batched_in_32() -> None:
    embedder, session, _ = _embedder()
    embedder.embed_queries([f"w{i}" for i in range(33)])
    assert [len(feed["input_ids"]) for feed in session.feeds] == [32, 1]


@pytest.mark.parametrize("batch_size", [0, -1])
def test_a_batch_size_below_one_is_an_error(batch_size: int) -> None:
    with pytest.raises(ValueError, match="batch_size"):
        _embedder()[0].embed_passages(["a"], batch_size=batch_size)


def test_the_thread_counts_are_those_of_the_decision() -> None:
    assert (INGEST_THREADS, QUERY_THREADS) == (8, 4)


def test_the_session_options_carry_the_thread_count() -> None:
    options = embedder_module.session_options(threads=8)
    assert options.intra_op_num_threads == 8
    assert options.inter_op_num_threads == 1
    assert embedder_module.session_options(threads=4).intra_op_num_threads == 4


@pytest.mark.parametrize("threads", [0, -2])
def test_fewer_than_one_thread_is_an_error(threads: int) -> None:
    with pytest.raises(ValueError, match="szál"):
        embedder_module.session_options(threads=threads)


class RecordingSessionFactory:
    """Stands in for `onnxruntime.InferenceSession`: records the call, returns a fake session."""

    def __init__(self, events: list[str]) -> None:
        self.events = events
        self.calls: list[tuple[str, Any, Any]] = []

    def __call__(self, path: str, sess_options: Any = None, providers: Any = None) -> FakeSession:
        self.events.append("session")
        self.calls.append((path, sess_options, providers))
        return FakeSession()


def _model_folder(data_dir: Path) -> Path:
    folder = model_directory(data_dir, E5_SMALL_FP32) / "onnx"
    folder.mkdir(parents=True)
    (folder / "model.onnx").write_bytes(b"not a model")
    tokenizer = Tokenizer(WordLevel({"[UNK]": 0}, unk_token="[UNK]"))
    tokenizer.save(str(folder / "tokenizer.json"))
    return folder


def test_loading_gives_the_session_the_threads_cpu_only_and_no_telemetry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    factory = RecordingSessionFactory(events)
    monkeypatch.setattr(ort, "InferenceSession", factory)
    monkeypatch.setattr(ort, "disable_telemetry_events", lambda: events.append("telemetry"))
    folder = _model_folder(tmp_path)
    embedder = OnnxE5Embedder.from_files(tmp_path, threads=8)
    path, options, providers = factory.calls[0]
    assert Path(path) == folder / "model.onnx"
    assert options.intra_op_num_threads == 8
    assert providers == ["CPUExecutionProvider"]
    assert events == ["telemetry", "session"]
    assert embedder.dim == DIM


def test_loading_without_the_files_names_the_missing_one(tmp_path: Path) -> None:
    with pytest.raises(ModelFileError, match=r"onnx/model\.onnx"):
        OnnxE5Embedder.from_files(tmp_path, threads=4)


# AC-7 --------------------------------------------------------------------------------------------


def test_another_precision_is_an_error_not_a_silent_fallback() -> None:
    with pytest.raises(ValueError, match="qint8"):
        OnnxE5Embedder(FakeSession(), FakeTokenizer(), precision="qint8")


def test_loading_refuses_another_precision_before_touching_any_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="qint8"):
        OnnxE5Embedder.from_files(tmp_path, threads=4, precision="qint8")
