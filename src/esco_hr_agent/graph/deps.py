"""The injected dependencies of the main graph (DESIGN 4.2): one object, built in one place.

Nodes read what they need from `Deps`; nothing is global, so a test swaps the model, the search
and the raw store for fakes without patching.
"""

from dataclasses import dataclass
from typing import Protocol

from esco_hr_agent.config import Settings
from esco_hr_agent.domain import Intent
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.extraction.cache import ExtractionCache
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.rag.search import SearchEsco


class RawStore(Protocol):
    """The raw texts the API keeps (messages and CVs); the graph only gets their references."""

    def get_text(self, ref: str) -> str:
        """The raw text behind `ref`."""
        ...


@dataclass(frozen=True)
class Deps:
    """Everything a node may call. `features` are the intents this build can carry out."""

    llm: LLMClient
    catalogue: Catalogue
    search: SearchEsco
    raw_store: RawStore
    settings: Settings
    features: frozenset[Intent]
    extraction_cache: ExtractionCache
