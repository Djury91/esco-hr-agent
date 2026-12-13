"""Helpers for the RAG tests (T-04): hits, scripted outputs and a ready-made search."""

import json
from collections.abc import Mapping
from dataclasses import dataclass

from esco_hr_agent.config import RagConstants
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.llm.mock import MockBackend, Script
from esco_hr_agent.rag.search import SearchEsco, make_search_esco
from esco_hr_agent.retrieval.base import Hit, RetrievalOutput
from support.fakes import FakeRetriever
from support.llm import scripted_client

REWRITE = "rewrite_query.v1"
STRONG = 0.95  # above every tau_low
WEAK = 0.5  # below every tau_low


def hit(uri: str, cos: float | None = STRONG) -> Hit:
    """A retriever hit with a dense cosine (or none)."""
    return Hit(uri=uri, rrf_score=0.5, dense_cos=cos)


def found(*uris: str, cos: float | None = STRONG) -> RetrievalOutput:
    """An output whose hits all have the same cosine, in the given order."""
    return RetrievalOutput(hits=tuple(hit(uri, cos) for uri in uris))


def rewrite_json(terms_hu: list[str], terms_en: list[str]) -> str:
    """The scripted answer of `rewrite_query.v1`."""
    return json.dumps({"terms_hu": terms_hu, "terms_en": terms_en})


@dataclass(frozen=True)
class Rig:
    """A search with its fakes: read `retriever.calls` and `backend.calls` afterwards."""

    search: SearchEsco
    retriever: FakeRetriever
    backend: MockBackend


def make_rig(
    catalogue: Catalogue,
    scripted: Mapping[str, RetrievalOutput | Exception] | None = None,
    *,
    default: RetrievalOutput | Exception | None = None,
    llm: Mapping[str, Script] | None = None,
    rag: RagConstants | None = None,
) -> Rig:
    """A `search_esco` over a fake retriever and a scripted mock LLM (no script: no LLM call)."""
    retriever = FakeRetriever(scripted or {}, default=default)
    scripted_llm = scripted_client(llm or {})
    search = make_search_esco(
        retriever=retriever,
        catalogue=catalogue,
        llm=scripted_llm.client,
        rag=rag or RagConstants(),
    )
    return Rig(search, retriever, scripted_llm.backend)
