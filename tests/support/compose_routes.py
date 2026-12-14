"""The routes of T-21 as one table: how each run ends and which calls the model must see.

A `Route` runs the compiled graph on the mini world and says what must be true afterwards: the
status, the whole answer text when it is one fixed text of `messages.py`, and the exact number of
calls of the mock by prompt name (the mock's own log). The summary column is the point of AC-3:
`summary.v1` is asked on a job profile with an occupation and on a `cv_match` that the user asked
a summary of and in which every candidate has a number, and on no other route. AC-11 and AC-12
read the same table, so a route cannot be added to one and forgotten in the others.

Every route scripts the summary (`FINE_SUMMARY`), also those that must not ask for it: a call that
should not happen is then counted instead of ending the run with an unscripted call.
"""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from esco_hr_agent.domain import RunStatus
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.graph import messages
from esco_hr_agent.llm.base import LlmContextOverflow, LlmUnavailable
from esco_hr_agent.llm.mock import MockBackend
from support.assess import (
    EXTRACT,
    JOB_TITLE,
    MESSAGE,
    calls_by_prompt,
    headers_only_cv,
    kitchen_cv,
    match_rig,
    spread_cv,
)
from support.compose import (
    decided,
    kitchens,
    reply,
    run_match,
)
from support.esco import COOK
from support.graph import (
    AMBIGUOUS_MESSAGE,
    FINE_SUMMARY,
    PLAN,
    SUMMARY,
    GraphRig,
    make_graph_rig,
    plan_json,
    resume,
    run_message,
)
from support.rag import REWRITE, rewrite_json

RouteRun = tuple[dict[str, Any], GraphRig]
COSMIC = "Kozmikus csillagászt keresek"
COSMIC_TITLE = "kozmikus csillagász"
#: a model that is gone for the summary only
SUMMARY_DOWN = [LlmUnavailable("down")]
SUMMARY_TOO_LONG = [
    LlmContextOverflow("summary.v1", prompt_tokens=5000, num_predict=240, num_ctx=4096)
]


@dataclass(frozen=True)
class Route:
    """One way a run ends: how to run it, the status, the fixed text (if any), the model calls."""

    name: str
    run: Callable[[Catalogue, Path], Awaitable[RouteRun]]
    status: RunStatus
    calls: Mapping[str, int]
    text: str | None = None

    def __repr__(self) -> str:
        return self.name


def _extra(**scripts: Any) -> dict[str, Any]:
    return {SUMMARY: reply(FINE_SUMMARY), **scripts}


def _weak_search() -> dict[str, Any]:
    return _extra(**{REWRITE: [rewrite_json(["csillag"], ["star"])] * 2})


# --- job_profile ------------------------------------------------------------------------------


async def _profile(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    plans = [plan_json("job_profile", JOB_TITLE)]
    rig = match_rig(catalogue, [], plans=plans, extra_llm=_extra())
    return await run_message(rig, MESSAGE), rig


def _asking_rig(catalogue: Catalogue) -> GraphRig:
    """A job profile whose message names no job: the run stops with the question of five."""
    llm = {PLAN: [plan_json("job_profile", None)], **_extra()}
    return make_graph_rig(catalogue, llm=llm)


async def _profile_after_the_question(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    rig = _asking_rig(catalogue)
    paused = await run_message(rig, AMBIGUOUS_MESSAGE)
    assert "__interrupt__" in paused
    assert SUMMARY not in calls_by_prompt(rig.backend), "the summary was asked before the choice"
    return await resume(rig.graph, {"choice": COOK}), rig


async def _profile_none_of_these(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    rig = _asking_rig(catalogue)
    await run_message(rig, AMBIGUOUS_MESSAGE)
    return await resume(rig.graph, {"choice": "none"}), rig


async def _profile_weak_search(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    plans = [plan_json("job_profile", COSMIC_TITLE)]
    rig = match_rig(catalogue, [], plans=plans, extra_llm=_weak_search())
    return await run_message(rig, COSMIC), rig


async def _out_of_scope(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    rig = match_rig(catalogue, [], plans=[plan_json("out_of_scope", None)], extra_llm=_extra())
    return await run_message(rig, "Milyen idő lesz holnap?"), rig


async def _plan_unusable(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    rig = match_rig(catalogue, [], plans=["ez nem JSON", "ez sem"], extra_llm=_extra())
    return await run_message(rig, MESSAGE), rig


async def _model_unavailable(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    rig = match_rig(catalogue, [], backend=MockBackend.unavailable())
    return await run_message(rig, MESSAGE), rig


async def _rejected(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    rig = match_rig(catalogue, [], extra_llm=_extra())
    return await run_message(rig, "   "), rig


@dataclass(frozen=True)
class _Intent:
    """The intents whose feature is not built yet (and that the user may ask a summary of)."""

    intent: str

    async def __call__(self, catalogue: Catalogue, _tmp: Path) -> RouteRun:
        case = kitchen_cv("cv-alfa", "alfa")
        plans = [plan_json(self.intent, JOB_TITLE)]
        rig = match_rig(catalogue, [case], plans=plans, extra_llm=_extra())
        return await run_match(rig, case, summary_requested=True), rig


# --- cv_match ---------------------------------------------------------------------------------


async def _no_cv(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    rig = match_rig(catalogue, [], extra_llm=_extra())
    return await run_match(rig, summary_requested=True), rig


async def _no_job(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    case = kitchen_cv("cv-alfa", "alfa")
    rig = match_rig(catalogue, [case], plans=[plan_json("cv_match", None)], extra_llm=_extra())
    return await run_match(rig, case, summary_requested=True), rig


async def _match_weak_search(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    cases = kitchens("alfa", "beta")
    plans = [plan_json("cv_match", COSMIC_TITLE)]
    rig = match_rig(catalogue, cases, plans=plans, extra_llm=_weak_search())
    return await run_match(rig, *cases, message=COSMIC, summary_requested=True), rig


async def _match(
    catalogue: Catalogue, tags: tuple[str, ...], *, requested: bool, **more: Any
) -> RouteRun:
    """The reference CVs, every offered skill decided (so every candidate has a number)."""
    cases = kitchens(*tags)
    rig = match_rig(catalogue, cases, extra_llm=_extra())
    fields = {"confirmations": decided(*cases), "summary_requested": requested, **more}
    return await run_match(rig, *cases, **fields), rig


async def _two_numbers_not_asked(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    return await _match(catalogue, ("alfa", "beta"), requested=False)


async def _two_numbers_asked(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    return await _match(catalogue, ("alfa", "beta"), requested=True)


async def _one_number_asked(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    return await _match(catalogue, ("alfa",), requested=True)


async def _a_row_waits(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    cases = kitchens("alfa", "beta")
    rig = match_rig(catalogue, cases, extra_llm=_extra())
    # only alfa is decided: beta still has the offered skill waiting
    confirmations = decided(cases[0])
    result = await run_match(rig, *cases, confirmations=confirmations, summary_requested=True)
    return result, rig


async def _half_read(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    whole = kitchen_cv("cv-alfa", "alfa")
    half = spread_cv("cv-beta", "beta", total=5, page_lines=[(2, 4)], then=LlmUnavailable("down"))
    rig = match_rig(catalogue, [whole, half], extra_llm=_extra())
    result = await run_match(rig, whole, half, confirmations=decided(whole), summary_requested=True)
    return result, rig


async def _not_assessable(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    whole = kitchen_cv("cv-alfa", "alfa")
    broken = kitchen_cv("cv-beta", "beta")
    broken = type(broken)(broken.cv_id, broken.tag, broken.lines, (LlmUnavailable("down"),))
    rig = match_rig(catalogue, [whole, broken], extra_llm=_extra())
    result = await run_match(
        rig, whole, broken, confirmations=decided(whole), summary_requested=True
    )
    return result, rig


async def _all_unreadable(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    cases = [headers_only_cv("cv-alfa", "alfa"), headers_only_cv("cv-beta", "beta")]
    rig = match_rig(catalogue, cases, extra_llm=_extra())
    return await run_match(rig, *cases, summary_requested=True), rig


# --- the summary call itself fails ------------------------------------------------------------


async def _profile_summary_down(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    plans = [plan_json("job_profile", JOB_TITLE)]
    rig = match_rig(catalogue, [], plans=plans, extra_llm={SUMMARY: list(SUMMARY_DOWN)})
    return await run_message(rig, MESSAGE), rig


async def _match_summary_too_long(catalogue: Catalogue, _tmp: Path) -> RouteRun:
    cases = kitchens("alfa", "beta")
    rig = match_rig(catalogue, cases, extra_llm={SUMMARY: list(SUMMARY_TOO_LONG)})
    result = await run_match(rig, *cases, confirmations=decided(*cases), summary_requested=True)
    return result, rig


def _plan_only(**more: int) -> dict[str, int]:
    return {PLAN: 1, **more}


ROUTES: tuple[Route, ...] = (
    # a job profile asks for the summary once the occupation is chosen
    Route("profile", _profile, "done", _plan_only(**{SUMMARY: 1})),
    Route(
        "profile after the question",
        _profile_after_the_question,
        "done",
        _plan_only(**{SUMMARY: 1}),
    ),
    Route(
        "profile, none of these",
        _profile_none_of_these,
        "no_result",
        _plan_only(),
        messages.NONE_CHOSEN,
    ),
    Route(
        "profile, weak search",
        _profile_weak_search,
        "no_result",
        _plan_only(**{REWRITE: 1}),
        messages.NO_MATCH,
    ),
    # the ends that have no occupation or no usable model
    Route("out of scope", _out_of_scope, "no_result", _plan_only(), messages.OUT_OF_SCOPE),
    Route("plan unusable", _plan_unusable, "no_result", {PLAN: 2}, messages.NOT_UNDERSTOOD),
    Route(
        "model unavailable",
        _model_unavailable,
        "unavailable",
        _plan_only(),
        messages.LLM_UNAVAILABLE,
    ),
    Route("rejected input", _rejected, "rejected", {}, messages.EMPTY_MESSAGE),
    Route(
        "interview_prep",
        _Intent("interview_prep"),
        "unavailable",
        _plan_only(),
        messages.NOT_AVAILABLE,
    ),
    Route("cv_skills", _Intent("cv_skills"), "unavailable", _plan_only(), messages.NOT_AVAILABLE),
    Route("cv_match without a CV", _no_cv, "needs_input", _plan_only(), messages.NEEDS_CV),
    Route("cv_match without a job", _no_job, "needs_input", _plan_only(), messages.NEEDS_JOB),
    Route(
        "cv_match, weak search",
        _match_weak_search,
        "no_result",
        _plan_only(**{REWRITE: 1}),
        messages.NO_MATCH,
    ),
    # cv_match: the summary only when it was asked for and every candidate has a number
    Route(
        "cv_match, numbers, not asked",
        _two_numbers_not_asked,
        "done",
        _plan_only(**{EXTRACT: 2}),
    ),
    Route(
        "cv_match, two numbers, asked",
        _two_numbers_asked,
        "done",
        _plan_only(**{EXTRACT: 2, SUMMARY: 1}),
    ),
    Route(
        "cv_match, one number, asked",
        _one_number_asked,
        "done",
        _plan_only(**{EXTRACT: 1, SUMMARY: 1}),
    ),
    Route("cv_match, a row waits, asked", _a_row_waits, "done", _plan_only(**{EXTRACT: 2})),
    Route("cv_match, half-read CV, asked", _half_read, "done", _plan_only(**{EXTRACT: 3})),
    Route("cv_match, not assessable, asked", _not_assessable, "done", _plan_only(**{EXTRACT: 2})),
    Route(
        "cv_match, all unreadable, asked",
        _all_unreadable,
        "no_result",
        _plan_only(),
    ),
    # the call is made and fails: the run is still one answer
    Route(
        "profile, the summary call fails",
        _profile_summary_down,
        "done",
        _plan_only(**{SUMMARY: 1}),
    ),
    Route(
        "cv_match, the summary does not fit",
        _match_summary_too_long,
        "done",
        _plan_only(**{EXTRACT: 2, SUMMARY: 1}),
    ),
)
