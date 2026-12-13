# T-05 – Fő állapot, nyomkövetés, útválasztók

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-01, T-03, T-04 |
| Állapot | new |
| Ág | `feat/t-05-fo-allapot-utvalasztok` |
| Design-hivatkozás | `docs/DESIGN.md` § 4.2, 4.3, 5.1, 13 (Hurok); ADR-001, ADR-011; `langgraph-patterns` skill |

## Cél

A fő gráf adatmodellje és az összes feltételes útvonal kész, tiszta függvényként, táblázatos tesztekkel.
A csomópontok nyomkövetése egységes. Ezzel a következő kártya (váz-csomópontok) már csak a csomópontok
törzsét írja.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/graph/__init__.py`, `state.py`, `trace.py`, `routers.py`
- `tests/graph/test_state.py`, `tests/graph/test_routers.py`, `tests/graph/test_trace.py`

Nem része a kártyának:

- A csomópontok törzse, a gráfépítés (T-06). A `Send`-es csomópont (T-19).

## Elfogadási kritériumok

- **AC-1:** `AgentState` (`TypedDict`) a DESIGN 5.1 minden mezőjével: `request`, `masked_message`,
  `masked_cvs`, `pii_report`, `input_status`, `plan`, `occupation_rag`, `selected_occupation`,
  `clarification`, `candidates`, `interview`, `approval`, `sent`, `answer`, `status`, `trace`,
  `rag_traces`, `errors`. A `status` értékei: `done`, `no_result`, `needs_input`, `unavailable`,
  `rejected`.
- **AC-2:** A modellek: `ChatRequest` (`message_ref`, `cv_ids`, `session_occupation_uri`, `confirmations`,
  `intent_hint`, `interview_options`, és két új, jelölt mező: `summary_requested: bool = False`,
  `reselect: bool = False`), `Plan` (`intent`, `job_title`, `target_candidate`, `constraints`,
  `subtasks: list[str]`, `source`: `llm`/`hint`/`fallback`), `MaskedCv`, `PiiFinding` (típus,
  helyőrző, forrás; **érték nélkül**), `InputStatus`, `OccupationRef`, `Clarification`, `ErrorEvent`
  (`code`, `node`, `message`, `fatal`), `CandidateAssessment`, `SkillGapResult` (mezők a DESIGN 5.1
  szerint), `CandidateTask`.
- **AC-3:** `merge_candidates` reducer: `cv_id` szerint egyedi (azonos `cv_id`-nél a későbbi nyer),
  az eredmény az `alias` („A jelölt”, „B jelölt”, …) sorrendjében rendezett, vagyis feltöltési
  sorrendű; nincs rangsor. Az eredmény nem függ az érkezési sorrendtől.
- **AC-4:** A `trace`, `rag_traces`, `errors` mezők hozzáfűző reducerrel (`operator.add`).
- **AC-5:** `traced("node_name")` dekorátor: egy aszinkron csomópontfüggvényt úgy csomagol, hogy a
  visszaadott részleges frissítés `trace` listájában pontosan egy `TraceEvent` van (`node`, `started_at`,
  `ended_at`, `llm_calls` a `call_log`-ból, `elapsed_ms`). Kivételnél nem nyel el hibát.
- **AC-6:** A routerek tiszta függvények: `route_after_guard`, `route_after_plan`,
  `route_after_resolve`, `route_after_select`, `route_after_assess`, `route_after_prepare`,
  `route_after_approve`, és `candidate_sends(state, mode)` (egy `Send` CV-nként, a CV-k
  feltöltési sorrendjében). A DESIGN 4.3 táblázat **minden sora** egy tesztesetben szerepel.
- **AC-7 (negatív):** `route_after_plan`: végzetes hiba (`errors[-1].fatal`) vagy
  `out_of_scope` → `compose_answer`; hiányzó CV vagy munkakör a szándékhoz → `compose_answer`; a
  `plan.intent` engedélyezett halmazon kívüli értéke → `compose_answer` (biztonságos útvonal).
- **AC-8:** `cv_match` / `interview_prep` korábbi `session_occupation_uri`-val és új munkakörnév
  nélkül → `select_occupation`; új `job_title`-lel → `resolve_occupation`; `job_profile` mindig
  `resolve_occupation`, kivéve, ha `request.reselect` igaz és van `session_occupation_uri` és nincs
  `job_title` (a „módosítom” újrafutás: `select_occupation`).
- **AC-9:** `route_after_select`: „egyik sem” vagy `job_profile` → `compose_answer`;
  `cv_match`/`interview_prep` CV-vel → `assess_candidate` (fan-out); `interview_prep` CV nélkül →
  `prepare_interview`. `route_after_assess`: `interview_prep` → `prepare_interview`, egyébként
  `compose_answer`. `route_after_prepare`: nincs jelölt vagy nincs közös idő → `compose_answer`, van
  piszkozat → `approve_and_send`. `route_after_approve`: mindig `compose_answer`.
- **AC-10 (negatív):** A modell által javasolt `plan.intent` csak az engedélyezett halmazból jöhet
  (`job_profile`, `cv_match`, `cv_skills`, `interview_prep`, `out_of_scope`); a router nem fut le
  engedélyezetlen címkére.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/graph/test_state.py` | mezőlista; `status` literál | mock |
| AC-2 | `tests/graph/test_state.py` | modellek alapértékei; `PiiFinding` nem fogad értéket | mock |
| AC-3 | `tests/graph/test_state.py` | fordított érkezési sorrend; duplikált `cv_id` | mock |
| AC-4 | `tests/graph/test_state.py` | két frissítés összefűzése | mock |
| AC-5 | `tests/graph/test_trace.py` | egy esemény; LLM-hívások a `call_log`-ból; kivétel továbbmegy | mock |
| AC-6 | `tests/graph/test_routers.py` | a 4.3 minden sora táblázatos teszttel; `Send`-ek sorrendje | mock |
| AC-7 | `tests/graph/test_routers.py` | fatal; out_of_scope; hiányzó CV; hiányzó munkakör; ismeretlen címke | mock |
| AC-8 | `tests/graph/test_routers.py` | session URI-val/nélkül; `reselect` | mock |
| AC-9 | `tests/graph/test_routers.py` | a select/assess/prepare/approve sorok | mock |
| AC-10 | `tests/graph/test_routers.py` | `intent="delete_all"` | mock |

## Megjegyzések az implementálónak

- A router a DESIGN 4.3 tervezett célját adja vissza; hogy a 2. szelet csomópontjai a 1. szeletben még
  nem léteznek, a T-06 oldja meg, nem a router.
- Az `alias` képlete: az `n`-edik CV `„A jelölt”`, `„B jelölt”`, …; legfeljebb 5.
- A `Send` és a `Command` API-ját a telepített LangGraph 1.3.x forrásából ellenőrizd (a `langgraph-patterns`
  skill szerint), ne emlékezetből.
- A `ChatRequest` nem a nyers üzenetet viszi, hanem egy azonosítót (`message_ref`): a bemenet is bekerül a
  checkpointba, a nyers üzenet pedig nem kerülhet oda (DESIGN 5.1 utolsó bekezdés, 14.1). A nyers szöveget
  a `guard_input` olvassa ki a tárból, ugyanúgy, mint a CV-ket.
- `ChatRequest.confirmations`: kulcs `(cv_id, occupation_uri, skill_uri)`, érték `has`/`has_not` és a
  `line` (DESIGN 11.3).
- A hívásrekordokat a T-03 `recording_calls()` kontextuskezelőjével gyűjtsd: csomópontonként saját lista, így a
  párhuzamos `Send`-ágak rekordjai nem keverednek. A rekord `outcome` mezője (`ok`/`invalid`/`unavailable`) is
  kerüljön a nyomkövetésbe.

## Napló

- (üres)
