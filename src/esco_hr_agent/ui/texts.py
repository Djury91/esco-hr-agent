"""Every Hungarian text of the UI, in one place (DESIGN 11.2, 14.4).

The word "hiányzik" is never used for a skill (STATUS Q69). The two sentences of the footer are
fixed by the ESCO terms of use and by the legal frame; a test compares them letter by letter.
"""

from collections.abc import Sequence

# --- page ---------------------------------------------------------------------------------------

PAGE_TITLE = "ESCO HR-asszisztens"
MOCK_BADGE = (
    "MOCK mód: a válaszokat nem valódi nyelvi modell adja, hanem előre megírt, egyszerű szabályok."
)
FOOTER_ESCO = (
    "Ez a szolgáltatás az Európai Bizottság ESCO osztályozását használja. "
    "Az adatok a v1.2.1 kiadás magyar és angol nyelvű, átalakított részhalmazai."
)
FOOTER_AI = "Mesterséges intelligenciával dolgozó döntéstámogató eszköz. A döntést ember hozza."

# --- the service --------------------------------------------------------------------------------

NOT_READY = "A szolgáltatás még nem kész:"
RETRY = "Újrapróbálom"
SESSION_EXPIRED = (
    "A munkamenet lejárt, ezért újat nyitottam. Az önéletrajzokat újra fel kell tölteni."
)

# --- sidebar ------------------------------------------------------------------------------------

SIDEBAR_CVS = "Önéletrajzok"
UPLOAD_LABEL = "Önéletrajz feltöltése (szövegfájl)"
PASTE_LABEL = "Vagy illeszd be az önéletrajz szövegét"
PASTE_BUTTON = "Beillesztett szöveg hozzáadása"
SAMPLES_HEADER = "Bemutató önéletrajzok"
SAMPLE_LABEL = "Minta"
SAMPLE_BUTTON = "Minta hozzáadása"
SAMPLES_NOTE = (
    "Kitalált (szintetikus) önéletrajzok a kipróbáláshoz, valódi személyes adat nélkül. "
    "A „Minta hozzáadása” úgy tölti fel a kiválasztottat, mintha te töltötted volna fel."
)
SAMPLES_UNAVAILABLE = "A bemutató önéletrajzok most nem érhetők el."
#: the API's ceiling: the letters of the aliases go from A to E (`Settings.max_cvs`)
MAX_CVS = 5
CVS_NOTE = (
    "A betűjelet a feltöltés sorrendje adja. A nevet és az elérhetőséget a rendszer kitakarja a "
    "modell elől, és a jelölteket betűjellel hasonlítja össze, hogy a név, a nem vagy az életkor "
    "ne befolyásolja. A valódi név csak a meghívó küldésekor kerül vissza, a jóváhagyásod után."
)
CACHED_NOTE = (
    "Az „előre feldolgozva” önéletrajz készségei már a gyorsítótárban vannak (a bemutató "
    "önéletrajzokat előre feldolgoztuk), ezért nem kell rá várni."
)
CVS_FULL = (
    f"Elérted a legfeljebb {MAX_CVS} önéletrajzot. Újat az „Új munkamenet” után adhatsz hozzá."
)
NOT_UTF8 = "A fájl nem UTF-8 kódolású szöveg."
EMPTY_CV = "Az önéletrajz szövege üres."
ALREADY_PROCESSED = "előre feldolgozva, nem kell rá várni"


def uploaded_header(count: int) -> str:
    return f"Feltöltött önéletrajzok ({count} / {MAX_CVS})"


def cv_line(alias: str, estimated: str, sample: str | None) -> str:
    """A CV of the list; a demo sample names itself, so the user knows which letter it got."""
    if sample is None:
        return f"{alias} ({estimated})"
    return f"{alias}: {sample} (minta; {estimated})"


def estimate(seconds: int) -> str:
    """The expected time to read a CV; 0 seconds means that it is in the cache already."""
    if seconds <= 0:
        return ALREADY_PROCESSED
    return f"becsült feldolgozási idő: kb. {max(1, round(seconds / 60))} perc"


MODEL_LINE = "Modell"
HW_LINE = "Hardverprofil"
NEW_SESSION = "Új munkamenet"

QUICK_HEADER = "Gyorsgombok"
QUICK_JOB = "Kit keresel?"
QUICK_JOB_FIELD = "Az állás leírása"
QUICK_JOB_SEND = "Keresés indítása"
QUICK_MATCH = "CV-k illesztése"
QUICK_SKILLS = "CV-k készségei"
QUICK_INTERVIEW = "Interjú előkészítése"
NEEDS_OCCUPATION = "Előbb válassz foglalkozást: írd le, milyen munkakört keresel."
FEATURE_UNAVAILABLE = "Ez a gomb ebben a változatban még nem működik."
MATCH_MESSAGE = "Illeszd a feltöltött önéletrajzokat a kiválasztott foglalkozáshoz."
SKILLS_MESSAGE = "Mutasd meg, milyen készségek szerepelnek a feltöltött önéletrajzokban."
INTERVIEW_MESSAGE = "Készítsd elő az interjút a kiválasztott foglalkozáshoz."
REVISE_MESSAGE = "Módosítom a kiválasztott foglalkozást."


def for_occupation(button: str, occupation: str) -> str:
    """The label of a quick button that names the occupation it will work on."""
    return f"{button}: {occupation}"


MONTHS = (
    "január",
    "február",
    "március",
    "április",
    "május",
    "június",
    "július",
    "augusztus",
    "szeptember",
    "október",
    "november",
    "december",
)
WEEKDAYS = ("hétfő", "kedd", "szerda", "csütörtök", "péntek", "szombat", "vasárnap")

# --- the skill confirmation table (DESIGN 11.3) -------------------------------------------------

TABLE_HEADER = "Készségek megerősítése"
TABLE_NOTE = (
    "A rendszer a CV sorait a foglalkozás kötelező készségeihez illesztette, de ezek csak "
    "javaslatok. A „Döntésre vár” sorokban te döntöd el, hogy a CV hivatkozott sora bizonyítja-e a "
    "készséget; a többi sorral nincs teendőd, csak ha nem értesz egyet. A rendszer a döntéseidből "
    "nem tanul. A lefedettséget és az összehasonlítást csak a megerősített bizonyítékból számolom, "
    "a mentés után."
)
ROW_QUESTION = "Bizonyítja a CV ezt a készséget?"
NONE_WAITING = "Nincs döntésre váró sor."
CONFIRMED_NOTE = "Ezekkel nincs teendőd. Ha nem értesz egyet, fordítsd át, és mentsd el."
NOT_FOUND_NOTE = (
    "Ezekkel nincs teendőd. Ha a CV mégis bizonyítja valamelyiket, válaszd az „Igen”-t, és add meg "
    "a sor számát."
)
OPTIONAL_NOTE = (
    "Az opcionális készségek nem kötelezők, ezért nem kell átnézni őket, és a jelöltek sorrendjét "
    "sem változtatják: így egy át nem nézett sor senkit nem sorol hátrébb. Az összehasonlító "
    "tábla „Opcionális” oszlopában jelöltenként látod, hány van meg belőlük."
)
NOT_FOUND_IN_CV = "nem találtam rá bizonyítékot a CV-ben"
STATE_LABELS = {
    "confirmed": "megvan",
    "pending": "megerősítésre vár",
    "not_found": NOT_FOUND_IN_CV,
}
DECISION_LABELS = {"has": "Igen, bizonyítja", "has_not": "Nem bizonyítja", "later": "Később"}
REST_NOT_PROVEN = "A többi nem bizonyított"
REST_HELP = (
    "A még „Később” állapotú, megerősítésre váró kötelező sorokat „Nem bizonyítja” állapotra "
    "állítja. Nem ment el semmit."
)
OPTIONAL_HEADER = "Opcionális készségek"
LINE_LABEL = "A CV sora"
LINE_MISSING = "Add meg a CV sorának számát, enélkül nem küldöm el ezt a döntést."
LINE_UNKNOWN = "Ilyen számú sor nincs az önéletrajzban."
LINE_SUSPECT = (
    "Ezt a sort a minta-ellenőrzés utasításgyanúsnak jelölte. "
    "A mintalista tévedhet, a döntés a tiéd."
)
CV_HEADER = "Az önéletrajz maszkolt, számozott szövege"
CV_SUSPECT_MARK = "[gyanús sor]"
CV_UNREAD_MARK = "[nem dolgoztam fel]"
CV_UNAVAILABLE = "Az önéletrajz szövegét most nem tudtam lekérni."
CV_RETRY = "Újra lekérem"
SAVE = "Döntések mentése"
SAVE_ALL = "Minden jelölt döntéseinek mentése"
NEW_MATCH = "Új illesztés indítása"
CANDIDATE_BLOCKED = "Ezt az önéletrajzot nem tudtam kiértékelni, ezért nincs hozzá lista."
STALE_OCCUPATION = (
    "Közben másik foglalkozás lett kiválasztva, ezért ez a lista már nem menthető. "
    "Indíts új illesztést."
)
STALE_NOT_ASSESSED = (
    "Ehhez a foglalkozáshoz az egyik önéletrajzot még nem értékeltem, ezért a lista nem menthető. "
    "Indíts új illesztést."
)
SAVE_REFUSED = (
    "A köteg hibás, ezért semmit nem mentettem el. A döntéseid megmaradtak: "
    "javítsd őket, aztán mentsd újra."
)
BATCH_PROBLEMS = {
    "unknown_line": "ilyen sor nincs az önéletrajzban",
    "line_required": "add meg a CV sorának számát",
    "foreign_skill": "ez a készség nem tartozik a foglalkozáshoz",
    "unknown_cv": "ez az önéletrajz nem tartozik a munkamenethez",
    "duplicate": "ugyanarra a készségre kétszer is érkezett döntés",
}
UNKNOWN_PROBLEM = "a kérés ezen a ponton hibás"
NOT_FOUND_QUESTIONS = (
    "Interjúkérdések azokhoz a kötelező készségekhez, amelyekre nem találtam rá bizonyítékot "
    "a CV-ben:"
)
COMPARISON_HEADER = "Összehasonlítás"
COMPARISON_COLUMNS = ("Helyezés", "Jelölt", "Kötelező lefedettség", "Opcionális (megvan / összes)")
TIE = "holtverseny"
COMPARISON_NOTE = (
    "Az opcionális készségek csak tájékoztatnak, a sorrendet nem befolyásolják. A döntést te hozod."
)


def found_intro(candidates: int, skills: int) -> str:
    return (
        f"{candidates} önéletrajzban {skills} kötelező készséghez találtam lehetséges "
        "bizonyítékot. Nézd át őket; a lefedettséget és az összehasonlítást utána számolom ki."
    )


def candidate_status(alias: str, done: int, total: int, unsaved: int) -> str:
    """Where a candidate stands: the required rows that need no decision any more, the ones that
    wait, and the decisions that are not saved yet."""
    decided = f"{alias}: {done} / {total} kötelező készség eldöntve"
    waiting = total - done
    if waiting:
        unsaved_part = f", {unsaved} elmentetlen döntés" if unsaved else ""
        return f"{decided}, {waiting} vár döntésre{unsaved_part}."
    if unsaved:
        return f"{decided}, {unsaved} elmentetlen döntés: mentsd el."
    return f"{decided} és elmentve."


def waiting_header(count: int) -> str:
    return f"Döntésre vár ({count})"


def not_found_header(count: int) -> str:
    return f"Nem találtam rá bizonyítékot a CV-ben ({count})"


def confirmed_header(count: int) -> str:
    return f"Megvan ({count})"


def optional_header(count: int) -> str:
    return f"{OPTIONAL_HEADER} ({count})"


def evidence_line(number: int, text: str) -> str:
    return f"{number}. sor: {text}"


def unsaved(count: int) -> str:
    return f"{count} elmentetlen döntés"


def saved(count: int) -> str:
    return f"Elmentettem {count} döntést."


def suspect_candidate(alias: str, numbers: list[int]) -> str:
    lines = ", ".join(str(number) for number in numbers)
    return (
        f"{alias}: a minta-ellenőrzés a CV {lines}. sorát utasításgyanúsnak jelölte, ezért "
        "a modellnek nem adtam át. Ha szerinted ártalmatlan, te megjelölhetsz rajta készséget; "
        "a döntés a tiéd."
    )


def coverage(matched: int, total: int, percent: int) -> str:
    return f"Megerősített bizonyíték: {matched} / {total} kötelező készségre ({percent}%)."


def unread_note(count: int) -> str:
    if count <= 0:
        return "Az önéletrajzot nem tudtam végigolvasni, ezért a lefedettséget nem számolom ki."
    return (
        f"Az önéletrajz {count} sorát nem tudtam feldolgozni, ezért a lefedettséget nem "
        "számolom ki. A sorokat megjelöltem a szövegben."
    )


NO_SKILL_NOTE = (
    "Ebből az önéletrajzból nem sikerült készséget kinyernem, ezért nincs lefedettségi szám."
)


def waiting_block(alias: str, rows: int) -> str:
    return f"{alias}: még {rows} sor vár döntésre, ezért nem hasonlítom össze a jelölteket."


def unread_block(alias: str) -> str:
    return f"{alias}: az önéletrajzot nem olvastam végig, ezért nem hasonlítom össze a jelölteket."


def no_skill_block(alias: str) -> str:
    return f"{alias}: nem találtam benne készséget, ezért nem hasonlítom össze a jelölteket."


def blocked_block(alias: str) -> str:
    return f"{alias}: nem sikerült kiértékelni, ezért nem hasonlítom össze a jelölteket."


def problem_line(alias: str, skill: str, problem: str) -> str:
    return f"{alias}, {skill}: {problem}"


# --- chat ---------------------------------------------------------------------------------------

CHAT_PLACEHOLDER = "Írd le, milyen munkakört keresel"
WORKING = "Dolgozom a válaszon…"
STATUS_NOTES = {
    "no_result": "Erre most nincs találat.",
    "needs_input": "A válaszhoz még kell valami tőled.",
    "unavailable": "A szolgáltatás most nem tudott válaszolni.",
    "rejected": "Ezt a kérést nem dolgoztam fel.",
}
CITATIONS_HEADER = "Források"
OPEN_ESCO = "Megnyitás az ESCO oldalán"
#: the kind of an ESCO page, as its portal address names it
PAGE_KINDS = {"occupation": "foglalkozás", "skill": "készség"}
OTHER_PAGE = "ESCO-oldal"


def open_esco(kind: str | None, numbers: Sequence[int]) -> str:
    """The button of one ESCO page under the sources: what it opens and which sources are on it
    (T-56: the facts of one occupation share its page, so they share one button)."""
    listed = ", ".join(str(number) for number in numbers)
    return f"{OPEN_ESCO} ({PAGE_KINDS.get(kind or '', OTHER_PAGE)}; források: {listed})"


DROPPED_NOTE = "Néhány mondatot kihagytam, mert nem tudtam hivatkozással ellenőrizni."

# --- the occupation -----------------------------------------------------------------------------

SELECTED_OCCUPATION = "Kiválasztott foglalkozás"
FALLBACK_OCCUPATION = "a kiválasztott foglalkozás"
ENGLISH_NAME = "angol megnevezés"
REVISE = "Módosítom"
CHOICE_HEADER = "Foglalkozás megerősítése"
CHOICE_LABEL = "Foglalkozás"
CHOICE_NONE = "Egyik sem ezek közül"
CHOICE_CONTINUE = "Folytatás"
ISCO = "ISCO-kód"

# --- panels -------------------------------------------------------------------------------------

STEPS_HEADER = "Az ágens lépései"
STEPS_SCOPE = "A legutóbbi kérés lépései."


def session_usage(calls: int, prompt_tokens: int, output_tokens: int) -> str:
    """The model use of the session so far, under the steps of the last request (T-56)."""
    return (
        f"A munkamenet eddig: {calls} LLM-hívás, {prompt_tokens} / {output_tokens} token "
        "(bemenet / kimenet)"
    )


PLAN_HEADER = "Terv"
PLAN_PENDING = "Készül a terv…"
NO_STEPS = "Még nem indult lépés."
RAG_HEADER = "RAG eredmény"
NO_SEARCH = "Még nem volt keresés."
SIMILARITY_NOTE = "Hasonlóság, nem valószínűség."
KEYWORD_ONLY = "csak kulcsszavas találat"
RETRIES = "Újrapróbálások száma"
RETRY_NOTE = (
    "Újrapróbálás csak a foglalkozás keresésénél van: ha az első keresés nem talál megbízható "
    "egyezést, a modell átfogalmazza. Ugyanaz a keresés mindig ugyanazt a listát adja."
)
ATTEMPT = "kísérlet"
REWRITTEN = "átfogalmazva"
IN_ENGLISH = "angolul"
VERDICT = "Ítélet"
VERDICTS = {
    "exact": "pontos egyezés",
    "ambiguous": "megerősítésre vár",
    "insufficient": "nincs megbízható egyezés",
}
UNKNOWN_VERDICT = "ismeretlen ítélet"
KINDS = {"occupation": "foglalkozás", "skill": "készség"}
SKILL_SEARCHES_NOTE = (
    "Minden feltöltött CV minden kifejezéséhez egy keresés: a „Jelölt” oszlop mondja meg, melyik "
    "CV-ből jön, a többi oszlop a legjobb ESCO-készség találata. Ezekből áll össze a jelöltek "
    "készséglistája: illesztésnél a „Készségek megerősítése” tábla, munkakör nélkül „A CV-k "
    "készségei”."
)
COLUMNS_SKILL_SEARCHES = (
    "Jelölt",
    "Kifejezés",
    "Első találat",
    "Hasonlóság",
    "Ítélet",
    "Találatok",
)


def skill_searches(count: int) -> str:
    return f"Készségkeresések a CV-k kifejezéseire ({count})"


NODE_LABELS = {
    "guard_input": "Bemenet ellenőrzése",
    "plan": "Tervezés",
    "resolve_occupation": "Foglalkozás keresése",
    "select_occupation": "Foglalkozás kiválasztása",
    "assess_candidate": "Jelölt értékelése",
    "compose_answer": "Válasz összeállítása",
    "formulate_query": "Lekérdezés megfogalmazása",
    "hybrid_retrieve": "Keresés",
    "grade": "Találatok értékelése",
}
STEP_RUNNING = "fut"
STEP_DONE = "kész"
SUBGRAPH_PREFIX = "↳ "
COLUMNS_STEPS = (
    "Lépés",
    "Állapot",
    "Idő (ms)",
    "LLM-hívás",
    "Token (be / ki)",
    "Várakozás (ms)",
    "Újrapróbálás",
    "5xx hiba",
)
COLUMNS_HITS = ("Rang", "Név", "URI", "Hasonlóság (koszinusz)", "Nyelv")

# --- errors of the API --------------------------------------------------------------------------

UNREACHABLE = "Az API nem érhető el. Nézd meg, hogy fut-e, aztán próbáld újra."
TIMEOUT = "Az API nem válaszolt időben. Próbáld újra."
NOT_FOUND = "A munkamenet vagy a futás nem található, valószínűleg lejárt."
BUSY = "Még fut az előző kérés."
TOO_LARGE = "A kérés túl nagy: legfeljebb 1 MB lehet."
UNSUPPORTED = "Ezt a tartalomtípust az API nem fogadja el."
INVALID = "Az API nem fogadta el a kérést: ellenőrizd a megadott adatokat."
SERVER_ERROR = "Az API belső hibát jelzett. Próbáld újra később."
SERVICE_UNAVAILABLE = "A szolgáltatás most nem érhető el. Próbáld újra később."
PROTOCOL = "Az API válaszát nem tudtam értelmezni."
STREAM_BROKEN = "A kapcsolat megszakadt, mielőtt a válasz megérkezett."
NO_FINAL = "A futás lezárás nélkül véget ért, ezért nincs válasz. Próbáld újra."
UNEXPECTED = "Váratlan hiba történt a felületen. Próbáld újra."
UNSAVED_LOST = "Egy új illesztés elveti az elmentetlen döntéseidet, ezért előbb mentsd el őket."
NO_COMPARISON = "Az összehasonlítás most nem érhető el."
RUN_CUT = (
    "A futás megszakadt, mert közben újra kattintottál. A választ nem láttam; ha kell, kérd újra."
)
INVALID_DETAILS = {
    "no_earlier_choice": "Még nincs korábbi választásod, amit módosíthatnál.",
    "not_offered": "Ez a választás nem szerepelt a felajánlott lehetőségek között.",
    "not_asked": "A futás most nem foglalkozás-választásra vár.",
    "not_supported": "Ezt a funkciót ez a változat még nem támogatja.",
    "unknown_interviewer": "Ez az interjúztató nem szerepel a naptárak között.",
}
#: the 422 kinds of an approval (`resume` with `approval`), by the kind the API names
APPROVAL_DETAILS = {
    "time_line_changed": ("Az időpont sorát nem lehet átírni. Másik időponthoz kérj új időpontot."),
    "hash_mismatch": (
        "Ez a piszkozat már nem érvényes. Kérj új levelet az „Interjú előkészítése” gombbal."
    ),
    "empty": "A levél szövege nem lehet üres.",
    "not_encodable": "A levél olyan karaktert tartalmaz, amelyet nem tudok elküldeni.",
    "not_asked": "A futás most nem jóváhagyásra vár.",
}

# --- the interview: settings, sheet, approval, outbox (DESIGN 11.2; T-36) ------------------------

INTERVIEW_SETTINGS = "Interjú-beállítások"
CALENDARS_LABEL = "Interjúztatói naptárak"
CALENDARS_HELP = "Ha egyet sem választasz, az összes naptárat figyelembe veszem."
CALENDARS_UNAVAILABLE = "A naptárak listáját most nem tudtam lekérni."
CALENDARS_RETRY = "Naptárak újra lekérése"
DURATION_LABEL = "Az interjú hossza (perc)"
HIGHLIGHT_LABEL = "Kiemelt készségek (legfeljebb 5)"
HIGHLIGHT_NEEDS_OCCUPATION = "A kiemelt készségek a kiválasztott foglalkozás kötelező készségei."
CANDIDATE_LABEL = "Az interjú jelöltje"
# Streamlit's own placeholders are English ("Choose options"); STATUS Q199.
PICK_MANY = "Válassz egyet vagy többet"
PICK_ONE = "Válassz egyet"
CANDIDATE_NEEDED = "Több önéletrajz van feltöltve: válaszd ki, kiről szóljon az interjú."

INTERVIEW_TAB = "Interjú"
OUTBOX_TAB = "Kimenő levelek (mock)"
NO_SHEET = "Még nincs interjú-lap. Az „Interjú előkészítése” gombbal kérhetsz egyet."
SHEET_HEADER = "Interjú-lap"
OFFERED_SLOTS = "Javasolt időpontok"
QUESTIONS_HEADER = "Interjúkérdések"
NO_QUESTIONS = "Ehhez az interjúhoz most nincs kérdés."
SOURCE_LABELS = {"llm": "nyelvi modell írta", "template": "sablonból"}
UNKNOWN_SOURCE = "ismeretlen forrás"
SENT_NOTE = "A levelet elküldtem (mock postaláda)"
SENT_WHERE = "A levelet a „Kimenő levelek (mock)” fülön látod, a fülsorban az „Interjú” mellett."


def pending_note(count: int) -> str:
    return f"{count} kötelező készségre nem készült kérdés, mert a döntésük még függőben van."


APPROVAL_HEADER = "Jóváhagyás"
APPROVAL_INTRO = (
    "A levél csak a te jóváhagyásod után megy el. Nézd át, és ha kell, javítsd a lenti "
    "„A levél szövege (szerkeszthető)” mezőben."
)
RECIPIENT = "Címzett"
SUBJECT = "Tárgy"
LETTER_LABEL = "A levél szövege (szerkeszthető)"
VERIFIED_TIME_HEADER = "Ellenőrzött időpont:"
VERIFIED_TIME_NOTE = (
    "Ezt az időpontot egyeztettem a naptárakkal, és az „Időpont:” sort nem lehet átírni. "
    "A levél többi részében szereplő időpontot nem ellenőrzöm: ha az eltér ettől, "
    "az ellenőrzött időpont az érvényes."
)
PROTECTED_LINE = "A levél időpont-sora (nem írható át):"
NO_VERIFIED_TIME = "A piszkozatban nem találtam ellenőrzött időpontot, ezért nem küldhető el."
NO_RECIPIENT = (
    "Ehhez a jelölthöz nincs e-mail-cím a CV-ben, ezért a levelet nem tudom elküldeni. "
    "A szöveget kimásolhatod."
)
DRAFT_MISSING = "A piszkozat még nem töltődött be, ezért most nem lehet jóváhagyni."
APPROVE = "Jóváhagyom és elküldöm"
REJECT = "Elutasítom"
APPROVED_SHOWN = "Jóváhagyom és elküldöm a meghívót."
REJECTED_SHOWN = "Elutasítom a meghívót."

OUTBOX_NOTE = (
    "Ez egy mock postaláda: a levelek nem mennek ki valódi címre. A lista a levél tárgyát, "
    "időpontját, a címzett helyettesítőjét és a küldés idejét mutatja; a levél szövegét és a "
    "címet nem."
)
OUTBOX_REFRESH = "Lista frissítése"
OUTBOX_NOT_LOADED = "A lista még nincs betöltve."
OUTBOX_EMPTY = "Még nem küldtem el levelet."

CV_SKILLS_HEADER = "A CV-k készségei"
CV_SKILLS_NOTE = (
    "Jelöltenként a CV-ből kiolvasott készségek: a javasolt ESCO-készség, alatta a bizonyító "
    "CV-sor. Ezek javaslatok, nem megerősített készségek. Lefedettséget és összehasonlítást "
    "ehhez a listához nem számolok."
)
SUGGESTION_MARK = "javaslat"
UNMATCHED_HEADER = "Nem találtam hozzá ESCO-készséget:"
CV_SKILLS_NONE = "Ebből az önéletrajzból nem találtam készséget."

RETRY_RUN = "Újra"
