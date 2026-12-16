"""Types of the RAG subgraph: the state (DESIGN 5.2) and the result of one search (DESIGN 7)."""

import operator
from collections.abc import Sequence
from typing import Annotated, Literal, TypedDict

from pydantic.dataclasses import dataclass

from esco_hr_agent.esco.models import Kind
from esco_hr_agent.retrieval.base import Hit, QueryVariants
from esco_hr_agent.trace import TraceEvent

Verdict = Literal["exact", "ambiguous", "insufficient"]


@dataclass(frozen=True, slots=True)
class RagHit:
    """A candidate for the user: the catalogue label and its language, the dense cosine if any."""

    uri: str
    label: str
    lang: str
    cos: float | None


@dataclass(frozen=True, slots=True)
class RagAttempt:
    """One search that was run: its query and the hits the retriever gave (before grading)."""

    query: QueryVariants
    hits: tuple[RagHit, ...]


@dataclass(frozen=True, slots=True)
class RagTrace:
    """What was tried (`rag_traces` of the main state): queries, hits and the node events."""

    query: str
    kind: Kind
    verdict: Verdict
    attempts: tuple[RagAttempt, ...]
    events: tuple[TraceEvent, ...]


@dataclass(frozen=True, slots=True)
class RagResult:
    """The answer of `search_esco`. `hits` is empty when the verdict is `insufficient`."""

    verdict: Verdict
    hits: tuple[RagHit, ...]
    degraded: bool
    exact_label: str | None
    attempts: int
    trace: RagTrace


class RagState(TypedDict, total=False):
    """The state of the subgraph (DESIGN 5.2).

    `search_esco` sets the inputs, `attempts`, `queries_tried`, `hits_tried` and `trace` before
    the run; every other field has the one writing node named in DESIGN 5.2. `hits_tried` (the
    hits of each search, parallel to `queries_tried`) and `gave_up` (the rewrite or the query
    was unusable, so there is no new search) are private to the subgraph.
    """

    query: str
    kind: Kind
    filter_uris: list[str] | None
    max_attempts: int
    exact_terms: Sequence[str]
    proposed_terms: Sequence[str]
    en_query: str | None
    current_query: QueryVariants
    queries_tried: Annotated[list[QueryVariants], operator.add]
    attempts: int
    candidates: list[Hit]
    degraded: bool
    verdict: Verdict
    result: RagResult
    trace: Annotated[list[TraceEvent], operator.add]
    hits_tried: Annotated[list[tuple[RagHit, ...]], operator.add]
    gave_up: bool
