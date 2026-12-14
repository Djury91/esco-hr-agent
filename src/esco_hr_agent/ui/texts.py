"""Every Hungarian text of the UI, in one place (DESIGN 11.2, 14.4).

The word "hiányzik" is never used for a skill (STATUS Q69). The two sentences of the footer are
fixed by the ESCO terms of use and by the legal frame; a test compares them letter by letter.
"""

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
SAMPLES_UNAVAILABLE = "A bemutató önéletrajzok most nem érhetők el."
UPLOADED_HEADER = "Feltöltött önéletrajzok"
NOT_UTF8 = "A fájl nem UTF-8 kódolású szöveg."
EMPTY_CV = "Az önéletrajz szövege üres."
ALREADY_PROCESSED = "már fel van dolgozva"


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
FEATURE_UNAVAILABLE = "Ez a funkció ebben a változatban még nem érhető el."
MATCH_MESSAGE = "Illeszd a feltöltött önéletrajzokat a kiválasztott foglalkozáshoz."
SKILLS_MESSAGE = "Mutasd meg, milyen készségek szerepelnek a feltöltött önéletrajzokban."
INTERVIEW_MESSAGE = "Készítsd elő az interjút a kiválasztott foglalkozáshoz."
REVISE_MESSAGE = "Módosítom a kiválasztott foglalkozást."


def for_occupation(button: str, occupation: str) -> str:
    """The label of a quick button that names the occupation it will work on."""
    return f"{button}: {occupation}"


# --- chat ---------------------------------------------------------------------------------------

CHAT_PLACEHOLDER = "Írd le, milyen munkakört keresel"
WORKING = "Dolgozom a válaszon…"
STATUS_NOTES = {
    "no_result": "Erre most nincs találat.",
    "needs_input": "A válaszhoz még kell valami tőled.",
    "unavailable": "A szolgáltatás most nem tudott válaszolni.",
    "rejected": "A bemenetet nem tudtam feldolgozni.",
}
CITATIONS_HEADER = "Források"
OPEN_ESCO = "Megnyitás az ESCO oldalán"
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
PLAN_HEADER = "Terv"
PLAN_PENDING = "Készül a terv…"
NO_STEPS = "Még nem indult lépés."
RAG_HEADER = "RAG eredmény"
NO_SEARCH = "Még nem volt keresés."
SIMILARITY_NOTE = "Hasonlóság, nem valószínűség."
KEYWORD_ONLY = "csak kulcsszavas találat"
RETRIES = "Újrapróbálások száma"
VERDICT = "Ítélet"
VERDICTS = {
    "exact": "pontos egyezés",
    "ambiguous": "megerősítésre vár",
    "insufficient": "nincs megbízható egyezés",
}
UNKNOWN_VERDICT = "ismeretlen ítélet"
KINDS = {"occupation": "foglalkozás", "skill": "készség"}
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
INVALID_DETAILS = {
    "no_earlier_choice": "Még nincs korábbi választásod, amit módosíthatnál.",
    "not_offered": "Ez a választás nem szerepelt a felajánlott lehetőségek között.",
    "not_asked": "A futás most nem foglalkozás-választásra vár.",
    "not_supported": "Ezt a funkciót ez a változat még nem támogatja.",
}
