# T-06 – Váz-csomópontok, gráfépítés és a végigfutó teszt (járó váz)

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-02, T-03, T-04, T-05 |
| Állapot | done |
| Ág | `feat/cs-02-jaro-vaz` |
| Design-hivatkozás | `docs/DESIGN.md` § 4.2 (1., 2., 3., 4., 8. csomópont), 4.3, 4.4, 8.1 (`plan.v1`), 13; ADR-001, ADR-010; `langgraph-patterns` skill |

## Cél

Egy fordított fő gráf, mock LLM-mel és a mini ESCO-fixture-rel, végigfut a `job_profile` úton egy
tesztből hívva: bemenet → terv → foglalkozás-keresés → visszakérdezés → válasz. A csomópontok itt
egyszerű változatok; a későbbi kártyák cserélik őket valódiakra (T-15 `guard_input`, T-21
`compose_answer`). Ez a járó váz.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/graph/deps.py` (`Deps`, `RawStore`), `build.py` (`build_graph`), `messages.py` (magyar sablonszövegek),
  `subtasks.py` (AC-16)
- `src/esco_hr_agent/graph/nodes/__init__.py`, `guard.py`, `plan.py`, `resolve.py`, `select.py`,
  `compose.py`
- `src/esco_hr_agent/graph/job_title.py` (AC-18), `pyproject.toml`, `uv.lock` (`PyStemmer==3.2.1` a fő függőségek közé)
- `src/esco_hr_agent/prompts/plan.v1.md`
- `tests/graph/test_skeleton_e2e.py`, `tests/graph/test_nodes_plan.py`, `tests/graph/test_nodes_select.py`,
  `tests/graph/test_job_title.py`, `tests/support/graph.py` (gráf-összeállító segéd)

Nem része a kártyának:

- PII-maszkolás, injekciójelzés, CV-k kezelése (T-14, T-15). LLM-összefoglaló és cv_match-render (T-21).
- Az `assess_candidate`, `prepare_interview`, `approve_and_send` csomópontok.

## Elfogadási kritériumok

- **AC-1 (járó váz):** A fordított gráf `job_profile` kérésre, pontos címkeegyezéssel („szakács” a
  fixture-ben) lefut, `status == "done"`, az `answer` tartalmazza a foglalkozás magyar nevét, ISCO-kódját,
  ESCO URI-ját és a kötelező és opcionális készségek nevét URI-val. Az LLM-hívások száma 1 (`plan`).
  A `trace` csomópont-sorrendje: `guard_input`, `plan`, `resolve_occupation`, `select_occupation`,
  `compose_answer`.
- **AC-2:** Nem pontos egyezésnél a futás a `select_occupation`-ben `interrupt`-tal megáll;
  a payload `type="occupation_choice"`, 5 opció (URI, magyar név, ISCO-kód, a leírás első mondata,
  ESCO-link) és `allow_none=true`. Folytatás `{"choice": "<uri>"}` értékkel a választott foglalkozásra
  fut tovább és `done` lesz (a folytatási érték alakja).
- **AC-3 (negatív):** A folytatási érték a felajánlott halmazzal van összevetve; nem felajánlott URI vagy
  hibás alak `InvalidResumeValue`-t dob, és a futás szünetel tovább (a következő érvényes folytatás
  működik). `{"choice": "none"}` → `compose_answer`, `status == "no_result"`.
- **AC-4 (negatív):** `insufficient` ítélet (még az újrapróbálás után is) → az `answer` a „Nem találtam
  megbízható ESCO-egyezést” szöveget adja, a gyenge találatok nélkül, átfogalmazási tippel;
  `status == "no_result"`.
- **AC-5:** `plan`: a modell `plan.v1` kimenete (`intent`, `job_title`, `target_candidate`,
  `constraints`; `num_predict=120`) érvényesítve, az engedélyezett szándékhalmazzal összevetve. A keresés
  szövege `job_profile`-nál a `masked_message`, különben a `job_title`. A `constraints` az 1. szeletben
  mindig `None`.
- **AC-6:** `intent_hint` megadva → a `plan` nem hív LLM-et (`source == "hint"`, 0 LLM-hívás, DESIGN
  9.1: „−1”). A prompt a felhasználó üzenetét `<message>…</message>` címkében kapja (adatként, a T-04 `tagged` függvényével), és
  nem tartalmaz CV-szöveget (DESIGN 14.2/3).
- **AC-7 (negatív):** Kétszer érvénytelen `plan` válasz → `source == "fallback"`, a válasz a sablonos
  „nem értettem” szöveg (nincs további LLM-hívás, pontosan 2 hívás a mockon: eredeti + javítás).
- **AC-8 (negatív):** `LlmUnavailable` a `plan`-ben → fatal `ErrorEvent`, a `compose_answer` LLM nélkül
  ezt írja: „A nyelvi modell átmenetileg nem elérhető, kérlek próbáld újra később.”,
  `status == "unavailable"`. Nincs átállás mockra.
- **AC-9:** `out_of_scope` → udvarias sablonos elutasítás, 1 LLM-hívás, `status == "no_result"`.
- **AC-10 (negatív):** Olyan szándék, amely nincs a `deps.features` halmazban (ebben a kártyában
  `{"job_profile"}`; a T-19 `cv_match`-et, a T-33 `interview_prep`-et, a T-34 `cv_skills`-et ad hozzá):
  a `plan` fatal `ErrorEvent`-et ír `not_available_in_this_version` kóddal, a válasz „Ez a funkció
  ebben a változatban még nem érhető el.”, `status == "unavailable"`, a keresés el sem indul.
- **AC-11:** Hiányzó bemenet: `job_profile` üres `job_title`-lel és üres üzenettel nem fordulhat elő
  (a `guard_input` kiszűri); a `plan` a `needs_input` állapotot a `job_profile`-ra nem használja.
  A CV-t igénylő szándékok hiányzó-bemenet ágát a T-19 teszteli (itt csak a router már megvan, T-05).
- **AC-12:** Az `input_status == "rejected"` (üres vagy 3 000 karakternél hosszabb üzenet; a `guard_input`
  itt csak ezt ellenőrzi) → `compose_answer`, `status == "rejected"`, a szöveg megnevezi a korlátot,
  0 LLM-hívás, nincs csonkolás.
- **AC-13:** A `select_occupation` csomópont közvetlenül hívva: ha a `request.session_occupation_uri`
  megvan és nincs új `job_title`, a foglalkozást a katalógusból tölti be interrupt nélkül; ismeretlen
  URI esetén fatal `ErrorEvent` (`unknown_session_occupation`).
- **AC-14:** Minden csomópont pontosan egy `TraceEvent`-et ad hozzá; a gráf `recursion_limit=25`-tel fut.
- **AC-15 (negatív):** Ha a kereső `ToolUnavailable`-t dob, a `resolve_occupation` fatal `ErrorEvent`-et ír, és a válasz:
  „A keresés átmenetileg nem elérhető, kérlek próbáld újra később.”, `status == "unavailable"`; találatot nem mutat.
- **AC-16 (részfeladatok):** `build_subtasks(intent, cv_count, has_occupation) -> list[str]` a kérést részfeladatokra bontja
  (DESIGN 4.2), és a `plan.subtasks`-ba írja, végrehajtási sorrendben. Például `interview_prep` két CV-vel:
  foglalkozás keresése → A jelölt értékelése → B jelölt értékelése → interjú-előkészítés → jóváhagyás → válasz.
  Tiszta függvény, a négy szándékra és a hatókörön kívüli kérésre is kész; a lista megfelel a tényleges útvonalnak
  (a `job_profile` e2e teszt a nyomkövetéssel veti össze; a T-19 és a T-33 a saját útvonalával).
- **AC-17 („módosítom”):** `request.reselect` mellett a `resolve_occupation` ugyanazzal az üzenettel keres, és ha van
  `session_occupation_uri`, annak elsődleges címkéje az `exact_terms`. Így a lista elején a korábban elfogadott
  foglalkozás áll, mögötte ugyanazok az alternatívák, LLM-hívás nélkül. A `select_occupation` ilyenkor `exact` ítéletnél
  is megszakít, és a listát mutatja; korábbi választást nem vesz át csendben.
- **AC-18 (negatív, garancia; STATUS Q96):** Ha a modell által kiemelt `plan.job_title` nincs benne a felhasználó maszkolt
  üzenetében, a `select_occupation` `exact` ítéletnél is megszakít, és a listát mutatja (ugyanaz az ág, mint az AC-17-nél);
  a keresés maga nem változik. Az ellenőrzés tiszta függvény: `job_title_in_text(job_title, text) -> bool`
  (`graph/job_title.py`): a munkakörnév **minden** szavának magyar szótöve (Snowball, `PyStemmer`) szerepel a szöveg
  szótövei között. „Szakácsot keresek” → „szakács” igen; „pékségbe eladót keresek” → „pék” nem. `job_title` nélkül
  (gombbal küldött szándék) nincs mit ellenőrizni.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/graph/test_skeleton_e2e.py` | exact útvonal, trace-sorrend, 1 hívás | mock |
| AC-2 | `tests/graph/test_skeleton_e2e.py` | interrupt payload; folytatás | mock |
| AC-3 | `tests/graph/test_nodes_select.py` | idegen URI; hibás alak; `none`; sikeres újrapróbálás | mock |
| AC-4 | `tests/graph/test_skeleton_e2e.py` | mindig gyenge kereső | mock |
| AC-5 | `tests/graph/test_nodes_plan.py` | érvényes kimenet; keresési szöveg; ismeretlen intent | mock |
| AC-6 | `tests/graph/test_nodes_plan.py` | hint; a prompt szövege | mock |
| AC-7 | `tests/graph/test_nodes_plan.py` | kétszer rossz JSON; hívásszám | mock |
| AC-8 | `tests/graph/test_skeleton_e2e.py` | `MockBackend.unavailable()` | mock |
| AC-9 | `tests/graph/test_skeleton_e2e.py` | out_of_scope | mock |
| AC-10 | `tests/graph/test_skeleton_e2e.py` | `cv_skills`, `cv_match`, `interview_prep`; 0 keresés | mock |
| AC-11 | `tests/graph/test_nodes_plan.py` | `job_profile` nem ad `needs_input`-ot | mock |
| AC-12 | `tests/graph/test_skeleton_e2e.py` | üres; 3 001 karakter; 3 000 karakter még rendben | mock |
| AC-13 | `tests/graph/test_nodes_select.py` | session URI; ismeretlen URI | mock |
| AC-14 | `tests/graph/test_skeleton_e2e.py` | trace-események száma | mock |
| AC-15 | `tests/graph/test_skeleton_e2e.py` | `FakeRetriever` `ToolUnavailable`-t dob | mock |
| AC-16 | `tests/graph/test_nodes_plan.py`, `tests/graph/test_skeleton_e2e.py` | minden szándék, 0–5 CV; egyezés a nyomkövetéssel | mock |
| AC-17 | `tests/graph/test_skeleton_e2e.py` | pontos egyezés után `reselect`; ugyanaz a lista; 0 LLM-hívás | mock |
| AC-18 | `tests/graph/test_job_title.py`, `tests/graph/test_skeleton_e2e.py` | ragozott alakok; összetett szó eleje; több szó; a modell félreolvassa a munkakört → kérdez | mock |

Fixture: `InMemoryRawStore` (`tests/support/graph.py`), T-02 mini-katalógus (`mini_catalogue`), `FakeRetriever` (T-04), `MockBackend` szkriptek,
`InMemorySaver(serde=checkpoint_serializer())` (T-05).

## Interfész

```python
# esco_hr_agent/graph/deps.py
class RawStore(Protocol): def get_text(self, ref: str) -> str: ...          # üzenetre és CV-re is
@dataclass(frozen=True) class Deps:
    llm: LLMClient; catalogue: Catalogue; search: SearchEsco; raw_store: RawStore
    settings: Settings; features: frozenset[Intent]
# a kereső helyett a kész `search_esco` van benne (T-04), mert a csomópontok csak azt hívják; óra a T-33-ban jön bele

# esco_hr_agent/graph/build.py
def build_graph(deps: Deps, checkpointer: BaseCheckpointSaver | None) -> a lefordított gráf, recursion_limit a Settings-ből
# esco_hr_agent/graph/nodes/select.py
class InvalidResumeValue(ValueError): .field: str; .reason: str             # a kapott érték nincs a szövegben
# esco_hr_agent/graph/job_title.py
def job_title_in_text(job_title: str, text: str) -> bool
# esco_hr_agent/graph/subtasks.py
def build_subtasks(intent: Intent, cv_count: int, has_occupation: bool) -> tuple[str, ...]
```

- A `plan` promptja a CV-knek csak a sorszámát kapja (`<cv_ids>cv-1, cv-2</cv_ids>`, ahogy az L1 mérésben), a valódi
  azonosítót nem. A modell `target_candidate` értékét a kód fordítja vissza a `request.cv_ids` elemére; ismeretlen sorszám
  → `None`. Az üres `job_title` → `None`.
- A fallback terv `intent` értéke `out_of_scope`, `source="fallback"`; a `compose_answer` a `source` alapján ír „nem
  értettem” választ az elutasítás helyett.
- Az interrupt payloadja sima, JSON-ba írható szótár: `type`, `question`, `options` (`OccupationOption` mezői), `allow_none`.
- `reselect` mellett ismeretlen `session_occupation_uri` ugyanúgy `unknown_session_occupation` végzetes hiba (AC-13).
- A hibakódok (`ErrorEvent.code`) és a hozzájuk tartozó szöveg és státusz egy táblázatban állnak a `messages.py`-ban; ismeretlen
  kódra általános „átmenetileg nem elérhető” szöveg jön.

## Megjegyzések az implementálónak

- A csomópontok `async def`-ek, a függőségeket a `Deps`-ből kapják (nem globális állapot). A gráf
  `ainvoke`/`astream` hívható; a tesztek `thread_id`-t adnak a `config`-ban.
- `interrupt()` előtti kód olcsó és mellékhatásmentes (a folytatás a csomópont elejéről fut újra; S2
  mérés, `spikes/langgraph-semantics/`). A folytatási értéket az `interrupt(…, response_schema=…)` veti össze a
  felajánlottakkal, nem az utána álló kód (mérés, DESIGN 4.3); a csomópont `InvalidResumeValue`-t dob (az API 422-re
  képezi le, T-23).
- A `plan` promptja: kiindulás `spikes/llm-hu-quality/fixtures/prompts/plan.v1.md`, de a DESIGN 8.1
  szerint a kimenet csak `intent`, `job_title`, `target_candidate`, `constraints` (a `job_text` mező
  kimarad).
- Az AC-18 szabálya mérve (2026-12-13, az átnézés utáni változat): mind a 32 ragozott példát felismeri, mind a 11
  félrevezető párt kiszűri; a 3 038 ESCO-foglalkozásnév gépiesen képzett tárgyesetéből 97%-ot ismer fel. A szótövezőt két
  szabály egészíti ki: a sima „-t” ragos alak („pincért”) egyezik, az „-i” képzős melléknév („orvosi asszisztenst”) nem (882
  egyszavas névből egyet sem enged át). Ismert korlát: a szavakat nézi, nem a jelentést, ezért a „nem szakácsot, hanem
  pincért” szövegben a „szakács” is szerepel.
- A magyar sablonszövegek a `graph/messages.py`-ban állandók; a „hiányzik” szó sehol nem szerepel
  (STATUS Q69). A `compose_answer` itt sablon; az LLM-összefoglaló a T-21-ben jön.
- A `select_occupation` `OccupationRef`-et ad (URI, magyar név, ISCO, kötelező és opcionális
  készség-URI-k), a katalógusból.

## Napló

- 2026-12-13 – implementer: a váz kész, a tesztek előbb íródtak (a gyűjtésük hibával állt le), `poe check` zöld. Az érvénytelen folytatási értéket az `interrupt(response_schema=…)` utasítja el, mert a LangGraph 1.3.3 a csomópontból az `interrupt()` után dobott hiba esetén eltárolja és újra lejátssza a rossz értéket (megmérve). A `select_occupation` csak akkor tölti be a munkamenet-foglalkozást, ha nem futott keresés; leggyengébb pont: a tárolt checkpointban a rossz érték a következő folytatásig megmarad a függő írások között.
- 2026-12-13, vezénylő: a kódot átnéztem. A `select.py` leírását javítottam (a visszautasított folytatási érték nem tér vissza, de a következő folytatásig a checkpointban marad), és teszt őrzi, hogy utána eltűnik. Az API-oldali előzetes ellenőrzés a T-23-ba, a minta a DESIGN 4.3-ba és a `langgraph-patterns` skillbe került. Az ismeretlen korábbi foglalkozás `no_result` állapota marad: a válasz új keresést kér.
- 2026-12-13, vezénylő: a csomag átnézése egy valódi hibát talált: ha a modell a keresés javító körében állt le, a futás válasz nélkül szakadt meg; javítva, teszt őrzi. A munkakörnév-ellenőrzés szigorúbb lett („orvosi” nem „orvos”) és kevesebbszer kérdez fölöslegesen („pincért”). A folytatás API-oldali részei a T-23-ba, a tagadás mint ismert korlát a T-38-ba került.
