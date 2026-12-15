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
ERROR_CONSTRAINT_MISMATCH = "constraint_mismatch"
ERROR_QUESTIONS_REPLACED = "questions_replaced"
ERROR_NO_RECIPIENT = "no_recipient"
ERROR_OUTBOX_BUSY = "outbox_busy"
ERROR_TIME_PASSED = "send_time_passed"
ERROR_SEND_REFUSED = "send_refused"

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
CONSTRAINT_MISMATCH = (
    "A modell javaslata eltért az üzenettől, ezért az üzenet szövegét vettem figyelembe."
)
QUESTIONS_REPLACED = (
    "Néhány kérdést sablonra cseréltem, mert a modell szövege nem felelt meg az ellenőrzésnek."
)
NOT_SENT = "A meghívót nem küldtem el."
NO_RECIPIENT = "A meghívót nem küldtem el: a CV-ben nincs e-mail-cím."
OUTBOX_BUSY = "A meghívót most nem tudtam elküldeni. Kérd újra az interjú előkészítését."
TIME_PASSED = "A meghívót nem küldtem el: az időpont már elmúlt."
SEND_REFUSED = "A meghívót nem küldtem el: a küldés ellenőrzése nem engedte át, ez programhiba."

ERROR_TEXTS: Mapping[str, tuple[str, RunStatus]] = {
    ERROR_LLM_UNAVAILABLE: (LLM_UNAVAILABLE, "unavailable"),
    ERROR_NOT_AVAILABLE: (NOT_AVAILABLE, "unavailable"),
    ERROR_SEARCH_UNAVAILABLE: (SEARCH_UNAVAILABLE, "unavailable"),
    ERROR_UNKNOWN_SESSION_OCCUPATION: (UNKNOWN_SESSION_OCCUPATION, "no_result"),
    ERROR_CANDIDATE_FAILED: (CANDIDATE_FAILED, "unavailable"),
    ERROR_UNKNOWN_URI: (UNKNOWN_URI, "done"),
    ERROR_CONSTRAINT_MISMATCH: (CONSTRAINT_MISMATCH, "done"),
    ERROR_QUESTIONS_REPLACED: (QUESTIONS_REPLACED, "done"),
    ERROR_NO_RECIPIENT: (NO_RECIPIENT, "no_result"),
    ERROR_OUTBOX_BUSY: (OUTBOX_BUSY, "unavailable"),
    ERROR_TIME_PASSED: (TIME_PASSED, "no_result"),
    ERROR_SEND_REFUSED: (SEND_REFUSED, "unavailable"),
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


# --- an uploaded file that cannot be read (T-34) -------------------------------------------------

UNREADABLE_DOCUMENT: Mapping[str, str] = {
    "encrypted": "jelszóval védett PDF, ezt nem tudom megnyitni",
    "image_only": "kép alapú PDF, OCR nincs",
    "too_large": "a fájl túl nagy vagy túl összetett (legfeljebb 2 MB lehet)",
    "too_many_pages": "a PDF legfeljebb 5 oldalas lehet",
    "corrupt": "sérült fájl, vagy nem PDF és nem UTF-8 szöveg",
}


def unreadable_document(reason: str) -> str:
    """The 422 text of an uploaded file; it names the reason and never anything of the file.

    A reason that is not in the table is told as a corrupt file, never as a missing text.
    """
    return (
        f"A fájl nem olvasható: {UNREADABLE_DOCUMENT.get(reason, UNREADABLE_DOCUMENT['corrupt'])}."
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

ASK_WHO = "Melyik jelölttel készüljön az interjú? Írd meg például így: a B jelölttel."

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


def _unread_clause(unread_lines: tuple[int, ...]) -> str:
    """The sentence start that says how much of a CV was not read."""
    return f"A CV {len(unread_lines)} sorát nem tudtam feldolgozni ({_numbered(unread_lines)} sor)"


def half_read_note(unread_lines: tuple[int, ...]) -> str:
    """Why there is no coverage for a CV that was not read to the end or has no skill."""
    if not unread_lines:
        return "Nem találtam készséget ebben a CV-ben, ezért nem számolok lefedettséget."
    return f"{_unread_clause(unread_lines)}, ezért nem számolok lefedettséget."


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
    """The coverage of a candidate: the one sentence its section and the order share."""
    return (
        f"{matched} / {total} kötelező készségre van megerősített bizonyíték "
        f"({_percent(matched, total)}%)"
    )


def coverage_sentence(matched: int, total: int) -> str:
    """The coverage as the first line of the section of a candidate."""
    return f"{coverage_line(matched, total)}."


# --- the skills of a CV, without an occupation (T-34) ---------------------------------------------

NEEDS_CV_SKILLS = "A készségek kinyeréséhez önéletrajz kell: kérlek tölts fel legalább egyet."
SUGGESTION_NOTE = "A készségek javaslatok: nézd meg a megadott CV-sorokat, mielőtt elfogadod őket."
NO_SKILL_IN_CV = "Nem találtam ESCO-készséghez köthető említést ebben a CV-ben."
UNMATCHED_HEAD = "Egyeztetés nélküli említések (nem találtam hozzájuk ESCO-készséget):"


def suggestion_row(label: str, uri: str, lines: tuple[int, ...], english: bool) -> str:
    """One suggested ESCO skill with the CV lines that evidence it; the code only suggests."""
    name = f"{label} {ENGLISH_NAME}" if english else label
    return f"- {name} ({uri}): javaslat, a CV {_numbered(lines)} sora alapján"


def unmatched_row(line: int, text: str) -> str:
    """One mention that no ESCO skill matched, with its (masked) CV line."""
    return f"- {line}. sor: {text}"


def skills_half_read_note(unread_lines: tuple[int, ...]) -> str:
    """Why the list of a CV that was not read to the end may be incomplete."""
    return f"{_unread_clause(unread_lines)}, ezért a lista nem biztos, hogy teljes."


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


def reason_waiting(alias: str, rows: int, half_read: bool) -> str:
    """Why a candidate has no number: rows wait for the decision of the user.

    With `half_read` the decision alone gives no number either, so the sentence says that too.
    """
    waiting = f"{_the(alias)}nél még {rows} sor vár döntésre"
    return f"{waiting}, és a CV-jét nem tudtam teljesen feldolgozni" if half_read else waiting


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
    """The name of the occupation, with its ISCO code if it has one."""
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


# --- the interview (T-33) -------------------------------------------------------------------------

NO_CANDIDATE_ALIAS = "jelölt"
SECTION_DAY = "A kért nap"
SECTION_QUESTIONS = "Interjúkérdések"
SECTION_SLOTS = "Javasolt időpontok"
SECTION_INVITATION = "Meghívó"
SECTION_APPROVED_TEXT = "A jóváhagyott levél"
NEEDS_JOB_INTERVIEW = (
    "Az interjú előkészítéséhez munkakör is kell: kérlek írd le, milyen munkakörre keresel embert, "
    "vagy válassz ki egyet."
)
NO_COMMON_TIME = (
    "Nem találtam közös szabad időpontot az interjúztatók naptárában. "
    "Próbáld meg másik nappal, vagy kevesebb interjúztatóval."
)
NO_DRAFT_WITHOUT_TIME = "Időpont nélkül meghívó-piszkozat sem készült."
NO_QUESTIONS = "Nincs olyan kötelező készség, amelyre kérdést kellene írni."
NO_CV_NO_DRAFT = "Önéletrajz nélkül nincs kinek meghívót írni, ezért piszkozat és jóváhagyás nincs."
INVITATION_SENT = "A meghívót elküldtem."
TEMPLATE_QUESTIONS = {
    "llm_unavailable": "a nyelvi modell nem volt elérhető",
    "context_overflow": "a kérés túl hosszú volt a modellnek",
    "invalid_output": "a modell nem adott használható választ",
}


def question_row(skill_label: str, question: str) -> str:
    """One interview question under the name of the skill it asks about."""
    return f"- {skill_label}: {question}"


def pending_questions_note(count: int) -> str:
    """How many essential skills wait for the user's decision; they get no question yet."""
    return (
        f"{count} kötelező készségről még nincs döntés, ezekre nem készült kérdés. "
        "Ha a CV sorai nem bizonyítják őket, a következő futásban azok is kapnak kérdést."
    )


def template_questions_note(reason: str) -> str:
    """Why the questions come from the template and not from the model."""
    why = TEMPLATE_QUESTIONS.get(reason, "a modell kérdései nem voltak használhatók")
    return f"A kérdéseket sablonból készítettem, mert {why}."


def slot_row(day: str, start: str, end: str, participants: str) -> str:
    """One offered time: the day, the hours and the interviewers."""
    return f"- {day} {start}–{end} ({participants})"


def invitation_sent(outbox_id: str, sent_at: str) -> str:
    """The receipt of a letter that went out."""
    return f"{INVITATION_SENT} Nyugta: {outbox_id}, {sent_at}."
