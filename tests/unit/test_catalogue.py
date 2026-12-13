"""The read-only ESCO catalogue (T-02, AC-5 to AC-11)."""

import sqlite3
import unicodedata
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from support import esco as fixture

from esco_hr_agent.esco.catalogue import (
    Catalogue,
    CatalogueClosedError,
    CatalogueCorruptError,
    CatalogueMissing,
    CatalogueReleaseError,
    SkillLinks,
    UnknownUri,
    build_catalogue,
    normalise_label,
)
from esco_hr_agent.esco.models import Kind, LabelLists, Occupation, Skill

RELEASE = fixture.MINI_RELEASE


@pytest.fixture
def catalogue(tmp_path: Path) -> Iterator[Catalogue]:
    with fixture.mini_catalogue(tmp_path) as opened:
        yield opened


def built(tmp_path: Path, name: str = "catalogue.sqlite") -> Path:
    path = tmp_path / name
    build_catalogue(fixture.mini_records(), path, RELEASE)
    return path


# AC-5: building and opening


def test_a_catalogue_is_built_and_opened_read_only(tmp_path: Path) -> None:
    with Catalogue.open(built(tmp_path), expected_release=RELEASE) as opened:
        assert opened.release == RELEASE
        assert opened.exists(fixture.COOK)


def test_the_catalogue_cannot_be_written(catalogue: Catalogue) -> None:
    connection = catalogue._connection
    assert connection is not None
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        connection.execute("DELETE FROM concept")
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        connection.execute("INSERT INTO meta VALUES ('x', 'y')")


def test_building_leaves_only_the_catalogue_file(tmp_path: Path) -> None:
    built(tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["catalogue.sqlite"]


def test_building_creates_the_missing_folder(tmp_path: Path) -> None:
    path = tmp_path / "data" / "index" / "catalogue.sqlite"
    build_catalogue(fixture.mini_records(), path, RELEASE)
    assert path.is_file()


def test_a_failed_build_leaves_no_file(tmp_path: Path) -> None:
    records = fixture.mini_records()
    path = tmp_path / "catalogue.sqlite"
    with pytest.raises(ValueError, match="ismétlődő"):
        build_catalogue([*records, records[0]], path, RELEASE)
    assert list(tmp_path.iterdir()) == []


def test_a_failed_build_keeps_the_previous_catalogue(tmp_path: Path) -> None:
    path = built(tmp_path)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="ismétlődő"):
        build_catalogue([fixture.mini_records()[0]] * 2, path, "v9")
    assert path.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["catalogue.sqlite"]


def test_a_skill_that_is_essential_and_optional_fails_the_build(tmp_path: Path) -> None:
    occupation = Occupation.model_validate(
        {
            "uri": "o",
            "preferred_label": {"hu": "a"},
            "esco_code": "1",
            "essential_skills": ["s"],
            "optional_skills": ["s"],
        }
    )
    with pytest.raises(ValueError, match="kötelező és opcionális"):
        build_catalogue([occupation], tmp_path / "c.sqlite", RELEASE)
    assert list(tmp_path.iterdir()) == []


def test_a_catalogue_replaces_an_older_one(tmp_path: Path) -> None:
    path = built(tmp_path)
    build_catalogue(fixture.mini_records(), path, "v1.3.0")
    with Catalogue.open(path, expected_release="v1.3.0") as opened:
        assert opened.release == "v1.3.0"


@pytest.mark.parametrize("folder", ["with space", "árvíztűrő tükörfúrógép", "a#b c%20d&e+f"])
def test_paths_with_spaces_and_non_ascii_characters_open(tmp_path: Path, folder: str) -> None:
    path = built(tmp_path / folder)
    with Catalogue.open(path, expected_release=RELEASE) as opened:
        assert opened.exists(fixture.COOK)


# AC-6: opening fails closed (negative)


def test_a_missing_file_is_reported_and_not_created(tmp_path: Path) -> None:
    path = tmp_path / "catalogue.sqlite"
    with pytest.raises(CatalogueMissing, match="hiányzik"):
        Catalogue.open(path, expected_release=RELEASE)
    assert not path.exists()
    assert list(tmp_path.iterdir()) == []


def test_a_folder_instead_of_a_file_is_missing(tmp_path: Path) -> None:
    with pytest.raises(CatalogueMissing):
        Catalogue.open(tmp_path, expected_release=RELEASE)


def test_another_release_is_reported_with_both_releases(tmp_path: Path) -> None:
    path = built(tmp_path)
    with pytest.raises(CatalogueReleaseError, match="más kiadású") as error:
        Catalogue.open(path, expected_release="v1.2.0")
    assert RELEASE in str(error.value)
    assert "v1.2.0" in str(error.value)


def test_a_file_that_is_not_sqlite_is_a_clear_error(tmp_path: Path) -> None:
    path = tmp_path / "catalogue.sqlite"
    path.write_text("ez nem adatbázis\n" * 20, encoding="utf-8")
    with pytest.raises(CatalogueCorruptError, match="nem ESCO-katalógus"):
        Catalogue.open(path, expected_release=RELEASE)


def test_an_empty_file_is_a_clear_error_and_stays_empty(tmp_path: Path) -> None:
    path = tmp_path / "catalogue.sqlite"
    path.write_bytes(b"")
    with pytest.raises(CatalogueCorruptError, match="nem ESCO-katalógus"):
        Catalogue.open(path, expected_release=RELEASE)
    assert path.read_bytes() == b""


def test_a_sqlite_file_without_a_meta_table_is_a_clear_error(tmp_path: Path) -> None:
    path = tmp_path / "other.sqlite"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE something (x TEXT)")
    connection.close()
    with pytest.raises(CatalogueCorruptError, match="meta"):
        Catalogue.open(path, expected_release=RELEASE)


def test_a_meta_table_without_a_release_is_a_clear_error(tmp_path: Path) -> None:
    path = tmp_path / "other.sqlite"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    connection.close()
    with pytest.raises(CatalogueCorruptError, match="kiadás"):
        Catalogue.open(path, expected_release=RELEASE)


def test_a_failed_open_does_not_keep_the_file_locked(tmp_path: Path) -> None:
    path = built(tmp_path)
    with pytest.raises(CatalogueReleaseError):
        Catalogue.open(path, expected_release="v0")
    path.unlink()
    assert not path.exists()


# Closing


def test_close_releases_the_file_so_it_can_be_deleted(tmp_path: Path) -> None:
    path = built(tmp_path)
    opened = Catalogue.open(path, expected_release=RELEASE)
    opened.close()
    path.unlink()
    assert not path.exists()


def test_the_context_manager_closes_the_catalogue(tmp_path: Path) -> None:
    path = built(tmp_path)
    with Catalogue.open(path, expected_release=RELEASE) as opened:
        pass
    with pytest.raises(CatalogueClosedError, match="zárva"):
        opened.exists(fixture.COOK)
    path.unlink()


def test_close_can_be_called_twice(tmp_path: Path) -> None:
    opened = Catalogue.open(built(tmp_path), expected_release=RELEASE)
    opened.close()
    opened.close()


# AC-7: lookups


def test_get_occupation_returns_the_whole_record(catalogue: Catalogue) -> None:
    expected = next(r for r in fixture.mini_records() if r.uri == fixture.COOK)
    assert catalogue.get_occupation(fixture.COOK) == expected
    cook = catalogue.get_occupation(fixture.COOK)
    assert cook.preferred_label.hu == "szakács"
    assert cook.preferred_label.en == "cook"
    assert "főszakács" in cook.alt_labels.hu
    assert cook.description.hu is not None
    assert tuple(cook.essential_skills) == fixture.COOK_ESSENTIAL
    assert tuple(cook.optional_skills) == fixture.COOK_OPTIONAL


def test_get_skill_returns_the_whole_record(catalogue: Catalogue) -> None:
    skill = catalogue.get_skill(fixture.COOK_ESSENTIAL[0])
    assert isinstance(skill, Skill)
    assert skill.preferred_label.hu == "ételek elkészítése"
    assert skill.skill_type == "skill"
    assert skill.description.en is not None


def test_every_fixture_record_is_returned_unchanged(catalogue: Catalogue) -> None:
    for record in fixture.mini_records():
        if isinstance(record, Occupation):
            assert catalogue.get_occupation(record.uri) == record
        else:
            assert catalogue.get_skill(record.uri) == record


def test_exists_with_and_without_a_kind(catalogue: Catalogue) -> None:
    skill = fixture.COOK_ESSENTIAL[0]
    assert catalogue.exists(fixture.COOK)
    assert catalogue.exists(fixture.COOK, "occupation")
    assert not catalogue.exists(fixture.COOK, "skill")
    assert catalogue.exists(skill)
    assert catalogue.exists(skill, "skill")
    assert not catalogue.exists(skill, "occupation")
    assert not catalogue.exists(fixture.UNKNOWN_URI)
    assert not catalogue.exists("")


def test_uris_of_lists_the_uris_of_one_kind_sorted(catalogue: Catalogue) -> None:
    records = fixture.mini_records()
    for kind in ("occupation", "skill"):
        expected = tuple(sorted(r.uri for r in records if r.kind == kind))
        assert catalogue.uris_of(kind) == expected
    assert len(catalogue.uris_of("occupation")) == fixture.OCCUPATION_COUNT
    assert len(catalogue.uris_of("skill")) == fixture.SKILL_COUNT


def test_uris_of_on_a_closed_catalogue_is_an_error(tmp_path: Path) -> None:
    opened = Catalogue.open(built(tmp_path), expected_release=RELEASE)
    opened.close()
    with pytest.raises(CatalogueClosedError):
        opened.uris_of("skill")


def test_skills_of_gives_essential_and_optional_separately_in_order(
    catalogue: Catalogue,
) -> None:
    links = catalogue.skills_of(fixture.COOK)
    assert links == SkillLinks(fixture.COOK_ESSENTIAL, fixture.COOK_OPTIONAL)
    assert links.essential == fixture.COOK_ESSENTIAL
    assert links.optional == fixture.COOK_OPTIONAL


def test_skills_of_agrees_with_the_record_for_every_occupation(catalogue: Catalogue) -> None:
    for record in fixture.mini_records():
        if isinstance(record, Occupation):
            links = catalogue.skills_of(record.uri)
            assert list(links.essential) == record.essential_skills
            assert list(links.optional) == record.optional_skills


# AC-8: unknown URIs (negative)


def test_unknown_uri_for_both_kinds(catalogue: Catalogue) -> None:
    with pytest.raises(UnknownUri, match="Ismeretlen") as occupation_error:
        catalogue.get_occupation(fixture.UNKNOWN_URI)
    with pytest.raises(UnknownUri, match="Ismeretlen"):
        catalogue.get_skill(fixture.UNKNOWN_URI)
    assert occupation_error.value.uri == fixture.UNKNOWN_URI


def test_a_uri_of_the_other_kind_is_unknown(catalogue: Catalogue) -> None:
    with pytest.raises(UnknownUri):
        catalogue.get_occupation(fixture.COOK_ESSENTIAL[0])
    with pytest.raises(UnknownUri):
        catalogue.get_skill(fixture.COOK)


def test_skills_of_an_unknown_occupation_or_a_skill_is_unknown(catalogue: Catalogue) -> None:
    with pytest.raises(UnknownUri):
        catalogue.skills_of(fixture.UNKNOWN_URI)
    with pytest.raises(UnknownUri):
        catalogue.skills_of(fixture.COOK_ESSENTIAL[0])


def test_display_name_of_an_unknown_uri_is_unknown(catalogue: Catalogue) -> None:
    with pytest.raises(UnknownUri):
        catalogue.display_name(fixture.UNKNOWN_URI)


# AC-9: normalisation and exact matches


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Szakács", "szakács"),
        ("  szoftver   fejlesztő  ", "szoftver fejlesztő"),
        ("szoftver\t\nfejlesztő", "szoftver fejlesztő"),
        ('"szakács"', "szakács"),
        ("(szakács).", "szakács"),
        ("[szakács];:!?", "szakács"),
        ("- szakács –", "szakács"),
        ("'szakács'", "szakács"),
        ("„Szakács”", "szakács"),
        ("»szakács« …", "szakács"),
        ("“cook” —", "cook"),
        ("\u2018cook\u2019", "cook"),
        ("c++, java", "c++, java"),
        ("e-mail írása", "e-mail írása"),
        # ESCO writes 223 Hungarian skill names with a non-breaking hyphen; people type "-"
        ("fül\u2011orr\u2011gégészet", "fül-orr-gégészet"),
        ("pick\u2010up", "pick-up"),
        ("csecsemő\u2014 és gyermekgyógyászat", "csecsemő- és gyermekgyógyászat"),
        ("tanár\u2013diák", "tanár-diák"),
        ("\u200bpublic relations\u00a0consultant", "public relations consultant"),
        ("szoft\u00adver", "szoftver"),
        ("ŐÚŰ", "őúű"),
        ("", ""),
        (" .,;: ", ""),
    ],
)
def test_normalise_label(text: str, expected: str) -> None:
    assert normalise_label(text) == expected


def test_normalise_label_unifies_nfd_and_nfc() -> None:
    nfc = "Pénztáros"
    nfd = unicodedata.normalize("NFD", nfc)
    assert nfd != nfc
    assert normalise_label(nfd) == normalise_label(nfc) == "pénztáros"


def test_exact_matches_cover_every_label_kind_and_language(catalogue: Catalogue) -> None:
    cook = frozenset({fixture.COOK})
    assert catalogue.exact_matches("occupation", "szakács") == cook  # hu preferred
    assert catalogue.exact_matches("occupation", "főszakács") == cook  # hu alternative
    assert catalogue.exact_matches("occupation", "cook") == cook  # en preferred
    assert catalogue.exact_matches("occupation", "kitchen cook") == cook  # en alternative


def test_exact_matches_are_per_kind(catalogue: Catalogue) -> None:
    assert catalogue.exact_matches("skill", "szakács") == frozenset()
    assert catalogue.exact_matches("occupation", "ételek elkészítése") == frozenset()
    assert catalogue.exact_matches("skill", "ételek elkészítése") == frozenset(
        {fixture.COOK_ESSENTIAL[0]}
    )


def test_no_match_and_empty_text_give_an_empty_set(catalogue: Catalogue) -> None:
    assert catalogue.exact_matches("occupation", "csillagász") == frozenset()
    assert catalogue.exact_matches("occupation", "") == frozenset()
    assert catalogue.exact_matches("occupation", " . ") == frozenset()


def test_a_partial_label_is_not_a_match(catalogue: Catalogue) -> None:
    assert catalogue.exact_matches("occupation", "szoftver") == frozenset()
    assert catalogue.exact_matches("occupation", "szakácsok") == frozenset()


def test_within_restricts_the_result(catalogue: Catalogue) -> None:
    both = {fixture.SHOP_ASSISTANT, fixture.CASHIER}
    assert catalogue.exact_matches("occupation", "pénztáros") == both
    only = catalogue.exact_matches("occupation", "pénztáros", within={fixture.CASHIER})
    assert only == {fixture.CASHIER}
    outside = catalogue.exact_matches("occupation", "pénztáros", within={fixture.COOK})
    assert outside == frozenset()
    assert catalogue.exact_matches("occupation", "pénztáros", within=[]) == frozenset()


# AC-10: shared labels


def test_a_label_of_two_skills_gives_two_uris(catalogue: Catalogue) -> None:
    expected = {fixture.SKILL_SERVE_CUSTOMERS, fixture.SKILL_INFORM_CUSTOMERS}
    assert catalogue.exact_matches("skill", fixture.SKILL_SHARED_LABEL) == expected


def test_an_alternative_label_equal_to_another_preferred_label_gives_two_uris(
    catalogue: Catalogue,
) -> None:
    found = catalogue.exact_matches("occupation", fixture.OCCUPATION_SHARED_LABEL)
    assert found == {fixture.SHOP_ASSISTANT, fixture.CASHIER}


def test_a_messy_query_gives_the_same_uris_as_the_clean_one(catalogue: Catalogue) -> None:
    clean = catalogue.exact_matches("skill", fixture.SKILL_SHARED_LABEL)
    messy = unicodedata.normalize("NFD", "  VEVŐK   Kiszolgálása. ")
    assert messy != fixture.SKILL_SHARED_LABEL
    assert catalogue.exact_matches("skill", messy) == clean
    single = catalogue.exact_matches("occupation", unicodedata.normalize("NFD", " SZAKÁCS!  "))
    assert single == {fixture.COOK}


def test_a_label_used_twice_by_one_concept_gives_one_uri(catalogue: Catalogue) -> None:
    assert catalogue.exact_matches("skill", "food allergens") == {fixture.SKILL_FALLBACK}


# AC-11: display names


def test_display_name_is_the_hungarian_label(catalogue: Catalogue) -> None:
    assert catalogue.display_name(fixture.COOK) == ("szakács", "hu")
    assert catalogue.display_name(fixture.COOK_ESSENTIAL[0]) == ("ételek elkészítése", "hu")


def test_display_name_marks_the_english_fallback(catalogue: Catalogue) -> None:
    assert catalogue.display_name(fixture.SKILL_FALLBACK) == (fixture.SKILL_FALLBACK_LABEL, "en")


# Threads


def test_one_catalogue_can_be_read_from_several_threads(catalogue: Catalogue) -> None:
    occupations = [r for r in fixture.mini_records() if isinstance(r, Occupation)]

    def work(number: int) -> bool:
        occupation = occupations[number % len(occupations)]
        links = catalogue.skills_of(occupation.uri)
        ok = list(links.essential) == occupation.essential_skills
        ok &= catalogue.get_occupation(occupation.uri) == occupation
        ok &= catalogue.exists(links.essential[0], "skill")
        ok &= catalogue.display_name(occupation.uri)[1] == "hu"
        ok &= catalogue.exact_matches("skill", fixture.SKILL_SHARED_LABEL) == {
            fixture.SKILL_SERVE_CUSTOMERS,
            fixture.SKILL_INFORM_CUSTOMERS,
        }
        return ok

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(work, range(400)))
    assert all(results)


def test_closing_while_threads_read_fails_cleanly(tmp_path: Path) -> None:
    opened = fixture.mini_catalogue(tmp_path)

    def work(_: int) -> str:
        try:
            opened.get_occupation(fixture.COOK)
        except CatalogueClosedError:
            return "closed"
        return "ok"

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(work, number) for number in range(100)]
        opened.close()
        assert {future.result() for future in futures} <= {"ok", "closed"}


# Broken data (negative)


def occupation_with(essential: list[str]) -> Occupation:
    return Occupation.model_validate(
        {
            "uri": "o",
            "preferred_label": {"hu": "a"},
            "esco_code": "1",
            "essential_skills": essential,
        }
    )


def test_a_skill_listed_twice_fails_the_build_with_a_clear_error(tmp_path: Path) -> None:
    skill = Skill.model_validate({"uri": "s", "preferred_label": {"hu": "b"}})
    with pytest.raises(ValueError, match="kétszer"):
        build_catalogue([occupation_with(["s", "s"]), skill], tmp_path / "c.sqlite", RELEASE)
    assert list(tmp_path.iterdir()) == []


def test_a_relation_to_an_unknown_skill_fails_the_build(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="ismeretlen készség") as error:
        build_catalogue([occupation_with(["missing"])], tmp_path / "c.sqlite", RELEASE)
    assert "missing" in str(error.value)


def test_a_relation_to_an_occupation_fails_the_build(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="ismeretlen készség"):
        build_catalogue([occupation_with(["o"])], tmp_path / "c.sqlite", RELEASE)


def test_a_damaged_catalogue_is_a_catalogue_error_at_query_time(tmp_path: Path) -> None:
    path = built(tmp_path)
    connection = sqlite3.connect(path)
    connection.execute("UPDATE concept SET record = '{}'")
    connection.execute("DROP TABLE label")
    connection.commit()
    connection.close()
    with Catalogue.open(path, expected_release=RELEASE) as opened:
        with pytest.raises(CatalogueCorruptError):
            opened.get_occupation(fixture.COOK)
        with pytest.raises(CatalogueCorruptError):
            opened.exact_matches("occupation", "szakács")


# AC-13 (T-04): preferred_only


@pytest.mark.parametrize(
    ("kind", "text", "everywhere", "preferred_only"),
    [
        # "pénztáros": primary label of the cashier, alternative label of the shop assistant
        ("occupation", "pénztáros", {fixture.SHOP_ASSISTANT, fixture.CASHIER}, {fixture.CASHIER}),
        ("occupation", "Pénztáros!", {fixture.SHOP_ASSISTANT, fixture.CASHIER}, {fixture.CASHIER}),
        # primary labels, Hungarian and English
        ("occupation", "szakács", {fixture.COOK}, {fixture.COOK}),
        ("occupation", "cook", {fixture.COOK}, {fixture.COOK}),
        ("occupation", "waiter/waitress", {fixture.WAITER}, {fixture.WAITER}),
        ("occupation", "bolti eladó", {fixture.SHOP_ASSISTANT}, {fixture.SHOP_ASSISTANT}),
        # alternative labels only: Hungarian and English
        ("occupation", "felszolgáló", {fixture.WAITER}, set()),
        ("occupation", "eladó", {fixture.SHOP_ASSISTANT}, set()),
        ("occupation", "kitchen cook", {fixture.COOK}, set()),
        ("occupation", "waitress", {fixture.WAITER}, set()),
        # the same holds for skills
        (
            "skill",
            "ételek tányérra rendezése",
            {fixture.COOK_OPTIONAL[0]},
            {fixture.COOK_OPTIONAL[0]},
        ),
        ("skill", "present food on plates", {fixture.COOK_OPTIONAL[0]}, {fixture.COOK_OPTIONAL[0]}),
        ("skill", "tálalás", {fixture.COOK_OPTIONAL[0]}, set()),
        ("skill", "plate food", {fixture.COOK_OPTIONAL[0]}, set()),
        (
            "skill",
            fixture.SKILL_SHARED_LABEL,
            {fixture.SKILL_SERVE_CUSTOMERS, fixture.SKILL_INFORM_CUSTOMERS},
            set(),
        ),
        # a Hungarian label that is the English fallback copy is still the primary label
        ("skill", fixture.SKILL_FALLBACK_LABEL, {fixture.SKILL_FALLBACK}, {fixture.SKILL_FALLBACK}),
        ("skill", "allergens in food", {fixture.SKILL_FALLBACK}, set()),
        # nothing and nonsense
        ("occupation", "", set(), set()),
        ("occupation", "csillagász", set(), set()),
    ],
)
def test_preferred_only_keeps_only_primary_labels(
    catalogue: Catalogue,
    kind: Kind,
    text: str,
    everywhere: set[str],
    preferred_only: set[str],
) -> None:
    assert catalogue.exact_matches(kind, text) == everywhere
    assert catalogue.exact_matches(kind, text, preferred_only=False) == everywhere
    assert catalogue.exact_matches(kind, text, preferred_only=True) == preferred_only


def test_preferred_only_combines_with_within(catalogue: Catalogue) -> None:
    both = {fixture.SHOP_ASSISTANT, fixture.CASHIER}
    assert catalogue.exact_matches(
        "occupation", "pénztáros", {fixture.CASHIER}, preferred_only=True
    ) == {fixture.CASHIER}
    assert (
        catalogue.exact_matches(
            "occupation", "pénztáros", {fixture.SHOP_ASSISTANT}, preferred_only=True
        )
        == frozenset()
    )
    assert (
        catalogue.exact_matches("occupation", "pénztáros", [], preferred_only=True) == frozenset()
    )
    assert catalogue.exact_matches("occupation", "pénztáros", both, preferred_only=True) == {
        fixture.CASHIER
    }


def test_a_label_that_is_both_primary_and_alternative_of_one_concept_is_primary(
    tmp_path: Path,
) -> None:
    records = fixture.mini_records()
    changed: list[Occupation | Skill] = []
    for record in records:
        if record.uri == fixture.COOK and isinstance(record, Occupation):
            labels = LabelLists(
                hu=[*record.alt_labels.hu, record.preferred_label.hu],
                en=[*record.alt_labels.en, record.preferred_label.en or ""],
            )
            record = record.model_copy(update={"alt_labels": labels})
        changed.append(record)
    path = tmp_path / "duplicated.sqlite"
    build_catalogue(changed, path, RELEASE)

    with Catalogue.open(path, expected_release=RELEASE) as opened:
        assert opened.exact_matches("occupation", "szakács", preferred_only=True) == {fixture.COOK}
        assert opened.exact_matches("occupation", "cook", preferred_only=True) == {fixture.COOK}
        assert opened.exact_matches("occupation", "chef", preferred_only=True) == frozenset()


# STATUS Q97: paired names ("pincér/pincérnő")


def _renamed(names: dict[str, str], alternatives: dict[str, list[str]]) -> list[Occupation | Skill]:
    """The mini records with other Hungarian names for some concepts."""
    changed: list[Occupation | Skill] = []
    for record in fixture.mini_records():
        label = record.preferred_label
        if record.uri in names:
            label = label.model_copy(update={"hu": names[record.uri]})
        labels = LabelLists(
            hu=alternatives.get(record.uri, list(record.alt_labels.hu)), en=record.alt_labels.en
        )
        changed.append(record.model_copy(update={"preferred_label": label, "alt_labels": labels}))
    return changed


def _primary(tmp_path: Path, records: list[Occupation | Skill], text: str, kind: Kind) -> set[str]:
    path = tmp_path / "paired.sqlite"
    build_catalogue(records, path, RELEASE)
    with Catalogue.open(path, expected_release=RELEASE) as opened:
        return set(opened.exact_matches(kind, text, preferred_only=True))


@pytest.mark.parametrize("text", ["pincér", "Pincérnő", "pincér/pincérnő"])
def test_both_names_of_a_pair_are_primary_names(tmp_path: Path, text: str) -> None:
    records = _renamed({fixture.WAITER: "pincér/pincérnő"}, {fixture.WAITER: ["pincér"]})
    assert _primary(tmp_path, records, text, "occupation") == {fixture.WAITER}


@pytest.mark.parametrize("others_primary", [True, False])
@pytest.mark.parametrize("reverse", [True, False])
def test_a_half_name_that_another_occupation_also_has_is_not_primary(
    tmp_path: Path, others_primary: bool, reverse: bool
) -> None:
    """ "portás" is also the name of another occupation, so the user is still asked."""
    names = {fixture.WAITER: "portás/portásnő"}
    alternatives: dict[str, list[str]] = {}
    if others_primary:
        names[fixture.COOK] = "portás"
    else:
        alternatives[fixture.COOK] = ["portás"]
    records = _renamed(names, alternatives)
    if reverse:
        records.reverse()

    expected = {fixture.COOK} if others_primary else set()
    assert _primary(tmp_path, records, "portás", "occupation") == expected
    assert _primary(tmp_path, records, "portásnő", "occupation") == {fixture.WAITER}
    with Catalogue.open(tmp_path / "paired.sqlite", expected_release=RELEASE) as opened:
        assert opened.exact_matches("occupation", "portás") == {fixture.COOK, fixture.WAITER}


def test_two_pairs_that_share_a_name_are_both_offered(tmp_path: Path) -> None:
    records = _renamed({fixture.WAITER: "host/hostess", fixture.COOK: "gazda/hostess"}, {})
    assert _primary(tmp_path, records, "hostess", "occupation") == set()
    assert _primary(tmp_path, records, "gazda", "occupation") == {fixture.COOK}


@pytest.mark.parametrize(
    ("name", "part"),
    [
        ("üzemek irányítója/vezetője", "vezetője"),  # a phrase, not a pair of names
        ("a/b/c", "a"),
    ],
)
def test_only_a_pair_of_single_words_is_split(tmp_path: Path, name: str, part: str) -> None:
    records = _renamed({fixture.WAITER: name}, {fixture.WAITER: []})
    assert _primary(tmp_path, records, part, "occupation") == set()
    assert _primary(tmp_path, records, name, "occupation") == {fixture.WAITER}


def test_a_skill_name_is_never_split(tmp_path: Path) -> None:
    records = _renamed({fixture.SKILL_SERVE_CUSTOMERS: "be/ki"}, {})
    assert _primary(tmp_path, records, "be", "skill") == set()
    assert _primary(tmp_path, records, "be/ki", "skill") == {fixture.SKILL_SERVE_CUSTOMERS}
