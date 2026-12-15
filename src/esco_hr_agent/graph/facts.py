"""The numbered facts of the summary and the check of what the model wrote from them (T-21).

`build_facts` is the one place where the facts are made, in code, from the state and the
catalogue: nothing of the user's message or of a CV is in them. The model gets the numbers and the
texts, never a URI; a fact keeps its URI here so that the answer can name its source.

The facts are about the occupation only. The check compares the numbers of a sentence with the
facts it cites; it cannot tell whose number it is. On a real model 6 of 27 kept sentences about
candidates were false (`spikes/summary-prompt`), so the model writes about no candidate at all.

`vet_summary` keeps the sentences that the facts support (`guards/citations.py`) and adds the two
rules of the card: a sentence with a link is dropped, and so is the last sentence of a reply that
was cut off at the token limit, even if it looks whole. Links are found before the text is split:
the dots of an address look like sentence ends, and its tail would stay as a sentence. A dropped
sentence is only counted: its text is not kept, so it cannot reach the answer, the state or a log.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import islice
from typing import Final

from esco_hr_agent.domain import OccupationRef
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.graph import messages
from esco_hr_agent.graph.state import AgentState
from esco_hr_agent.guards.characters import latin_look_alikes, plain_form, without_hidden
from esco_hr_agent.guards.citations import (
    DropReason,
    check_summary,
    cited_numbers,
    notice,
    split_sentences,
)
from esco_hr_agent.llm.prompts import tagged

MAX_FACTS: Final = 12
URI_IN_SUMMARY: Final = "uri_in_summary"
_DESCRIPTION_LIMIT: Final = 300
#: stands for a link in the split text; a sentence that holds it is dropped
_LINK_MARK: Final = "://"
_TOKEN: Final = re.compile(r"\S+")
#: an address in one run of characters: a scheme, `www.`, an e-mail, a domain, a path on a host
#: (not `ASP.NET`, `szakács/séf` or `Kft./Bt.`)
_LINK: Final = re.compile(r"://|www\.|\w@\w|\w\.(?:com|eu|hu|info|org)(?!\w)|\w\.[^\W\d_]{2,}/\w")
_CLOSING: Final = ".,;:!?)"


@dataclass(frozen=True, slots=True)
class Fact:
    """One numbered fact: the text the model reads and the ESCO item it is about, if any."""

    text: str
    uri: str | None = None


# --- the facts ------------------------------------------------------------------------------------


def description_of(catalogue: Catalogue, uri: str) -> str:
    """The description of an occupation on one line; Hungarian, else English, else empty."""
    description = catalogue.get_occupation(uri).description
    return " ".join((description.hu or description.en or "").split())


def _first_sentences(text: str, limit: int) -> str:
    """Whole sentences from the start of `text` while they fit in `limit` characters.

    The first one stays even if it is longer (79 of 3039 occupations, 611 characters at most):
    without it the model has nothing to say what the occupation does and makes it up.
    """
    chosen: list[str] = []
    length = 0
    for sentence in split_sentences(text):
        grown = length + len(sentence) + (1 if chosen else 0)
        if chosen and grown > limit:
            break
        chosen.append(sentence)
        length = grown
    return " ".join(chosen)


def _profile_facts(catalogue: Catalogue, occupation: OccupationRef) -> list[Fact]:
    """The occupation, its description, the two counts, then the essential skills one by one."""
    uri = occupation.uri
    facts = [Fact(messages.fact_occupation(occupation.label, occupation.isco_code), uri)]
    description = _first_sentences(description_of(catalogue, uri), _DESCRIPTION_LIMIT)
    if description:
        facts.append(Fact(messages.fact_description(description), uri))
    facts.append(Fact(messages.fact_essential_count(len(occupation.essential_skills)), uri))
    facts.append(Fact(messages.fact_optional_count(len(occupation.optional_skills)), uri))
    facts.extend(
        Fact(messages.fact_essential_skill(catalogue.display_name(skill)[0]), skill)
        for skill in occupation.essential_skills
    )
    return facts


def build_facts(state: AgentState, catalogue: Catalogue) -> dict[int, Fact]:
    """The facts of the run as `{number: fact}`, at most `MAX_FACTS`; empty when there is none."""
    plan, occupation = state.get("plan"), state.get("selected_occupation")
    if plan is None or plan.intent != "job_profile" or occupation is None:
        return {}
    return dict(enumerate(islice(_profile_facts(catalogue, occupation), MAX_FACTS), start=1))


def shown_texts(facts: Mapping[int, Fact]) -> dict[int, str]:
    """The texts as the model reads them: `tagged` may change characters, and the checker must
    get exactly the changed text."""
    return {
        number: tagged("fact", fact.text).removeprefix("<fact>").removesuffix("</fact>")
        for number, fact in facts.items()
    }


# --- the check of the summary ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Vetted:
    """What stays of a summary: the kept sentences, the numbers they cite, and why others went."""

    kept_text: str
    cited: tuple[int, ...]
    dropped: tuple[str, ...]
    notice: str
    #: how many sentences stayed (with `dropped`, the drop rate per reason; STATUS Q142)
    kept_count: int = 0


def _marked(token: re.Match[str]) -> str:
    """The mark and the closing punctuation instead of a link, any other token as it is."""
    read = "".join(map(plain_form, without_hidden(token[0])))
    if _LINK.search(latin_look_alikes(read).casefold()) is None:
        return token[0]
    return _LINK_MARK + read[len(read.rstrip(_CLOSING)) :]


def vet_summary(text: str, truncated: bool, facts: Mapping[int, str]) -> Vetted:
    """Keep the sentences of `text` that the shown `facts` support; count and name the others."""
    sentences = split_sentences(_TOKEN.sub(_marked, text))
    reasons: list[str] = []
    if truncated and sentences:
        reasons.append(DropReason.TRUNCATED.value)
        sentences = sentences[:-1]
    plain = [sentence for sentence in sentences if _LINK_MARK not in sentence]
    reasons.extend([URI_IN_SUMMARY] * (len(sentences) - len(plain)))
    checked = check_summary("\n".join(plain), facts)
    reasons.extend(drop.reason.value for drop in checked.dropped)
    return Vetted(
        kept_text=checked.kept_text,
        cited=cited_numbers(checked.kept),
        dropped=tuple(reasons),
        notice=notice(checked.kept, reasons),
        kept_count=len(checked.kept),
    )
