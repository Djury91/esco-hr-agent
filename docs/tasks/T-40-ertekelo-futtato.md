# T-40 – Értékelő futtató: kliens, orákulum, folytatható futás

| Mező | Érték |
|---|---|
| Fázis | F4 |
| Szelet | 3. szelet (mérés és dokumentáció) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-24, T-29, T-36, T-39 |
| Állapot | new |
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

- (üres)
