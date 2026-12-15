# T-45 – Terheléses kliens: kéréskeverék, ember nélküli lépések, mérőszámok

| Mező | Érték |
|---|---|
| Fázis | F4 |
| Szelet | 3. szelet (mérés és dokumentáció) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-24, T-29, T-33, T-36 |
| Állapot | implemented |
| Ág | `feat/t-45-terheles-kliens` |
| Design-hivatkozás | `docs/DESIGN.md` § 16.1 (keverék, kliens), 16.2, 11.3 (Ember nélküli kliensek); `load-testing` skill; STATUS Q42, Q89 |

## Cél

Egy HTTP-kliens a rögzített keverékkel terheli az API-t, ember helyett rögzített szabály szerint lép tovább, és a
16.2 mérőszámait kiszámolja. A kliens mock háttéren (T1) gyorsan, valódi modellen lassan fut; a kód ugyanaz.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/loadtest/mix.py`, `loadtest/client.py`, `loadtest/metrics.py`, `loadtest/jobtexts.py`,
  `loadtest/cli.py` (`run` alparancs), `pyproject.toml` (poe feladat: `loadtest`), `CLAUDE.md` („Commands” tábla)
- `tests/loadtest/test_mix.py`, `tests/loadtest/test_client.py`, `tests/loadtest/test_metrics.py`,
  `tests/loadtest/test_jobtexts.py`

Nem része a kártyának:

- A futási mátrix vezérlése és a jelentés (T-46). A T2 szimulált késleltetésű futás (DESIGN 19.2: nem kap kártyát).

## Elfogadási kritériumok

- **AC-1:** `build_requests(n, seed)` determinisztikus (azonos `seed` azonos sorozat); a keverék: 40% `job_profile`, 30%
  `cv_match` (3 CV), 15% `cv_skills` (1 CV), 10% `interview_prep` (1 CV, automatikus jóváhagyással), 5%
  `out_of_scope`. 200 kérésnél pontosan 80/60/30/20/10; 50 kérésnél a legnagyobb maradék módszerrel kerekítve
  (20/15/8/5/2, összeg 50; döntetlen maradéknál a keverék korábbi útvonala kapja a többletet).
- **AC-2:** A munkaköri szövegek az ESCO magyar leírásaiból és sablonokból készülnek (`jobtexts.py`), **nem** az
  értékelő készletből: a teszt egy szivárgás-ellenőrzést futtat (a generált szövegek és az `eval/questions.hu.yaml`
  üzenetei között nincs azonos ≥ 20 karakteres sor). A CV-k a bemutató CV-k (T-25).
- **AC-3:** A kliens a **HTTP-n** hívja az API-t, ahogy a felület: `POST /v1/sessions`, CV-feltöltés, üzenet (SSE),
  folytatás, megerősítés, `GET /v1/runs/{thread_id}`.
- **AC-4:** Foglalkozás-visszakérdezésre az **első** opciót választja (STATUS Q42); `interview_prep`-nél a piszkozatot a
  jelenlegi `draft_hash`-sel jóváhagyja.
- **AC-5:** A `cv_match` két külön mért szakasz: (1) futás a megerősítési listáig, (2) egy köteg megerősítés (a
  kliens minden függő sorra egyetlen kötegben „igen”-t küld; az eredménynek nincs jelentése, csak az időt méri).
  Mindkettő külön szerepel a mérőszámokban.
- **AC-6:** A felhasználó gondolkodási és olvasási ideje kimarad a mért időből, és a jelentés ezt kiírja.
- **AC-7:** `percentiles(values)`: p50, p95, p99 (a módszer a kódban és a jelentésben megnevezve: legközelebbi rang;
  a DESIGN a módszert nem rögzíti); átviteli sebesség (kérés/perc), hibaarány, az 5xx-ek és az újrapróbálások
  száma (a `server_errors` a trace-ből), az **első hasznos tartalom ideje** (az első `rag` vagy `candidate` SSE-esemény;
  az összefoglaló csak ellenőrzés után, egyben jelenik meg), csomópontonkénti időarány a trace-ből, prefill és
  decode aránya (az Ollama számlálóiból), sorban állási idő (`queue_ms`).
- **AC-8:** Mérőszámok **útvonalanként** (p50/p95/p99), a két `cv_match` szakasz külön.
- **AC-9 (negatív):** Hibás kérés (5xx, időtúllépés, 422) nem állítja le a futást: hibaként számít, a hibaarányba
  kerül, és a többi kérés fut tovább.
- **AC-10 (negatív):** A kliens hivatkozás nélküli „nem mért” értéket nem ír a jelentésbe: ha egy mérőszám forrása
  hiányzik (pl. mock háttérnél nincs prefill/decode), „n/a (mock)” áll, nem nulla.
- **AC-11:** Párhuzamosság: `--concurrency N` egyszerre N kérés fut; a futás mock háttéren 200 kérésnél 1, 2, 4, 8
  értékkel hibátlanul lefut (T1; a teszt ASGI-transzporttal 20 kérésre kicsinyítve).
- **AC-12:** A futás kimenete JSONL (kérésenként: útvonal, szakasz, időbélyegek, p-értékek forrásai, trace-összegzés)
  és egy összesítő; a `run.json` a hardverprofilt (T-29), a beállításokat, a `seed`-et és a `mix`-et tartalmazza.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/loadtest/test_mix.py` | 200 és 50 kérés eloszlása; determinizmus | mock |
| AC-2 | `tests/loadtest/test_jobtexts.py` | szivárgás-ellenőrzés | mock |
| AC-3 | `tests/loadtest/test_client.py` | ASGI-kliens a T-22–T-33 alkalmazáson | mock |
| AC-4 | `tests/loadtest/test_client.py` | első opció; jóváhagyás | mock |
| AC-5 | `tests/loadtest/test_client.py` | két szakasz külön időzítve | mock |
| AC-6 | `tests/loadtest/test_metrics.py` | a jelentés kimondja | mock |
| AC-7 | `tests/loadtest/test_metrics.py` | kézzel számolt p-értékek; hibaarány; első tartalom | mock |
| AC-8 | `tests/loadtest/test_metrics.py` | útvonalankénti bontás | mock |
| AC-9 | `tests/loadtest/test_client.py` | 500; 422; időtúllépés | mock |
| AC-10 | `tests/loadtest/test_metrics.py` | hiányzó forrás → n/a | mock |
| AC-11 | `tests/loadtest/test_client.py` | 20 kérés 1, 2, 4, 8 párhuzamossággal | mock |
| AC-12 | `tests/loadtest/test_client.py` | JSONL és `run.json` | mock |

## Megjegyzések az implementálónak

- A `load-testing` skill szabályai (hardverprofil, baseline, hosszú futás indulás előtt becsült idővel) érvényesek.
- A kliens az `intent_hint`-et nem küldi (a `plan` is mérendő); ha a keverékben a gombbal indított szándék is
  szerepelne, az külön kapcsoló.
- A `percentiles` algoritmusát egy helyen kell megadni, hogy a T-46 jelentése ugyanazt használja.
- A T-23-ból: a `GET /v1/runs/{thread_id}` `trace` listájában a gyorsítótárból jött hívás is szerepel, az eredeti időkkel és tokenekkel, `cache_hit: true` jelzéssel: a kliens ezeket hagyja ki az összegekből. A `node_end` összegei már nélkülük készülnek. Ha a kliens bontja a kapcsolatot (időkorlát), a futás leáll, és a modell sora felszabadul.
- Egy munkamenetben egyszerre egy futás mehet (T-23, 409): minden párhuzamos kérés saját munkamenetet kap. A `GET /v1/runs/{thread_id}` 503-at ad,
  ha a szolgáltatás közben nem kész (például leállt a Qdrant): ez újrapróbálható, nem a futás hibája.

## Napló

- 2026-12-15, implementáló (solo, teszt előbb): elkészült a terheléses kliens. Új: `loadtest/mix.py` (keverék, legnagyobb maradék, `build_requests`), `jobtexts.py` (saját sablonok és kitalált leírások; `occupation_seeds` az ESCO magyar leírásaiból), `metrics.py` (`percentile`/`percentiles` legközelebbi ranggal egész számokkal, `summarise`, `render`, `StageRecord`), `client.py` (`LoadClient`, `run_load`, `Stopwatch`); `cli.py` új `run` alparancs (a `calibrate` változatlan), `pyproject.toml` `loadtest` poe-feladat és a `CLAUDE.md` sora a `calibrate` után; `uv.lock` és függőség nem változott. Tesztek: `tests/loadtest/test_mix.py`, `test_jobtexts.py`, `test_metrics.py`, `test_client.py`, segéd: `fake_api.py` (a hamis API a valódi `MessageBody`/`ResumeBody`/`ConfirmationsBody` sémával ellenőriz), `__init__.py`. AC-1–AC-12 tesztelt; a valódi alkalmazáson (mini világ) négy teszt: visszakérdezés, `cv_match`, jóváhagyott interjú, nem kért jóváhagyás.
  - Döntések, eltérések: (1) `tests/loadtest/__init__.py` új fájl: a `tests/llm/test_client.py` azonos nevű, `__init__` nélkül ütközne. (2) A mini világ valódi keresése nem ad függő sort, ezért a valódi alkalmazáson a `cv_match` megerősítő szakasza `skipped`; a köteg törzsét a hamis API a valódi sémával ellenőrzi. (3) A kimenet: `data/index/loadtest/<run-id>/{requests.jsonl, run.json, summary.json}` (a `data/index/` git-ignorált). (4) A kliens `/ready`-ből tudja, mock-e a háttér; ismeretlen háttér valódinak számít (zár, memória-őr, becsült idő). Valódi háttérnél az őr minden kérés indítása előtt fut; a `RunLock` a fájlok írása előtt. (5) A `percentile` ranghatára egész aritmetikával számol. (6) A hibaarány kérésenként számol (egy kérés hibás, ha bármely szakasza az); az 5xx a kliens által látott API-válasz, a „modellszerver 5xx” a trace `server_errors`-a. (7) Nincs folytathatóság (megszakítás után újraindul), a kártya nem kéri.
  - Mutáció: 51 mutáns (keverék, kerekítés, mag, CV-k, jóváhagyás; rang, 5xx-határ, hibaarány, átvitel, prefill/decode, n/a; első tartalom, gyorsítótár-hívások, első opció, köteg, újrapróbálás, időmérés, időkorlát, őr, párhuzamosság, zár, alapértékek): 50 elbukott; 1 túlélő (`thread_ids[-1]` helyett `[0]`: egy futás minden szakasza ugyanazon a szálon fut, egyenértékű). Az első kör megosztott jegyzettömb-szkripttel futott, egy másik ágens szkriptje ütközött vele, ezért a végső kör privát mappából (`t45mut/`) futott újra az utolsó kódon; minden mutált fájl visszaállítva, a `git status` csak a kártya fájljait mutatja.
  - Parancsok: `uv run pytest tests/loadtest tests/evaluation/test_leakage.py -q` -> `547 passed, 1 deselected`; `uv run ruff check . --no-cache` -> `All checks passed!`; `uv run ruff format --check .` -> `543 files already formatted`; `uv run mypy` -> `Success: no issues found in 341 source files`. A teljes `poe check` nincs futtatva (vezénylő).
  - Leggyengébb pont: a valódi háttéren a `first_content_ms` csak akkor értelmes, ha az SSE-t a kliens folyamatosan olvassa (valódi HTTP); az ASGI-transzport pufferel, ezért tesztben az idők egy tickelő órával vannak ellenőrizve, valódi időzítés csak a T-47 futásán derül ki. Javítás: a T-47 első mock-futásán ellenőrizni, hogy az első tartalom ideje kisebb a teljesnél.
- 2026-12-15, vezénylő, átnézés: a kitalált munkaköri szövegek a modulban, az eval szövegeiből nincs bennük (a szivárgás-teszt a teljes `src/`-t nézi); a `calibrate` változatlan. Az eltéréseket elfogadtam (Q141); a folytatható valódi futás a T-46, az első tartalom idejének és a megerősítési lépésnek az ellenőrzése a T-47 pontosítása lett. A mutációs próbát a közös scratchpad ütközése után saját mappából, a végső kódon újrafuttatta (51-ből 50 elkapva, egy egyenértékű).
