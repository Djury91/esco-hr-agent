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
ERROR_CANDIDATE_FAILED = "candidate_failed"
ERROR_UNKNOWN_URI = "unknown_uri"

LLM_UNAVAILABLE = "A nyelvi modell átmenetileg nem elérhető, kérlek próbáld újra később."
NOT_AVAILABLE = "Ez a funkció ebben a változatban még nem érhető el."
SEARCH_UNAVAILABLE = "A keresés átmenetileg nem elérhető, kérlek próbáld újra később."
UNKNOWN_SESSION_OCCUPATION = (
    "A korábban választott foglalkozást nem találom a katalógusban. "
    "Kérlek indíts új keresést, és válaszd ki újra a foglalkozást."
)
CANDIDATE_FAILED = "Egy jelölt értékelése nem sikerült, kérlek próbáld újra később."
GENERAL_UNAVAILABLE = "A szolgáltatás átmenetileg nem elérhető, kérlek próbáld újra később."
UNKNOWN_URI = "Néhány ESCO-elem nem szerepel a katalógusban, ezért kihagytam a válaszból."

ERROR_TEXTS: Mapping[str, tuple[str, RunStatus]] = {
    ERROR_LLM_UNAVAILABLE: (LLM_UNAVAILABLE, "unavailable"),
    ERROR_NOT_AVAILABLE: (NOT_AVAILABLE, "unavailable"),
    ERROR_SEARCH_UNAVAILABLE: (SEARCH_UNAVAILABLE, "unavailable"),
    ERROR_UNKNOWN_SESSION_OCCUPATION: (UNKNOWN_SESSION_OCCUPATION, "no_result"),
    ERROR_CANDIDATE_FAILED: (CANDIDATE_FAILED, "unavailable"),
    ERROR_UNKNOWN_URI: (UNKNOWN_URI, "done"),
}


def error_text(code: str) -> tuple[str, RunStatus]:
    """The answer and the status of an error code; an unknown code gets the general answer."""
    return ERROR_TEXTS.get(code, (GENERAL_UNAVAILABLE, "unavailable"))


def fatal_error(code: str, node: str) -> ErrorEvent:
    """A fatal `ErrorEvent`; its message is the answer text, never the user's or the model's."""
    return ErrorEvent(code=code, node=node, message=error_text(code)[0], fatal=True)


def note_error(code: str, node: str) -> ErrorEvent:
    """A non-fatal `ErrorEvent`; its message is a fixed text, never the cause or the content."""
    return ErrorEvent(code=code, node=node, message=error_text(code)[0], fatal=False)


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

# --- the request is incomplete -------------------------------------------------------------------

NEEDS_CV = "Az összevetéshez önéletrajz is kell: kérlek tölts fel legalább egyet."
NEEDS_JOB = (
    "Az összevetéshez munkakör is kell: kérlek írd le, milyen munkakörre keresel embert, "
    "vagy válassz ki egyet."
)

# --- the question of `select_occupation` ----------------------------------------------------------

CHOICE_QUESTION = "Melyik foglalkozásra gondolsz? Válassz egyet, vagy jelöld meg, hogy egyik sem."

# --- the profile ----------------------------------------------------------------------------------

SECTION_OCCUPATION = "Foglalkozás"
SECTION_ESSENTIAL = "Kötelező készségek"
SECTION_OPTIONAL = "Opcionális készségek"
NO_SKILLS = "Az ESCO ehhez a foglalkozáshoz nem sorol fel ilyen készséget."
ENGLISH_NAME = "(angol megnevezés)"


def occupation_lines(label: str, isco_code: str, uri: str, english: bool, description: str) -> str:
    """The name, the ISCO code, the ESCO URI and the description (each only if there is one)."""
    lines = [f"Név: {label} {ENGLISH_NAME}" if english else f"Név: {label}"]
    if isco_code:
        lines.append(f"ISCO-kód: {isco_code}")
    lines.append(f"ESCO: {uri}")
    if description:
        lines.append(f"Leírás: {description}")
    return "\n".join(lines)


def skill_line(label: str, uri: str, english: bool) -> str:
    """One skill of the list, with its ESCO URI; a name without a Hungarian form says so."""
    name = f"{label} {ENGLISH_NAME}" if english else label
    return f"- {name} ({uri})"


def titled(title: str, body: str) -> str:
    """A section of the answer text."""
    return f"{title}:\n{body}"


# --- the match of the candidates ------------------------------------------------------------------

NOT_FOUND_IN_CV = "nem találtam rá bizonyítékot a CV-ben"
CANDIDATE_UNREADABLE = (
    "Az önéletrajz olvashatatlan, nem maradt benne feldolgozható szöveg, "
    "ezért a jelölt nem értékelhető."
)
CANDIDATE_NOT_ASSESSED = "Az értékelés nem sikerült, ezért a jelölt nem értékelhető."


PENDING_NOTE = (
    "A megerősítésre váró készségekről még nincs döntés: nézd meg a megadott sorokat, "
    "és döntsd el, hogy bizonyítják-e a készséget."
)


def _numbered(numbers: tuple[int, ...]) -> str:
    """CV line numbers as words: `3.`, `3. és 5.`, `3., 5. és 9.`."""
    marked = [f"{number}." for number in numbers]
    if len(marked) < 2:
        return "".join(marked)
    return f"{', '.join(marked[:-1])} és {marked[-1]}"


def skill_counts(confirmed: int, pending: int, not_found: int) -> str:
    """The counts of the essential skills by state, in one line."""
    return (
        f"Kötelező készségek: {confirmed} megerősítve, {pending} megerősítésre vár, "
        f"{not_found} esetben {NOT_FOUND_IN_CV}."
    )


def confirmed_row(label: str, uri: str, lines: tuple[int, ...]) -> str:
    """An essential skill with evidence; the lines of the CV are named."""
    return f"- {label} ({uri}): megerősítve, a CV {_numbered(lines)} sora alapján"


def pending_row(label: str, uri: str, lines: tuple[int, ...]) -> str:
    """An essential skill that waits for a person; `PENDING_NOTE` says that nothing is decided."""
    return f"- {label} ({uri}): megerősítésre vár, a CV {_numbered(lines)} sora lehet rá bizonyíték"


def not_found_row(label: str, uri: str) -> str:
    """An essential skill without evidence in the CV."""
    return f"- {label} ({uri}): {NOT_FOUND_IN_CV}"


def half_read_note(unread_lines: tuple[int, ...]) -> str:
    """Why there is no coverage for a CV that was not read to the end or has no skill."""
    if not unread_lines:
        return "Nem találtam készséget ebben a CV-ben, ezért nem számolok lefedettséget."
    where = f"{len(unread_lines)} sorát nem tudtam feldolgozni ({_numbered(unread_lines)} sor)"
    return f"A CV {where}, ezért nem számolok lefedettséget."


def injection_note(lines: tuple[int, ...]) -> str:
    """The lines that look like an instruction to the model; they were left out."""
    return (
        f"Utasításnak tűnő sor a CV-ben: {_numbered(lines)} sor. "
        "Nem adtam át a modellnek, és nem vettem figyelembe."
    )


def _percent(matched: int, total: int) -> int:
    """The share as a whole percent, rounded half up, from the two counts and nothing else."""
    return (200 * matched + total) // (2 * total)


def coverage_line(matched: int, total: int) -> str:
    """The coverage of a candidate: the one sentence the section, the fact and the table share."""
    return (
        f"{matched} / {total} kötelező készségre van megerősített bizonyíték "
        f"({_percent(matched, total)}%)"
    )


def coverage_sentence(matched: int, total: int) -> str:
    """The coverage as the first line of the section of a candidate."""
    return f"{coverage_line(matched, total)}."


def interview_question(label: str) -> str:
    """The template question under a skill without evidence."""
    return f"Dolgozott már olyan helyzetben, ahol erre volt szükség: {label}? Mondana rá példát?"


# --- the comparison -------------------------------------------------------------------------------

SECTION_COMPARISON = "Összehasonlítás"
TIE = "holtverseny"
COMPARISON_NOTE = "A sorrend csak a megerősített kötelező készségekből számol, a döntés a tiéd."
REASON_SEPARATOR = "; "
#: the letters said with a vowel first ("az A", "az F", but "a B", "a H")
_VOWEL_LETTERS = frozenset("AEFILMNORSUXY")


def comparison_row(rank: int, alias: str, matched: int, total: int, tied: bool) -> str:
    """One candidate of the order; a tie is marked on every candidate that shares the rank."""
    line = f"{rank}. {alias}: {coverage_line(matched, total)}"
    return f"{line}, {TIE}" if tied else line


def _the(alias: str) -> str:
    """The alias with its article: `az A jelölt`, `a B jelölt`."""
    return f"{'az' if alias[:1] in _VOWEL_LETTERS else 'a'} {alias}"


def reason_waiting(alias: str, rows: int) -> str:
    """Why a candidate has no number: rows wait for the decision of the user."""
    return f"{_the(alias)}nél még {rows} sor vár döntésre"


def reason_not_assessed(alias: str) -> str:
    """Why a candidate has no number: there is nothing to assess."""
    return f"{_the(alias)} nem értékelhető"


def reason_half_read(alias: str) -> str:
    """Why a candidate has no number: the CV was not read to the end."""
    return f"{_the(alias)} CV-jét nem tudtam teljesen feldolgozni"


def reason_no_skill(alias: str) -> str:
    """Why a candidate has no number: no skill came out of the CV."""
    return f"{_the(alias)} CV-jében nem találtam készséget"


def no_comparison(reasons: str) -> str:
    """The sentence that stands for the order while some candidate has no number."""
    return f"{reasons[:1].upper()}{reasons[1:]}, ezért nem hasonlítom össze a jelölteket."


# --- the summary ----------------------------------------------------------------------------------

SECTION_SUMMARY = "Összefoglaló"
SOURCES = "Források"
SUMMARY_UNAVAILABLE = (
    "Az összefoglalót most nem tudtam elkészíteni, ezért csak a táblázatot mutatom."
)


def source_line(number: int, text: str) -> str:
    """One line of the list of sources: the number the summary cites and the fact behind it."""
    return f"[{number}] {text}"


# --- the facts of the summary (the model reads them, the user sees them as sources) ---------------


def fact_occupation(label: str, isco_code: str) -> str:
    """The name of the occupation, with its ISCO code if the fact is to carry it."""
    if isco_code:
        return f"A foglalkozás neve: {label}, ISCO-kódja: {isco_code}"
    return f"A foglalkozás neve: {label}"


def fact_description(text: str) -> str:
    """The first sentences of the description of the occupation."""
    return f"A foglalkozás leírása: {text}"


def fact_essential_count(count: int) -> str:
    """How many essential skills the occupation has."""
    return f"A kötelező készségek száma: {count}"


def fact_optional_count(count: int) -> str:
    """How many optional skills the occupation has."""
    return f"Az opcionális készségek száma: {count}"


def fact_essential_skill(label: str) -> str:
    """One essential skill of the occupation."""
    return f"Kötelező készség: {label}"


def fact_coverage(alias: str, matched: int, total: int) -> str:
    """The coverage of one candidate."""
    return f"{alias}: {coverage_line(matched, total)}"


def fact_not_found(alias: str, labels: str) -> str:
    """The first essential skills of a candidate that the CV gives no evidence for."""
    return f"{alias}: nem találtam bizonyítékot a CV-ben ezekre a kötelező készségekre: {labels}"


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
