"""The rules and the nodes of the RAG subgraph (DESIGN 6.1; ADR-006).

`grade`, `tau_low_for`, `first_variants` and `label_matches` are pure rules; `RagNodes` holds the
injected dependencies and the three node functions. The model only proposes search words: the
verdict, the label match and the order of the candidates come from code, and only from the
original input (`query`, `en_query`, `exact_terms`), never from the rewritten words.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from esco_hr_agent.config import RagConstants
from esco_hr_agent.esco.catalogue import Catalogue, normalise_label
from esco_hr_agent.esco.models import Kind
from esco_hr_agent.llm.base import LlmContextOverflow, LlmInvalidOutput, LlmRequest
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.llm.prompts import load_prompt, tagged
from esco_hr_agent.rag.state import (
    RagAttempt,
    RagHit,
    RagResult,
    RagState,
    RagTrace,
    Verdict,
)
from esco_hr_agent.retrieval.base import Hit, QueryVariants, Retriever, ToolUnavailable
from esco_hr_agent.trace import traced

REWRITE_PROMPT = "rewrite_query"
REWRITE_NUM_PREDICT = 80
_TOOL = "search_esco"


@dataclass(frozen=True, slots=True)
class Grade:
    """The verdict, the candidates to offer (empty if `insufficient`) and the exact concept."""

    verdict: Verdict
    hits: tuple[Hit, ...]
    exact_uri: str | None


def tau_low_for(kind: Kind, filtered: bool, rag: RagConstants) -> float:
    """The `tau_low` of the search mode (DESIGN 6.1): a filter changes it for skills only."""
    if kind == "occupation":
        return rag.tau_low_occupation
    return rag.tau_low_skill_filtered if filtered else rag.tau_low_skill


def grade(
    *,
    kind: Kind,
    hits: Sequence[Hit],
    preferred: frozenset[str],
    labelled: frozenset[str],
    tau_low: float,
    offered: int,
) -> Grade:
    """The deterministic verdict, in this order (DESIGN 6.1).

    `labelled` are the concepts named by the input (after the filter), `preferred` those of them
    named by a primary label. A label match gives `exact` (one concept; for an occupation a
    primary label) or else `ambiguous` with the matched concepts first, whatever the cosine is.
    Without a label match the first fused hit must reach `tau_low`; a missing cosine fails closed.
    """
    if labelled:
        exact_uri = _exact_uri(kind, preferred, labelled)
        listed = _matched_first(hits, preferred, labelled)[:offered]
        return Grade("ambiguous" if exact_uri is None else "exact", listed, exact_uri)
    first = hits[0] if hits else None
    if first is None or first.dense_cos is None or first.dense_cos < tau_low:
        return Grade("insufficient", (), None)
    return Grade("ambiguous", tuple(hits[:offered]), None)


def _exact_uri(kind: Kind, preferred: frozenset[str], labelled: frozenset[str]) -> str | None:
    if len(labelled) != 1:
        return None
    (uri,) = labelled
    return uri if kind == "skill" or uri in preferred else None


def _matched_first(
    hits: Sequence[Hit], preferred: frozenset[str], labelled: frozenset[str]
) -> tuple[Hit, ...]:
    """Matched concepts first (primary label, then fused order, then URI), then the other hits."""
    first_seen: dict[str, tuple[int, Hit]] = {}
    for position, item in enumerate(hits):
        first_seen.setdefault(item.uri, (position, item))

    def order(uri: str) -> tuple[bool, int, str]:
        position = first_seen[uri][0] if uri in first_seen else len(hits)
        return (uri not in preferred, position, uri)

    matched = [
        first_seen[uri][1] if uri in first_seen else Hit(uri, 0.0, None)
        for uri in sorted(labelled, key=order)
    ]
    return (*matched, *(item for item in hits if item.uri not in labelled))


def label_matches(
    catalogue: Catalogue, kind: Kind, texts: Sequence[str], within: Collection[str] | None
) -> tuple[frozenset[str], frozenset[str]]:
    """The concepts the input texts name, and those of them named by a primary label.

    An occupation text that is a primary label names only the primary matches; any other text
    names all its matches (DESIGN 6.1, STATUS Q95). A skill text names all its matches.
    """
    labelled: set[str] = set()
    preferred: set[str] = set()
    for text in texts:
        primary = catalogue.exact_matches(kind, text, within, preferred_only=True)
        preferred |= primary
        if kind == "occupation" and primary:
            labelled |= primary
        else:
            labelled |= catalogue.exact_matches(kind, text, within)
    return frozenset(labelled), frozenset(preferred)


def first_variants(kind: Kind, query: str, en_query: str | None) -> QueryVariants | None:
    """The deterministic first query (AC-2); `None` when the query has no words."""
    hu = normalise_label(query)
    if not hu:
        return None
    english = normalise_label(en_query) if kind == "skill" and en_query else ""
    return QueryVariants(raw=hu, hu=hu, en=english or hu)


class RewriteTerms(BaseModel):
    """The answer of `rewrite_query.v1`: it asks for 2 to 5 words per language; 1 is enough."""

    model_config = ConfigDict(extra="forbid")

    terms_hu: list[str] = Field(min_length=1, max_length=5)
    terms_en: list[str] = Field(min_length=1, max_length=5)


def _joined(terms: Sequence[str]) -> str:
    words = (normalise_label(term) for term in terms)
    return " ".join(word for word in words if word)


def _result(
    state: RagState, verdict: Verdict, hits: tuple[RagHit, ...], exact_label: str | None
) -> RagResult:
    """The result of the run so far; `search_esco` adds the trace events at the end."""
    attempts = tuple(
        RagAttempt(query, tried)
        for query, tried in zip(state["queries_tried"], state["hits_tried"], strict=True)
    )
    trace = RagTrace(state["query"], state["kind"], verdict, attempts, ())
    return RagResult(
        verdict, hits, state.get("degraded", False), exact_label, state["attempts"], trace
    )


@dataclass(frozen=True, slots=True)
class RagNodes:
    """The three nodes of the subgraph with their injected dependencies."""

    retriever: Retriever
    catalogue: Catalogue
    llm: LLMClient
    rag: RagConstants

    @traced("formulate_query")
    async def formulate_query(self, state: RagState) -> dict[str, Any]:
        """First attempt: normalised text, no model. Later: the model's words (DESIGN 6.1)."""
        if state["attempts"] == 0:
            variants = first_variants(state["kind"], state["query"], state["en_query"])
        else:
            variants = await self._rewritten(state)
        if variants is None:
            return self._give_up(state)
        return {"current_query": variants, "queries_tried": [variants]}

    @traced("hybrid_retrieve")
    async def hybrid_retrieve(self, state: RagState) -> dict[str, Any]:
        """Search, and check that the answer fits the catalogue and the filter (AC-18)."""
        output = await self.retriever.retrieve(
            state["current_query"],
            state["kind"],
            state["filter_uris"],
            self.rag.offered_candidates,
        )
        hits = self._checked(output.hits, state["kind"], state["filter_uris"])
        return {
            "attempts": state["attempts"] + 1,
            "candidates": hits,
            "degraded": output.degraded,
            "hits_tried": [tuple(self._rag_hit(item) for item in hits)],
        }

    @traced("grade")
    async def grade_candidates(self, state: RagState) -> dict[str, Any]:
        """The verdict and the result; label matches come from the original input only."""
        kind, filter_uris = state["kind"], state["filter_uris"]
        english = state["en_query"]
        texts = [state["query"], *([english] if english else []), *state["exact_terms"]]
        labelled, preferred = label_matches(self.catalogue, kind, texts, filter_uris)
        proposed = state.get("proposed_terms", ())
        if proposed:
            # A label the model proposed and the user did not write names a concept only when
            # the search found that concept too; else a model's guess (on the real model even an
            # example of its prompt) would head the list as an exact label (STATUS Q198; T-52).
            found_uris = frozenset(item.uri for item in state["candidates"])
            more, more_preferred = label_matches(self.catalogue, kind, proposed, filter_uris)
            labelled |= more & found_uris
            preferred |= more_preferred & found_uris
        graded = grade(
            kind=kind,
            hits=state["candidates"],
            preferred=preferred,
            labelled=labelled,
            tau_low=tau_low_for(kind, filter_uris is not None, self.rag),
            offered=self.rag.offered_candidates,
        )
        exact_label = None
        if graded.exact_uri is not None:
            exact_label = self.catalogue.display_name(graded.exact_uri)[0]
        hits = tuple(self._rag_hit(item) for item in graded.hits)
        return {
            "verdict": graded.verdict,
            "result": _result(state, graded.verdict, hits, exact_label),
        }

    async def _rewritten(self, state: RagState) -> QueryVariants | None:
        """The model's search words; `None` if the answer cannot be used (AC-17)."""
        failed = "\n".join(item.label for item in state["hits_tried"][-1])
        request = LlmRequest(
            prompt_name=f"{REWRITE_PROMPT}.v1",
            system=load_prompt(REWRITE_PROMPT, 1).text,
            user=f"{tagged('query', state['query'])}\n{tagged('failed_hits', failed)}",
            num_predict=REWRITE_NUM_PREDICT,
        )
        try:
            answer = (await self.llm.generate_structured(request, RewriteTerms)).value
        except (LlmInvalidOutput, LlmContextOverflow):
            return None
        hu, en = _joined(answer.terms_hu), _joined(answer.terms_en)
        if not hu or not en:
            return None
        return QueryVariants(raw=state["current_query"].raw, hu=hu, en=en)

    def _give_up(self, state: RagState) -> dict[str, Any]:
        return {
            "gave_up": True,
            "verdict": "insufficient",
            "result": _result(state, "insufficient", (), None),
        }

    def _checked(
        self, hits: Sequence[Hit], kind: Kind, filter_uris: Collection[str] | None
    ) -> list[Hit]:
        """The hits without repeated URIs; one that does not fit the catalogue is an error."""
        allowed = None if filter_uris is None else frozenset(filter_uris)
        kept: dict[str, Hit] = {}
        for item in hits:
            if not self.catalogue.exists(item.uri, kind):
                raise ToolUnavailable(
                    _TOOL, f"a találat nincs a katalógusban vagy más fajtájú: {item.uri}"
                )
            if allowed is not None and item.uri not in allowed:
                raise ToolUnavailable(_TOOL, f"a találat kívül esik a szűrőn: {item.uri}")
            kept.setdefault(item.uri, item)
        return list(kept.values())

    def _rag_hit(self, item: Hit) -> RagHit:
        label, language = self.catalogue.display_name(item.uri)
        return RagHit(item.uri, label, language, item.dense_cos)
