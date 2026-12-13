"""The test fake `FakeRetriever` itself (T-04 test support): it must be strict, or it hides bugs."""

import pytest
from support.fakes import FakeRetriever, UnscriptedQuery
from support.rag import found

from esco_hr_agent.retrieval.base import QueryVariants, RetrievalOutput, ToolUnavailable


def variants(text: str) -> QueryVariants:
    return QueryVariants(raw=text, hu=text, en=text)


async def test_it_returns_at_most_limit_hits_in_order() -> None:
    retriever = FakeRetriever({"a": found("u1", "u2", "u3", "u4")})

    output = await retriever.retrieve(variants("a"), "skill", None, 2)

    assert [hit.uri for hit in output.hits] == ["u1", "u2"]


async def test_it_records_every_call_with_a_frozen_filter() -> None:
    retriever = FakeRetriever({}, default=RetrievalOutput(hits=()))

    await retriever.retrieve(variants("a"), "skill", ["u2", "u1"], 7)
    await retriever.retrieve(variants("b"), "occupation", None, 3)
    await retriever.retrieve(variants("c"), "skill", [], 3)

    assert retriever.calls == [
        (variants("a"), "skill", frozenset({"u1", "u2"}), 7),
        (variants("b"), "occupation", None, 3),
        (variants("c"), "skill", frozenset(), 3),
    ]


async def test_a_scripted_exception_is_raised_and_the_call_is_still_recorded() -> None:
    error = ToolUnavailable("qdrant", "down")
    retriever = FakeRetriever({"a": error})

    with pytest.raises(ToolUnavailable) as caught:
        await retriever.retrieve(variants("a"), "skill", None, 5)

    assert caught.value is error
    assert len(retriever.calls) == 1


async def test_a_query_without_script_and_without_default_fails_loudly() -> None:
    retriever = FakeRetriever({"a": found("u1")})

    with pytest.raises(UnscriptedQuery, match="'b'"):
        await retriever.retrieve(variants("b"), "skill", None, 5)

    assert len(retriever.calls) == 1


async def test_the_default_answers_unscripted_queries_and_a_script_wins_over_it() -> None:
    retriever = FakeRetriever({"a": found("u1")}, default=found("d1"))

    scripted = await retriever.retrieve(variants("a"), "skill", None, 5)
    other = await retriever.retrieve(variants("zzz"), "skill", None, 5)

    assert [hit.uri for hit in scripted.hits] == ["u1"]
    assert [hit.uri for hit in other.hits] == ["d1"]


async def test_a_default_exception_is_raised_too() -> None:
    retriever = FakeRetriever({}, default=RuntimeError("boom"))

    with pytest.raises(RuntimeError, match="boom"):
        await retriever.retrieve(variants("anything"), "skill", None, 5)
