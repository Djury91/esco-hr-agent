"""Helpers for the tests of the main graph (T-06): a raw store, a ready-made graph and its fakes.

`make_graph_rig` wires the mini ESCO catalogue, a scripted mock LLM and a fake retriever into a
compiled main graph over an `InMemorySaver` with the strict checkpoint serializer. Read
`rig.backend.calls` and `rig.retriever.calls` afterwards to see what the graph asked.
"""

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from esco_hr_agent.config import RagConstants, Settings
from esco_hr_agent.domain import ChatRequest, Intent
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.extraction.cache import ExtractionCache, NoCache
from esco_hr_agent.graph.build import MainGraph, build_graph
from esco_hr_agent.graph.checkpoint import checkpoint_serializer
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.llm.mock import MockBackend, Script
from esco_hr_agent.rag.search import make_search_esco
from esco_hr_agent.retrieval.base import RetrievalOutput
from support.esco import CASHIER, COOK, DEVELOPER, SHOP_ASSISTANT, WAITER
from support.fakes import FakeRetriever
from support.rag import found

PLAN = "plan.v1"
MESSAGE_REF = "msg-1"
SUMMARY = "summary.v1"
#: a summary that is fine for every route of the mini world: it cites fact 1 and has no number
FINE_SUMMARY = "A szakács foglalkozásról szól az összefoglaló [1]."
JOB_PROFILE_ONLY: frozenset[Intent] = frozenset({"job_profile"})
CV_MATCH_FEATURES: frozenset[Intent] = JOB_PROFILE_ONLY | {"cv_match"}
# The occupations of the mini catalogue in the order a retriever may return them: the cook is
# second, so "the cook first" can only come from the code.
DEFAULT_ORDER = (WAITER, COOK, DEVELOPER, SHOP_ASSISTANT, CASHIER)
STRONG_ANSWER = found(*DEFAULT_ORDER)
# No label of the mini catalogue and no known cook: the retriever's first hit is reliable.
AMBIGUOUS_MESSAGE = "Valakit keresek, aki a konyhában ételeket készít"


class InMemoryRawStore:
    """The raw texts of the API store, by reference. An unknown reference raises `KeyError`."""

    def __init__(self, texts: Mapping[str, str] | None = None) -> None:
        self._texts = dict(texts or {})

    def put(self, ref: str, text: str) -> None:
        """Store (or replace) a text."""
        self._texts[ref] = text

    def get_text(self, ref: str) -> str:
        """The raw text of `ref`."""
        return self._texts[ref]


def plan_json(
    intent: str = "job_profile",
    job_title: str | None = "szakács",
    target_candidate: str | None = None,
    constraints: dict[str, str | None] | None = None,
) -> str:
    """The scripted answer of `plan.v1` (the four fields of DESIGN 8.1)."""
    return json.dumps(
        {
            "intent": intent,
            "job_title": job_title,
            "target_candidate": target_candidate,
            "constraints": constraints,
        }
    )


@dataclass(frozen=True)
class GraphRig:
    """A compiled main graph with its fakes."""

    graph: MainGraph
    deps: Deps
    saver: InMemorySaver
    backend: MockBackend
    retriever: FakeRetriever
    raw: InMemoryRawStore

    def restarted(self) -> MainGraph:
        """A new compiled graph over the same saver: what a restarted process would have."""
        return build_graph(self.deps, self.saver)


def build_deps(*, extraction_cache: ExtractionCache | None = None, **fields_of_deps: Any) -> Deps:
    """`Deps` of the given fields; the extraction cache is `NoCache` unless a test names one."""
    cache = extraction_cache if extraction_cache is not None else NoCache()
    return Deps(extraction_cache=cache, **fields_of_deps)


def make_graph_rig(
    catalogue: Catalogue,
    *,
    llm: Mapping[str, Script] | None = None,
    backend: MockBackend | None = None,
    scripted: Mapping[str, RetrievalOutput | Exception] | None = None,
    default: RetrievalOutput | Exception = STRONG_ANSWER,
    settings: Settings | None = None,
    features: frozenset[Intent] = JOB_PROFILE_ONLY,
    extraction_cache: ExtractionCache | None = None,
) -> GraphRig:
    """The main graph over the fakes. `backend` replaces the scripted mock (for `unavailable`).

    `extraction_cache` is the cache the nodes get (`NoCache` when omitted). The summary (T-21) has
    an answer in every rig, so a test of another step need not script it; whether it is asked at
    all is the table of `support/compose_routes.py`.
    """
    script: dict[str, Script] = {SUMMARY: lambda _request: FINE_SUMMARY, **(llm or {})}
    mock = backend if backend is not None else MockBackend.from_responses(script)
    client = LLMClient(mock)
    retriever = FakeRetriever(scripted or {}, default=default)
    search = make_search_esco(
        retriever=retriever, catalogue=catalogue, llm=client, rag=RagConstants()
    )
    raw = InMemoryRawStore()
    deps = build_deps(
        llm=client,
        catalogue=catalogue,
        search=search,
        raw_store=raw,
        settings=settings or Settings(),
        features=features,
        extraction_cache=extraction_cache,
    )
    saver = InMemorySaver(serde=checkpoint_serializer())
    return GraphRig(build_graph(deps, saver), deps, saver, mock, retriever, raw)


def config(thread: str = "t1") -> RunnableConfig:
    """The run config of one thread."""
    return RunnableConfig(configurable={"thread_id": thread})


async def run_message(
    rig: GraphRig, message: str, *, thread: str = "t1", **request_fields: Any
) -> dict[str, Any]:
    """Store `message` and run the graph on it; extra keywords are `ChatRequest` fields."""
    rig.raw.put(MESSAGE_REF, message)
    request = ChatRequest(message_ref=MESSAGE_REF, **request_fields)
    result: dict[str, Any] = await rig.graph.ainvoke({"request": request}, config(thread))
    return result


async def resume(graph: MainGraph, value: object, *, thread: str = "t1") -> dict[str, Any]:
    """Resume the paused thread with `value`."""
    result: dict[str, Any] = await graph.ainvoke(Command(resume=value), config(thread))
    return result


async def values_of(graph: MainGraph, thread: str = "t1") -> dict[str, Any]:
    """The stored state of the thread."""
    snapshot = await graph.aget_state(config(thread))
    values: dict[str, Any] = snapshot.values
    return values


def payload_of(result: Mapping[str, Any]) -> dict[str, Any]:
    """The payload of the one interrupt of a paused run."""
    (interrupt,) = result["__interrupt__"]
    payload: dict[str, Any] = interrupt.value
    return payload


def option_uris(payload: Mapping[str, Any]) -> list[str]:
    """The URIs of the options of an `occupation_choice` payload, in order."""
    return [option["uri"] for option in payload["options"]]


def trace_nodes(values: Mapping[str, Any]) -> list[str]:
    """The node names of the trace, in order."""
    return [event.node for event in values["trace"]]


def stored_bytes(saver: InMemorySaver) -> bytes:
    """Everything the saver holds, all threads: checkpoints, blobs, pending writes."""
    return b"\n".join(_leaf_bytes([saver.storage, saver.writes, saver.blobs]))


def _leaf_bytes(node: object) -> Iterator[bytes]:
    if isinstance(node, bytes):
        yield node
    elif isinstance(node, str):
        yield node.encode("utf-8")
    elif isinstance(node, Mapping):
        for key, value in node.items():
            yield from _leaf_bytes(key)
            yield from _leaf_bytes(value)
    elif isinstance(node, list | tuple):
        for item in node:
            yield from _leaf_bytes(item)
