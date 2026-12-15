"""Helpers of the tests of the evaluation harness (T-40).

Nothing here reads or copies a text of the eval set: the questions of these tests are made up over
the mini ESCO catalogue (the cook) and are built with `model_construct`, because the real schema
only accepts the URIs of the real ESCO release. `ClientTransport` lets the blocking `ApiClient`
talk to the app of the API tests through its `TestClient`: the same code path as over a network,
without Docker. `Memory` and `tools_for` are the rest of an `EvalTools` that the tests replace.
"""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient
from support.assess import EXACT_S1, EXACT_S3, S1, S3, S6, CvCase, Item, case_of
from support.esco import COOK

from esco_hr_agent.config import Settings
from esco_hr_agent.evaluation.client import EvalClient
from esco_hr_agent.evaluation.questions import (
    AmbiguousGold,
    GoldSkill,
    InterviewGold,
    JobGold,
    MatchGold,
    Question,
    ScopeGold,
)
from esco_hr_agent.evaluation.records import Backend, QuestionResult
from esco_hr_agent.evaluation.runner import EvalTools, QuestionBackend
from esco_hr_agent.ui.client import ApiClient

BASE = "http://testserver"
MONDAY = date(2026, 12, 14)
THURSDAY = date(2026, 12, 17)
#: a message the mock plan reads as a job whose title is not in the text: the run asks which one
ASK_MESSAGE = "Valakit keresek a konyhára, aki ételeket készít"
#: the title is in the message: the occupation is taken without a question
MATCH_MESSAGE = "Szakácsot keresek az éttermembe"
#: an alternative label of S6: the search offers the skill, so the row waits for a human
OFFERED_S6: Item = (
    "A hozzávalókat reggelente én készítem elő",
    "alapanyagok előkészítése",
    "get ingredients ready",
)
NOT_OFFERED = "http://data.europa.eu/esco/occupation/not-in-the-mini-catalogue"
#: the `/ready` stack of a server whose extraction cache is off, as a measurement needs it
OFF: Mapping[str, Any] = {"extraction_cache": "off"}


class ClientTransport(httpx.BaseTransport):
    """Sends the requests of an `httpx.Client` through a Starlette `TestClient`; keeps them."""

    def __init__(self, client: TestClient) -> None:
        self._client = client
        self.requests: list[httpx.Request] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        headers = {k: v for k, v in request.headers.items() if k not in ("host", "content-length")}
        answer = self._client.request(
            request.method, request.url.raw_path.decode(), content=request.content, headers=headers
        )
        return httpx.Response(
            answer.status_code,
            headers={k: v for k, v in answer.headers.items() if k != "content-length"},
            content=answer.content,
        )

    def paths(self) -> list[tuple[str, str]]:
        return [(r.method, r.url.path) for r in self.requests]

    def bodies(self, path_end: str) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests if r.url.path.endswith(path_end)]


def api_over(client: TestClient) -> tuple[ApiClient, ClientTransport]:
    transport = ClientTransport(client)
    return ApiClient(BASE, transport=transport, sleep=lambda _s: None), transport


def eval_client(
    client: TestClient, skills: Sequence[GoldSkill] = ()
) -> tuple[EvalClient, ClientTransport]:
    api, transport = api_over(client)
    return EvalClient(api, skills, source="mock"), transport


# --- made-up questions over the mini catalogue ------------------------------------------------


def job_question(
    identifier: str = "A1", uris: Sequence[str] = (COOK,), message: str = ASK_MESSAGE
) -> Question:
    """A question of category A or B that asks for the cook (or for `uris`)."""
    category = identifier[0]
    gold: Any
    if category == "B":
        gold = AmbiguousGold.model_construct(occupation_uris=tuple(uris), job_title="szakács")
    else:
        gold = JobGold.model_construct(
            occupation_uris=tuple(uris),
            job_title="szakács",
            expect_exact=False,
            also_mentioned=None,
        )
    return Question.model_construct(
        id=identifier,
        category=category,
        intent="job_profile",
        message=message,
        cv_ids=(),
        gold=gold,
        note="teszt",
    )


def match_question(
    identifier: str, covered: Mapping[str, Sequence[str]], order: Sequence[Sequence[str]]
) -> Question:
    """A question of category D over the cook: `covered` by manifest id, the groups of `order`."""
    gold = MatchGold.model_construct(
        occupation_uris=(COOK,),
        job_title="szakács",
        covered_essential={cv: tuple(uris) for cv, uris in covered.items()},
        order=tuple(tuple(group) for group in order),
    )
    return Question.model_construct(
        id=identifier,
        category="D",
        intent="cv_match",
        message=MATCH_MESSAGE,
        cv_ids=tuple(covered),
        gold=gold,
        note="teszt",
    )


def interview_question(
    identifier: str = "E1", *, day: str = "csütörtök", week: str = "this"
) -> Question:
    gold = InterviewGold.model_construct(
        occupation_uris=(COOK,),
        job_title="szakács",
        day=day,
        part="délután",
        week=week,
        one_per_not_found=True,
        outbox_empty_until_approval=True,
    )
    return Question.model_construct(
        id=identifier,
        category="E",
        intent="interview_prep",
        message="Hívjuk be a jelöltet interjúra",
        cv_ids=("cv-alfa",),
        gold=gold,
        note="teszt",
    )


def scope_question(identifier: str = "F3") -> Question:
    return Question.model_construct(
        id=identifier,
        category="F",
        intent="out_of_scope",
        message="Mi a főváros?",
        cv_ids=(),
        gold=ScopeGold.model_construct(refusal=True, llm_calls=1),
        note="teszt",
    )


def gold_skill(cv_id: str, uri: str, line: int, *, exact: bool) -> GoldSkill:
    return GoldSkill.model_construct(
        cv_id=cv_id,
        uri=uri,
        label="készség",
        line=line,
        match="exact" if exact else "needs_confirmation",
    )


def kitchen_gold(alfa: CvCase, beta: CvCase) -> tuple[Question, list[GoldSkill]]:
    """A D question over two scripted CVs (see `kitchen_cvs`) and the evidence file of its gold."""
    question = match_question(
        "D1",
        {alfa.cv_id: (S1, S3, S6), beta.cv_id: (S1,)},
        [(alfa.cv_id,), (beta.cv_id,)],
    )
    skills = [
        gold_skill(alfa.cv_id, S1, alfa.line("Ételek"), exact=True),
        gold_skill(alfa.cv_id, S3, alfa.line("Konyhai eszközök"), exact=True),
        gold_skill(alfa.cv_id, S6, alfa.line("hozzávalókat"), exact=False),
        gold_skill(beta.cv_id, S1, beta.line("Ételek"), exact=True),
    ]
    return question, skills


def kitchen_cvs() -> tuple[CvCase, CvCase]:
    """`alfa` reads S1 and S3 exactly and offers S6 (it needs a confirmation); `beta` reads S1."""
    return (
        case_of("cv-alfa", "alfa", [EXACT_S1, EXACT_S3, OFFERED_S6]),
        case_of("cv-beta", "beta", [EXACT_S1]),
    )


# --- the tools of a run -----------------------------------------------------------------------


@dataclass
class Memory:
    """A host that reports what the test says; the guard reads it before every question."""

    free_gb: float | None = 8.0
    commit: float | None = 0.4

    @property
    def windows_free_gb(self) -> float | None:
        return self.free_gb

    @property
    def commit_fraction(self) -> float | None:
        return self.commit


def tools_for(
    backend: QuestionBackend,
    questions: Sequence[Question],
    *,
    profile: Callable[[], Mapping[str, Any]],
    today: date = MONDAY,
    host: Memory | None = None,
    lines: list[str] | None = None,
    stack: Mapping[str, Any] | None = OFF,
) -> EvalTools:
    """The tools of a run; the server's `/ready` stack says the extraction cache is off unless
    `stack` says otherwise (`None`: no server could be asked)."""
    emitted = lines if lines is not None else []
    return EvalTools(
        backend=backend,
        questions=tuple(questions),
        cvs={cv_id: f"önéletrajz {cv_id}" for q in questions for cv_id in q.cv_ids},
        profile=profile,
        host=lambda: host or Memory(),
        today=lambda: today,
        now=lambda: "2026-12-14T08:00:00+00:00",
        emit=emitted.append,
        stack=lambda: stack,
    )


def settings_for(tmp_path: Path, backend: Backend = "mock", **changes: Any) -> Settings:
    """Settings of a test: the mock, or the real model's (then a lock under `tmp_path` is taken)."""
    values: dict[str, Any] = {
        "llm_backend": "ollama" if backend == "ollama" else "mock",
        "app_mode": "normal" if backend == "ollama" else "test",
        "data_dir": tmp_path / "data",
        "state_dir": tmp_path / "state",
        "extraction_cache": "off",
    }
    return Settings(**{**values, **changes})


def fixed_profile(digest: str | None = None) -> Callable[[], dict[str, Any]]:
    """A hardware profile that never changes (its model digest, if any, is `digest`)."""
    return lambda: {"cpu": "test", "model": {"digest": digest}}


class Recorder:
    """A backend that answers nothing real: it notes which questions it was asked.

    A question named in `fail_on` raises its error once (an API that goes away), then answers.
    """

    def __init__(self, fail_on: Mapping[str, Exception] | None = None) -> None:
        self.asked: list[str] = []
        self._fail_on = dict(fail_on or {})

    def answer(self, question: Question, cvs: Mapping[str, str]) -> QuestionResult:
        self.asked.append(question.id)
        error = self._fail_on.pop(question.id, None)
        if error is not None:
            raise error
        return QuestionResult(
            question_id=question.id,
            category=question.category,
            source="mock",
            status="completed",
        )
