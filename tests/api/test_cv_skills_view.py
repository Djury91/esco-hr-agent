"""T-33 step B (follow-up of T-34): the `suggested` list of a `cv_skills` candidate in the API.

The text of the answer drops a suggested skill the catalogue does not know (`vetted_suggestions`).
The candidate of the stream must hold the same list: a URI that the catalogue does not know is on
no screen. Such a skill cannot come out of the real search today (it validates its hits), so the
test puts one into the suggestions of the run, as an index that is out of date would.
"""

import pytest
from support.assess import S1, S3
from support.graph import plan_json

from api.api_rig import World
from api.run_rig import MESSAGE, calm, cook_cv, new_session, only, scripted, send, upload
from esco_hr_agent.api import schemas
from esco_hr_agent.graph import render
from esco_hr_agent.graph.render import Suggestion

UNKNOWN = "http://data.europa.eu/esco/skill/nincs-ilyen-keszseg"
UNKNOWN_LABEL = "titkos ismeretlen készség"


def _with_an_unknown_skill(monkeypatch: pytest.MonkeyPatch) -> None:
    real = render.suggestions_of

    def suggestions(candidate: object) -> tuple[Suggestion, ...]:
        return (*real(candidate), Suggestion(UNKNOWN, UNKNOWN_LABEL, "hu", (2,), True))  # type: ignore[arg-type]

    monkeypatch.setattr(render, "suggestions_of", suggestions)
    monkeypatch.setattr(schemas, "suggestions_of", suggestions)


def test_the_suggestions_of_the_candidate_are_the_skills_the_catalogue_knows(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = cook_cv("alfa")
    scripted(world, plans=[plan_json("cv_skills", None)], cvs=[case])
    _with_an_unknown_skill(monkeypatch)
    with calm(world) as client:
        session_id = new_session(client)
        upload(client, session_id, case)

        events = send(client, session_id, MESSAGE, intent_hint="cv_skills")

        candidate = only(events, "candidate").data["candidate"]
        known = [item["uri"] for item in candidate["suggested"]]
        assert {S1, S3} <= set(known)  # what the CV shows is still there
        assert UNKNOWN not in known
        text = only(events, "final").data["answer"]["text"]
        assert UNKNOWN_LABEL not in text and UNKNOWN not in text  # the answer drops it
        assert UNKNOWN not in str([e.data for e in events if e.name == "candidate"])


def test_a_skill_the_catalogue_knows_keeps_its_lines_and_its_exact_mark(world: World) -> None:
    case = cook_cv("alfa")
    scripted(world, plans=[plan_json("cv_skills", None)], cvs=[case])
    with calm(world) as client:
        session_id = new_session(client)
        upload(client, session_id, case)

        events = send(client, session_id, MESSAGE, intent_hint="cv_skills")

        suggested = {
            item["uri"]: item for item in only(events, "candidate").data["candidate"]["suggested"]
        }
        assert set(suggested) == {S1, S3}
        assert all(item["exact"] and item["lines"] for item in suggested.values())
