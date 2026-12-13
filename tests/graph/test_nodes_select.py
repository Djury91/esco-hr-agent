"""`select_occupation`: the session shortcut, the closed choice and the invalid resume values.

T-06 AC-2 (the sentence of the options), AC-3 and AC-13. The graph tests use the real
checkpointer round trip (`InMemorySaver` with the strict serializer), because what a failed
resume leaves in the checkpoint is exactly what AC-3 is about.
"""

import json
from typing import Any

import pytest
from support.esco import (
    COOK,
    COOK_ESSENTIAL,
    COOK_OPTIONAL,
    DEVELOPER,
    SKILL_SERVE_CUSTOMERS,
    UNKNOWN_URI,
    WAITER,
)
from support.graph import (
    AMBIGUOUS_MESSAGE,
    PLAN,
    GraphRig,
    make_graph_rig,
    option_uris,
    payload_of,
    plan_json,
    resume,
    run_message,
    stored_bytes,
    trace_nodes,
    values_of,
)
from support.graph_state import plan_of
from support.rag import found

from esco_hr_agent.domain import ChatRequest, OccupationRef
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.graph.nodes.select import (
    InvalidResumeValue,
    check_choice,
    first_sentence,
    make_select_occupation,
)
from esco_hr_agent.graph.state import AgentState

EVIL = "http://evil.example/occupation/999"


# --- the first sentence of a description (AC-2) ---------------------------------------------------


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("A szakács ételeket készít. Emellett vásárol.", "A szakács ételeket készít."),
        (
            "Étteremben dolgozik, pl. Budapesten. A második mondat.",
            "Étteremben dolgozik, pl. Budapesten.",
        ),
        ("Pl. egy étteremben főz. A második mondat.", "Pl. egy étteremben főz."),
        ("Ételt készít, stb. Budapesten is. Második.", "Ételt készít, stb. Budapesten is."),
        ("Mit csinál? Főz.", "Mit csinál?"),
        ("Főz! Sütni is tud.", "Főz!"),
        ("A szakács\nételt készít.  Második.", "A szakács ételt készít."),
        ("3.5 órát dolgozik naponta. Második.", "3.5 órát dolgozik naponta."),
        ("Ételt készít", "Ételt készít"),
        ("Ételt készít.", "Ételt készít."),
        ("", ""),
        ("   \n ", ""),
    ],
)
def test_the_first_sentence_of_a_description(description: str, expected: str) -> None:
    assert first_sentence(description) == expected


# --- the closed set of choices (AC-3) -------------------------------------------------------------


def test_an_offered_uri_and_none_are_valid_choices() -> None:
    offered = frozenset({COOK, WAITER})

    assert check_choice(COOK, offered) == COOK
    assert check_choice("none", offered) == "none"


@pytest.mark.parametrize("value", [EVIL, "", "NONE", COOK + " ", COOK.upper()])
def test_any_other_choice_is_refused_without_echoing_it(value: str) -> None:
    with pytest.raises(InvalidResumeValue) as refused:
        check_choice(value, frozenset({COOK, WAITER}))

    assert (refused.value.field, refused.value.reason) == ("choice", "not_offered")
    assert value not in str(refused.value) or value == ""
    assert isinstance(refused.value, ValueError)


# --- the session shortcut (AC-13) -----------------------------------------------------------------


def _session_state(uri: str | None, *, reselect: bool = False) -> AgentState:
    request = ChatRequest(message_ref="msg-1", session_occupation_uri=uri, reselect=reselect)
    return {"request": request, "plan": plan_of("cv_match"), "masked_message": "Illesszük a CV-ket"}


async def test_a_session_occupation_is_loaded_from_the_catalogue_without_a_question(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_graph_rig(esco_catalogue)

    update = await make_select_occupation(rig.deps)(_session_state(COOK))

    assert update["selected_occupation"] == OccupationRef(
        uri=COOK,
        label="szakács",
        lang="hu",
        isco_code="5120",
        essential_skills=COOK_ESSENTIAL,
        optional_skills=COOK_OPTIONAL,
    )
    assert update.get("clarification") is None
    assert "errors" not in update
    assert [event.node for event in update["trace"]] == ["select_occupation"]
    assert rig.backend.calls == []
    assert rig.retriever.calls == []


@pytest.mark.parametrize("uri", [UNKNOWN_URI, SKILL_SERVE_CUSTOMERS, "semmi"])
async def test_an_unknown_session_occupation_is_a_fatal_error(
    esco_catalogue: Catalogue, uri: str
) -> None:
    rig = make_graph_rig(esco_catalogue)

    update = await make_select_occupation(rig.deps)(_session_state(uri))

    (error,) = update["errors"]
    assert (error.code, error.node, error.fatal) == (
        "unknown_session_occupation",
        "select_occupation",
        True,
    )
    assert "selected_occupation" not in update
    assert len(update["trace"]) == 1


@pytest.mark.parametrize("uri", [None, COOK])
async def test_without_a_search_and_a_usable_session_choice_the_node_refuses_to_guess(
    esco_catalogue: Catalogue, uri: str | None
) -> None:
    rig = make_graph_rig(esco_catalogue)
    state = _session_state(uri, reselect=uri is not None)

    with pytest.raises(ValueError, match="search"):
        await make_select_occupation(rig.deps)(state)


# --- invalid resume values (AC-3) -----------------------------------------------------------------


async def _paused(catalogue: Catalogue) -> GraphRig:
    rig = make_graph_rig(catalogue, llm={PLAN: [plan_json("job_profile", None)]})
    result = await run_message(rig, AMBIGUOUS_MESSAGE)
    assert payload_of(result)["type"] == "occupation_choice"
    return rig


def _still_paused(values: dict[str, Any]) -> bool:
    return (
        trace_nodes(values) == ["guard_input", "plan", "resolve_occupation"]
        and "selected_occupation" not in values
        and "answer" not in values
        and "status" not in values
    )


INVALID_VALUES: list[object] = [
    {"choice": EVIL},
    {"choice": SKILL_SERVE_CUSTOMERS},
    {"choice": ""},
    {"choice": "NONE"},
    {"choice": COOK + " "},
    {"choice": 5},
    {"choice": None},
    {"choice": [COOK]},
    {"choice": COOK, "extra": 1},
    {"uri": COOK},
    COOK,
    "none",
    [COOK],
    42,
    True,
]


@pytest.mark.parametrize("value", INVALID_VALUES, ids=repr)
async def test_an_invalid_value_leaves_the_run_paused_and_the_next_valid_one_works(
    esco_catalogue: Catalogue, value: object
) -> None:
    rig = await _paused(esco_catalogue)

    with pytest.raises(InvalidResumeValue) as refused:
        await resume(rig.graph, value)

    assert refused.value.field
    assert refused.value.reason
    snapshot = await rig.graph.aget_state({"configurable": {"thread_id": "t1"}})
    assert snapshot.next == ("select_occupation",)
    assert _still_paused(snapshot.values)
    done = await resume(rig.graph, {"choice": WAITER})
    assert done["status"] == "done"
    assert done["selected_occupation"].uri == WAITER


async def test_the_refusal_does_not_echo_the_value(
    esco_catalogue: Catalogue,
) -> None:
    rig = await _paused(esco_catalogue)

    with pytest.raises(InvalidResumeValue) as refused:
        await resume(rig.graph, {"choice": EVIL})

    assert EVIL not in str(refused.value)
    assert EVIL not in repr(refused.value)


async def test_a_refused_value_is_gone_from_the_checkpoint_after_the_next_valid_answer(
    esco_catalogue: Catalogue,
) -> None:
    """LangGraph keeps it as a pending write until then; the API check of T-23 keeps it out."""
    rig = await _paused(esco_catalogue)
    with pytest.raises(InvalidResumeValue):
        await resume(rig.graph, {"choice": EVIL})

    await resume(rig.graph, {"choice": WAITER})

    assert EVIL.encode() not in stored_bytes(rig.saver)


async def test_several_invalid_values_in_a_row_never_poison_the_thread(
    esco_catalogue: Catalogue,
) -> None:
    rig = await _paused(esco_catalogue)

    for value in INVALID_VALUES:
        with pytest.raises(InvalidResumeValue):
            await resume(rig.graph, value)
    done = await resume(rig.graph, {"choice": COOK})

    assert done["selected_occupation"].uri == COOK
    assert done["status"] == "done"
    assert trace_nodes(done) == [
        "guard_input",
        "plan",
        "resolve_occupation",
        "select_occupation",
        "compose_answer",
    ]


async def test_after_a_restart_the_paused_run_still_takes_the_next_valid_value(
    esco_catalogue: Catalogue,
) -> None:
    rig = await _paused(esco_catalogue)
    with pytest.raises(InvalidResumeValue):
        await resume(rig.graph, {"choice": EVIL})
    restarted = rig.restarted()

    with pytest.raises(InvalidResumeValue):
        await resume(restarted, {"choice": "másik"})
    snapshot = await restarted.aget_state({"configurable": {"thread_id": "t1"}})
    assert snapshot.next == ("select_occupation",)
    done = await resume(restarted, {"choice": WAITER})

    assert done["selected_occupation"].uri == WAITER
    assert done["status"] == "done"


async def test_the_same_question_is_asked_again_after_a_refusal(
    esco_catalogue: Catalogue,
) -> None:
    rig = await _paused(esco_catalogue)
    snapshot = await rig.graph.aget_state({"configurable": {"thread_id": "t1"}})
    before = [interrupt.value for interrupt in snapshot.interrupts]
    with pytest.raises(InvalidResumeValue):
        await resume(rig.graph, {"choice": EVIL})

    after = await rig.graph.aget_state({"configurable": {"thread_id": "t1"}})

    assert [interrupt.value for interrupt in after.interrupts] == before
    assert json.dumps(before)


async def test_none_of_these_ends_the_run_without_an_occupation(
    esco_catalogue: Catalogue,
) -> None:
    rig = await _paused(esco_catalogue)

    done = await resume(rig.graph, {"choice": "none"})

    assert done["status"] == "no_result"
    assert done["selected_occupation"] is None
    assert done["clarification"].choice == "none"
    assert done["trace"][-1].node == "compose_answer"
    assert COOK not in done["answer"].text


async def test_the_chosen_uri_must_come_from_the_list_that_was_shown(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_graph_rig(
        esco_catalogue,
        llm={PLAN: [plan_json("job_profile", None)]},
        default=found(COOK, WAITER),
    )
    result = await run_message(rig, AMBIGUOUS_MESSAGE)
    assert option_uris(payload_of(result)) == [COOK, WAITER]

    # the developer is a real occupation of the catalogue, but it was not offered
    with pytest.raises(InvalidResumeValue) as refused:
        await resume(rig.graph, {"choice": DEVELOPER})

    assert refused.value.reason == "not_offered"
    done = await resume(rig.graph, {"choice": WAITER})
    assert done["selected_occupation"].uri == WAITER


async def test_an_empty_mapping_selects_nothing_and_keeps_the_run_paused(
    esco_catalogue: Catalogue,
) -> None:
    rig = await _paused(esco_catalogue)

    again = await resume(rig.graph, {})

    assert payload_of(again)["type"] == "occupation_choice"
    assert _still_paused(await values_of(rig.graph))
