"""T-45 AC-3 to AC-5, AC-9, AC-11 and AC-12: the load client against a fake API and the real one.

The fake API (`fake_api.py`) answers by the first word of the message and records every call. The
client gets a ticking clock (one second per reading), so the measured times are whole numbers
worked out by hand. The real application is started over the mini world for the tests that need
the true wire format of the streams and of the checks.
"""

import json
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from api.api_rig import World, build_world
from api.interview_rig import at_today, interview_cv, script_interview
from api.run_rig import ASK, MESSAGE, Served, plans_for, scripted, serving
from support.assess import kitchen_cv
from support.esco import COOK
from support.interview import MESSAGE as INTERVIEW_MESSAGE

from esco_hr_agent.config import Settings
from esco_hr_agent.loadtest import cli
from esco_hr_agent.loadtest.cli import RunOptions, WindowsHost, load_run
from esco_hr_agent.loadtest.client import (
    MAX_SEGMENTS,
    TRACE_RETRIES,
    LoadClient,
    SseEvent,
    Stopwatch,
    run_load,
    trace_summary,
)
from esco_hr_agent.loadtest.metrics import StageRecord, summarise
from esco_hr_agent.loadtest.mix import ROUTES, PlannedRequest, build_requests, route_counts
from esco_hr_agent.loadtest.runguard import GUARD_STOP_REASON, AlreadyRunning, RunLock
from loadtest.fake_api import (
    FINAL,
    FIRST_OPTION,
    OCCUPATION,
    OTHER_URI,
    ROW_URI,
    START_NODE,
    FakeApi,
    Reply,
    Ticker,
    approval_event,
    ask_event,
    candidate,
    llm_call,
    row,
)
from loadtest.test_hardware import FakeSource


@pytest.fixture
def world(tmp_path: Path) -> World:
    """The mini index, the tiny model files and an empty state folder (as in the API tests)."""
    return build_world(tmp_path)


def planned(
    route: str,
    index: int = 0,
    *,
    message: str | None = None,
    cv_ids: tuple[str, ...] = (),
    auto_approve: bool = False,
) -> PlannedRequest:
    return PlannedRequest(
        index=index,
        route=route,  # type: ignore[arg-type]
        message=message or f"{route}:{index}",
        cv_ids=cv_ids,
        auto_approve=auto_approve,
    )


def load_client(
    api: FakeApi,
    *,
    timeout_s: float = 30.0,
    clock: Callable[[], float] | None = None,
    sleeps: list[float] | None = None,
) -> LoadClient:
    waited = sleeps if sleeps is not None else []

    async def sleep(seconds: float) -> None:
        waited.append(seconds)

    return LoadClient(
        api.client(),
        {"cv-1": "Egy CV szövege.", "cv-2": "Másik CV."},
        timeout_s=timeout_s,
        clock=clock or Ticker(),
        wall=lambda: 1000.0,
        sleep=sleep,
    )


# --- AC-3: the calls, as the UI makes them -----------------------------------------------------


async def test_a_job_profile_is_a_session_a_message_and_a_look_at_the_run() -> None:
    api = FakeApi()

    (record,) = await load_client(api).run_request(planned("job_profile"))

    assert api.paths() == [
        "POST /v1/sessions",
        "POST /v1/sessions/s0/messages",
        "GET /v1/runs/t1",
    ]
    assert api.calls[1][2] == {"message": "job_profile:0"}
    assert (record.route, record.stage, record.status) == ("job_profile", "run", "ok")


async def test_the_cvs_go_up_as_plain_text_before_a_message_that_names_no_hint() -> None:
    api = FakeApi()

    await load_client(api).run_request(planned("cv_skills", cv_ids=("cv-2", "cv-1")))

    assert api.paths()[:4] == [
        "POST /v1/sessions",
        "POST /v1/sessions/s0/cvs",
        "POST /v1/sessions/s0/cvs",
        "POST /v1/sessions/s0/messages",
    ]
    assert api.calls[1][2] == ("text/plain", "Másik CV.")
    assert api.calls[2][2] == ("text/plain", "Egy CV szövege.")
    assert set(api.calls[3][2]) == {"message"}


async def test_a_cv_match_ends_with_the_confirmation_of_the_pending_rows() -> None:
    api = FakeApi()

    run, confirm = await load_client(api).run_request(planned("cv_match", cv_ids=("cv-1",)))

    assert api.paths()[-3:] == [
        "GET /v1/runs/t1",
        "GET /v1/sessions/s0",
        "PUT /v1/sessions/s0/confirmations",
    ]
    assert (run.stage, confirm.stage) == ("run", "confirm")
    assert (run.status, confirm.status) == ("ok", "ok")


# --- AC-4: the first option, the approval ------------------------------------------------------


async def test_the_question_of_the_occupation_is_answered_with_the_first_option() -> None:
    api = FakeApi()

    (record,) = await load_client(api).run_request(planned("ask"))

    resume = api.calls[2]
    assert (resume[0], resume[1]) == ("POST", "/v1/runs/t1/resume")
    assert resume[2] == {"clarify": {"choice": FIRST_OPTION}}
    assert record.status == "ok"
    assert record.auto_steps == ("clarify:first_option",)
    assert record.segments == 2


async def test_a_question_without_an_option_is_an_error_and_nothing_is_guessed() -> None:
    api = FakeApi()
    api.message_replies["ask:0"] = Reply([START_NODE, ask_event([])])

    (record,) = await load_client(api).run_request(planned("ask"))

    assert (record.status, record.error) == ("error", "no_option_to_choose")
    assert not any("resume" in path for path in api.paths())


async def test_an_interview_draft_is_approved_with_the_hash_that_was_offered() -> None:
    api = FakeApi()
    offered = Reply([START_NODE, approval_event("hash-of-the-draft")])
    api.message_replies["interview_prep:0"] = offered

    (record,) = await load_client(api).run_request(
        planned("interview_prep", cv_ids=("cv-1",), auto_approve=True)
    )

    resume = next(body for _, path, body in api.calls if path.endswith("/resume"))
    assert resume == {"approval": {"decision": "approve", "draft_hash": "hash-of-the-draft"}}
    assert record.status == "ok"
    assert record.auto_steps == ("approve:client",)


async def test_an_approval_nobody_asked_the_client_to_give_is_not_given() -> None:
    api = FakeApi()
    api.message_replies["job_profile:0"] = Reply([START_NODE, approval_event("h")])

    (record,) = await load_client(api).run_request(planned("job_profile"))

    assert (record.status, record.error) == ("error", "unexpected_question:approval")
    assert not any("resume" in path for path in api.paths())


async def test_a_run_that_keeps_asking_is_stopped() -> None:
    api = FakeApi()
    api.resume_reply = lambda _body: Reply([ask_event([COOK])])

    (record,) = await load_client(api).run_request(planned("ask"))

    assert (record.status, record.error) == ("error", "too_many_questions")
    assert record.segments == MAX_SEGMENTS
    assert 2 <= MAX_SEGMENTS <= 10


# --- AC-5, AC-6: the stages and what is not measured -------------------------------------------


async def test_the_two_stages_of_a_cv_match_are_timed_apart() -> None:
    api = FakeApi()

    run, confirm = await load_client(api).run_request(planned("cv_match", cv_ids=("cv-1",)))

    # the clock is read at the open (0), at each of the five events (1 to 5) and at the close (6)
    assert run.elapsed_ms == 6000.0
    assert run.first_content_ms == 2000.0  # the `rag` event is the second one, read at 2
    # the confirmation: the open (7) and the close (8)
    assert confirm.elapsed_ms == 1000.0
    assert confirm.first_content_ms is None
    assert confirm.segments == 1 and run.segments == 1
    assert confirm.auto_steps == ("confirm:batch",)
    assert run.started_at == 1000.0


async def test_the_confirmation_is_one_batch_of_every_pending_row() -> None:
    api = FakeApi()
    api.message_replies["cv_match:0"] = Reply(
        [
            candidate(
                [
                    row(ROW_URI, lines=(7, 9)),
                    row(OTHER_URI, lines=()),
                    row("confirmed-one", "confirmed"),
                    row("missing-one", "not_found"),
                ],
                "cv-1",
            ),
            candidate([row(ROW_URI, lines=(3,))], "cv-2"),
            FINAL,
        ]
    )

    await load_client(api).run_request(planned("cv_match", cv_ids=("cv-1", "cv-2")))

    puts = [body for method, _, body in api.calls if method == "PUT"]
    assert len(puts) == 1
    assert puts[0]["occupation_uri"] == OCCUPATION
    assert puts[0]["items"] == [
        {"cv_id": "cv-1", "skill_uri": ROW_URI, "decision": "has", "line": 7},
        {"cv_id": "cv-1", "skill_uri": OTHER_URI, "decision": "has_not", "line": None},
        {"cv_id": "cv-2", "skill_uri": ROW_URI, "decision": "has", "line": 3},
    ]


async def test_a_cv_match_without_pending_rows_skips_the_confirmation() -> None:
    api = FakeApi()
    api.message_replies["cv_match:0"] = Reply([candidate([row(ROW_URI, "confirmed")]), FINAL])

    run, confirm = await load_client(api).run_request(planned("cv_match", cv_ids=("cv-1",)))

    assert (run.status, confirm.status) == ("ok", "skipped")
    assert not any(method == "PUT" for method, _, _ in api.calls)


async def test_a_failed_run_has_no_confirmation_stage() -> None:
    api = FakeApi()
    api.message_replies["cv_match:0"] = Reply(status=500)

    records = await load_client(api).run_request(planned("cv_match", cv_ids=("cv-1",)))

    assert [(r.stage, r.status) for r in records] == [("run", "error")]


async def test_a_refused_confirmation_is_an_error_of_its_stage_only() -> None:
    api = FakeApi()
    api.confirm_status = 422

    run, confirm = await load_client(api).run_request(planned("cv_match", cv_ids=("cv-1",)))

    assert run.status == "ok"
    assert (confirm.status, confirm.error, confirm.http_status) == ("error", "http_422", 422)


async def test_the_time_of_two_segments_is_summed() -> None:
    api = FakeApi()

    (record,) = await load_client(api).run_request(planned("ask"))

    # segment one: open 0, events 1 and 2, close 3 (3 s); segment two: open 4, event 5, close 6
    assert record.elapsed_ms == 5000.0


def test_the_stopwatch_leaves_out_what_happens_between_two_segments() -> None:
    now = [0.0]
    watch = Stopwatch(lambda: now[0])

    watch.open()
    now[0] = 2.0
    watch.close()
    now[0] = 100.0  # the person reads and thinks
    watch.open()
    now[0] = 101.0
    watch.note(SseEvent("rag", {}, 101.0))
    now[0] = 103.0
    watch.close()

    assert watch.elapsed_s == 5.0
    assert watch.first_content_s == 3.0
    assert watch.segments == 2


def test_the_first_useful_content_is_the_first_rag_or_candidate_event_only() -> None:
    watch = Stopwatch(lambda: 0.0)
    watch.open()

    for number, name in enumerate(["node_start", "node_end", "interrupt", "final"]):
        watch.note(SseEvent(name, {}, float(number)))
    assert watch.first_content_s is None

    watch.note(SseEvent("candidate", {}, 7.0))
    watch.note(SseEvent("rag", {}, 9.0))
    assert watch.first_content_s == 7.0


async def test_a_route_that_streams_no_content_event_has_no_first_content_time() -> None:
    api = FakeApi()

    (record,) = await load_client(api).run_request(planned("out_of_scope"))

    assert record.first_content_ms is None


# --- AC-7: the trace ---------------------------------------------------------------------------


def test_the_trace_is_summed_without_the_calls_of_the_cache() -> None:
    errors = [{"code": 503, "lost_ms": 10}, {"code": 500, "lost_ms": 2}]
    view = {
        "trace": [
            {
                "node": "plan",
                "elapsed_ms": 30,
                "llm_calls": [
                    llm_call(
                        queue_ms=7,
                        prompt_eval_duration=4_000,
                        eval_duration=1_000,
                        server_errors=errors,
                    ),
                    llm_call(repaired=True, prompt_tokens=50, output_tokens=5),
                    llm_call(cache_hit=True, prompt_tokens=999, queue_ms=999, server_errors=[{}]),
                ],
            },
            {"node": "search", "elapsed_ms": 70, "llm_calls": []},
            {"node": "plan", "elapsed_ms": 5, "llm_calls": []},
        ]
    }

    summary = trace_summary(view, client_retries=2)

    assert summary.node_ms == {"plan": 35, "search": 70}
    assert (summary.llm_calls, summary.cache_hits) == (2, 1)
    assert (summary.prompt_tokens, summary.output_tokens) == (150, 25)
    assert summary.queue_ms == 12
    assert summary.server_errors == 2
    assert summary.repairs == 1
    assert (summary.prefill_ns, summary.decode_ns) == (4_000, 1_000)
    assert summary.client_retries == 2


async def test_the_record_carries_the_trace_of_its_last_thread() -> None:
    api = FakeApi()

    (record,) = await load_client(api).run_request(planned("job_profile"))

    assert record.trace is not None
    assert record.trace.node_ms == {"plan": 30, "search": 70}
    assert record.trace.client_retries == 0


async def test_a_busy_service_is_asked_again_for_the_trace_after_a_wait() -> None:
    api = FakeApi()
    api.run_view_statuses = [503, 503]
    sleeps: list[float] = []

    (record,) = await load_client(api, sleeps=sleeps).run_request(planned("job_profile"))

    assert record.status == "ok"
    assert record.trace is not None and record.trace.client_retries == 2
    assert len(sleeps) == 2 and all(wait > 0 for wait in sleeps)


async def test_a_service_that_stays_busy_gives_up_on_the_trace_not_on_the_request() -> None:
    api = FakeApi()
    api.run_view_statuses = [503] * 20

    (record,) = await load_client(api).run_request(planned("job_profile"))

    assert record.status == "ok" and record.trace is None
    assert api.paths().count("GET /v1/runs/t1") == TRACE_RETRIES + 1


async def test_a_run_that_cannot_be_read_is_not_asked_again() -> None:
    api = FakeApi()
    api.run_view_statuses = [404]

    (record,) = await load_client(api).run_request(planned("job_profile"))

    assert record.status == "ok" and record.trace is None
    assert api.paths().count("GET /v1/runs/t1") == 1


# --- AC-9: a failing request is a record, never the end of the run -----------------------------


@pytest.mark.parametrize("body", ["not a run", {"state": "finished"}, {"trace": [{"node": "x"}]}])
async def test_a_run_view_that_cannot_be_read_gives_no_trace_and_does_not_fail_the_request(
    body: Any,
) -> None:
    api = FakeApi()
    api.run_view_body = body

    (record,) = await load_client(api).run_request(planned("job_profile"))

    assert record.status == "ok" and record.trace is None


async def test_a_session_answer_that_cannot_be_read_is_an_error_of_the_confirmation() -> None:
    api = FakeApi()
    api.session_body = "nope"

    run, confirm = await load_client(api).run_request(planned("cv_match", cv_ids=("cv-1",)))

    assert run.status == "ok"
    assert (confirm.status, confirm.error) == ("error", "bad_response:TypeError")


@pytest.mark.parametrize(
    ("reply", "kind", "status"),
    [
        (Reply(status=500), "http_500", 500),
        (Reply(status=422), "http_422", 422),
        (Reply(status=409), "http_409", 409),
        (Reply(delay_s=10.0, events=[FINAL]), "timeout", None),
        (Reply([("error", {"code": "no_llm", "message": "x"})]), "run_error:no_llm", None),
        (Reply([START_NODE]), "stream_cut", None),
        (Reply(raw=": ping\n\n"), "empty_stream", None),
        (Reply(raw="event: final\ndata: {not json\n\n"), "bad_response:JSONDecodeError", None),
    ],
)
async def test_a_broken_answer_is_an_error_record_with_its_kind(
    reply: Reply, kind: str, status: int | None
) -> None:
    api = FakeApi()
    api.message_replies["job_profile:0"] = reply

    (record,) = await load_client(api, timeout_s=0.5).run_request(planned("job_profile"))

    assert (record.status, record.error, record.http_status) == ("error", kind, status)


@pytest.mark.parametrize(
    ("attribute", "value", "kind"),
    [("session_status", 500, "http_500"), ("cv_status", 422, "http_422")],
)
async def test_a_failing_preparation_is_an_error_record_too(
    attribute: str, value: int, kind: str
) -> None:
    api = FakeApi()
    setattr(api, attribute, value)

    (record,) = await load_client(api).run_request(planned("cv_skills", cv_ids=("cv-1",)))

    assert (record.status, record.error) == ("error", kind)
    assert record.trace is None
    assert not any("messages" in path for path in api.paths())


async def test_the_time_spent_before_a_failure_is_kept_on_the_record() -> None:
    api = FakeApi()
    api.message_replies["job_profile:0"] = Reply(status=500)

    (record,) = await load_client(api).run_request(planned("job_profile"))

    assert record.elapsed_ms == 1000.0  # open at 0, close at 1
    assert record.segments == 1


async def test_a_run_goes_on_after_a_500_a_422_and_a_timeout() -> None:
    api = FakeApi()
    api.message_replies["job_profile:0"] = Reply(status=500)
    api.message_replies["job_profile:1"] = Reply(status=422)
    api.message_replies["job_profile:2"] = Reply(delay_s=30.0, events=[FINAL])
    requests = [planned("job_profile", n) for n in range(6)]
    kept: list[StageRecord] = []

    result = await run_load(
        load_client(api, timeout_s=0.5), requests, concurrency=2, sink=kept.append
    )

    by_index = {record.index: record for record in result.records}
    errors = [by_index[n].error for n in range(6)]
    assert errors == ["http_500", "http_422", "timeout", None, None, None]
    assert sorted(r.index for r in kept) == list(range(6))
    assert result.stopped_reason is None
    summary = summarise(result.records, wall_s=result.wall_s, mock=True)
    assert (summary.requests, summary.failed_requests, summary.http_5xx) == (6, 3, 1)
    assert summary.error_rate == 0.5


# --- AC-11: concurrency ------------------------------------------------------------------------


def a_mix_of_every_route(count: int) -> list[PlannedRequest]:
    cvs = {"cv_match": ("cv-1", "cv-2"), "cv_skills": ("cv-1",), "interview_prep": ("cv-2",)}
    return [
        planned(
            ROUTES[n % len(ROUTES)],
            n,
            cv_ids=cvs.get(ROUTES[n % len(ROUTES)], ()),
            auto_approve=ROUTES[n % len(ROUTES)] == "interview_prep",
        )
        for n in range(count)
    ]


@pytest.mark.parametrize("concurrency", [1, 2, 4, 8])
async def test_twenty_requests_run_without_an_error_at_every_concurrency(concurrency: int) -> None:
    api = FakeApi()
    requests = a_mix_of_every_route(20)

    result = await run_load(
        load_client(api), requests, concurrency=concurrency, sink=lambda _record: None
    )

    assert [r.error for r in result.records if r.status == "error"] == []
    assert {r.index for r in result.records} == set(range(20))
    assert api.peak == concurrency
    assert len(set(api.sessions)) == len(api.sessions) == 20
    assert sum(r.stage == "confirm" for r in result.records) == 4


async def test_a_concurrency_below_one_is_refused() -> None:
    with pytest.raises(ValueError):
        await run_load(load_client(FakeApi()), [], concurrency=0, sink=lambda _record: None)


async def test_the_guard_is_asked_before_every_request_and_stops_the_run() -> None:
    api = FakeApi()
    answers = iter([True, True, False])
    asked: list[int] = []

    def guard() -> bool:
        asked.append(1)
        return next(answers)

    result = await run_load(
        load_client(api),
        [planned("job_profile", n) for n in range(5)],
        concurrency=1,
        sink=lambda _record: None,
        guard=guard,
        stop_reason="memória",
    )

    assert [r.index for r in result.records] == [0, 1]
    assert result.stopped_reason == "memória"
    assert len(asked) == 3


async def test_no_worker_starts_a_request_or_asks_the_guard_after_the_run_has_stopped() -> None:
    asked: list[int] = []
    answers = iter([True, True])

    def guard() -> bool:
        asked.append(1)
        return next(answers, False)

    result = await run_load(
        load_client(FakeApi()),
        [planned("job_profile", n) for n in range(8)],
        concurrency=2,
        sink=lambda _record: None,
        guard=guard,
        stop_reason="memória",
    )

    assert sorted(r.index for r in result.records) == [0, 1]
    assert len(asked) == 3


async def test_the_records_come_to_the_sink_as_the_requests_finish() -> None:
    kept: list[tuple[int, str]] = []

    await run_load(
        load_client(FakeApi()),
        [planned("cv_match", 0, cv_ids=("cv-1",)), planned("job_profile", 1)],
        concurrency=1,
        sink=lambda record: kept.append((record.index, record.stage)),
    )

    assert kept == [(0, "run"), (0, "confirm"), (1, "run")]


# --- AC-12: the files of a run -----------------------------------------------------------------


def settings_in(tmp_path: Path) -> Settings:
    return Settings(llm_backend="ollama", app_mode="normal", data_dir=tmp_path)


def options(**changes: Any) -> RunOptions:
    values: dict[str, Any] = {
        "base_url": "http://api",
        "requests": 12,
        "concurrency": 2,
        "seed": 3,
        "timeout_s": 30.0,
        "run_id": "run-a",
        "seconds_per_request": 179.0,
    }
    return RunOptions(**{**values, **changes})


def api_for(requests: int, seed: int, *, mock: bool = True) -> FakeApi:
    api = FakeApi({r.message: r.route for r in build_requests(requests, seed)})
    api.ready = {"ready": True, "mock": mock, "reasons": []}
    return api


def lines_of(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def read_json(path: Path) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return document


async def test_a_run_writes_the_jsonl_the_run_json_and_the_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    api = api_for(12, 3)

    code = await load_run(api.client(), settings_in(tmp_path), options(), FakeSource())

    folder = tmp_path / "index" / "loadtest" / "run-a"
    records = lines_of(folder / "requests.jsonl")
    assert code == 0
    assert {r["index"] for r in records} == set(range(12))
    assert len(records) == 12 + route_counts(12)["cv_match"]
    keys = {"route", "stage", "started_at", "elapsed_ms", "trace", "status", "first_content_ms"}
    assert all(keys <= set(r) for r in records)
    assert {r["stage"] for r in records if r["route"] == "cv_match"} == {"run", "confirm"}

    run = read_json(folder / "run.json")
    assert run["seed"] == 3
    assert run["options"] == {"requests": 12, "concurrency": 2, "timeout_s": 30.0}
    assert run["mix"]["counts"] == route_counts(12)
    assert run["mix"]["shares"]["job_profile"] == 40
    assert "approve:client" in run["mix"]["approvals"]
    assert run["hardware_profile"]["cpu"]["model"] == FakeSource().cpu_model()
    assert run["server"]["mock"] is True

    summary = read_json(folder / "summary.json")
    assert summary["requests"] == 12 and summary["failed_requests"] == 0
    assert summary["prefill_share"] == "n/a (mock)"
    shown = capsys.readouterr().out
    assert "legközelebbi rang" in shown and "gondolkodási és olvasási ideje" in shown


async def test_the_interview_approval_is_marked_as_the_clients_in_the_records(
    tmp_path: Path,
) -> None:
    api = api_for(12, 3)

    await load_run(api.client(), settings_in(tmp_path), options(), FakeSource())

    records = lines_of(tmp_path / "index" / "loadtest" / "run-a" / "requests.jsonl")
    approved = [r for r in records if "approve:client" in r["auto_steps"]]
    assert {r["route"] for r in approved} == {"interview_prep"}
    assert len(approved) == route_counts(12)["interview_prep"]


async def test_the_default_is_200_requests_on_a_mock_and_50_on_a_real_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "current_host", lambda: WindowsHost(8.0, 0.5))
    settings = settings_in(tmp_path)
    mock_options = options(requests=None, run_id="m", concurrency=8, seed=1)
    real_options = options(requests=None, run_id="r", concurrency=1, seed=1)

    await load_run(api_for(200, 1).client(), settings, mock_options, FakeSource())
    await load_run(api_for(50, 1, mock=False).client(), settings, real_options, FakeSource())

    root = tmp_path / "index" / "loadtest"
    assert read_json(root / "m" / "run.json")["options"]["requests"] == 200
    assert read_json(root / "r" / "run.json")["options"]["requests"] == 50
    shown = capsys.readouterr().out
    assert "mock háttér" in shown
    assert "becsült idő: 2 óra 29 perc" in shown  # 50 x 179 s = 8950 s


async def test_a_real_model_run_holds_the_run_lock_and_lets_it_go(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "current_host", lambda: WindowsHost(8.0, 0.5))
    api = api_for(4, 2, mock=False)
    lock = tmp_path / "index" / "run.lock"
    seen: list[bool] = []
    api.on_message = lambda: seen.append(lock.exists())

    code = await load_run(
        api.client(), settings_in(tmp_path), options(requests=4, seed=2), FakeSource()
    )

    assert code == 0
    assert seen and all(seen)
    assert not lock.exists()


async def test_a_mock_run_takes_no_lock(tmp_path: Path) -> None:
    api = api_for(4, 2)
    seen: list[bool] = []
    api.on_message = lambda: seen.append((tmp_path / "index" / "run.lock").exists())

    await load_run(api.client(), settings_in(tmp_path), options(requests=4, seed=2), FakeSource())

    assert seen and not any(seen)


async def test_a_real_model_run_stops_when_the_host_memory_guard_says_no(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "current_host", lambda: WindowsHost(0.5, 0.5))
    api = api_for(4, 2, mock=False)

    code = await load_run(
        api.client(), settings_in(tmp_path), options(requests=4, seed=2), FakeSource()
    )

    assert code == 2
    assert GUARD_STOP_REASON in capsys.readouterr().err
    assert api.sessions == []
    assert (tmp_path / "index" / "loadtest" / "run-a" / "summary.json").exists()


async def test_an_api_that_is_not_ready_stops_the_run_with_its_reasons(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    api = FakeApi()
    api.ready = {"ready": False, "mock": True, "reasons": ["Hiányzik az index."]}

    code = await load_run(api.client(), settings_in(tmp_path), options(), FakeSource())

    assert code == 2
    assert "Hiányzik az index." in capsys.readouterr().err
    assert api.calls == []
    assert not (tmp_path / "index" / "loadtest").exists()


async def test_an_api_that_is_not_there_is_a_message_not_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    http = httpx.AsyncClient(transport=httpx.MockTransport(refuse), base_url="http://nowhere")

    code = await load_run(http, settings_in(tmp_path), options(), FakeSource())

    assert code == 2
    assert "--base-url" in capsys.readouterr().err


async def test_an_unreadable_ready_answer_is_a_message_not_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def garbled(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>")

    http = httpx.AsyncClient(transport=httpx.MockTransport(garbled), base_url="http://x")

    code = await load_run(http, settings_in(tmp_path), options(), FakeSource())

    assert code == 2
    assert "/ready" in capsys.readouterr().err


async def test_a_backend_that_does_not_say_what_it_is_gets_the_real_model_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "current_host", lambda: WindowsHost(8.0, 0.5))
    api = api_for(4, 2)
    api.ready = {"ready": True, "reasons": []}
    lock = tmp_path / "index" / "run.lock"
    seen: list[bool] = []
    api.on_message = lambda: seen.append(lock.exists())

    await load_run(api.client(), settings_in(tmp_path), options(requests=4, seed=2), FakeSource())

    assert seen and all(seen)


async def test_a_second_real_model_run_is_refused_before_anything_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "current_host", lambda: WindowsHost(8.0, 0.5))
    api = api_for(4, 2, mock=False)
    lock = RunLock(tmp_path / "index" / "run.lock", "the-other-run", real_model=True)

    with lock, pytest.raises(AlreadyRunning):
        await load_run(
            api.client(), settings_in(tmp_path), options(requests=4, seed=2), FakeSource()
        )

    assert api.sessions == []
    assert not (tmp_path / "index" / "loadtest").exists()


def test_the_command_reports_a_second_real_model_run_and_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def refused(*_arguments: Any) -> int:
        raise AlreadyRunning(None)

    monkeypatch.setattr(cli, "_connected_run", refused)

    code = cli.run_loadtest(settings_in(tmp_path), options())

    assert code == 2
    assert "Már fut" in capsys.readouterr().err


def test_the_command_line_hands_its_options_to_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[RunOptions] = []

    def fake_run(_settings: Settings, given: RunOptions) -> int:
        seen.append(given)
        return 0

    monkeypatch.setattr(cli, "run_loadtest", fake_run)
    env = {"DATA_DIR": str(tmp_path)}
    full = ["run", "--base-url", "http://x:1", "--requests", "9", "--concurrency", "4"]
    full += ["--seed", "7", "--timeout", "12.5", "--run-id", "mine", "--seconds-per-request", "30"]

    code = cli.main(["run"], env=env)
    cli.main(full, env=env)

    assert code == 0
    default, given = seen
    assert default.base_url == "http://127.0.0.1:8000"
    assert (default.requests, default.concurrency, default.seed) == (None, 1, 1)
    assert default.timeout_s is None and default.seconds_per_request == 179.0
    assert default.run_id.startswith("loadtest-")
    assert given == RunOptions("http://x:1", 9, 4, 7, 12.5, "mine", 30.0)


def test_a_bad_setting_is_refused_before_the_run(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["run"], env={"LLM_BACKEND": "gpu"}) == 2
    assert "LLM_BACKEND" in capsys.readouterr().err


def test_the_poe_task_and_the_claude_row_follow_the_calibrate_ones(repo_root: Path) -> None:
    project = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))
    tasks = list(project["tool"]["poe"]["tasks"])

    assert project["tool"]["poe"]["tasks"]["loadtest"]["cmd"] == (
        "python -m esco_hr_agent.loadtest.cli run"
    )
    assert tasks.index("loadtest") == tasks.index("calibrate") + 1
    rows = [
        line.split("`")[1]
        for line in (repo_root / "CLAUDE.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("| `uv run poe ")
    ]
    assert rows.index("uv run poe loadtest") == rows.index("uv run poe calibrate") + 1


# --- AC-3: the real application ----------------------------------------------------------------


def real_client(served: Served, texts: dict[str, str] | None = None) -> LoadClient:
    return LoadClient(served.http, texts or {}, timeout_s=60.0)


async def test_the_real_app_answers_a_question_of_the_occupation_with_the_first_option(
    world: World,
) -> None:
    scripted(world, plans=plans_for("job_profile", 1))
    async with serving(world) as served:
        (record,) = await real_client(served).run_request(planned("job_profile", message=ASK))

    assert (record.status, record.error) == ("ok", None)
    assert record.auto_steps == ("clarify:first_option",)
    assert record.segments == 2
    assert record.first_content_ms is not None
    assert record.trace is not None
    assert "select_occupation" in record.trace.node_ms
    assert record.trace.prefill_ns == 0 and record.trace.decode_ns == 0


async def test_the_real_app_runs_a_cv_match_and_has_no_pending_row_to_confirm_in_the_mini_world(
    world: World,
) -> None:
    case = kitchen_cv("cv-alfa", "alfa")
    scripted(world, plans=plans_for("cv_match"), cvs=[case])
    async with serving(world) as served:
        run, confirm = await real_client(served, {"kitchen": case.raw}).run_request(
            planned("cv_match", message=MESSAGE, cv_ids=("kitchen",))
        )

    assert (run.status, run.error) == ("ok", None)
    # the real search of the mini world offers no skill to wait for, so there is nothing to confirm
    assert (confirm.stage, confirm.status, confirm.error) == ("confirm", "skipped", None)
    assert run.first_content_ms is not None
    assert run.trace is not None and run.trace.llm_calls >= 2


async def test_the_real_app_gets_the_interview_approved_with_its_own_hash(world: World) -> None:
    script_interview(world, [interview_cv()])
    at_today(world)
    request = planned(
        "interview_prep", message=INTERVIEW_MESSAGE, cv_ids=("alfa",), auto_approve=True
    )
    async with serving(world) as served:
        (record,) = await real_client(served, {"alfa": interview_cv().raw}).run_request(request)
        sent = served.runtime.outbox.list_entries()

    assert (record.status, record.error) == ("ok", None)
    assert record.auto_steps == ("approve:client",)
    assert len(sent) == 1


async def test_the_real_app_keeps_an_approval_the_client_was_not_told_to_give(
    world: World,
) -> None:
    script_interview(world, [interview_cv()])
    at_today(world)
    request = planned("interview_prep", message=INTERVIEW_MESSAGE, cv_ids=("alfa",))
    async with serving(world) as served:
        (record,) = await real_client(served, {"alfa": interview_cv().raw}).run_request(request)
        sent = served.runtime.outbox.list_entries()

    assert (record.status, record.error) == ("error", "unexpected_question:approval")
    assert sent == ()


# --- STATUS Q158: one process at a time on a run, a mock run too -------------------------------


async def test_q158_a_mock_run_is_refused_while_another_process_works_on_its_folder(
    tmp_path: Path,
) -> None:
    api = api_for(4, 2)
    folder = tmp_path / "index" / "loadtest" / "T1-c8"
    other = RunLock(folder / cli.RUN_LOCK, "T1-c8", real_model=True)

    with other, pytest.raises(AlreadyRunning):
        await load_run(
            api.client(),
            settings_in(tmp_path),
            options(requests=4, seed=2, run_id="T1-c8"),
            FakeSource(),
        )

    assert api.sessions == []
    assert not (folder / "requests.jsonl").exists()


async def test_q158_the_folder_lock_of_a_mock_run_is_held_during_it_and_let_go_after(
    tmp_path: Path,
) -> None:
    api = api_for(4, 2)
    lock = tmp_path / "index" / "loadtest" / "T1-c1" / cli.RUN_LOCK
    seen: list[bool] = []
    api.on_message = lambda: seen.append(lock.exists())

    await load_run(
        api.client(),
        settings_in(tmp_path),
        options(requests=4, seed=2, run_id="T1-c1"),
        FakeSource(),
    )

    assert seen and all(seen)
    assert not lock.exists()
