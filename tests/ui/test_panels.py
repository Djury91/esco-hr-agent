"""T-26 AC-5, AC-6: what the two panels show, as rows (the drawing is in `test_app.py`).

Each test feeds the log the events a run produces, in the order the API sends them.
"""

from typing import Any

from esco_hr_agent.ui import texts
from esco_hr_agent.ui.panels import (
    RagLog,
    StepLog,
    hit_rows,
    retry_count,
    step_rows,
    verdict_text,
)
from ui.ui_rig import (
    COOK_URI,
    WAITER_URI,
    candidate_event,
    hit,
    llm_call,
    node_end,
    node_start,
    rag_event,
)


def feed(log: StepLog, *events: tuple[str, dict[str, Any]]) -> None:
    for name, data in events:
        if name == "node_start":
            log.start(data)
        elif name == "node_end":
            log.finish(data)
        elif name == "candidate":
            log.candidate(data["candidate"]["alias"])


def column(rows: list[dict[str, str]], name: str) -> list[str]:
    return [row[name] for row in rows]


def test_ac5_the_steps_come_in_the_order_they_started_with_their_numbers() -> None:
    log = StepLog()
    feed(
        log,
        node_start("guard_input"),
        node_end("guard_input", elapsed_ms=5),
        node_start("plan"),
        node_end(
            "plan",
            elapsed_ms=1200,
            calls=[llm_call(queue_ms=300), llm_call(queue_ms=50)],
            prompt_tokens=210,
            output_tokens=35,
            retries=1,
        ),
    )

    rows = step_rows(log)

    assert column(rows, texts.COLUMNS_STEPS[0]) == ["Bemenet ellenőrzése", "Tervezés"]
    plan = rows[1]
    assert plan["Idő (ms)"] == "1200"
    assert plan["LLM-hívás"] == "2"
    assert plan["Token (be / ki)"] == "210 / 35"
    assert plan["Várakozás (ms)"] == "350"
    assert plan["Újrapróbálás"] == "1"
    assert plan["Állapot"] == "kész"


def test_ac5_a_running_step_has_no_numbers_yet() -> None:
    log = StepLog()
    feed(log, node_start("guard_input"), node_end("guard_input"), node_start("plan"))

    running = step_rows(log)[1]

    assert running["Állapot"] == "fut"
    assert [running[name] for name in texts.COLUMNS_STEPS[2:7]] == ["", "", "", "", ""]


def test_ac5_a_cached_call_adds_no_waiting_time() -> None:
    log = StepLog()
    feed(
        log,
        node_start("plan"),
        node_end("plan", calls=[llm_call(queue_ms=900, cache_hit=True), llm_call(queue_ms=10)]),
    )

    assert step_rows(log)[0]["Várakozás (ms)"] == "10"


def test_ac5_the_5xx_errors_of_the_calls_are_listed() -> None:
    log = StepLog()
    feed(
        log,
        node_start("plan"),
        node_end("plan", calls=[llm_call(server_errors=[(503, 1200), (500, 40)])], retries=2),
    )

    assert step_rows(log)[0]["5xx hiba"] == "503 (1200 ms), 500 (40 ms)"


def test_ac5_the_send_branches_are_one_row_per_candidate() -> None:
    log = StepLog()
    feed(
        log,
        node_start("assess_candidate"),
        node_start("assess_candidate"),
        candidate_event("Jelölt B"),
        node_end("assess_candidate", elapsed_ms=30),
        candidate_event("Jelölt A"),
        node_end("assess_candidate", elapsed_ms=40),
    )

    names = column(step_rows(log), "Lépés")

    assert names == ["Jelölt értékelése: Jelölt B", "Jelölt értékelése: Jelölt A"]


def test_ac5_the_nodes_of_a_subgraph_hang_under_their_parent_and_are_not_summed() -> None:
    log = StepLog()
    feed(
        log,
        node_start("resolve_occupation"),
        node_start("hybrid_retrieve", "resolve_occupation"),
        node_end("hybrid_retrieve", "resolve_occupation", elapsed_ms=70, calls=[llm_call()]),
        node_end("resolve_occupation", elapsed_ms=90, calls=[llm_call()]),
    )

    rows = step_rows(log)

    assert column(rows, "Lépés") == ["Foglalkozás keresése", "↳ Keresés"]
    assert column(rows, "Idő (ms)") == ["90", "70"]
    assert column(rows, "LLM-hívás") == ["1", "1"]


def test_ac5_an_end_without_a_start_is_still_shown() -> None:
    log = StepLog()
    feed(log, node_end("compose_answer", elapsed_ms=None))

    (row,) = step_rows(log)

    assert (row["Lépés"], row["Idő (ms)"], row["Állapot"]) == ("Válasz összeállítása", "", "kész")


def test_ac5_odd_events_do_not_raise() -> None:
    log = StepLog()
    log.start({})
    log.finish({"node": 5, "llm_calls": "x", "retries": None, "elapsed_ms": "no"})
    log.finish({"node": "plan", "llm_calls": [1, {"queue_ms": "a", "server_errors": [3, {}]}]})

    assert len(step_rows(log)) == 2


def test_ac6_the_hits_are_ranked_by_their_place_with_the_cosine_and_the_language() -> None:
    attempt = {
        "hits": [
            hit(COOK_URI, "szakács", 0.9124),
            hit(WAITER_URI, "waiter", None, lang="en"),
            hit("http://x/3", "séf", 1),
        ]
    }

    rows = hit_rows(attempt)

    assert column(rows, "Rang") == ["1", "2", "3"]
    assert column(rows, "Név") == ["szakács", "waiter", "séf"]
    assert column(rows, "URI") == [COOK_URI, WAITER_URI, "http://x/3"]
    assert column(rows, "Hasonlóság (koszinusz)") == ["0,912", "csak kulcsszavas találat", "1,000"]
    assert column(rows, "Nyelv") == ["hu", "en", "hu"]


def test_ac6_the_verdicts_are_hungarian() -> None:
    assert verdict_text("exact") == "pontos egyezés"
    assert verdict_text("ambiguous") == "megerősítésre vár"
    assert verdict_text("insufficient") == "nincs megbízható egyezés"
    assert verdict_text("whatever") == "ismeretlen ítélet"
    assert verdict_text(None) == "ismeretlen ítélet"


def test_ac6_the_retries_are_the_attempts_after_the_first() -> None:
    _, one = rag_event(attempts=[[hit(COOK_URI, "a", 0.5)]])
    _, two = rag_event(attempts=[[], [hit(COOK_URI, "a", 0.5)]])

    assert (retry_count(one), retry_count(two), retry_count({})) == (0, 1, 0)


def test_ac6_the_log_keeps_every_search() -> None:
    log = RagLog()
    log.add(rag_event(query="a")[1])
    log.add(rag_event(query="b", kind="skill")[1])

    assert [search["query"] for search in log.searches] == ["a", "b"]


def test_ac6_odd_hits_do_not_raise() -> None:
    assert hit_rows({"hits": [1, {"cos": True, "label": 5}, {}]})[0]["Hasonlóság (koszinusz)"] == (
        "csak kulcsszavas találat"
    )
    assert hit_rows({}) == []
