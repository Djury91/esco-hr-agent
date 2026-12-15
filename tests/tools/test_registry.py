"""T-24 AC-14: the tools as LangChain tools, next to the plain functions the nodes call.

`invoke` of a tool gives what the function gives (`ainvoke` for `search_esco`, which is async).
The registry only wraps: the nodes keep calling the functions (ADR-002), and the dependency of a
tool (the catalogue, the search) is not an input the caller can set.
"""

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from langchain_core.tools import BaseTool
from pydantic import BaseModel, ValidationError
from support.assess import S1, S3, S5
from support.esco import COOK, UNKNOWN_URI, WAITER
from support.graph import make_graph_rig
from support.invitation import (
    CV_A,
    EMAIL_A,
    LABEL,
    NOW,
    OWNERS,
    SLOT,
    Resolver,
    approve,
    make_draft,
    reject,
)
from support.rag import found

from esco_hr_agent.domain import SkillGapResult
from esco_hr_agent.esco.catalogue import Catalogue, UnknownUri
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.tools.compare import CandidateGap, compare_candidates
from esco_hr_agent.tools.esco_lookup import esco_lookup
from esco_hr_agent.tools.invitation import (
    ApprovalRequired,
    draft_hash_of,
    draft_invitation,
)
from esco_hr_agent.tools.registry import langchain_tools
from esco_hr_agent.tools.skill_gap import skill_gap
from esco_hr_agent.tools.slots import default_window, find_interview_slots

NAMES = {"search_esco", "esco_lookup", "skill_gap", "compare_candidates"}
GRAPH_FOLDER = Path(__file__).resolve().parents[2] / "src" / "esco_hr_agent" / "graph"


def _deps(catalogue: Catalogue) -> Deps:
    return make_graph_rig(catalogue, scripted={"szakács": found(COOK, WAITER)}).deps


def _tools(catalogue: Catalogue) -> dict[str, BaseTool]:
    return {tool.name: tool for tool in langchain_tools(_deps(catalogue))}


def test_ac14_the_registry_has_the_four_ready_tools_with_name_description_and_schema(
    esco_catalogue: Catalogue,
) -> None:
    tools = _tools(esco_catalogue)

    assert set(tools) >= NAMES  # T-33 and T-34 add their own
    for name in NAMES:
        tool = tools[name]
        assert tool.name == name
        assert tool.description.strip(), name
        assert isinstance(tool.args_schema, type) and issubclass(tool.args_schema, BaseModel), name


def test_ac14_the_input_of_a_tool_is_what_the_function_takes_from_the_caller_and_no_more(
    esco_catalogue: Catalogue,
) -> None:
    tools = _tools(esco_catalogue)

    def fields(name: str) -> set[str]:
        schema = tools[name].args_schema
        assert isinstance(schema, type) and issubclass(schema, BaseModel)
        return set(schema.model_fields)

    assert fields("esco_lookup") == {"uri"}
    assert fields("skill_gap") == {"occupation_uri", "confirmed_uris", "pending_uris"}
    assert fields("compare_candidates") == {"gaps"}
    assert (
        {"query", "kind"}
        <= fields("search_esco")
        <= {
            "query",
            "kind",
            "filter_uris",
            "exact_terms",
            "en_query",
        }
    )


def test_ac14_esco_lookup_gives_what_the_function_gives(esco_catalogue: Catalogue) -> None:
    tool = _tools(esco_catalogue)["esco_lookup"]

    assert tool.invoke({"uri": COOK}) == esco_lookup(COOK, esco_catalogue)
    assert tool.invoke({"uri": S1}) == esco_lookup(S1, esco_catalogue)


def test_ac14_a_tool_fails_like_the_function_does(esco_catalogue: Catalogue) -> None:
    tool = _tools(esco_catalogue)["esco_lookup"]

    with pytest.raises(UnknownUri):
        tool.invoke({"uri": UNKNOWN_URI})
    with pytest.raises(ValidationError):
        tool.invoke({})
    with pytest.raises(ValidationError):
        tool.invoke({"uri": 5})


def test_ac14_skill_gap_gives_what_the_function_gives(esco_catalogue: Catalogue) -> None:
    tool = _tools(esco_catalogue)["skill_gap"]

    result = tool.invoke({"occupation_uri": COOK, "confirmed_uris": [S1, S3], "pending_uris": [S5]})

    assert isinstance(result, SkillGapResult)
    assert result == skill_gap(COOK, {S1, S3}, {S5}, esco_catalogue)
    assert result.essential_coverage is None  # `S5` is pending: no number
    with pytest.raises(UnknownUri):
        tool.invoke({"occupation_uri": UNKNOWN_URI, "confirmed_uris": [], "pending_uris": []})


def test_ac14_compare_candidates_gives_what_the_function_gives(esco_catalogue: Catalogue) -> None:
    tool = _tools(esco_catalogue)["compare_candidates"]
    gaps = [
        CandidateGap(
            cv_id="cv-a", alias="A jelölt", gap=skill_gap(COOK, {S1, S3}, set(), esco_catalogue)
        ),
        CandidateGap(
            cv_id="cv-b", alias="B jelölt", gap=skill_gap(COOK, {S1}, set(), esco_catalogue)
        ),
    ]

    result = tool.invoke({"gaps": gaps})

    assert result == compare_candidates(gaps)
    assert result is not None and [row.cv_id for row in result.rows] == ["cv-a", "cv-b"]
    pending = CandidateGap(
        cv_id="cv-c", alias="C jelölt", gap=skill_gap(COOK, {S1}, {S5}, esco_catalogue)
    )
    assert tool.invoke({"gaps": [gaps[0], pending]}) is None


async def test_ac14_search_esco_is_async_and_gives_what_the_search_gives(
    esco_catalogue: Catalogue,
) -> None:
    deps = _deps(esco_catalogue)
    tool = {tool.name: tool for tool in langchain_tools(deps)}["search_esco"]

    via_tool = await tool.ainvoke({"query": "szakács", "kind": "occupation"})
    direct = await deps.search("szakács", "occupation")

    assert via_tool.verdict == direct.verdict
    assert [hit.uri for hit in via_tool.hits] == [hit.uri for hit in direct.hits]
    assert [hit.uri for hit in via_tool.hits][:2] == [COOK, WAITER]


def test_ac14_the_nodes_still_call_the_functions_not_the_tools() -> None:
    sources = {path: path.read_text(encoding="utf-8") for path in GRAPH_FOLDER.rglob("*.py")}

    users = [
        path.name
        for path, text in sources.items()
        if "tools.registry" in text or "langchain_tools" in text or "langchain_core.tools" in text
    ]

    assert sources, "the folder of the graph was not found"
    assert users == []


# --- T-33 AC-15: the tools of the interview ----------------------------------------------------

INTERVIEW_TOOLS = {"find_interview_slots", "draft_invitation", "send_invitation"}


def _interview_deps(catalogue: Catalogue) -> Deps:
    """The deps with an in-memory outbox, three free calendars and an address for `CV_A`."""
    return make_graph_rig(catalogue, contacts=Resolver()).deps


def _interview_tools(deps: Deps) -> dict[str, BaseTool]:
    return {tool.name: tool for tool in langchain_tools(deps)}


def _fields(tool: BaseTool) -> set[str]:
    assert isinstance(tool.args_schema, type) and issubclass(tool.args_schema, BaseModel)
    return set(tool.args_schema.model_fields)


def test_ac15_the_registry_adds_the_three_tools_of_the_interview(esco_catalogue: Catalogue) -> None:
    tools = _interview_tools(_interview_deps(esco_catalogue))

    assert set(tools) >= NAMES | INTERVIEW_TOOLS
    for name in INTERVIEW_TOOLS:
        assert tools[name].description.strip(), name
        assert isinstance(tools[name].args_schema, type), name


def test_ac15_the_input_of_an_interview_tool_is_what_the_caller_decides_and_no_more(
    esco_catalogue: Catalogue,
) -> None:
    tools = _interview_tools(_interview_deps(esco_catalogue))

    # the outbox and the address look-up come from the `Deps`; the caller cannot choose them
    assert _fields(tools["send_invitation"]) == {"draft", "decision"}
    assert _fields(tools["draft_invitation"]) == {
        "draft_id",
        "cv_id",
        "occupation_label",
        "slot",
        "interviewers",
        "location",
    }
    slots = _fields(tools["find_interview_slots"])
    assert "calendars" not in slots  # the calendars are those that were read at the start
    assert {"window"} <= slots <= {"window", "duration_min", "buffer_min", "constraint", "holidays"}


def test_ac15_find_interview_slots_gives_what_the_function_gives_for_the_calendars_of_the_deps(
    esco_catalogue: Catalogue,
) -> None:
    deps = _interview_deps(esco_catalogue)
    window = default_window(NOW)

    found = _interview_tools(deps)["find_interview_slots"].invoke(
        {"window": window, "duration_min": 45}
    )

    assert found == find_interview_slots(deps.calendars, window, 45)
    assert found and all(slot.end - slot.start == timedelta(minutes=45) for slot in found)
    assert {name for slot in found for name in slot.participants} == set(OWNERS)


def test_ac15_draft_invitation_gives_what_the_function_gives(esco_catalogue: Catalogue) -> None:
    tool = _interview_tools(_interview_deps(esco_catalogue))["draft_invitation"]
    arguments: dict[str, Any] = {
        "draft_id": f"run-1:{CV_A}",
        "cv_id": CV_A,
        "occupation_label": LABEL,
        "slot": SLOT,
        "interviewers": ["Teszt Anna"],
        "location": None,
    }

    drafted = tool.invoke(arguments)

    assert drafted == draft_invitation(**{**arguments, "interviewers": ("Teszt Anna",)})
    assert drafted.draft_hash == draft_hash_of(drafted)


def test_ac15_send_invitation_without_a_valid_approval_raises_and_writes_nothing(
    esco_catalogue: Catalogue,
) -> None:
    deps = _interview_deps(esco_catalogue)
    tool = _interview_tools(deps)["send_invitation"]
    draft = make_draft()
    other = make_draft(draft_id=f"run-9:{CV_A}")
    cases = {
        "no_decision": None,
        "rejected": reject(draft),
        "hash_mismatch": approve(other),
    }

    for reason, decision in cases.items():
        with pytest.raises(ApprovalRequired) as caught:
            tool.invoke({"draft": draft, "decision": decision})

        assert caught.value.reason == reason

    assert deps.outbox.list_entries() == ()
    assert deps.contact_of.calls == []  # type: ignore[attr-defined]  # not even the address was read


def test_ac15_send_invitation_with_an_approval_sends_once_like_the_function(
    esco_catalogue: Catalogue,
) -> None:
    deps = _interview_deps(esco_catalogue)
    tool = _interview_tools(deps)["send_invitation"]
    draft = make_draft()

    first = tool.invoke({"draft": draft, "decision": approve(draft)})
    second = tool.invoke({"draft": draft, "decision": approve(draft)})

    assert first == second == deps.outbox.find(draft.draft_hash)
    (entry,) = deps.outbox.list_entries()
    assert (entry.recipient, entry.cv_id, entry.body) == (EMAIL_A, CV_A, draft.body)
