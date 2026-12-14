# T-26 – Streamlit felület I: kliens, csevegés, oldalsáv, lépés- és RAG-panel, foglalkozás-választás

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-23, T-25 |
| Állapot | implemented |
| Ág | `feat/cs-10-felulet` |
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

- 2026-12-14, implementáló (solo): a felület kész: `ui/` (`app.py`, `client.py`, `sse.py`, `errors.py`, `chat.py`, `sidebar.py`,
  `panels.py`, `occupation_choice.py`, `selection.py`, `state.py`, `payload.py`, `safe_text.py`, `texts.py`), `samples.py`, a `/ready` két új mezője
  (`model`: `label`, `digest`; `hw_profile`; `api/schemas.py`, `api/ready.py`), a `ui` függőségi csoport. Tesztek: `tests/ui/` (282 teszt), a
  `tests/api/test_ready.py` 3 új esettel (26 teszt). Mérés: a két mappa együtt 308 teszt, 70 s; `ruff check`, `ruff format --check`, `mypy` (243 fájl) zöld.
  A teljes `poe check`-et nem futtattam (a vezénylő futtatja).
  - **Sorrend, őszintén:** a „tesztek előbb” szabályt csak a `/ready` bővítésnél tartottam be. A felületnél a kód első vázlata és a tesztek egymás után
    készültek, a tesztek erejét utólag 40 szándékos hibával mértem (lent), és ami átment, ahhoz új teszt készült.
  - **Függőségek.** `pyproject.toml`: `ui = ["httpx>=0.29.0", "pyyaml>=6.0.4,<7", "streamlit==1.68.*"]`. A `default-groups` eddig is tartalmazta az `ui`-t, a CI
    `uv sync --locked`-ot futtat, ezért a fejlesztői környezet és a CI is megkapja; `uv lock` +309 sor (streamlit 1.68.0, pandas, pyarrow, pillow, pydeck…; a
    streamlit húzza őket, a `ui` kódunk közvetlenül nem importálja). Új `[[tool.mypy.overrides]]`: `google.protobuf.*` (a tesztek az `AppTest` elemfáját a
    protobufon át olvassák, a csomaghoz nincs stub).
  - **AC-12 ellenőrzése:** `-I` alfolyamat; a `streamlit` a `starlette`-et maga is behúzza, ezért az nincs a tiltottak között (a `fastapi`, `uvicorn`, `pydantic`,
    `langgraph`, `langchain_core`, `onnxruntime`, `qdrant_client`, `bm25s`, `tokenizers` és az `esco_hr_agent.{domain,config,api,graph,llm,rag,retrieval,esco}` igen). Az
    `import esco_hr_agent` önmagában semmit nem húz be.
  - **Döntések, amelyeket a kártya nem hozott meg.**
    (1) **Idegen szöveg:** egyetlen függvény, `safe_text.plain`: minden ASCII-írásjel elé `\`, és minden `:` után nulla szélességű szóköz (a `:material/…:` és
    `:red[…]` direktívát a Streamlit az escape-ek feloldása *után* keresi, ezért a `\` egyedül nem elég). A sortörés kemény törés, a sor eleji szóköz nem törhető
    szóköz (nincs kódblokk). Minden Markdownot renderelő helyen ezen megy át: válasz, hivatkozás, hibaüzenet, gombfelirat és súgó, rádió-opció és felirat, caption. A
    táblázatcella, `st.text` és `st.dataframe` nem Markdown, ott nyers a szöveg. Az egyetlen kattintható cím az `esco_link` mezőből, `esco_url`-lal ellenőrizve
    (`https://esco.ec.europa.eu/…`, szűk karakterkészlet), `[Megnyitás az ESCO oldalán](…)` felirattal; a hivatkozások `st.link_button`-nel. A tesztek az `AppTest`
    minden elemének protobufját olvassák (`markdown_surfaces`), tehát azokat a helyeket is, amelyeket könnyű elfelejteni.
    (2) **Kétlépéses küldés:** a kattintás (`on_click` / `on_submit`) csak `Pending`-et ír a memóriába és `busy`-t állít; a következő rajzolás tiltott widgetekkel olvassa
    a folyamot a `st.empty()` helyőrzőkbe, és a végén `st.rerun()`. A `finally` minden kimenetnél felszabadít; csak `Exception`-t fog (a Streamlit `rerun`/`stop` kivételei
    `BaseException`-ök, azok továbbmennek, de a `finally` rájuk is felszabadít). A memória egyetlen objektum, `st.session_state["ui"]` (`UiData`).
    (3) **A terv** (`get_run`): az `node_end(plan)` után, minden további eseménynél, legfeljebb 6-szor; a végén egyszer, **ha még nincs meg** (ha már megvan, nem kérem újra: a
    kártya „mindenképp” szava a „hiányzó terv ne maradjon” célt szolgálja). „Készül a terv…” csak futás közben látszik.
    (4) **409:** legfeljebb 8 × 0,25 s = 2 s, csak a „fut egy kérés” válaszra; a „A futás nem vár válaszra.” 409 nem újrapróbálható (`not_paused`: a kérdés eldobódik).
    (5) **Folytatási hiba:** 422/5xx/elérhetetlen API után a kérdés nyitva marad (AC-9), 409 `not_paused` és 404 után nem. 404 (lejárt munkamenet) új munkamenetet nyit, a
    beszélgetés szövege megmarad, a CV-lista és a foglalkozás nem; a feltöltő és a beillesztő mező kulcsa forog (`field_serial`), így a régi fájlok nem maradnak benne.
    (6) **A foglalkozás** a futás végén (`final`) olvasódik vissza: `GET /v1/sessions/{id}`, a neve `GET /v1/esco/occupation`; URI-nként egyszer. Ha a név nem
    olvasható, „a kiválasztott foglalkozás”. A „módosítom” azt az üzenetet küldi újra, amelyik az *új* foglalkozást adta (`turn_message`), az utolsó futás `plan.intent`-jével.
    (7) **A `/ready`** sikeres válaszát megőrzi (a modell és a profil nem változik futó szerveren); ha nem kész, minden rajzoláskor újra kéri. A hiányzó `mock` mező MOCK-nak számít.
    (8) **Ismeretlen `interrupt` típus** (pl. a T-36 jóváhagyása) nem lógatja a futást: hibaüzenet, a kérdés nem jelenik meg.
    (9) **Lépések tábla:** 420 px magas, görgethető; a `cv_match` valódi futásán ~80 sor (minden készségkeresés néhány sor). A RAG-algráf csomópontjainak magyar neve: lekérdezés
    megfogalmazása / keresés / találatok értékelése.
    (10) **Minták:** `SAMPLE_CVS_DIR` környezeti változó vagy a repó `data/synthetic/cvs/` mappája; a fájl neve nem hagyhatja el a mappát. A fájlfeltöltő csak `txt`, `md`.
    (11) Új, a kártya listáján kívüli modulok: `errors`, `sse`, `payload`, `safe_text`, `state`, `selection` (kicsi, külön felelősség; a kártya `client.py`-ja így nem nő óriásira).
  - **Valódi végpróba (modell nélkül):** a valódi FastAPI-alkalmazás (mini világ, memóriabeli Qdrant, `APP_MODE=demo`, `LLM_BACKEND=mock`, demó mock) külön folyamatban `uvicorn`
    alatt, valódi HTTP-n; a felület `AppTest`-tel. Végigment: `/ready` (MOCK jelzés, modell `demo-mock`), minta-CV feltöltése, „szakácsot keresek” (pontos egyezés, válasz, 8 lépés,
    RAG-táblázat), „Módosítom” (5 + „egyik sem” opció, ESCO-linkkel), választás → folytatás → új foglalkozás, két minta-CV és „CV-k illesztése” (két jelölt, `Send`-ágak soronként,
    összehasonlító szöveg). Kivétel nincs, a munkamenet-azonosító nem látszik. A valódi Qdrant és a beágyazó fájl nélkül ez a mini világ; a teljes indexre a vezénylő futtassa. A
    `streamlit run` is elindult (`/_stcore/health` ok); böngészőt nem indítottam.
  - **Szándékos hibák** (másolatban, `tests/ui` ellen; 40 különböző + 1 egyenértékű): 34 az első körben, ebből 3 átment, ezekre új teszt készült (`test_chat_logic.py`), és újrafuttatva
    mind elbukik. Elbukott, tehát a teszt megfogta: gomb tiltva marad hiba után (B01, az `app.py` önjavítása elfedte; a `finally`-t most egység-teszt őrzi), nem tiltott widget a folyam
    közben (B02), Markdown a gombfeliratban (B03) / válaszban (B20) / hibaüzenetben (B21) / rádió-opcióban (B22), azonosító az oldalon (B04), `: ping` sor adatként (B05), UTF-8 karakter két
    csomag között (B06), végtelen 409-újrapróba (B07), hint a beírt szöveggel (B08), a „módosítom” felirata mint üzenet (B09), MOCK jelzés rejtve nem kész szolgáltatásnál (B10) vagy
    hiányzó `mock` mezőnél (B24), lábléc a hibaoldalon (B11), előre kijelölt opció (B12), „Folytatás” választás nélkül (B13), 422 bezárja a kérdést (B14), `cv_match` foglalkozás nélkül
    (B15), elkapatlan kivétel (B16), 404 nem nyit új munkamenetet (B17), a terv túl korán kérve (B18, B33), fájlnév a szerverre (B19), bármilyen link elfogadva (B23), záró `\r` (B25),
    hint nélküli „módosítom” (B26), gyorsítótárazott hívás várakozása (B27), `null` koszinusz nullaként (B28), a folyam nincs lezárva (B29, csak tartott hivatkozású generátorral
    látszik: CPython a szemétgyűjtéssel egyébként is lezárná), a nyers kérdés után nem törlődik (B34), a gyorsgomb a szövegmező tartalmát küldi (B30b), `st.rerun()` a folyam közben (B35),
    a kattintás nem jelöli foglalnak (B36), a vezérlő-kivételek elnyelése (B37), 0 mp becslés (B31), angol ítélet (B32). Egyenértékű: a gyorsgomb a `chat-text` kulcsot olvassa
    (az `AppTest` csevegőmezője nem őrzi meg az értéket, ezért nem megfogható; B30).
  - **Leggyengébb pont:** a Markdown-hatástalanítást a Streamlit *frontendje* nem ellenőrizte: a tesztek a protobufban látják, hogy a szöveg escape-elve érkezik (`\!\[`, `:` + nulla szélességű
    szóköz), de azt, hogy a gombfelirat, a rádió-felirat és a caption renderelője minden `\x` jelet betűként mutat és a direktívákat tényleg nem oldja fel, csak a Streamlit dokumentációja és
    forrása mondja. Javítás: egy `manual` jelű böngészős (Playwright) teszt, amely a támadó szöveggel indított oldalon a DOM-ban nem talál `<img>`-t és `<a>`-t a szövegen belül; addig a
    leginkább kockázatos felület (a válasz) átállítható `st.text`-re. Másodikként: a `/ready` sikeres válaszát a felület nem frissíti (új modell az API újraindítása után csak új böngészőmunkamenetnél látszik).
  - **T-27-nek:** `ui_data(st.session_state)` → `UiData` (kulcs: `"ui"`): `session_id`, `thread_id`, `cvs: list[CvEntry]`, `candidates: list[dict]` (a `candidate` események nyers jelöltjei, új üzenetnél üres),
    `occupation: Occupation | None`, `final`, `error`, `busy`, `pending`; `chat.consume`/`_apply` az eseményolvasó (új esemény = új ág), `chat.run_pending`, `chat.handle_error`, `chat.ensure_session`,
    `ApiClient._call` (a `put_confirmations` ide jön; a hibák `ApiError`), `safe_text.plain`/`esco_url`, `payload.*` (biztonságos mezőolvasás), a teszt-oldalon `tests/ui/ui_rig.py` (`FakeApi`: új útvonal a `routes`
    szótárba; `open_app`, `live_tree`, `markdown_surfaces`, `memory`).
- 2026-12-15, vezénylő, átnézés: a „Leggyengébb pont” szerinti próbát elvégeztem valódi böngészőben (fej nélküli Chrome, a hibakereső portján olvasva a DOM-ot; a támadó szöveg válaszban,
  gombban, súgóban, rádióban, feliratban, hibaüzenetben). Kép, kód, formázás és kifelé menő kérés nincs, **de a `www.evil.test` és az `a@evil.test` kattintható link lett**: a böngészőoldali kód a
  `\\` feloldása után is keresi a címeket. Javítás (teszt előbb, 6 bukott): a `www` és a `@` után is nulla szélességű szóköz áll; újramérve egyetlen link sincs. A böngésző két keresőmintáját a
  `test_safe_text.py` őrzi. Négy nem használt szöveg törölve.
- 2026-12-15, vezénylő: a teljes `poe check` egy hibát adott: két felületi szöveg szó szerint megegyezett a `graph/messages.py` egy-egy mondatával (a tiltott gomb felirata és az elutasított
  kérés jelzése), a T-19 tesztje viszont egy helyen engedi őket. A teszt jogos, a felület két saját, rövidebb szöveget kapott.
- 2026-12-15, vezénylő: `uv run poe check` a javítás után, a 12. csomaggal közös kódon: ruff és formázás tiszta, mypy „no issues found in 262 source files”, „8417 passed, 24 deselected in 389.78s”.
