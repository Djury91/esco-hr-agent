"""The ready tools as LangChain tools (DESIGN 7, ADR-002).

Only a wrapper: the nodes keep calling the plain functions, and a tool gives what its function
gives. What a function gets from its surroundings (the catalogue, the search) is bound here from
`Deps`; it is not an input the caller can set.
"""

import binascii
from base64 import b64decode

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, ConfigDict, Field

from esco_hr_agent.esco.models import Kind
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.rag.state import RagResult
from esco_hr_agent.tools.compare import CandidateGap, compare_candidates
from esco_hr_agent.tools.cv_text import CvText, UnreadableDocument, read_cv_text
from esco_hr_agent.tools.esco_lookup import esco_lookup
from esco_hr_agent.tools.skill_gap import skill_gap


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


def langchain_tools(deps: Deps) -> list[BaseTool]:
    """`search_esco`, `esco_lookup`, `skill_gap`, `compare_candidates` and `extract_cv_text`,
    bound to `deps`."""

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
    ]
