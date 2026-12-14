# T-33 – `prepare_interview`, `approve_and_send`, az `interview_prep` útvonal

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 2. szelet (interjú és jóváhagyás) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-19, T-21, T-23, T-30, T-31, T-32 |
| Állapot | new |
| Ág | `feat/t-33-interju-es-jovahagyas` |
| Design-hivatkozás | `docs/DESIGN.md` § 4.2 (6., 7.), 4.3, 5.1 (`interview`, `approval`, `sent`), 8.4, 9.1, 13 (Jóváhagyás nélküli küldés), 11.1 (`/v1/outbox`); ADR-010; `langgraph-patterns` skill |

## Cél

Az `interview_prep` útvonal végigfut: kérdések, közös időpont, meghívó-piszkozat, emberi jóváhagyás
(`interrupt`), és csak jóváhagyás után küldés. Teszt bizonyítja, hogy jóváhagyás nélkül egyetlen útvonalon sem
megy ki levél.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/graph/nodes/prepare.py`, `graph/nodes/approve.py`, `graph/nodes/plan.py` (megkötés-összevetés
  bekötése), `graph/nodes/compose.py` (interjú-szakasz), `graph/build.py` (`features` + `interview_prep`)
- `src/esco_hr_agent/llm/demo_mock.py`, `tools/registry.py` (bővítés)
- `src/esco_hr_agent/api/routes_runs.py` (`approval` folytatás érvényesítése), `api/routes_outbox.py`
  (`GET /v1/outbox`)
- `tests/graph/test_prepare_node.py`, `tests/graph/test_approve_node.py`, `tests/graph/test_interview_e2e.py`,
  `tests/graph/test_never_send_without_approval.py`, `tests/api/test_approval_resume.py`, `tests/api/test_outbox_endpoint.py`

Nem része a kártyának:

- A jóváhagyási lap felülete (T-36). A `cv_skills` bekötése (T-34).

## Elfogadási kritériumok

- **AC-1:** `prepare_interview` (1 LLM-hívás: `interview_questions.v1`): kérdések a T-32 szabályaival, a
  kért nap ellenőrzése (T-32 `resolve_constraints`), közös időpont (T-30 `find_interview_slots`) a kiválasztott
  naptárakból, piszkozat (T-31 `draft_invitation`) a legelső időpontra; az `InterviewPack` kitöltve: célzott
  jelölt (alias), kérdések és forrásuk, a visszaigazolt nap szövege, időpontok, piszkozat és `draft_hash`.
- **AC-2:** Az `interview_prep` útvonal 1 CV-vel: `plan` → `resolve_occupation` → `select_occupation` →
  `assess_candidate` → `prepare_interview` → `approve_and_send` → `compose_answer` (a hívásszám a DESIGN 9.1
  szerint: alap 4, azaz `plan`, kinyerés + folytatás, kérdések; részletes CV-nél +1 folytatás, Q104).
- **AC-3:** CV nélkül (`interview_prep`): `select_occupation` után közvetlen `prepare_interview`: a kérdések a
  foglalkozás kötelező készségeire (2 hívás: `plan`, kérdések); nincs jelölt, ezért az alias „jelölt” helyőrző.
- **AC-4:** `approve_and_send`: az `interrupt()` előtti rész olcsó, determinisztikus, mellékhatásmentes; az
  interrupt payload: a piszkozat szerkeszthető szövege, `draft_hash`, a visszaigazolt nap szövege, az időpontok.
- **AC-5:** Folytatás `{"decision": "approve", "draft_hash": <aktuális>, "edited_body": null}` értékkel:
  a küldés az `interrupt()` **visszatérése után** történik, a piszkozat hash-ével idempotensen (T-31); az
  `approval` és a `sent` kitöltve; a válasz a nyugtát mondja.
- **AC-6:** Szerkesztett törzs: az `edited_body` esetén a csomópont újraszámolja a hash-t, és az új hash-sel
  küld (T-31 AC-7).
- **AC-7 (negatív, kapu):** `reject` → nincs küldés, az outbox üres, a válasz „A meghívót nem küldtem el.”.
  Érvénytelen alak vagy eltérő `draft_hash` → az API 422-t ad, a futás szünetel tovább, az outbox üres.
- **AC-8 (negatív, a legfontosabb):** `test_never_send_without_approval.py`: minden útvonalon, amely elér az
  `approve_and_send`-ig (1 CV, CV nélkül, több CV, hibás jelölt), a `send_invitation` hívásszáma jóváhagyás
  nélkül **0**; folytatás nélküli futás befejezetlen marad, az outbox üres; a `send_invitation` mock-ja
  `ApprovalRequired`-et dob, ha a csomópont megkerülné a kaput.
- **AC-9 (negatív):** Nincs értékelhető jelölt (`llm_error`, `unreadable`) → `prepare_interview` →
  `compose_answer` (nincs `approve_and_send`), a válasz megmondja, miért.
- **AC-10 (negatív):** Nincs közös időpont (`find_interview_slots` üres) → `compose_answer`, a válasz megmondja,
  hogy nincs közös idő, és nem készül piszkozat.
- **AC-11:** Folytatáskor a megszakított csomópont az elejéről fut újra (S2): az `interrupt()` előtti részben
  nincs LLM-hívás és nincs mellékhatás; a teszt a folytatás után a hívásnaplóban ellenőrzi, hogy a kérdések
  generálása **nem** ismétlődött.
- **AC-12:** A megkötés-visszaigazolás („Így értettem: jövő hét kedd, 2026. december 22.”) a válaszban és a
  jóváhagyási payloadban is szerepel; az `interview_prep` megkötést csak ennél a szándéknál őrzi meg a `plan`.
- **AC-13:** `GET /v1/outbox` a „kiküldött” meghívókat adja (a címzett valódi adata nélkül a válaszban: csak a
  helyőrző, tárgy, időpont, nyugta); üres, amíg nincs jóváhagyás.
- **AC-14:** A `plan.subtasks` (T-06) megfelel az `interview_prep` nyomkövetésének, hiányzó munkakörnél is (csak
  `válasz`, mint a T-19 AC-13-ban). A `features` kiegészül
  `interview_prep`-pel; a „nem érhető el” ág már csak a `cv_skills`-re
  érvényes (T-34 előtt).
- **AC-15:** A `DemoMockBackend` (T-25) kap egy szabályt az `interview_questions.v1`-re, és az `interview_prep` útvonal
  mock módban szkript nélkül végigfut a jóváhagyásig. A `langchain_tools` (T-24) kiegészül: `find_interview_slots`,
  `draft_invitation`, `send_invitation` (az utóbbi itt is jóváhagyást kér).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/graph/test_prepare_node.py` | `InterviewPack` mezői | mock |
| AC-2 | `tests/graph/test_interview_e2e.py` | teljes útvonal; hívásszám | mock |
| AC-3 | `tests/graph/test_interview_e2e.py` | CV nélkül | mock |
| AC-4 | `tests/graph/test_approve_node.py` | payload; az interrupt előtti kód tiszta | mock |
| AC-5 | `tests/graph/test_approve_node.py` | `approve` → küldés | mock |
| AC-6 | `tests/graph/test_approve_node.py` | szerkesztett törzs | mock |
| AC-7 | `tests/graph/test_approve_node.py`, `tests/api/test_approval_resume.py` | reject; hibás alak 422; eltérő hash 422 | mock |
| AC-8 | `tests/graph/test_never_send_without_approval.py` | minden útvonal; megkerülési kísérlet | mock |
| AC-9 | `tests/graph/test_interview_e2e.py` | hibás jelölt | mock |
| AC-10 | `tests/graph/test_interview_e2e.py` | nincs közös idő | mock |
| AC-11 | `tests/graph/test_approve_node.py` | újrafutás: nincs ismételt LLM-hívás | mock |
| AC-12 | `tests/graph/test_interview_e2e.py` | visszaigazolás a válaszban és a payloadban | mock |
| AC-13 | `tests/api/test_outbox_endpoint.py` | üres; jóváhagyás után egy bejegyzés | mock |
| AC-14 | `tests/graph/test_interview_e2e.py` | `cv_skills` még `unavailable` | mock |
| AC-15 | `tests/graph/test_interview_e2e.py`, `tests/tools/test_registry.py` | végigfutás demo mockkal; `send_invitation` jóváhagyás nélkül → `ApprovalRequired` | mock |

Fixture: T-30 naptárak, T-25 demo CV-k vagy a T-15 kis CV-k, rögzített `today = 2026-12-14`.

## Megjegyzések az implementálónak

- A folytatási értéket (döntés, hash) az `interrupt(…, response_schema=…)` ellenőrzi, a `graph/nodes/select.py` mintájára:
  az `interrupt()` után dobott hiba minden későbbi folytatást elrontana (DESIGN 4.3).
- A jóváhagyás `interrupt` payloadjának és a folytatási értéknek az alakja a DESIGN 4.3 szerinti:
  `{"decision": "approve" | "reject", "draft_hash": …, "edited_body": …}`.
- A küldés a nyers címzettet a CV-tárból oldja fel (`resolve_contact`, T-22); a csomópont az állapotba soha
  nem írja be.
- Az S2 mérés (`spikes/langgraph-semantics/`) mintája az interrupt-újrafutásra; a pontos API a telepített
  LangGraph 1.3.x-ben ellenőrizendő.
- A `compose_answer` interjú-szakasza sablonból készül (nincs összefoglaló az `interview_prep`-nél, DESIGN 9.1).
- A T-23-ból: a `resume` törzse elfogadja az `approval` értéket, de a végpont egyelőre 422 `not_supported`-tal válaszol (`api/routes_runs.py` `_resume_value`). Ez a kártya köti be: a `draft_hash` és a döntés ellenőrzése a folytatás **előtt** fut, hogy elutasított érték ne kerüljön a checkpointba (minta: a `clarify` ága és a `test_resume.py` AC-6 tesztje).
- A T-30-ból: `find_interview_slots(calendars, window, duration_min, buffer_min, constraint, holidays)`; az ablak
  `default_window(now)` (holnap 00:00-tól 14 nap), a naptárakat a `load_calendar(path)` adja (`data/synthetic/calendars/`). A
  `CalendarError` végzetes hiba, nem „nincs közös idő”. Az üres naptárlista `ValueError`: ha a felhasználó nem választott
  interjúztatót, mindhárom naptár számít. A `duration_min` határát (15–240 perc) az API-n kell ellenőrizni, mert a nem pozitív érték a
  keresőben kivétel. Az áthelyezett munka- és pihenőnapok ismert korlát.
- A T-32-ből: a megkötés a nyers javaslatból és az üzenetből készül (`resolve_constraints(…, intent=…)`), gombnál javaslat nélkül; a
  `plan` ma eldobja a `constraints` mezőt, ezt itt kell bekötni. A `not_used` része a visszaigazolásnak.
- A T-31 átnézéséből: (1) `OutboxBusyError` (a fájl 10 másodpercig zárt volt): semmi nem íródott be, a válasz „A meghívót most nem tudtam elküldeni, próbálja újra.”, és
  ugyanaz a jóváhagyás újra beküldhető. (2) A `with_body` `ValueError`-t ad üres törzsre és nem kódolható karakterre is (magányos surrogate): ebből 422 legyen,
  a hibaszövegben a levél nélkül. (3) Az interjúztatók számát az API korlátozza (legfeljebb 5). (4) Egy teszt két külön **folyamatból** küldi ugyanazt a jóváhagyott
  piszkozatot: egy bejegyzés, két azonos nyugta (a T-31 csak szálakkal próbálta).
- A T-31-ből: a `draft_id` a futás szálából és a `cv_id`-ből áll, hogy két munkamenet piszkozata soha ne kapjon azonos hash-t. Szerkesztett
  törzsnél a csomópont előbb a **látott** piszkozat hash-ét veti össze a döntéssel, aztán `with_body`, és az új hash-sel küld.
  `NoRecipient` esetén a válasz: „A meghívót nem küldtem el: a CV-ben nincs e-mail-cím.”, a jóváhagyott szöveg megjelenik, hogy
  másolható legyen. CV nélküli útvonalon nincs kinek küldeni: kérdések és időpontok készülnek, piszkozat és jóváhagyás nem (ez
  felülírja az AC-8 „CV nélkül” esetét: ott az a bizonyítandó, hogy az outbox üres és nincs megszakítás).
- A munkamenet törlése és lejárata hívja az `Outbox.forget_candidates`-t (`api/sessions.py`); a hatókör ezzel bővül.
- A T-31-ből: a munkamenet törlésének sorrendje: a futás leállítása és megvárása, utána `Outbox.forget_candidates`, különben egy éppen futó küldés a törlés
  után írná be a címet. A szerkesztett törzs hosszát az API korlátozza. Teszt kell arra, hogy a nyers cím a checkpoint fájljában sincs benne.
- A T-32-ből: a `confirmation_text` a fel nem használt részeket is felsorolja, ezt akkor is ki kell írni, ha nincs nap, napszak és hét („kedden este” kérésnél
  is nappali időpontok jönnek). A `mismatch` és a `replaced` a nyomkövetésbe kerül, a `fallback_reason` a válasz megjegyzésébe.

## Napló

- (üres)
