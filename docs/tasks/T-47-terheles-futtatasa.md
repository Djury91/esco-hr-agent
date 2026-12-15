# T-47 – A terheléses teszt lefuttatása és a jelentés

| Mező | Érték |
|---|---|
| Fázis | F4 |
| Szelet | 3. szelet (mérés és dokumentáció) |
| Méret | S |
| Típus | solo |
| Függ ettől | T-44, T-46 |
| Állapot | new |
| Ág | `feat/t-47-terheles-futtatasa` |
| Design-hivatkozás | `docs/DESIGN.md` § 16.1–16.4, 12.2, 20.1; ADR-012; STATUS Q9, Q73, Q76, Q88, Q89; `load-testing` skill |

## Cél

A T1 és a T3–T7 futások lefutnak a referenciagépen, a jelentés a bizonyítékkal megnevezi a szűk keresztmetszetet, és a
két kapcsoló az előre rögzített szabály szerint dől el. A **kód** a T-45 és T-46; ez a kártya a **futás**, rövid,
folytatható részekben, két éjszakára osztva, az értékelés (T-44) **után** (egyszerre egy valódi-modelles futás).

## Pontosítás: a T-44 előtt fut (STATUS Q148)

- A felhasználó döntése: a T-47 a T-44 **előtt** fut, 2026-12-15 éjjel, üres gépen. A „Függ ettől: T-44” csak a
  sorrendet jelentette (egyszerre egy valódi-modelles futás), adatfüggés nincs: a T-44 qwen3-futása abláció, a
  termék modellje a gemma3 marad (ADR-007). Az előrehozás előnye: a qwen3-abláció modellcseréje után nem kell a
  gemma3-at visszaállítani a mérés előtt.
- A mátrix egy éjszakába fér (kb. 4 óra 25 perc), a „két éjszaka” tartalék marad.

## Hatókör

Módosítható fájlok:

- `docs/measurements/loadtest.md` (a futás eredménye és értelmezése), `docs/measurements/calibration.md`
  (frissítés, ha a T-37 óta változott)
- `eval/results/loadtest/` (kis méretű összesítők; nyers JSONL csak ha 5 MB alatt marad)
- `tests/loadtest/test_loadtest_report_present.py`

Nem része a kártyának:

- Új mérőkód. A kapcsolók **átállítása** (külön kártya/ADR-módosítás a vezénylő jóváhagyásával).
- A T2 futás (DESIGN 19.2).

## Elfogadási kritériumok

- **AC-1:** A `docs/measurements/loadtest.md` létezik, magyarul, és tartalmazza a T-46 AC-5 szakaszait (útvonalankénti
  p50/p95/p99, átvitel, hibaarány, 5xx és újrapróbálás, első hasznos tartalom, csomópontonkénti időarány, prefill/decode
  arány, `queue_ms`, memória és commit, a szűk keresztmetszet bizonyítékkal, O1 és O2 várt és mért hatása, O5
  „mérve, elvetve”). A statikus teszt a szakaszcímeket és a hardverprofil meglétét ellenőrzi.
- **AC-2:** Minden futás (T1 négy párhuzamossággal, T3, T4, T5 két párhuzamossággal, T6, T7) lefutott, a
  jelentésben szerepel: kérésszám, párhuzamosság, háttér, kinyerési gyorsítótár állapota, `LLAMA_ARG_CACHE_RAM`,
  `use_mmap`, a futás ideje (a becsülttel együtt).
- **AC-3 (negatív):** A jelentésben nincs olyan szám, amely mellett hiányzik a hardverprofil és a modell digestje;
  a statikus teszt minden táblázatsor mellett keresi ezeket (vagy a szakasz fejlécében közös jelölést).
- **AC-4:** A T3/T4 az O1-et méri: a keverék átlagos ideje gyorsítótár nélkül és vele, a képlet várt értékével
  (179 s → 38 s) összevetve.
- **AC-5:** A T6 és T7 a T3 **ugyanazon 10 kérésén** mér; a jelentés a T-46 `decide_cache_switch` és
  `decide_mmap_switch` kimenetét idézi az indoklással (a mért számokkal), és kimondja: a váltás **javaslat**,
  a döntés a vezénylőé.
- **AC-6:** A becslés és a mérés egymás mellett áll útvonalanként (T-46 `estimate_request_time`), a különbséggel.
- **AC-7:** A jelentés megnevezi a mérés korlátait: egy gép, szintetikus keverék, az ember ideje kimarad, a
  párhuzamosság nem ad átvitelt (O5), és hogy a számok a referenciagépre igazak.
- **AC-8:** A 6 GB-os VM memóriája a terhelés alatt (T-46 AC-12) szerepel; ha nem „elfér”, a 12.2 tartaléklépés
  megnevezve és kártyába/ADR-be vezetve.
- **AC-9 (kézi):** A parancsok: `docker compose -f compose.mock.yaml up` majd `uv run poe loadtest run --suite
  T1`; valódi modellnél `uv run poe loadtest matrix --suite T3` stb., részenként; egyszerre csak egy valódi-modelles
  futás; a futások a becsült idővel indulnak és folytathatók (STATUS Q89).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/loadtest/test_loadtest_report_present.py` | szakaszcímek; profil | mock (dokumentum-teszt) |
| AC-2 | `tests/loadtest/test_loadtest_report_present.py` | hét futás szerepel | mock |
| AC-3 | `tests/loadtest/test_loadtest_report_present.py` | profil és digest a számok mellett | mock |
| AC-4 | `tests/loadtest/test_loadtest_report_present.py` | O1 sor | mock |
| AC-5 | `tests/loadtest/test_loadtest_report_present.py` | a kapcsoló-döntések indoklása | mock |
| AC-6 | `tests/loadtest/test_loadtest_report_present.py` | becslés és mérés | mock |
| AC-7 | `tests/loadtest/test_loadtest_report_present.py` | korlátok szakasz | mock |
| AC-8 | `tests/loadtest/test_loadtest_report_present.py` | memória-szakasz | mock |
| AC-9 | – | a futások | valódi modell, kézi |

## Megjegyzések az implementálónak

- A statikus teszt csak a jelentés szerkezetét őrzi; a számok helyességét a futás és a T-46 kódja adja.
- Futás közben más nehéz program ne fusson (ADR-012); a `host_guard` (T-29) leállítja a futást, ha a Windows
  szabad memóriája 1,5 GB alá megy vagy a commit 90% fölé.
- A `docs/measurements/loadtest.md` a README teljesítményfejezetének forrása (T-48).

## Pontosítás a T-45-ből (STATUS Q141)

- Az első mock-futáson ellenőrizni kell, hogy az első tartalom ideje (`first_content_ms`) kisebb a teljes időnél:
  a T-45 tesztjei ASGI-átvitellel futnak, amely nem streamel.
- A valódi futás világában legyen függő megerősítési sor, hogy a `cv_match` megerősítési lépése is lefusson.

## Pontosítás a T-46-ból (STATUS Q144)

- Egy sor futtatása: `uv run poe loadtest-matrix <sor> --base-url http://127.0.0.1:8000 --seed 1`, ugyanazzal a
  `--seed`-del minden sorra, ismételve, amíg a kilépési kód 0 (a 3 azt jelenti: a rész véget ért, futtasd újra).
- Előbb `uv run poe calibrate`, aztán a T1 mock-sor (legalább a `T1-c1`, a `compose.mock.yaml`-lal), csak utána a
  jelentés (`poe loadtest-report`) és a javaslat (`poe loadtest-switches`). A kapcsolót csak külön kártya vagy az
  ADR-012 módosítása állítja át, jóváhagyás után.
- A memóriapillanatképekhez a Docker legyen elérhető, különben a gyorsítótár-kapcsoló adathiány miatt „marad”. Az első
  valódi T4-pillanatképet szemmel is ellenőrizni kell (a naplóba).
- A T4 és a T5 hideg gyorsítótárral indul, ha a T3-é nem közös: a gyorsítótár állapotát a T4 előtt el kell dönteni és
  a naplóba írni.

## Pontosítás a 17. csomag átnézéséből (STATUS Q146)

- Egy valódi sor stackje a `compose.loadtest.yaml`-lal indul, a sor három beállításával (mindhárom kötelező), például
  a T6-hoz: `EXTRACTION_CACHE=off USE_MMAP=false LLAMA_ARG_CACHE_RAM=1024 docker compose -f compose.yaml -f
  compose.dev.yaml -f compose.loadtest.yaml up -d --force-recreate ollama api`. A kliens a `/ready`-ből és az
  Ollama-konténerből olvassa vissza őket, és más beállítással a sor nem indul.
- A T3, a T6 és a T7 előtt az Ollama-konténer újraindul (`--force-recreate`), hogy mindhárom hidegen induljon: az első
  kérésük a modell betöltését is fizeti, így a 10 kérés azonos feltételű.

## Napló

- (üres)
