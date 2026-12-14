"""AC-2 of T-07: the per-call time limit (DESIGN 8.1, ADR-012)."""

import pytest

from esco_hr_agent.llm.ollama import call_timeout_s


@pytest.mark.parametrize(
    ("prompt_tokens", "num_predict", "expected"),
    [
        (501, 120, 60),
        (263, 80, 40),
        (1232, 640, 220),
        (619, 640, 180),
        (342, 400, 110),
        (772, 240, 100),
    ],
)
def test_the_six_rows_of_the_design_table(
    prompt_tokens: int, num_predict: int, expected: int
) -> None:
    assert call_timeout_s(prompt_tokens, num_predict) == expected


def test_there_is_a_floor_of_30_seconds() -> None:
    assert call_timeout_s(10, 5) == 30
    assert call_timeout_s(0, 0) == 30


def test_the_result_is_rounded_up_to_ten_seconds() -> None:
    # 2 * (360 / 36 + 88 / 8.8) = 40 exactly: no rounding up, and no float noise adds 10
    assert call_timeout_s(360, 88) == 40
    # 2 * (360 / 36 + 90 / 8.8) is a little above 40
    assert call_timeout_s(360, 90) == 50


def test_the_speeds_can_be_given() -> None:
    assert call_timeout_s(360, 88, prefill_tps=18, decode_tps=8.8) == 60
    assert call_timeout_s(360, 88, prefill_tps=36, decode_tps=2.2) == 100
