"""Fakes of the retrieval layer (T-04): a scripted retriever that fails loudly."""

import asyncio
from collections.abc import Collection, Mapping
from dataclasses import replace

from esco_hr_agent.esco.models import Kind
from esco_hr_agent.retrieval.base import QueryVariants, RetrievalOutput


class UnscriptedQuery(Exception):  # noqa: N818 - the name is fixed by the card T-04
    """The fake retriever got a query that has no script and there is no default."""


class FakeRetriever:
    """A `Retriever` that answers from a script, keyed by `variants.hu`.

    A script is a `RetrievalOutput` (cut to `limit` hits, like a real retriever) or an exception
    (raised). A query without a script uses `default`; without a default it raises
    `UnscriptedQuery`: the fake never invents an answer. Every call is recorded before it
    answers, failed ones too, as `(variants, kind, filter_uris as a frozenset or None, limit)`.
    It does not apply the filter: the test decides what the "retriever" returns. It gives the
    event loop back once per call, so parallel searches really interleave.
    """

    def __init__(
        self,
        scripted: Mapping[str, RetrievalOutput | Exception],
        *,
        default: RetrievalOutput | Exception | None = None,
    ) -> None:
        self._scripted = dict(scripted)
        self._default = default
        self.calls: list[tuple[QueryVariants, Kind, frozenset[str] | None, int]] = []

    async def retrieve(
        self,
        variants: QueryVariants,
        kind: Kind,
        filter_uris: Collection[str] | None,
        limit: int,
    ) -> RetrievalOutput:
        """Record the call, then raise or return the scripted output."""
        allowed = None if filter_uris is None else frozenset(filter_uris)
        self.calls.append((variants, kind, allowed, limit))
        await asyncio.sleep(0)
        script = self._scripted.get(variants.hu, self._default)
        if script is None:
            raise UnscriptedQuery(f"no script for the query {variants.hu!r} and no default")
        if isinstance(script, Exception):
            raise script
        return replace(script, hits=script.hits[:limit])
