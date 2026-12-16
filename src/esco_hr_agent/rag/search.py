"""`search_esco`: the one function through which the main graph uses the RAG subgraph."""

from collections.abc import Collection, Sequence
from dataclasses import replace
from typing import Protocol

from esco_hr_agent.config import RagConstants
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.esco.models import Kind
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.rag.graph import build_rag_graph
from esco_hr_agent.rag.nodes import RagNodes
from esco_hr_agent.rag.state import RagResult, RagState
from esco_hr_agent.retrieval.base import Retriever


class SearchEsco(Protocol):
    """Search the ESCO catalogue for a text (DESIGN 7).

    `exact_terms` (for an occupation the job title) and `en_query` (for a skill the English
    term) are extra inputs of the label match and of the English list. `proposed_terms` are
    labels a model proposed that the user did not write: they name a concept only when the
    search found it too (STATUS Q198; T-52).
    """

    async def __call__(
        self,
        query: str,
        kind: Kind,
        filter_uris: Collection[str] | None = None,
        *,
        exact_terms: Sequence[str] = (),
        en_query: str | None = None,
        proposed_terms: Sequence[str] = (),
    ) -> RagResult: ...


def make_search_esco(
    *, retriever: Retriever, catalogue: Catalogue, llm: LLMClient, rag: RagConstants
) -> SearchEsco:
    """Build the subgraph once; the returned function may be called again and concurrently."""
    graph = build_rag_graph(RagNodes(retriever, catalogue, llm, rag))
    max_attempts = {"occupation": rag.max_attempts_occupation, "skill": rag.max_attempts_skill}

    async def search_esco(
        query: str,
        kind: Kind,
        filter_uris: Collection[str] | None = None,
        *,
        exact_terms: Sequence[str] = (),
        en_query: str | None = None,
        proposed_terms: Sequence[str] = (),
    ) -> RagResult:
        # a `str` is a valid `Sequence[str]` for mypy, but it would be matched letter by letter
        if isinstance(exact_terms, str):
            raise TypeError("exact_terms must be a list of texts, not one text")
        if isinstance(proposed_terms, str):
            raise TypeError("proposed_terms must be a list of texts, not one text")
        if isinstance(filter_uris, str):
            raise TypeError("filter_uris must be a list of URIs, not one URI")
        start: RagState = {
            "query": query,
            "kind": kind,
            "filter_uris": None if filter_uris is None else list(filter_uris),
            "max_attempts": max_attempts[kind],
            "exact_terms": exact_terms,
            "proposed_terms": proposed_terms,
            "en_query": en_query,
            "attempts": 0,
            "queries_tried": [],
            "hits_tried": [],
            "trace": [],
        }
        final = await graph.ainvoke(start)
        result: RagResult = final["result"]
        return replace(result, trace=replace(result.trace, events=tuple(final["trace"])))

    return search_esco
