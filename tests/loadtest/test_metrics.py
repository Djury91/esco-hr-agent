"""T-45 AC-6 to AC-8 and AC-10: percentiles by nearest rank, rates, shares and the text."""

import pytest

from esco_hr_agent.loadtest.metrics import (
    NA_MOCK,
    NA_NO_DATA,
    PERCENTILE_METHOD,
    THINK_TIME_NOTE,
    Percentiles,
    StageRecord,
    TraceSummary,
    percentile,
    percentiles,
    render,
    summarise,
)


def trace(
    *,
    nodes: dict[str, int] | None = None,
    queue_ms: int = 0,
    server_errors: int = 0,
    repairs: int = 0,
    prefill_ns: int = 0,
    decode_ns: int = 0,
    retries: int = 0,
) -> TraceSummary:
    return TraceSummary(
        node_ms=nodes or {},
        llm_calls=1,
        cache_hits=0,
        prompt_tokens=10,
        output_tokens=5,
        queue_ms=queue_ms,
        server_errors=server_errors,
        repairs=repairs,
        prefill_ns=prefill_ns,
        decode_ns=decode_ns,
        client_retries=retries,
    )


def record(
    index: int,
    route: str = "job_profile",
    *,
    stage: str = "run",
    status: str = "ok",
    elapsed_ms: float = 100.0,
    first: float | None = None,
    http: int | None = None,
    summary: TraceSummary | None = None,
) -> StageRecord:
    return StageRecord(
        index=index,
        route=route,
        stage=stage,  # type: ignore[arg-type]
        status=status,  # type: ignore[arg-type]
        started_at=0.0,
        elapsed_ms=elapsed_ms,
        first_content_ms=first,
        http_status=http,
        error=None if status == "ok" else "x",
        segments=1,
        trace=summary,
    )


# --- AC-7: the percentiles ---------------------------------------------------------------------


def test_the_nearest_rank_of_twenty_values_is_worked_out_by_hand() -> None:
    values = list(range(1, 21))

    # rank = ceil(p * 20 / 100): 10, 19, 20
    assert percentiles(values) == Percentiles(10, 19, 20)


def test_the_nearest_rank_of_five_values() -> None:
    # ranks ceil(2.5) = 3, ceil(4.75) = 5, ceil(4.95) = 5
    assert percentiles([50, 15, 40, 20, 35]) == Percentiles(35, 50, 50)


def test_the_nearest_rank_of_a_hundred_values_is_the_value_of_that_rank() -> None:
    values = [float(n) for n in range(100, 0, -1)]

    assert percentiles(values) == Percentiles(50, 95, 99)


def test_one_value_is_every_percentile() -> None:
    assert percentiles([7.5]) == Percentiles(7.5, 7.5, 7.5)


def test_no_values_have_no_percentiles() -> None:
    assert percentiles([]) is None


def test_the_rank_is_not_tipped_over_by_a_float_product() -> None:
    # 0.29 * 100 is 28.999999999999996 and 0.07 * 100 is 7.000000000000001 as floats
    assert percentile(list(range(1, 101)), 29) == 29
    assert percentile(list(range(1, 101)), 7) == 7


def test_a_bad_percent_or_no_values_are_refused() -> None:
    with pytest.raises(ValueError):
        percentile([], 50)
    with pytest.raises(ValueError):
        percentile([1.0], 0)
    with pytest.raises(ValueError):
        percentile([1.0], 101)


# --- AC-7: rates and counts --------------------------------------------------------------------


def test_the_error_rate_counts_requests_not_stages() -> None:
    records = [
        record(0),
        record(1, "cv_match"),
        record(1, "cv_match", stage="confirm", status="error", http=422),
        record(2, status="error", http=500),
        record(3),
    ]

    summary = summarise(records, wall_s=60, mock=True)

    assert (summary.requests, summary.failed_requests) == (4, 2)
    assert summary.error_rate == 0.5
    assert summary.http_5xx == 1


def test_only_5xx_statuses_count_as_5xx() -> None:
    records = [
        record(0, status="error", http=500),
        record(1, status="error", http=599),
        record(2, status="error", http=499),
        record(3, status="error", http=600),
        record(4, status="error", http=None),
        record(5, status="ok", http=None),
    ]

    assert summarise(records, wall_s=1, mock=True).http_5xx == 2


def test_the_throughput_is_requests_per_minute_of_the_wall_time() -> None:
    records = [record(n) for n in range(30)]

    assert summarise(records, wall_s=90, mock=True).throughput_per_min == 20.0
    assert summarise(records, wall_s=0, mock=True).throughput_per_min is None


def test_the_sums_of_the_server_side_numbers_come_from_the_traces() -> None:
    records = [
        record(0, summary=trace(server_errors=2, repairs=1, retries=1)),
        record(1, summary=trace(server_errors=1, repairs=0, retries=2)),
        record(2),
    ]

    summary = summarise(records, wall_s=1, mock=True)

    assert (summary.server_errors, summary.repairs, summary.client_retries) == (3, 1, 3)


def test_the_node_share_is_the_share_of_the_node_time() -> None:
    records = [
        record(0, summary=trace(nodes={"plan": 300, "search": 100})),
        record(1, summary=trace(nodes={"plan": 100, "summary": 500})),
    ]

    shares = summarise(records, wall_s=1, mock=True).node_share

    assert shares == {"summary": 0.5, "plan": 0.4, "search": 0.1}
    assert list(shares) == ["summary", "plan", "search"]


def test_prefill_and_decode_shares_come_from_the_counters() -> None:
    records = [record(0, summary=trace(prefill_ns=3_000, decode_ns=1_000))]

    summary = summarise(records, wall_s=1, mock=False)

    assert (summary.prefill_share, summary.decode_share) == (0.75, 0.25)


def test_queue_percentiles_are_over_the_requests() -> None:
    records = [record(n, summary=trace(queue_ms=ms)) for n, ms in enumerate([10, 20, 30, 40])]

    assert summarise(records, wall_s=1, mock=True).queue_ms == Percentiles(20, 40, 40)


# --- AC-8: by route and stage ------------------------------------------------------------------


def test_the_two_stages_of_a_cv_match_are_separate_rows() -> None:
    records = [
        record(0, "cv_match", elapsed_ms=1000),
        record(0, "cv_match", stage="confirm", elapsed_ms=10),
        record(1, "cv_match", elapsed_ms=3000),
        record(1, "cv_match", stage="confirm", elapsed_ms=30),
        record(2, "job_profile", elapsed_ms=500, first=200),
    ]

    rows = {(r.route, r.stage): r for r in summarise(records, wall_s=1, mock=True).routes}

    assert set(rows) == {("cv_match", "run"), ("cv_match", "confirm"), ("job_profile", "run")}
    assert rows[("cv_match", "run")].latency_ms == Percentiles(1000, 3000, 3000)
    assert rows[("cv_match", "confirm")].latency_ms == Percentiles(10, 30, 30)
    assert rows[("job_profile", "run")].first_content_ms == Percentiles(200, 200, 200)


def test_failed_and_skipped_stages_are_counted_but_not_timed() -> None:
    records = [
        record(0, elapsed_ms=100),
        record(1, elapsed_ms=900_000, status="error", http=500),
        record(2, stage="confirm", status="skipped", elapsed_ms=0),
        record(3, elapsed_ms=300),
    ]

    rows = {(r.route, r.stage): r for r in summarise(records, wall_s=1, mock=True).routes}

    run = rows[("job_profile", "run")]
    assert (run.ok, run.errors, run.skipped) == (2, 1, 0)
    assert run.latency_ms == Percentiles(100, 300, 300)
    assert rows[("job_profile", "confirm")].skipped == 1
    assert rows[("job_profile", "confirm")].latency_ms is None


def test_a_route_without_a_useful_content_event_has_no_first_content_time() -> None:
    records = [record(0, "out_of_scope", first=None)]

    row = summarise(records, wall_s=1, mock=True).routes[0]

    assert row.first_content_ms is None


# --- AC-10: a missing source is n/a, never zero ------------------------------------------------


def test_a_mock_run_says_n_a_mock_for_the_ollama_counters() -> None:
    records = [record(0, summary=trace(nodes={"plan": 10}))]
    summary = summarise(records, wall_s=1, mock=True)

    assert summary.prefill_share is None and summary.decode_share is None
    document = summary.to_json()
    assert document["prefill_share"] == NA_MOCK
    assert document["decode_share"] == NA_MOCK
    assert "n/a (mock)" in render(summary)


def test_a_real_run_without_calls_says_n_a_without_the_word_mock() -> None:
    summary = summarise([record(0, summary=trace())], wall_s=1, mock=False)

    assert summary.to_json()["prefill_share"] == NA_NO_DATA
    assert "mock" not in render(summary)


def test_the_counters_are_numbers_when_the_source_exists() -> None:
    summary = summarise([record(0, summary=trace(prefill_ns=1, decode_ns=1))], wall_s=1, mock=False)

    assert summary.to_json()["prefill_share"] == 0.5
    assert "Prefill aránya: 50.0%" in render(summary)


def test_an_empty_run_has_no_rates_and_says_so() -> None:
    summary = summarise([], wall_s=5, mock=True)
    document = summary.to_json()

    assert summary.error_rate is None and summary.throughput_per_min is None
    assert document["error_rate"] == NA_NO_DATA
    assert document["throughput_per_min"] == NA_NO_DATA
    assert document["queue_ms"] == NA_NO_DATA
    assert NA_NO_DATA in render(summary)


def test_no_missing_number_is_written_as_zero() -> None:
    document = summarise([record(0)], wall_s=1, mock=True).to_json()

    assert document["queue_ms"] == NA_NO_DATA
    assert document["routes"][0]["first_content_ms"] == NA_NO_DATA


# --- AC-6 and AC-7: the text names its method --------------------------------------------------


def test_the_text_names_the_method_and_the_think_time_rule() -> None:
    text = render(summarise([record(0)], wall_s=1, mock=True))

    assert PERCENTILE_METHOD == "legközelebbi rang"
    assert f"Percentilisek módszere: {PERCENTILE_METHOD}." in text
    assert THINK_TIME_NOTE in text
    assert "gondolkodási és olvasási ideje nincs a mért időben" in text


def test_the_json_names_the_method_and_the_think_time_rule() -> None:
    document = summarise([record(0)], wall_s=1, mock=True).to_json()

    assert document["percentile_method"] == PERCENTILE_METHOD
    assert document["think_time"] == THINK_TIME_NOTE


def test_a_record_is_a_line_with_the_raw_values() -> None:
    line = record(4, "cv_skills", elapsed_ms=12.5, first=3.0, summary=trace(nodes={"plan": 7}))

    document = line.to_json()

    assert document["route"] == "cv_skills"
    assert document["elapsed_ms"] == 12.5
    assert document["first_content_ms"] == 3.0
    assert document["trace"]["node_ms"] == {"plan": 7}
    assert record(5).to_json()["trace"] is None
