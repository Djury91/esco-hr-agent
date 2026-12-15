"""`compose_answer`: the Hungarian answer and the run status (DESIGN 4.2, 8.3, 13; T-21).

The tables and every URI come from templates (`graph/render.py`). The model writes only the short
summary of a job profile, from numbered facts, and the code keeps the sentences it can verify
(`graph/facts.py`); about a candidate, and about the skills of a CV, it writes nothing.

The node is the one end of every route, so it never raises for a thin or odd state: what it cannot
explain ends in the general "not available" answer, never in an empty one. The order of the cases
is the order of their weight: a rejected input, then a fatal error, then the plan, then the result
of the search.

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
    InterviewPack,
    OccupationRef,
    RunStatus,
    Slot,
)
from esco_hr_agent.graph import messages, render
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.graph.facts import (
    build_facts,
    description_of,
    shown_texts,
    vet_summary,
)
from esco_hr_agent.graph.nodes import Node
from esco_hr_agent.graph.routers import COMPOSE_ANSWER, interview_cv_id
from esco_hr_agent.graph.state import AgentState
from esco_hr_agent.guards.constraints import hungarian_date
from esco_hr_agent.llm.base import LlmContextOverflow, LlmRequest, LlmUnavailable
from esco_hr_agent.llm.prompts import load_prompt, tagged
from esco_hr_agent.tools.calendars import DAY_NAMES, TIMEZONE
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
    kept: int = 0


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
        kept=summary.kept if summary else 0,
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

    `state` holds the occupation as the answer shows it, so a skill that the URI check left out is
    in no fact either.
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
    return _Summary(section, citations, vetted.dropped, vetted.kept_count)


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


def _matches(
    deps: Deps,
    state: AgentState,
    occupation: OccupationRef,
    candidates: list[CandidateAssessment],
) -> Composed:
    """The occupation, the order of two or more candidates, then one section a candidate."""
    checked = [render.vetted_candidate(deps.catalogue, candidate) for candidate in candidates]
    shown = [candidate for candidate, _ in checked]
    comparison = compare_candidates(
        [CandidateGap(cv_id=c.cv_id, alias=c.alias, gap=c.gap) for c in shown]
    )
    masked = state.get("masked_cvs", {})
    sections = [render.occupation_section(occupation)]
    if len(shown) >= 2:
        sections.append(render.comparison_section(shown, comparison))
    sections.extend(
        render.candidate_section(
            candidate, masked[candidate.cv_id].injection_lines if candidate.cv_id in masked else ()
        )
        for candidate in shown
    )
    left_out = sum(count for _, count in checked)
    answer = _sectioned(sections, comparison=comparison)
    return Composed(answer, _match_status(candidates), _notes(left_out))


def _cv_match(deps: Deps, state: AgentState) -> Composed:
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
    return _not_in_catalogue(deps, occupation) or _matches(deps, state, occupation, candidates)


def _skill_sections(
    deps: Deps, state: AgentState, candidates: list[CandidateAssessment]
) -> tuple[list[AnswerSection], int]:
    """One section a candidate, with the suggestions the catalogue knows, and the count left out."""
    masked = state.get("masked_cvs", {})
    sections: list[AnswerSection] = []
    left_out = 0
    for candidate in candidates:
        kept, dropped = render.vetted_suggestions(deps.catalogue, render.suggestions_of(candidate))
        injection = masked[candidate.cv_id].injection_lines if candidate.cv_id in masked else ()
        sections.append(render.cv_skills_section(candidate, kept, injection))
        left_out += dropped
    return sections, left_out


def _cv_skills(deps: Deps, state: AgentState) -> Composed:
    """The skills of each CV as suggestions; a template, no occupation, no coverage, no model."""
    if not state["request"].cv_ids:
        return _plain(messages.NEEDS_CV_SKILLS, "needs_input")
    candidates = state.get("candidates", [])
    if not candidates:
        return _plain(messages.GENERAL_UNAVAILABLE, "unavailable")
    sections, left_out = _skill_sections(deps, state, candidates)
    return Composed(_sectioned(sections), _match_status(candidates), _notes(left_out))


# --- the interview (a template, no model call) ----------------------------------------------------

_SEND_FAILURES = (
    messages.ERROR_NO_RECIPIENT,
    messages.ERROR_OUTBOX_BUSY,
    messages.ERROR_TIME_PASSED,
)


def _slot_row(slot: Slot) -> str:
    start, end = slot.start.astimezone(TIMEZONE), slot.end.astimezone(TIMEZONE)
    day = f"{hungarian_date(start.date())} ({DAY_NAMES[start.weekday()]})"
    names = ", ".join(slot.participants)
    return messages.slot_row(day, f"{start:%H:%M}", f"{end:%H:%M}", names)


def _questions_section(pack: InterviewPack) -> AnswerSection:
    lines = [messages.question_row(q.skill_label, q.question) for q in pack.questions]
    lines = lines or [messages.NO_QUESTIONS]
    if pack.fallback_reason is not None:
        lines.append(messages.template_questions_note(pack.fallback_reason))
    if pack.pending_count:
        lines.append(messages.pending_questions_note(pack.pending_count))
    return AnswerSection(title=messages.SECTION_QUESTIONS, text="\n".join(lines))


def _slots_section(pack: InterviewPack, has_candidate: bool) -> AnswerSection:
    if not pack.slots:
        text = messages.NO_COMMON_TIME
        text = f"{text} {messages.NO_DRAFT_WITHOUT_TIME}" if has_candidate else text
        return AnswerSection(title=messages.SECTION_SLOTS, text=text)
    text = "\n".join(_slot_row(slot) for slot in pack.slots)
    if not has_candidate:
        text = f"{text}\n{messages.NO_CV_NO_DRAFT}"
    return AnswerSection(title=messages.SECTION_SLOTS, text=text)


def _outcome(state: AgentState, pack: InterviewPack) -> tuple[AnswerSection, RunStatus]:
    """What happened to the letter after the decision of the user, and the status it gives."""
    approval = state.get("approval")
    if approval is None or pack.draft is None:
        return _invitation_section(messages.NOT_SENT), "unavailable"
    if approval.decision == "reject":
        return _invitation_section(messages.NOT_SENT), "done"
    receipt = state.get("sent")
    if receipt is not None:
        when = f"{receipt.sent_at.astimezone(TIMEZONE):%Y-%m-%d %H:%M}"
        return _invitation_section(messages.invitation_sent(receipt.outbox_id, when)), "done"
    failure = next((e.code for e in state.get("errors", []) if e.code in _SEND_FAILURES), None)
    if failure is None:
        return _invitation_section(messages.NOT_SENT), "unavailable"
    text, status = messages.error_text(failure)
    if failure == messages.ERROR_NO_RECIPIENT:
        letter = messages.titled(messages.SECTION_APPROVED_TEXT, _approved_text(state, pack))
        text = f"{text}\n\n{letter}"
    return _invitation_section(text), status


def _approved_text(state: AgentState, pack: InterviewPack) -> str:
    """The letter as the user approved it, to be copied when nobody could be written to."""
    approval = state.get("approval")
    edited = approval.edited_body if approval is not None else None
    return edited if edited is not None else (pack.draft.body if pack.draft else "")


def _invitation_section(text: str) -> AnswerSection:
    return AnswerSection(title=messages.SECTION_INVITATION, text=text)


def _unassessed(state: AgentState, cv_id: str) -> Composed | None:
    """The answer when the candidate of the interview could not be assessed; else `None`."""
    candidate = next((c for c in state.get("candidates", []) if c.cv_id == cv_id), None)
    if candidate is not None and candidate.status in ("ok", "partial"):
        return None
    if candidate is not None and candidate.status == "unreadable":
        return _plain(messages.CANDIDATE_UNREADABLE, "no_result")
    return _plain(messages.CANDIDATE_NOT_ASSESSED, "unavailable")


def _interview_sections(
    state: AgentState, occupation: OccupationRef, pack: InterviewPack, has_candidate: bool
) -> tuple[list[AnswerSection], RunStatus]:
    sections = [render.occupation_section(occupation)]
    if pack.day_confirmation:
        sections.append(AnswerSection(title=messages.SECTION_DAY, text=pack.day_confirmation))
    sections.append(_questions_section(pack))
    sections.append(_slots_section(pack, has_candidate))
    if pack.draft is None:
        return sections, "no_result" if has_candidate else "done"
    outcome, status = _outcome(state, pack)
    return [*sections, outcome], status


def _interview(deps: Deps, state: AgentState) -> Composed:
    """The questions, the day, the times and the fate of the letter, from the pack of the node."""
    request, plan = state["request"], state["plan"]
    if not plan.job_title and not request.session_occupation_uri:
        return _plain(messages.NEEDS_JOB_INTERVIEW, "needs_input")
    cv_id = interview_cv_id(state)
    if request.cv_ids and cv_id is None:
        return _plain(messages.ASK_WHO, "needs_input")
    unresolved = _unresolved(state)
    if unresolved is not None:
        return unresolved
    occupation, pack = state.get("selected_occupation"), state.get("interview")
    if occupation is None or pack is None:
        return _plain(messages.GENERAL_UNAVAILABLE, "unavailable")
    missing = _not_in_catalogue(deps, occupation)
    if missing is not None:
        return missing
    unassessed = _unassessed(state, cv_id) if cv_id is not None else None
    if unassessed is not None:
        return unassessed
    sections, status = _interview_sections(state, occupation, pack, cv_id is not None)
    return Composed(_sectioned(sections), status)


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
        return _cv_match(deps, state)
    if plan.intent == "cv_skills":
        return _cv_skills(deps, state)
    if plan.intent == "interview_prep":
        return _interview(deps, state)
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
