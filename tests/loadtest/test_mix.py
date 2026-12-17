"""T-45 AC-1: the fixed mix, its rounding and its determinism."""

import json
from collections import Counter

import pytest

from esco_hr_agent.llm.base import LlmRequest
from esco_hr_agent.llm.demo_mock import DemoMockBackend
from esco_hr_agent.loadtest.mix import (
    MATCH_CVS,
    ROUTES,
    SHARES,
    PlannedRequest,
    Route,
    build_requests,
    route_counts,
)
from esco_hr_agent.samples import Sample, default_samples_dir, load_samples


def counts_of(requests: tuple[PlannedRequest, ...]) -> dict[str, int]:
    found = Counter(request.route for request in requests)
    return {route: found[route] for route in ROUTES}


def test_200_requests_are_80_60_30_20_10() -> None:
    assert list(route_counts(200).values()) == [80, 60, 30, 20, 10]
    assert list(route_counts(200)) == list(ROUTES)


def test_50_requests_go_by_largest_remainder_and_the_earlier_route_wins_a_tie() -> None:
    assert list(route_counts(50).values()) == [20, 15, 8, 5, 2]


def test_10_requests_give_the_extra_one_to_the_earlier_of_two_equal_remainders() -> None:
    # exact shares 4, 3, 1.5, 1, 0.5: one request is left, `cv_skills` and `out_of_scope` tie
    assert list(route_counts(10).values()) == [4, 3, 2, 1, 0]


def test_the_largest_remainder_beats_the_route_order() -> None:
    # 7 requests: exact 2.8, 2.1, 1.05, 0.7, 0.35 -> floors 2, 2, 1, 0, 0; two left go to .8 and .7
    assert list(route_counts(7).values()) == [3, 2, 1, 1, 0]


@pytest.mark.parametrize("total", range(0, 160))
def test_the_counts_add_up_and_never_stray_from_the_exact_share(total: int) -> None:
    counts = route_counts(total)

    assert sum(counts.values()) == total
    for route, share in SHARES.items():
        assert total * share // 100 <= counts[route] <= -(-total * share // 100)


def test_a_negative_total_is_refused() -> None:
    with pytest.raises(ValueError):
        route_counts(-1)


def test_built_requests_have_the_counts_of_the_mix() -> None:
    assert list(counts_of(build_requests(200, 1)).values()) == [80, 60, 30, 20, 10]
    assert list(counts_of(build_requests(50, 1)).values()) == [20, 15, 8, 5, 2]


def test_the_same_seed_gives_the_same_requests_and_another_seed_another_order() -> None:
    first = build_requests(200, 11)

    assert build_requests(200, 11) == first
    other = build_requests(200, 12)
    assert [r.route for r in other] != [r.route for r in first]
    assert counts_of(other) == counts_of(first)


def test_the_requests_are_numbered_in_order() -> None:
    assert [request.index for request in build_requests(50, 3)] == list(range(50))


def test_the_routes_are_mixed_and_not_in_blocks() -> None:
    routes = [request.route for request in build_requests(200, 1)]

    assert routes != sorted(routes, key=ROUTES.index)
    assert len(set(routes[:20])) >= 3


def test_every_route_has_the_cvs_and_the_approval_the_card_says() -> None:
    samples = load_samples(default_samples_dir())
    group = {s.cv_id for s in samples if s.group is not None}
    by_route: dict[str, list[PlannedRequest]] = {route: [] for route in ROUTES}
    for request in build_requests(200, 1):
        by_route[request.route].append(request)

    assert {r.cv_ids for r in by_route["job_profile"]} == {()}
    assert {r.cv_ids for r in by_route["out_of_scope"]} == {()}
    assert all(len(r.cv_ids) == MATCH_CVS for r in by_route["cv_match"])
    assert all(set(r.cv_ids) == group for r in by_route["cv_match"])
    assert all(len(r.cv_ids) == 1 for r in by_route["cv_skills"])
    assert all(len(r.cv_ids) == 1 for r in by_route["interview_prep"])
    assert [r.route for r in build_requests(200, 1) if r.auto_approve] == ["interview_prep"] * 20


def test_the_single_cv_routes_go_through_all_the_cvs() -> None:
    requests = build_requests(200, 1)
    every = {s.cv_id for s in load_samples(default_samples_dir())}

    for route in ("cv_skills", "interview_prep"):
        used = {r.cv_ids[0] for r in requests if r.route == route}
        assert used == every


def test_the_job_texts_differ_and_are_not_empty() -> None:
    messages = [r.message for r in build_requests(200, 1) if r.route == "job_profile"]

    assert all(message.strip() for message in messages)
    assert len(set(messages)) >= 40


def test_a_manifest_without_a_group_of_three_is_refused() -> None:
    lone = Sample("a", "a.md", "t", "uri", "címke", None, "strong", "n")

    with pytest.raises(ValueError):
        build_requests(10, 1, samples=[lone])


async def _planned_intent(message: str) -> str:
    request = LlmRequest(
        prompt_name="plan.v2",
        system="",
        user=f"<message>{message}</message>",
        num_predict=100,
    )
    reply = await DemoMockBackend().chat(request, None)
    return str(json.loads(reply.content)["intent"])


async def test_the_demo_model_plans_every_message_as_the_route_it_stands_for() -> None:
    wrong: list[tuple[Route, str]] = []
    for request in build_requests(200, 5):
        if await _planned_intent(request.message) != request.route:
            wrong.append((request.route, request.message))

    assert wrong == []
