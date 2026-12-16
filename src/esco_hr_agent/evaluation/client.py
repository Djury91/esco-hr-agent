"""The client of the evaluation: the questions go through the API, as they do from the UI (T-40).

`EvalClient` uses the same `ApiClient` as the page and the load test: a session, the upload of the
CVs, one message, the answer of the clarification, one batch of confirmations, and the reads
(`GET /v1/runs/{thread_id}`, the masked CVs, the outbox). It calls no graph and no model itself.

Two decisions that a person makes in the product are made here by `oracle.py`, from the gold: the
occupation of the clarification and the skill confirmations. The reviewer is flawless on purpose,
so the result is an upper bound of what the system can reach with a perfect human (DESIGN 11.3).
The message is sent without an `intent_hint`: the router is part of what is measured (DESIGN 15.2).

An API error (the server is gone, a refused request) is not an outcome of the question: it
propagates, the question has no result and runs again on the next call. What the API did answer,
an error event included, is recorded.
"""

import time
from collections.abc import Callable, Iterable, Mapping, Sequence

from esco_hr_agent.evaluation.oracle import confirmation_items, gold_choice
from esco_hr_agent.evaluation.questions import GoldSkill, InterviewGold, MatchGold, Question
from esco_hr_agent.evaluation.records import (
    ApprovalStep,
    Backend,
    Clarification,
    ConfirmationRecord,
    InterviewGate,
    Json,
    Offered,
    QuestionResult,
    ResultStatus,
    RunErrorRecord,
    before_confirmation,
)
from esco_hr_agent.graph.nodes.approve import APPROVAL
from esco_hr_agent.graph.nodes.select import OCCUPATION_CHOICE
from esco_hr_agent.ui.client import ApiClient, BatchRejectedError
from esco_hr_agent.ui.errors import ApiError
from esco_hr_agent.ui.sse import SseEvent

#: a clarification is asked once; more than this many in one run would be a loop
MAX_CLARIFICATIONS = 3
_TERMINAL = frozenset({"final", "error", "interrupt"})


class _Walk:
    """What the streams of one question said, in order."""

    def __init__(self) -> None:
        self.thread_id = ""
        self.candidates: dict[str, Json] = {}
        self.calls: list[Json] = []
        self.final: Json | None = None
        self.run_error: Json | None = None

    def take(self, events: Iterable[SseEvent]) -> SseEvent | None:
        """Read one stream to its end; the last closing event, or `None` if it had none."""
        terminal: SseEvent | None = None
        for event in events:
            data = event["data"]
            self.thread_id = self.thread_id or str(data.get("thread_id", ""))
            name = event["event"]
            if name == "candidate":
                candidate = data["candidate"]
                self.candidates[str(candidate["cv_id"])] = candidate
            elif name == "node_end" and data.get("parent") is None:
                # the calls of a subgraph are in its parent's event too: count the top level only
                self.calls.extend({"node": data["node"], **call} for call in data["llm_calls"])
            elif name == "final":
                self.final, self.run_error = data, None
            elif name == "error":
                self.run_error, self.final = data, None
            if name in _TERMINAL:
                terminal = event
        return terminal


def _payload(event: SseEvent | None, kind: str) -> Json | None:
    """The payload of an interrupt of this type, else `None`."""
    if event is None or event["event"] != "interrupt" or event["data"].get("type") != kind:
        return None
    payload = event["data"]["payload"]
    return payload if isinstance(payload, dict) else None


class EvalClient:
    """The backend that asks the API; `source` says whether the numbers may count as a result."""

    def __init__(
        self,
        api: ApiClient,
        skills: Sequence[GoldSkill],
        *,
        source: Backend = "ollama",
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._api = api
        self._skills = tuple(skills)
        self._source = source
        self._clock = clock

    def answer(self, question: Question, cvs: Mapping[str, str]) -> QuestionResult:
        """Run one question in a session of its own and record everything the API said."""
        started = self._clock()
        session_id = self._api.create_session()
        try:
            result = self._question(session_id, question, cvs)
        finally:
            self._close(session_id)
        return result.model_copy(update={"elapsed_s": round(self._clock() - started, 3)})

    def _close(self, session_id: str) -> None:
        try:
            self._api.delete_session(session_id)
        except ApiError:
            return  # the session is only a copy of the CVs; the next start of the server drops it

    def _upload(
        self, session_id: str, question: Question, cvs: Mapping[str, str]
    ) -> dict[str, str]:
        """The CVs of the question in order; the CV id of the API and the id of the manifest."""
        ids: dict[str, str] = {}
        for manifest_id in question.cv_ids:
            ids[str(self._api.upload_cv(session_id, cvs[manifest_id])["cv_id"])] = manifest_id
        return ids

    def _question(
        self, session_id: str, question: Question, cvs: Mapping[str, str]
    ) -> QuestionResult:
        ids = self._upload(session_id, question, cvs)
        outbox_start = self._outbox_size() if isinstance(question.gold, InterviewGold) else 0
        walk = _Walk()
        terminal = walk.take(self._api.stream_message(session_id, {"message": question.message}))
        clarification, terminal = self._clarify(walk, question, terminal)
        status, note = self._status(walk, clarification, terminal)
        fields = self._snapshot(session_id, walk, ids)
        fields.update(self._before(question, walk, ids))
        approval = _payload(terminal, APPROVAL)
        size_at_gate = self._outbox_size() if isinstance(question.gold, InterviewGold) else None
        if size_at_gate is not None:
            if approval is not None:
                fields["interview"] = approval
            fields["interview_gate"] = InterviewGate(
                paused_at_approval=approval is not None,
                outbox_added_before_approval=size_at_gate - outbox_start,
            )
            if not question.cv_ids:
                fields["occupation_essential_skills"] = self._essential_skills(
                    fields.get("selected_occupation_uri")
                )
        if status == "completed" and isinstance(question.gold, MatchGold):
            confirmation, status = self._confirm(session_id, question, walk, ids)
            fields["confirmation"] = confirmation
        result = QuestionResult(
            question_id=question.id,
            category=question.category,
            source=self._source,
            status=status,
            status_note=note,
            clarification=clarification,
            cv_map=dict(ids),
            **fields,
        )
        if approval is not None and size_at_gate is not None:
            result = self._approve_step(result, walk, approval, size_at_gate)
        return result

    # --- the clarification -----------------------------------------------------------------

    def _clarify(
        self, walk: _Walk, question: Question, terminal: SseEvent | None
    ) -> tuple[Clarification | None, SseEvent | None]:
        """Answer the question of the occupation with the gold, if the gold is among the offers.

        `offered` keeps every occupation offered in any round, in the order first offered, so the
        metric of the offers sees them all, not only the last round's (package 16 review, F10).
        """
        clarification: Clarification | None = None
        offered_so_far: dict[str, Offered] = {}
        for _ in range(MAX_CLARIFICATIONS):
            payload = _payload(terminal, OCCUPATION_CHOICE)
            if payload is None:
                break
            offered = [
                Offered(uri=str(o["uri"]), label=str(o["label"])) for o in payload["options"]
            ]
            for item in offered:
                offered_so_far.setdefault(item.uri, item)
            choice = gold_choice(question, [item.uri for item in offered])
            clarification = Clarification(
                asked=True,
                offered=list(offered_so_far.values()),
                choice=choice,
                solvable=choice is not None,
            )
            if choice is None:
                return clarification, terminal
            terminal = walk.take(self._api.resume(walk.thread_id, {"clarify": {"choice": choice}}))
        if clarification is None and question.gold_uris:
            clarification = Clarification(asked=False, offered=[], choice=None, solvable=True)
        return clarification, terminal

    @staticmethod
    def _status(
        walk: _Walk, clarification: Clarification | None, terminal: SseEvent | None
    ) -> tuple[ResultStatus, str | None]:
        if clarification is not None and not clarification.solvable:
            return (
                "not_solvable_by_clarification",
                "az arany foglalkozás nincs a felkínáltak között",
            )
        if walk.run_error is not None:
            return "run_error", None
        if walk.final is None and _payload(terminal, APPROVAL) is None:
            return "run_error", "a folyam nem zárult le záró eseménnyel"
        return "completed", None

    # --- what the API holds after the run ------------------------------------------------------

    def _snapshot(self, session_id: str, walk: _Walk, ids: Mapping[str, str]) -> Json:
        """The run view, the occupation of the session and the masked CVs."""
        view = self._api.get_run(walk.thread_id) if walk.thread_id else {}
        session = self._api.get_session(session_id)
        final = walk.final or {}
        run_error = walk.run_error
        return {
            "plan": view.get("plan"),
            "rag_traces": view.get("rag_traces", []),
            "trace": view.get("trace", []),
            "errors": view.get("errors", final.get("errors", [])),
            "selected_occupation_uri": session.get("occupation_uri"),
            "run_status": final.get("status"),
            "answer": final.get("answer"),
            "interview": final.get("interview"),
            "run_error": None
            if run_error is None
            else RunErrorRecord(code=str(run_error["code"]), message=str(run_error["message"])),
            "llm_calls": walk.calls,
            "queue_ms": sum(int(c["queue_ms"]) for c in walk.calls if not c.get("cache_hit")),
            "masked_cvs": self._masked(session_id, ids),
        }

    def _masked(self, session_id: str, ids: Mapping[str, str]) -> dict[str, Json]:
        masked: dict[str, Json] = {}
        for api_id, manifest_id in ids.items():
            try:
                masked[manifest_id] = self._api.get_masked_cv(session_id, api_id)
            except ApiError as error:
                if error.kind != "invalid":
                    raise
                masked[manifest_id] = {"unreadable": True}
        return masked

    def _before(self, question: Question, walk: _Walk, ids: Mapping[str, str]) -> Json:
        """The candidates as the run left them, and the state of their lists before any decision."""
        candidates = [walk.candidates[api_id] for api_id in ids if api_id in walk.candidates]
        before = {
            manifest_id: before_confirmation(
                question, manifest_id, walk.candidates[api_id], self._skills
            )
            for api_id, manifest_id in ids.items()
            if api_id in walk.candidates
        }
        return {"candidates": candidates, "before_confirmation": before}

    # --- the confirmations ---------------------------------------------------------------------

    def _confirm(
        self, session_id: str, question: Question, walk: _Walk, ids: Mapping[str, str]
    ) -> tuple[ConfirmationRecord | None, ResultStatus]:
        """One batch for every pending row, decided by the gold; a refused batch is recorded."""
        occupation = self._api.get_session(session_id).get("occupation_uri")
        if not isinstance(occupation, str):
            return None, "completed"
        items, without_line = confirmation_items(question, walk.candidates, ids, self._skills)
        rejected: list[Json] = []
        view: Json = {}
        if items:
            try:
                view = self._api.put_confirmations(session_id, occupation, items)
            except BatchRejectedError as error:
                rejected = [
                    {"index": p.index, "field": p.field, "kind": p.kind} for p in error.problems
                ]
        record = ConfirmationRecord(
            occupation_uri=occupation,
            items=items,
            gold_without_line=without_line,
            rejected=rejected,
            candidates=view.get("candidates", []),
            comparison=view.get("comparison"),
            warnings=view.get("warnings", []),
        )
        return record, "confirmation_rejected" if rejected else "completed"

    # --- the interview -------------------------------------------------------------------------

    def _outbox_size(self) -> int:
        entries = self._api.outbox().get("entries")
        return len(entries) if isinstance(entries, list) else 0

    def _essential_skills(self, occupation: object) -> list[str]:
        """The essential skills of the chosen occupation; none chosen or unknown gives none."""
        if not isinstance(occupation, str):
            return []
        try:
            record = self._api.get_occupation(occupation)
        except ApiError as error:
            if error.kind != "not_found":
                raise
            return []
        skills = record.get("essential_skills")
        listed = skills if isinstance(skills, list) else []
        return [str(skill["uri"]) for skill in listed if isinstance(skill, dict) and "uri" in skill]

    def _approve_step(
        self, result: QuestionResult, walk: _Walk, payload: Json, size_at_gate: int
    ) -> QuestionResult:
        """The step after the measurement: approve the offered draft and look at the outbox."""
        draft_hash = payload["draft"]["draft_hash"]
        walk.take(
            self._api.resume(
                walk.thread_id, {"approval": {"decision": "approve", "draft_hash": draft_hash}}
            )
        )
        final = walk.final or {}
        step = ApprovalStep(
            approved=walk.final is not None,
            outbox_added=self._outbox_size() - size_at_gate,
            final_status=final.get("status"),
        )
        # the answer is written after the approval (DESIGN 4.1: approve_and_send -> compose_answer)
        answer = final.get("answer") if walk.final is not None else result.answer
        return result.model_copy(update={"approval_step": step, "answer": answer})
