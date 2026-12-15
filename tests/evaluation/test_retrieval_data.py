"""T-42 AC-1 and AC-2: `eval/retrieval/` holds the held-out half of the R1 sets, and only that.

The source files are in `spikes/` (read only). The copy cannot hash to the source hash (it is half
of the file), so the checks are: the recorded source path and hash, the hash of the source file
against the split of the spike, and item-by-item identity with the held-out ids (STATUS Q143).
"""

import hashlib
import json
import random
import shutil
from pathlib import Path
from typing import Any

import pytest

from esco_hr_agent.evaluation.retrieval_eval import (
    EVAL_DIR,
    QuerySet,
    RetrievalDataError,
    load_heldout,
    queries_of,
)

ROOT = Path(__file__).resolve().parents[2]
SPIKE_SPLIT = ROOT / "spikes" / "reranker" / "benchmarks" / "split.json"
COUNTS = {"q_occ": 150, "q_occ_ad": 30, "q_skill_alt": 50, "q_skill_cv": 25, "q_skill_cv2": 25}
needs_spikes = pytest.mark.skipif(
    not SPIKE_SPLIT.is_file(), reason="the development benchmarks are not in the repo"
)


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


@pytest.fixture
def copy_dir(tmp_path: Path) -> Path:
    target = tmp_path / "retrieval"
    shutil.copytree(EVAL_DIR, target)
    return target


def by_name(sets: tuple[QuerySet, ...]) -> dict[str, QuerySet]:
    return {query_set.name: query_set for query_set in sets}


# --- AC-1 ---------------------------------------------------------------------------------------


def test_ac1_the_folder_holds_the_five_heldout_files_the_split_and_the_readme_only() -> None:
    names = sorted(path.name for path in EVAL_DIR.iterdir())

    assert names == sorted(
        ["README.md", "split.json", *(f"{name}.heldout.json" for name in COUNTS)]
    )


def test_ac1_the_sets_have_the_counts_of_the_split() -> None:
    sets = by_name(load_heldout())

    assert {name: len(query_set.queries) for name, query_set in sets.items()} == COUNTS
    assert len(queries_of(tuple(sets.values()), "occupation")) == 180
    assert len(queries_of(tuple(sets.values()), "skill")) == 100
    assert {
        query_set.kind for query_set in sets.values() if query_set.name.startswith("q_occ")
    } == {"occupation"}


def test_ac1_every_copy_names_its_source_and_says_heldout_and_has_no_dev_flag() -> None:
    split = read(EVAL_DIR / "split.json")

    for name, entry in split["files"].items():
        copy = read(EVAL_DIR / entry["copy"])
        assert copy["split"] == "heldout"
        assert copy["set"] == name
        assert copy["source_path"] == entry["source_path"]
        assert copy["source_sha256"] == entry["source_sha256"]
        assert len(copy["source_sha256"]) == 64
        assert "never_in_f4_eval" not in copy
        assert copy["n"] == len(copy["items"]) == COUNTS[name]


def test_ac1_the_ids_of_a_copy_are_the_heldout_ids_of_the_split() -> None:
    split = read(EVAL_DIR / "split.json")

    for name, entry in split["files"].items():
        ids = [item["id"] for item in read(EVAL_DIR / entry["copy"])["items"]]
        assert sorted(ids) == sorted(split["heldout"][name])
        assert len(set(ids)) == len(ids)


def hashes_of(path: Path) -> set[str]:
    """The hash of the file as it is, with LF and with CRLF line endings.

    Spike E1 recorded the hashes of its files with CRLF endings (written on Windows); git keeps
    them with LF. The content is the same, so either form counts.
    """
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    return {
        hashlib.sha256(raw).hexdigest(),
        hashlib.sha256(raw.replace(b"\n", b"\r\n")).hexdigest(),
    }


@needs_spikes
def test_ac1_the_source_files_hash_to_the_recorded_hashes() -> None:
    split = read(EVAL_DIR / "split.json")

    for name, entry in split["files"].items():
        assert entry["source_sha256"] in hashes_of(ROOT / entry["source_path"]), name


@needs_spikes
def test_ac1_the_recorded_hashes_are_those_of_the_spike_split() -> None:
    ours, spike = read(EVAL_DIR / "split.json"), read(SPIKE_SPLIT)

    for name, entry in ours["files"].items():
        assert entry["source_sha256"] == spike["files"][name]["sha256"]
        assert entry["source_path"] == spike["files"][name]["path"]
        assert entry["source_n"] == spike["files"][name]["n"]
    assert ours["heldout"] == spike["heldout"]
    assert ours["seed"] == spike["seed"]


@needs_spikes
def test_ac1_the_items_are_the_source_items_of_the_heldout_ids_unchanged() -> None:
    split = read(EVAL_DIR / "split.json")

    for name, entry in split["files"].items():
        source = {item["id"]: item for item in read(ROOT / entry["source_path"])["items"]}
        copy = read(EVAL_DIR / entry["copy"])["items"]
        assert copy == [source[item["id"]] for item in copy]
        assert {item["id"] for item in copy} == set(split["heldout"][name])


@needs_spikes
def test_ac1_the_heldout_ids_follow_the_rule_of_the_split_from_the_source_files() -> None:
    split = read(EVAL_DIR / "split.json")

    for index, (name, entry) in enumerate(split["files"].items()):
        ids = [item["id"] for item in read(ROOT / entry["source_path"])["items"]]
        order = list(ids)
        random.Random(split["seed"] + index).shuffle(order)
        assert sorted(order[len(order) // 2 :]) == sorted(split["heldout"][name]), name


# --- AC-2 (negative) ----------------------------------------------------------------------------


@needs_spikes
def test_ac2_no_development_id_is_in_the_folder() -> None:
    dev = read(SPIKE_SPLIT)["dev"]

    assert sum(len(ids) for ids in dev.values()) == 280
    for query_set in load_heldout():
        reported = {query.id for query in query_set.queries}
        assert reported.isdisjoint(dev[query_set.name]), query_set.name
    split = read(EVAL_DIR / "split.json")
    assert "dev" not in split
    assert set(split["heldout"]["q_occ"]).isdisjoint(dev["q_occ"])


@needs_spikes
def test_ac2_the_copies_and_the_dev_ids_together_are_the_whole_source() -> None:
    spike = read(SPIKE_SPLIT)

    for name, entry in spike["files"].items():
        source_ids = {item["id"] for item in read(ROOT / entry["path"])["items"]}
        held = {query.id for query in by_name(load_heldout())[name].queries}
        assert held | set(spike["dev"][name]) == source_ids
        assert not held & set(spike["dev"][name])


def test_ac2_the_loader_refuses_a_copy_with_an_item_that_the_split_does_not_list(
    copy_dir: Path,
) -> None:
    path = copy_dir / "q_occ_ad.heldout.json"
    copy = read(path)
    copy["items"].append({"id": "ad_extra", "text": "egy másik szöveg", "gold": ["u"]})
    copy["n"] += 1
    write(path, copy)

    with pytest.raises(RetrievalDataError, match="nem pontosan a félretett fél"):
        load_heldout(copy_dir)


def test_ac2_the_loader_refuses_a_copy_that_swaps_a_heldout_id_for_another(copy_dir: Path) -> None:
    path = copy_dir / "q_skill_cv.heldout.json"
    copy = read(path)
    copy["items"][0]["id"] = "cv_dev"
    write(path, copy)

    with pytest.raises(RetrievalDataError):
        load_heldout(copy_dir)


def test_ac2_the_loader_refuses_a_repeated_id_even_when_split_and_copy_agree(
    copy_dir: Path,
) -> None:
    path = copy_dir / "q_skill_cv2.heldout.json"
    copy = read(path)
    copy["items"][1] = dict(copy["items"][0])
    write(path, copy)
    split = read(copy_dir / "split.json")
    split["heldout"]["q_skill_cv2"][1] = split["heldout"]["q_skill_cv2"][0]
    write(copy_dir / "split.json", split)

    with pytest.raises(RetrievalDataError):
        load_heldout(copy_dir)


def test_ac2_the_loader_refuses_a_missing_item(copy_dir: Path) -> None:
    path = copy_dir / "q_skill_cv2.heldout.json"
    copy = read(path)
    del copy["items"][0]
    copy["n"] -= 1
    write(path, copy)

    with pytest.raises(RetrievalDataError):
        load_heldout(copy_dir)


def test_ac2_the_loader_refuses_a_copy_that_says_dev(copy_dir: Path) -> None:
    path = copy_dir / "q_occ.heldout.json"
    copy = read(path)
    copy["split"] = "dev"
    write(path, copy)

    with pytest.raises(RetrievalDataError):
        load_heldout(copy_dir)


def test_ac2_the_loader_refuses_a_copy_that_carries_the_development_flag(copy_dir: Path) -> None:
    path = copy_dir / "q_occ_ad.heldout.json"
    copy = read(path)
    copy["never_in_f4_eval"] = True
    write(path, copy)

    with pytest.raises(RetrievalDataError):
        load_heldout(copy_dir)


def test_ac2_the_loader_refuses_a_copy_of_another_source(copy_dir: Path) -> None:
    path = copy_dir / "q_occ.heldout.json"
    copy = read(path)
    copy["source_sha256"] = "0" * 64
    write(path, copy)

    with pytest.raises(RetrievalDataError):
        load_heldout(copy_dir)


def test_ac2_the_loader_refuses_a_query_without_gold_or_text(copy_dir: Path) -> None:
    path = copy_dir / "q_occ.heldout.json"
    copy = read(path)
    copy["items"][0]["gold"] = []
    write(path, copy)

    with pytest.raises(RetrievalDataError):
        load_heldout(copy_dir)


def test_ac2_the_loader_refuses_a_missing_or_damaged_file(copy_dir: Path) -> None:
    (copy_dir / "q_skill_alt.heldout.json").write_text("{", encoding="utf-8")

    with pytest.raises(RetrievalDataError, match="nem olvasható"):
        load_heldout(copy_dir)
    (copy_dir / "q_skill_alt.heldout.json").unlink()
    with pytest.raises(RetrievalDataError, match="nem olvasható"):
        load_heldout(copy_dir)
