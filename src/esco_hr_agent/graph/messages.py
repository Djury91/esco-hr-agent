"""Every Hungarian text of the main graph and the table of error codes (DESIGN 13).

The nodes and `compose_answer` take their user-facing words from here, so a text is written once
and a test can compare against it. The word "hiányzik" is not used anywhere (STATUS Q69).
`ERROR_TEXTS` joins an `ErrorEvent.code` to the answer and the run status it ends in; a code that
is not in the table ends in the general "not available" answer, never in an empty one.
"""

from collections.abc import Mapping

from esco_hr_agent.domain import ErrorEvent, RunStatus

# --- error codes and what they end in -------------------------------------------------------------

ERROR_LLM_UNAVAILABLE = "llm_unavailable"
ERROR_NOT_AVAILABLE = "not_available_in_this_version"
ERROR_SEARCH_UNAVAILABLE = "search_unavailable"
ERROR_UNKNOWN_SESSION_OCCUPATION = "unknown_session_occupation"

LLM_UNAVAILABLE = "A nyelvi modell átmenetileg nem elérhető, kérlek próbáld újra később."
NOT_AVAILABLE = "Ez a funkció ebben a változatban még nem érhető el."
SEARCH_UNAVAILABLE = "A keresés átmenetileg nem elérhető, kérlek próbáld újra később."
UNKNOWN_SESSION_OCCUPATION = (
    "A korábban választott foglalkozást nem találom a katalógusban. "
    "Kérlek indíts új keresést, és válaszd ki újra a foglalkozást."
)
GENERAL_UNAVAILABLE = "A szolgáltatás átmenetileg nem elérhető, kérlek próbáld újra később."

ERROR_TEXTS: Mapping[str, tuple[str, RunStatus]] = {
    ERROR_LLM_UNAVAILABLE: (LLM_UNAVAILABLE, "unavailable"),
    ERROR_NOT_AVAILABLE: (NOT_AVAILABLE, "unavailable"),
    ERROR_SEARCH_UNAVAILABLE: (SEARCH_UNAVAILABLE, "unavailable"),
    ERROR_UNKNOWN_SESSION_OCCUPATION: (UNKNOWN_SESSION_OCCUPATION, "no_result"),
}


def error_text(code: str) -> tuple[str, RunStatus]:
    """The answer and the status of an error code; an unknown code gets the general answer."""
    return ERROR_TEXTS.get(code, (GENERAL_UNAVAILABLE, "unavailable"))


def fatal_error(code: str, node: str) -> ErrorEvent:
    """A fatal `ErrorEvent`; its message is the answer text, never the user's or the model's."""
    return ErrorEvent(code=code, node=node, message=error_text(code)[0], fatal=True)


# --- the input guard ------------------------------------------------------------------------------

EMPTY_MESSAGE = "Az üzenet üres. Kérlek írd le, milyen munkakört keresel."
REJECTED = "A bemenetet nem tudtam feldolgozni."


def message_too_long(limit: int) -> str:
    """The reason of a too long message; it names the limit and never quotes the message."""
    return (
        f"Az üzenet túl hosszú: legfeljebb {limit} karakter lehet. "
        "A hosszabb szöveget nem vágjuk le, kérlek rövidítsd le."
    )


def too_many_cvs(limit: int) -> str:
    """The reason of a request with more CVs than `limit`."""
    return f"Egyszerre legfeljebb {limit} önéletrajzot tudok összevetni: túl sok CV érkezett."


def unknown_cv(cv_id: str) -> str:
    """The reason of a CV id the store does not know; `cv_id` has been checked to be a plain id."""
    return f"Nem találom a(z) {cv_id} azonosítójú önéletrajzot. Kérlek töltsd fel újra."


UNKNOWN_CV_ID = "Az egyik önéletrajz azonosítója érvénytelen. Kérlek töltsd fel újra."


def unreadable_cv(cv_id: str) -> str:
    """The reason of a CV with no text left after masking."""
    return (
        f"A(z) {cv_id} önéletrajz olvashatatlan fájl: a személyes adatok kitakarása után "
        "nem maradt benne szöveg."
    )


def cv_too_long(cv_id: str, limit: int) -> str:
    """The reason of a CV whose masked text is longer than `limit`."""
    return (
        f"A(z) {cv_id} önéletrajz túl hosszú: legfeljebb {limit} karakter lehet. "
        "A hosszabb szöveget nem vágjuk le, kérlek rövidítsd le."
    )


# --- the answers without a result -----------------------------------------------------------------

NOT_UNDERSTOOD = (
    "Nem értettem a kérésedet. Kérlek fogalmazd át, és írd le, milyen munkakört keresel."
)
OUT_OF_SCOPE = (
    "Ez a kérés kívül esik azon, amiben segíteni tudok. "
    "Munkakörök ESCO-foglalkozásait és készségeit tudom megkeresni, kérlek ilyet kérdezz."
)
NO_MATCH_HEAD = "Nem találtam megbízható ESCO-egyezést."
NO_MATCH_TIP = (
    "Próbáld meg átfogalmazni: add meg a munkakör szokásos megnevezését, "
    "vagy írd le röviden, mi a fő feladata."
)
NO_MATCH = f"{NO_MATCH_HEAD} {NO_MATCH_TIP}"
NONE_CHOSEN = (
    "Rendben, a felajánlott foglalkozások közül egyik sem felel meg. "
    "Ha szeretnéd, fogalmazd át a kérésedet, és újra keresek."
)

# --- the question of `select_occupation` ----------------------------------------------------------

CHOICE_QUESTION = "Melyik foglalkozásra gondolsz? Válassz egyet, vagy jelöld meg, hogy egyik sem."

# --- the profile ----------------------------------------------------------------------------------

SECTION_OCCUPATION = "Foglalkozás"
SECTION_ESSENTIAL = "Kötelező készségek"
SECTION_OPTIONAL = "Opcionális készségek"
NO_SKILLS = "Az ESCO ehhez a foglalkozáshoz nem sorol fel ilyen készséget."


def occupation_lines(label: str, isco_code: str, uri: str) -> str:
    """The name, the ISCO code (if there is one) and the ESCO URI of an occupation."""
    lines = [f"Név: {label}"]
    if isco_code:
        lines.append(f"ISCO-kód: {isco_code}")
    lines.append(f"ESCO: {uri}")
    return "\n".join(lines)


def skill_line(label: str, uri: str) -> str:
    """One skill of the list, with its ESCO URI."""
    return f"- {label} ({uri})"


def titled(title: str, body: str) -> str:
    """A section of the answer text."""
    return f"{title}:\n{body}"


# --- the subtasks of the plan (DESIGN 4.2) --------------------------------------------------------

SUBTASK_SEARCH = "foglalkozás keresése"
SUBTASK_INTERVIEW = "interjú-előkészítés"
SUBTASK_APPROVAL = "jóváhagyás"
SUBTASK_ANSWER = "válasz"


def subtask_assess(alias: str) -> str:
    """The step of rating one candidate against the occupation."""
    return f"{alias} értékelése"


def subtask_extract(alias: str) -> str:
    """The step of reading the skills of one candidate."""
    return f"{alias} készségeinek kinyerése"
