"""Helpers of the T-32 question tests: skills, rows, and a mock that answers by skill name.

The model is given numbers, not URIs (DESIGN 8.1), so a test cannot know the number of a skill
without reading the prompt. `answer_by_name` therefore reads the number of every skill from the
prompt that was sent (the line of a skill starts with its number: "1. Főzés") and builds the
reply from it. The tests do not depend on the order in which the code numbers the skills.
"""

import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence

from esco_hr_agent.domain import SkillRow
from esco_hr_agent.llm.base import LlmRequest
from esco_hr_agent.llm.mock import MockBackend, Script
from esco_hr_agent.tools.questions import AskedSkill
from support.llm import ScriptedLlm, scripted_client

PROMPT = "interview_questions.v1"
SKILL_URI = "http://data.europa.eu/esco/skill/t32-{:04d}"
OCCUPATION_LABEL = "Pék"
MAX_ASKED = 5


def asked_skills(*labels: str) -> tuple[AskedSkill, ...]:
    """Skills with invented URIs `t32-0001`, `t32-0002`, ... in the order of the labels."""
    return tuple(
        AskedSkill(uri=SKILL_URI.format(number), label=label)
        for number, label in enumerate(labels, start=1)
    )


def row(
    number: int,
    label: str,
    state: str = "not_found",
    *,
    required: bool = True,
) -> SkillRow:
    """A skill row of a CV assessment; `state` is `confirmed`, `pending` or `not_found`."""
    return SkillRow.model_validate(
        {
            "uri": SKILL_URI.format(number),
            "label": label,
            "lang": "hu",
            "required": required,
            "state": state,
            "origin": "exact" if state == "confirmed" else None,
        }
    )


def reply_json(items: Iterable[tuple[int, str]]) -> str:
    """The model answer `{"questions": [{"n": ..., "question": ...}]}`."""
    return json.dumps(
        {"questions": [{"n": number, "question": text} for number, text in items]},
        ensure_ascii=False,
    )


def numbers_in_prompt(request: LlmRequest, labels: Iterable[str]) -> dict[str, int]:
    """The number the prompt gives to each skill; labels that are not in the prompt are left out."""
    text = request.user
    found: dict[str, int] = {}
    for label in labels:
        at = text.find(label)
        if at < 0:
            continue
        before = re.findall(r"\d+", text[max(0, at - 12) : at])
        assert before, f"no number in front of {label!r} in the prompt: {text!r}"
        found[label] = int(before[-1])
    return found


def asked_labels(request: LlmRequest, labels: Iterable[str]) -> set[str]:
    """Which of the labels the prompt of this request asks about."""
    return set(numbers_in_prompt(request, labels))


def answer_by_name(
    per_label: Mapping[str, str | Sequence[str]],
    extra: Sequence[tuple[int, str]] = (),
) -> Callable[[LlmRequest], str]:
    """A script that answers every call with the given question(s) for each skill it was asked.

    A label that the prompt does not contain gets no question (the model was not asked).
    `extra` are `(n, question)` pairs added as they are, for numbers the test chose itself.
    """

    def script(request: LlmRequest) -> str:
        numbers = numbers_in_prompt(request, per_label)
        items: list[tuple[int, str]] = []
        for label, texts in per_label.items():
            if label not in numbers:
                continue
            for text in [texts] if isinstance(texts, str) else texts:
                items.append((numbers[label], text))
        return reply_json([*items, *extra])

    return script


def fixed_items(items: Sequence[tuple[int, str]]) -> Callable[[LlmRequest], str]:
    """A script that answers every call (a repair call too) with the same items."""
    return lambda _request: reply_json(items)


def llm_with(script: Script) -> ScriptedLlm:
    """A client on a mock that answers the question prompt from `script`."""
    return scripted_client({PROMPT: script})


def question_calls(backend: MockBackend) -> list[LlmRequest]:
    """The requests of the question prompt (a repair call has the same name)."""
    return [call for call in backend.calls if call.prompt_name == PROMPT]


def whole_prompt(request: LlmRequest) -> str:
    """Everything that was sent to the model in this request."""
    return "\n".join(message["content"] for message in request.messages())


def shown_anywhere(result: object) -> str:
    """Every text the result can show: its repr (pydantic and dataclass reprs list all fields)."""
    return repr(result)
