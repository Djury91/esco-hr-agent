# T-37 – `calibrate` és `warm-cache`

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 3. szelet (mérés és dokumentáció) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-07, T-17, T-25, T-28, T-29 |
| Állapot | implemented |
| Ág | `feat/t-37-calibrate-es-warm-cache` |
| Design-hivatkozás | `docs/DESIGN.md` § 8.1 (időkorlát), 12.1 (`warm-cache`), 16.3; ADR-012; STATUS Q82, Q89 |

## Cél

A `calibrate` méri a gép sebességét (prefill és decode token/s, beágyazás doc/s), és a hardverprofillal együtt
rögzíti; ezt olvassa az időkorlát és a terheléses becslés. A `warm-cache` kinyeri a bemutató CV-k készségeit a
tartós gyorsítótárba, hogy az első kérés gyors legyen.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/loadtest/calibrate.py`, `loadtest/cli.py` (`calibrate` alparancs),
  `src/esco_hr_agent/extraction/warm.py`, `extraction/cli.py` (`warm-cache`)
- `src/esco_hr_agent/llm/ollama.py` (a kalibrációs fájl olvasása az időkorlát-képlethez)
- `pyproject.toml`, `uv.lock` (poe feladatok: `calibrate`, `warm-cache`)
- `compose.yaml` (`warm-cache` szolgáltatás), `CLAUDE.md` („Commands” tábla)
- `tests/loadtest/test_calibrate.py`, `tests/extraction/test_warm_cache.py`,
  `tests/docker/test_compose_static.py` (új sor a `warm-cache`-re)

Nem része a kártyának:

- A valódi `calibrate` és `warm-cache` futtatása (kézi, ld. AC-9, AC-10).

## Elfogadási kritériumok

- **AC-1:** `calibrate` rögzített hívássorozatot futtat a modellen: egy hosszú prompt rövid kimenettel (prefill),
  egy rövid prompt hosszú kimenettel (decode); az Ollama saját számlálóiból (`prompt_eval_count`,
  `prompt_eval_duration`, `eval_count`, `eval_duration`) `prefill_tps` és `decode_tps` számol. A beágyazás
  `embed_dps` a T-11 beágyazóval, rögzített szövegekkel.
- **AC-2:** A kimenet `data/index/calibration.json`: az értékek, a hardverprofil (T-29 `hardware_profile`), a
  modell digestje, a mérés ideje és a minták száma. Az első értékek a referenciagépről (prefill 36, decode 8,8
  token/s, ADR-012) a `docs/measurements/calibration.md`-ben a kézi futás után.
- **AC-3:** Az időkorlát-képlet (T-07) a `calibration.json`-ból veszi a sebességeket, ha a fájl megvan és a
  modell digestje egyezik; különben az alapértékekből (36 / 8,8). Eltérő digestnél figyelmeztet, nem használja.
- **AC-4 (negatív):** Ha a modell nem elérhető, vagy a mock háttér fut, a `calibrate` nem ír értéket („nincs
  valódi modell”, nem nulla kilépési kód); mock számot soha nem rögzít valódi mérésként.
- **AC-5 (negatív):** A `calibrate` a `RunLock` (T-29) alatt fut: ha már fut valódi-modelles futás,
  `AlreadyRunning`; a memória-őr (T-29 `host_guard`) is érvényes.
- **AC-6:** `warm-cache`: a `data/synthetic/cvs/manifest.yaml` minden CV-jét a T-15 `guard_input` útján
  maszkolja, és a T-16 kinyerést `scope="demo"` tartós gyorsítótár-bejegyzésként menti (T-17).
- **AC-7:** Idempotens és folytatható (`ResumableRun`, T-29): a már gyorsítótárban lévő CV-t kihagyja (0 LLM-hívás),
  megszakítás után a következő CV-vel folytatja; indulás előtt kiírja a becsült időt (kb. 2 perc / CV).
- **AC-8 (negatív):** Mock módban (`LLM_BACKEND=mock`) a `warm-cache` kihagyja magát, kilépési kód 0, és kiírja,
  hogy kihagyott. Hibás vagy félbemaradt CV (`llm_error`, `partial`) nem kerül a gyorsítótárba (T-17 AC-4), a parancs a hibát jelenti és
  nem nulla kilépési kóddal végez, de a többi CV-t feldolgozza.
- **AC-9 (valódi modell, kézi):** `uv run poe calibrate` a referenciagépen lefut; az értékek a
  `docs/measurements/calibration.md`-ben vannak a hardverprofillal. Egyszerre csak egy valódi-modelles futás.
- **AC-10 (valódi modell, kézi):** `uv run poe warm-cache` a hat CV-vel lefut (kb. 12 perc); a második futás
  mind a hatot kihagyja. Kézi parancs, a kimenet a naplóba kerül.
- **AC-11:** A `compose.yaml` `warm-cache` szolgáltatása a `setup` profilban van, az `ingest` és az `ollama-init`
  után fut, a `./data` kötetet csak olvasásra és az `app-state` kötetet írásra kapja; a `compose.mock.yaml`-ban
  nincs benne (DESIGN 12.1).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/loadtest/test_calibrate.py` | hamis számlálók → kézzel számolt token/s | mock |
| AC-2 | `tests/loadtest/test_calibrate.py` | a fájl mezői | mock |
| AC-3 | `tests/loadtest/test_calibrate.py` | egyező/eltérő digest; hiányzó fájl | mock |
| AC-4 | `tests/loadtest/test_calibrate.py` | mock háttér; nem elérhető modell | mock |
| AC-5 | `tests/loadtest/test_calibrate.py` | zár; memória-őr | mock |
| AC-6 | `tests/extraction/test_warm_cache.py` | hat CV; `scope="demo"` | mock |
| AC-7 | `tests/extraction/test_warm_cache.py` | második futás 0 hívás; megszakítás és folytatás; idő kiírása | mock |
| AC-8 | `tests/extraction/test_warm_cache.py` | mock mód; hibás CV | mock |
| AC-9 | – | `uv run poe calibrate` | valódi modell, kézi |
| AC-10 | – | `uv run poe warm-cache` kétszer | valódi modell, kézi |
| AC-11 | `tests/docker/test_compose_static.py` | profil, sorrend, kötetek; mock-compose-ban nincs | mock |

## Megjegyzések az implementálónak

- Kiindulás (másolni): `spikes/llm-speed/` (a prefill/decode mérés: `ollama_lib.py::chat`, `counters`; a README
  a módszerhez).
- A kalibrációs hívások a T-07 klienst használják; a hívássorozat a `calibrate.py` állandója (nem a promptok
  verziózott fájljaiból).
- A T-17 `extract_cached` a `scope="demo"`-t kapja a `warm-cache`-ben; a futásidejű kérések `session:<id>`-t.
- A szkript a modellt nem tölti le; az `ollama-init` dolga.

## Pontosítás a T-25-ből

- Modell nélkül a `warm-cache` `LLM_BACKEND=mock`, `APP_MODE=demo` mellett fut (a `test` módban szkriptelt mock van, az minden hívásnál hibát ad). A gyorsítótár kulcsában
  benne van a modell kivonata (`demo-mock-v1`), ezért a mock és a valódi modell eredménye nem keveredik.

## Napló

- 2026-12-15, implementáló (solo, teszt előbb): elkészült a `calibrate` (`src/esco_hr_agent/loadtest/calibrate.py`, `loadtest/cli.py`) és a `warm-cache` (`src/esco_hr_agent/extraction/warm.py`, `extraction/cli.py`); az `llm/ollama.py` az időkorláthoz olvassa a `calibration.json`-t (`calibration_path`, `calibrated_speeds`); `pyproject.toml` két poe-feladat (`calibrate`, `warm-cache`), `uv.lock` és függőség nem változott; `compose.yaml` `warm-cache` szolgáltatás; `CLAUDE.md` „Commands” táblájának két sora. AC-1–AC-8 és AC-11 kész és tesztelt; **AC-9 és AC-10 nyitva**: a kézi, valódi-modelles futás a vezénylő dolga.
  - Tesztek előbb: a három új/bővített tesztfájl a kód nélkül elbukott (gyűjtési hiba a `tests/loadtest/test_calibrate.py`-ban és a `tests/extraction/test_warm_cache.py`-ban, 7 bukott teszt a `tests/docker/test_compose_static.py`-ban), a kód után mind zöld. `tests/loadtest/test_calibrate.py` (AC-1–AC-5, a poe-feladat), `tests/extraction/test_warm_cache.py` (AC-6–AC-8, a parancssor, a zár), `tests/docker/test_compose_static.py` (AC-11: hat új teszt; a `test_services_of_the_base_file` és a „csak az `api` írja az `app-state`-et” teszt módosult: most `warm-cache` is ott van).
  - **Döntés: AC-8 és a T-25-ös pontosítás.** Az AC-8 „mock módban kihagyja magát” és a pontosítás „modell nélkül `LLM_BACKEND=mock`, `APP_MODE=demo` mellett fut” csak együtt igaz, ha a kihagyás a **szkriptelt** mock-ra vonatkozik: a `warm-cache` kihagyja magát, ha `LLM_BACKEND=mock` és `APP_MODE` nem `demo` (a `test` mód szkriptelt mock-ja minden hívásnál hibát adna; a `loadtest` módot sem melegítjük, az a terhelésmérés alapja), és fut a bemutató mock-kal `APP_MODE=demo` mellett. A gyorsítótár kulcsában a modell kivonata (`demo-mock-v1`) van, ezért a mock és a valódi eredmény nem keveredik (`test_the_demo_mock_warms_the_cache_under_its_own_digest`: mind a hat kulcsban ott a `:demo-mock-v1:`). Mindkét oldal tesztelt (`test_a_mock_run_outside_the_demo_mode_skips_itself_and_exits_zero[test|loadtest]`). A `calibrate` ezzel szemben **minden** mock módban visszautasít (AC-4): mock számot soha nem rögzít mérésként.
  - Döntések, eltérések: (1) **A `warm-cache` nem használja a `ResumableRun`-t és nem importál a `loadtest`-ből.** Az `api` kép (a compose-szolgáltatás képe) csak az `ml` és `api` csoportot telepíti, a `psutil` a `dev`-ben van, és a `runguard`/`hardware` modul tetején importálja; a `./data` kötet a szolgáltatásban csak olvasható (AC-11), a `RunLock` pedig oda írna (`data/index/run.lock`). Az újraindíthatóságot a gyorsítótár adja: minden CV eredménye azonnal tárolódik (`extract_cached`), a tárolt CV 0 hívással kimarad, a megszakítás után a következő CV-vel folytat (`test_an_interrupted_run_goes_on_with_the_next_cv`); a becsült időt (`kb. 2 perc / CV` a még hátralévő CV-kre) a `warm.py` maga írja ki. (2) A **`RunLock`-ot** a `extraction/cli.py` ott veszi fel, ahol a gazdagép-eszközök megvannak (`loadtest.runguard` importálható: `poe warm-cache` a gépen); a képben az import `ImportError`-ral elbukik, és ott zár nélkül fut (a compose-sorrend az őr). Ez a zár egyetlen, megnevezett kivétele; tesztelt (`test_the_command_runs_without_a_lock_where_the_host_tools_are_not_installed`). (3) A `warm-cache` két további zárt hibázást kapott, amit a kártya nem ír elő: a gyorsítótár kikapcsolva (`EXTRACTION_CACHE=off`) esetén nem indul (a `NoCache` nem tárolna semmit), és a valódi modellnél a `warm_up()` (digest és rövid hívás) ellenőrzése előzi meg a hívásokat: egy másik digestű modell a kulcsban a rögzített digesttel kerülne a gyorsítótárba (mérgezés). Kilépési kód 2. (4) Az `ollama.py`-ban a **kezelő által beállított sebesség** (`PREFILL_TOKENS_PER_S`, `DECODE_TOKENS_PER_S`, a `Settings.model_fields_set`) erősebb a fájlnál; ez az AC-3-nál több, de nélküle a fejlesztő gépén a `data/index/calibration.json` (a valódi futás után) megváltoztatná a T-07 meglévő tesztjét, amely a sebességeket explicit adja (`test_the_limit_is_taken_from_the_estimate_and_the_settings`). Hiányzó, hibás vagy más digestű fájlnál figyelmeztetés a naplóba, és az alapértékek (36 / 8,8) maradnak; a fájlt soha nem használja félig. (5) Az `OllamaBackend` a sebességeket a létrehozáskor olvassa (egyszer): a `calibrate` után a futó API-t újra kell indítani, hogy az új időkorlátot használja. (6) A `calibrate` a hívássorozatot a T-07 `OllamaBackend`-en futtatja, a számlálók a `RawChat`-ből jönnek (`prompt_eval_count`/`_duration`, `eval_count`/`_duration`, ns); a hívássorozat a `calibrate.py` állandója: 3 prefill-hívás (~3 250 karakter, 1 kimeneti token, mindegyik első sora más, hogy prompt-gyorsítótár ne válaszoljon), 3 decode-hívás (rövid prompt, `num_predict` 128), a beágyazás: 64 rögzített szöveg, egy bemelegítő futás után 3 mért futás, 8 szál (az ingest sebessége). Az érték a minták **mediánja**; a fájl a nyers mintákat is tartalmazza (`sample_values`). Egy mérés, amelynek hiányzik a számlálója vagy egytokenes a decode-válasza, hiba (`CalibrationError`), és nem ír semmit; egy bukott futás a korábbi fájlt érintetlenül hagyja (egy lépéses írás). (7) A memória-őr (`host_guard`) a futás előtt és minden hívás előtt megkérdezi a gazdagépet; ahol a Windows-számok nem olvashatók (nem Windows), az őr zárt hibázással megáll, mint a `measure-memory`.
  - Parancsok: `uv run pytest tests/loadtest/test_calibrate.py tests/extraction/test_warm_cache.py tests/docker/test_compose_static.py -p no:cacheprovider -q` -> `150 passed`; `uv run pytest tests/loadtest tests/extraction tests/docker tests/llm tests/cv tests/unit -q -p no:cacheprovider` -> `1118 passed, 14 deselected`; `uv run ruff check --no-cache .` -> `All checks passed!`; `uv run ruff format --check .` -> `474 files already formatted`; `uv run mypy` -> `Success: no issues found in 287 source files`. A teljes `poe check` nincs futtatva (a vezénylő futtatja, Q116).
  - 27 mutáció (`mutate.py` a vezénylő jegyzettömbjében; mind a három tesztfájlon fut, első bukásnál megáll): a token/s képlete (`*` a `/` helyett, ms-egység, a prefill a kimeneti számlálóból), medián helyett átlag, a decode egy tokennel, a digest-ellenőrzés az időkorlát-képletben (elhagyva és megfordítva), a kezelő által adott sebesség elhagyása, a háttér ami nem olvassa a fájlt, a mock-elutasítás, a `RunLock` és a memória-őr elhagyása a `calibrate`-ben, a nem kész modell figyelmen kívül hagyása, a hibás ágon írás, a gyorsítótárban lévő CV kihagyásának elhagyása, a hibás CV sikerként számolása, a munkamenet-hatókör (`session:`) a `demo` helyett, a mock-kihagyás elhagyása és a bemutató mock kihagyása, a kikapcsolt gyorsítótár, a hibás CV mellett 0-s kilépési kód, az első hiba utáni leállás, a készenlét figyelmen kívül hagyása, a maszkolás kihagyása (nyers szöveg a modellnek), a `warm-cache` zárának elhagyása, a zár importhibájának kezelése, az `ro` jelző a `compose.yaml`-ban: **mind a 27 elbukott egy teszten, nem maradt túlélő.** A „hibás CV nem kerül a gyorsítótárba” szabály kódja a T-17 `StoredCache.put`-jában van (ott van a saját tesztje); itt a `warm.py` oldala (a státusz vizsgálata, a kilépési kód, a többi CV feldolgozása) mutált, és a teszt a SQLite-fájl sorait számolja.
  - **Nincs lefuttatva:** a valódi `uv run poe calibrate` és `uv run poe warm-cache` (AC-9, AC-10, kézi), Docker (a `compose.yaml` csak YAML-ként olvasva; hogy a `docker compose run warm-cache` az `ingest` és `ollama-init` függőségeket a `setup` profil nélkül is elindítja-e, kézi próba), a beágyazó modellfájl (`OnnxE5Embedder`) a `calibrate`-ben, a `windows_memory` és a `SystemHardwareSource` valódi hívásai (a T-29 kódja, itt hamis forrással).
  - Leggyengébb pont: a `calibrate` hívásainak időkorlátja az **alapsebességekből** számolódik (a `call_timeout_s` 36 / 8,8-cal, mert a mérés előtt nincs fájl), a 3 250 karakteres prefill-hívás korlátja kb. 70 s, a decode-é 30 s. Egy a referenciagépnél több mint kétszer lassabb gépen (vagy hideg betöltés után) a mérés időtúllépéssel elbukik, mielőtt számot adna. Javítás: a `calibrate`-nek külön, nagyvonalúbb korlát kell (például a `warm_up` `WARM_UP_TIMEOUT_S`-éhez hasonló fix 300 s a mérőhívásokra); ehhez az `OllamaBackend`-nek kellene egy felülírható korlát, ami az `ollama.py` további módosítása, ezért követő kártyára hagyom. Második gyenge pont: a `warm-cache` zár nélkül fut a konténerben; ha a `psutil` bekerül az `api` csoportba, az import sikerül, és a `RunLock` az olvasható `./data` kötetre próbálna írni: a szolgáltatás elbukna. Javítás: a zár a `STATE_DIR`-ben legyen (a `RunLock` útvonala paraméter), vagy a `calibrate` és a `warm-cache` közös zárútvonalat kapjon a `Settings`-ből.
- 2026-12-15, vezénylő, átnézés: a kód és a tesztek rendben, az eltéréseket elfogadtam. (1) Az AC-8 és a T-25 pontosítása együtt igaz: mock háttérrel a `warm-cache` csak `APP_MODE=demo` mellett fut (a bemutató mock saját digestjével), minden más mock módban kihagyja magát 0-s kódon; a `calibrate` minden mock módot elutasít. (2) A `warm-cache` nem használja a `ResumableRun`-t: a gyorsítótár maga a folytatás állapota, ez egyszerűbb és ugyanazt adja. (3) A konténerben a `warm-cache` zár nélkül fut (a `./data` csak olvasható, a `psutil` nincs az `api` képben); a gépen fogja a zárat. Követő tétel (STATUS Q134): a zár útvonala a `STATE_DIR`-be vagy a `Settings`-be kerüljön, mielőtt a `psutil` az `api` csoportba kerülne. (4) A kézzel beállított sebesség (`PREFILL_TOKENS_PER_S`, `DECODE_TOKENS_PER_S`) erősebb a fájlnál; a `model_fields_set` a környezeti változóból jött értéket is beállítottnak veszi. (5) A leggyengébb pont (a mérőhívások időkorlátja az alapsebességből jön, kb. 70 s és 30 s) ezen a gépen elég, mert az alapértékek épp a referenciagép mért számai; ha az AC-9 kézi futása időtúllépéssel áll meg, a mérőhívások külön, fix korlátot kapnak (Q134). A README-be kerül (T-48): a `calibrate` után az API-t újra kell indítani (a háttér egyszer olvassa a fájlt), és a memória-őr Linuxon mindig megállítja a `calibrate`-et, ahogy a `measure-memory`-t is.
- 2026-12-15, vezénylő, csomag-átnézés (ítélet: javítások után mehet) és javítások (STATUS Q138), a tesztek előbb: a kalibrációs sebesség 0,1–1000 token/s-on kívül érvénytelen; olvashatatlan memóriánál a `calibrate` megmondja, hogy az őr csak Windowson olvas; a `loadtest` parancssora Ctrl+C-re üzenettel áll meg; a `warm-cache` csak a hiányzó `psutil` miatt fut zár nélkül (más importhiba hiba marad), a gyorsítótár megnyitásának hibája 2-es kód. A hardverprofil összevetése és a compose `depends_on: ingest` nem változott (indoklás a Q138-ban).
- 2026-12-15, vezénylő, AC-9 (kézi, valódi modell, a referenciagépen): `LLM_BACKEND=ollama DATA_DIR=<fő checkout>/data uv run poe calibrate` -> exit 0, 2 p 45 s (a kiírt becslés 4 p): „Kalibráció kész: prefill 36,4 token/s, decode 9,0 token/s, beágyazás 42,3 doc/s.” A fájl a `data/index/calibration.json` (nem kerül a repóba); utána az `api` újraindult, hogy beolvassa. Az AC-10 (`warm-cache` kétszer) a T-47 után, szerdán fut: ma éjjel hideg kinyerési gyorsítótárral kell indulnia a T4 és T5 sornak (STATUS Q152).
