"""The retriever protocol and its value types (DESIGN 6.1, 7).

A `Retriever` returns the fused hit list of one query; the real one (BM25, dense, RRF) comes in
T-10 to T-12. The RAG subgraph depends on this protocol only.
"""

from collections.abc import Collection
from dataclasses import dataclass
from typing import Protocol

from pydantic.dataclasses import dataclass as pydantic_dataclass

from esco_hr_agent.esco.models import Kind


@pydantic_dataclass(frozen=True, slots=True)
class QueryVariants:
    """The text of one search: `raw` for the label match, `hu` and `en` for the lists."""

    raw: str
    hu: str
    en: str


@dataclass(frozen=True, slots=True)
class Hit:
    """One fused hit. The ranks count from 1 and are `None` when the list did not hold it."""

    uri: str
    rrf_score: float
    dense_cos: float | None
    rank_bm25_hu: int | None = None
    rank_bm25_en: int | None = None
    rank_dense: int | None = None


@dataclass(frozen=True, slots=True)
class RetrievalOutput:
    """The fused hits in order; `degraded` means the dense list was not available."""

    hits: tuple[Hit, ...]
    degraded: bool = False


class ToolUnavailable(Exception):  # noqa: N818 - the name is fixed by DESIGN 13 and the card
    """A tool cannot answer (for example the index is down or does not fit the catalogue).

    `reason` is a short text for the operator; it never holds the user's text.
    """

    def __init__(self, tool: str, reason: str) -> None:
        super().__init__(f"{tool}: {reason}")
        self.tool = tool
        self.reason = reason


class Retriever(Protocol):
    """Search the index of one kind, optionally inside `filter_uris`, for at most `limit` hits."""

    async def retrieve(
        self,
        variants: QueryVariants,
        kind: Kind,
        filter_uris: Collection[str] | None,
        limit: int,
    ) -> RetrievalOutput: ...
