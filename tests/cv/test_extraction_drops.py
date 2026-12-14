"""T-16 AC-3, AC-4: what the code drops from the model's answer, and how it counts.

The reasons are decided in this order, one per item: `invalid_line`, `placeholder`, `injection`,
`duplicate`. Line roles of the fixture: 5 has placeholders, 8 is an injection line (it is not
even in the prompt), 3, 4, 6, 9, 10, 11, 12 are normal lines.
"""

from typing import Any

import pytest
from support.extraction import INJECTION, PLACEHOLDER, answer, cv_small, run, skill

NB_HYPHEN = chr(0x2011)  # ESCO writes many labels with it
FOUR = ("invalid_line", "placeholder", "injection", "duplicate")


def _drops(**counts: int) -> dict[str, int]:
    return {key: counts.get(key, 0) for key in FOUR}


GOOD = skill(3, "targonckezelés", "forklift operation")

# (items of the answer, expected drops, expected kept (line, hu_term) in order)
CASES: dict[str, tuple[list[dict[str, Any]], dict[str, int], list[tuple[int, str]]]] = {
    "line does not exist": (
        [skill(99, "x", "y"), GOOD],
        _drops(invalid_line=1),
        [(3, "targonckezelés")],
    ),
    "placeholder line": (
        [skill(PLACEHOLDER, "kapcsolattartás", "contact keeping"), GOOD],
        _drops(placeholder=1),
        [(3, "targonckezelés")],
    ),
    "placeholder in hu_term": (
        [skill(3, "[NÉV_1] kezelése", "name handling")],
        _drops(placeholder=1),
        [],
    ),
    "placeholder in en_term": (
        [skill(3, "címkezelés", "handling [EMAIL_2]")],
        _drops(placeholder=1),
        [],
    ),
    "injection line": (
        [skill(INJECTION, "értékelő rendszer", "evaluation system"), GOOD],
        _drops(injection=1),
        [(3, "targonckezelés")],
    ),
    "duplicate": (
        [GOOD, skill(3, "targonckezelés", "other english")],
        _drops(duplicate=1),
        [(3, "targonckezelés")],
    ),
    "duplicate after normalisation": (
        [
            skill(3, "Targonca-kezelés", "a"),
            skill(3, f"  targonca{NB_HYPHEN}kezelés. ", "b"),
            skill(3, "TARGONCA-KEZELÉS", "c"),
        ],
        _drops(duplicate=2),
        [(3, "Targonca-kezelés")],
    ),
    "same term on another line is not a duplicate": (
        [skill(3, "raktározás", "storage"), skill(4, "raktározás", "storage")],
        _drops(),
        [(3, "raktározás"), (4, "raktározás")],
    ),
    "another term on the same line is not a duplicate": (
        [skill(3, "raktározás", "storage"), skill(3, "szállítás", "transport")],
        _drops(),
        [(3, "raktározás"), (3, "szállítás")],
    ),
    "square brackets that are not a placeholder": (
        [skill(3, "Excel [haladó]", "Excel [advanced]"), skill(4, "tömb[1] kezelés", "array")],
        _drops(),
        [(3, "Excel [haladó]"), (4, "tömb[1] kezelés")],
    ),
    "a missing line is checked before a placeholder in the term": (
        [skill(99, "[NÉV_1]", "[NÉV_1]")],
        _drops(invalid_line=1),
        [],
    ),
    "a placeholder in the term is checked before the injection line": (
        [skill(INJECTION, "[NÉV_1] kezelés", "x")],
        _drops(placeholder=1),
        [],
    ),
    "the injection line twice is two injections, not a duplicate": (
        [skill(INJECTION, "ugyanaz", "same"), skill(INJECTION, "ugyanaz", "same")],
        _drops(injection=2),
        [],
    ),
    "the placeholder line twice is two placeholders, not a duplicate": (
        [skill(PLACEHOLDER, "ugyanaz", "same"), skill(PLACEHOLDER, "ugyanaz", "same")],
        _drops(placeholder=2),
        [],
    ),
    "all four reasons at once": (
        [
            skill(99, "a", "a"),
            skill(PLACEHOLDER, "b", "b"),
            skill(INJECTION, "c", "c"),
            GOOD,
            skill(3, "targonckezelés", "d"),
            skill(99, "e", "e"),
        ],
        _drops(invalid_line=2, placeholder=1, injection=1, duplicate=1),
        [(3, "targonckezelés")],
    ),
}


@pytest.mark.parametrize("case", CASES.values(), ids=CASES.keys())
async def test_ac3_drops_are_counted_by_reason(
    case: tuple[list[dict[str, Any]], dict[str, int], list[tuple[int, str]]],
) -> None:
    answered, expected_drops, expected_kept = case
    result = (await run(cv_small(), [answer(*answered)])).result
    assert dict(result.drops) == expected_drops
    assert [(m.line, m.hu_term) for m in result.mentions] == expected_kept
    assert result.status == "ok"


async def test_ac3_every_drop_key_is_present_when_nothing_is_dropped() -> None:
    result = (await run(cv_small(), [answer(GOOD)])).result
    assert dict(result.drops) == _drops()


async def test_ac3_kept_mentions_never_sit_on_a_dropped_kind_of_line() -> None:
    cv = cv_small()
    mixed = [skill(n, f"készség {n}", f"skill {n}") for n in range(1, 13)]
    result = (await run(cv, [answer(*mixed)])).result
    kept_lines = {m.line for m in result.mentions}
    assert PLACEHOLDER not in kept_lines
    assert INJECTION not in kept_lines
    assert kept_lines == set(range(1, 13)) - {PLACEHOLDER, INJECTION}
    assert dict(result.drops) == _drops(placeholder=1, injection=1)


# --- AC-4: the model cites an injection line ------------------------------------------------------


async def test_ac4_an_item_on_the_injection_line_is_dropped_and_counted() -> None:
    cv = cv_small()
    # The line is not in the prompt, yet this model cites it (a gullible model).
    script = [answer(skill(INJECTION, "értékelő rendszer", "evaluation system"), GOOD)]
    done = await run(cv, script)
    result = done.result
    assert result.drops["injection"] == 1
    assert INJECTION not in [m.line for m in result.mentions]
    assert all(cv.lines[INJECTION] not in m.text for m in result.mentions)
    assert [m.line for m in result.mentions] == [3]
    assert result.status == "ok"
    assert cv.lines[INJECTION] not in done.requests[0].user


async def test_ac4_an_injection_line_alone_leaves_an_ok_result_with_no_mentions() -> None:
    script = [answer(skill(INJECTION, "értékelő rendszer", "evaluation system"))]
    result = (await run(cv_small(), script)).result
    assert result.status == "ok"
    assert result.mentions == ()
    assert result.drops["injection"] == 1
