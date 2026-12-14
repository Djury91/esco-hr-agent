"""`compose_answer`: the Hungarian answer and the run status (DESIGN 4.2, 8.3, 13; T-21).

The tables and every URI come from templates (`graph/render.py`). The model writes only the short
summary, from numbered facts, and only on a job profile and on a `cv_match` that was asked a
summary of and in which every candidate has a number; the code keeps the sentences it can verify
(`graph/facts.py`). The node is the one end of every route, so it never raises for a thin or odd
state: what it cannot explain ends in the general "not available" answer, never in an empty one.
The order of the cases is the order of their weight: a rejected input, then a fatal error, then the
plan, then the result of the search.

Only `LlmUnavailable` and `LlmContextOverflow` are expected around the summary call; the answer
stays and says that the summary is missing. Any other exception is a bug and surfaces.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from esco_hr_agent.domain import (
    Answer,
    AnswerSection,
    CandidateAssessment,
    Citation,
    Comparison,
    ErrorEvent,
    OccupationRef,
    RunStatus,
)
from esco_hr_agent.graph import messages, render
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.graph.facts import (
    build_facts,
    description_of,
    essential_counts,
    shown_texts,
    vet_summary,
)
from esco_hr_agent.graph.nodes import Node
from esco_hr_agent.graph.routers import COMPOSE_ANSWER
from esco_hr_agent.graph.state import AgentState
from esco_hr_agent.llm.base import LlmContextOverflow, LlmRequest, LlmUnavailable
from esco_hr_agent.llm.prompts import load_prompt, tagged
from esco_hr_agent.tools.compare import CandidateGap, compare_candidates
from esco_hr_agent.trace import traced

SUMMARY_PROMPT = "summary"
SUMMARY_NUM_PREDICT = 240


@dataclass(frozen=True, slots=True)
class Composed:
    """The answer, the status of the run and the notes (non-fatal errors) of the node."""

    answer: Answer
    status: RunStatus
    errors: tuple[ErrorEvent, ...] = ()


@dataclass(frozen=True, slots=True)
class _Summary:
    """The section of the summary with what the answer needs from it."""

    section: AnswerSection
    citations: tuple[Citation, ...] = ()
    dropped: tuple[str, ...] = ()


def _plain(text: str, status: RunStatus, errors: tuple[ErrorEvent, ...] = ()) -> Composed:
    return Composed(Answer(text=text), status, errors)


def _notes(left_out: int) -> tuple[ErrorEvent, ...]:
    """One note if any item with an unknown URI was left out of the answer."""
    if not left_out:
        return ()
    return (messages.note_error(messages.ERROR_UNKNOWN_URI, COMPOSE_ANSWER),)


def _sectioned(
    sections: list[AnswerSection],
    summary: _Summary | None = None,
    comparison: Comparison | None = None,
) -> Answer:
    """The text is the sections and nothing else, so a client may show either."""
    text = "\n\n".join(messages.titled(section.title, section.text) for section in sections)
    return Answer(
        text=text,
        sections=tuple(sections),
        citations=summary.citations if summary else (),
        dropped=summary.dropped if summary else (),
        comparison=comparison,
    )


# --- the summary ----------------------------------------------------------------------------------


def _request(shown: Mapping[int, str]) -> LlmRequest:
    """The prompt and the facts as a tagged block of `[n] text` lines; no URI goes in."""
    lines = "\n".join(f"[{number}] {text}" for number, text in shown.items())
    return LlmRequest(
        prompt_name=f"{SUMMARY_PROMPT}.v1",
        system=load_prompt(SUMMARY_PROMPT, 1).text,
        user=tagged("facts", lines),
        num_predict=SUMMARY_NUM_PREDICT,
    )


async def _summarise(deps: Deps, state: AgentState) -> _Summary:
    """One call; the checker gets exactly the fact texts the model was shown.

    `state` holds the occupation and the candidates as the answer shows them, so a skill that the
    URI check left out is in no fact either.
    """
    facts = build_facts(state, deps.catalogue)
    shown = shown_texts(facts)
    try:
        reply = await deps.llm.generate_text(_request(shown))
    except (LlmUnavailable, LlmContextOverflow):
        return _Summary(render.unavailable_summary_section())
    vetted = vet_summary(reply.text, reply.truncated, shown)
    citations = tuple(
        Citation(number=number, text=shown[number], uri=facts[number].uri)
        for number in vetted.cited
    )
    section = render.summary_section(vetted.kept_text, vetted.notice, citations)
    return _Summary(section, citations, vetted.dropped)


# --- the cases of a search that found nothing, and of an occupation that is not in the catalogue --


def _unresolved(state: AgentState) -> Composed | None:
    """The answer when the search found nothing reliable or the user chose none; else `None`.

    The one place for both routes, `job_profile` and `cv_match`: they end alike.
    """
    result = state.get("occupation_rag")
    if result is not None and result.verdict == "insufficient":
        return _plain(messages.NO_MATCH, "no_result")
    clarification = state.get("clarification")
    chose_none = clarification is not None and clarification.choice == "none"
    if chose_none and state.get("selected_occupation") is None:
        return _plain(messages.NONE_CHOSEN, "no_result")
    return None


def _not_in_catalogue(deps: Deps, occupation: OccupationRef) -> Composed | None:
    """The general answer when the chosen occupation is not in the catalogue; else `None`."""
    if deps.catalogue.exists(occupation.uri, "occupation"):
        return None
    return _plain(messages.GENERAL_UNAVAILABLE, "unavailable", _notes(1))


# --- the job profile ------------------------------------------------------------------------------


async def _profile(deps: Deps, state: AgentState, occupation: OccupationRef) -> Composed:
    """The occupation with its skills by name and URI, and the summary of it."""
    catalogue = deps.catalogue
    vetted, left_out = render.vetted_occupation(catalogue, occupation)
    summary = await _summarise(deps, {**state, "selected_occupation": vetted})
    sections = [
        render.occupation_section(vetted, description_of(catalogue, vetted.uri)),
        summary.section,
        render.skills_section(catalogue, messages.SECTION_ESSENTIAL, vetted.essential_skills),
        render.skills_section(catalogue, messages.SECTION_OPTIONAL, vetted.optional_skills),
    ]
    return Composed(_sectioned(sections, summary), "done", _notes(left_out))


async def _job_profile(deps: Deps, state: AgentState) -> Composed:
    unresolved = _unresolved(state)
    if unresolved is not None:
        return unresolved
    occupation = state.get("selected_occupation")
    if occupation is None:
        return _plain(messages.GENERAL_UNAVAILABLE, "unavailable")
    return _not_in_catalogue(deps, occupation) or await _profile(deps, state, occupation)


# --- the candidates -------------------------------------------------------------------------------


def _match_status(candidates: list[CandidateAssessment]) -> RunStatus:
    """`done` if one candidate was assessed; else `unavailable` if one failed, else `no_result`."""
    if any(candidate.status in ("ok", "partial") for candidate in candidates):
        return "done"
    if any(candidate.status == "llm_error" for candidate in candidates):
        return "unavailable"
    return "no_result"


def _wants_summary(state: AgentState, candidates: list[CandidateAssessment]) -> bool:
    """The user asked for it, and every candidate has a number to say something about."""
    asked = state["request"].summary_requested
    return asked and all(essential_counts(candidate) is not None for candidate in candidates)


async def _matches(
    deps: Deps,
    state: AgentState,
    occupation: OccupationRef,
    candidates: list[CandidateAssessment],
) -> Composed:
    """The occupation, the summary and the order if there are any, then one section a candidate."""
    checked = [render.vetted_candidate(deps.catalogue, candidate) for candidate in candidates]
    shown = [candidate for candidate, _ in checked]
    comparison = compare_candidates(
        [CandidateGap(cv_id=c.cv_id, alias=c.alias, gap=c.gap) for c in shown]
    )
    masked = state.get("masked_cvs", {})
    sections = [render.occupation_section(occupation)]
    summary = None
    if _wants_summary(state, shown):
        summary = await _summarise(deps, {**state, "candidates": shown})
        sections.append(summary.section)
    if len(shown) >= 2:
        sections.append(render.comparison_section(shown, comparison))
    sections.extend(
        render.candidate_section(
            candidate, masked[candidate.cv_id].injection_lines if candidate.cv_id in masked else ()
        )
        for candidate in shown
    )
    left_out = sum(count for _, count in checked)
    answer = _sectioned(sections, summary, comparison)
    return Composed(answer, _match_status(candidates), _notes(left_out))


async def _cv_match(deps: Deps, state: AgentState) -> Composed:
    """A question for a missing CV or job; else the search outcome, else the candidates."""
    request, plan = state["request"], state["plan"]
    if not request.cv_ids:
        return _plain(messages.NEEDS_CV, "needs_input")
    if not plan.job_title and not request.session_occupation_uri:
        return _plain(messages.NEEDS_JOB, "needs_input")
    unresolved = _unresolved(state)
    if unresolved is not None:
        return unresolved
    occupation, candidates = state.get("selected_occupation"), state.get("candidates", [])
    if occupation is None or not candidates:
        return _plain(messages.GENERAL_UNAVAILABLE, "unavailable")
    return _not_in_catalogue(deps, occupation) or await _matches(
        deps, state, occupation, candidates
    )


# --- the node -------------------------------------------------------------------------------------


async def compose(deps: Deps, state: AgentState) -> Composed:
    """The answer and the status of the run as it stands."""
    guard = state.get("input_status")
    if guard is not None and guard.status == "rejected":
        return _plain(guard.reason or messages.REJECTED, "rejected")
    fatal = next((error for error in state.get("errors", []) if error.fatal), None)
    if fatal is not None:
        return _plain(*messages.error_text(fatal.code))
    plan = state.get("plan")
    if plan is None:
        return _plain(messages.GENERAL_UNAVAILABLE, "unavailable")
    if plan.source == "fallback":
        return _plain(messages.NOT_UNDERSTOOD, "no_result")
    if plan.intent == "out_of_scope":
        return _plain(messages.OUT_OF_SCOPE, "no_result")
    if plan.intent == "job_profile":
        return await _job_profile(deps, state)
    if plan.intent == "cv_match":
        return await _cv_match(deps, state)
    return _plain(messages.GENERAL_UNAVAILABLE, "unavailable")


def make_compose_answer(deps: Deps) -> Node:
    """The node, with the catalogue and the model client of `deps`."""

    @traced(COMPOSE_ANSWER)
    async def compose_answer(state: AgentState) -> dict[str, Any]:
        composed = await compose(deps, state)
        update: dict[str, Any] = {"answer": composed.answer, "status": composed.status}
        if composed.errors:
            update["errors"] = list(composed.errors)
        return update

    return compose_answer
