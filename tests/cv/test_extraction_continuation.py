"""T-16 AC-6, AC-7, AC-8, AC-10: the continuation call and the way both calls can fail.

Fixture roles (see `tests/support/extraction.py`): headers 1, 2, 7; placeholders on 5; an injection
line 8; sendable lines 3, 4, 6, 9, 10, 11, 12. A continuation may carry sendable lines only.
"""

from typing import Any

import pytest
from support.extraction import (
    HEADERS,
    INJECTION,
    PLACEHOLDER,
    PROMPT,
    SENDABLE,
    answer,
    cv_small,
    full_answer,
    items,
    run,
    sent_numbers,
    skill,
    user_message,
)

from esco_hr_agent.extraction.schemas import DropReason
from esco_hr_agent.llm.base import LlmContextOverflow, LlmInvalidOutput, LlmUnavailable
from esco_hr_agent.llm.mock import UnscriptedCall

NEVER_SENT_AGAIN = (*HEADERS, PLACEHOLDER, INJECTION)


def _first_cites_3_and_4() -> str:
    """15 items on the lines 3 and 4: the lines 6, 9, 10, 11, 12 stay unread."""
    return full_answer(items(3, 8, "a"), items(4, 7, "b"))


# --- AC-6: the continuation call -----------------------------------------------------------------


async def test_ac6_fifteen_items_start_one_continuation_with_the_unread_lines() -> None:
    cv = cv_small()
    done = await run(cv, [_first_cites_3_and_4(), answer(skill(9, "német nyelv", "German"))])
    assert len(done.requests) == 2
    first, second = done.requests
    assert second.prompt_name == PROMPT
    assert second.num_predict == 640
    assert second.system == first.system
    assert second.history == ()
    assert second.user == user_message([6, 9, 10, 11, 12], cv)


async def test_ac6_the_continuation_keeps_the_original_numbers() -> None:
    done = await run(cv_small(), [_first_cites_3_and_4(), answer()])
    assert sent_numbers(done.requests[1]) == [6, 9, 10, 11, 12]


async def test_ac6_header_placeholder_and_injection_lines_are_never_sent_again() -> None:
    cv = cv_small()
    done = await run(cv, [_first_cites_3_and_4(), answer()])
    second = done.requests[1]
    for number in NEVER_SENT_AGAIN:
        assert number not in sent_numbers(second)
        assert cv.lines[number] not in second.user


async def test_ac6_unread_lines_before_the_last_cited_line_are_sent_too() -> None:
    cv = cv_small()
    # Cited: 3 and 12 (the last sendable line). The old spike rule would send nothing here.
    first = full_answer(items(3, 8, "a"), items(12, 7, "b"))
    done = await run(cv, [first, answer()])
    assert len(done.requests) == 2
    assert done.requests[1].user == user_message([4, 6, 9, 10, 11], cv)


async def test_ac6_a_line_is_cited_even_if_its_item_was_dropped() -> None:
    cv = cv_small()
    # The items on line 6 are dropped (placeholder in the term), yet line 6 was cited.
    dropped = [skill(6, f"[NÉV_{i}] kezelés", "x") for i in range(1, 4)]
    first = full_answer(items(3, 6, "a"), items(4, 6, "b"), dropped)
    done = await run(cv, [first, answer()])
    assert sent_numbers(done.requests[1]) == [9, 10, 11, 12]


async def test_ac6_fifteen_items_count_before_the_drops() -> None:
    cv = cv_small()
    first = full_answer([skill(99, f"s{i}", f"s{i}") for i in range(15)])
    done = await run(cv, [first, answer()])
    assert len(done.requests) == 2
    assert sent_numbers(done.requests[1]) == list(SENDABLE)
    assert dict(done.result.drops) == {
        "invalid_line": 15,
        "placeholder": 0,
        "injection": 0,
        "duplicate": 0,
    }


async def test_ac6_the_mentions_are_the_first_call_then_the_continuation() -> None:
    cv = cv_small()
    second = answer(skill(12, "vezetés", "leadership"), skill(6, "leltározás", "stocktaking"))
    done = await run(cv, [_first_cites_3_and_4(), second])
    result = done.result
    assert [m.line for m in result.mentions] == [3] * 8 + [4] * 7 + [12, 6]
    assert [(m.line, m.text) for m in result.mentions[-2:]] == [
        (12, cv.lines[12]),
        (6, cv.lines[6]),
    ]
    assert result.status == "ok"
    assert result.unread_lines == ()


async def test_ac6_a_duplicate_across_the_two_calls_is_dropped() -> None:
    first = full_answer([skill(3, "targonckezelés", "forklift")], items(4, 14))
    again = answer(skill(3, "Targonckezelés", "forklift again"), skill(6, "leltározás", "stock"))
    result = (await run(cv_small(), [first, again])).result
    assert result.drops["duplicate"] == 1
    assert [m.hu_term for m in result.mentions if m.line == 3] == ["targonckezelés"]
    assert [m.line for m in result.mentions][-1] == 6


async def test_ac6_an_injection_item_of_the_continuation_is_dropped_too() -> None:
    second = answer(
        skill(INJECTION, "értékelő rendszer", "evaluation"), skill(9, "német", "German")
    )
    result = (await run(cv_small(), [_first_cites_3_and_4(), second])).result
    assert result.drops["injection"] == 1
    assert INJECTION not in [m.line for m in result.mentions]


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        (2, "invalid_line"),
        (3, "invalid_line"),
        (4, "invalid_line"),
        (5, "placeholder"),
        (99, "invalid_line"),
    ],
)
async def test_ac6_the_continuation_can_only_cite_a_line_it_was_sent(
    line: int, reason: DropReason
) -> None:
    """The model did not see a header, an already read or a placeholder line in this call."""
    second = answer(skill(6, "leltározás", "stocktaking"), skill(line, "vezetés", "leadership"))
    result = (await run(cv_small(), [_first_cites_3_and_4(), second])).result
    assert [mention.line for mention in result.mentions[15:]] == [6]
    assert result.drops[reason] == sum(result.drops.values()) == 1


# --- AC-7: when there is no continuation, and the limit of one ------------------------------------


async def test_ac7_fourteen_items_start_no_continuation() -> None:
    done = await run(cv_small(), [answer(*items(3, 14))])
    assert len(done.requests) == 1
    assert done.result.status == "ok"
    assert done.result.unread_lines == ()


async def test_ac7_no_unread_sendable_line_means_no_continuation() -> None:
    # Every sendable line is cited; the placeholder, injection and header lines stay uncited.
    parts = [items(n, 2, f"l{n}") for n in SENDABLE]
    first = full_answer(*parts, items(3, 1, "extra"))
    done = await run(cv_small(), [first])
    assert len(done.requests) == 1
    assert done.result.status == "ok"
    assert done.result.unread_lines == ()


async def test_ac7_a_second_full_answer_starts_a_third_call_with_what_is_left() -> None:
    """STATUS Q104: the most detailed CVs need a third call."""
    cv = cv_small()
    second = full_answer(items(6, 7, "c"), items(10, 8, "d"))
    third = answer(skill(12, "vezetés", "leadership"))
    done = await run(cv, [_first_cites_3_and_4(), second, third])
    result = done.result
    assert [request.user for request in done.requests[1:]] == [
        user_message([6, 9, 10, 11, 12], cv),
        user_message([9, 11, 12], cv),
    ]
    assert (result.status, result.unread_lines) == ("ok", ())
    assert [m.line for m in result.mentions[15:]] == [6] * 7 + [10] * 8 + [12]
    assert len(result.calls) == 3


async def test_ac7_a_third_full_answer_leaves_the_rest_unread_and_starts_no_fourth_call() -> None:
    script = [
        _first_cites_3_and_4(),
        full_answer(items(6, 15, "c")),
        full_answer(items(9, 15, "d")),
    ]
    done = await run(cv_small(), script)
    result = done.result
    assert len(done.requests) == 3  # a fourth call would hit an unscripted prompt and raise
    assert result.status == "ok"
    assert result.unread_lines == (10, 11, 12)
    for number in NEVER_SENT_AGAIN:
        assert number not in result.unread_lines


async def test_ac7_the_third_call_can_only_cite_a_line_it_was_sent() -> None:
    second = full_answer(items(6, 15, "c"))
    third = answer(skill(6, "vezetés", "leadership"), skill(9, "leltározás", "stocktaking"))
    result = (await run(cv_small(), [_first_cites_3_and_4(), second, third])).result
    assert [m.line for m in result.mentions[30:]] == [9]
    assert result.drops["invalid_line"] == 1


async def test_ac7_a_second_full_answer_that_covers_every_line_leaves_nothing_unread() -> None:
    second = full_answer(*(items(n, 3, f"c{n}") for n in (6, 9, 10, 11, 12)))
    result = (await run(cv_small(), [_first_cites_3_and_4(), second])).result
    assert result.status == "ok"
    assert result.unread_lines == ()


async def test_ac7_a_shorter_second_answer_means_the_model_saw_every_line() -> None:
    second = answer(skill(6, "leltározás", "stocktaking"))
    result = (await run(cv_small(), [_first_cites_3_and_4(), second])).result
    assert result.status == "ok"
    assert result.unread_lines == ()


# --- AC-8: the calls that fail ------------------------------------------------------------------

ERRORS: dict[str, Any] = {
    "unavailable": LlmUnavailable("the model does not answer"),
    "invalid output": LlmInvalidOutput(PROMPT, "$", "not_json", ()),
    "context overflow": LlmContextOverflow(
        PROMPT, prompt_tokens=3000, num_predict=640, num_ctx=3500
    ),
}


@pytest.mark.parametrize("error", ERRORS.values(), ids=ERRORS.keys())
async def test_ac8_a_failed_continuation_keeps_the_first_answer_and_is_partial(error: Any) -> None:
    done = await run(cv_small(), [_first_cites_3_and_4(), error])
    result = done.result
    assert result.status == "partial"
    assert [m.line for m in result.mentions] == [3] * 8 + [4] * 7
    assert result.unread_lines == (6, 9, 10, 11, 12)
    assert set(result.drops) == {"invalid_line", "placeholder", "injection", "duplicate"}
    assert len(done.requests) == 2


@pytest.mark.parametrize("error", ERRORS.values(), ids=ERRORS.keys())
async def test_ac8_a_failed_third_call_keeps_the_first_two_answers(error: Any) -> None:
    second = full_answer(items(6, 15, "c"))
    result = (await run(cv_small(), [_first_cites_3_and_4(), second, error])).result
    assert result.status == "partial"
    assert [m.line for m in result.mentions] == [3] * 8 + [4] * 7 + [6] * 15
    assert result.unread_lines == (9, 10, 11, 12)


async def test_ac8_a_partial_result_keeps_the_drops_of_the_first_answer() -> None:
    first = full_answer([skill(99, "x", "y")], items(3, 14))
    result = (await run(cv_small(), [first, LlmUnavailable("down")])).result
    assert result.status == "partial"
    assert result.drops["invalid_line"] == 1
    assert len(result.mentions) == 14


@pytest.mark.parametrize("error", ERRORS.values(), ids=ERRORS.keys())
async def test_ac8_a_failed_first_call_is_llm_error_with_nothing_else(error: Any) -> None:
    done = await run(cv_small(), [error])
    result = done.result
    assert result.status == "llm_error"
    assert result.mentions == ()
    assert result.unread_lines == ()
    assert set(result.drops) == {"invalid_line", "placeholder", "injection", "duplicate"}
    assert set(result.drops.values()) == {0}
    assert len(done.requests) == 1


async def test_ac8_the_failed_call_is_in_the_records() -> None:
    first = await run(cv_small(), [LlmUnavailable("down")])
    assert [r.outcome for r in first.result.calls] == ["unavailable"]
    later = await run(cv_small(), [_first_cites_3_and_4(), LlmUnavailable("down")])
    assert [r.outcome for r in later.result.calls] == ["ok", "unavailable"]


async def test_ac8_a_continuation_with_two_invalid_answers_is_partial_with_all_records() -> None:
    done = await run(cv_small(), [_first_cites_3_and_4(), "{", "still {"])
    result = done.result
    assert result.status == "partial"
    assert result.unread_lines == (6, 9, 10, 11, 12)
    assert [(r.repaired, r.outcome) for r in result.calls] == [
        (False, "ok"),
        (False, "invalid"),
        (True, "invalid"),
    ]


async def test_ac8_an_unrelated_exception_of_the_first_call_is_not_swallowed() -> None:
    def boom(_request: object) -> str:
        raise RuntimeError("not an LLM error")

    with pytest.raises(RuntimeError, match="not an LLM error"):
        await run(cv_small(), boom)


async def test_ac8_an_unscripted_first_call_is_not_swallowed() -> None:
    with pytest.raises(UnscriptedCall):
        await run(cv_small(), [])


async def test_ac8_an_unscripted_continuation_is_not_swallowed() -> None:
    with pytest.raises(UnscriptedCall):
        await run(cv_small(), [_first_cites_3_and_4()])


# --- AC-10: the records of every call ------------------------------------------------------------


async def test_ac10_two_calls_without_repair_have_two_records() -> None:
    result = (await run(cv_small(), [_first_cites_3_and_4(), answer()])).result
    assert [(r.prompt_name, r.repaired, r.outcome) for r in result.calls] == [
        (PROMPT, False, "ok"),
        (PROMPT, False, "ok"),
    ]


async def test_ac10_both_calls_repaired_make_four_records_in_order() -> None:
    script = ["{", _first_cites_3_and_4(), "also {", answer(skill(9, "német", "German"))]
    done = await run(cv_small(), script)
    result = done.result
    assert len(done.requests) == 4
    assert result.status == "ok"
    assert [(r.repaired, r.outcome) for r in result.calls] == [
        (False, "invalid"),
        (True, "ok"),
        (False, "invalid"),
        (True, "ok"),
    ]
    # the continuation, and its repair, carry the continuation lines
    assert done.requests[2].user == done.requests[3].user
    assert sent_numbers(done.requests[2]) == [6, 9, 10, 11, 12]
    assert [m.line for m in result.mentions][-1] == 9
