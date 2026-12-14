# T-23 – API: üzenet, SSE, folytatás, futás-lekérdezés

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-19, T-21, T-22 |
| Állapot | implemented |
| Ág | `feat/cs-09-futtatas-es-megerosites` |
| Design-hivatkozás | `docs/DESIGN.md` § 4.3 (interrupt), 4.4, 11.1 (SSE), 13 (422); ADR-010, ADR-011; `langgraph-patterns` skill |

## Cél

Egy üzenet egy gráffutás: az API SSE-folyamban adja vissza a lépéseket, a megszakítást és a végeredményt,
a folytatás érvényesített, és a teljes nyomkövetés lekérdezhető (a terheléses teszt és az értékelés ezt
olvassa).

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/api/runs.py`, `sse.py`, `routes_runs.py` (új), `app.py` (útvonalak bekötése), `schemas.py`, `deps.py` (a futó feladatok),
  `sessions.py` (az `erase_session` előbb leállítja a futást), `routes_cv.py` (a törzskorlát közös helyre)
- A csomópontokhoz és a RAG-algráfhoz nem kell nyúlni: lásd a megjegyzéseket.
- `tests/api/test_messages_sse.py`, `tests/api/test_resume.py`, `tests/api/test_run_trace.py`, `tests/api/test_run_lifecycle.py`

Nem része a kártyának:

- Megerősítések és katalógus-végpont (T-24). Jóváhagyási folytatás tartalma és kimenő levelek (T-33): a
  folytatási végpont itt a `clarify` értéket kezeli, az `approval` érték a T-33-ban érvényesül.

## Elfogadási kritériumok

- **AC-1:** `POST /v1/sessions/{id}/messages` törzse: `message`, opcionális `cv_ids`, `intent_hint`,
  `interview_options`, `reselect`. A nyers üzenet a tárba kerül (T-22), a gráf a `message_ref` azonosítót kapja. A
  válasz `text/event-stream`. A munkamenet adja a
  `session_occupation_uri`-t, a megerősítéseket és a CV-ket (ha a kérés nem ad `cv_ids`-t, az összes
  feltöltött CV, feltöltési sorrendben).
- **AC-2:** Az SSE-események: `node_start`, `node_end` (időtartam, LLM-hívások, tokenek, újrapróbálások),
  `rag` (lekérdezések, találatok pontszámmal, ítélet), `candidate` (egy jelölt eredménye, amint kész),
  `interrupt` (típus, payload), `final` (válasz, hivatkozások, állapot), `error` (kód, üzenet). A
  gráf `astream`-mel fut `updates` és `tasks` módban, `subgraphs=True` mellett: a RAG-algráf lépései is
  megjelennek. Amíg nincs esemény, 15 másodpercenként egy `: ping` megjegyzéssor megy ki (egy LLM-hívás percekig tarthat).
- **AC-3:** `job_profile` kérés mock LLM-mel: az események sorrendje `node_start`/`node_end` párok a gráf
  csomópontjaira, majd egy `final`; a `final` tartalma megegyezik a gráf `answer`-ével és `status`-ával.
- **AC-4:** `exact` nélküli foglalkozás-keresésnél a folyam `interrupt` eseménnyel ér véget
  (`type="occupation_choice"`, 5 opció, `allow_none`), a futás szünetel; a `thread_id` az események között
  szerepel.
- **AC-5:** `POST /v1/runs/{thread_id}/resume` törzse `{"clarify": {"choice": "<uri>"}}` vagy
  `{"approval": {...}}` (az utóbbi érvényesítése a T-33-ban); a folytatás SSE-t ad, a futás az
  érvényes választással `final`-lel ér véget, és a választott foglalkozás a munkamenetbe kerül
  (`session_occupation_uri`).
- **AC-6 (negatív):** Nem felajánlott URI vagy hibás alak → **422**; a futás szünetel tovább (egy
  következő érvényes folytatás működik); a hibaüzenet nem a belső állapotot adja. Az API a folytatás **előtt** ellenőriz:
  a szál szünetel (az `aget_state()` feladatai között van megválaszolatlan megszakítás; a `next` kevés, mert a hibával leállt futásnak is van), és a választás a feltett kérdés opciói közül való. Így a visszautasított érték a
  checkpointba sem kerül be (DESIGN 4.3); a gráf saját ellenőrzése a második védvonal. Nem szótár érték (`null`, szöveg,
  lista) is 422. Egy szálon egyszerre egy folytatás futhat (szálankénti zár): két egyidejű folytatásból a második 409.
- **AC-7 (negatív):** Ismeretlen `thread_id`, vagy törölt, illetve lejárt munkamenet szála 404; lezárult (nem szünetelő) futás folytatása 409; egy
  szünetelő futás folytatása két különböző munkamenet `thread_id`-jával nem lehetséges.
- **AC-8:** `GET /v1/runs/{thread_id}` a futás állapotát és a teljes nyomkövetést adja (`trace`, `rag_traces`,
  `errors`, `status`, `plan`, a modell címkéje és digestje), nyers személyes adat nélkül. A futás állapota: `running`, `paused`, `finished` vagy
  `failed` (hibával vagy félbehagyva állt le, a szerver újraindulása után is).
- **AC-9:** A kérés `intent_hint` értéke engedélyezett halmazból jöhet (`job_profile`, `cv_match`, `cv_skills`,
  `interview_prep`); más érték, az `out_of_scope` is, 422, és a `plan` nem hív LLM-et érvényes tippnél (T-06 AC-6).
- **AC-10 (negatív):** Egy futás hibája (kivétel egy csomópontban) `error` eseményt ad, nem szakítja meg
  csendben a folyamot; a folyam `final` vagy `error` eseménnyel mindig lezárul.
- **AC-11:** A „módosítom” (`reselect=true`) a korábban választott foglalkozásra új futást indít LLM-es
  tervezés nélkül (`plan.source == "hint"`), és ugyanazt a választólistát nyitja meg.
- **AC-12:** A futás befejeztével a munkamenet tárolja a CV-nkénti `CandidateAssessment`-et (T-24
  újraszámításhoz) és a választott foglalkozás URI-ját.
- **AC-13:** A `recursion_limit=25` a `config`-ban van; egy mesterségesen hurkoló gráf (teszt-fixture) a
  limitnél `error` eseménnyel áll meg.
- **AC-14 (negatív, adatvédelem):** Az események, a futás-lekérdezés és a napló nem tartalmaz nyers üzenetet, nyers CV-szöveget vagy kivétel-szöveget. A teszt jelölőszavas név, e-mail és kivétel mellett a **teljes**
  folyamot nézi. (A checkpoint a kivétel `repr`-jét is eltárolja: a lekérdezés ezt sem adja ki.)
- **AC-15 (negatív):** Ha a szolgáltatás nem kész, az üzenet és a folytatás 503-at ad az okokkal (`ready_deps`), mielőtt bármi a tárba kerülne. Üres üzenet, ismeretlen mező, ismeretlen vagy más munkamenethez tartozó `cv_id`: 422, ugyanazzal a
  szöveggel; 1 MB fölötti törzs: 413.
- **AC-16 (negatív, adatvédelem):** A törlés és a lejárat futás közben előbb leállítja és megvárja a munkamenet futó feladatait, és csak utána töröl. Utána a checkpoint-fájlban sincs nyoma a szálnak, és a folyam lezárul.
- **AC-17:** Ha a kliens bontja a kapcsolatot, a futás leáll, és az LLM-sor helye felszabadul (a következő hívás nem vár rá); a lekérdezés szerint `failed`. Leálláskor a szerver a futó feladatokat is leállítja és megvárja.
- **AC-18:** Ugyanabban a munkamenetben, ugyanazzal a CV-vel és foglalkozással a második üzenet **0** kinyerő hívást indít (a `ChatRequest.session_id` ki van töltve, a gyorsítótár talál).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/api/test_messages_sse.py` | törzs mezői; alapértelmezett `cv_ids` | mock |
| AC-2 | `tests/api/test_messages_sse.py` | eseménytípusok; az algráf lépései | mock |
| AC-3 | `tests/api/test_messages_sse.py` | `job_profile` exact útvonal | mock |
| AC-4 | `tests/api/test_messages_sse.py` | interrupt esemény | mock |
| AC-5 | `tests/api/test_resume.py` | érvényes folytatás; session-frissítés | mock |
| AC-6 | `tests/api/test_resume.py` | idegen URI; hibás alak; utána érvényes | mock |
| AC-7 | `tests/api/test_resume.py` | 404; 409 | mock |
| AC-8 | `tests/api/test_run_trace.py` | mezők; nincs nyers adat | mock |
| AC-9 | `tests/api/test_messages_sse.py` | érvénytelen `intent_hint`; hint LLM nélkül | mock |
| AC-10 | `tests/api/test_messages_sse.py` | kivétel egy csomópontban | mock |
| AC-11 | `tests/api/test_resume.py` | `reselect` | mock |
| AC-12 | `tests/api/test_run_trace.py` | session-állapot a futás után | mock |
| AC-13 | `tests/api/test_run_trace.py` | hurok a limitnél | mock |
| AC-14 | `tests/api/test_run_lifecycle.py` | jelölőszavak a folyamban, a lekérdezésben, a naplóban | mock |
| AC-15 | `tests/api/test_messages_sse.py` | 503; 422-esek; 413 | mock |
| AC-16 | `tests/api/test_run_lifecycle.py` | törlés és lejárat futás közben; a fájl bájtjai | mock |
| AC-17 | `tests/api/test_run_lifecycle.py` | bontott kapcsolat; leállítás | mock |
| AC-18 | `tests/api/test_run_lifecycle.py` | a mock hívásnaplója a 2. üzenetnél | mock |

## Megjegyzések az implementálónak

- Az SSE-t `StreamingResponse` vagy `sse-starlette` adja; ha új csomag kell, a `uv.lock` frissül (az
  `api` csoportban).
- **Kipróbálva (LangGraph 1.3.3, 2026-12-14):** a `tasks` mód a csomópont indulásakor (`name`, `input`) és a végén (`result`, `error`, `interrupts`) is küld; az `updates` a csomópont frissítését adja, megszakításnál
  `{"__interrupt__": (Interrupt(value, id),)}`. Az algráf eseményének névtere `("a:<task id>",)`, a főgráfé `()`. Kivételnél előbb a `tasks` hibás vége jön, aztán az `astream` maga dob.
- A `node_start` a `tasks` indulásából, a `node_end` a frissítés `trace` mezőjéből (`TraceEvent`), a `rag` a `rag_traces`-ből, a `candidate` a `candidates`-ből készül. **A `tasks` `input` és `result` mezője a teljes állapotot hordozza: soha ne
  menjen ki**, csak a csomópont neve.
- A futást külön feladat viszi, és egy soron át adja az eseményeket a válasznak; így a bontott kapcsolat, a törlés és a leállás ugyanazt az egy feladatot állítja le.
- Az `AsyncSqliteSaver` egyetlen kapcsolat, saját zárral: a törlés előtt a futásnak valóban véget kell érnie, különben utána ír.
- A 422-nek a T-06 `InvalidResumeValue`-ja az alapja; a hibatörzs csak a mezőt és az okot adja.
- A terheléses és az értékelő kliens a `GET /v1/runs/{thread_id}`-ből olvassa a `queue_ms`-t és a tokenszámokat.

- A T-22-ből készen áll (`api/cv_store.py`, `api/deps.py`): `store.add_message` (a `message_ref`), `store.next_thread_id`, `store.put_assessment`, `store.set_occupation`; a végpontok őrei: `live_session` (404), `owned_cv` (404 idegen
  `cv_id`-ra), `ready_deps` (503 az okokkal). A tár írásai blokkolnak: `asyncio.to_thread`-ben hívd.
- A `ChatRequest.session_id` mindig legyen kitöltve, különben a kinyerési gyorsítótár nem talál. Teszt: ugyanazzal a CV-vel a második üzenet 0 kinyerő hívást indít.
- **A törlés és egy futó gráf versenye** (T-22): a törlés után a futás új checkpointot írhat, maszkolt adattal, gazda nélkül. Ezért a futó feladatot `thread_id` szerint jegyezni kell, és az `erase_session` (törlés és lejárat) előbb
  leállítja és megvárja. Teszt: törlés futás közben, utána a checkpoint-fájlban sincs nyoma a szálnak.

## Napló

- 2026-12-14, implementáló (solo): megépült: `POST /v1/sessions/{id}/messages` (SSE), `POST /v1/runs/{thread_id}/resume`, `GET /v1/runs/{thread_id}` (`api/runs.py`, `sse.py`, `routes_runs.py`; a `deps`, `schemas`, `app`, `sessions`, `routes_cv` módosult). Egy futás egy, a szerver tulajdonában lévő feladat (`RunRegistry`, `thread_id` szerint): a válasz csak az eseményeit olvassa. A törlés, a lejárat, a megszakadt kapcsolat és a leállítás ugyanazt a feladatot állítja le és várja meg; az `erase_session` csak utána töröl. Tesztek: `tests/api/test_messages_sse.py`, `test_resume.py`, `test_run_trace.py`, `test_run_lifecycle.py` (32 teszt, kb. 14 s), segédjük a `run_rig.py` (nincs a kártya listáján). Sorrend-eltérés: a kód előbb készült, a tesztek utána; az előtte-bukás igazolása a `git archive HEAD` mellé másolt tesztekkel (`ModuleNotFoundError`), plusz 14 mutáció (a leállítás, a választás ellenőrzése, a 409, a `subgraphs`, a naplózási szint stb. kivétele), mindegyiket elbuktatja valamelyik teszt.
  Eldöntött, amit a kártya nem mondott ki: (1) minden esemény hordozza a `thread_id`-t; (2) a `rag` és a `candidate` a hozzájuk tartozó `node_end` előtt jön; (3) az `error` esemény csak záró: a gráf által rögzített hibák a `final.errors`-ban és a GET-nézetben vannak; kódjai: `run_stopped`, `run_failed`, `recursion_limit`, `no_answer`; (4) a `reselect` alap `intent_hint`-je `job_profile`, korábbi választás nélkül 422 `no_earlier_choice`; (5) az `approval` törzs elfogadott, de 422 `not_supported` (T-33 tölti ki); (6) a „vár" állapotot a feladatok `interrupts`-e adja, nem a `next`: egy elutasított folytatás után a feladatnak `error`-ja és `interrupts`-e is van, és ez még várakozás; (7) ismeretlen vagy idegen `cv_ids` 422 `UNKNOWN_CV`, egyformán; (8) a GET és a resume is `ready_deps`-et kér (503); (9) `retries` = javított hívások + `server_errors`; (10) `astream(..., version="v2")`, `stream_mode=["updates","tasks"]`, `subgraphs=True`; (11) a modellcímke a `Runtime.model`-ből jön, a `DepsOverride` új mezője a `ping_s`; (12) a `MAX_BODY_BYTES` és a törzsolvasó a `deps`-be költözött (`read_body`), a `routes_cv` onnan veszi; (13) az `app` a `aiosqlite` naplózását WARNING-ra állítja, mert DEBUG-on kiírja az SQL-t értékekkel, vagyis a checkpoint hibaszövegét is. Meglévő tesztet nem módosítottam.
  Gyenge pont: az SSE-lekapcsolódás két ASGI-változata közül a tesztek az ASGI-kapcsolat-megszakítást emulálják (a 2.3-as feladatcsoport-megszakítás és a 2.4-es `OSError` ágat nem valódi uvicornon); a modell sorának felszabadulását zárral emuláltam, nem valódi Ollamával. Javítás: a T-48/F4 valódi szerveres füstpróbája szakítson meg egy kérést, és nézze a modell sorát.
- 2026-12-14, vezénylő (átnézés és éles próba): három javítás, mindegyikhez előbb a bukó teszt.
  (1) A záró esemény (`interrupt`, `final`, `error`) addig ment ki, amíg a szál még foglalt volt: egy gyors kliens a kérdésre adott válaszra 409-et, a lekérdezésre `running`-ot kaphatott. Most előbb szabadul fel a szál, utána megy ki az esemény.
  (2) A `node_end` tokenösszege és újrapróbálás-száma a gyorsítótárból jött hívásokat is számolta; most csak a tényleges hívásokat (a lista `cache_hit` jelzéssel mindet tartalmazza).
  (3) Új teszt: a törlés közben érkező üzenet 404-et kap, és nem hagy nyomot (a védelem megvolt, de a bekötését nem őrizte teszt). 12 saját mutánsból 12-t elkapnak a tesztek.
  **Éles próba** valódi uvicornnal, a teljes indexszel és a gemma3-mal (a kártya gyenge pontja ezzel lezárva): a kinyerés közben bontott kapcsolat után a futás 0,02 s múlva `failed`, és a következő hívás 0 ms-ot vár a modell sorában; a fel nem ajánlott választás 422, utána a jó választás végigfut; a második illesztés a gyorsítótárból 0,4 s a 22 s helyett; a törlés futás közben 0,6 s, a fájlokban, a folyamban és a naplóban nem marad nyers adat. Idők ezen a gépen: foglalkozásprofil 41 s (terv 12 s, összefoglaló 29 s), egy rövid CV illesztése 22 s.
  Amit az éles próba megmutatott: gombbal indított kérésnél (`intent_hint`) a terv modell nélkül készül, ezért az üzenetben megnevezett új foglalkozást senki nem olvassa ki. „Illik-e a szakács állásra?” + `cv_match` gomb a munkamenet korábbi foglalkozásával („recepciós”) számolt. Ez a terv szerinti működés; a felületnek kell kizárnia (T-26, STATUS Q113).
- 2026-12-14, a 9. csomag közös átnézése (code-reviewer, csak olvasva): nincs akadály, adatszivárgást és munkamenetek közti átlátást nem talált.
  Javítva, mindegyikhez előbb a bukó teszt:
  (1) Az első lépése előtt leállított futás folyama soha nem zárult le, csak `: ping` jött; most ez is `run_stopped` hibával végződik.
  (2) A szerver leálláskor korlát nélkül várt a nyitott folyamokra, így a futások leállítására nem került sor. Mérés valódi uvicornon, beragadt
  modellhívással: korlát nélkül 12 s után sem állt le, 5 s korláttal 5,3 s alatt igen, és a modellhívás is megszakadt.
  (3) Egy munkamenetben egyszerre egy futás mehet (409). Két párhuzamos futásnál a korábban indult, de később végző visszaírta a felhasználó
  régi foglalkozását, és egy dupla kattintás két teljes kinyerést indított volna. Két pontosan egyszerre érkező kérés közül a vesztes üzenete
  bent marad a tárban, futás nélkül; a munkamenettel együtt törlődik.
  Elfogadva, javítás nélkül: a `rag` esemény a keresett szöveget (foglalkozásprofilnál a maszkolt üzenetet) visszaadja a gazdájának; a
  `GET /v1/runs` a kész állapothoz kötött (503), a T-45 kliense ezt kezelje; az üzenet a kérés elején olvasott döntésekkel indul, a felület a
  mentés válasza után küldi a következő kérést.
