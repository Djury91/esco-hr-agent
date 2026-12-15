# T-46 – Terheléses mátrix, kalibrációs becslés, jelentés és a két kapcsoló szabálya

| Mező | Érték |
|---|---|
| Fázis | F4 |
| Szelet | 3. szelet (mérés és dokumentáció) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-37, T-45 |
| Állapot | done |
| Ág | `feat/t-46-terheles-matrix` |
| Design-hivatkozás | `docs/DESIGN.md` § 16.1, 16.2, 16.3, 16.4, 12.2; ADR-012 (A két nyitott kapcsoló); STATUS Q73, Q76, Q88, Q89 |

## Cél

A terheléses mátrix (T1, T3–T7) vezérelhető, folytatható részekben fut, a jelentés a becslést és a mérést egymás
mellé teszi, megnevezi a szűk keresztmetszetet, és a két nyitott kapcsolóról (prompt-gyorsítótár, `use_mmap`)
az **előre rögzített szabály** kódból dönt.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/loadtest/matrix.py`, `loadtest/estimate.py`, `loadtest/report.py`, `loadtest/switches.py`,
  `loadtest/cli.py` (`matrix`, `report`, `switches` alparancs)
- `tests/loadtest/test_matrix.py`, `tests/loadtest/test_estimate.py`, `tests/loadtest/test_report.py`,
  `tests/loadtest/test_switches.py`

Nem része a kártyának:

- A futás végrehajtása (T-47). A T2 (DESIGN 19.2).

## Elfogadási kritériumok

- **AC-1:** A mátrix (DESIGN 16.1): T1 mock, 200 kérés, párhuzamosság 1, 2, 4, 8; T3 valódi, **gyorsítótár nélkül**,
  50 kérés, 1; T4 valódi, gyorsítótárral, 50 kérés, 1; T5 valódi, gyorsítótárral, 2 × 20 kérés, párhuzamosság 2 és 4; T6
  valódi, `LLAMA_ARG_CACHE_RAM=1024`, 10 kérés, 1 (a T3 ugyanazon 10 kérése); T7 valódi, `use_mmap: true`, 10 kérés, 1
  (ugyanazon a 10 kérésen). A valódi modell összesen 160 kérés; becsült idő: T3 2,5 óra, T4 0,5, T5 0,4, T6 0,5, T7 0,5
  (összesen 4,4 óra).
- **AC-2:** Minden futás indulás előtt kiírja a becsült időt (16.1), a `ResumableRun` (T-29) rövid részekre bontja,
  és megszakítás után folytatható; egyszerre csak egy valódi-modelles futás (`RunLock`), memória-őr (T-29).
- **AC-3 (negatív):** A T6 és T7 a T3 **ugyanazon 10 kérésén** megy (azonos `seed` és azonos kéréssorozat; a teszt
  a kérés-azonosítók egyezését ellenőrzi); más sorozat érvénytelen összehasonlítás.
- **AC-4:** `estimate_request_time(calls, embeds, t_mock, calibration)` a DESIGN 16.3 képlete: `Σ_hívások
  [prompt_tokens / prefill_tps + output_tokens / decode_tps + t_betöltés] + beágyazások / embed_dps + T_mock(útvonal)`,
  a `calibration.json` (T-37) értékeivel; a jelentés útvonalanként a becslést és a mérést egymás mellett adja.
- **AC-5:** A jelentés (`docs/measurements/loadtest.md`, magyar): útvonalanként p50/p95/p99; átvitel; hibaarány;
  5xx-ek és újrapróbálások; első hasznos tartalom ideje; csomópontonkénti időarány; prefill/decode arány; `queue_ms`;
  konténerenkénti memória és a Windows commit (T-29 pillanatképek); a **szűk keresztmetszet megnevezve
  bizonyítékkal**; az **O1** és **O2** optimalizáció a várt (179 s → 38 s a keverék átlagára; a közös előtag prefillje
  47%-kal rövidebb) és a mért hatásával; az O5 „mérve, elvetve”.
- **AC-6:** A jelentés minden számhoz kiírja a hardverprofilt (T-29), a modell digestjét, a beállításokat; és hogy a
  felhasználó gondolkodási ideje kimarad.
- **AC-7:** `decide_cache_switch(t3_10, t6_10, windows_free_gb, commit_fraction) -> Decision`: **átáll**
  `LLAMA_ARG_CACHE_RAM=1024`-re, ha a kérések átlagos ideje legalább **15%-kal** csökken **és** a Windows szabad
  memóriája **1,5 GB felett**, a commit **90% alatt** marad (ADR-012, STATUS Q88); egyébként marad a 0.
- **AC-8:** `decide_mmap_switch(decode_tps_default, decode_tps_mmap, container_mem_default_gb, container_mem_mmap_gb)
  -> Decision`: **átáll** `use_mmap: true`-ra, ha a decode **legfeljebb 5%-kal** lassul **és** a konténer memóriája
  **legalább 1 GB-tal** kisebb (ADR-012, STATUS Q88).
- **AC-9 (negatív, határértékek):** A kapcsolók tesztelik a határt mindkét oldalról: 14,9% javulás → nem áll át, 15,0% → át;
  Windows szabad 1,5 GB → nem (a szabály „felett”), 1,51 → igen; commit 90% → nem (a szabály „alatt”), 89,9% → igen;
  decode 5,0% lassulás → át, 5,1% → nem; memória 1,0 GB különbség → át, 0,99 → nem.
- **AC-10:** A döntés indoklással jön vissza (`Decision.reason`: melyik feltétel teljesült/nem), és a jelentés tartalmazza.
- **AC-11:** A kapcsolók döntése **nem módosítja** a konfigurációt automatikusan: a jelentés javaslatot ad, a váltást a
  vezénylő hagyja jóvá és külön kártya/ADR-módosítás végzi (PRINCIPLES 8; „a döntés a mérés után, a rögzített szabály
  szerint”).
- **AC-12:** A jelentés közli a 6 GB-os VM memóriáját a terhelés alatt (T-29 `evaluate_memory` verdiktje a T4/T5
  alatt), és ha nem „elfér”, a 12.2 tartaléklépést.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/loadtest/test_matrix.py` | hét sor; kérésszámok; összidő | mock |
| AC-2 | `tests/loadtest/test_matrix.py` | idő-kiírás; megszakítás; zár | mock |
| AC-3 | `tests/loadtest/test_matrix.py` | azonos 10 kérés | mock |
| AC-4 | `tests/loadtest/test_estimate.py` | kézi számítás; hiányzó kalibráció | mock |
| AC-5 | `tests/loadtest/test_report.py` | a jelentés minden szakasza | mock |
| AC-6 | `tests/loadtest/test_report.py` | profil, digest, gondolkodási idő | mock |
| AC-7 | `tests/loadtest/test_switches.py` | a gyorsítótár-szabály négy kimenetele | mock |
| AC-8 | `tests/loadtest/test_switches.py` | az mmap-szabály négy kimenetele | mock |
| AC-9 | `tests/loadtest/test_switches.py` | az összes határérték | mock |
| AC-10 | `tests/loadtest/test_switches.py` | `reason` | mock |
| AC-11 | `tests/loadtest/test_switches.py` | a konfiguráció nem módosul | mock |
| AC-12 | `tests/loadtest/test_report.py` | memória-verdikt a jelentésben | mock |

## Megjegyzések az implementálónak

- **Itt van a két nyitott kapcsoló szabálya** (ADR-012, STATUS Q88): a szabály előre rögzített; az F4 futás ezt
  alkalmazza, mérés után nem változtatható.
- Pontosítás: a STATUS Q73/Q76 az „érdemben” szót használja, a Q88 és az ADR-012 számokat; az ADR-012 a gyorsítótár-szabályhoz
  a Windows memóriát is hozzáteszi, a Q88 csak „a memóriahatárok teljesülnek”-et mond. A kártya az ADR-012 szövegét
  követi (szigorúbb).
- A „kérések átlagos ideje” a T3 első 10 és a T6 mind a 10 kérésének átlaga.
- Kiindulás (másolni): `spikes/reverse-matching/m1_common.py` (`mem_snapshot`, `memory_ok`) és
  `spikes/llm-speed/ollama_lib.py` (a számlálók); a T-29 már átvette.

## Pontosítás a T-45-ből (STATUS Q141)

- A valódi terheléses futás folytatható legyen: a `load_run` a `runguard.ResumableRun`-nal részekre bontható
  (50 valódi kérés kb. 2,5 óra; a hosszú valódi modelles futás 10 percnél rövidebb, folytatható részekben,
  előtérben megy). Megszakítás után ugyanaz a parancs a következő kéréssel folytatja, a kész kérések nem ismétlődnek.
- A mátrix és a jelentés a `loadtest/metrics.py` `summarise`, `render` és `percentiles` függvényét és a
  `PERCENTILE_METHOD`, `THINK_TIME_NOTE` állandót használja, nem írja újra.
- A becslés a `calibration.json`-t és a mock-futás `T_mock` idejét veszi; a kérésenkénti alapbecslés 179 s
  kikapcsolt kinyerési gyorsítótárral, a T4 gyorsítótáras futáshoz `--seconds-per-request 38`.

## Napló

- 2026-12-15, implementáló (solo, teszt előbb): elkészült a mátrix, a becslés, a jelentés és a két kapcsoló szabálya. Új: `loadtest/switches.py` (`decide_cache_switch`, `decide_mmap_switch`, `Decision` az indoklással és a feltételekkel; a küszöbök egész százalékban, hogy a határérték ne csússzon lebegőpontos zajon), `estimate.py` (`load_calibration`, `estimate_request_time`, `mean_work`; hiányzó vagy hihetetlen kalibráció `CalibrationUnavailable`), `matrix.py` (a hat sor tíz futása, `planned_requests`/`comparable`, `setting_problems`, a folytatható motor `run_resumable`, `MemorySampler`), `report.py` (`load_runs`, `build_report`, `evaluate_switches`); a `cli.py` új `matrix`, `report`, `switches` alparancsa és a `run` folytathatóvá tétele (Q141); `pyproject.toml` három poe-feladat (`loadtest-matrix`, `loadtest-report`, `loadtest-switches`) a `loadtest` után, a `CLAUDE.md`-ben három sor a `loadtest` sor után és egy mondat a `loadtest` sorban. Tesztek: `tests/loadtest/test_switches.py`, `test_estimate.py`, `test_matrix.py`, `test_report.py`. `uv.lock` és függőség nem változott.
  - Döntések, eltérések: (1) **A `run` módosult** (a folytathatóság miatt, ahogy a kártya engedi): a `load_run` a `matrix.run_resumable`-t használja, ez a `ResumableRun` fölött fut (`asyncio.to_thread`), a kérések egyesével (vagy `concurrency` darab csúszó ablakban) készülnek el, és kérésenként egy sor kerül az `<futás>.jsonl` állapotfájlba; a `requests.jsonl` az állapotfájlból áll vissza minden induláskor, így megszakítás után nincs dupla vagy félkész sor. A T-45 `run` tesztjei változatlanul zöldek (a `RunOptions` két új, alapértékes mezőt kapott a végén: `part_seconds`, `matrix`). Új kimeneti kód: **3** = a rész időre véget ért, ugyanaz a parancs folytatja; valódi háttéren a rész 540 s-nál nem hosszabb (`--part-seconds`, 0 = korlát nélkül), mocknál nincs korlát. Folytatáshoz kell az explicit `--run-id` (az alapérték időbélyeg, minden hívás új futás); más mag, kérésszám vagy párhuzamosság ugyanazon azonosítóval elutasítva. Hardverprofil-változás a `ResumableRun` szabálya szerint megállítja a folytatást. (2) Az ablak miatt párhuzamosságnál a lezáratlan, de kész kérések (legfeljebb `concurrency - 1`) megszakításkor újra futnak; az egyesével futó (c = 1) esetben egy sem. (3) A „hét sor” a kártya tesztterv-sora: a mátrix hat sor (T1, T3–T7), a T2 a kártya szerint nincs benne; tíz futásra bomlik (T1 négy, T5 két futás). (4) T5: a két rész ugyanazt a 20 kérést kapja (azonos mag), hogy a 2 és 4 párhuzamosság összevethető legyen; a gyorsítótár állapota a második részben melegebb lehet (lásd a leggyengébb pontot). (5) A mátrix-futás indulás előtt ellenőrzi, hogy a `/ready` háttere (mock/valódi) és a folyamat beállításai (`EXTRACTION_CACHE`, `LLAMA_ARG_CACHE_RAM`, `USE_MMAP`) a sorhoz valók; különben exit 2 és magyar üzenet. A szerver beállításait a kliens a saját környezetéből tudja (a `/ready` nem adja), ezért ugyanazt az `.env`-et kell használni. (6) A „konténer memóriája” a `ollama` nevű konténer csúcshasználata a futás pillanatképei között, GiB-ben (a szigorúbb egység: 1 GiB > 1 GB). A Windows szabad memória a T6 pillanatképeinek legkisebb, a commit a legnagyobb értéke (a legrosszabb pillanat dönt). (7) A beágyazási tag a jelentésben 0, mert a `T_mock` (a mock-futás valódi keresést használ) a beágyazást tartalmazza; a `estimate_request_time` `embeds` paramétere ettől még a DESIGN 16.3 képlete. A betöltési idő (`load_s`) alapértéke 0 (a modell memóriában marad). (8) A memóriamérő pillanatképeket csak valódi futás készít (`memory.jsonl`, legalább 30 s közökkel, a rész indulásakor kötelezően); a mock nem.
  - Mutáció: 93 mutáns (a kapcsolók határai és feltételei, a képlet tagjai, a kalibráció határai és típusai, a mátrix darabszámai és idői, a közös 10 kérés ellenőrzése, a beállítás-ellenőrzés, a folytatás: állapotfájl-visszaállítás, részidő, ablak, őr, kilépési kód, a jelentés kapcsolóbemenetei és memória-csúcsai): 86 elkapva elsőre, 7 túlélő (egyelemű átlag, a `wall_s`, a párhuzamosság-határ, a rész tanuló időbecslése, a kérésszám-ellenőrzés a folytatásnál, a mock csendessége, az `ollama` konténer csúcsa) -> mindegyikre teszt készült, a végső kódon mind a 93 elkapva. A futtató privát mappából ment (`scratchpad/t46/`), minden mutált fájl visszaállítva.
  - Parancsok: `uv run pytest tests/loadtest tests/evaluation/test_leakage.py -q` -> `707 passed, 1 deselected`; `uv run ruff check . --no-cache` -> `All checks passed!`; `uv run ruff format --check .` -> `551 files already formatted`; `uv run mypy` -> `Success: no issues found in 349 source files`. A teljes `poe check` nincs futtatva (vezénylő).
  - Leggyengébb pont: a jelentés a kapcsolók bemenetét (a T3 első 10 kérése, a T6 és T7 ugyanazon kérései) a lemezen lévő fájlokból olvassa, és a futások beállításait a kliens környezetéből, nem a szerverétől: ha a szerver `.env`-je eltér a kliensétől, a beállítás-ellenőrzés nem látja. Javítás: a `/ready` adja vissza a szerver `llama_arg_cache_ram`, `use_mmap`, `extraction_cache` értékét (T-23/T-24 módosítás), és a `setting_problems` azt hasonlítsa.
- 2026-12-15, vezénylő, átnézés: az eltéréseket elfogadtam (Q144). A gyenge pont valódi: a stack beállítását a kliens a saját környezetéből olvassa; a `use_mmap` és az `extraction_cache` az API-ban dől el, a `LLAMA_ARG_CACHE_RAM` az Ollama-konténerben (a `compose.yaml`-ban most fix „0”). A javítás a csomag-átnézés után, a 17. csomag javításai között (teszttel előbb).
- 2026-12-15, vezénylő, csomag-átnézés: az ítélet „merge after fixes”, 10 megállapítás (1 magas, 5 közepes); a javítások tervét a STATUS Q146 rögzíti, mind teszttel előbb.
- 2026-12-15, vezénylő, a csomag-átnézés javításai (STATUS Q146, Q147), teszttel előbb: új `tests/loadtest/test_review17.py` (F1–F10 és az óra, 51 teszt), bővült a `test_ready.py`, a `test_compose_static.py`, a `test_report.py` és a `fake_api.py` (a szerverhez hasonlóan elutasítja az idegen `draft_hash`-t és a más foglalkozást). Új: `loadtest/stack.py` (a `LLAMA_ARG_CACHE_RAM` az Ollama-konténerből, `docker inspect`), `compose.loadtest.yaml`, a `/ready` `stack` mezője (`StackView`). A `matrix.py`-ban `stack_problems` (a `setting_problems` helyett), `plan_fingerprint`, a befejezéskor töltődő ablak (`LOOKAHEAD = 2`), az `on_start` horog; a `cli.py` a stacket olvassa, a `run.json`-ba írja a stacket és az ujjlenyomatot, a folytatást mindkettővel ellenőrzi, a számokat argparse-típusok szűrik; a `report.py` a mappát a saját `matrix.run_id`-jével fogadja el, az összevetést a stackkel, a hardverprofillal és az ujjlenyomattal dönti el. Q147: a T-46 alatt egyszer látott bukás oka a Windows `time.monotonic` 15,6 ms-os lépcsője volt; a kliens és a motor órája `time.perf_counter`.
  - Mutáció (kézi, 32 mutáns a javításokon): 27 elkapva elsőre; 5 túlélő: kettő ekvivalens (a kapcsolók `float()`-tal kerekített összevetése a pontos határon: 10 mért értékből a különbség nem eshet a 15 fél ulp-jén belülre), háromra teszt készült (a mock sor sosem nézi a stacket; az ujjlenyomat látja a CV-ket és a jóváhagyást; a mátrixon kívüli futás sem folytatható más stacken), utána mind a három elkapva. A futtató a fájlokat CRLF-fel állította vissza, ezt LF-re javítottam.
  - Parancsok: `uv run pytest tests/loadtest tests/api/test_ready.py tests/docker/test_compose_static.py -q` -> háromszor egymás után `832 passed, 1 deselected` (a három új teszt előtt); `uv run ruff check . --no-cache` -> `All checks passed!`; `uv run mypy` -> `Success: no issues found in 351 source files`.
  - Leggyengébb pont: a `LLAMA_ARG_CACHE_RAM` olvasása a `com.docker.compose.service=ollama` címkén múlik; ha két compose-projekt fut egyszerre, a kliens nem dönt, hanem megáll (pontosan egy konténer kell). A valódi stacken még nem futott: az első éjszakai futás (T-47) előtt a `poe loadtest matrix` egy T3-részének indulása ezt is kipróbálja.
