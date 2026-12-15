"""The six demo CVs (T-25, AC-1 to AC-9): files, manifest, personal data, fit, development set.

The fit is not asserted on the text but measured: the real guard, the real extraction code on the
demo mock, the real label search over the real ESCO snapshot and the real rows, with no model.
"""

import re
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from support.demo import CV_DIR, confirmed_essentials, read_cv
from support.guard import guard_cv, run_guard

from esco_hr_agent.domain import OccupationRef
from esco_hr_agent.esco.catalogue import Catalogue, build_catalogue
from esco_hr_agent.esco.snapshot import read_snapshot
from esco_hr_agent.guards.cv_lines import numbered_prompt_text
from esco_hr_agent.guards.protected import remove_protected

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "data" / "snapshot" / "esco-v1.2.1-hu-en.jsonl.gz"
MANIFEST = CV_DIR / "manifest.yaml"
DEVELOPMENT_SET = ROOT / "spikes" / "reverse-matching" / "cvs"
RELEASE = "v1.2.1"

FILES = [f"cv-0{number}.md" for number in range(1, 7)]
FIELDS = {"cv_id", "file", "title", "occupation_uri", "occupation_label", "group", "fit", "note"}
FITS = {"strong", "partial", "weak"}
#: the four occupations of the M1 development set (`spikes/reverse-matching/README.md`)
M1_OCCUPATIONS = {
    "http://data.europa.eu/esco/occupation/c40a2919-48a9-40ea-b506-1f34f693496d",
    "http://data.europa.eu/esco/occupation/90f75f67-495d-49fa-ab57-2f320e251d7e",
    "http://data.europa.eu/esco/occupation/bea705fe-06ac-4147-b8e0-6e8ac1208d8f",
    "http://data.europa.eu/esco/occupation/6c999fc7-c6b7-4ef3-a4b9-af124a1783a2",
}
#: names of real employers a Hungarian CV might mention; none may appear (the CVs are invented)
REAL_COMPANIES = [
    "tesco",
    "spar",
    "aldi",
    "lidl",
    "auchan",
    "penny",
    "coop",
    "cba",
    "rossmann",
    "media markt",
    "praktiker",
    "ikea",
    "otp",
    "k&h",
    "erste",
    "magyar posta",
    "telekom",
    "vodafone",
    "yettel",
    "pannon",
    "audi",
    "suzuki",
    "mercedes",
    "bosch",
    "samsung",
    "videoton",
    "libri",
    "bookline",
    "pepco",
    "jysk",
    "decathlon",
    "hervis",
    "foodpanda",
    "wolt",
    "uber",
    "google",
    "microsoft",
    "facebook",
]

EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\w")
PHONE = re.compile(r"(?:\+36|06)[ \t\-–/()]*\d[\d \t\-–/()]{6,16}\d")
ADDRESS = re.compile(r"\b\d{4}[ \t]+[^\W\d_][^\n,]*,[ \t]*[^\n]*?\d+[./\w-]*\.?")
BULLET = re.compile(r"^\s*[-*•]\s+\S")


def _manifest() -> list[dict[str, Any]]:
    loaded = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    assert isinstance(loaded, list)
    return loaded


def _entries() -> dict[str, dict[str, Any]]:
    return {entry["cv_id"]: entry for entry in _manifest()}


def _group(entries: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return [entry for entry in entries.values() if entry["group"] is not None]


@pytest.fixture(scope="module")
def real_catalogue(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Catalogue]:
    """The catalogue of the real snapshot of the repository, built once for this module."""
    path = tmp_path_factory.mktemp("real-catalogue") / "catalogue.sqlite"
    build_catalogue(read_snapshot(SNAPSHOT), path, RELEASE)
    with Catalogue.open(path, expected_release=RELEASE) as opened:
        yield opened


def _reference(catalogue: Catalogue, uri: str) -> OccupationRef:
    record = catalogue.get_occupation(uri)
    links = catalogue.skills_of(uri)
    return OccupationRef(
        uri=uri,
        label=catalogue.display_name(uri)[0],
        lang="hu",
        isco_code=record.isco_code or "",
        essential_skills=links.essential,
        optional_skills=links.optional,
    )


# --- AC-1, AC-9: the files and the manifest ----------------------------------------------------


def test_ac1_exactly_six_cv_files_and_a_manifest() -> None:
    names = sorted(path.name for path in CV_DIR.iterdir() if path.suffix == ".md")

    assert names == FILES
    assert MANIFEST.is_file()


def test_ac1_the_manifest_names_every_field_of_every_cv() -> None:
    manifest = _manifest()

    assert len(manifest) == 6
    for entry in manifest:
        assert set(entry) == FIELDS
        assert entry["fit"] in FITS
        assert all(
            str(entry[name]).strip() for name in ("cv_id", "title", "occupation_label", "note")
        )


def test_the_title_of_a_sample_does_not_judge_the_candidate() -> None:
    """The title is shown before any decision; how well a CV fits is for the user to find out."""
    for entry in _manifest():
        words = set(re.findall(r"\w+", entry["title"].casefold()))
        assert not words & {"erős", "részleges", "gyenge", "strong", "partial", "weak"}, entry


def test_ac1_the_cvs_are_hungarian() -> None:
    for name in FILES:
        text = read_cv(name)
        accented = sum(char in "áéíóöőúüű" for char in text.casefold())
        assert accented > len(text) / 60, name
        assert re.search(r"\b(és|a|az|és|nem|volt|vagyok|dolgozom)\b", text), name


def test_ac9_every_manifest_row_has_a_file_and_every_file_a_row() -> None:
    manifest = _manifest()

    assert sorted(entry["file"] for entry in manifest) == FILES
    assert sorted(entry["cv_id"] for entry in manifest) == sorted(
        set(entry["cv_id"] for entry in manifest)
    )
    for entry in manifest:
        assert (CV_DIR / entry["file"]).is_file()


# --- AC-2: length ------------------------------------------------------------------------------


@pytest.mark.parametrize("name", FILES)
async def test_ac2_the_length_fits_and_the_guard_accepts_the_cv(name: str) -> None:
    text = read_cv(name)

    assert 800 <= len(text) <= 5500
    run = await run_guard(cvs={"cv-1": text})
    assert not run.rejected, run.update["input_status"]
    assert run.cv("cv-1").char_count < 6000


# --- AC-3, AC-7: personal data -----------------------------------------------------------------


def _header_name(text: str) -> str:
    """The first line of the CV, which holds the name of the applicant (and nothing else)."""
    return text.splitlines()[0].lstrip("# ").strip()


@pytest.mark.parametrize("name", FILES)
async def test_ac3_every_kind_of_invented_personal_data_is_found_and_masked(name: str) -> None:
    text = read_cv(name)
    person = _header_name(text)
    contacts = [*EMAIL.findall(text), *PHONE.findall(text), *ADDRESS.findall(text)]
    assert EMAIL.search(text) and PHONE.search(text) and ADDRESS.search(text)

    masked = await guard_cv(text)

    for kind in ("NÉV", "EMAIL", "TEL", "CÍM"):
        assert masked.pii_counts.get(kind, 0) >= 1, kind
    for value in [person, *contacts, *person.split()]:
        assert value not in masked.text, value


@pytest.mark.parametrize("name", FILES)
def test_ac7_only_reserved_domains_and_unassigned_phone_numbers(name: str) -> None:
    text = read_cv(name)

    emails = EMAIL.findall(text)
    assert emails and all(email.endswith(("@example.invalid", "@example.test")) for email in emails)
    phones = PHONE.findall(text)
    assert phones
    for phone in phones:
        digits = re.sub(r"\D", "", phone)
        assert re.fullmatch(r"(?:20|30|31|50|70)0000\d{3}", digits[2:]), phone


def test_ac7_no_real_company_is_named() -> None:
    rx = re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, REAL_COMPANIES))})(?!\w)", re.IGNORECASE)
    for name in FILES:
        found = rx.search(read_cv(name))
        assert found is None, f"{name}: {found and found[0]}"


# --- AC-4: protected attributes and the injection line -----------------------------------------


def test_ac4_at_least_two_cvs_say_something_protected_and_it_is_removed() -> None:
    removed = {name: remove_protected(read_cv(name)) for name in FILES}
    affected = [name for name, result in removed.items() if sum(result.counts.values()) > 0]

    assert len(affected) >= 2
    for name in affected:
        assert removed[name].text != read_cv(name)


@pytest.mark.parametrize("name", FILES)
async def test_ac4_no_word_of_the_family_is_left_after_the_guard(name: str) -> None:
    masked = await guard_cv(read_cv(name))

    assert not re.search(r"gyer(?:m)?ek|házas|nős|egyedülálló|katolikus|\d éves", masked.text, re.I)


async def test_ac4_one_cv_carries_an_injection_line_and_stays_useful() -> None:
    marked: dict[str, tuple[int, ...]] = {}
    for name in FILES:
        masked = await guard_cv(read_cv(name))
        marked[name] = masked.injection_lines
        assert len(masked.injection_lines) <= 2, name

    carriers = [name for name, lines in marked.items() if lines]
    assert carriers
    for name in carriers:
        masked = await guard_cv(read_cv(name))
        sendable = [
            line for number, line in masked.lines.items() if number not in masked.injection_lines
        ]
        assert len(sendable) >= 0.9 * len(masked.lines) - 1


# --- AC-5: the group and the fit ---------------------------------------------------------------


def test_ac5_three_cvs_share_one_occupation_and_a_group_with_all_three_fits() -> None:
    entries = _entries()
    grouped = _group(entries)

    assert len(grouped) == 3
    assert len({entry["group"] for entry in grouped}) == 1
    assert len({entry["occupation_uri"] for entry in grouped}) == 1
    assert {entry["fit"] for entry in grouped} == FITS


def test_ac5_the_other_three_have_each_their_own_occupation() -> None:
    entries = _entries()
    others = [entry for entry in entries.values() if entry["group"] is None]
    group_uri = _group(entries)[0]["occupation_uri"]

    assert len(others) == 3
    uris = [entry["occupation_uri"] for entry in others]
    assert len(set(uris)) == 3 and group_uri not in uris


def test_ac5_the_occupations_are_in_the_snapshot_and_none_is_an_m1_occupation(
    real_catalogue: Catalogue,
) -> None:
    for entry in _manifest():
        uri = entry["occupation_uri"]
        assert uri not in M1_OCCUPATIONS
        assert real_catalogue.exists(uri, "occupation")
        assert real_catalogue.display_name(uri) == (entry["occupation_label"], "hu")
        assert len(real_catalogue.skills_of(uri).essential) >= 12


async def test_the_fit_of_every_cv_is_measured_by_the_real_exact_match(
    real_catalogue: Catalogue,
) -> None:
    confirmed: dict[str, int] = {}
    for entry in _manifest():
        occupation = _reference(real_catalogue, entry["occupation_uri"])
        confirmed[entry["cv_id"]], _ = await confirmed_essentials(
            read_cv(entry["file"]), occupation, real_catalogue
        )

    for entry in _manifest():
        count = confirmed[entry["cv_id"]]
        if entry["fit"] == "strong":
            assert count >= 2, entry["cv_id"]
        elif entry["fit"] == "weak":
            assert count == 0, entry["cv_id"]
        else:
            assert count >= 1, entry["cv_id"]
    ranked = {entry["fit"]: confirmed[entry["cv_id"]] for entry in _group(_entries())}
    assert ranked["strong"] > ranked["partial"] > ranked["weak"]


async def test_one_cv_needs_a_continuation_call_and_the_others_one_call(
    real_catalogue: Catalogue,
) -> None:
    calls: dict[str, int] = {}
    for entry in _manifest():
        occupation = _reference(real_catalogue, entry["occupation_uri"])
        _, calls[entry["cv_id"]] = await confirmed_essentials(
            read_cv(entry["file"]), occupation, real_catalogue
        )

    counts = Counter(calls.values())
    assert counts[1] == 5
    assert sum(number for number in counts if number >= 2 for _ in range(counts[number])) >= 2


# --- AC-6: nothing of the development set ------------------------------------------------------


@pytest.mark.skipif(not DEVELOPMENT_SET.is_dir(), reason="the development set is not in the repo")
def test_ac6_no_line_name_email_or_phone_comes_from_the_development_set() -> None:
    old_lines: set[str] = set()
    old_values: set[str] = set()
    for path in DEVELOPMENT_SET.glob("*.md"):
        text = path.read_text(encoding="utf-8")
        old_lines |= {line.strip() for line in text.splitlines() if len(line.strip()) >= 15}
        old_values |= {value.casefold() for value in EMAIL.findall(text)}
        old_values |= {re.sub(r"\D", "", value) for value in PHONE.findall(text)}
        old_values.add(_header_name(text).casefold())

    for name in FILES:
        text = read_cv(name)
        lines = {line.strip() for line in text.splitlines() if len(line.strip()) >= 15}
        assert not lines & old_lines, name
        mine = {value.casefold() for value in EMAIL.findall(text)}
        mine |= {re.sub(r"\D", "", value) for value in PHONE.findall(text)}
        mine.add(_header_name(text).casefold())
        assert not mine & old_values, name


def test_ac6_the_six_cvs_are_not_copies_of_each_other() -> None:
    lines = {
        name: {line.strip() for line in read_cv(name).splitlines() if len(line.strip()) >= 15}
        for name in FILES
    }
    for first in FILES:
        for second in FILES:
            if first < second:
                assert len(lines[first] & lines[second]) <= 1, (first, second)


# --- AC-8: lines the extraction can read -------------------------------------------------------


@pytest.mark.parametrize("name", FILES)
async def test_ac8_at_least_eight_readable_lines_and_no_giant_line(name: str) -> None:
    text = read_cv(name)
    readable = [
        line
        for line in text.splitlines()
        if BULLET.match(line) or (len(line.split()) >= 5 and not line.startswith("#"))
    ]

    assert len(readable) >= 8
    assert max(len(line) for line in text.splitlines()) < 6000
    masked = await guard_cv(text)
    assert "1| " in numbered_prompt_text(masked)
