# T-26 – Streamlit felület I: kliens, csevegés, oldalsáv, lépés- és RAG-panel, foglalkozás-választás

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-23, T-25 |
| Állapot | new |
| Ág | `feat/t-26-felulet-alap` |
| Design-hivatkozás | `docs/DESIGN.md` § 8 (MOCK jelzés), 11.2, 14.4 (lábléc), 4.3 (visszakérdezés); STATUS Q43 |

## Cél

A felhasználó a Streamlit felületen csevegni tud, CV-t tölt fel vagy választ, látja az ágens lépéseit és a
RAG-eredményt élőben, és az `ambiguous` foglalkozás-keresést választógombbal dönti el. A felület az API-t
hívja HTTP-n, ahogy a terheléses kliens is.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/ui/__init__.py`, `app.py`, `client.py` (az API HTTP-kliense, SSE-olvasóval),
  `chat.py`, `sidebar.py`, `panels.py`, `occupation_choice.py`, `texts.py`
- `pyproject.toml`, `uv.lock` (`ui` csoport: `streamlit==1.68.*`, `httpx`; **nincs** ML-függőség)
- `tests/ui/test_client.py`, `tests/ui/test_app.py`, `tests/ui/test_occupation_choice.py`,
  `tests/ui/test_ui_imports.py`

Nem része a kártyának:

- A készség-megerősítési táblázat (T-27). Jóváhagyás- és interjúlap (T-36). A korlátozott mód jelzése
  (T-36).

## Elfogadási kritériumok

- **AC-1:** `ApiClient(base_url)`: `create_session()`, `upload_cv(session_id, text)`,
  `stream_message(session_id, payload)` (az SSE-t szótárakká olvassa: `event`, `data`),
  `resume(thread_id, value)`, `get_run(thread_id)`, `ready()`. A tesztekben `httpx.MockTransport` adja az
  API-t.
- **AC-2:** A csevegés magyar felülettel megy: bemenet, a válasz egyben jelenik meg a `final` esemény után
  (nem szavanként; DESIGN 8.3), a `status` szerinti jelzéssel; hiba esetén a `error` esemény szövege.
- **AC-3:** Oldalsáv: CV-feltöltés szövegfájlból/szövegből, a beépített minták (`data/synthetic/cvs/` a
  manifest szerint) közül választás, a futó modell és a hardverprofil kiírása (a `/ready` válaszból), az
  új CV mellett a becsült idő (~2 perc/CV), és négy gyorsgomb a négy használati esetre, amelyek
  `intent_hint`-et küldenek (`job_profile`, `cv_match`, `cv_skills`, `interview_prep`).
- **AC-4:** A gyorsgombok közül az 1. szeletben elérhetetlen funkciók (`cv_skills`, `interview_prep`) a
  `/ready` `features` mezője szerint le vannak tiltva és magyarázzák miért.
- **AC-5:** „Az ágens lépései” panel: felül a terv részfeladatai (`plan.subtasks`), alatta a csomópontok
  sorrendje élőben, időtartammal, LLM-hívásokkal, tokenekkel, várakozással (`queue_ms`) és újrapróbálással; a `Send`-ágak jelöltenként; az 5xx hibák is
  megjelennek.
- **AC-6:** „RAG eredmény” panel: a kipróbált lekérdezések, a találatok (név, URI, rang, koszinusz-hasonlóság
  „hasonlóság, nem valószínűség” felirattal, nyelv), az ítélet magyarul (pontos egyezés / megerősítésre vár /
  nincs megbízható egyezés) és az újrapróbálások száma.
- **AC-7:** Foglalkozás-megerősítés (`interrupt` esemény): 5 jelölt választógombbal, mindegyiknél a magyar
  név, az ISCO-kód, a leírás első mondata és az ESCO-link, plusz „egyik sem”. A választás a `resume`
  végpontot hívja `{"clarify": {"choice": <uri vagy "none">}}` értékkel.
- **AC-8:** Pontos egyezésnél a felület nem kérdez, de az elfogadott foglalkozás mellett ott a
  „módosítom” gomb, amely `reselect=true`-val új futást indít, és ugyanazt a választólistát nyitja.
- **AC-9 (negatív):** Ha az API 422-t ad a folytatásra, a felület hibaüzenetet mutat, és a választás
  továbbra is nyitva marad.
- **AC-10:** Mock módban (a `/ready` `mock: true`) minden oldalon jól látható „MOCK” jelzés áll (nem
  kikapcsolható).
- **AC-11:** Lábléc: „Ez a szolgáltatás az Európai Bizottság ESCO osztályozását használja. Az adatok a v1.2.1
  kiadás magyar és angol nyelvű, átalakított részhalmazai.” és „Mesterséges intelligenciával dolgozó
  döntéstámogató eszköz. A döntést ember hozza.” Szó szerint.
- **AC-12 (negatív):** Az `ui` csomag importja nem húz be ML-függőséget: `onnxruntime`, `qdrant_client`,
  `bm25s`, `tokenizers`, `langgraph` nem importálódik (a teszt egy tiszta alfolyamatban ellenőrzi
  `sys.modules`-t).
- **AC-13:** Az elérhetetlen API-nál (kapcsolódási hiba) a felület magyar hibaüzenetet ad, nem kivételt.
- **AC-14 (negatív):** A `cv_match` és az `interview_prep` gomb tiltott, amíg a munkamenetnek nincs kiválasztott
  foglalkozása; utána a gomb megnevezi, melyikre indul. A beírt szöveg kérésében nincs `intent_hint` (STATUS Q113).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/ui/test_client.py` | minden metódus; SSE-értelmezés töredezett csomagokkal | mock |
| AC-2 | `tests/ui/test_app.py` | `AppTest`: üzenet → válasz; `error` | mock |
| AC-3 | `tests/ui/test_app.py` | oldalsáv elemei; `intent_hint` a kérésben | mock |
| AC-4 | `tests/ui/test_app.py` | letiltott gombok | mock |
| AC-5 | `tests/ui/test_app.py` | lépések panel adatai | mock |
| AC-6 | `tests/ui/test_app.py` | RAG-panel szövegei | mock |
| AC-7 | `tests/ui/test_occupation_choice.py` | öt opció; „egyik sem”; folytatás hívása | mock |
| AC-8 | `tests/ui/test_occupation_choice.py` | „módosítom” | mock |
| AC-9 | `tests/ui/test_occupation_choice.py` | 422 | mock |
| AC-10 | `tests/ui/test_app.py` | MOCK jelzés | mock |
| AC-11 | `tests/ui/test_app.py` | lábléc szövege | mock |
| AC-12 | `tests/ui/test_ui_imports.py` | `sys.modules` | mock |
| AC-13 | `tests/ui/test_client.py` | `ConnectError` | mock |
| AC-14 | `tests/ui/test_app.py` | tiltott gomb foglalkozás nélkül; megnevezett foglalkozás; szabad szöveg hint nélkül | mock |

## Megjegyzések az implementálónak

- A teszteléshez a Streamlit `streamlit.testing.v1.AppTest`-je használható; a pontos API-t a telepített
  1.68-ban ellenőrizd. Az API-kliens injektálható (alapértelmezés `API_URL` környezeti változó).
- Pontosítás: a `/ready` válasz `features` mezője (T-22) a DESIGN-ban nincs; ha a T-22-ben nem készült el, ez a
  kártya adja hozzá (kis módosítás az `api/ready.py`-ban, jelezd a naplóban).
- A gombok és szövegek a `ui/texts.py`-ban vannak, magyarul; a „hiányzik” szót a készségekre ne használd
  (STATUS Q69).
- A hosszú SSE-folyam miatt a megjelenítés az események szerint frissül; a végleges szöveg a `final` után
  jelenik meg.
- **A gyorsgombok a már kiválasztott foglalkozásra szólnak** (STATUS Q113, AC-14): a `cv_match` és az `interview_prep` gomb addig tiltott, amíg nincs kiválasztott foglalkozás; a gomb felirata vagy súgója megnevezi, melyikre indul; a gomb állandó szöveget küld, nem a beviteli mező tartalmát. A beírt szabad szöveg mindig `intent_hint` nélkül megy, mert hinttel a terv modell nélkül készül, és az üzenetben megnevezett új foglalkozást senki nem olvassa ki.
- Az események mezői: `api/schemas.py` (`NodeStart` … `RunError`), mindegyikben ott a `thread_id`. A `rag` és a `candidate` a csomópontjuk `node_end`-je előtt jön. A `node_end` hívásai az algráfét is tartalmazzák: szintenként (`parent`) összegezz, ne szintek között. Az `error` mindig záró esemény; a futás közben rögzített hibák a `final.errors`-ban vannak.
- A T-23-ból: az SSE-folyamban `: ping` megjegyzéssorok is jönnek, amíg egy hosszú hívás tart; az olvasó ezeket hagyja ki. Ha a felület bontja a kapcsolatot, a futás leáll.
- Egy munkamenetben egyszerre egy futás mehet (T-23): a küldés és a gombok futás közben tiltottak. Ha a felhasználó megszakít egy futást és rögtön
  újat indít, a szerver még egy pillanatig foglalt lehet: 409-re a kliens rövid szünettel legfeljebb 2 másodpercig újrapróbál, utána ezt írja
  ki: „Még fut az előző kérés.”

## Pontosítások (2026-12-14, a kész kódhoz igazítva)

Az alábbiak felülírják a fenti AC-k érintett részeit.

**API-kiegészítés (ez a kártya végzi)**

- A `/ready` ma nem adja meg a modellt és a hardverprofilt (AC-3 ezt kéri). Két új mező: `model` (`label`, `digest`; `ModelView`) és `hw_profile`.
  Fájlok: `api/schemas.py`, `api/ready.py`, a meglévő `/ready` tesztek bővítése. Más API-változás nincs.

**Mit küldenek a gombok**

- **„Kit keresel?” (`job_profile`):** ennél a hintnél az egész üzenet a keresőkérdés, ezért állandó szöveg nem mehet. A gomb szövegmezőt nyit („Az állás
  leírása”), és annak tartalmát küldi `intent_hint: job_profile`-lal. Üresen nem küld.
- **`cv_match`, `interview_prep`:** állandó szöveg és hint; a foglalkozás a munkamenetből jön (Q113).
- **„módosítom” (AC-8):** `reselect: true` mellett is az üzenet a keresőkérdés. A felület ezért azt az üzenetet küldi újra, amelyikből a foglalkozás
  lett, és az előző futás szándékát adja hintnek (`plan.intent`); hint nélkül a modell újra tervezne. A „módosítom” saját felirata soha nem megy üzenetként.
  Ha nincs korábbi választás, a szerver 422-t ad (`no_earlier_choice`).

**Honnan jön az adat**

- **A terv (AC-5) nem esemény:** a `GET /v1/runs/{thread_id}` `plan` mezőjében van. A panel futás közben lekéri, amikor a `plan` utáni csomópont indul; ha
  még `null`, „Készül a terv…” áll ott, és a következő eseménynél újra próbálja. A záró esemény után egyszer mindenképp lekéri. Sikertelen lekérdezés nem
  rontja el a választ.
- **A kiválasztott foglalkozás:** a záró esemény után `GET /v1/sessions/{id}` (`occupation_uri`), a neve `GET /v1/esco/occupation?uri=` (`label`,
  `display_lang`), URI-nként egyszer. Angol címkénél jelölés.
- **A kérdés (AC-7):** az `interrupt` payloadja kész adat: `question`, `options` (`uri`, `label`, `lang`, `isco_code`, `summary`, `esco_link`), `allow_none`.
  A felület semmit nem számol hozzá. Választás nélkül a „Folytatás” gomb tiltott, alapértelmezett választás nincs.
- **Találatok (AC-6):** a rang a lista sorrendje; `cos` lehet `null` („csak kulcsszavas találat”).
- **CV-feltöltés:** `text/plain` törzs; a 413, 415, 422 `detail`-je magyar mondat vagy lista, mindkettőt kezelni kell. `estimated_seconds: 0` = „már fel van
  dolgozva”. Az aliast a szerver adja; a fájlnév nem jelenik meg és nem megy a szerverre (személynevet tartalmazhat).
- **Minták:** a `manifest.yaml` olvasója `src/esco_hr_agent/samples.py` (a T-37 `warm-cache` is ezt használja); csak `yaml` és a szabványos könyvtár.

**Streamlit-csapdák**

- A szkript minden kattintásnál újraindul, és ez a futó folyamot is megszakítja (a szerver ilyenkor leállítja a futást). Ezért a küldés két lépés: a
  kattintás a kérést a `session_state`-be teszi és újrarajzol; a következő rajzolás már tiltott gombokkal olvassa a folyamot; a végén újra engedélyez.
  Kivételnél is engedélyeznie kell.
- A `session_id` és a `thread_id` csak a `session_state`-ben van: nem kerül az URL-be, naplóba vagy a felületre (aki ismeri, eléri a munkamenetet). Lejárt
  munkamenetnél (404) a felület újat nyit, és kiírja, hogy a CV-ket újra fel kell tölteni.
- **Idegen szöveg:** a modelltől, CV-ből vagy üzenetből jövő szöveg nem mehet Markdownként a képernyőre (külső kép betöltése kiszivárogtathat). A válasz
  szövegénél a Markdown-jeleket hatástalanítani kell, vagy `st.text` kell; `unsafe_allow_html` sehol. Kattintható csak az `esco_link` mezőből épített,
  `https://esco.ec.europa.eu/` kezdetű cím. Teszt: `![x](http://…)` és `<img …>` a válaszban és egy címkében.
- **Függőségek (AC-12):** a `ui` képben csak a `ui` csoport van, ezért az `ui` csomag és a `samples.py` nem importálhatja a `domain`, `config`, `api` modulokat
  és a `pydantic`-ot sem; az események szótárak. A `ui` csoport: `streamlit`, `httpx`, `pyyaml`. Az `app.py`-t a `streamlit run` szkriptként
  indítja: abszolút importok kellenek.

## Napló

- (üres)
