"""Helpers for the tests of the demo CVs and the demo mock backend (T-25).

`DemoRig` is the compiled main graph over the mini catalogue with `DemoMockBackend` and a fake
retriever, like `support/graph.py` but with the demo backend. `confirmed_essentials` runs the real
chain for one CV, without a model: the guard, the extraction (on the demo mock), the label search
and the three-state rows.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

from esco_hr_agent.config import RagConstants, Settings
from esco_hr_agent.domain import ChatRequest, Intent, OccupationRef
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.extraction.extract import extract
from esco_hr_agent.extraction.normalise import normalise_mentions
from esco_hr_agent.extraction.rows import build_rows
from esco_hr_agent.graph.build import MainGraph, build_graph
from esco_hr_agent.graph.checkpoint import checkpoint_serializer
from esco_hr_agent.llm.base import LlmRequest, RawChat
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.llm.demo_mock import DemoMockBackend
from esco_hr_agent.rag.search import make_search_esco
from esco_hr_agent.retrieval.base import RetrievalOutput
from support.fakes import FakeRetriever
from support.graph import (
    CV_MATCH_FEATURES,
    STRONG_ANSWER,
    InMemoryRawStore,
    build_deps,
    config,
)
from support.guard import guard_cv

CV_DIR = Path(__file__).resolve().parents[2] / "data" / "synthetic" / "cvs"


def read_cv(name: str) -> str:
    """The text of a demo CV file (`cv-01.md`)."""
    return (CV_DIR / name).read_text(encoding="utf-8")


@dataclass(frozen=True)
class DemoRig:
    """A compiled main graph on the demo mock; `raw` holds the messages and the CVs."""

    graph: MainGraph
    raw: InMemoryRawStore
    backend: DemoMockBackend


def make_demo_rig(catalogue: Catalogue, *, cv_match: bool = False) -> DemoRig:
    """The graph over the mini catalogue; the retriever finds the occupations for "szakács" only."""
    backend = DemoMockBackend()
    client = LLMClient(backend)
    search = make_search_esco(
        retriever=FakeRetriever({"szakács": STRONG_ANSWER}, default=RetrievalOutput(hits=())),
        catalogue=catalogue,
        llm=client,
        rag=RagConstants(),
    )
    raw = InMemoryRawStore()
    deps = build_deps(
        llm=client,
        catalogue=catalogue,
        search=search,
        raw_store=raw,
        settings=Settings(app_mode="test"),
        features=CV_MATCH_FEATURES if cv_match else frozenset({"job_profile"}),
    )
    graph = build_graph(deps, InMemorySaver(serde=checkpoint_serializer()))
    return DemoRig(graph, raw, backend)


async def run_demo(rig: DemoRig, message: str, cvs: dict[str, str] | None = None) -> dict[str, Any]:
    """Store the message and the CVs, run the graph, return the final state."""
    rig.raw.put("msg-1", message)
    for cv_id, text in (cvs or {}).items():
        rig.raw.put(cv_id, text)
    request = ChatRequest(message_ref="msg-1", cv_ids=tuple(cvs or {}))
    result: dict[str, Any] = await rig.graph.ainvoke({"request": request}, config("demo"))
    return result


async def confirmed_essentials(
    text: str, occupation: OccupationRef, catalogue: Catalogue
) -> tuple[int, int]:
    """`(confirmed essential skills, model calls)` of the CV, by the real code and no model.

    The retriever finds nothing, so a skill is confirmed only by an exact label match.
    """
    cv = await guard_cv(text)
    client = LLMClient(DemoMockBackend())
    extracted = await extract(cv, client)
    search = make_search_esco(
        retriever=FakeRetriever({}, default=RetrievalOutput(hits=())),
        catalogue=catalogue,
        llm=client,
        rag=RagConstants(),
    )
    mentions = await normalise_mentions(extracted.mentions, occupation, search)
    rows = build_rows(cv, mentions, occupation, (), catalogue)
    confirmed = sum(1 for row in rows if row.required and row.state == "confirmed")
    return confirmed, len(extracted.calls)


# --- the interview on the demo mock (T-33 AC-15) -----------------------------------------------

INTERVIEW_FEATURES: frozenset[Intent] = frozenset({*CV_MATCH_FEATURES, "interview_prep"})


class RecordingDemoMock(DemoMockBackend):
    """The demo mock that remembers the names of the prompts it was asked, in order."""

    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def chat(self, request: LlmRequest, json_schema: dict[str, Any] | None) -> RawChat:
        self.prompts.append(request.prompt_name)
        return await super().chat(request, json_schema)


@dataclass(frozen=True)
class DemoInterviewRig:
    """The main graph on the demo mock with `interview_prep` on; `raw` holds message and CVs."""

    graph: MainGraph
    raw: InMemoryRawStore
    backend: RecordingDemoMock


def make_demo_interview_rig(catalogue: Catalogue) -> DemoInterviewRig:
    """Like `make_demo_rig`, with the interview on, and the default outbox, calendars and clock."""
    backend = RecordingDemoMock()
    client = LLMClient(backend)
    search = make_search_esco(
        retriever=FakeRetriever({"szakács": STRONG_ANSWER}, default=RetrievalOutput(hits=())),
        catalogue=catalogue,
        llm=client,
        rag=RagConstants(),
    )
    raw = InMemoryRawStore()
    deps = build_deps(
        llm=client,
        catalogue=catalogue,
        search=search,
        raw_store=raw,
        settings=Settings(app_mode="test"),
        features=INTERVIEW_FEATURES,
    )
    return DemoInterviewRig(
        build_graph(deps, InMemorySaver(serde=checkpoint_serializer())), raw, backend
    )


async def run_demo_interview(
    rig: DemoInterviewRig, message: str, occupation_uri: str, cvs: dict[str, str] | None = None
) -> dict[str, Any]:
    """Run the request with the occupation of the session already chosen (the demo plan has no
    job title for an interview, so the session must know the position)."""
    rig.raw.put("msg-1", message)
    for cv_id, text in (cvs or {}).items():
        rig.raw.put(cv_id, text)
    request = ChatRequest(
        message_ref="msg-1", cv_ids=tuple(cvs or {}), session_occupation_uri=occupation_uri
    )
    result: dict[str, Any] = await rig.graph.ainvoke({"request": request}, config("demo-interview"))
    return result
