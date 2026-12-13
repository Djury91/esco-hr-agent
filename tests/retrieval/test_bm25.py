"""T-10 AC-3, AC-4, AC-5, AC-8: the BM25 indexes, their file and their search."""

import os
import pickle
import random
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest
from support.esco import CASHIER, COOK, DEVELOPER, SHOP_ASSISTANT, WAITER, mini_records

from esco_hr_agent.esco.models import (
    Description,
    LabelLists,
    Occupation,
    PreferredLabel,
    Skill,
)
from esco_hr_agent.retrieval.bm25 import Bm25Index, IndexFileError, Lang, Tokenizer

NB_HYPHEN = chr(0x2011)  # the non-breaking hyphen of 223 Hungarian skill names
SOFT_HYPHEN = chr(0x00AD)  # invisible; left in text copied from a PDF or a web page
BROAD = "ételek alapanyagok konyhai vevők"
QUERIES = ["szakácsok", "pincér", "pénztáros", "cook", "sales assistants", "kiszolgálás", "xyz"]


def _occupations() -> list[Occupation]:
    return [r for r in mini_records() if isinstance(r, Occupation)]


def _skills() -> list[Skill]:
    return [r for r in mini_records() if isinstance(r, Skill)]


def _skill(uri: str, hu: str, en: str | None = None, description: str | None = None) -> Skill:
    return Skill(
        uri=uri,
        preferred_label=PreferredLabel(hu=hu, en=en),
        alt_labels=LabelLists(),
        description=Description(hu=description),
    )


def _uris(hits: list[tuple[str, float]]) -> list[str]:
    return [uri for uri, _ in hits]


# --- AC-3: tokenising ---------------------------------------------------------------------


def test_tokens_are_lower_case_words_of_two_characters_or_more() -> None:
    tokens = Tokenizer("en")("Cook; C++ & X ray, 3D-printing!")
    assert tokens == ["cook", "ray", "3d", "print"]


def test_a_stop_word_is_dropped_and_a_hungarian_word_is_stemmed() -> None:
    assert Tokenizer("hu")("A szakácsok és a pincérek") == ["szakács", "pincér"]
    assert Tokenizer("en")("The cooks of the kitchen") == ["cook", "kitchen"]


def test_the_non_breaking_hyphen_and_the_plain_one_give_the_same_tokens() -> None:
    plain = Tokenizer("hu")("kézi-eszköz használata")
    assert plain == Tokenizer("hu")(f"kézi{NB_HYPHEN}eszköz használata")
    assert len(plain) == 3


def test_a_label_with_the_non_breaking_hyphen_is_found_by_the_plain_hyphen() -> None:
    record = _skill("http://example.test/skill/1", f"kézi{NB_HYPHEN}eszköz használata")
    hits = Bm25Index.build([record], "hu").search("kézi-eszköz", 5)
    assert _uris(hits) == [record.uri]


@pytest.mark.parametrize("word", ["szakácsok", "tűzoltó", "élelmiszer-feldolgozás"])
def test_decomposed_accents_give_the_same_tokens(word: str) -> None:
    """Text copied from some PDF files and from macOS writes "á" as "a" and a separate accent."""
    decomposed = unicodedata.normalize("NFD", word)
    assert decomposed != word
    assert Tokenizer("hu")(decomposed) == Tokenizer("hu")(word)


def test_a_soft_hyphen_does_not_cut_a_word() -> None:
    cut = f"szoftver{SOFT_HYPHEN}fejlesztő"
    assert Tokenizer("hu")(cut) == Tokenizer("hu")("szoftverfejlesztő")


def test_a_query_with_decomposed_accents_finds_the_same_documents() -> None:
    index = Bm25Index.build(_occupations(), "hu")
    expected = index.search("szakácsok", 5)
    assert expected
    assert index.search(unicodedata.normalize("NFD", "szakácsok"), 5) == expected


# --- AC-3: save and load ------------------------------------------------------------------


@pytest.mark.parametrize("lang", ["hu", "en"])
def test_a_loaded_index_gives_the_same_results(tmp_path: Path, lang: Lang) -> None:
    index = Bm25Index.build([*_occupations(), *_skills()], lang)
    path = tmp_path / "index" / f"{lang}.npz"
    index.save(path)
    loaded = Bm25Index.load(path, lang)
    assert loaded.uris == index.uris
    assert loaded.lang == lang
    for query in QUERIES:
        assert loaded.search(query, 10) == index.search(query, 10)
    within = {COOK, WAITER}
    assert loaded.search("szakács cook", 10, within) == index.search("szakács cook", 10, within)


def test_an_empty_index_survives_save_and_load(tmp_path: Path) -> None:
    for records in ([], [_skill("http://example.test/skill/1", "a")]):
        path = tmp_path / "empty.npz"
        Bm25Index.build(records, "hu").save(path)
        loaded = Bm25Index.load(path, "hu")
        assert loaded.uris == tuple(r.uri for r in records)
        assert loaded.search("szakács", 5) == []


def test_saving_replaces_the_file_in_one_step_and_leaves_no_temporary_file(
    tmp_path: Path,
) -> None:
    path = tmp_path / "hu.npz"
    Bm25Index.build(_occupations(), "hu").save(path)
    Bm25Index.build(_skills(), "hu").save(path)
    assert Bm25Index.load(path, "hu").uris == tuple(sorted(s.uri for s in _skills()))
    assert [p.name for p in tmp_path.iterdir()] == ["hu.npz"]


def test_an_interrupted_save_keeps_the_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "hu.npz"
    Bm25Index.build(_occupations(), "hu").save(path)
    before = path.read_bytes()

    def interrupted(source: str, target: Path) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr("esco_hr_agent.retrieval.bm25.os.replace", interrupted)
    with pytest.raises(KeyboardInterrupt):
        Bm25Index.build(_skills(), "hu").save(path)
    assert path.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["hu.npz"]


# --- AC-3: a file that cannot be used -----------------------------------------------------


def test_a_missing_file_is_an_index_file_error(tmp_path: Path) -> None:
    with pytest.raises(IndexFileError, match="nem található"):
        Bm25Index.load(tmp_path / "nope.npz", "hu")


def test_a_file_of_the_other_language_is_an_index_file_error(tmp_path: Path) -> None:
    path = tmp_path / "en.npz"
    Bm25Index.build(_occupations(), "en").save(path)
    with pytest.raises(IndexFileError, match="en nyelvű, de hu nyelvű kell"):
        Bm25Index.load(path, "hu")


def test_a_damaged_file_is_an_index_file_error(tmp_path: Path) -> None:
    good = tmp_path / "good.npz"
    Bm25Index.build(_occupations(), "hu").save(good)
    raw = good.read_bytes()
    flipped = bytearray(raw)
    flipped[len(raw) // 3] ^= 0xFF
    damaged = {
        "empty": b"",
        "garbage": b"not an index" * 20,
        "truncated": raw[: len(raw) // 2],
        "flipped": bytes(flipped),
    }
    for name, content in damaged.items():
        path = tmp_path / f"{name}.npz"
        path.write_bytes(content)
        with pytest.raises(IndexFileError, match="sérült"):
            Bm25Index.load(path, "hu")


def test_a_folder_instead_of_a_file_is_an_index_file_error(tmp_path: Path) -> None:
    with pytest.raises(IndexFileError):
        Bm25Index.load(tmp_path, "hu")


def _write_archive(path: Path, **overrides: npt.NDArray[Any]) -> None:
    """A valid one-document archive with some arrays replaced."""
    record = _skill("http://example.test/skill/1", "szakács")
    source = path.with_name("source.npz")
    Bm25Index.build([record], "hu").save(source)
    with np.load(source) as archive:
        arrays = {name: archive[name] for name in archive.files}
    source.unlink()
    np.savez(path, **{**arrays, **overrides})


def test_parts_that_do_not_fit_together_are_an_index_file_error(tmp_path: Path) -> None:
    # Each case breaks one thing in an otherwise valid archive.
    broken: dict[str, dict[str, npt.NDArray[Any]]] = {
        "indices out of range": {"indices": np.array([5], dtype=np.int32)},
        "indptr too long": {"indptr": np.array([0, 1, 1], dtype=np.int64)},
        "indptr not ending at the data": {"indptr": np.array([0, 2], dtype=np.int64)},
        "data and indices differ": {"data": np.zeros(3, dtype=np.float32)},
        "matrix, not a vector": {"data": np.zeros((1, 1), dtype=np.float32)},
        "text instead of numbers": {"data": np.array(["x"])},
    }
    for arrays in broken.values():
        path = tmp_path / "broken.npz"
        _write_archive(path, **arrays)
        with pytest.raises(IndexFileError, match="sérült"):
            Bm25Index.load(path, "hu")


def test_loading_never_runs_pickled_code(tmp_path: Path) -> None:
    marker = tmp_path / "executed"

    class Payload:
        def __reduce__(self) -> tuple[object, tuple[str]]:
            return (os.mkdir, (str(marker),))

    evil = np.empty(1, dtype=object)
    evil[0] = Payload()
    as_npz = tmp_path / "evil.npz"
    np.savez(as_npz, meta=evil, data=evil, indices=evil, indptr=evil)
    as_npy = tmp_path / "evil.npy"
    as_npy.write_bytes(pickle.dumps(Payload()))
    for path in (as_npz, as_npy):
        with pytest.raises(IndexFileError):
            Bm25Index.load(path, "hu")
    assert not marker.exists()


# --- AC-4: stemming and the two languages -------------------------------------------------


def test_an_inflected_hungarian_query_finds_the_base_form_label() -> None:
    index = Bm25Index.build(_occupations(), "hu")
    assert _uris(index.search("szakácsok", 5))[:1] == [COOK]
    assert _uris(index.search("pincérek", 5))[:1] == [WAITER]
    assert _uris(index.search("programozóknak", 5))[:1] == [DEVELOPER]


def test_the_hungarian_description_is_searched_too() -> None:
    index = Bm25Index.build(_occupations(), "hu")
    assert _uris(index.search("kasszánál", 5))[:1] == [CASHIER]


def test_the_english_index_searches_the_english_labels() -> None:
    index = Bm25Index.build(_occupations(), "en")
    assert _uris(index.search("chefs", 5)) == [COOK]
    assert _uris(index.search("sales assistant", 5))[:1] == [SHOP_ASSISTANT]


def test_a_hungarian_query_finds_nothing_on_the_english_index() -> None:
    index = Bm25Index.build(_occupations(), "en")
    assert index.search("szakácsok", 5) == []
    assert index.search("pincérek kiszolgálása", 5) == []


# --- AC-5: within -------------------------------------------------------------------------


def test_within_restricts_the_search_and_nothing_else_comes_back() -> None:
    index = Bm25Index.build(_skills(), "hu")
    everything = index.search(BROAD, 50)
    assert len(everything) > 4
    allowed = {uri for uri, _ in everything[1:4]}
    for within in (allowed, sorted(allowed), frozenset(allowed)):
        hits = index.search(BROAD, 50, within)
        assert _uris(hits) == [uri for uri in _uris(everything) if uri in allowed]
        assert set(_uris(hits)) <= allowed


def test_within_does_not_change_the_scores() -> None:
    index = Bm25Index.build(_skills(), "hu")
    everything = dict(index.search(BROAD, 50))
    inside = index.search(BROAD, 50, set(list(everything)[:4]))
    assert inside == [(uri, everything[uri]) for uri, _ in inside]


def test_an_empty_or_foreign_within_gives_no_hit() -> None:
    index = Bm25Index.build(_skills(), "hu")
    assert index.search(BROAD, 50, set()) == []
    assert index.search(BROAD, 50, ["http://example.test/unknown"]) == []


def test_an_uri_outside_within_never_comes_back_even_with_a_better_score() -> None:
    best = _skill("http://example.test/skill/best", "kávé kávé kávé")
    other = _skill("http://example.test/skill/other", "kávé és tea, sok más szóval is")
    index = Bm25Index.build([best, other], "hu")
    assert _uris(index.search("kávé", 5)) == [best.uri, other.uri]
    assert _uris(index.search("kávé", 5, {other.uri})) == [other.uri]


# --- ranking: limit, ties, zero scores, determinism --------------------------------------


def test_at_most_k_hits_come_back_best_first() -> None:
    index = Bm25Index.build(_skills(), "hu")
    hits = index.search(BROAD, 2)
    assert len(hits) == 2
    assert hits[0][1] >= hits[1][1] > 0
    assert hits == index.search(BROAD, 50)[:2]


def test_equal_scores_are_ordered_by_uri_whatever_the_input_order() -> None:
    records = [_skill(f"http://example.test/skill/{n:02d}", "kávé") for n in range(12)]
    expected = [record.uri for record in records]
    for seed in range(3):
        shuffled = records.copy()
        random.Random(seed).shuffle(shuffled)
        hits = Bm25Index.build(shuffled, "hu").search("kávé", 5)
        assert _uris(hits) == expected[:5]
        assert len({score for _, score in hits}) == 1


def test_a_cut_inside_a_tie_keeps_the_smallest_uris() -> None:
    records = [_skill(f"http://example.test/skill/{n:02d}", "kávé") for n in range(30)]
    hits = Bm25Index.build(reversed(records), "hu").search("kávé", 7)
    assert _uris(hits) == [record.uri for record in records[:7]]


def test_a_document_with_zero_score_is_not_a_hit() -> None:
    index = Bm25Index.build(_skills(), "hu")
    hits = index.search("hygiénia higiéniai", 100)
    assert 0 < len(hits) < len(_skills())
    assert all(score > 0 for _, score in hits)


def test_the_scores_are_floats() -> None:
    hits = Bm25Index.build(_skills(), "hu").search(BROAD, 3)
    assert all(type(score) is float for _, score in hits)


# --- AC-8 ---------------------------------------------------------------------------------


@pytest.mark.parametrize("query", ["", "   \n", "a az és", "?!", "zzzqqq", "x"])
@pytest.mark.parametrize("lang", ["hu", "en"])
def test_a_query_without_a_known_word_gives_an_empty_list(query: str, lang: Lang) -> None:
    assert Bm25Index.build(_occupations(), lang).search(query, 5) == []


def test_an_index_without_records_or_words_gives_an_empty_list() -> None:
    assert Bm25Index.build([], "hu").search("szakács", 5) == []
    assert Bm25Index.build([], "en").uris == ()
    wordless = _skill("http://example.test/skill/1", "a")
    assert Bm25Index.build([wordless], "hu").search("a", 5) == []


def test_a_document_without_tokens_is_never_found() -> None:
    wordless = _skill("http://example.test/skill/0", "x")
    found = _skill("http://example.test/skill/1", "kávé")
    assert _uris(Bm25Index.build([wordless, found], "hu").search("kávé x", 5)) == [found.uri]


def test_a_non_positive_k_gives_an_empty_list() -> None:
    index = Bm25Index.build(_occupations(), "hu")
    assert index.search("szakács", 0) == []
    assert index.search("szakács", -3) == []


def test_an_unknown_language_is_an_error(tmp_path: Path) -> None:
    unknown: Lang = "de"  # type: ignore[assignment]
    with pytest.raises(ValueError, match="Ismeretlen nyelv"):
        Bm25Index.build(_occupations(), unknown)
    with pytest.raises(ValueError, match="Ismeretlen nyelv"):
        Tokenizer(unknown)
    with pytest.raises(ValueError, match="Ismeretlen nyelv"):
        Bm25Index.load(tmp_path / "x.npz", unknown)


def test_a_duplicate_uri_is_an_error() -> None:
    record = _skill("http://example.test/skill/1", "kávé")
    with pytest.raises(ValueError, match="kétszer"):
        Bm25Index.build([record, record], "hu")


def test_one_thread_at_a_time_uses_the_stemmer() -> None:
    """PyStemmer: an instance "must not be called concurrently"; searches share the tokenizer."""
    tokenizer = Tokenizer("hu")
    active = 0
    overlaps = 0

    class SlowStemmer:
        def stemWords(self, words: list[str]) -> list[str]:  # noqa: N802 - the library's name
            nonlocal active, overlaps
            active += 1
            overlaps += active > 1
            time.sleep(0.005)
            active -= 1
            return words

    tokenizer._stemmer = SlowStemmer()
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(tokenizer, ["szakács konyha"] * 24))

    assert overlaps == 0
    assert results == [["szakács", "konyha"]] * 24
