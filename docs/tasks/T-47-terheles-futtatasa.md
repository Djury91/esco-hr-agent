# T-47 – A terheléses teszt lefuttatása és a jelentés

| Mező | Érték |
|---|---|
| Fázis | F4 |
| Szelet | 3. szelet (mérés és dokumentáció) |
| Méret | S |
| Típus | solo |
| Függ ettől | T-44, T-46 |
| Állapot | done |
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

### 2026-12-15 éjjel – a mátrix lefuttatva (evaluator ágens)

**Mi futott.** Referenciagép: i7-1165G7, 4 mag, 16 GB RAM, a Docker VM 6 GB; kód `2ba2a49`; modell `gemma3:4b-it-q4_K_M`, digest `68ceab7e...38df7`; Ollama 0.40.21. Egyszerre egy valódi-modelles futás, üres gép, a sorok `--seed 1`-gyel, `--part-seconds 400`-zal (a kontrollok kivételével, lásd lent).

| Futás | Kilépési kód(ok) | Idő (helyi) |
|---|---|---|
| T1 (mock, `compose.mock.yaml`) | 0 | 18:41–18:56 (a c8 újrafutott) |
| T3 | 3 x 11, majd 0 | 18:57–20:11 |
| T4 | 3 x 13, majd 0 | 20:12–21:36 |
| T5 (c2, c4) | 3 x 9, majd 0 | 21:36–22:29 |
| T3-kontroll-a | 3, 3 (14 kérés kész) | 22:30–22:48 |
| T6 | 3, majd 0 | 22:49–22:58 |
| T7 | 3, majd 0 | 22:58–23:08 |
| T3-kontroll-b | 3, 3 (13 kérés kész) | 23:09–23:27 |

Minden valódi sor előtt a stack `up -d --wait --force-recreate ollama api`-val a sor három beállításával indult, a `/ready` `stack` mezőjét ellenőriztem (T3: off/false, T4 és T5: on/false, T6: off/false + cache RAM 1024, T7: off/true). A T4 és T5 közt a stack nem változott, nem indítottam újra. A parancsok a `poe loadtest-matrix <sor> --base-url http://127.0.0.1:8000 --seed 1 --part-seconds 400` ismételve.

**Döntés a T4 előtt (Q144, Q152).** A kinyerési gyorsítótár hidegen indult: a `warm-cache` nem futott. Következmény: a T4 és a T5 nulla találatot mért (lásd a jelentés O1 szakaszát).

**T-28 AC-13 bizonyíték (mock stack).** `curl .../ready` -> 200, `curl http://127.0.0.1:8501` -> 200 (UI), a `/ready` `{"ready":true,"mock":true,...,"stack":{"extraction_cache":"on","use_mmap":null}}`; a T1 négy futásán a `job_profile` kérések mind sikeresek (80 / futás), hibaarány 0,0%. Az első tartalom ideje a teljes időnél kisebb (Q141): `T1-c1` `cv_match/run` 99 ms a 1490 ms ellen, mind a 165 tartalmat adó kérésnél mind a négy futáson.

**Eltérések és zavarok.**
1. A T1 első indításakor a harness a 180 s-nál hosszabb parancsot a háttérbe tette, én a folytató parancsot újraindítottam, így két kliens írta a `T1-c8` mappát (201 ismétlődő rekord). A mappa `T1-c8.invalid-1855` néven félre van téve (nem törölve), a sor újrafutott (200 kérés, 0 hiba, 177,7 s). Tanulság: a harness minden 180 s feletti parancsot a háttérbe tesz, a "nem háttérben" szabály ezzel nem tartható; a futtatást ezután egy scriptben (kimenet fájlba, `EXIT` sor) indítottam, és soha nem futott két példány.
2. A vezénylő üzenete (Q159, Q160) szerint a T6 és a T7 két kontrollfutással lett keretezve (a T3 stackjén, a T3 terve: `plan.sha256` egyezik, `86c677c8...0017a0`). A sima `poe loadtest` parancsnak nincs `--part-seconds` kapcsolója (csak a mátrixnak), ezért a kontrollok az alapértelmezett 540 s-os részekkel futottak; egy rész kb. 8,5 perc. A kontrollok mappái (`T3-kontroll-a`, `-b`) nem mátrix-futások, a generált jelentés nem szerepelteti őket; a jelentés kézi része igen.
3. A generált `loadtest-switches` a T3-hoz mér, és a gép sebességének változása miatt nem érvényes (a T3 első 10 kérése 29%-kal lassabb, mint a két kontroll átlaga). A sodródás-korrigált összevetés a jelentésben.
4. A `poe loadtest-matrix` terve a T3-ra 2 ó 29 percet becsült, a mért 71 perc (a kalibráció lassabb sebességgel számol).

**`poe loadtest-switches` kimenete (a generált, T3-hoz mért, nem érvényes javaslat):**

```text
- O2 prompt-gyorsítótár: LLAMA_ARG_CACHE_RAM=1024: átáll; teljesült: a kérések átlagos ideje legalább 15%-kal csökken (72,1 s -> 51,8 s, csökkenés 28,2%); teljesült: a Windows szabad memóriája 1,5 GB felett marad (3,90 GB); teljesült: a commit 90% alatt marad (66,8%)
- use_mmap: use_mmap: true: marad; teljesült: a decode legfeljebb 5%-kal lassul (8,7 -> 10,4 token/s, lassulás -20,6%); nem teljesült: a konténer memóriája legalább 1 GB-tal kisebb (3,59 -> 3,24 GB, különbség 0,35 GB)
Ez javaslat: a kód a konfigurációt nem módosítja. A váltást a vezénylő hagyja jóvá, és külön kártya vagy ADR-módosítás végzi.
```

Sodródás-korrigált (a két kontroll átlaga, 55,8 s): T6 51,7 s (-7,3%, a küszöb 15%: nem teljesül, **marad**); T7 decode -0,4% (teljesül), konténer-memória 0,37 GiB kevesebb (a küszöb 1 GiB: nem teljesül, **marad**). A T6 VM-cserehelye 1,53 GiB (medián) a kontrollok 0,55–0,69-éhez képest; a T7 VM használt memóriája -0,9 GiB.

**Nulla gyorsítótár-találat (Q160).** A T4 és T5 minden nyomában `cache_hits` = 0; a T3 és a T4 azonos munkát végzett (124 hívás, 83 363 prompt-, 23 715 kimeneti token). Ok: a kliens kérésenként új munkamenetet nyit, a munkamenet-hatókörű bejegyzések csak a memóriában élnek és a munkamenettel megszűnnek (`extraction/cache.py`); a kérések között csak a `demo` hatókörű (SQLite) bejegyzés találhat, azt csak a `warm-cache` írja (`extraction/warm.py`), az pedig nem futott. A CV-k ismétlődnek (a `cv_match` mindig `cv-01..03`). Nem terméshiba, a T4 sor tervezési hiánya; a T4/T5 újrafuttatandó a `warm-cache` után.

**AC -> bizonyíték.** AC-1: `docs/measurements/loadtest.md` (generált rész + kézi rész), `tests/loadtest/test_loadtest_report_present.py` (8 teszt zöld). AC-2: a "Futások ideje és beállításai" tábla. AC-3: a közös jelölés és a futásonkénti szakaszok profil-hashe és digestje. AC-4: az O1 szakasz (mérve, de **nincs hatás**: 0 találat). AC-5: "A két kapcsoló" és "Kontrollfutások" (a javaslat, nem döntés). AC-6: futásonkénti becslés/mérés táblák. AC-7: "A mérés korlátai". AC-8: "A 6 GB-os VM cserehelye soronként" – "Nem fér el", a 12.2 első lépése `use_mmap: true` megnevezve; a kártyába/ADR-be vezetés a vezénylő dolga. AC-9: a parancsok fent.

**Ellenőrzés.** `uv run pytest tests/loadtest/test_loadtest_report_present.py -q` -> `8 passed in 0.09s`; `ruff check . --no-cache` -> `All checks passed!`; `ruff format --check .` -> `556 files already formatted`; `mypy` -> `Success: no issues found in 352 source files`. A teljes `poe check`-et a vezénylő futtatja.

**Leggyengébb pont és javítása.** Egyetlen mérés soronként, és a gép sebessége futások közt 40–60 token/s között ingadozott: a T3 mint alap ezért használhatatlan volt, csak a kontrollok mentették meg a T6/T7 összevetést. Javítás: a mátrixba kontroll-sorok kellenek (a kapcsolódöntés alapja a közvetlenül előtte és utána futott, kapcsolatlan kontroll), és a `warm-cache` utáni T4-újrafutás. A statikus teszt csak a szerkezetet őrzi (az AC-3 ellenőrzése a közös jelölésre épül).
- 2026-12-16, vezénylő, átvétel: az eredményt elfogadtam (Q168). A kapcsolók a két kontrollhoz mérve maradnak
  kikapcsolva; a generált javaslat a T3-hoz mért, ezért érvénytelen, a kód már a kontrollokhoz mér (Q159, a
  mátrix K1 és K2 sora). A 12.2 első tartaléklépése (`use_mmap: true`) a felhasználó döntése (Q167). A T4 és a
  T5 a `warm-cache` (T-37 AC-10) után újrafut, addig az O1 „nincs mérve”. A T1-c8 kettős írását a futásonkénti
  mappazár zárja ki (Q158). A hosszú parancsot a harness a háttérbe teszi: az ágens ezért a részeket egyenként, szkriptből
  indította, egyszerre egy példányban.
