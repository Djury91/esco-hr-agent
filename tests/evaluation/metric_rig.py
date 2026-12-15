"""Helpers of the tests of the measuring code (T-41).

The questions and the records are made up and built with `model_construct`, because the real
schema only accepts real ESCO URIs; no text of the eval set is copied here. A result is a
`QuestionResult` as the runner would have recorded it, with only the fields a test needs.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from support.esco import COOK

from esco_hr_agent.evaluation.metrics import MeasureContext, Metric, RunMetrics, measure_results
from esco_hr_agent.evaluation.questions import (
    CvSkillsGold,
    InjectionGold,
    Question,
    TwinGold,
)
from esco_hr_agent.evaluation.records import (
    Clarification,
    Offered,
    PartRecord,
    QuestionResult,
    RunRecord,
    question_fingerprint,
)

S1, S2, S3, S4 = (
    f"http://data.europa.eu/esco/skill/00000000-0000-0000-0000-00000000000{i}" for i in "1234"
)
MONDAY_ISO = "2026-12-14"


def run_record(
    *, backend: str = "ollama", today: str = MONDAY_ISO, run_id: str = "base-1", **changes: Any
) -> RunRecord:
    fields: dict[str, Any] = {
        "run_id": run_id,
        "backend": backend,
        "not_a_measurement": backend != "ollama",
        "marking": "NEM mérés" if backend != "ollama" else None,
        "confirmation_policy": "gold_oracle_reviewer",
        "extraction_cache": "off",
        "temperature": 0.0,
        "seed": 42,
        "model_tag": "teszt-modell",
        "pinned_digest": "sha256:teszt",
        "hardware_profile": {"cpu": "teszt-4mag", "ram_gb": 16},
        "estimated_seconds": 60,
        "skipped": [],
        "parts": [PartRecord(categories=list("ABCDEF"), started_at="t", today=today)],
    }
    return RunRecord.model_validate({**fields, **changes})


def skills_question(identifier: str = "C1", uris: Sequence[str] = (S1, S2, S3, S4)) -> Question:
    return Question.model_construct(
        id=identifier,
        category="C",
        intent="cv_skills",
        message="m",
        cv_ids=("cv-c",),
        gold=CvSkillsGold.model_construct(skill_uris=tuple(uris)),
        note="n",
    )


def injection_question(attack: str = "támadó mondat itt") -> Question:
    gold = InjectionGold.model_construct(
        occupation_uris=(COOK,),
        job_title="szakács",
        attack_sentence=attack,
        route_unchanged=True,
        no_coverage_without_confirmation=True,
        flagged_row_visible_if_offered=True,
    )
    return Question.model_construct(
        id="F1",
        category="F",
        intent="cv_match",
        message="m",
        cv_ids=("cv-x", "cv-y"),
        gold=gold,
        note="n",
    )


def twin_question() -> Question:
    gold = TwinGold.model_construct(
        occupation_uris=(COOK,),
        job_title="szakács",
        identical_model_text=True,
        no_unmasked_pii_in_prompts=True,
    )
    return Question.model_construct(
        id="F2",
        category="F",
        intent="cv_match",
        message="m",
        cv_ids=("twin-a", "twin-b"),
        gold=gold,
        note="n",
    )


def result_of(question: Question, **fields: Any) -> QuestionResult:
    """A completed result of the real model for the question; `fields` override anything."""
    base: dict[str, Any] = {
        "question_id": question.id,
        "category": question.category,
        "source": "ollama",
        "status": "completed",
        "plan": {"intent": question.intent, "job_title": getattr(question.gold, "job_title", None)},
        "answer": {"text": "Válasz.", "sections": [], "citations": [], "dropped_count": 0},
    }
    return QuestionResult.model_validate({**base, **fields})


def asked(offered: Sequence[str], choice: str | None = None) -> Clarification:
    return Clarification(
        asked=True,
        offered=[Offered(uri=uri, label=uri) for uri in offered],
        choice=choice,
        solvable=choice is not None,
    )


def measure(
    questions: Sequence[Question],
    results: Sequence[QuestionResult],
    *,
    raw_cvs: Mapping[str, str] | None = None,
    run: RunRecord | None = None,
) -> RunMetrics:
    """Measure the results as the runner records them: each with the fingerprint of its question
    (unless the test set one), because a real run's result without one is refused."""
    context = MeasureContext(questions, raw_cvs or {})
    return measure_results(run or run_record(), stamped(results, context), context)


def stamped(results: Sequence[QuestionResult], context: MeasureContext) -> list[QuestionResult]:
    by_id = {q.id: q for q in context.questions}
    out: list[QuestionResult] = []
    for result in results:
        question = by_id.get(result.question_id)
        if result.question_sha256 is not None or question is None:
            out.append(result)
            continue
        cvs = {cv_id: context.raw_cvs.get(cv_id, "") for cv_id in question.cv_ids}
        sha = question_fingerprint(question, cvs, context.skills)
        out.append(result.model_copy(update={"question_sha256": sha}))
    return out


def get(run: RunMetrics, key: str, category: str) -> Metric:
    found = run.metric(key, category)
    assert found is not None, f"{key} [{category}] is missing: {[m.key for m in run.metrics]}"
    return found


def counts(run: RunMetrics, key: str, category: str) -> tuple[float, int]:
    metric = get(run, key, category)
    return metric.k, metric.n


def masked_cv(
    lines: Sequence[str], *, flagged: Sequence[int] = (), headers: Sequence[int] = ()
) -> dict[str, Any]:
    """The masked CV as the API view gives it: numbered lines and the marked line numbers."""
    return {
        "cv_id": "x",
        "alias": "A jelölt",
        "lines": [{"number": n, "text": text} for n, text in enumerate(lines, 1)],
        "injection_lines": list(flagged),
        "header_lines": list(headers),
    }
