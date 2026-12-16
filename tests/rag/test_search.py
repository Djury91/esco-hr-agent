"""`search_esco`: the result shape, weak results, errors and an untrusted retriever (T-04).

AC-6, AC-9, AC-10, AC-11. The catalogue is the T-02 mini catalogue.
"""

import asyncio
import dataclasses
import inspect

import pytest
from support import esco as fixture
from support.rag import STRONG, WEAK, found, hit, make_rig, rewrite_json

from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.esco.models import Kind
from esco_hr_agent.llm.base import LlmUnavailable
from esco_hr_agent.rag.search import make_search_esco
from esco_hr_agent.rag.state import RagAttempt, RagHit, RagResult, RagTrace
from esco_hr_agent.retrieval.base import RetrievalOutput, ToolUnavailable
from esco_hr_agent.trace import TraceEvent

COOK, WAITER, DEVELOPER = fixture.COOK, fixture.WAITER, fixture.DEVELOPER
SHOP, CASHIER = fixture.SHOP_ASSISTANT, fixture.CASHIER
SKILLS = [f"http://data.europa.eu/esco/skill/fixture-{n:04d}" for n in range(1, 9)]


def uris(result: RagResult) -> list[str]:
    return [item.uri for item in result.hits]


# AC-9: the shape of the result


def test_the_result_types_have_the_fields_of_the_contract() -> None:
    def names(cls: type) -> list[str]:
        return [field.name for field in dataclasses.fields(cls)]

    assert names(RagHit) == ["uri", "label", "lang", "cos"]
    assert names(RagAttempt) == ["query", "hits"]
    assert names(RagTrace) == ["query", "kind", "verdict", "attempts", "events"]
    assert names(RagResult) == [
        "verdict",
        "hits",
        "degraded",
        "exact_label",
        "attempts",
        "trace",
    ]
    for cls in (RagHit, RagAttempt, RagTrace, RagResult):
        assert dataclasses.is_dataclass(cls)


def test_the_result_values_are_frozen() -> None:
    item = RagHit(uri="u", label="l", lang="hu", cos=None)
    field = "label"

    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(item, field, "other")


def test_search_esco_has_the_contract_signature(esco_catalogue: Catalogue) -> None:
    rig = make_rig(esco_catalogue)

    parameters = inspect.signature(rig.search).parameters

    assert list(parameters) == [
        "query",
        "kind",
        "filter_uris",
        "exact_terms",
        "en_query",
        "proposed_terms",  # T-52, STATUS Q198
    ]
    assert parameters["filter_uris"].default is None
    assert parameters["exact_terms"].kind is inspect.Parameter.KEYWORD_ONLY
    assert parameters["en_query"].kind is inspect.Parameter.KEYWORD_ONLY
    assert parameters["en_query"].default is None
    assert parameters["proposed_terms"].kind is inspect.Parameter.KEYWORD_ONLY
    assert parameters["proposed_terms"].default == ()


async def test_an_ambiguous_result_has_at_most_five_hits_with_label_cosine_and_language(
    esco_catalogue: Catalogue,
) -> None:
    cosines = [0.95, 0.94, 0.93, 0.92, 0.91, 0.90, 0.89, 0.88]
    output = RetrievalOutput(
        hits=tuple(hit(uri, cos) for uri, cos in zip(SKILLS, cosines, strict=True))
    )
    rig = make_rig(esco_catalogue, default=output)

    result = await rig.search("zzz ismeretlen", "skill")

    assert isinstance(result, RagResult)
    assert result.verdict == "ambiguous"
    assert uris(result) == SKILLS[:5]
    assert [item.cos for item in result.hits] == cosines[:5]
    for item in result.hits:
        assert item.label == esco_catalogue.display_name(item.uri)[0]
        assert item.lang == "hu"
    assert result.degraded is False
    assert result.exact_label is None
    assert result.attempts == 1
    assert result.trace.query == "zzz ismeretlen"
    assert result.trace.kind == "skill"
    assert result.trace.verdict == "ambiguous"


async def test_the_retriever_is_asked_for_at_least_the_offered_candidates(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(esco_catalogue, default=found(*SKILLS))

    await rig.search("zzz ismeretlen", "skill")

    assert rig.retriever.calls[0][3] >= 5


async def test_a_hit_without_cosine_keeps_none_and_an_english_fallback_is_marked(
    esco_catalogue: Catalogue,
) -> None:
    output = RetrievalOutput(hits=(hit(SKILLS[0], STRONG), hit(fixture.SKILL_FALLBACK, None)))
    rig = make_rig(esco_catalogue, default=output)

    result = await rig.search("zzz ismeretlen", "skill")

    assert [item.cos for item in result.hits] == [STRONG, None]
    assert result.hits[1].label == fixture.SKILL_FALLBACK_LABEL
    assert result.hits[1].lang == "en"
    assert result.hits[0].lang == "hu"


async def test_the_search_object_can_be_used_again_and_concurrently(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(
        esco_catalogue,
        {
            "alma": found(COOK, WAITER),
            "körte": found(DEVELOPER, SHOP),
            "szilva": found(CASHIER, COOK),
        },
    )

    results = await asyncio.gather(
        rig.search("alma", "occupation"),
        rig.search("körte", "occupation"),
        rig.search("szilva", "occupation"),
    )
    again = await rig.search("alma", "occupation")

    assert [uris(r) for r in results] == [[COOK, WAITER], [DEVELOPER, SHOP], [CASHIER, COOK]]
    assert uris(again) == [COOK, WAITER]
    assert [r.trace.query for r in results] == ["alma", "körte", "szilva"]


# AC-6: insufficient


async def test_an_insufficient_result_has_no_hits_but_the_trace_keeps_the_tried_ones(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(esco_catalogue, default=found(*SKILLS[:3], cos=WEAK))

    result = await rig.search("zzz ismeretlen", "skill")

    assert result.verdict == "insufficient"
    assert result.hits == ()
    assert result.exact_label is None
    assert result.attempts == 1
    assert result.trace.verdict == "insufficient"
    assert len(result.trace.attempts) == 1
    tried = result.trace.attempts[0]
    assert tried.query.hu == "zzz ismeretlen"
    assert [item.uri for item in tried.hits] == SKILLS[:3]
    labels = [esco_catalogue.display_name(uri)[0] for uri in SKILLS[:3]]
    assert [item.label for item in tried.hits] == labels
    assert [item.cos for item in tried.hits] == [WEAK, WEAK, WEAK]


async def test_the_trace_keeps_the_tried_hits_of_every_attempt(esco_catalogue: Catalogue) -> None:
    rig = make_rig(
        esco_catalogue,
        {"pékmester": found(COOK, WAITER, cos=WEAK), "pék kenyér": found(SHOP, cos=WEAK)},
        llm={"rewrite_query.v1": [rewrite_json(["pék", "kenyér"], ["baker", "bread"])]},
    )

    result = await rig.search("pékmester", "occupation")

    assert result.verdict == "insufficient"
    assert result.hits == ()
    assert result.attempts == 2
    first, second = result.trace.attempts
    assert [item.uri for item in first.hits] == [COOK, WAITER]
    assert [item.uri for item in second.hits] == [SHOP]
    assert first.query != second.query


async def test_a_search_that_finds_nothing_at_all_is_insufficient(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(esco_catalogue, default=found())

    result = await rig.search("zzz ismeretlen", "skill")

    assert result.verdict == "insufficient"
    assert result.hits == ()
    assert result.trace.attempts[0].hits == ()


# AC-10: hits that carry no cosine


async def test_a_label_matched_concept_that_the_retriever_did_not_list_has_no_cosine(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(esco_catalogue, default=found(COOK, DEVELOPER, cos=0.9))

    unlisted = await rig.search("pincér", "occupation")  # exact; the retriever did not list it
    listed = await rig.search("szakács", "occupation")  # exact and listed

    assert uris(unlisted) == [WAITER, COOK, DEVELOPER]
    assert [item.cos for item in unlisted.hits] == [None, 0.9, 0.9]
    assert uris(listed) == [COOK, DEVELOPER]
    assert [item.cos for item in listed.hits] == [0.9, 0.9]


async def test_every_other_hit_keeps_the_retrievers_cosine(esco_catalogue: Catalogue) -> None:
    output = RetrievalOutput(hits=(hit(COOK, 0.91), hit(DEVELOPER, 0.89), hit(SHOP, 0.87)))
    rig = make_rig(esco_catalogue, default=output)

    result = await rig.search("felszolgáló", "occupation")  # alternative label of the waiter

    assert uris(result) == [WAITER, COOK, DEVELOPER, SHOP]
    assert [item.cos for item in result.hits] == [None, 0.91, 0.89, 0.87]


# AC-11: errors come through


@pytest.mark.parametrize("kind", ["occupation", "skill"])
async def test_a_retriever_that_is_unavailable_raises_instead_of_returning_nothing(
    esco_catalogue: Catalogue, kind: Kind
) -> None:
    error = ToolUnavailable("qdrant", "connection refused")
    rig = make_rig(esco_catalogue, default=error)

    with pytest.raises(ToolUnavailable) as caught:
        await rig.search("zzz ismeretlen", kind)

    assert caught.value is error
    assert caught.value.tool == "qdrant"
    assert caught.value.reason == "connection refused"
    assert rig.backend.calls == []


async def test_any_other_retriever_failure_comes_through_unchanged(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(esco_catalogue, default=RuntimeError("index corrupt"))

    with pytest.raises(RuntimeError, match="index corrupt"):
        await rig.search("zzz ismeretlen", "skill")


async def test_an_exact_label_does_not_hide_a_retriever_failure(esco_catalogue: Catalogue) -> None:
    rig = make_rig(esco_catalogue, default=ToolUnavailable("qdrant", "down"))

    with pytest.raises(ToolUnavailable):
        await rig.search("szakács", "occupation")  # the catalogue alone could answer "exact"


async def test_a_failure_of_the_second_attempt_is_not_turned_into_insufficient(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(
        esco_catalogue,
        {"pékmester": found(COOK, cos=WEAK), "pék kenyér": ToolUnavailable("qdrant", "died")},
        llm={"rewrite_query.v1": [rewrite_json(["pék", "kenyér"], ["baker", "bread"])]},
    )

    with pytest.raises(ToolUnavailable):
        await rig.search("pékmester", "occupation")


async def test_an_unavailable_model_during_the_rewrite_comes_through(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(
        esco_catalogue,
        default=found(COOK, cos=WEAK),
        llm={"rewrite_query.v1": [LlmUnavailable("down")]},
    )

    with pytest.raises(LlmUnavailable):
        await rig.search("pékmester", "occupation")

    assert len(rig.retriever.calls) == 1


async def test_after_a_failure_the_same_search_works_again(esco_catalogue: Catalogue) -> None:
    rig = make_rig(
        esco_catalogue,
        {"rossz": ToolUnavailable("qdrant", "down"), "jó": found(COOK, WAITER)},
    )

    with pytest.raises(ToolUnavailable):
        await rig.search("rossz", "occupation")
    result = await rig.search("jó", "occupation")

    assert uris(result) == [COOK, WAITER]


# AC-18: an untrusted retriever


@pytest.mark.parametrize("position", [0, 2])
@pytest.mark.parametrize("cos", [STRONG, WEAK])
@pytest.mark.parametrize("bad", [fixture.UNKNOWN_URI, SKILLS[0]], ids=["unknown", "other-kind"])
async def test_a_hit_that_does_not_fit_the_catalogue_means_the_search_is_unavailable(
    esco_catalogue: Catalogue, bad: str, cos: float, position: int
) -> None:
    listed = [COOK, WAITER]
    listed.insert(position, bad)
    rig = make_rig(esco_catalogue, default=found(*listed, cos=cos))

    with pytest.raises(ToolUnavailable) as caught:
        await rig.search("szakács", "occupation")

    assert caught.value.tool == "search_esco"
    assert caught.value.reason
    assert rig.backend.calls == []


async def test_a_hit_outside_the_filter_means_the_search_is_unavailable(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(esco_catalogue, default=found(*SKILLS[:3]))

    with pytest.raises(ToolUnavailable) as caught:
        await rig.search("zzz ismeretlen", "skill", filter_uris=SKILLS[:2])

    assert caught.value.tool == "search_esco"
    with pytest.raises(ToolUnavailable):
        await rig.search("zzz ismeretlen", "skill", filter_uris=[])


async def test_a_uri_listed_twice_keeps_its_first_place_only(esco_catalogue: Catalogue) -> None:
    output = RetrievalOutput(hits=(hit(COOK, 0.95), hit(WAITER, 0.94), hit(COOK, 0.5)))
    rig = make_rig(esco_catalogue, default=output)

    result = await rig.search("zzz ismeretlen", "occupation")

    assert [(item.uri, item.cos) for item in result.hits] == [(COOK, 0.95), (WAITER, 0.94)]
    assert [item.uri for item in result.trace.attempts[0].hits] == [COOK, WAITER]


async def test_the_degraded_flag_of_the_retriever_reaches_the_result(
    esco_catalogue: Catalogue,
) -> None:
    rig = make_rig(esco_catalogue, default=RetrievalOutput(hits=(hit(COOK),), degraded=True))

    assert (await rig.search("szakács", "occupation")).degraded is True


async def test_a_trace_event_type_is_the_one_of_trace_py(esco_catalogue: Catalogue) -> None:
    rig = make_rig(esco_catalogue, default=found(COOK))

    result = await rig.search("zzz ismeretlen", "occupation")

    assert result.trace.events
    assert all(isinstance(event, TraceEvent) for event in result.trace.events)


def test_make_search_esco_takes_keyword_arguments_only() -> None:
    parameters = inspect.signature(make_search_esco).parameters

    assert set(parameters) == {"retriever", "catalogue", "llm", "rag"}
    assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in parameters.values())


# A single text where a list is expected would be read letter by letter, without any error


async def test_one_text_instead_of_a_list_of_texts_is_refused(esco_catalogue: Catalogue) -> None:
    rig = make_rig(esco_catalogue, default=found(COOK))

    with pytest.raises(TypeError, match="exact_terms"):
        await rig.search("zzz ismeretlen", "occupation", exact_terms="szakács")
    with pytest.raises(TypeError, match="filter_uris"):
        await rig.search("zzz ismeretlen", "occupation", COOK)

    assert rig.retriever.calls == []
