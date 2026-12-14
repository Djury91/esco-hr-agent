# T-37 – `calibrate` és `warm-cache`

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 3. szelet (mérés és dokumentáció) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-07, T-17, T-25, T-28, T-29 |
| Állapot | new |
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

- (üres)
