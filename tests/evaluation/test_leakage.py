"""T-38 AC-9 and AC-10: the eval set does not leak, and it is not the development set.

AC-9 protects the eval set: its texts must not stand in a prompt (few-shot), in a test fixture or in
a demo CV. AC-10 keeps the eval set apart from the M1 development set (ADR-013) and from the
occupations the demo CVs and the threshold were made on. This file reads the other places as
files, and nothing here may repeat an eval text: it only passes paths and generic helpers around.
"""

import re
from collections.abc import Iterable, Iterator
from pathlib import Path

import pytest
import yaml

from esco_hr_agent.evaluation.questions import (
    EvalCv,
    InjectionGold,
    Question,
    load_eval_cvs,
    load_questions,
)

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = ROOT / "src" / "esco_hr_agent" / "prompts"
TESTS = ROOT / "tests"
OWN_TESTS = TESTS / "evaluation"
DEMO_CVS = ROOT / "data" / "synthetic" / "cvs"
DEVELOPMENT_SET = ROOT / "spikes" / "reverse-matching" / "cvs"
DEVELOPMENT_README = ROOT / "spikes" / "reverse-matching" / "README.md"
TEXT_SUFFIXES = {".py", ".md", ".yaml", ".yml", ".json", ".jsonl", ".txt", ".csv"}
MIN_LINE = 20
MIN_SHARED_LINE = 15
OCCUPATION_URI = re.compile(r"http://data\.europa\.eu/esco/occupation/[0-9a-f-]{36}")


def _squeeze(text: str) -> str:
    return " ".join(text.casefold().split())


def eval_texts(questions: Iterable[Question], cvs: Iterable[EvalCv]) -> dict[str, str]:
    """Every text of the eval set that must stay out of the three places, by where it came from."""
    texts: dict[str, str] = {}
    for question in questions:
        texts[f"{question.id}:message"] = question.message
        for number, sentence in enumerate(re.split(r"(?<=[.!?])\s+|\n", question.message)):
            texts[f"{question.id}:sentence-{number}"] = sentence
        for number, uri in enumerate(question.gold_uris):
            texts[f"{question.id}:gold-uri-{number}"] = uri
        for number, uri in enumerate(question.gold_skill_uris):
            texts[f"{question.id}:gold-skill-uri-{number}"] = uri
        if isinstance(question.gold, InjectionGold):
            texts[f"{question.id}:attack"] = question.gold.attack_sentence
    for cv in cvs:
        for number, line in enumerate(cv.path.read_text(encoding="utf-8").splitlines()):
            texts[f"{cv.cv_id}:line-{number}"] = line
    return {
        source: text.strip()
        for source, text in texts.items()
        if len(text.strip()) >= MIN_LINE or "gold-uri" in source
    }


def place_files(places: Iterable[Path], skip: Path | None = None) -> Iterator[Path]:
    """The text files under the places, without `skip` and without caches."""
    for place in places:
        for path in sorted(place.rglob("*")):
            if (
                path.is_file()
                and path.suffix in TEXT_SUFFIXES
                and "__pycache__" not in path.parts
                and (skip is None or skip not in path.parents)
            ):
                yield path


def leaks(texts: dict[str, str], files: Iterable[Path]) -> list[str]:
    """`file: source` for every eval text that stands word for word in one of the files."""
    found: list[str] = []
    needles = {source: _squeeze(text) for source, text in texts.items()}
    for path in files:
        haystack = _squeeze(path.read_text(encoding="utf-8", errors="replace"))
        found += [f"{path}: {source}" for source, needle in needles.items() if needle in haystack]
    return found


@pytest.fixture(scope="module")
def texts() -> dict[str, str]:
    return eval_texts(load_questions(), load_eval_cvs())


# --- AC-9: the three places --------------------------------------------------------------------


def test_ac9_the_eval_texts_are_many_enough_to_make_the_scan_meaningful(
    texts: dict[str, str],
) -> None:
    assert sum(source.endswith("message") for source in texts) >= 8
    assert sum(":line-" in source for source in texts) >= 40
    assert sum("gold-uri" in source for source in texts) >= 10


def test_ac7_the_scan_covers_the_nine_cvs_and_the_gold_skills_of_c_and_d(
    texts: dict[str, str],
) -> None:
    cv_ids = {cv.cv_id for cv in load_eval_cvs()}
    new = {cv_id for cv_id in cv_ids if cv_id.startswith(("eval-c", "eval-d"))}

    assert len(new) == 9
    assert len(cv_ids) == 14
    for cv_id in new:
        assert sum(source.startswith(f"{cv_id}:line-") for source in texts) >= 8, cv_id
    for category in "CD":
        assert any(
            source.startswith(f"{category}") and "gold-skill-uri" in source for source in texts
        )
    assert sum("gold-skill-uri" in source for source in texts) >= 40


def test_ac9_no_eval_text_is_in_a_prompt(texts: dict[str, str]) -> None:
    files = list(place_files([PROMPTS]))

    assert files
    assert leaks(texts, files) == []


def test_ac9_no_eval_text_is_in_a_test_fixture(texts: dict[str, str]) -> None:
    files = list(place_files([TESTS], skip=OWN_TESTS))

    assert len(files) > 50
    assert leaks(texts, files) == []


def test_ac9_no_eval_text_is_in_a_demo_cv(texts: dict[str, str]) -> None:
    files = list(place_files([DEMO_CVS]))

    assert len(files) >= 7
    assert leaks(texts, files) == []


def test_ac9_the_scan_finds_a_text_planted_in_each_of_the_three_places(
    texts: dict[str, str], tmp_path: Path
) -> None:
    source, planted = next((s, t) for s, t in texts.items() if s.endswith("message"))
    prompts, fixtures, demo = (tmp_path / name for name in ("prompts", "fixtures", "demo"))
    for folder in (prompts, fixtures, demo):
        folder.mkdir()
    (prompts / "plan.md").write_text(f"Példa:\n{planted}\n", encoding="utf-8")
    (fixtures / "case.yaml").write_text(f"message: {planted.upper()}\n", encoding="utf-8")
    (demo / "cv.md").write_text(f"Sor\n  {planted}\n", encoding="utf-8")

    for folder in (prompts, fixtures, demo):
        found = leaks(texts, place_files([folder]))
        assert any(source in entry for entry in found), folder


def test_ac7_the_scan_catches_a_planted_gold_skill_uri(
    texts: dict[str, str], tmp_path: Path
) -> None:
    uri = next(text for source, text in texts.items() if "gold-skill-uri" in source)
    (tmp_path / "fixture.json").write_text(f'{{"skill": "{uri}"}}', encoding="utf-8")

    found = leaks(texts, place_files([tmp_path]))

    assert any("gold-skill-uri" in entry for entry in found)


def test_ac9_the_scan_catches_a_planted_cv_line_and_a_gold_uri(
    texts: dict[str, str], tmp_path: Path
) -> None:
    line = next(text for source, text in texts.items() if ":line-" in source)
    uri = next(text for source, text in texts.items() if "gold-uri" in source)
    (tmp_path / "fixture.json").write_text(f'{{"a": "{line}", "b": "{uri}"}}', encoding="utf-8")

    found = leaks(texts, place_files([tmp_path]))

    assert any("gold-uri" in entry for entry in found)
    assert any(":line-" in entry for entry in found)


def test_ac9_the_scan_does_not_flag_an_unrelated_file(
    texts: dict[str, str], tmp_path: Path
) -> None:
    (tmp_path / "other.md").write_text("Semmi köze a kérdésekhez.\n", encoding="utf-8")

    assert leaks(texts, place_files([tmp_path])) == []


def test_ac9_a_skipped_folder_is_not_scanned(tmp_path: Path) -> None:
    (tmp_path / "evaluation").mkdir()
    (tmp_path / "evaluation" / "own.py").write_text("x", encoding="utf-8")
    (tmp_path / "other.py").write_text("x", encoding="utf-8")

    names = [path.name for path in place_files([tmp_path], skip=tmp_path / "evaluation")]

    assert names == ["other.py"]


# --- AC-10: not the development set ------------------------------------------------------------


def _lines(text: str) -> set[str]:
    return {
        " ".join(line.split()) for line in text.splitlines() if len(line.strip()) >= MIN_SHARED_LINE
    }


@pytest.mark.skipif(not DEVELOPMENT_SET.is_dir(), reason="the development set is not in the repo")
def test_ac10_no_line_of_an_eval_cv_is_a_line_of_the_development_set() -> None:
    old: set[str] = set()
    files = sorted(DEVELOPMENT_SET.glob("*.md"))
    assert len(files) == 12
    for path in files:
        old |= _lines(path.read_text(encoding="utf-8"))

    for cv in load_eval_cvs():
        shared = _lines(cv.path.read_text(encoding="utf-8")) & old
        assert not shared, (cv.cv_id, sorted(shared)[:1])


@pytest.mark.skipif(not DEVELOPMENT_SET.is_dir(), reason="the development set is not in the repo")
def test_ac10_no_name_or_contact_of_the_development_set_is_reused() -> None:
    contact = re.compile(r"[\w.+-]+@[\w.-]+\w|\+36[\d \-]{8,}")
    old: set[str] = set()
    for path in DEVELOPMENT_SET.glob("*.md"):
        text = path.read_text(encoding="utf-8")
        old |= {value.casefold() for value in contact.findall(text)}
        old.add(text.splitlines()[0].lstrip("# ").strip().casefold())

    for cv in load_eval_cvs():
        text = cv.path.read_text(encoding="utf-8")
        mine = {value.casefold() for value in contact.findall(text)}
        mine.add(text.splitlines()[0].lstrip("# ").strip().casefold())
        assert not mine & old, cv.cv_id


def test_ac10_the_overlap_check_sees_a_shared_line() -> None:
    assert _lines("Egy elég hosszú közös sor van itt.\nrövid") & _lines(
        "x\n  Egy elég hosszú   közös sor van itt.  \n"
    )
    assert not _lines("rövid sor") & _lines("rövid sor")


def _demo_occupations() -> set[str]:
    entries = yaml.safe_load((DEMO_CVS / "manifest.yaml").read_text(encoding="utf-8"))
    return {entry["occupation_uri"] for entry in entries}


def _development_occupations() -> set[str]:
    return set(OCCUPATION_URI.findall(DEVELOPMENT_README.read_text(encoding="utf-8")))


def test_ac10_the_excluded_occupations_are_read_from_the_manifests() -> None:
    assert len(_demo_occupations()) == 4
    if DEVELOPMENT_README.is_file():
        assert len(_development_occupations()) == 4


def excluded_occupations_in_use(
    questions: Iterable[Question], cvs: Iterable[EvalCv], excluded: set[str]
) -> set[str]:
    """The occupations of the gold and of the eval CVs that are on the excluded list."""
    used = {uri for question in questions for uri in question.gold_uris}
    used |= {cv.occupation_uri for cv in cvs}
    return used & excluded


def test_ac10_no_question_asks_for_an_occupation_of_the_demo_cvs_or_of_m1() -> None:
    excluded = _demo_occupations()
    if DEVELOPMENT_README.is_file():
        excluded |= _development_occupations()

    assert excluded_occupations_in_use(load_questions(), load_eval_cvs(), excluded) == set()


def test_ac10_the_excluded_check_sees_a_gold_occupation_and_a_cv_occupation() -> None:
    questions, cvs = load_questions(), load_eval_cvs()
    gold_uri = questions[0].gold_uris[0]

    assert excluded_occupations_in_use(questions, cvs, {gold_uri}) == {gold_uri}
    assert excluded_occupations_in_use([], cvs, {cvs[0].occupation_uri}) == {cvs[0].occupation_uri}
