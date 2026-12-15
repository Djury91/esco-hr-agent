"""T-46 AC-7 to AC-11: the rule of the two open switches, on both sides of every border."""

import dataclasses
import inspect
from pathlib import Path

import pytest

from esco_hr_agent.config import Settings
from esco_hr_agent.loadtest import switches
from esco_hr_agent.loadtest.switches import (
    CACHE_SETTING,
    MMAP_SETTING,
    NOT_A_PROPOSAL,
    Decision,
    decide_cache_switch,
    decide_mmap_switch,
)

T3 = [100.0] * 10


def times(mean: float) -> list[float]:
    return [mean] * 10


# --- AC-7 and AC-9: the cache rule -------------------------------------------------------------


def test_the_cache_switch_goes_over_when_all_three_conditions_hold() -> None:
    decision = decide_cache_switch(T3, times(60.0), 3.0, 0.7)

    assert decision.switch is True
    assert decision.setting == CACHE_SETTING == "LLAMA_ARG_CACHE_RAM=1024"


@pytest.mark.parametrize(
    ("t6_mean", "free", "commit", "switch"),
    [
        (85.0, 3.0, 0.5, True),  # 15.0% faster: the border is in
        (85.1, 3.0, 0.5, False),  # 14.9% faster
        (50.0, 1.5, 0.5, False),  # the rule says "above": 1.5 GB is not enough
        (50.0, 1.51, 0.5, True),
        (50.0, 3.0, 0.90, False),  # the rule says "below": 90% is not enough
        (50.0, 3.0, 0.899, True),
        (100.0, 3.0, 0.5, False),  # no gain at all
        (120.0, 3.0, 0.5, False),  # slower
        (85.1, 1.5, 0.90, False),  # nothing holds
    ],
)
def test_the_cache_switch_borders_from_both_sides(
    t6_mean: float, free: float, commit: float, switch: bool
) -> None:
    assert decide_cache_switch(T3, times(t6_mean), free, commit).switch is switch


def test_the_cache_rule_works_on_the_mean_of_the_ten_requests() -> None:
    slow_and_fast = [40.0] * 5 + [130.0] * 5  # mean 85: exactly 15% under 100

    assert decide_cache_switch(T3, slow_and_fast, 3.0, 0.5).switch is True


@pytest.mark.parametrize(
    ("t3", "t6", "free", "commit"),
    [
        ([], times(50.0), 3.0, 0.5),
        (T3, [], 3.0, 0.5),
        (T3, times(50.0), None, 0.5),
        (T3, times(50.0), 3.0, None),
        ([0.0], [0.0], 3.0, 0.5),
    ],
)
def test_a_missing_number_never_switches(
    t3: list[float], t6: list[float], free: float | None, commit: float | None
) -> None:
    decision = decide_cache_switch(t3, t6, free, commit)

    assert decision.switch is False
    assert "nincs" in decision.reason


def test_a_single_request_on_each_side_is_enough_to_decide() -> None:
    assert decide_cache_switch([100.0], [50.0], 3.0, 0.5).switch is True


# --- AC-8 and AC-9: the mmap rule --------------------------------------------------------------


def test_the_mmap_switch_goes_over_when_both_conditions_hold() -> None:
    decision = decide_mmap_switch(8.8, 8.6, 4.0, 2.5)

    assert decision.switch is True
    assert decision.setting == MMAP_SETTING == "use_mmap: true"


@pytest.mark.parametrize(
    ("mmap_tps", "default_mem", "mmap_mem", "switch"),
    [
        (95.0, 4.0, 2.0, True),  # decode 5.0% slower: the border is in
        (94.9, 4.0, 2.0, False),  # 5.1% slower
        (100.0, 4.0, 3.0, True),  # exactly 1.0 GB less
        (100.0, 4.0, 3.01, False),  # 0.99 GB less
        (120.0, 4.0, 2.0, True),  # faster is fine
        (94.9, 4.0, 3.01, False),  # neither holds
    ],
)
def test_the_mmap_switch_borders_from_both_sides(
    mmap_tps: float, default_mem: float, mmap_mem: float, switch: bool
) -> None:
    assert decide_mmap_switch(100.0, mmap_tps, default_mem, mmap_mem).switch is switch


@pytest.mark.parametrize(
    ("default_tps", "mmap_tps", "default_mem", "mmap_mem"),
    [
        (None, 8.0, 4.0, 2.0),
        (8.0, None, 4.0, 2.0),
        (8.0, 8.0, None, 2.0),
        (8.0, 8.0, 4.0, None),
        (0.0, 8.0, 4.0, 2.0),
    ],
)
def test_a_missing_number_never_switches_to_mmap(
    default_tps: float | None,
    mmap_tps: float | None,
    default_mem: float | None,
    mmap_mem: float | None,
) -> None:
    decision = decide_mmap_switch(default_tps, mmap_tps, default_mem, mmap_mem)

    assert decision.switch is False
    assert "nincs" in decision.reason


# --- AC-10: the reason -------------------------------------------------------------------------


def test_the_reason_says_which_conditions_held_and_which_did_not() -> None:
    decision = decide_cache_switch(T3, times(70.0), 1.2, 0.5)

    assert decision.switch is False
    assert decision.reason.startswith("LLAMA_ARG_CACHE_RAM=1024: marad;")
    assert "teljesült: a kérések átlagos ideje legalább 15%-kal csökken" in decision.reason
    assert "100,0 s -> 70,0 s, csökkenés 30,0%" in decision.reason
    assert "nem teljesült: a Windows szabad memóriája 1,5 GB felett marad (1,20 GB)" in (
        decision.reason
    )
    assert "teljesült: a commit 90% alatt marad (50,0%)" in decision.reason
    assert [c.met for c in decision.conditions] == [True, False, True]


def test_the_mmap_reason_names_both_conditions() -> None:
    decision = decide_mmap_switch(8.8, 8.6, 4.0, 2.0)

    assert decision.reason.startswith("use_mmap: true: átáll;")
    assert "teljesült: a decode legfeljebb 5%-kal lassul (8,8 -> 8,6 token/s, lassulás 2,3%)" in (
        decision.reason
    )
    assert "teljesült: a konténer memóriája legalább 1 GB-tal kisebb" in decision.reason


# --- AC-11: a proposal only --------------------------------------------------------------------


def test_a_decision_changes_no_setting_and_writes_nothing(tmp_path: Path) -> None:
    settings = Settings(llama_arg_cache_ram=0, use_mmap=None)
    before = settings.model_dump()

    cache = decide_cache_switch(T3, times(50.0), 3.0, 0.5)
    mmap = decide_mmap_switch(8.8, 8.8, 4.0, 2.0)

    assert cache.switch and mmap.switch
    assert settings.model_dump() == before
    assert list(tmp_path.iterdir()) == []
    assert dataclasses.is_dataclass(Decision)
    assert Decision.__dataclass_params__.frozen  # type: ignore[attr-defined]
    assert "nem módosítja" in NOT_A_PROPOSAL and "vezénylő" in NOT_A_PROPOSAL


def test_the_module_has_no_way_to_change_a_setting() -> None:
    source = inspect.getsource(switches)

    assert "Settings" not in source
    assert "write_text" not in source and "open(" not in source
