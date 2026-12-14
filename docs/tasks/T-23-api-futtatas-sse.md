# T-23 – API: üzenet, SSE, folytatás, futás-lekérdezés

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-19, T-21, T-22 |
| Állapot | new |
| Ág | `feat/t-23-api-futtatas-sse` |
| Design-hivatkozás | `docs/DESIGN.md` § 4.3 (interrupt), 4.4, 11.1 (SSE), 13 (422); ADR-010, ADR-011; `langgraph-patterns` skill |

## Cél

Egy üzenet egy gráffutás: az API SSE-folyamban adja vissza a lépéseket, a megszakítást és a végeredményt,
a folytatás érvényesített, és a teljes nyomkövetés lekérdezhető (a terheléses teszt és az értékelés ezt
olvassa).

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/api/runs.py`, `sse.py`, `routes_runs.py`, `app.py` (útvonalak bekötése),
  `api/schemas.py`
- `tests/api/test_messages_sse.py`, `tests/api/test_resume.py`, `tests/api/test_run_trace.py`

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
  gráf `astream`-mel fut `updates` és `custom` módban, `subgraphs=True` mellett: a RAG-algráf lépései is
  megjelennek.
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
  a szál szünetel (`aget_state().next`), és a választás a feltett kérdés opciói közül való. Így a visszautasított érték a
  checkpointba sem kerül be (DESIGN 4.3); a gráf saját ellenőrzése a második védvonal. Nem szótár érték (`null`, szöveg,
  lista) is 422. Egy szálon egyszerre egy folytatás futhat (szálankénti zár): két egyidejű folytatásból a második 409.
- **AC-7 (negatív):** Ismeretlen `thread_id` 404; lezárult (nem szünetelő) futás folytatása 409; egy
  szünetelő futás folytatása két különböző munkamenet `thread_id`-jával nem lehetséges.
- **AC-8:** `GET /v1/runs/{thread_id}` a futás állapotát és a teljes nyomkövetést adja (`trace`, `rag_traces`,
  `errors`, `status`, `plan`, a modell címkéje és digestje), nyers személyes adat nélkül.
- **AC-9:** A kérés `intent_hint` értéke engedélyezett halmazból jöhet (`job_profile`, `cv_match`, `cv_skills`,
  `interview_prep`); más érték 422, és a `plan` nem hív LLM-et érvényes tippnél (T-06 AC-6).
- **AC-10 (negatív):** Egy futás hibája (kivétel egy csomópontban) `error` eseményt ad, nem szakítja meg
  csendben a folyamot; a folyam `final` vagy `error` eseménnyel mindig lezárul.
- **AC-11:** A „módosítom” (`reselect=true`) a korábban választott foglalkozásra új futást indít LLM-es
  tervezés nélkül (`plan.source == "hint"`), és ugyanazt a választólistát nyitja meg.
- **AC-12:** A futás befejeztével a munkamenet tárolja a CV-nkénti `CandidateAssessment`-et (T-24
  újraszámításhoz) és a választott foglalkozás URI-ját.
- **AC-13:** A `recursion_limit=25` a `config`-ban van; egy mesterségesen hurkoló gráf (teszt-fixture) a
  limitnél `error` eseménnyel áll meg.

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

## Megjegyzések az implementálónak

- Az SSE-t `StreamingResponse` vagy `sse-starlette` adja; ha új csomag kell, a `uv.lock` frissül (az
  `api` csoportban).
- A `astream` `stream_mode=["updates","custom"]` és `subgraphs=True` hívási alakját és a névtér-formát
  a telepített LangGraph 1.3.x-ben ellenőrizd (S2: `spikes/langgraph-semantics/`).
- A `custom` események (`rag`, `candidate`) a csomópontokból `get_stream_writer()`-rel jönnek; ha a T-04/T-19
  ezt még nem küldi, itt kell hozzáadni (a csomópontok módosítása megengedett, `trace`-szerződés
  változatlan).
- A 422-nek a T-06 `InvalidResumeValue`-ja az alapja; a hibatörzs csak a mezőt és az okot adja.
- A terheléses és az értékelő kliens a `GET /v1/runs/{thread_id}`-ből olvassa a `queue_ms`-t és a tokenszámokat.

- A T-22-ből készen áll (`api/cv_store.py`, `api/deps.py`): `store.add_message` (a `message_ref`), `store.next_thread_id`, `store.put_assessment`, `store.set_occupation`; a végpontok őrei: `live_session` (404), `owned_cv` (404 idegen
  `cv_id`-ra), `ready_deps` (503 az okokkal). A tár írásai blokkolnak: `asyncio.to_thread`-ben hívd.
- A `ChatRequest.session_id` mindig legyen kitöltve, különben a kinyerési gyorsítótár nem talál. Teszt: ugyanazzal a CV-vel a második üzenet 0 kinyerő hívást indít.
- **A törlés és egy futó gráf versenye** (T-22): a törlés után a futás új checkpointot írhat, maszkolt adattal, gazda nélkül. Ezért a futó feladatot `thread_id` szerint jegyezni kell, és az `erase_session` (törlés és lejárat) előbb
  leállítja és megvárja. Teszt: törlés futás közben, utána a checkpoint-fájlban sincs nyoma a szálnak.

## Napló

- (üres)
