"""Which occupation the session has chosen, and what it is called (T-26 AC-14).

The occupation is chosen by the server (a certain match, or the answer to the question). The UI
reads it back after each answer: `GET /v1/sessions/{id}` has the URI, `GET /v1/esco/occupation`
the name, once per URI. Nothing here decides anything; a failed read changes nothing.
"""

from esco_hr_agent.ui import texts
from esco_hr_agent.ui.client import ApiClient
from esco_hr_agent.ui.errors import ApiError
from esco_hr_agent.ui.payload import dicts_of, text_of
from esco_hr_agent.ui.state import Occupation, UiData


def refresh_occupation(client: ApiClient, data: UiData) -> None:
    """Read the occupation of the session; remember the message that gave it when it is new."""
    if data.session_id is None:
        return
    try:
        uri = client.get_session(data.session_id).get("occupation_uri")
    except ApiError:
        return
    if not isinstance(uri, str):
        data.occupation = None
        return
    if data.occupation is not None and data.occupation.uri == uri:
        return
    data.occupation = _named(client, uri)
    data.occupation_message = data.turn_message


def _named(client: ApiClient, uri: str) -> Occupation:
    try:
        record = client.get_occupation(uri)
    except ApiError:
        return Occupation(uri, texts.FALLBACK_OCCUPATION, "hu")
    label = text_of(record.get("label"))
    skills = tuple(
        (text_of(skill.get("uri")), text_of(skill.get("label")))
        for skill in dicts_of(record.get("essential_skills"))
        if text_of(skill.get("uri")) and text_of(skill.get("label"))
    )
    lang = text_of(record.get("display_lang"))
    return Occupation(uri, label or texts.FALLBACK_OCCUPATION, lang, skills)
