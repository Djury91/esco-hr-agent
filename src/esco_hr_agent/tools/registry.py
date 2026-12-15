"""The ready tools as LangChain tools (DESIGN 7, ADR-002).

Only a wrapper: the nodes keep calling the plain functions, and a tool gives what its function
gives. What a function gets from its surroundings (the catalogue, the search) is bound here from
`Deps`; it is not an input the caller can set. That holds for the interview too: the calendars,
the outbox and the look-up of the address come from `Deps`, so a caller cannot name a file or an
address, and `send_invitation` raises `ApprovalRequired` without an approval of the very draft.
"""

import binascii
from base64 import b64decode
from datetime import date

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, ConfigDict, Field

from esco_hr_agent.domain import ApprovalDecision, InvitationDraft, Slot
from esco_hr_agent.esco.models import Kind
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.rag.state import RagResult
from esco_hr_agent.tools.compare import CandidateGap, compare_candidates
from esco_hr_agent.tools.cv_text import CvText, UnreadableDocument, read_cv_text
from esco_hr_agent.tools.esco_lookup import esco_lookup
from esco_hr_agent.tools.invitation import draft_invitation, send_invitation
from esco_hr_agent.tools.skill_gap import skill_gap
from esco_hr_agent.tools.slots import DayConstraint, Window, find_interview_slots


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _SearchInput(_Input):
    query: str = Field(description="The text to search for.")
    kind: Kind = Field(description="`occupation` or `skill`.")
    filter_uris: list[str] | None = Field(default=None, description="Only these concepts.")
    exact_terms: list[str] = Field(default_factory=list, description="Labels for the exact match.")
    en_query: str | None = Field(default=None, description="The English text for the English list.")


class _LookupInput(_Input):
    uri: str = Field(description="The ESCO URI of an occupation or a skill.")


class _GapInput(_Input):
    occupation_uri: str = Field(description="The ESCO URI of the occupation.")
    confirmed_uris: list[str] = Field(description="Skills with confirmed evidence.")
    pending_uris: list[str] = Field(description="Skills that wait for a decision.")


class _CvTextInput(_Input):
    content_base64: str = Field(description="The bytes of the PDF or text file, in base64.")


class _CompareInput(_Input):
    gaps: list[CandidateGap] = Field(description="The skill gap of every candidate.")


class _SlotsInput(_Input):
    window: Window = Field(description="The time range to search, with time zones.")
    duration_min: int = Field(default=60, description="The length of the interview in minutes.")
    buffer_min: int = Field(default=15, description="The free minutes kept around a busy band.")
    constraint: DayConstraint | None = Field(default=None, description="The wishes for the day.")
    holidays: list[date] | None = Field(default=None, description="Extra days off.")


class _DraftInput(_Input):
    draft_id: str = Field(description="The id of the draft: the request and the candidate.")
    cv_id: str | None = Field(description="The CV of the candidate; the address is read from it.")
    occupation_label: str = Field(description="The name of the position.")
    slot: Slot = Field(description="The time of the interview.")
    interviewers: list[str] = Field(description="The names of the interviewers.")
    location: str | None = Field(default=None, description="The place, if there is one.")


class _SendInput(_Input):
    draft: InvitationDraft = Field(description="The draft that was approved.")
    decision: ApprovalDecision | None = Field(description="The human decision on this draft.")


def langchain_tools(deps: Deps) -> list[BaseTool]:
    """The ESCO and CV tools and the three tools of the interview, bound to `deps`."""

    async def search(
        query: str,
        kind: Kind,
        filter_uris: list[str] | None = None,
        exact_terms: list[str] | None = None,
        en_query: str | None = None,
    ) -> RagResult:
        return await deps.search(
            query, kind, filter_uris, exact_terms=exact_terms or (), en_query=en_query
        )

    async def cv_text(content_base64: str) -> CvText:
        try:
            data = b64decode(content_base64, validate=True)
        except binascii.Error:
            raise UnreadableDocument("corrupt") from None
        return await read_cv_text(data, max_cv_chars=deps.settings.max_cv_chars)

    return [
        StructuredTool.from_function(
            coroutine=search,
            name="search_esco",
            description="Search the ESCO occupations or skills for a text (hybrid retrieval).",
            args_schema=_SearchInput,
        ),
        StructuredTool.from_function(
            func=lambda uri: esco_lookup(uri, deps.catalogue),
            name="esco_lookup",
            description="The ESCO record (labels, description, skills) of a URI.",
            args_schema=_LookupInput,
        ),
        StructuredTool.from_function(
            func=lambda occupation_uri, confirmed_uris, pending_uris: skill_gap(
                occupation_uri, confirmed_uris, pending_uris, deps.catalogue
            ),
            name="skill_gap",
            description="The skill gap of a candidate for an occupation, computed by code.",
            args_schema=_GapInput,
        ),
        StructuredTool.from_function(
            func=compare_candidates,
            name="compare_candidates",
            description="Rank the candidates by essential coverage; none if it cannot be done.",
            args_schema=_CompareInput,
        ),
        StructuredTool.from_function(
            coroutine=cv_text,
            name="extract_cv_text",
            description="The raw text of a CV file (text PDF, 2 MB, 5 pages, or UTF-8 text).",
            args_schema=_CvTextInput,
        ),
        StructuredTool.from_function(
            func=lambda window, duration_min=60, buffer_min=15, constraint=None, holidays=None: (
                find_interview_slots(
                    deps.calendars, window, duration_min, buffer_min, constraint, holidays
                )
            ),
            name="find_interview_slots",
            description="Up to three common free times of the interviewers' calendars.",
            args_schema=_SlotsInput,
        ),
        StructuredTool.from_function(
            func=lambda draft_id, cv_id, occupation_label, slot, interviewers, location=None: (
                draft_invitation(
                    draft_id=draft_id,
                    cv_id=cv_id,
                    occupation_label=occupation_label,
                    slot=slot,
                    interviewers=interviewers,
                    location=location,
                )
            ),
            name="draft_invitation",
            description="The invitation draft for one time, with a placeholder as the recipient.",
            args_schema=_DraftInput,
        ),
        StructuredTool.from_function(
            func=lambda draft, decision: send_invitation(
                draft, decision, deps.outbox, deps.contact_of
            ),
            name="send_invitation",
            description=(
                "Write the invitation to the outbox. Only with the approval of this very draft: "
                "without it the tool raises ApprovalRequired and nothing is written."
            ),
            args_schema=_SendInput,
        ),
    ]
