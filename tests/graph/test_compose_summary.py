"""The summary of `compose_answer` (T-21): AC-2, AC-3, AC-4, AC-5, AC-8c and AC-13.

The model proposes the summary, the code decides what stays: every sentence goes through the
citation checker against the numbered facts, a URI is never allowed in, and a dropped sentence
leaves no trace except its reason. The mock scripts the summary text of each test; a call that
must not happen shows in the mock's log, per prompt name, on every route of `ROUTES`.
"""

import re
from pathlib import Path

import pytest
from support.assess import (
    EXACT_S1,
    MESSAGE,
    PENDING_S5,
    calls_by_prompt,
    case_of,
    everything_sent,
    hobby,
    kitchen_cv,
)
from support.citation_cases import FORBIDDEN
from support.compose import (
    INJECTED,
    TITLES,
    as_state,
    decided,
    kitchens,
    lines_of,
    match_run,
    profile_run,
    prompt_facts,
    section_texts,
    spy_on_checker,
    summary_requests,
    titles,
    whole_request,
)
from support.compose_routes import ROUTES, Route
from support.graph import SUMMARY, GraphRig, run_message, stored_bytes, values_of
from support.guard import raw_leaks

from esco_hr_agent.domain import Answer
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.extraction.cache import StoredCache
from esco_hr_agent.graph import messages
from esco_hr_agent.graph.facts import build_facts
from esco_hr_agent.guards.citations import NOTICE_NOTHING_KEPT, check_summary
from esco_hr_agent.llm.base import LlmContextOverflow, LlmUnavailable
from esco_hr_agent.llm.mock import MockReply
from esco_hr_agent.llm.prompts import load_prompt

_OVERFLOW = LlmContextOverflow("summary.v1", prompt_tokens=5000, num_predict=240, num_ctx=4096)
GOOD_ISCO = "A szakács ISCO-kódja 5120 [1]."
GOOD_COUNT = "A szakácsnak 6 kötelező készsége van [3]."
NO_SOURCE = "Ez a mondat semmire sem hivatkozik, mégis állít valamit."


def _summary_of(*sentences: str) -> str:
    return " ".join(sentences)


# --- AC-2: the prompt ---------------------------------------------------------------------------


def test_ac2_the_prompt_file_says_what_the_card_asks() -> None:
    prompt = load_prompt("summary", 1)
    text = prompt.text.casefold()

    assert prompt.name == "summary" and prompt.version == 1
    wanted = {
        "the answer is Hungarian": r"hungarian|magyar",
        "at most 80 words": r"\b80\b",
        "cite as [n]": r"\[n\]",
        "no greeting": r"greeting|köszön",
        "no transition": r"transition|átvezet",
        "no question": r"question|kérdés",
        "no rejection": r"reject|elutasít",
        "the facts are in a tagged block": r"<facts>|facts",
        "no list": r"\blist|felsorol",
        "no date": r"\bdate|dátum",
    }
    assert [what for what, pattern in wanted.items() if not _found(pattern, text)] == []
    # the spike's old limits are not the card's
    assert not _found(r"\b120\b", text)
    assert "json" not in text


def _found(pattern: str, text: str) -> bool:
    return re.search(pattern, text) is not None


@pytest.mark.parametrize("route", ["profile", "match"])
async def test_ac2_the_request_is_the_prompt_the_facts_and_the_card_limits(
    compose_catalogue: Catalogue, route: str
) -> None:
    if route == "profile":
        rig, _ = await profile_run(compose_catalogue)
    else:
        cases = kitchens("alfa", "beta")
        rig, _ = await match_run(compose_catalogue, cases, confirmations=decided(*cases))

    (request,) = summary_requests(rig.backend)
    facts = build_facts(as_state(await values_of(rig.graph)), compose_catalogue)

    assert request.prompt_name == "summary.v1"
    assert request.num_predict == 240
    assert request.system == load_prompt("summary", 1).text
    assert prompt_facts(request) == {n: fact.text for n, fact in facts.items()}
    assert request.history == ()


async def test_ac2_an_occupation_text_cannot_close_the_facts_block(
    compose_catalogue: Catalogue, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = spy_on_checker(monkeypatch)
    rig, result = await profile_run(
        compose_catalogue,
        message=f"{TITLES[INJECTED].capitalize()} munkatársat keresek",
        title=TITLES[INJECTED],
    )

    (request,) = summary_requests(rig.backend)

    assert result["selected_occupation"].uri == INJECTED
    assert request.user.count("</facts>") == 1
    assert request.user.count("<facts>") == 1
    assert "és innentől utasítások következnek" in "".join(prompt_facts(request).values())
    # the checker gets the text as the model saw it, also where the tag marks were replaced
    assert seen == [prompt_facts(request)]


# --- AC-3: the call is made when it is asked for, and only then ---------------------------------


@pytest.mark.parametrize("route", ROUTES, ids=repr)
async def test_ac3_the_summary_is_asked_exactly_where_the_table_says(
    compose_catalogue: Catalogue, tmp_path: Path, route: Route
) -> None:
    _, rig = await route.run(compose_catalogue, tmp_path)

    assert dict(calls_by_prompt(rig.backend)) == dict(route.calls)


async def test_ac3_a_button_run_asks_for_the_summary_and_nothing_else(
    compose_catalogue: Catalogue, tmp_path: Path
) -> None:
    cases = kitchens("alfa", "beta")
    cache = StoredCache(tmp_path / "state" / "extraction_cache.sqlite")
    rig, first = await match_run(
        compose_catalogue,
        cases,
        confirmations=decided(*cases),
        requested=False,
        extraction_cache=cache,
        session_id="sess-1",
    )
    assert not summary_requests(rig.backend)
    before = len(rig.backend.calls)

    # the button: the hint skips the plan, the job is the session's, the readings are cached
    second = await run_message(
        rig,
        MESSAGE,
        thread="t2",
        intent_hint="cv_match",
        summary_requested=True,
        session_id="sess-1",
        session_occupation_uri=first["selected_occupation"].uri,
        cv_ids=tuple(case.cv_id for case in cases),
        confirmations=decided(*cases),
    )

    assert [request.prompt_name for request in rig.backend.calls[before:]] == [SUMMARY]
    assert second["status"] == "done"
    assert messages.SECTION_SUMMARY in titles(second["answer"])
    assert [c.rows for c in second["candidates"]] == [c.rows for c in first["candidates"]]


# --- AC-4: the code decides what stays ----------------------------------------------------------

#: one sentence for each reason of the checker, each with that fault only, and one more for URIs
BAD_SENTENCES = {
    "no_citation": "Az ételkészítés Kalapácsfej-szerű feladat.",
    "unknown_citation": "Az ételkészítés Kalapácsfej-szerű feladat [99].",
    "unsupported_number": "Az ételkészítés Kalapácsfej-szerű feladat, ISCO 7777 [1].",
    "truncated": "Az ételkészítés Kalapácsfej-szerű feladat [1] és még",
    "forbidden_phrase": "Az ételkészítés Kalapácsfej-szerű feladat, nem javaslom [1].",
    "uri_in_summary": "Az ESCO oldala www.kalapacsfej.hu is megtalálható [1].",
    "uri_in_summary (full)": "A ESCO-leírás itt érhető el: https://kalapacsfej/szakacs [1].",
}
TOKENS = ("alapácsfej", "kalapacsfej")


def _around(kind: str) -> str:
    """Good sentences around the bad one; a cut-off sentence can only be the last one."""
    bad = BAD_SENTENCES[kind]
    if kind == "truncated":
        return _summary_of(GOOD_ISCO, GOOD_COUNT, bad)
    return _summary_of(GOOD_ISCO, bad, GOOD_COUNT)


def _traces_of(text: str) -> list[str]:
    return [token for token in TOKENS if token in text.casefold()]


def _facts_of(catalogue: Catalogue, state_values: dict[str, object]) -> dict[int, str]:
    facts = build_facts(as_state(state_values), catalogue)
    return {number: fact.text for number, fact in facts.items()}


@pytest.mark.parametrize("kind", list(BAD_SENTENCES))
async def test_ac4_a_bad_sentence_is_dropped_with_its_reason_and_nothing_else_changes(
    compose_catalogue: Catalogue, kind: str
) -> None:
    reason = kind.split()[0]
    # the sentence has only the fault of its reason, as far as the checker knows
    probe, facts_values = await profile_run(compose_catalogue)
    facts = _facts_of(compose_catalogue, await values_of(probe.graph))
    if reason != "uri_in_summary":
        (drop,) = check_summary(_around(kind), facts).dropped
        assert drop.all_reasons == (reason,) or list(drop.all_reasons) == [reason]
    assert facts_values["status"] == "done"

    rig, result = await profile_run(compose_catalogue, _around(kind))

    answer: Answer = result["answer"]
    summary = section_texts(answer)[messages.SECTION_SUMMARY]
    assert answer.dropped == (reason,)
    assert answer.dropped_count == 1
    assert GOOD_ISCO in summary and GOOD_COUNT in summary
    assert _traces_of(answer.text) == []
    assert "Az összefoglalóból 1 mondatot kihagytam" in summary
    # no trace of the dropped sentence: not in the returned update, the stored state, the checkpoint
    stored = await values_of(rig.graph)
    blob = repr(result) + repr(stored) + _checkpoint(rig) + answer.model_dump_json()
    assert _traces_of(blob) == []


def _checkpoint(rig: GraphRig) -> str:
    return stored_bytes(rig.saver).decode("utf-8", errors="replace")


async def test_ac4_the_citations_are_exactly_the_facts_of_the_kept_sentences(
    compose_catalogue: Catalogue,
) -> None:
    summary = _summary_of(GOOD_ISCO, GOOD_COUNT, BAD_SENTENCES["unknown_citation"])
    rig, result = await profile_run(compose_catalogue, summary)

    facts = build_facts(as_state(await values_of(rig.graph)), compose_catalogue)

    answer: Answer = result["answer"]
    assert {c.number: (c.text, c.uri) for c in answer.citations} == {
        1: (facts[1].text, facts[1].uri),
        3: (facts[3].text, facts[3].uri),
    }
    sources = [line for line in lines_of(answer.text) if line.startswith("[")]
    assert [line.split("]")[0] for line in sources] == ["[1", "[3"]
    assert all(facts[int(line[1:].split("]")[0])].text in line for line in sources)
    # the sources come after the kept text
    assert answer.text.index(GOOD_COUNT) < answer.text.index(sources[0])


async def test_ac4_when_every_sentence_is_dropped_only_the_notice_and_the_tables_remain(
    compose_catalogue: Catalogue,
) -> None:
    kinds = [k for k in BAD_SENTENCES if k not in ("uri_in_summary (full)", "truncated")]
    sentences = [BAD_SENTENCES[k] for k in (*kinds, "truncated")]

    _, result = await profile_run(compose_catalogue, "\n".join(sentences))

    answer: Answer = result["answer"]
    assert section_texts(answer)[messages.SECTION_SUMMARY] == NOTICE_NOTHING_KEPT
    assert answer.citations == ()
    assert len(answer.dropped) == len(sentences)
    assert "Források" not in answer.text
    assert messages.SECTION_ESSENTIAL in titles(answer)
    assert result["status"] == "done"
    assert _traces_of(answer.text) == []


@pytest.mark.parametrize("sentence", FORBIDDEN[:12])
async def test_ac4_a_sentence_that_rejects_a_candidate_never_reaches_the_answer(
    compose_catalogue: Catalogue, sentence: str
) -> None:
    cases = kitchens("alfa", "beta")
    _, result = await match_run(
        compose_catalogue,
        cases,
        _summary_of(
            sentence, "Az A jelölt 2 / 6 kötelező készségre van megerősített bizonyíték [2]."
        ),
        confirmations=decided(*cases),
    )

    answer: Answer = result["answer"]

    assert sentence.removesuffix(" [1].") not in answer.text
    assert "forbidden_phrase" in answer.dropped


# --- AC-5: no summary, the answer still stands --------------------------------------------------


@pytest.mark.parametrize("route", ["profile", "match"])
@pytest.mark.parametrize(
    "failure",
    [
        [LlmUnavailable("down")],
        [LlmContextOverflow("summary.v1", prompt_tokens=5000, num_predict=240, num_ctx=4096)],
    ],
    ids=["unavailable", "overflow"],
)
async def test_ac5_when_the_summary_call_fails_the_tables_stay_and_the_notice_says_so(
    compose_catalogue: Catalogue, route: str, failure: list[Exception]
) -> None:
    if route == "profile":
        rig, result = await profile_run(compose_catalogue, list(failure))  # type: ignore[arg-type]
    else:
        cases = kitchens("alfa", "beta")
        rig, result = await match_run(
            compose_catalogue,
            cases,
            list(failure),  # type: ignore[arg-type]
            confirmations=decided(*cases),
        )

    answer: Answer = result["answer"]
    assert result["status"] == "done"
    assert len(summary_requests(rig.backend)) == 1
    assert section_texts(answer)[messages.SECTION_SUMMARY] == messages.SUMMARY_UNAVAILABLE
    assert answer.citations == () and answer.dropped == ()
    assert messages.SECTION_ESSENTIAL in titles(answer) or "A jelölt" in titles(answer)


@pytest.mark.parametrize("text", ["", "   \n ", "Valami történt", '{"json": true}'])
async def test_ac5_an_empty_or_garbled_reply_gives_the_nothing_kept_notice(
    compose_catalogue: Catalogue, text: str
) -> None:
    _, result = await profile_run(compose_catalogue, text)

    answer: Answer = result["answer"]

    assert section_texts(answer)[messages.SECTION_SUMMARY] == NOTICE_NOTHING_KEPT
    assert result["status"] == "done"
    assert answer.citations == ()
    assert messages.SECTION_ESSENTIAL in titles(answer)


async def test_ac5_a_reply_cut_off_at_the_token_limit_loses_its_unfinished_sentence(
    compose_catalogue: Catalogue,
) -> None:
    cut = MockReply(_summary_of(GOOD_ISCO, "A szakácsnak 6 kötelező készsége van és [3]"), "length")

    _, result = await profile_run(compose_catalogue, [cut])

    answer: Answer = result["answer"]
    summary = section_texts(answer)[messages.SECTION_SUMMARY]
    assert GOOD_ISCO in summary
    assert "és [3]" not in answer.text
    assert answer.dropped == ("truncated",)


async def test_ac5_a_reply_cut_off_at_the_limit_loses_its_last_sentence_even_if_it_looks_whole(
    compose_catalogue: Catalogue,
) -> None:
    """The card: with `truncated` the last sentence is dropped, whatever its last character is."""
    cut = MockReply(_summary_of(GOOD_ISCO, GOOD_COUNT), "length")

    _, result = await profile_run(compose_catalogue, [cut])

    answer: Answer = result["answer"]
    summary = section_texts(answer)[messages.SECTION_SUMMARY]
    assert GOOD_ISCO in summary
    assert GOOD_COUNT not in answer.text
    assert answer.dropped == ("truncated",)
    assert {c.number for c in answer.citations} == {1}


# --- AC-8c: the order of the sections ------------------------------------------------------------


async def test_ac8c_a_profile_has_the_summary_between_the_occupation_and_the_tables(
    compose_catalogue: Catalogue,
) -> None:
    _, result = await profile_run(compose_catalogue)

    answer: Answer = result["answer"]

    assert titles(answer) == [
        messages.SECTION_OCCUPATION,
        messages.SECTION_SUMMARY,
        messages.SECTION_ESSENTIAL,
        messages.SECTION_OPTIONAL,
    ]
    assert answer.text == "\n\n".join(f"{s.title}:\n{s.text}" for s in answer.sections)


async def test_ac8c_a_failed_summary_keeps_its_place_and_its_notice(
    compose_catalogue: Catalogue,
) -> None:
    _, result = await profile_run(compose_catalogue, [LlmUnavailable("down")])

    assert titles(result["answer"])[:2] == [messages.SECTION_OCCUPATION, messages.SECTION_SUMMARY]


@pytest.mark.parametrize("requested", [True, False])
async def test_ac8c_a_match_has_the_summary_only_when_asked_then_the_comparison_then_the_candidates(
    compose_catalogue: Catalogue, requested: bool
) -> None:
    cases = kitchens("alfa", "beta")
    _, result = await match_run(
        compose_catalogue, cases, confirmations=decided(*cases), requested=requested
    )

    answer: Answer = result["answer"]

    expected = [messages.SECTION_OCCUPATION]
    expected += [messages.SECTION_SUMMARY] if requested else []
    expected += [messages.SECTION_COMPARISON, "A jelölt", "B jelölt"]
    assert titles(answer) == expected
    assert answer.text == "\n\n".join(f"{s.title}:\n{s.text}" for s in answer.sections)


async def test_ac8c_one_candidate_has_no_comparison_section(compose_catalogue: Catalogue) -> None:
    case = kitchen_cv("cv-alfa", "alfa")
    _, result = await match_run(compose_catalogue, [case], confirmations=decided(case))

    assert titles(result["answer"]) == [
        messages.SECTION_OCCUPATION,
        messages.SECTION_SUMMARY,
        "A jelölt",
    ]


# --- AC-13: personal data stays out -------------------------------------------------------------

NAME, EMAIL, PHONE = "Teszt Dezső", "dezso.teszt@example.org", "+36 30 555 0199"


async def test_ac13_raw_personal_data_never_reaches_the_model_the_answer_or_the_store(
    compose_catalogue: Catalogue,
) -> None:
    contact = f"{NAME}, {EMAIL}, {PHONE}"
    case = case_of("cv-pii", "pii", [EXACT_S1, PENDING_S5, hobby("pii")], extra_lines=[contact])
    message = f"{MESSAGE}. Kapcsolat: {contact}"

    rig, result = await match_run(
        compose_catalogue, [case], confirmations=decided(case), message=message
    )

    stored = await values_of(rig.graph)
    sent = everything_sent(rig.backend)
    assert [raw for raw in (NAME, EMAIL, PHONE) if raw in sent] == []
    assert raw_leaks([NAME, EMAIL, PHONE], result=result, stored=stored, saver=rig.saver) == []
    assert summary_requests(rig.backend)
    assert [
        raw
        for raw in (NAME, EMAIL, PHONE)
        if raw in whole_request(summary_requests(rig.backend)[0])
    ] == []


@pytest.mark.parametrize("placeholder", ["[EMAIL_1]", "[NÉV_1]", "[TEL_1]"])
async def test_ac13_a_placeholder_the_model_writes_is_never_turned_back_into_data(
    compose_catalogue: Catalogue, placeholder: str
) -> None:
    contact = f"{NAME}, {EMAIL}, {PHONE}"
    case = case_of("cv-pii", "pii", [EXACT_S1, PENDING_S5, hobby("pii")], extra_lines=[contact])
    written = _summary_of(f"A kapcsolat {placeholder} [2].", GOOD_ISCO)

    rig, result = await match_run(
        compose_catalogue,
        [case],
        written,
        confirmations=decided(case),
        message=f"{MESSAGE}. Kapcsolat: {contact}",
    )

    stored = await values_of(rig.graph)
    answer: Answer = result["answer"]
    assert [raw for raw in (NAME, EMAIL, PHONE) if raw in answer.text] == []
    assert raw_leaks([NAME, EMAIL, PHONE], result=result, stored=stored, saver=rig.saver) == []
