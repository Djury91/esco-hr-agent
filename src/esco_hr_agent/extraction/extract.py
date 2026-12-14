"""Skill extraction from one masked CV (T-16, DESIGN 8.1, 13, 14.2; ADR-013 decision 1).

The model proposes `{line, hu_term, en_term}` items; the code decides which survive and takes the
evidence text from the CV itself. A full answer (15 items, the cap of the schema) may have left
lines unread, so one continuation call carries the uncited lines; it is never followed by a third.
Failures are closed: an LLM error is a status, never a guess, and any other exception is a bug
that must surface.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace

from esco_hr_agent.domain import MaskedCv
from esco_hr_agent.esco.catalogue import normalise_label
from esco_hr_agent.extraction.cache import ExtractionCache, cache_key
from esco_hr_agent.extraction.schemas import (
    MAX_ITEMS,
    DropReason,
    ExtractedMention,
    ExtractionLines,
    ExtractionResult,
    ExtractionStatus,
    SkillRef,
)
from esco_hr_agent.guards.cv_lines import numbered_lines, numbered_prompt_text
from esco_hr_agent.guards.limits import PLACEHOLDER
from esco_hr_agent.llm.base import (
    LlmCallRecord,
    LlmContextOverflow,
    LlmInvalidOutput,
    LlmRequest,
    LlmUnavailable,
    call_log,
)
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.llm.prompts import Prompt, load_prompt, tagged

PROMPT_NAME = "extract_skills"
PROMPT_VERSION = 3
NUM_PREDICT = 640

_DROP_ORDER: tuple[DropReason, ...] = ("invalid_line", "placeholder", "injection", "duplicate")


@dataclass(frozen=True, slots=True)
class _Answer:
    skills: tuple[SkillRef, ...]
    calls: tuple[LlmCallRecord, ...]

    @property
    def is_full(self) -> bool:
        return len(self.skills) == MAX_ITEMS

    @property
    def cited(self) -> set[int]:
        """The lines the model named, whether or not the code keeps the item."""
        return {skill.line for skill in self.skills}


@dataclass(frozen=True, slots=True)
class _Failure:
    calls: tuple[LlmCallRecord, ...]


class _Tally:
    """The items kept so far and the reasons for the ones thrown away."""

    def __init__(self, cv: MaskedCv) -> None:
        self._cv = cv
        self._seen: set[tuple[int, str]] = set()
        self.mentions: list[ExtractedMention] = []
        self.drops: dict[DropReason, int] = dict.fromkeys(_DROP_ORDER, 0)

    def add(self, skills: Sequence[SkillRef], sent: Collection[int]) -> None:
        """Take the items of one answer; `sent` are the lines that its call carried."""
        for skill in skills:
            reason = self._reason(skill, sent)
            if reason is None:
                self.mentions.append(self._mention(skill))
            else:
                self.drops[reason] += 1

    def _reason(self, skill: SkillRef, sent: Collection[int]) -> DropReason | None:
        """The first rule an item breaks, in the fixed order of `_DROP_ORDER`."""
        line = self._cv.lines.get(skill.line)
        if line is None:
            return "invalid_line"
        if any(PLACEHOLDER.search(text) for text in (line, skill.hu_term, skill.en_term)):
            return "placeholder"
        if skill.line in self._cv.injection_lines:
            return "injection"
        key = (skill.line, normalise_label(skill.hu_term))
        if key in self._seen:
            return "duplicate"
        if skill.line not in sent:
            return "invalid_line"
        self._seen.add(key)
        return None

    def _mention(self, skill: SkillRef) -> ExtractedMention:
        return ExtractedMention(
            line=skill.line,
            text=self._cv.lines[skill.line],
            hu_term=skill.hu_term,
            en_term=skill.en_term,
        )


def _readable_lines(cv: MaskedCv) -> list[int]:
    """The lines a continuation may carry: no header, no placeholder, no injection line."""
    excluded = {*cv.header_lines, *cv.injection_lines}
    return [
        number
        for number in sorted(cv.lines)
        if number not in excluded and not PLACEHOLDER.search(cv.lines[number])
    ]


def _prompt() -> Prompt:
    """The prompt of both calls, and the one the cache key names."""
    return load_prompt(PROMPT_NAME, PROMPT_VERSION)


def _request(user_lines: str) -> LlmRequest:
    return LlmRequest(
        prompt_name=f"{PROMPT_NAME}.v{PROMPT_VERSION}",
        system=_prompt().text,
        user=tagged("cv", "\n" + user_lines + "\n"),
        num_predict=NUM_PREDICT,
    )


def _calls_of(
    error: LlmUnavailable | LlmInvalidOutput | LlmContextOverflow,
) -> tuple[LlmCallRecord, ...]:
    """The records the client attached to an error; an overflow was never sent, so it has none."""
    return () if isinstance(error, LlmContextOverflow) else error.calls


async def _ask(llm: LLMClient, user_lines: str) -> _Answer | _Failure:
    """One model call with its repair; an LLM error becomes a `_Failure`, nothing else does."""
    try:
        done = await llm.generate_structured(_request(user_lines), ExtractionLines)
    except (LlmUnavailable, LlmInvalidOutput, LlmContextOverflow) as error:
        return _Failure(_calls_of(error))
    return _Answer(tuple(done.value.skills), done.calls)


def _result(
    status: ExtractionStatus,
    tally: _Tally,
    unread: Sequence[int],
    calls: Sequence[LlmCallRecord],
) -> ExtractionResult:
    return ExtractionResult(
        status=status,
        mentions=tuple(tally.mentions),
        unread_lines=tuple(unread),
        drops=tally.drops,
        calls=tuple(calls),
    )


async def _continue(
    cv: MaskedCv, llm: LLMClient, first: _Answer, tally: _Tally, unread: list[int]
) -> ExtractionResult:
    """The one continuation call, on the lines the full first answer did not cite."""
    second = await _ask(llm, numbered_lines(cv, unread))
    if isinstance(second, _Failure):
        return _result("partial", tally, unread, (*first.calls, *second.calls))
    tally.add(second.skills, unread)
    left = [number for number in unread if number not in second.cited] if second.is_full else []
    return _result("ok", tally, left, (*first.calls, *second.calls))


async def extract(cv: MaskedCv, llm: LLMClient) -> ExtractionResult:
    """The skill mentions of `cv`, each tied to a line of the CV, or a closed failure status."""
    readable = _readable_lines(cv)
    tally = _Tally(cv)
    if not readable:
        return _result("unreadable", tally, (), ())
    first = await _ask(llm, numbered_prompt_text(cv))
    if isinstance(first, _Failure):
        return _result("llm_error", tally, (), first.calls)
    tally.add(first.skills, cv.lines)
    unread = [number for number in readable if number not in first.cited]
    if first.is_full and unread:
        return await _continue(cv, llm, first, tally, unread)
    return _result("ok", tally, (), first.calls)


async def extract_cached(
    cv: MaskedCv, llm: LLMClient, cache: ExtractionCache, *, scope: str
) -> ExtractionResult:
    """`extract`, or its stored result for the same sent text, prompt and model (T-17).

    Two requests for the same key at the same time make one extraction: the second waits, then
    finds the result, or makes its own call if the first one failed.
    """
    key = cache_key(cv, _prompt(), llm.digest)
    async with cache.single_flight(key, scope=scope):
        stored = cache.get(key, scope=scope)
        if stored is not None:
            return _as_hit(stored)
        result = await extract(cv, llm)
        cache.put(key, result, scope=scope)
        return result


def _as_hit(stored: ExtractionResult) -> ExtractionResult:
    """The stored result with its calls marked as cache hits, in the log of the node too."""
    calls = tuple(replace(call, cache_hit=True) for call in stored.calls)
    log = call_log.get()
    if log is not None:
        log.extend(calls)
    return stored.model_copy(update={"calls": calls})
