"""T-24 AC-14: the tools as LangChain tools, next to the plain functions the nodes call.

`invoke` of a tool gives what the function gives (`ainvoke` for `search_esco`, which is async).
The registry only wraps: the nodes keep calling the functions (ADR-002), and the dependency of a
tool (the catalogue, the search) is not an input the caller can set.
"""

from pathlib import Path

import pytest
from langchain_core.tools import BaseTool
from pydantic import BaseModel, ValidationError
from support.assess import S1, S3, S5
from support.esco import COOK, UNKNOWN_URI, WAITER
from support.graph import make_graph_rig
from support.rag import found

from esco_hr_agent.domain import SkillGapResult
from esco_hr_agent.esco.catalogue import Catalogue, UnknownUri
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.tools.compare import CandidateGap, compare_candidates
from esco_hr_agent.tools.esco_lookup import esco_lookup
from esco_hr_agent.tools.registry import langchain_tools
from esco_hr_agent.tools.skill_gap import skill_gap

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
