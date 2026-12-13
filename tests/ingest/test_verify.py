"""Checking the normalised records before anything is written (T-09, AC-5, AC-6)."""

from collections.abc import Iterator

import pytest
from support import esco as fixture

from esco_hr_agent.esco.models import (
    Description,
    FallbackField,
    Kind,
    LabelLists,
    Occupation,
    PreferredLabel,
    Skill,
)
from esco_hr_agent.esco.normalise import IngestError
from esco_hr_agent.esco.verify import EXPECTED_COUNTS, verify

MINI_COUNTS: dict[Kind, int] = {"occupation": 5, "skill": 26}
SKILL = "http://data.europa.eu/esco/skill/t-{}"
OCCUPATION = "http://data.europa.eu/esco/occupation/t-{}"


def skill(
    number: int,
    *,
    preferred_label: PreferredLabel | None = None,
    description: Description | None = None,
    alt_labels: LabelLists | None = None,
    lang_fallback: list[FallbackField] | None = None,
) -> Skill:
    return Skill(
        uri=SKILL.format(number),
        preferred_label=preferred_label
        or PreferredLabel(hu=f"készség {number}", en=f"skill {number}"),
        description=description or Description(hu="leírás", en="description"),
        alt_labels=alt_labels or LabelLists(),
        lang_fallback=lang_fallback or [],
    )


def occupation(
    number: int,
    *,
    preferred_label: PreferredLabel | None = None,
    essential_skills: list[str] | None = None,
    optional_skills: list[str] | None = None,
) -> Occupation:
    return Occupation(
        uri=OCCUPATION.format(number),
        esco_code="5120.1",
        preferred_label=preferred_label
        or PreferredLabel(hu=f"foglalkozás {number}", en=f"occupation {number}"),
        essential_skills=[SKILL.format(1)] if essential_skills is None else essential_skills,
        optional_skills=optional_skills or [],
    )


def small_release() -> list[Occupation | Skill]:
    return [occupation(1), skill(1), skill(2)]


SMALL_COUNTS: dict[Kind, int] = {"occupation": 1, "skill": 2}


# AC-5 ------------------------------------------------------------------------------------------


def test_the_expected_counts_are_those_of_release_v1_2_1() -> None:
    assert EXPECTED_COUNTS == {"occupation": 3039, "skill": 13939}


def test_the_mini_release_passes_and_the_counts_are_reported() -> None:
    report = verify(fixture.mini_records(), MINI_COUNTS)

    assert report.counts == MINI_COUNTS


def test_a_generator_is_enough_because_the_records_are_read_once() -> None:
    def stream() -> Iterator[Occupation | Skill]:
        yield from small_release()

    assert verify(stream(), SMALL_COUNTS).counts == SMALL_COUNTS


def test_the_coverage_table_counts_what_is_really_hungarian() -> None:
    records: list[Occupation | Skill] = [
        occupation(1),
        skill(1, alt_labels=LabelLists(hu=["egy"], en=["one"])),
        skill(2, description=Description(hu=None, en="only English")),
        skill(
            3,
            preferred_label=PreferredLabel(hu="third", en="third"),
            description=Description(hu="third text", en="third text"),
            alt_labels=LabelLists(hu=["third alt"], en=["third alt"]),
            lang_fallback=["preferred_label", "alt_labels", "description"],
        ),
        skill(4),
    ]

    report = verify(records, {"occupation": 1, "skill": 4})

    skills = report.coverage["skill"]
    assert (skills.total, skills.hu_label, skills.hu_description, skills.hu_alt_labels) == (
        4,
        3,
        2,
        1,
    )
    assert skills.hu_label_share == 0.75
    assert skills.hu_description_share == 0.5
    assert skills.hu_alt_labels_share == 0.25
    occupations = report.coverage["occupation"]
    assert (occupations.total, occupations.hu_label, occupations.hu_alt_labels) == (1, 1, 0)


def test_a_release_without_any_record_of_a_kind_has_zero_shares() -> None:
    report = verify([skill(1)], {"occupation": 0, "skill": 1})

    assert report.coverage["occupation"].hu_label_share == 0.0


def test_the_fallbacks_are_counted_per_kind_and_field() -> None:
    report = verify(fixture.mini_records(), MINI_COUNTS)

    assert report.fallbacks["skill"] == {"preferred_label": 1, "alt_labels": 1, "description": 1}
    assert report.fallbacks["occupation"] == {
        "preferred_label": 0,
        "alt_labels": 0,
        "description": 0,
    }


def test_the_report_counts_the_distinct_linked_skills() -> None:
    records: list[Occupation | Skill] = [
        occupation(1, essential_skills=[SKILL.format(1)], optional_skills=[SKILL.format(2)]),
        occupation(2, essential_skills=[SKILL.format(1)]),
        skill(1),
        skill(2),
        skill(3),
    ]

    assert verify(records, {"occupation": 2, "skill": 3}).linked_skills == 2


# AC-6: the build stops -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "expected",
    [{"occupation": 2, "skill": 2}, {"occupation": 1, "skill": 3}, {"occupation": 0, "skill": 2}],
)
def test_a_wrong_count_stops_the_build_in_both_directions(expected: dict[Kind, int]) -> None:
    with pytest.raises(IngestError, match="darabszám"):
        verify(small_release(), expected)


def test_the_message_names_the_kind_and_both_numbers() -> None:
    with pytest.raises(IngestError, match=r"skill.*2.*3|készség.*2.*3"):
        verify(small_release(), {"occupation": 1, "skill": 3})


def test_the_default_counts_reject_a_small_release() -> None:
    with pytest.raises(IngestError, match="darabszám"):
        verify(small_release())


def test_a_link_to_a_skill_that_does_not_exist_stops_the_build() -> None:
    ghost = SKILL.format(99)
    records: list[Occupation | Skill] = [occupation(1, optional_skills=[ghost]), skill(1), skill(2)]

    with pytest.raises(IngestError, match=ghost):
        verify(records, SMALL_COUNTS)


def test_a_link_to_an_occupation_is_not_a_link_to_a_skill() -> None:
    records: list[Occupation | Skill] = [
        occupation(1, optional_skills=[OCCUPATION.format(2)]),
        occupation(2),
        skill(1),
    ]

    with pytest.raises(IngestError, match=OCCUPATION.format(2)):
        verify(records, {"occupation": 2, "skill": 1})


def test_a_missing_hungarian_label_stops_the_build() -> None:
    blank = skill(2, preferred_label=PreferredLabel(hu="   ", en="skill 2"))

    with pytest.raises(IngestError, match=SKILL.format(2)):
        verify([occupation(1), skill(1), blank], SMALL_COUNTS)


def test_an_occupation_without_a_hungarian_label_stops_the_build() -> None:
    blank = occupation(1, preferred_label=PreferredLabel(hu="\t", en="occupation 1"))

    with pytest.raises(IngestError, match=OCCUPATION.format(1)):
        verify([blank, skill(1), skill(2)], SMALL_COUNTS)


def test_a_label_replaced_by_the_english_one_is_marked_but_does_not_stop_the_build() -> None:
    marked = skill(
        2,
        preferred_label=PreferredLabel(hu="skill 2", en="skill 2"),
        lang_fallback=["preferred_label"],
    )

    report = verify([occupation(1), skill(1), marked], SMALL_COUNTS)

    assert report.fallbacks["skill"]["preferred_label"] == 1


def test_a_repeated_uri_stops_the_build() -> None:
    records: list[Occupation | Skill] = [occupation(1), skill(1), skill(1)]

    with pytest.raises(IngestError, match=SKILL.format(1)):
        verify(records, SMALL_COUNTS)


def test_a_skill_that_is_essential_and_optional_stops_the_build() -> None:
    both = occupation(1, essential_skills=[SKILL.format(1)], optional_skills=[SKILL.format(1)])

    with pytest.raises(IngestError, match=SKILL.format(1)):
        verify([both, skill(1), skill(2)], SMALL_COUNTS)


def test_a_skill_listed_twice_for_one_occupation_stops_the_build() -> None:
    twice = occupation(1, essential_skills=[SKILL.format(1), SKILL.format(1)])

    with pytest.raises(IngestError, match=SKILL.format(1)):
        verify([twice, skill(1), skill(2)], SMALL_COUNTS)
