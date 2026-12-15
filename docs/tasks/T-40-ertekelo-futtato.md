# T-40 – Értékelő futtató: kliens, orákulum, folytatható futás

| Mező | Érték |
|---|---|
| Fázis | F4 |
| Szelet | 3. szelet (mérés és dokumentáció) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-24, T-29, T-36, T-39 |
| Állapot | done |
| Ág | `feat/t-40-ertekelo-futtato` |
| Design-hivatkozás | `docs/DESIGN.md` § 15.1, 15.3 (1.–2.), 15.4, 11.3 (Ember nélküli kliensek); `eval-check` skill; STATUS Q42, Q81, Q89 |

## Cél

A 16 kérdés futtatható az API-n át, ember nélkül: a futtató a foglalkozás-visszakérdezésre a gold választással
folytat, a készségeket a gold alapján erősíti meg, és kérdésenként elmenti a nyers eredményt. Az orákulum-futás
bizonyítja, hogy a mérőkód és a gold összhangban van. A futás rövid, folytatható részekből áll.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/evaluation/runner.py`, `evaluation/client.py`, `evaluation/oracle.py`,
  `evaluation/records.py`, `evaluation/cli.py`
- `pyproject.toml`, `uv.lock` (poe feladat: `eval`), `CLAUDE.md` („Commands” tábla: `eval`)
- `eval/results/.gitkeep`
- `tests/evaluation/test_runner.py`, `tests/evaluation/test_oracle.py`, `tests/evaluation/test_resume.py`,
  `tests/evaluation/test_runner_real.py` (`llm` jelölő)

Nem része a kártyának:

- A mérőszámok és a jelentés (T-41). A LLM-mentes ablációk (T-42, T-43). A valódi futtatás (T-44).

## Elfogadási kritériumok

- **AC-1:** `EvalClient` az API-t hívja (`httpx`, tesztben ASGI-transzporttal, Docker nélkül): munkamenet, CV-feltöltés
  (a kérdés `cv_ids` szerint), üzenet, folytatás, megerősítések, `GET /v1/runs/{thread_id}`. A kliens
  ugyanazt az API-t használja, mint a felület (nincs közvetlen gráfhívás).
- **AC-2:** A visszakérdezésre a gold választással folytat, **ha az a felkínáltak között van** (STATUS Q42); ha nincs
  köztük, a kérdés „nem megoldható visszakérdezéssel” eredményt kap (a kimenetben rögzítve), és a futás
  a következő kérdéssel megy tovább.
- **AC-3:** A készségeket a gold alapján erősíti meg (11.3): minden függő sorra „igen”, ha a készség a gold
  halmazban van, különben „nem” (kötegben, `PUT confirmations`). A **megerősítés előtti** állapotot (a felkínált
  lista sorainak száma, melyik gold készség van benne) külön rögzíti.
- **AC-4:** A futás extrakciós gyorsítótár nélkül megy (`extraction_cache=off`, T-17), `temperature=0`, a seed és a
  modell digestje rögzítve; a futás indulás előtt kiírja a becsült időt a 15.4 táblázat alapján (A+B 6 perc, C 7,
  D 13, E 6, F 9; összesen 41 perc).
- **AC-5:** A kérdésenkénti nyers eredmény (`eval/results/<run_id>/<qid>.json`): kérdés-azonosító, a trace
  (route, `job_title`, RAG-ítéletek, felkínált opciók, választás), a jelöltek (`mentions`, `rows`, `gap`), a
  válasz és a státusz, az elvetett mondatok oka, az LLM-hívások promptjai (maszkolt) és tokenjei, a
  `queue_ms`, a hibák; a hardverprofil és a modell digestje a `run.json`-ban.
- **AC-6:** Folytatható és részekre bontható: `poe eval --run base-1 --categories A,B` csak azokat futtatja;
  `ResumableRun` (T-29) kihagyja a lezárt kérdéseket; a megszakított kérdés újrafut. A futás
  `RunLock` alatt megy valódi modellnél, és a `host_guard` leállítja memóriahiánynál (STATUS Q89).
- **AC-7 (negatív):** Ha a hardverprofil vagy a modell digestje változott a részek között, a folytatás megáll
  és megnevezi az eltérést (T-29 AC-8).
- **AC-8:** Az orákulum-háttér (`OracleClient`) ugyanazzal a nyers eredmény-sémával a gold alapján készít
  eredményt; egy külön egységteszt futtatja a T-41 mérőkódját rajta, és **minden mérőszám 100%** (a T-41
  tesztjével együtt; itt a futtató oldalról: az orákulum-eredmény sémavalid, és a rögzítés teljes).
- **AC-9 (negatív):** Orákulum + egy szándékosan elrontott gold-válasz: a futtató mégis rögzít, a mérő (T-41) hibát
  mutat; a futtató nem „javít” eredményt.
- **AC-10 (negatív):** A kliens a „felső korlát” jelzést is rögzíti (hibátlan átnézőt feltételez, 11.3): a
  `run.json`-ban `confirmation_policy: "gold_oracle_reviewer"`.
- **AC-11:** `--backend mock`: a teljes 16 kérdés lefut a mock háttérrel is (`DemoMockBackend`, T-25), hogy
  a csővezeték hibátlan legyen; a mock-futás eredménye „NEM mérés” jelöléssel kerül a `run.json`-ba, és a
  jelentés (T-41) nem ad belőle számot.
- **AC-12 (valódi modell, kézi):** Egy valódi-modelles rész (`--categories A,B`) lefut és elmenti az
  eredményeket. Kézi parancs: `uv run poe test-llm` az `llm` jelölésű teszttel, vagy `uv run poe eval --run
  smoke --categories A`. Egyszerre csak egy valódi-modelles futás.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/evaluation/test_runner.py` | ASGI-kliens a T-22–T-24 alkalmazáson, mock LLM | mock |
| AC-2 | `tests/evaluation/test_runner.py` | gold a felkínáltak közt / nem közt | mock |
| AC-3 | `tests/evaluation/test_runner.py` | gold-alapú megerősítés; megerősítés előtti állapot | mock |
| AC-4 | `tests/evaluation/test_runner.py` | gyorsítótár `off`; idő-kiírás | mock |
| AC-5 | `tests/evaluation/test_runner.py` | a rögzített mezők | mock |
| AC-6 | `tests/evaluation/test_resume.py` | részek; megszakítás; zár; memória-őr | mock |
| AC-7 | `tests/evaluation/test_resume.py` | digestváltozás | mock |
| AC-8 | `tests/evaluation/test_oracle.py` | séma; teljesség | mock |
| AC-9 | `tests/evaluation/test_oracle.py` | elrontott válasz rögzítve | mock |
| AC-10 | `tests/evaluation/test_runner.py` | `confirmation_policy` | mock |
| AC-11 | `tests/evaluation/test_runner.py` | mock-futás jelölése | mock |
| AC-12 | `tests/evaluation/test_runner_real.py` | A kategória, 1 kérdés | valódi (`llm`) |

## Megjegyzések az implementálónak

- A harness a kérdés `intent`-jét `intent_hint`-ként **nem** küldi: a router (`plan`) mérendő (15.2); csak a
  T-45 terheléses kliens használ `intent_hint`-et, ha a mix kéri.
- Pontosítás: a E kategória „a várt nap és időpont” a futás dátumától függ; az `EvalClient` a `GET /v1/runs`-ból
  olvassa a visszaigazolt napot, a mérőkód (T-41) számol dátumot a futás napjából.
- Az E kérdés jóváhagyási kapuját a kliens **nem** hagyja jóvá a mérés alatt (az outbox üres marad a
  jóváhagyásig); egy külön lépés hagyja jóvá és ellenőrzi az outboxot.
- Kiindulás: `spikes/reverse-matching/` (`method_a.py::run`, `m1_common.py` — a futtatás és az eredményrögzítés
  mintája), de a harness az API-t hívja.
- A modell digestjét az AC-7-hez minden rész előtt és után az Ollama `/api/tags` végpontjából olvasd, ne a beállításból: az API a digestet csak a bemelegítéskor ellenőrzi (T-07 napló).
- A T-23-ból: a `GET /v1/runs/{thread_id}` mezői: `thread_id`, `state` (`running`, `paused`, `finished`, `failed`), `status`, `plan`, `trace`, `rag_traces`, `errors`, `model`, `interrupt`. A válasz szövege csak a `final` eseményben van, a hívások promptja egyikben sem (az AC-hez a promptot a harnessnek kell előállítania vagy az elvárást pontosítani kell).

## Pontosítás a T-38-ból (STATUS Q135)

- Az E2 goldja „ezen a héten, csütörtök délután”: csak hétfőtől szerdáig futtatva értelmes. Csütörtöktől a futtató
  hagyja ki és jelölje (nem bukott, hanem nem mérhető), ne számolja bele a pontszámba.
- A `job_title` az A3, A4, B1 és B2 kérdésnél köznyelvi név („óvodai nevelő”, „könyvtári munkatárs”, „titkár”,
  „gyógyszertáros”), nem ESCO-címke: az összevetés kisbetűs, szóköz-normalizált, és a 15.2 mérőszám ezt mondja ki.
- A B kérdések eredménye kérdésenként is jelenjen meg, ne csak összesítve, amíg a B goldot második ember át nem nézte.

## Pontosítás a T-39-ből (STATUS Q137)

- A megerősítési lista visszahívása a `data/synthetic/eval/gold_skills.yaml` soraiból jön: `match: exact` sor a kód
  által megerősíthető, `needs_confirmation` sor csak emberi megerősítéssel számít.
- A D sorrend goldja holtverseny-csoportok listája (`[[a, b], [c]]`): egy csoporton belül bármely sorrend helyes.
- A C pontosságnál a goldon kívüli találat **nem** számít automatikusan hamis pozitívnak (a 15. csomag átnézése, STATUS
  Q138: a C1 CV-ben egy-két további sor más ESCO-készséget is kifejezhet, a gold alsó korlát). A jelentés két számot
  ad: a goldhoz mért pontosságot (szigorú) és a goldon kívüli találatok listáját kérdésenként, amelyet a második
  címkézés dönt el; a visszahívás csak a goldhoz mért.
- Egy üres vagy csonka kérdésfájl `QuestionSetError` (STATUS Q138): a futtató nem mérhet 0 kérdésen.

## Napló

- 2026-12-15, implementáló (solo), `implemented`:
  - **Mi készült.** `evaluation/records.py` (a nyers eredmény és a `run.json` sémája, `before_confirmation`, atomi írás), `oracle.py` (`gold_choice`, `confirmation_items`: a hibátlan átnéző két döntése a goldból; `OracleClient`), `client.py` (`EvalClient`: a felület `ApiClient`-je fölött munkamenet, feltöltés, üzenet `intent_hint` nélkül, visszakérdezés a goldal, egy köteg megerősítés, `GET runs`, maszkolt CV-k, outbox; kérdésenként új munkamenet, a végén törlés), `runner.py` (`run_eval`: kategória-szűrés, E2 kihagyása csütörtöktől, becsült idő a 15.4 szerint, `ResumableRun`, `RunLock`, `host_guard`, digest-ellenőrzés indulás előtt és a rész után), `cli.py` (`poe eval --run ID [--categories A,B] [--backend ollama|mock|oracle]`), `eval/results/.gitkeep`, a `pyproject.toml` és a `CLAUDE.md` egy-egy sora (a `warm-cache` után, Q139). Tesztek: `test_runner.py`, `test_oracle.py`, `test_resume.py`, `test_runner_real.py` (`llm`, nem futtattam), `eval_rig.py` (segéd: ASGI-híd a `TestClient` fölött, kitalált kérdések a mini katalógus szakácsán). 54 új teszt, a `tests/evaluation` 225 zöld.
  - **Döntések.** (1) A kliens a `ui.client.ApiClient`-et használja, nem újat ír: ugyanaz a kód, mint a felületé. (2) Egy API-hiba (a szerver eltűnt, elutasított kérés) nem a kérdés eredménye: továbbmegy, a kérdésnek nincs fájlja, a következő hívás újrafuttatja (1-es kilépési kód); amit az API válaszolt (`error` esemény is), rögzítve van. (3) A megerősítés csak D (`MatchGold`) kérdésre megy, és csak ha a visszakérdezés megoldható volt; a függő sorokra `has` a gold-készség sorszámával (`gold_skills.yaml`), különben `has_not`; a sor nélküli gold-készség `has_not` és a `gold_without_line` listában van. (4) E: a jóváhagyási kapunál az outbox mérete a kérdés előtt és a kapunál van rögzítve (`outbox_added_before_approval`), a jóváhagyás külön lépés a rögzítés után (`approval_step`). (5) A `cv_map` az API CV-azonosítóit a jegyzék azonosítóira fordítja (a `candidates`, a `comparison` az API azonosítóit hordozza). (6) A `--backend oracle` a szerver nélküli gold-futás; `mock` és `oracle` futás a `run.json`-ban `not_a_measurement: true`, `marking: "NEM mérés"`. (7) Valódi modellnél a futás nem indul, ha az Ollama `/api/tags` digestje nem olvasható vagy nem a rögzített; a rész után újraolvassa és eltérésnél megáll (`model.digest`).
  - **Eltérések a kártyától.** (1) **Promptok nincsenek rögzítve**, és a `mentions` sem: az API egyiket sem adja ki (a T-23 megjegyzése szerint). Helyette: a maszkolt CV (`masked_cvs`, amit a modell kap), a hívások számai (`llm_calls`: token, `queue_ms`, `cache_hit`, kimenet) és a nyomkövetés. Az F2 „nincs maszkolatlan adat a promptban” ellenőrzését a T-41-nek a `masked_cvs`-en kell végeznie, vagy új kártya kell egy mérési-módú prompt-végpontra. (2) A **gyorsítótár kikapcsolását** a kliens nem tudja ellenőrizni (a szerver beállítása): a CLI az `EXTRACTION_CACHE=off`-ot a saját beállításába írja és a `run.json`-ban rögzíti, a kérdésenként új munkamenet miatt a munkamenet-gyorsítótár úgysem keresztezi a futásokat; a stack indításakor az `EXTRACTION_CACHE=off`-ot a futtatónak kell megadnia. (3) **Az orákulum E és F1/F2 mezői hiányosak**: az E nap/idő a futás napjától függ, az F1/F2 sor-láthatóság a rendszer kimenetén múlik; az orákulum itt a kaput és a terv-útvonalat rögzíti. A T-41-nek vagy ki kell bővítenie, vagy ezekre a mérőszámokra nem várhat 100%-ot az orákulumon. Az „összes mérőszám 100%” a T-41 mérőkódjával még nem futtatható (nincs): a futtató oldalán a séma, a teljesség és a gold-egyezés van tesztelve (AC-8, AC-9). (4) `tests/evaluation/eval_rig.py` segédmodul (nincs a kártya fájllistáján). (5) A D `comparison.coverage` az orákulumnál `null` (a gold nem ismeri a kötelező készségek számát).
  - **Mutációk:** 27 mutáció a pontozó, az orákulum és a folytatás kódján (E2-szabály, digest-ellenőrzések, memóriaőr, becslés, `gold_choice`, a függő sor szűrése, `has`/`has_not`, sor nélküli gold, rang és holtverseny, a felső szintű hívások számolása, megoldhatatlan visszakérdezés, megerősítés csak befejezett futásra, a „kötelező függő” számláló, a `suggested`/`absent` állapot, az üres készlet, a jegyzék-jelölés). Az első körben 7 túlélő volt (az üres készlet üzenete, sor nélküli gold-készség, rang és `tied`, megerősítés megoldhatatlan visszakérdezés után, kötelező függő számláló, `absent` állapot); mindegyikhez teszt készült, a második körben mind elhalt. Minden fájl visszaállítva (`git status` tiszta a vártakon kívül).
  - **Nincs lefuttatva:** valódi modell, Ollama, Docker, hálózat; a `test_runner_real.py`; a teljes `poe check` (a vezénylő futtatja); az `--backend mock` a valódi `data/index`-en (itt nincs index; a csővezeték a mini világon fut le a tesztekben).
  - **Leggyengébb pont:** az eredményfájl csak annyit rögzít, amennyit az API kiad; a promptok és a `mentions` hiánya miatt a T-41 az F2 és a kinyerés-elemzés egy részét nem tudja a nyers adatból újraszámolni. Javítás: egy `APP_MODE=test`/mérési módú, csak a kérdés `thread_id`-jához kötött végpont, amely a maszkolt promptokat és a `mentions`-t adja (külön kártya a T-41 előtt).
- 2026-12-15, vezénylő, átnézés: az eltéréseket elfogadtam (Q140). A promptokat kiadó végpont nem készül; a T-41 a maszkolt CV-ken ellenőriz (pontosítás a T-41-ben); az `EXTRACTION_CACHE=off` a T-44 pontosítása. Nyitott a csomag-átnézésre: a mock- és orákulum-futások ne kerülhessenek véletlenül commitba (az `eval/results/` a T-44 valódi eredményeit tárolja, ezért nem hagyható ki egészében).
- 2026-12-15, vezénylő, a csomag-átnézés javításai (Q166), teszttel előbb (`tests/evaluation/test_review16.py`):
  - **F1:** egy kérdés, amelyet egy későbbi rész kihagyna (az E2 csütörtöktől), de egy korábbi rész már mért, megtartja a mért eredményét; a kihagyottak listájából kikerül, ami mérve van.
  - **F2:** valódi futás csak kikapcsolt kinyerési gyorsítótárral indul: a futtató a `/ready` `stack.extraction_cache` mezőjét olvassa (nem a saját beállítását), és a `run.json` az olvasott értéket rögzíti (`nem olvasható`, orákulumnál `nincs szerver (orákulum)`). Egy `cache_hit: true` hívás a futást szennyezettnek jelöli (`taints`), a jelentés és az összevetés elutasítja.
  - **F3:** a rész alatt megváltozott digest a futást szennyezettnek jelöli, és a futás megáll.
  - **F6:** egy futás nem keverhet hátteret (egy `mock` résszel kezdett futás nem folytatható `ollama`-val, és fordítva).
  - **F7:** minden eredmény a kérdése ujjlenyomatát hordozza (`question_sha256`: a kérdés a goldjával, a megjegyzés nélkül, a CV-k szövege és a CV-k gold-készségei); a mérő elutasítja az ismeretlen kérdést, a hiányzó és az eltérő ujjlenyomatot (újra kell futtatni, nem újrapontozni: Q165).
  - **F10:** a visszakérdezés minden körének ajánlatai a `Clarification.offered`-ben vannak, az első felkínálás sorrendjében.
  - **Q158:** minden futás, a mock is, saját mappazárat kap (`<futás>/run.lock`): ugyanazon a futáson egyszerre egy folyamat dolgozik. A `.gitignore` kihagyja az `eval/results/oracle*/`, `eval/results/mock*/` mappákat és a zárfájlokat.
