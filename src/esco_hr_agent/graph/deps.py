"""The injected dependencies of the main graph (DESIGN 4.2): one object, built in one place.

Nodes read what they need from `Deps`; nothing is global, so a test swaps the model, the search
and the raw store for fakes without patching.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from esco_hr_agent.config import Settings
from esco_hr_agent.domain import Intent
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.extraction.cache import ExtractionCache
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.rag.search import SearchEsco
from esco_hr_agent.tools.calendars import Calendar
from esco_hr_agent.tools.outbox import Outbox


class RawStore(Protocol):
    """The raw texts the API keeps (messages and CVs); the graph only gets their references."""

    def get_text(self, ref: str) -> str:
        """The raw text behind `ref`."""
        ...


@dataclass(frozen=True)
class Deps:
    """Everything a node may call. `features` are the intents this build can carry out.

    The interview step has its own parts: the `outbox` of "sent" letters, the interviewers'
    `calendars`, `contact_of` (the address of a CV, looked up only when a letter is sent) and `now`,
    a clock that gives a timezone-aware time (Europe/Budapest) so a test can fix the day.
    """

    llm: LLMClient
    catalogue: Catalogue
    search: SearchEsco
    raw_store: RawStore
    settings: Settings
    features: frozenset[Intent]
    extraction_cache: ExtractionCache
    outbox: Outbox
    calendars: tuple[Calendar, ...]
    contact_of: Callable[[str], str | None]
    now: Callable[[], datetime]
