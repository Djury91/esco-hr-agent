"""T-41 AC-1: the 95% Wilson interval."""

import pytest

from esco_hr_agent.evaluation.wilson import wilson


def test_no_trial_has_no_interval() -> None:
    assert wilson(0, 0) is None


def test_the_limits_are_exact() -> None:
    low, high = wilson(0, 10) or (-1.0, -1.0)
    assert low == 0.0
    assert high == pytest.approx(0.2775, abs=1e-4)
    low, high = wilson(10, 10) or (-1.0, -1.0)
    assert high == 1.0
    assert low == pytest.approx(0.7225, abs=1e-4)


def test_half_of_sixteen_matches_the_hand_calculation() -> None:
    # centre 0.5, half width 1.96 * sqrt(1/64 + 3.8416/1024) / (1 + 3.8416/16)
    low, high = wilson(8, 16) or (-1.0, -1.0)
    assert low == pytest.approx(0.28, abs=5e-4)
    assert high == pytest.approx(0.72, abs=5e-4)


def test_five_of_ten_is_the_textbook_interval() -> None:
    low, high = wilson(5, 10) or (-1.0, -1.0)
    assert low == pytest.approx(0.2366, abs=1e-4)
    assert high == pytest.approx(0.7634, abs=1e-4)


def test_a_wider_z_gives_a_wider_interval() -> None:
    narrow = wilson(5, 20) or (0.0, 0.0)
    wide = wilson(5, 20, z=2.58) or (0.0, 0.0)
    assert wide[0] < narrow[0] and wide[1] > narrow[1]


@pytest.mark.parametrize(("k", "n"), [(-1, 5), (6, 5), (1, -1), (1.5, 5)])
def test_an_impossible_count_is_an_error(k: float, n: int) -> None:
    with pytest.raises(ValueError, match="érvénytelen"):
        wilson(k, n)
