"""T-17: the extraction cache. One extraction per sent text, prompt and model; errors never stay.

The scope says who may see an entry and where it lives: `demo` entries (synthetic CVs) are on disk,
those of a session only in memory, so that deleting the session deletes them (DESIGN 14.1).
"""

import asyncio
import logging
import sqlite3
import threading
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from support.extraction import PROMPT, answer, cv_from_lines, cv_small, items, skill
from support.llm import ScriptedLlm, scripted_client

from esco_hr_agent.config import Settings
from esco_hr_agent.domain import MaskedCv
from esco_hr_agent.extraction import cache as cache_module
from esco_hr_agent.extraction.cache import (
    DEMO,
    ExtractionCache,
    StoredCache,
    cache_key,
    create_cache,
    session_scope,
)
from esco_hr_agent.extraction.extract import extract, extract_cached
from esco_hr_agent.extraction.schemas import ExtractionResult
from esco_hr_agent.llm.base import LlmRequest, LlmUnavailable, RawChat, recording_calls
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.llm.mock import MockBackend
from esco_hr_agent.llm.prompts import load_prompt

PROMPT_FILE = load_prompt("extract_skills", 3)
A = session_scope("a")
B = session_scope("b")
GOOD = answer(skill(3, "targonckezelés", "forklift operation"))
FILE = "extraction_cache.sqlite"
SMALL_KEY = cache_key(cv_small(), PROMPT_FILE, "mock")  # the mock backend has the digest `mock`


@pytest.fixture
def cache(tmp_path: Path) -> ExtractionCache:
    return create_cache(Settings(state_dir=tmp_path))


def llm(*answers: str | LlmUnavailable) -> ScriptedLlm:
    return scripted_client({PROMPT: list(answers)})


def bytes_below(directory: Path) -> bytes:
    """The content of every file of the directory, the journals of SQLite too."""
    return b"".join(path.read_bytes() for path in directory.rglob("*") if path.is_file())


async def a_result(cv: MaskedCv | None = None) -> ExtractionResult:
    return await extract(cv or cv_small(), llm(GOOD).client)


# --- AC-1: the key ------------------------------------------------------------------------------


def test_ac1_the_same_input_gives_the_same_key() -> None:
    first, second = (cache_key(cv_small(), PROMPT_FILE, "digest") for _ in range(2))
    assert first == second


def test_ac1_the_cv_id_is_not_in_the_key() -> None:
    """Two CVs with the same text are one extraction (the twin pair of T-15)."""
    lines = ["Szakács", "Menütervezés"]
    keys = {cache_key(cv_from_lines(lines, name), PROMPT_FILE, "d") for name in ("cv-1", "cv-2")}
    assert len(keys) == 1


def test_ac1_every_part_changes_the_key() -> None:
    cv = cv_small()
    keys = {
        cache_key(cv, PROMPT_FILE, "digest"),
        cache_key(cv_from_lines(["Más CV"]), PROMPT_FILE, "digest"),
        cache_key(cv, replace(PROMPT_FILE, version=4), "digest"),
        cache_key(cv, replace(PROMPT_FILE, sha256="0" * 64), "digest"),
        cache_key(cv, PROMPT_FILE, "another digest"),
    }
    assert len(keys) == 5


def test_ac1_a_new_version_of_the_rules_changes_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """The demo entries outlive an update of the code, so the drop rules are in the key too."""
    before = cache_key(cv_small(), PROMPT_FILE, "digest")
    monkeypatch.setattr(cache_module, "RULES_VERSION", cache_module.RULES_VERSION + 1)
    assert cache_key(cv_small(), PROMPT_FILE, "digest") != before


async def test_ac1_extract_cached_uses_the_prompt_and_the_model_it_calls(
    cache: ExtractionCache,
) -> None:
    await extract_cached(cv_small(), llm(GOOD).client, cache, scope=A)
    assert cache.get(SMALL_KEY, scope=A) is not None


def test_ac1_a_line_that_becomes_an_injection_line_changes_the_key() -> None:
    """The key is made of what is sent: with a new pattern the old result must not live on."""
    cv = cv_small()
    marked = cv.model_copy(update={"injection_lines": (*cv.injection_lines, 9)})
    assert marked.text == cv.text
    assert cache_key(marked, PROMPT_FILE, "digest") != cache_key(cv, PROMPT_FILE, "digest")


def test_ac1_the_key_does_not_hold_the_text() -> None:
    cv = cv_small()
    assert not any(line in cache_key(cv, PROMPT_FILE, "digest") for line in cv.lines.values())


# --- AC-2, AC-3, AC-6, AC-8: the scopes ---------------------------------------------------------


async def test_ac2_a_stored_result_comes_back_equal(cache: ExtractionCache) -> None:
    result = await a_result()
    for scope in (DEMO, A):
        assert cache.get("k" + scope, scope=scope) is None
        cache.put("k" + scope, result, scope=scope)
        assert cache.get("k" + scope, scope=scope) == result


async def test_ac2_a_session_sees_the_demo_entries_but_not_the_other_way(
    cache: ExtractionCache,
) -> None:
    result = await a_result()
    cache.put("demo key", result, scope=DEMO)
    cache.put("session key", result, scope=A)
    assert cache.get("demo key", scope=A) == result
    assert cache.get("session key", scope=DEMO) is None


@pytest.mark.parametrize("scope", ["", "Demo", "demo ", "session", "session:", "user:1"])
async def test_ac2_an_unknown_scope_is_an_error_and_stores_nothing(
    cache: ExtractionCache, tmp_path: Path, scope: str
) -> None:
    """A typing mistake must not put the text of an uploaded CV on the disk."""
    with pytest.raises(ValueError, match="scope"):
        cache.put("k", await a_result(), scope=scope)
    with pytest.raises(ValueError, match="scope"):
        cache.get("k", scope=scope)
    assert not (tmp_path / FILE).exists()


def test_ac3_looking_into_an_empty_cache_writes_nothing_and_is_no_error(
    cache: ExtractionCache, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        assert cache.get("k", scope=DEMO) is None
    assert not (tmp_path / FILE).exists()
    assert caplog.text == ""


async def test_ac3_after_a_restart_only_the_demo_entries_are_there(tmp_path: Path) -> None:
    settings = Settings(state_dir=tmp_path / "new" / "state")  # created on the first write
    first = create_cache(settings)
    result = await a_result()
    first.put("demo key", result, scope=DEMO)
    first.put("session key", result, scope=A)

    second = create_cache(settings)

    assert second.get("demo key", scope=DEMO) == result
    assert second.get("session key", scope=A) is None


async def test_ac3_the_text_of_an_uploaded_cv_never_reaches_the_disk(
    cache: ExtractionCache, tmp_path: Path
) -> None:
    result = await a_result()
    cache.put("demo key", await a_result(cv_from_lines(["a", "b", "demó sor"])), scope=DEMO)
    cache.put("session key", result, scope=A)
    stored = bytes_below(tmp_path)
    assert "demó sor".encode() in stored
    assert result.mentions[0].text.encode() not in stored


async def test_ac6_ac8_a_deleted_session_takes_only_its_own_entries(
    cache: ExtractionCache,
) -> None:
    result = await a_result()
    for scope in (DEMO, A, B):
        cache.put("same key" if scope != DEMO else "demo key", result, scope=scope)

    cache.drop_session("a")
    cache.drop_session("never existed")

    assert cache.get("same key", scope=A) is None
    assert cache.get("same key", scope=B) == result
    assert cache.get("demo key", scope=A) == result


async def test_ac6_a_result_that_arrives_after_the_session_was_deleted_is_not_kept(
    cache: ExtractionCache,
) -> None:
    """The user can delete the session while its extraction (minutes) is still running."""
    cache.drop_session("a")
    cache.put("k", await a_result(), scope=A)
    assert cache.get("k", scope=A) is None


async def test_ac2_ac6_an_uploaded_cv_stays_in_the_memory_of_its_session(
    cache: ExtractionCache, tmp_path: Path
) -> None:
    model = llm(GOOD, GOOD)
    first = await extract_cached(cv_small(), model.client, cache, scope=A)

    assert first.mentions and bytes_below(tmp_path) == b""
    assert cache.get(SMALL_KEY, scope=DEMO) is None
    await extract_cached(cv_small(), model.client, cache, scope=B)
    assert len(model.backend.calls) == 2  # the other session made its own extraction


async def test_ac6_a_session_deleted_during_its_extraction_leaves_nothing(
    cache: ExtractionCache, tmp_path: Path
) -> None:
    def delete_then_answer(_: LlmRequest) -> str:
        cache.drop_session("a")
        return GOOD

    client = LLMClient(MockBackend({PROMPT: delete_then_answer}))
    result = await extract_cached(cv_small(), client, cache, scope=A)

    assert result.status == "ok"  # the request that still runs gets its answer
    assert cache.get(SMALL_KEY, scope=A) is None
    assert bytes_below(tmp_path) == b""


# --- AC-4, AC-5: what is stored, and what a hit looks like ---------------------------------------


async def test_ac5_a_hit_makes_no_call_and_says_so_in_the_records(cache: ExtractionCache) -> None:
    model = llm(GOOD)
    first = await extract_cached(cv_small(), model.client, cache, scope=A)
    with recording_calls() as log:
        second = await extract_cached(cv_small(), model.client, cache, scope=A)

    assert len(model.backend.calls) == 1
    assert [call.cache_hit for call in first.calls] == [False]
    assert [call.cache_hit for call in second.calls] == [True]
    assert tuple(log) == second.calls
    assert second.model_copy(update={"calls": first.calls}) == first


async def test_ac5_a_second_hit_is_the_same_as_the_first(cache: ExtractionCache) -> None:
    model = llm(GOOD)
    results = [await extract_cached(cv_small(), model.client, cache, scope=DEMO) for _ in range(3)]
    assert results[1] == results[2]


@pytest.mark.parametrize("scope", [DEMO, A])
async def test_ac4_a_partial_result_is_tried_again(cache: ExtractionCache, scope: str) -> None:
    """One failed call must not leave a CV half read for good (STATUS Q102)."""
    full = answer(*items(3, 15))
    model = llm(full, LlmUnavailable("down"), full, GOOD)
    first = await extract_cached(cv_small(), model.client, cache, scope=scope)
    second = await extract_cached(cv_small(), model.client, cache, scope=scope)
    assert (first.status, second.status) == ("partial", "ok")
    assert len(model.backend.calls) == 4


@pytest.mark.parametrize("scope", [DEMO, A])
async def test_ac4_an_error_is_never_stored(cache: ExtractionCache, scope: str) -> None:
    model = llm(LlmUnavailable("down"), GOOD)
    failed = await extract_cached(cv_small(), model.client, cache, scope=scope)
    again = await extract_cached(cv_small(), model.client, cache, scope=scope)
    assert (failed.status, again.status) == ("llm_error", "ok")


async def test_ac4_an_unreadable_cv_is_not_stored(cache: ExtractionCache) -> None:
    cv = cv_from_lines(["Tapasztalat"])
    model = llm()
    result = await extract_cached(cv, model.client, cache, scope=A)
    assert result.status == "unreadable"
    assert cache.get(cache_key(cv, PROMPT_FILE, "mock"), scope=A) is None


@pytest.mark.parametrize("status", ["partial", "llm_error", "unreadable"])
async def test_ac4_the_cache_itself_refuses_a_result_that_is_not_complete(
    cache: ExtractionCache, status: str
) -> None:
    """The second lock: a later caller (the warm-up of T-37) cannot store an error either."""
    cache.put("k", (await a_result()).model_copy(update={"status": status}), scope=DEMO)
    assert cache.get("k", scope=DEMO) is None


async def test_ac4_an_exception_passes_through_and_stores_nothing(cache: ExtractionCache) -> None:
    def broken(_: LlmRequest) -> str:
        raise RuntimeError("bug")

    client = LLMClient(MockBackend({PROMPT: broken}))
    with pytest.raises(RuntimeError, match="bug"):
        await extract_cached(cv_small(), client, cache, scope=A)
    model = llm(GOOD)
    assert (await extract_cached(cv_small(), model.client, cache, scope=A)).status == "ok"
    assert len(model.backend.calls) == 1


# --- AC-7: the switch ---------------------------------------------------------------------------


async def test_ac7_switched_off_it_neither_reads_nor_writes(tmp_path: Path) -> None:
    create_cache(Settings(state_dir=tmp_path)).put("k", await a_result(), scope=DEMO)
    before = (tmp_path / FILE).read_bytes()
    off = create_cache(Settings(state_dir=tmp_path, extraction_cache="off"))
    model = llm(GOOD, GOOD)

    assert off.get("k", scope=DEMO) is None
    for _ in range(2):
        result = await extract_cached(cv_small(), model.client, off, scope=DEMO)
        assert [call.cache_hit for call in result.calls] == [False]
    off.drop_session("a")

    assert len(model.backend.calls) == 2
    assert (tmp_path / FILE).read_bytes() == before


# --- AC-9: a broken store is a miss ---------------------------------------------------------------


async def test_ac9_a_damaged_file_is_a_miss_and_a_log_line(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / FILE).write_bytes(b"this is not a database" * 100)
    cache = create_cache(Settings(state_dir=tmp_path))
    model = llm(GOOD)

    with caplog.at_level(logging.WARNING):
        result = await extract_cached(cv_small(), model.client, cache, scope=DEMO)

    assert result.status == "ok"
    assert "cache_error" in caplog.text and "DatabaseError" in caplog.text
    assert SMALL_KEY in caplog.text
    assert not any(line in caplog.text for line in cv_small().lines.values())


async def test_ac9_an_entry_that_cannot_be_read_is_a_miss_and_is_replaced(
    cache: ExtractionCache, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """For example written by an earlier version with other fields."""
    key = SMALL_KEY
    cache.put(key, await a_result(), scope=DEMO)
    with sqlite3.connect(tmp_path / FILE) as connection:
        connection.execute("UPDATE extraction SET result = ?", ('{"secret": "szöveg"}',))
    connection.close()
    model = llm(GOOD)

    with caplog.at_level(logging.WARNING):
        assert cache.get(key, scope=DEMO) is None
    assert "cache_error" in caplog.text and "szöveg" not in caplog.text
    await extract_cached(cv_small(), model.client, cache, scope=DEMO)
    assert cache.get(key, scope=DEMO) is not None


async def test_ac9_a_directory_that_cannot_be_written_does_not_stop_the_request(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    blocked = tmp_path / "file"
    blocked.write_text("a file where the directory should be", encoding="utf-8")
    cache = create_cache(Settings(state_dir=blocked))
    with caplog.at_level(logging.WARNING):
        result = await extract_cached(cv_small(), llm(GOOD).client, cache, scope=DEMO)
    assert result.status == "ok"
    assert "cache_error" in caplog.text


# --- AC-10: two requests at the same time --------------------------------------------------------


def slow(*answers: str | LlmUnavailable) -> ScriptedLlm:
    backend = MockBackend.from_responses({PROMPT: list(answers)}, delay_s=lambda _: 0.02)
    return ScriptedLlm(LLMClient(backend), backend)


async def test_ac10_the_second_request_waits_for_the_first(cache: ExtractionCache) -> None:
    model = slow(GOOD)
    first, second = await asyncio.gather(
        *(extract_cached(cv_small(), model.client, cache, scope=A) for _ in range(2))
    )
    assert len(model.backend.calls) == 1
    assert first.mentions == second.mentions
    assert [call.cache_hit for call in second.calls] == [True]


async def test_ac10_when_the_first_fails_the_second_makes_its_own_call(
    cache: ExtractionCache,
) -> None:
    model = slow(LlmUnavailable("down"), GOOD)
    first, second = await asyncio.gather(
        *(extract_cached(cv_small(), model.client, cache, scope=A) for _ in range(2))
    )
    assert (first.status, second.status) == ("llm_error", "ok")


async def test_ac10_different_cvs_do_not_wait_for_each_other(cache: ExtractionCache) -> None:
    started: list[str] = []
    both = asyncio.Event()

    class Meeting(MockBackend):
        """Each call waits until the other one has started too."""

        async def chat(self, request: LlmRequest, json_schema: dict[str, Any] | None) -> RawChat:
            started.append(request.user)
            if len(started) == 2:
                both.set()
            await asyncio.wait_for(both.wait(), timeout=5)
            return await super().chat(request, json_schema)

    client = LLMClient(Meeting({PROMPT: lambda _: answer()}))
    cvs = (cv_small(), cv_from_lines(["Szakács"]))
    results = await asyncio.gather(*(extract_cached(cv, client, cache, scope=A) for cv in cvs))
    assert [result.status for result in results] == ["ok", "ok"]


async def test_ac10_a_cancelled_first_request_does_not_block_the_second(
    cache: ExtractionCache,
) -> None:
    model = slow(GOOD, GOOD)
    first = asyncio.create_task(extract_cached(cv_small(), model.client, cache, scope=A))
    second = asyncio.create_task(extract_cached(cv_small(), model.client, cache, scope=A))
    await asyncio.sleep(0.005)
    first.cancel()
    assert (await asyncio.wait_for(second, timeout=5)).status == "ok"
    with pytest.raises(asyncio.CancelledError):
        await first


async def test_ac10_no_lock_is_left_behind(cache: ExtractionCache) -> None:
    model = slow(GOOD, LlmUnavailable("down"))
    await asyncio.gather(
        extract_cached(cv_small(), model.client, cache, scope=A),
        extract_cached(cv_small(), model.client, cache, scope=A),
        extract_cached(cv_from_lines(["Szakács"]), model.client, cache, scope=A),
    )
    assert isinstance(cache, StoredCache)
    assert cache._flights == {}


def test_ac10_two_event_loops_do_not_block_each_other(cache: ExtractionCache) -> None:
    """An `asyncio.Lock` never wakes a waiter of another loop: each loop has its own locks."""
    held, done = threading.Event(), threading.Event()

    async def hold() -> None:
        async with cache.single_flight("k", scope=A):
            held.set()
            await asyncio.to_thread(done.wait, 5)

    async def pass_through() -> None:
        async with asyncio.timeout(2), cache.single_flight("k", scope=A):
            pass

    holder = threading.Thread(target=asyncio.run, args=(hold(),))
    holder.start()
    try:
        assert held.wait(5)
        asyncio.run(pass_through())
    finally:
        done.set()
        holder.join()
