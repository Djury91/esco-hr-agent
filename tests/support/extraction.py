"""Helpers for the CV extraction tests (T-16): the fixture CV, scripted answers, prompt readers.

The fixture `cv_small.json` has 12 lines. Their roles are fixed here, and
`test_extraction.py::test_fixture_roles` checks them against the real guard code, so a change of
the guard or of the fixture shows up in one place.
"""

import json
import re
from pathlib import Path
from typing import Any, NamedTuple

from esco_hr_agent.domain import MaskedCv
from esco_hr_agent.extraction.extract import extract
from esco_hr_agent.extraction.schemas import ExtractionResult
from esco_hr_agent.guards.cv_lines import build_masked_cv
from esco_hr_agent.llm.base import LlmRequest
from esco_hr_agent.llm.mock import MockBackend, Script
from esco_hr_agent.llm.prompts import tagged
from support.llm import scripted_client

PROMPT = "extract_skills.v3"
MAX_ITEMS = 15

HEADERS = (1, 2, 7)
PLACEHOLDER = 5
INJECTION = 8
#: the lines a continuation call may carry: not a header, not a placeholder, not an injection
SENDABLE = (3, 4, 6, 9, 10, 11, 12)

_NUMBERED = re.compile(r"^(\d+)\| ", re.MULTILINE)


class Run(NamedTuple):
    """What `extract` returned, and what the mock backend was asked."""

    result: ExtractionResult
    requests: list[LlmRequest]


def cv_from_lines(lines: list[str], cv_id: str = "cv_test") -> MaskedCv:
    """A `MaskedCv` built by the real guard code, so that the marks are the real marks."""
    return build_masked_cv(cv_id, "\n".join(lines), {})


def cv_small() -> MaskedCv:
    """The 12-line synthetic CV of `tests/fixtures/cv_small.json`."""
    path = Path(__file__).resolve().parent.parent / "fixtures" / "cv_small.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return cv_from_lines(data["lines"], data["cv_id"])


def skill(line: int, hu: str, en: str) -> dict[str, Any]:
    """One item of a model answer."""
    return {"line": line, "hu_term": hu, "en_term": en}


def answer(*skills: dict[str, Any]) -> str:
    """A model answer as JSON text."""
    return json.dumps({"skills": list(skills)}, ensure_ascii=False)


def items(line: int, count: int, stem: str = "készség") -> list[dict[str, Any]]:
    """`count` distinct items on one line (distinct terms, so none is a duplicate)."""
    return [skill(line, f"{stem} {i}", f"{stem} en {i}") for i in range(1, count + 1)]


def full_answer(*parts: list[dict[str, Any]]) -> str:
    """An answer of exactly 15 items built from the given groups; the groups must add up to 15."""
    flat = [item for part in parts for item in part]
    assert len(flat) == MAX_ITEMS, f"a full answer has {MAX_ITEMS} items, not {len(flat)}"
    return answer(*flat)


async def run(cv: MaskedCv, script: Script) -> Run:
    """Run `extract` on a scripted mock; the script covers the prompt `extract_skills.v3`."""
    client, backend = scripted_client({PROMPT: script})
    return Run(await extract(cv, client), _requests(backend))


def _requests(backend: MockBackend) -> list[LlmRequest]:
    return backend.calls


def user_message(numbers: list[int] | tuple[int, ...], cv: MaskedCv) -> str:
    """The exact user message of a call that carries the lines `numbers` (AC-2, AC-6)."""
    body = "\n".join(f"{n}| {cv.lines[n]}" for n in numbers)
    return tagged("cv", "\n" + body + "\n")


def sent_numbers(request: LlmRequest) -> list[int]:
    """The line numbers that start a numbered line of the user message, in order."""
    return [int(found) for found in _NUMBERED.findall(request.user)]
