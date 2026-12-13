"""`select_occupation`: fix the occupation, or ask the user (DESIGN 4.2, 4.3; T-06 AC-2 to 18).

The occupation is taken without a question only when the search was `exact`, the user did not
press "módosítom" (`reselect`) and the job title the model named is in the user's message
(STATUS Q96). In every other case the run stops with an `interrupt` and offers the (at most
five) hits of the search; the answer must be one of them or "none".

An invalid answer must leave the run paused (AC-3). Raising after `interrupt()` has returned
would not: LangGraph 1.3.3 stores the resume value first and replays it on the next resume, so
the bad value would come back every time. The check therefore runs inside `interrupt()`, as the
`response_schema` of the question; a value that fails it is never replayed, and the node turns the
Pydantic error into an `InvalidResumeValue`. The refused value does stay in the checkpoint until the
next resume overwrites it, so the API checks the value before it resumes the run (T-23). Everything
before `interrupt()` is cheap and free of side effects, because the node starts again from its
first line on resume (S2).
"""

import re
from typing import Any, Self

from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from esco_hr_agent.domain import Clarification, OccupationOption, OccupationRef
from esco_hr_agent.esco.catalogue import Catalogue, UnknownUri
from esco_hr_agent.graph import messages
from esco_hr_agent.graph.deps import Deps
from esco_hr_agent.graph.job_title import job_title_in_text
from esco_hr_agent.graph.nodes import Node
from esco_hr_agent.graph.routers import SELECT_OCCUPATION
from esco_hr_agent.graph.state import AgentState
from esco_hr_agent.rag.state import RagHit, RagResult
from esco_hr_agent.trace import traced

OCCUPATION_CHOICE = "occupation_choice"
NONE_CHOICE = "none"
ESCO_PORTAL = "https://esco.ec.europa.eu/hu/classification/occupation?uri="

_BOUNDARY = re.compile(r"[.!?]+(?=\s)")
_ABBREVIATIONS = frozenset({"pl", "stb", "ún", "kb", "ill", "vö", "ld", "dr", "nr", "kül", "ált"})


class InvalidResumeValue(ValueError):  # noqa: N818 - the name is fixed by the card
    """The value that resumed the run is not one of the offered answers.

    `field` names the part of the value and `reason` the rule it broke. The message never holds
    the value itself. The API maps this to a 422 and the run stays paused (DESIGN 4.3, 13).
    """

    def __init__(self, field: str, reason: str) -> None:
        super().__init__(f"invalid resume value: {field} ({reason})")
        self.field = field
        self.reason = reason


def check_choice(choice: str, offered: frozenset[str]) -> str:
    """`choice` if it is an offered URI or `none`; else raise `InvalidResumeValue`."""
    if choice == NONE_CHOICE or choice in offered:
        return choice
    raise InvalidResumeValue("choice", "not_offered")


class _ChoiceResume(BaseModel):
    """The shape of the resume value: `{"choice": "<uri>"}` and nothing else."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)

    choice: str


def _resume_model(offered: frozenset[str]) -> type[_ChoiceResume]:
    """The resume schema of one question: the shape, and a choice from `offered`."""

    class OfferedChoice(_ChoiceResume):
        @model_validator(mode="after")
        def _is_offered(self) -> Self:
            check_choice(self.choice, offered)
            return self

    return OfferedChoice


def _invalid_resume(error: ValidationError) -> InvalidResumeValue:
    """The first problem of a refused resume value as an `InvalidResumeValue`."""
    first = error.errors(include_url=False, include_input=False)[0]
    cause = first.get("ctx", {}).get("error")
    if isinstance(cause, InvalidResumeValue):
        return cause
    return InvalidResumeValue(str(first["loc"][0]) if first["loc"] else "resume", first["type"])


def first_sentence(description: str) -> str:
    """The first sentence of a description, on one line; the whole text if it has no full stop.

    A full stop after an abbreviation ("pl.", "stb.") or before a lower case letter does not end
    the sentence.
    """
    text = " ".join(description.split())
    for boundary in _BOUNDARY.finditer(text):
        if _ends_sentence(text, boundary):
            return text[: boundary.end()]
    return text


def _ends_sentence(text: str, boundary: re.Match[str]) -> bool:
    word = text[text.rfind(" ", 0, boundary.start()) + 1 : boundary.start()].casefold()
    if boundary.group() == "." and word in _ABBREVIATIONS:
        return False
    return not text[boundary.end() :].lstrip()[:1].islower()


def _occupation_ref(catalogue: Catalogue, uri: str) -> OccupationRef:
    """The chosen occupation with its skill URIs, from the catalogue; `UnknownUri` if not one."""
    record = catalogue.get_occupation(uri)
    skills = catalogue.skills_of(uri)
    label, language = catalogue.display_name(uri)
    return OccupationRef(
        uri=uri,
        label=label,
        lang=language,
        isco_code=record.isco_code or "",
        essential_skills=skills.essential,
        optional_skills=skills.optional,
    )


def _option(catalogue: Catalogue, hit: RagHit) -> OccupationOption:
    record = catalogue.get_occupation(hit.uri)
    description = record.description.hu or record.description.en or ""
    return OccupationOption(
        uri=hit.uri,
        label=hit.label,
        lang=hit.lang,
        isco_code=record.isco_code or "",
        summary=first_sentence(description),
    )


def _payload(options: tuple[OccupationOption, ...]) -> dict[str, Any]:
    """The question as plain, JSON-serialisable data."""
    return {
        "type": OCCUPATION_CHOICE,
        "question": messages.CHOICE_QUESTION,
        "options": [
            {**option.model_dump(), "esco_link": f"{ESCO_PORTAL}{option.uri}"} for option in options
        ],
        "allow_none": True,
    }


def _usable(result: RagResult | None) -> RagResult:
    if result is None or result.verdict == "insufficient" or not result.hits:
        raise ValueError("select_occupation needs a search with hits or the choice of the session")
    return result


def _is_certain(state: AgentState, result: RagResult) -> bool:
    """An exact match nobody asked to revisit, for a title that is really in the message."""
    if state["request"].reselect or result.verdict != "exact":
        return False
    if result.exact_label is None or result.hits[0].label != result.exact_label:
        return False
    title = state["plan"].job_title
    return title is None or job_title_in_text(title, state["masked_message"])


def make_select_occupation(deps: Deps) -> Node:
    """The node, with the catalogue of `deps`."""

    def from_session(uri: str) -> dict[str, Any]:
        try:
            return {"selected_occupation": _occupation_ref(deps.catalogue, uri)}
        except UnknownUri:
            error = messages.fatal_error(
                messages.ERROR_UNKNOWN_SESSION_OCCUPATION, SELECT_OCCUPATION
            )
            return {"errors": [error]}

    def ask(result: RagResult) -> dict[str, Any]:
        options = tuple(_option(deps.catalogue, hit) for hit in result.hits)
        offered = frozenset(option.uri for option in options)
        try:
            answer = interrupt(_payload(options), response_schema=_resume_model(offered))
        except ValidationError as error:
            raise _invalid_resume(error) from None
        chosen = (
            None if answer.choice == NONE_CHOICE else _occupation_ref(deps.catalogue, answer.choice)
        )
        question = Clarification(
            question=messages.CHOICE_QUESTION, options=options, choice=answer.choice
        )
        return {"selected_occupation": chosen, "clarification": question}

    @traced(SELECT_OCCUPATION)
    async def select_occupation(state: AgentState) -> dict[str, Any]:
        request = state["request"]
        result = state.get("occupation_rag")
        if result is None and request.session_occupation_uri is not None and not request.reselect:
            return from_session(request.session_occupation_uri)
        usable = _usable(result)
        if _is_certain(state, usable):
            return {"selected_occupation": _occupation_ref(deps.catalogue, usable.hits[0].uri)}
        return ask(usable)

    return select_occupation
