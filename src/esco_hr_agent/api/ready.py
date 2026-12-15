"""Readiness (DESIGN 13, T-22): which of the conditions of a run hold, and the work to find out.

The API starts whatever is missing. `Readiness` checks four conditions, names every one that fails
in a Hungarian sentence, and builds the `Deps` of the graph once the data allows it:

1. the catalogue is there and of the pinned release,
2. the embedder model files have the pinned SHA-256 (about 11 s on a cold read),
3. the index: the BM25 files, the Qdrant collection and a point for every concept,
4. the model is warm and has the pinned digest (read live from the backend).

The slow checks run in worker threads from `run_forever`, which repeats a failed one until it
passes, so a Qdrant or an Ollama that starts later is noticed. `report` only reads the last
results and never waits. Before a check has run its reason is "Még ellenőrzöm".
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Protocol, get_args, runtime_checkable

from qdrant_client import QdrantClient

from esco_hr_agent.api.schemas import ModelView, ReadyResponse, StackView
from esco_hr_agent.config import Settings
from esco_hr_agent.domain import Intent
from esco_hr_agent.esco.catalogue import Catalogue, CatalogueError
from esco_hr_agent.esco.fetch import DEFAULT_RELEASE
from esco_hr_agent.esco.models import Kind
from esco_hr_agent.extraction.cache import ExtractionCache
from esco_hr_agent.graph.deps import Deps, RawStore
from esco_hr_agent.ingest.pipeline import CATALOGUE_FILE, lexical_file_name
from esco_hr_agent.llm.base import LLMBackend
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.rag.search import make_search_esco
from esco_hr_agent.retrieval.base import ToolUnavailable
from esco_hr_agent.retrieval.embedder import QUERY_THREADS, Embedder, OnnxE5Embedder
from esco_hr_agent.retrieval.hybrid import HybridRetriever, LexicalIndexes, load_lexical_indexes
from esco_hr_agent.retrieval.model_files import ModelFileError, ModelSpec, verify_model_files
from esco_hr_agent.retrieval.vector_store import (
    VectorStore,
    VectorStoreError,
    connect,
    embedder_collection_name,
)
from esco_hr_agent.tools.calendars import Calendar, CalendarError, load_calendar
from esco_hr_agent.tools.outbox import Outbox

#: what this build can do: the job profile, the CV match, the skills of a CV and the interview
FEATURES: frozenset[Intent] = frozenset({"job_profile", "cv_match", "cv_skills", "interview_prep"})
_KINDS: tuple[Kind, ...] = get_args(Kind)
_QDRANT_TIMEOUT_S = 10
_CATALOGUE = "a katalógus"
_MODEL = "a beágyazó modellfájl"
_CALENDARS = "a naptárak"
_INDEX = "az index"
_ORDER = (_CATALOGUE, _MODEL, _CALENDARS, _INDEX)
_NO_CALENDAR = "Nincs betölthető naptár: az interjúhoz legalább egy naptár kell."
_BAD_CALENDAR = "A naptárak nem olvashatók."
_log = logging.getLogger(__name__)


async def _repeat(work: Callable[[], Awaitable[None]], poll_s: float) -> None:
    while True:
        await work()
        await asyncio.sleep(poll_s)


@runtime_checkable
class WarmBackend(Protocol):
    """A backend that must be warmed up (Ollama). The mock has none of these and is always ready."""

    def is_ready(self) -> bool: ...

    def not_ready_reason(self) -> str | None: ...

    async def warm_up(self) -> None: ...


class Readiness:
    """The conditions, their last results and the `Deps` built from them; see the module text."""

    def __init__(
        self,
        *,
        settings: Settings,
        backend: LLMBackend,
        llm: LLMClient,
        cache: ExtractionCache,
        raw_store: RawStore,
        outbox: Outbox,
        contact_of: Callable[[str], str | None],
        now: Callable[[], datetime],
        model_spec: ModelSpec,
        embedder: Embedder | None = None,
        qdrant: QdrantClient | None = None,
    ) -> None:
        self._settings = settings
        self._backend = backend
        self._llm = llm
        self._cache = cache
        self._raw_store = raw_store
        self._outbox = outbox
        self._contact_of = contact_of
        self._now = now
        self._spec = model_spec
        self._embedder = embedder
        self._qdrant = qdrant
        self._owns_qdrant = qdrant is None
        self._catalogue: Catalogue | None = None
        self._results: dict[str, str | None] = {}
        self._calendars: tuple[Calendar, ...] = ()
        self._retrieval: tuple[Catalogue, HybridRetriever] | None = None
        self._deps: Deps | None = None
        self._closed = False

    @property
    def deps(self) -> Deps | None:
        """The dependencies of the graph, or `None` while anything is missing."""
        return self._deps if not self.reasons() else None

    def reasons(self) -> list[str]:
        """One Hungarian sentence for every condition that does not hold (empty: ready)."""
        found = [self._reason_of(name) for name in _ORDER]
        found.append(self._llm_reason())
        return [reason for reason in found if reason is not None]

    def report(self) -> ReadyResponse:
        """The answer of `/ready`; it reads results only and never waits for a check."""
        reasons = self.reasons()
        return ReadyResponse(
            ready=not reasons,
            reasons=reasons,
            mock=self._settings.llm_backend == "mock",
            features=sorted(FEATURES),
            model=ModelView(label=self._backend.model, digest=self._llm.digest),
            hw_profile=self._settings.hw_profile,
            stack=StackView(
                extraction_cache=self._settings.extraction_cache,
                use_mmap=self._settings.use_mmap,
            ),
        )

    async def run_forever(self, poll_s: float) -> None:
        """Check, wait `poll_s`, check again: a failed check is repeated until it passes."""
        # The warm-up of the model can take minutes; the file checks must not wait behind it.
        await asyncio.gather(
            _repeat(self._data_checks, poll_s),
            _repeat(self._warm_up, poll_s),
        )

    def close(self) -> None:
        """Close what the checks opened (the injected parts belong to whoever injected them).

        A check that is still running in its thread closes by itself what it opens after this.
        """
        self._closed = True
        if self._catalogue is not None:
            self._catalogue.close()
        if self._owns_qdrant and self._qdrant is not None:
            self._qdrant.close()

    # Checking

    async def _data_checks(self) -> None:
        await self._check(_CATALOGUE, self._open_catalogue)
        await self._check(_MODEL, self._verify_model)
        await self._check(_CALENDARS, self._load_calendars)
        await self._check(_INDEX, self._open_index)
        self._assemble()

    async def _check(self, name: str, check: Callable[[], str | None]) -> None:
        if name in self._results and self._results[name] is None:
            return
        try:
            self._results[name] = await asyncio.to_thread(check)
        except Exception as error:  # a check must end in a reason, never in a dead task
            _log.warning("check_failed: %s", type(error).__name__)
            self._results[name] = f"Az ellenőrzés hibával leállt: {name} ({type(error).__name__})."

    async def _warm_up(self) -> None:
        backend = self._backend
        if isinstance(backend, WarmBackend) and not backend.is_ready():
            try:
                await backend.warm_up()
            except Exception as error:  # the checks go on; the backend stays not ready
                _log.warning("warm_up_failed: %s", type(error).__name__)

    def _open_catalogue(self) -> str | None:
        path = self._settings.data_dir / "index" / CATALOGUE_FILE
        try:
            self._catalogue = Catalogue.open(path, expected_release=DEFAULT_RELEASE)
        except CatalogueError as error:
            return str(error)
        if self._closed:
            self._catalogue.close()
        return None

    def _verify_model(self) -> str | None:
        try:
            verify_model_files(self._settings.data_dir, self._spec)
        except ModelFileError as error:
            return str(error)
        return None

    def _open_index(self) -> str | None:
        if self._catalogue is None or self._results.get(_MODEL) is not None:
            return "Az index nem ellenőrizhető, amíg a katalógus és a modellfájl nincs rendben."
        try:
            retriever = self._retriever(self._catalogue)
            for kind in _KINDS:
                reason = retriever.unavailable_reason(kind)
                if reason is not None:
                    return reason
                retriever.check_points(kind)
        except ToolUnavailable as error:
            return error.reason
        except (VectorStoreError, ModelFileError) as error:
            return str(error)
        self._retrieval = (self._catalogue, retriever)
        return None

    def _assemble(self) -> None:
        """Build the `Deps` once the index and the calendars are both there, whichever came last."""
        if self._deps is None and self._retrieval is not None and self._calendars:
            self._deps = self._build_deps(*self._retrieval)

    def _retriever(self, catalogue: Catalogue) -> HybridRetriever:
        if self._embedder is None:
            self._embedder = OnnxE5Embedder.from_files(
                self._settings.data_dir, threads=QUERY_THREADS
            )
        if self._qdrant is None:
            self._qdrant = connect(self._settings.qdrant_url, _QDRANT_TIMEOUT_S)
            if self._closed:
                self._qdrant.close()
        store = VectorStore(
            self._qdrant,
            embedder_collection_name(DEFAULT_RELEASE, self._embedder),
            self._embedder.dim,
        )
        try:
            store.check_config()
        except VectorStoreError:
            raise
        except Exception as error:
            reason = f"A Qdrant nem érhető el: {self._settings.qdrant_url}."
            raise ToolUnavailable("qdrant", reason) from error
        return HybridRetriever(
            store=store,
            embedder=self._embedder,
            lexical={kind: self._lexical(kind) for kind in _KINDS},
            catalogue_uris={kind: catalogue.uris_of(kind) for kind in _KINDS},
            rag=self._settings.rag,
        )

    def _lexical(self, kind: Kind) -> LexicalIndexes:
        folder = self._settings.data_dir / "index"
        return load_lexical_indexes(
            folder / lexical_file_name(kind, "hu"), folder / lexical_file_name(kind, "en")
        )

    def _build_deps(self, catalogue: Catalogue, retriever: HybridRetriever) -> Deps:
        search = make_search_esco(
            retriever=retriever, catalogue=catalogue, llm=self._llm, rag=self._settings.rag
        )
        return Deps(
            llm=self._llm,
            catalogue=catalogue,
            search=search,
            raw_store=self._raw_store,
            settings=self._settings,
            features=FEATURES,
            extraction_cache=self._cache,
            outbox=self._outbox,
            calendars=self._calendars,
            contact_of=self._contact_of,
            now=self._now,
        )

    def _load_calendars(self) -> str | None:
        """Read the synthetic calendars of the interviewers; the reason names no path or line.

        Without a calendar there is no interview, so a missing folder, an empty one and a file that
        cannot be trusted keep the service from being ready, and a check that failed is repeated.
        """
        folder = self._settings.data_dir / "synthetic" / "calendars"
        try:
            self._calendars = tuple(load_calendar(path) for path in sorted(folder.glob("*.yaml")))
        except CalendarError as error:
            _log.warning("calendars_unreadable: %s", type(error).__name__)
            return _BAD_CALENDAR
        return None if self._calendars else _NO_CALENDAR

    # Reading

    def _reason_of(self, name: str) -> str | None:
        if name not in self._results:
            return f"Még ellenőrzöm: {name}."
        return self._results[name]

    def _llm_reason(self) -> str | None:
        backend = self._backend
        return backend.not_ready_reason() if isinstance(backend, WarmBackend) else None
