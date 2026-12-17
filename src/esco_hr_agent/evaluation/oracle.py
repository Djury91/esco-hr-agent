"""What a flawless reviewer answers, and the oracle backend that records exactly that (T-40).

`gold_choice` and `confirmation_items` are the two decisions the harness takes in place of a human
(DESIGN 11.3): the occupation of the clarification and the batch of the skill confirmations. Both
are plain code over the gold and are used by the API client and by the oracle alike.

`OracleClient` answers every question from the gold, with no API and no model, in the schema of the
raw results. The measuring code run over its results must give 100% (DESIGN 15.3, step 1): a lower
number means the measuring code or the gold is wrong. It is not a measurement of the system.
The oracle fills what the gold knows. The wish of the day of an interview (E) is a calendar fact
the measuring code counts from the day of the run, so the oracle records the gate only.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from esco_hr_agent.domain import candidate_alias
from esco_hr_agent.evaluation.questions import (
    CvSkillsGold,
    GoldSkill,
    InterviewGold,
    MatchGold,
    Question,
    ScopeGold,
)
from esco_hr_agent.evaluation.records import (
    Backend,
    Clarification,
    ConfirmationRecord,
    InterviewGate,
    Json,
    Offered,
    QuestionResult,
    before_confirmation,
)

_PLAN_PROMPT = "plan.v2"


def gold_choice(question: Question, offered: Sequence[str]) -> str | None:
    """The first offered occupation that the gold accepts; `None` if the gold is not offered."""
    accepted = set(question.gold_uris)
    return next((uri for uri in offered if uri in accepted), None)


def _line_of(skills: Sequence[GoldSkill]) -> dict[tuple[str, str], int]:
    return {(skill.cv_id, skill.uri): skill.line for skill in skills}


def _covered(question: Question, manifest_id: str) -> frozenset[str]:
    gold = question.gold
    return (
        frozenset(gold.covered_essential.get(manifest_id, ()))
        if isinstance(gold, MatchGold)
        else frozenset()
    )


def confirmation_items(
    question: Question,
    candidates: Mapping[str, Mapping[str, Any]],
    manifest_ids: Mapping[str, str],
    skills: Sequence[GoldSkill],
) -> tuple[list[Json], list[str]]:
    """One decision for every pending row of every CV: `has` if the gold covers the skill, else
    `has_not`. `candidates` and `manifest_ids` are keyed by the CV id of the API.

    A `has` needs the line that shows the skill (the evidence file of the gold). A gold skill
    without a line cannot be confirmed: it gets `has_not` and is returned in the second list.
    """
    lines = _line_of(skills)
    items: list[Json] = []
    without_line: list[str] = []
    for api_id, candidate in candidates.items():
        manifest_id = manifest_ids[api_id]
        covered = _covered(question, manifest_id)
        for row in candidate.get("rows") or ():
            if row.get("state") != "pending":
                continue
            uri = str(row["uri"])
            line = lines.get((manifest_id, uri)) if uri in covered else None
            if uri in covered and line is None:
                without_line.append(f"{manifest_id}: {uri}")
            items.append(
                {
                    "cv_id": api_id,
                    "skill_uri": uri,
                    "decision": "has" if line is not None else "has_not",
                    "line": line,
                }
            )
    return items, without_line


# --- the oracle backend ---------------------------------------------------------------------------


def _rank_rows(question: Question, aliases: Mapping[str, str]) -> list[Json] | None:
    """The comparison of the gold order: rank by group, `tied` for a group of more than one."""
    gold = question.gold
    if not isinstance(gold, MatchGold):
        return None
    rows: list[Json] = []
    rank = 1
    for group in gold.order:
        for cv_id in group:
            rows.append(
                {
                    "cv_id": cv_id,
                    "alias": aliases[cv_id],
                    "coverage": None,
                    "rank": rank,
                    "tied": len(group) > 1,
                }
            )
        rank += len(group)
    return rows


def _skill_row(skill: GoldSkill, state: str, origin: str | None) -> Json:
    return {
        "uri": skill.uri,
        "label": skill.label,
        "lang": "hu",
        "required": True,
        "state": state,
        "origin": origin,
        "evidence_lines": [skill.line],
        "question": None,
    }


def _candidate(cv_id: str, alias: str, rows: list[Json], suggested: list[Json]) -> Json:
    matched = [row["uri"] for row in rows if row["state"] == "confirmed"]
    pending = [row["uri"] for row in rows if row["state"] == "pending"]
    return {
        "cv_id": cv_id,
        "alias": alias,
        "status": "ok",
        "unread_lines": [],
        "drops": {},
        "rows": rows,
        "gap": {
            "essential_matched": matched,
            "essential_pending": pending,
            "essential_not_found": [],
            "optional_matched": [],
            "optional_pending": [],
            "optional_not_found": [],
            "unknown_skills": [],
            "essential_coverage": None,
        }
        if rows
        else None,
        "suggested": suggested,
        "unmatched": [],
    }


class OracleClient:
    """The backend that answers from the gold; `source` marks its results as no measurement."""

    source: Backend = "oracle"

    def __init__(self, skills: Sequence[GoldSkill]) -> None:
        self._skills = tuple(skills)

    def answer(self, question: Question, cvs: Mapping[str, str]) -> QuestionResult:
        """The result of the question as if the system and the reviewer were both flawless."""
        del cvs
        base = QuestionResult(
            question_id=question.id,
            category=question.category,
            source=self.source,
            status="completed",
            plan=self._plan(question),
            cv_map={cv_id: cv_id for cv_id in question.cv_ids},
        )
        return self._by_gold(question, base)

    def _plan(self, question: Question) -> Json:
        title = getattr(question.gold, "job_title", None)
        return {
            "intent": question.intent,
            "job_title": title,
            "target_candidate": None,
            "constraints": None,
            "subtasks": [],
            "source": "oracle",
        }

    def _by_gold(self, question: Question, base: QuestionResult) -> QuestionResult:
        gold = question.gold
        if isinstance(gold, ScopeGold):
            calls = [{"node": "plan", "prompt_name": _PLAN_PROMPT} for _ in range(gold.llm_calls)]
            return base.model_copy(update={"llm_calls": calls})
        if isinstance(gold, CvSkillsGold):
            return self._cv_skills(question, base)
        update: dict[str, Any] = self._occupation(question)
        if isinstance(gold, MatchGold):
            update.update(self._match(question))
        if isinstance(gold, InterviewGold):
            # the route of the design: a pause at the approval only with a CV (DESIGN 4.2)
            update["interview_gate"] = InterviewGate(
                paused_at_approval=bool(question.cv_ids), outbox_added_before_approval=0
            )
        return base.model_copy(update=update)

    def _occupation(self, question: Question) -> dict[str, Any]:
        offered = [Offered(uri=uri, label=uri) for uri in question.gold_uris]
        choice = gold_choice(question, [item.uri for item in offered])
        clarification = Clarification(asked=True, offered=offered, choice=choice, solvable=True)
        return {"clarification": clarification, "selected_occupation_uri": choice}

    def _gold_of(self, cv_id: str) -> list[GoldSkill]:
        return [skill for skill in self._skills if skill.cv_id == cv_id]

    def _cv_skills(self, question: Question, base: QuestionResult) -> QuestionResult:
        (cv_id,) = question.cv_ids
        suggested = [
            {
                "uri": skill.uri,
                "label": skill.label,
                "lang": "hu",
                "lines": [skill.line],
                "exact": skill.match == "exact",
            }
            for skill in self._gold_of(cv_id)
        ]
        candidate = _candidate(cv_id, candidate_alias(0), [], suggested)
        before = {cv_id: before_confirmation(question, cv_id, candidate, self._skills)}
        return base.model_copy(update={"candidates": [candidate], "before_confirmation": before})

    def _match(self, question: Question) -> dict[str, Any]:
        aliases = {cv_id: candidate_alias(i) for i, cv_id in enumerate(question.cv_ids)}
        before_rows = {
            cv_id: self._rows(question, cv_id, confirmed=False) for cv_id in question.cv_ids
        }
        before = {
            cv_id: _candidate(cv_id, aliases[cv_id], rows, [])
            for cv_id, rows in before_rows.items()
        }
        items, without_line = confirmation_items(
            question, before, {cv_id: cv_id for cv_id in before}, self._skills
        )
        after = [
            _candidate(cv_id, aliases[cv_id], self._rows(question, cv_id, confirmed=True), [])
            for cv_id in question.cv_ids
        ]
        confirmation = ConfirmationRecord(
            occupation_uri=question.gold_uris[0],
            items=items,
            gold_without_line=without_line,
            rejected=[],
            candidates=after,
            comparison=_rank_rows(question, aliases),
            warnings=[],
        )
        return {
            "candidates": list(before.values()),
            "before_confirmation": {
                cv_id: before_confirmation(question, cv_id, candidate, self._skills)
                for cv_id, candidate in before.items()
            },
            "confirmation": confirmation,
        }

    def _rows(self, question: Question, cv_id: str, *, confirmed: bool) -> list[Json]:
        covered = _covered(question, cv_id)
        rows: list[Json] = []
        for skill in self._gold_of(cv_id):
            if skill.uri not in covered:
                continue
            if skill.match == "exact":
                rows.append(_skill_row(skill, "confirmed", "exact"))
            elif confirmed:
                rows.append(_skill_row(skill, "confirmed", "user"))
            else:
                rows.append(_skill_row(skill, "pending", None))
        return rows
