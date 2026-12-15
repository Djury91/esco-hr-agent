# T-46 – Terheléses mátrix, kalibrációs becslés, jelentés és a két kapcsoló szabálya

| Mező | Érték |
|---|---|
| Fázis | F4 |
| Szelet | 3. szelet (mérés és dokumentáció) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-37, T-45 |
| Állapot | new |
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

- (üres)
