"""Helpers for the tests of the main graph (T-06): a raw store, a ready-made graph and its fakes.

`make_graph_rig` wires the mini ESCO catalogue, a scripted mock LLM and a fake retriever into a
compiled main graph over an `InMemorySaver` with the strict checkpoint serializer. Read
`rig.backend.calls` and `rig.retriever.calls` afterwards to see what the graph asked.
"""

import dataclasses
import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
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
from esco_hr_agent.tools.calendars import Calendar
from esco_hr_agent.tools.outbox import Outbox
from support.esco import CASHIER, COOK, DEVELOPER, SHOP_ASSISTANT, WAITER
from support.fakes import FakeRetriever
from support.invitation import Clock, Resolver, free_calendars
from support.rag import found

PLAN = "plan.v2"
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
    """The scripted answer of the plan prompt (the four fields of DESIGN 8.1)."""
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
    outbox: Outbox
    clock: Clock
    contacts: Resolver

    def restarted(self) -> MainGraph:
        """A new compiled graph over the same saver: what a restarted process would have."""
        return build_graph(self.deps, self.saver)


#: the fields of the interview step (T-33); they are given to `Deps` only when it has them
INTERVIEW_DEPS = ("outbox", "calendars", "contact_of", "now")


def build_deps(*, extraction_cache: ExtractionCache | None = None, **fields_of_deps: Any) -> Deps:
    """`Deps` of the given fields; the extraction cache is `NoCache` unless a test names one.

    The fields of the interview step (`INTERVIEW_DEPS`) that a test does not name get a harmless
    default: an in-memory outbox, three free calendars, no addresses and the fixed "today"
    2026-12-14 (Europe/Budapest). They are skipped while `Deps` does not have them, so the same
    helper works before and after the card that adds them.
    """
    cache = extraction_cache if extraction_cache is not None else NoCache()
    known = {field.name for field in dataclasses.fields(Deps)}
    given = {
        name: value
        for name, value in fields_of_deps.items()
        if name in known or name not in INTERVIEW_DEPS
    }
    if "outbox" in known and "outbox" not in given:
        given["outbox"] = Outbox(Path(":memory:"), clock=Clock())
    if "calendars" in known and "calendars" not in given:
        given["calendars"] = free_calendars()
    if "contact_of" in known and "contact_of" not in given:
        given["contact_of"] = Resolver({})
    if "now" in known and "now" not in given:
        given["now"] = Clock()
    return Deps(extraction_cache=cache, **given)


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
    outbox: Outbox | None = None,
    calendars: Sequence[Calendar] | None = None,
    contacts: Resolver | None = None,
    clock: Clock | None = None,
) -> GraphRig:
    """The main graph over the fakes. `backend` replaces the scripted mock (for `unavailable`).

    The interview step gets `outbox` (in memory unless given), `calendars` (three free ones),
    `contacts` (the address look-up, a recording `Resolver`) and `clock` (a settable "now",
    2026-12-14 10:00 in Budapest). Without a `Deps` field for them they only sit in the rig.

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
    the_clock = clock if clock is not None else Clock()
    the_contacts = contacts if contacts is not None else Resolver({})
    the_outbox = outbox if outbox is not None else Outbox(Path(":memory:"), clock=the_clock)
    deps = build_deps(
        outbox=the_outbox,
        calendars=tuple(calendars) if calendars is not None else free_calendars(),
        contact_of=the_contacts,
        now=the_clock,
        llm=client,
        catalogue=catalogue,
        search=search,
        raw_store=raw,
        settings=settings or Settings(),
        features=features,
        extraction_cache=extraction_cache,
    )
    saver = InMemorySaver(serde=checkpoint_serializer())
    rig_graph = build_graph(deps, saver)
    return GraphRig(
        rig_graph, deps, saver, mock, retriever, raw, the_outbox, the_clock, the_contacts
    )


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
