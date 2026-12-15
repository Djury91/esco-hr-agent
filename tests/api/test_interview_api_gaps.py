"""Gaps of the T-33 step B tests, found by the mutation run of the implementation.

Each test names the change it kills: the catalogue filter of the confirmations answer (the real
endpoint never has a skills-only candidate, so the view is tested on its own), a locked outbox
file at `GET /v1/outbox`, the interviewers while the service is not ready, and the place of an
unknown interviewer in the answer.
"""

import shutil
from typing import Any

import pytest
from support.assess import S1

from api.api_rig import World, running, runtime_of
from api.interview_rig import (
    OWNERS,
    at_today,
    calendar_folder,
    interview_cv,
    script_interview,
)
from api.run_rig import calm, new_session, upload
from esco_hr_agent.api.routes_outbox import OUTBOX_BUSY
from esco_hr_agent.api.schemas import CandidateView, ConfirmationsView
from esco_hr_agent.domain import CandidateAssessment, Mention
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.rag.state import RagHit
from esco_hr_agent.tools.outbox import OutboxBusyError

UNKNOWN = "http://data.europa.eu/esco/skill/nincs-ilyen-keszseg"
MESSAGE = "Készíts interjúkérdéseket és adj időpontot jövő héten kedden"


def _skills_only_candidate() -> CandidateAssessment:
    """A CV without an occupation: one mention of a skill of the catalogue, one of an unknown."""
    known = Mention(
        line=2,
        text="főzés",
        hu_term="főzés",
        en_term="cooking",
        verdict="exact",
        candidates=(RagHit(S1, "ételek elkészítése", "hu", 0.9),),
    )
    unknown = Mention(
        line=3,
        text="titkos",
        hu_term="titkos",
        en_term="secret",
        verdict="exact",
        candidates=(RagHit(UNKNOWN, "titkos készség", "hu", 0.9),),
    )
    return CandidateAssessment(
        cv_id="cv-1", alias="A jelölt", status="ok", mentions=(known, unknown)
    )


def test_the_confirmations_view_drops_a_suggestion_the_catalogue_does_not_know(
    esco_catalogue: Catalogue,
) -> None:
    candidate = _skills_only_candidate()

    view = ConfirmationsView.of("occupation", [candidate], None, [], esco_catalogue)

    assert [item.uri for item in view.candidates[0].suggested] == [S1]
    assert [item.uri for item in CandidateView.of(candidate).suggested] == [S1, UNKNOWN]
    assert [item.uri for item in CandidateView.of(candidate, esco_catalogue).suggested] == [S1]


def test_a_locked_outbox_file_is_a_503_with_a_fixed_text(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    with calm(world) as client:

        def locked() -> tuple[Any, ...]:
            raise OutboxBusyError("TITOK-zar")

        monkeypatch.setattr(runtime_of(client).outbox, "list_entries", locked)

        response = client.get("/v1/outbox")

        assert response.status_code == 503
        assert response.json() == {"detail": OUTBOX_BUSY}
        assert "TITOK" not in response.text


def test_the_interviewers_wait_for_the_service_to_be_ready(world: World) -> None:
    shutil.rmtree(calendar_folder(world))

    with running(world, ready=False) as client:
        response = client.get("/v1/interviewers")

        assert response.status_code == 503
        assert client.get("/ready").json()["ready"] is False


def test_an_unknown_interviewer_is_named_by_its_place_in_the_list(world: World) -> None:
    at_today(world)
    script_interview(world, [interview_cv()])
    with calm(world) as client:
        session_id = new_session(client)
        upload(client, session_id, interview_cv())

        response = client.post(
            f"/v1/sessions/{session_id}/messages",
            json={
                "message": MESSAGE,
                "interview_options": {"interviewers": [OWNERS[0], "TITOK-nev"]},
            },
        )

        assert response.status_code == 422
        assert response.json() == {
            "detail": [
                {"loc": ["interview_options", "interviewers", 1], "type": "unknown_interviewer"}
            ]
        }
