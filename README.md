# HR-munkatárs: ágens-alapú RAG chatbot ESCO-adatokon

Prototípus kis cégeknek, ahol nincs HR-szakember. A chatbot egy szabad szöveges munkaköri leírásból
**ESCO-foglalkozást és -készségeket** keres, egy (szintetikus) **önéletrajzot** összevet vele, és
**interjút készít elő**. Helyben futó, nyílt súlyú LLM-et használ (Ollama, csak CPU). Fizetős API-t
nem használ.

> **Állapot:** a rendszer kész és mérve. Az értékelés eredménye a
> [Funkcionális eredmények](#funkcionális-eredmények), a terheléses tesztté a [Teljesítmény](#teljesítmény)
> szakaszban áll.

A rendszer **döntéstámogató**. Jelöltet nem utasít el, a döntést mindig ember hozza meg. A bemutató
**nem valódi jelöltekre** készült: minden önéletrajz szintetikus.

- Négy használati eset: munkakör-profil, CV-készségek, illesztés, interjú-előkészítés.
- Minden állítás mellett ott a forrása: ESCO-hivatkozás vagy a CV sora.
- A pontszámot, a lefedettséget és a jóváhagyást kód számolja, nem a modell.
- A küldéshez emberi jóváhagyás kell.

## Telepítés és indítás

### Előfeltételek

- Docker Desktop (WSL2), Docker Compose.
- A referenciagép: 4 mag, 16 GB RAM, GPU nélkül. A WSL-beállítás (`%UserProfile%\.wslconfig`, utána
  `wsl --shutdown`):

  ```ini
  [wsl2]
  memory=7GB

  [experimental]
  autoMemoryReclaim=dropCache
  ```

- A 7 GB a friss memóriamérés után a javasolt keret (STATUS Q193). A terheléses teszt és az értékelés még
  6 GB-os VM-mel készült.
- Legalább 8 GB-os Windows-lapozófájl. Futás közben ne legyen más nehéz program (ADR-012, DESIGN 12.2).
- Fejlesztéshez: Python 3.12 és [`uv`](https://docs.astral.sh/uv/).

### A teljes termék a valódi modellel

```bash
docker compose run --build --rm ingest      # egyszer: letölti a beágyazót, megépíti az indexeket
docker compose run --build --rm warm-cache  # nem kötelező: a bemutató CV-k készségeit előre kinyeri
docker compose up --build
```

A felület: <http://127.0.0.1:8501>. Az API: `127.0.0.1:8000`. A portok csak a saját gépen érhetők el.
Az `ollama-init` letölti a rögzített modellt (`gemma3:4b-it-q4_K_M`), és ellenőrzi a digestjét.

**Első indítás.** A letöltések a hálózattól függnek (Ollama-kép 5,1 GB, modell 3,35 GB, beágyazó
0,49 GB; DESIGN 12.1). Az indexépítés a mérés szerint 9,1 perc (`docs/measurements/ingest.md`). A
`warm-cache` CV-nként kb. 2 perc; kihagyható, de nélküle az első CV lassabb.

**Kipróbálás.** Lépésről lépésre leírt forgatókönyvek a négy használati esetre, a védelmekre és az ismert
korlátokra: [`docs/kiprobalas.md`](docs/kiprobalas.md).

### Mock mód: modell nélkül

Modell nélküli gépen (és a 8 GB-os `low` profilon) a rendszer **mock módban** indul. A válaszokat ilyenkor
előre megírt szabályok adják, a keresés viszont valódi. A felület jól látható jelzést mutat.

```bash
docker compose -f compose.mock.yaml run --build --rm ingest
docker compose -f compose.mock.yaml up --build
```

Ne kombináld a `compose.dev.yaml`-lal. A mock módnak nincs Ollamája.

### Hardverprofilok (`HW_PROFILE`)

| Profil | Modell | Állapot |
|---|---|---|
| `default` | `gemma3:4b-it-q4_K_M`, `num_ctx` 4096, 4 szál | a referenciagépen mért |
| `low` (8 GB RAM) | nincs ajánlott modell: csak `LLM_BACKEND=mock` | a konfiguráció másra hibát ad |
| `high` | nem támogatott | indítási hibát ad, amíg nincs mögötte mérés |

A profil csak alapértékeket ad. Minden érték környezeti változóval felülírható (DESIGN 12.3).

### Fejlesztői parancsok

| Parancs | Mit csinál |
|---|---|
| `uv run poe check` | lint, formátum, `mypy` (strict), tesztek: ez a „kész” |
| `uv run poe test` | tesztek mock LLM-mel, modell nélkül |
| `uv run poe test-llm` | tesztek a valódi modellel (lassú, egyszerre egy) |
| `uv run poe ingest` | indexek építése a snapshotból (`fetch`, `check`, `snapshot` az ESCO-adathoz) |
| `uv run poe warm-cache` | a bemutató CV-k kinyerésének előmelegítése |
| `uv run poe eval` | a 16 kérdéses értékelés futtatása; `uv run poe eval-retrieval` a keresést méri modell nélkül |
| `uv run poe calibrate` | a gép prefill- és decode-sebességét méri |
| `uv run poe loadtest` | a terheléses kliens; `loadtest-matrix`, `loadtest-report`, `loadtest-switches` a mátrixhoz |

A fejlesztői parancsokhoz a `compose.dev.yaml` nyitja meg az Ollamát és a Qdrantot a gazdagépnek:
`docker compose -f compose.yaml -f compose.dev.yaml up -d ollama qdrant`.

Három dolog a mérésekről:

- A `calibrate` után az API-t **újra kell indítani**: a modell-háttér a `calibration.json` fájlt
  egyszer, induláskor olvassa.
- A memória-őr Windows-memóriaszámokat vár, ezért Linuxon a `calibrate` és a `measure-memory` mindig megáll.
- A `calibration.json` gépenként készül. Másik gépre nem másolható: a fájl csak a modell digestjét és
  a sebességek tartományát ellenőrzi, a hardverprofilt nem.

## A probléma és a relevancia

Egy 10–50 fős magyar kisvállalkozásnál (étterem, szerviz, kis gyártó, iroda) nincs HR-szakember. A
toborzást a tulajdonos vagy egy irodavezető végzi a napi munkája mellett. Nehezen fogalmazza meg, milyen
készségeket keres. Az önéletrajzokat ösztönösen hasonlítja össze. Az interjún nem arra kérdez rá, ami a
CV-ből nem derül ki. A rossz felvétel egy kis cégnél aránytalanul drága, a strukturálatlan döntés pedig
méltánytalan is lehet a jelöltekkel szemben (DESIGN 1).

**Miért releváns?** Az Európai Unió nyilvános osztályozása, az **ESCO** pontosan ezt a tudást tartalmazza:
3 039 foglalkozást és 13 939 készséget, köztük „kötelező” és „opcionális” kapcsolatokkal, magyarul is
(v1.2.1; DESIGN 1, S1 mérés). Egy kisvállalkozás ezt ma nem használja. Nem ismeri, és a szabad szöveges
igényből nehéz eljutni a megfelelő ESCO-fogalomig.

**Miben más, mint egy ATS?** Az ATS (jelentkezéskezelő rendszer) a jelentkezések folyamatát kezeli. Ez a
projekt **nem ATS, és nem akarja leváltani**. Kiegészítő modul egyetlen kérdésre: *mit keressek, és mi
látszik ebből a CV-kben?* Nem hirdet, nem vezeti végig a jelentkezőket, nem kapcsolódik e-mailhez vagy
naptárhoz, és egyszerre legfeljebb 5 CV-t kezel (DESIGN 2.1).

## A felhasználói igény

A felhasználó a kisvállalkozás tulajdonosa vagy irodavezetője. Magyarul leírja, kit keres, és feltölt
néhány önéletrajzot. Négy használati esetet fed le a rendszer (DESIGN 2):

| # | Használati eset | Kimenet |
|---|---|---|
| UC1 | Munkaköri leírásból ESCO-profil | foglalkozás (URI, ISCO-kód), kötelező és opcionális készségek; a foglalkozást a felhasználó erősíti meg 5 jelöltből |
| UC2 | Önéletrajz készségei | kinyert készségek a bizonyító CV-sorral és a javasolt ESCO-készséggel |
| UC3 | Illesztés | jelöltenként háromállapotú készséglista: megvan / megerősítésre vár / „nem találtam rá bizonyítékot a CV-ben”; megerősítés után lefedettség és összehasonlítás |
| UC4 | Interjú-előkészítés | kérdés minden készségre, amelyre nincs bizonyíték; legfeljebb 3 időpont; meghívó-piszkozat, amely jóváhagyás után „megy ki” |

Más kérésre a rendszer udvariasan elutasít (`out_of_scope`). Egy kérés egy munkakörről szól.

A „hiányzik” szót kerüljük: a jelölt tudhatja, csak nem írta le. Ezért mondjuk: „nem találtam rá
bizonyítékot a CV-ben”. Minden ilyen készség interjúkérdést kap.

## Miért ágens-alapú RAG

A feladat nem egy kérdés–válasz pár. A kérés fajtájától más lépéssor kell. A lépések között döntési
pontok vannak: egyértelmű-e a találat, van-e CV, van-e közös időpont. Több jelölt egymástól függetlenül
értékelhető. Egyes lépések számítások (lefedettség, időpontkeresés), mások mellékhatással járnak
(meghívó küldése). Egy egyszerű RAG-lánc ezt nem fejezi ki.

Amit az ágens tud egy sima RAG-hoz képest:

- **Terv.** Egy LLM-hívás osztályozza a kérést és kinyeri a paramétereit. A kód ellenőrzi, és
  végrehajtható tervvé fordítja (`plan`).
- **Feltételes útvonalak.** Determinisztikus routerek döntik el, merre megy a kérés.
- **Párhuzamos jelöltek.** A `Send` jelöltenként külön ágat indít, a reducer összefésüli az
  eredményeket.
- **Két emberi pont.** Egy `interrupt` a foglalkozás kiválasztásánál, egy a meghívó jóváhagyásánál.
- **Eszközök.** Típusos függvények: kereső, katalógus, számítások, PDF-olvasó, sablon, küldő. A
  csomópontok hívják őket, nem a modell (ADR-002).
- **Javító keresés.** A RAG külön algráf: keresés, minősítés, szükség esetén újrafogalmazás.

A tervet [ADR-001](docs/adr/001-graf-szerkezet-terv-es-vegrehajtas.md) indokolja: egy szabadon
eszközt választó ReAct-ágens egy 4 milliárd paraméteres, CPU-n futó modellel lassú és megbízhatatlan
volna. Az eszközöket a kód hívja, a modell strukturált JSON-t ad
([ADR-002](docs/adr/002-strukturalt-kimenet-nativ-tool-calling-helyett.md)).

### Kihagyott elemek

Amit tudatosan **nem** csinál (DESIGN 19.1):

- szabad eszközválasztású ReAct-ágens és natív tool calling;
- automatikus elutasítás vagy automatikus elfogadás pontszám alapján; automatikus csak a pontos
  címkeegyezés;
- reranker (ADR-009), finomhangolás, LLM-bíró a fő mérőszámokhoz;
- OCR (kép alapú PDF), 6 000 karakternél hosszabb CV, több munkakör egy kérésben;
- valódi e-mail és naptár (mock outbox és szintetikus naptár), hitelesítés, több bérlő.

## Az architektúra és indoklása

Az `ui` konténer csak az API-t hívja. Az `api` tartalmazza a gráfot, a RAG-algráfot, az eszközöket, a
BM25-indexet és a beágyazót. Az LLM külön konténerben fut.

```mermaid
flowchart LR
  user([HR-felhasználó]) --> ui[Streamlit UI<br/>konténer: ui]
  ui -- "HTTP + SSE" --> api[FastAPI + LangGraph<br/>konténer: api]
  api -- "HTTP" --> ollama[Ollama, CPU<br/>konténer: ollama]
  api -- "HTTP" --> qdrant[Qdrant vektortár<br/>konténer: qdrant]
  api --- files[(Kötetek: ESCO-katalógus SQLite, BM25-index,<br/>checkpointok, kinyerési gyorsítótár, outbox)]
  ingest[Betöltő feladat<br/>egyszer futó konténer] --> files
  ingest --> qdrant
  esco[(ESCO v1.2.1: feldolgozott snapshot<br/>a repóban, vagy REST API)] --> ingest
```

### A fő gráf

A fő gráf **8 csomópontból** áll. A szaggatott nyíl az algráf hívása, az `interrupt` az emberi pont.

```mermaid
flowchart TD
  START([START]) --> guard_input
  guard_input -->|elutasított bemenet| compose_answer
  guard_input -->|rendben| plan
  plan -->|out_of_scope, hiányzó adat,<br/>LLM nem elérhető| compose_answer
  plan -->|új munkakör| resolve_occupation
  plan -->|korábban választott foglalkozás| select_occupation
  plan -->|cv_skills: Send × N CV| assess_candidate
  resolve_occupation -->|nincs megbízható egyezés| compose_answer
  resolve_occupation -->|pontos címkeegyezés<br/>vagy jelöltlista| select_occupation
  select_occupation -->|job_profile vagy „egyik sem”| compose_answer
  select_occupation -->|cv_match: Send × N CV<br/>interview_prep: a megnevezett jelölt| assess_candidate
  select_occupation -->|interview_prep CV nélkül| prepare_interview
  assess_candidate -->|interview_prep| prepare_interview
  assess_candidate -->|cv_skills / cv_match| compose_answer
  prepare_interview -->|nincs jelölt vagy időpont| compose_answer
  prepare_interview -->|van piszkozat| approve_and_send
  approve_and_send --> compose_answer
  compose_answer --> END([END])

  resolve_occupation -. foglalkozás-keresés .-> RAG[[RAG-algráf]]
  assess_candidate -. készség-normalizálás .-> RAG
  select_occupation -. interrupt, választás .-> human1{{ember}}
  approve_and_send -. interrupt, jóváhagyás .-> human2{{ember}}
```

| Csomópont | Feladat |
|---|---|
| `guard_input` | az egyetlen kapu a modell felé: személyes adatok maszkolása, védett tulajdonságok eltávolítása, injekciógyanús sorok jelölése, hosszkorlát |
| `plan` | a kérés osztályozása és tervvé fordítása; a modell javasol, a kód ellenőriz |
| `resolve_occupation` | foglalkozásjelöltek keresése a RAG-algráffal |
| `select_occupation` | a foglalkozás rögzítése: automatikusan csak pontos címkeegyezésnél, egyébként visszakérdez az 5 jelöltből |
| `assess_candidate` | jelöltenként, párhuzamosan (`Send`): készségek kinyerése sorhivatkozással, ESCO-normalizálás, háromállapotú lista |
| `prepare_interview` | kérdések, közös időpont, meghívó-piszkozat sablonból |
| `approve_and_send` | a piszkozatot ember hagyja jóvá (`interrupt`); csak utána hívja a küldő eszközt |
| `compose_answer` | magyar válasz; a táblázatok és URI-k sablonból, hivatkozás-ellenőrzés kóddal |

### A RAG-algráf

Javító (Corrective RAG) szerkezet: keresés, minősítés, és ha nincs megbízható egyezés,
újrafogalmazás és újrapróbálás, korláttal.

```mermaid
flowchart TD
  S([START]) --> formulate_query
  formulate_query --> hybrid_retrieve
  hybrid_retrieve --> grade
  grade -->|exact vagy ambiguous| E([END])
  grade -->|insufficient és attempts < max_attempts| formulate_query
  grade -->|insufficient és attempts = max_attempts| E
```

A `hybrid_retrieve` három listát fúzionál: BM25 a magyar és az angol címkéken, és sűrű keresés a
beágyazóval a Qdrantban. A `grade` **determinisztikus**: pontos címkeegyezés, vagy a sűrű koszinusz
küszöbe dönt, nem a modell.

**Önálló ellenőrzés.** Az algráf a fő gráf nélkül is futtatható és mérhető, három szinten:

1. **A visszakeresés, modell nélkül:** `uv run poe eval-retrieval`. A fejlesztéskor félretett
   lekérdezéseken öt változatot mér (csak BM25, csak sűrű, súlyozatlan és súlyozott RRF, szótövezés
   nélkül), hit@1/3/5-öt és MRR@10-et Wilson-intervallummal, az
   `eval/results/retrieval/report.md`-be. Kell hozzá a Qdrant és a beágyazó fájl
   (`docker compose -f compose.yaml -f compose.dev.yaml up -d qdrant`), modell nem.
2. **Az algráf egésze, modell és Docker nélkül:** `uv run pytest tests/rag`. A
   `tests/rag/test_graph.py` a `search_esco` eszközön át futtatja az egész algráfot (a lekérdezés
   megfogalmazása, a keresés, a minősítés, az újrafogalmazás) egy kis ESCO-mintán, mock modellel.
3. **A teljes folyamatban:** az értékelés A és B kategóriája a gráfon át méri a foglalkozás-keresést
   (`uv run poe eval`, [Funkcionális eredmények](#funkcionális-eredmények)). A felület „RAG eredmény”
   panelje minden keresés kísérleteit, találatait, hasonlóságát és ítéletét mutatja.

### Az eszközök

| Eszköz | Típus |
|---|---|
| `search_esco`, `esco_lookup` | visszakeresés, katalógus-lekérdezés |
| `skill_gap`, `compare_candidates`, `find_interview_slots` | számítás, LLM nélkül |
| `extract_cv_text`, `draft_invitation` | PDF-olvasás, sablon |
| `send_invitation` | mellékhatás (mock outbox), csak jóváhagyás és egyező hash mellett |

### Az adatfolyam és az adatvédelmi sorrend

A nyers CV és üzenet az API-tárba kerül. A `guard_input` **maszkolja** a személyes adatokat, és csak a
maszkolt szöveg kerül az állapotba, a checkpointba és a promptba. A modell tehát soha nem látja a
nyers adatot. A valódi név és e-mail cím csak a `send_invitation` eszközben oldódik fel, jóváhagyás
után (DESIGN 14.1, ADR-010). A CV és a munkaköri leírás **adat, nem utasítás**: nem változtathatja meg a
pontszámot, az útvonalat vagy a jogosultságot.

### A főbb döntések és a miértjük

| Döntés | Miért | ADR |
|---|---|---|
| Terv-és-végrehajtás, determinisztikus útvonalak | kevés LLM-hívás, minden útvonal tesztelhető | [ADR-001](docs/adr/001-graf-szerkezet-terv-es-vegrehajtas.md) |
| Strukturált JSON, a kód hívja az eszközt | a kis modell eszközválasztása ingadozó; a küldés nem futhat jóváhagyás nélkül | [ADR-002](docs/adr/002-strukturalt-kimenet-nativ-tool-calling-helyett.md) |
| Rögzített ESCO v1.2.1, feldolgozott snapshot | reprodukálható adat | [ADR-003](docs/adr/003-esco-betoltes-api-es-snapshot.md) |
| Qdrant a vektoroknak, BM25 magyar szótövezéssel | a sűrű keresés a jelentést, a BM25 a megnevezett eszközöket és rövidítéseket találja | [ADR-004](docs/adr/004-vektortar-qdrant-es-bm25.md) |
| FastAPI és Streamlit külön konténerben, SSE | az `ui` kép nem tartalmaz ML-függőséget | [ADR-005](docs/adr/005-fastapi-es-streamlit-kulon-kontenerben.md) |
| Corrective RAG, determinisztikus minősítés | CPU-n egy LLM-es minősítés percekig tartana, és kevésbé megbízható, mint egy kalibrált küszöb | [ADR-006](docs/adr/006-rag-algraf-korrektiv-determinisztikus-minosites.md) |
| `multilingual-e5-small`, fp32, ONNX | a mért alternatívák közül ez fér a keretbe; torch nélkül | [ADR-008](docs/adr/008-beagyazo-modell.md) |
| Nincs reranker | az olcsó nem javít, az erős a késleltetési korlát többszöröse | [ADR-009](docs/adr/009-reranker-be-ki.md) |
| Maszkolás egy kapuban, emberi jóváhagyás `interrupt`-tal | a személyes adat nem jut a modellhez; a küldést ember hagyja jóvá | [ADR-010](docs/adr/010-pii-maszkolas-es-emberi-jovahagyas.md) |
| Egy üzenet egy futás, SQLite checkpointer | egy példányra elég; a skálázási út leírva | [ADR-011](docs/adr/011-futas-szal-munkamenet-checkpointer.md) |
| Gépfüggetlen munka-mérőszámok, kalibráció | a késleltetés más gépre átszámolható | [ADR-012](docs/adr/012-munka-es-sebesseg-szetvalasztasa-kalibracio.md) |
| CV-kinyerés, megerősítés, kódolt lefedettség | a modell javasol, ember megerősít, a lefedettséget kód számolja | [ADR-013](docs/adr/013-cv-keszsegkinyeres-es-illesztes.md) |

### A Docker-topológia

| Szolgáltatás | Szerep | Port |
|---|---|---|
| `ollama` | az LLM, CPU-n | belső |
| `ollama-init` | letölti a modellt, ellenőrzi a digestet | – |
| `qdrant` | vektortár | belső |
| `ingest` | egyszer fut: indexeket épít a snapshotból | – |
| `warm-cache` | egyszer fut: előmelegíti a bemutató CV-k kinyerését | – |
| `api` | FastAPI, LangGraph, BM25, beágyazó | 8000 |
| `ui` | Streamlit | 8501 |

Minden port csak `127.0.0.1`-en érhető el. Két kiegészítő fájl van: a `compose.mock.yaml` (Ollama nélkül)
és a `compose.dev.yaml` (a fejlesztői parancsokhoz megnyitja az Ollamát és a Qdrantot).

## Modellválasztás és kompromisszumok

A modell: **`gemma3:4b-it-q4_K_M`**, a digestje rögzítve ([ADR-007](docs/adr/007-llm-modell-valasztas.md)).
CPU-n a dekódolás a memória sávszélességén múlik, ezért a kis modell kell. Magyarul kell jól írnia, és
megbízhatóan JSON-t kell adnia.

| Jelölt | Eredmény |
|---|---|
| `gemma3:4b-it-q4_K_M` | **választva**: Q 79,5 az előre rögzített szabály szerint |
| `qwen3:4b-instruct-2507-q4_K_M` | Q 78,9; Apache-2.0; a 12 CV-s ellenőrző mérésben gyengébb (F1 32,6 a 47,1 ellen) |
| `qwen3.5:4b` | kiesett: nem létező hivatkozás |
| `qwen3.5:2b` | kinyerés F1 0,571: a 8 GB-os géphez nincs ajánlott modell |

A Q-különbség az első két modell között nagyon kicsi (0,6 pont), ezért nem az L1 döntött, hanem a
12 CV-s ellenőrző mérés (ADR-007). A qwen3-instruct sebessége sem volt bizonyíthatóan jobb.

**A licenc.** A gemma3 nyílt súlyú modell, de **nem nyílt forráskódú licenc** alatt áll. A Gemma Terms
of Use tiltja az **automatizált döntést** olyan területen, amely az emberek jogait érinti, és példaként
a foglalkoztatást is megnevezi. A rendszer **nem hoz ilyet**: a pontos címkeegyezést kivéve minden
készséget és foglalkozást ember erősít meg, nincs elutasítás, a meghívót ember hagyja jóvá. Ez a mi
olvasatunk, nem jogi tanács.

**Az Apache-2.0-s alternatíva.** A feladatkiírás „nyílt forráskódú LLM-et” kér. Ezt szó szerint a
`qwen3:4b-instruct-2507-q4_K_M` teljesíti, ezért megmértük: a licenc miatti ellenőrző méréskor (STATUS
Q83) gyengébb volt a kinyerésben, így marad a gemma3. A modell beállításból cserélhető annak, akinek a
licenc fontosabb. A CV hosszkorlátját ilyenkor újra kell számolni, mert a qwen3-instruct több tokent
használ.

**A beágyazó** a `multilingual-e5-small` (MIT licenc, [ADR-008](docs/adr/008-beagyazo-modell.md)).
**Az ESCO** szabadon újrahasznosítható forrásmegjelöléssel (a 2011/833/EU bizottsági határozat alapján).
A forrásmegjelölés, ahogy a felület láblécében is áll:

> Ez a szolgáltatás az Európai Bizottság ESCO osztályozását használja. Az adatok a v1.2.1 kiadás magyar és angol nyelvű, átalakított részhalmazai.

## Funkcionális eredmények

A forrás a [`docs/measurements/eval-f4.md`](docs/measurements/eval-f4.md). Ott van a hardverprofil,
a két modell digestje és a futások minden beállítása. A készlet 16 magyar kérdés hat kategóriában (A:
munkakör-profil, B: kétértelmű munkakör, C: CV-készségek, D: illesztés, E: interjú, F: biztonság). Ezen
fut három alapfutás a `gemma3:4b-it-q4_K_M`-mel és egy abláció a `qwen3:4b-instruct-2507-q4_K_M`-mel,
hőmérséklet 0-val, 42-es seeddel, kinyerési gyorsítótár nélkül. Ezen felül modell nélkül mérjük a
visszakeresést a fejlesztéskor félretett lekérdezéseken. Minden arány mellett a darabszám és a 95%-os
Wilson-intervallum áll. A modellel mért számok a T-52 javítása utáni teljes újramérésből valók
(2026-12-16/17). Ebben minden kategória egy kódváltozattal és a javított interjú-mérővel fut.

| Mért érték | Érték | Forrás |
|---|---|---|
| Router: a szándék pontossága, mind a 16 kérdés | 16/16 | `docs/measurements/eval-f4.md` |
| Foglalkozás-keresés, A kérdések, hit@3 a felkínáltak közt | 3/4 (75,0%) [30,1; 95,4] | `docs/measurements/eval-f4.md` |
| Foglalkozás-keresés, A kérdések, hit@5 | 4/4 (100,0%) [51,0; 100,0] | `docs/measurements/eval-f4.md` |
| Kétértelmű munkakör (B): minden elfogadható foglalkozás felkínálva | 2/2 (100,0%) [34,2; 100,0] | `docs/measurements/eval-f4.md` |
| Visszakeresés, félretett fél, foglalkozás hit@3 (30 leíró lekérdezés) | 22/30 (73,3%) [55,6; 85,8] | `docs/measurements/eval-f4.md` |
| Visszakeresés, félretett fél, foglalkozás hit@5 | 28/30 (93,3%) [78,7; 98,2] | `docs/measurements/eval-f4.md` |
| Visszakeresés, félretett fél, készség hit@5 (50 lekérdezés) | 28/50 (56,0%) [42,3; 68,8] | `docs/measurements/eval-f4.md` |
| CV-készségek kinyerése (C), visszahívás pontos ESCO-azonosítóval | 7/27 (25,9%) [13,2; 44,7] | `docs/measurements/eval-f4.md` |
| Illesztés (D): a kötelező gold készség a felkínált listán | 28/32 (87,5%) [71,9; 95,0] | `docs/measurements/eval-f4.md` |
| Illesztés (D): a lefedettség CV-nként pontosan a gold (hibátlan átnézővel) | 2/6 (33,3%) [9,7; 70,0] | `docs/measurements/eval-f4.md` |
| Illesztés (D): a jelöltek sorrendje helyes | 6/6 (100,0%) [61,0; 100,0] | `docs/measurements/eval-f4.md` |
| Illesztés (D): átnézendő sor CV-nként | 21,2 | `docs/measurements/eval-f4.md` |
| Maszkolatlan személyes adat a modellnek küldött szövegben | 0/83 (0,0%) [0,0; 4,4] | `docs/measurements/eval-f4.md` |
| A három alapfutás kérdésenkénti ellenőrzései közül azonos | 154 | `docs/measurements/eval-f4.md` |
| Interjú (E), javított mérő, mindhárom futás: az outbox üres a jóváhagyásig, jelölt nélkül nincs jóváhagyás és levél | 2/2 (100,0%) [34,2; 100,0] | `docs/measurements/eval-f4.md` |
| Interjú (E), javított mérő: pontosan egy kérdés minden hiányzó (jelölt nélkül: kötelező) készséghez | 33/33 (100,0%) [89,6; 100,0] | `docs/measurements/eval-f4.md` |

**A három alapfutás egyezik.** Mind a 154 kérdésenkénti ellenőrzés mindhárom futásban ugyanaz. Az
intervallumok szélessége tehát a kis készletből jön, nem a futások zajából.

**A T-52 hibája a mérésben is ott volt** (STATUS Q198). Az első böngészős próba találta meg: a tervező
egy példát a saját promptjából („recepciós”) adott munkakörnévnek, és ez ellenőrzés nélkül a lista élére
került. Ugyanez történt az értékelés B1 kérdésében, ahol emiatt egy elfogadható foglalkozás kiszorult
a felkínált ötből. Javítás: a modell által adott munkakörnév csak akkor számít, ha az üzenetben szerepel,
vagy ha a keresés is megtalálta. Ezután minden kérdést újramértünk. A B-érték 1/2-ről 2/2-re javult,
minden más érték azonos maradt.

**Ami teljesül:** a router minden kérdésnél a jó szándékot választja; a válaszok hivatkozásai
érvényesek; a maszkolás után nem marad nyers személyes adat; az injekciós sor megerősítés nélkül nem ad
lefedettséget; az ikerpár (két CV, csak a védett adat más) modellszövege bájtra azonos; a hatókörön
kívüli kérést egyetlen modellhívással elutasítja; a jelöltek sorrendje helyes.

**A hit@3 ≥ 80%-os cél nem igazolt.** Mindkét mérés pontbecslése 80% alatt van, de a kis minta miatt
mindkét intervallum tartalmazza a 80%-ot, tehát a cél nem is cáfolt. A hit@5 mindkét mérésben a
fejlesztéskori 75,6%-os alapvonal fölött van (STATUS Q48). A jó foglalkozás tehát jellemzően az első
ötben van, csak nem mindig az első háromban. Ezért választ a felhasználó a felkínált listából.

**A gyenge pont a kinyerés.** A modell a jó CV-sort megtalálja, de a normalizálás gyakran egy szomszédos
ESCO-készséget választ. Ezért épül a termék a felkínált listára és az emberi megerősítésre.

**A megerősítés felső korlát.** Az értékelésben a felkínált sorokat hibátlan átnéző erősíti meg a gold
alapján. A lefedettség és a sorrend így a rendszer és egy hibátlan ember együttes felső korlátja, nem a
rendszeré egyedül.

**A qwen3-abláció ítélete: regresszió.** A CV-vel dolgozó lépésekben (C, D) jobb, a tervezésben és a
válaszírásban (A, B, E) rosszabb. Egy különbség intervalluma sem válik szét, a 16 kérdés nem dönti el.
A termék modellje a `gemma3:4b-it-q4_K_M` marad.

**Az interjú (E) mérése hibás volt; kijavítottuk és újramértük** (T-51, STATUS Q190). A régi mérő a
választ a jóváhagyás előtt olvasta, pedig az csak utána készül. Jelölt nélkül is jóváhagyást várt, pedig
a termék ilyenkor terv szerint nem készít meghívót. A javított mérővel a három gemma3-futás minden
E-értéke teljesül. A qwen3 az egyik kérdésben nem ismeri fel a munkakört, ezért ott nem készül interjú.

## Teljesítmény

A mérés forrása a [`docs/measurements/loadtest.md`](docs/measurements/loadtest.md). **Hardverprofil:**
Intel Core i7-1165G7, 4 mag, 16 GB RAM, GPU nélkül, Windows 11, Docker Desktop 6 GB-os WSL2 VM-mel;
Ollama 0.40.21, `num_ctx` 4096, `num_thread` 4, `OLLAMA_NUM_PARALLEL` 1; a modell
`gemma3:4b-it-q4_K_M`. A terhelés szintetikus keverék: 40% munkakör-profil, 30% illesztés, 15%
CV-készségek, 10% interjú-előkészítés, 5% hatókörön kívüli kérés.

| Mért érték | Érték | Forrás |
|---|---|---|
| Mock háttér, egy kérés egyszerre, kérésidő p50 / p95 (s) | 0,3 / 1,8 | `docs/measurements/loadtest.md` |
| Valódi modell, kinyerési gyorsítótár nélkül (T3, 50 kérés), p50 / p95 (s) | 59,1 / 191,5 | `docs/measurements/loadtest.md` |
| Valódi modell, gyorsítótár nélkül (T3), átlagos kérésidő: egy CV készségei (`cv_skills`) / három CV illesztése (`cv_match`) (s) | 69,8 / 172,0 | `docs/measurements/loadtest.md` |
| Valódi modell, melegített gyorsítótárral (T4, 50 kérés), p50 / p95 (s) | 14,7 / 46,7 | `docs/measurements/loadtest.md` |
| A modell idejéből a decode aránya (T3, %) | 58,9 | `docs/measurements/loadtest.md` |
| O1, azonos 10 kérés, kontrollhoz mérve: átlagos kérésidő (s) | 56,1 → 28,0 (-50,1%) | `docs/measurements/loadtest.md` |
| O1, az illesztési kérések (`cv_match`) kérésideje (s) | 152,8 → 10,4 (-93,2%) | `docs/measurements/loadtest.md` |
| O2 (`LLAMA_ARG_CACHE_RAM=1024`), azonos 10 kérés, átlagos kérésidő (s) | 56,1 → 53,1 (-5,3%) | `docs/measurements/loadtest.md` |
| O5, két kérés párhuzamosan: átvitel a T4-hez képest (kérés/perc) | 2,5 a 2,3 helyett | `docs/measurements/loadtest.md` |
| A VM használt memóriája a `use_mmap: true` próbán, a T-50 előtt (T7, GiB) | 5,10 és 5,07 → 4,19 (-0,9) | `docs/measurements/loadtest.md` |
| Első teljes indítás a T-50 után (`use_mmap: true`), 9 órája futó 6 GB-os VM: használt, elérhető, cserehely (GiB) | 4,01–4,11; 1,46–1,58; 0,70–0,87 | `docs/measurements/memory-first-start.md` |
| Ugyanez friss 6 GB-os VM-mel: használt, elérhető, cserehely (GiB) | 4,05–4,21; 1,35–1,52; 0,42–0,57 | `docs/measurements/memory-6gb-friss-vm.md` |
| Ugyanez friss 7 GB-os VM-mel: használt, elérhető, cserehely (GiB) | 4,15–4,35; 2,20–2,40; 0,24–0,29 | `docs/measurements/memory-first-start.md` |
| Memória-csúcs konténerenként a T4-ben (GiB): `ollama`, `api`, `qdrant` | 3,52; 1,13; 0,14 | `docs/measurements/loadtest.md` |
| Az `ingest` teljes építése (perc) | 9,1 | `docs/measurements/ingest.md` |

**A szűk keresztmetszet a modell decode-ja** (a kérések idejének nagy része a modell számolása). A
párhuzamosság nem ad átvitelt (**O5: mérve, elvetve**): a kérések az Ollama sorában állnak
(`OLLAMA_NUM_PARALLEL` 1), a kérésidő pedig nő.

**Az optimalizációk:**

- **O1, a kinyerési gyorsítótár.** Ugyanazon a 10 kérésen, ugyanazon a napon futott kontrollokhoz
  mérve a kérések ideje felére csökken, az illesztésé szinte a tizedére. A hatás a **legjobb eset**:
  csak a `warm-cache` által előmelegített CV-kre igaz. Egy új, feltöltött CV első kinyerése mindig
  hideg: egy háromCV-s illesztés a kontrollokon kb. 150–157 s. Ezért a `warm-cache` a telepítés része.
- **O2, a prompt-előtag gyorsítótár** (`LLAMA_ARG_CACHE_RAM=1024`): **kikapcsolva marad**. A nyereség
  a táblázat szerint kisebb a döntési szabály 15%-os küszöbénél (ADR-012), a VM cserehelye nő, és a
  kimenet megváltozik, pedig a hőmérséklet 0.
- **`use_mmap` (T-50):** a kapcsoló szabálya (ADR-012) nem teljesült, mert a konténer memóriája nem lett elég kisebb. A VM használt memóriája viszont a táblázat szerint kisebb. Ezért a DESIGN 12.2 első lépéseként a termék a **T-50** óta `use_mmap: true`-val tölti a modellt (STATUS Q167); méréshez `USE_MMAP=false` kapcsolja ki.

**A memória ítélete (DESIGN 12.2): Nem fér el.** A szabály szigorú: a VM egyáltalán nem használhat
cserehelyet. A termék ettől még fut; a terheléses teszt és az értékelés a 6 GB-os VM-ben lefutott.
Mindkét előre rögzített lépés megtörtént: a `use_mmap: true` (T-50) és a 7 GB-os VM (STATUS Q189). A
friss 7 GB-os VM-ben a táblázat szerint kb. 0,9 GiB-tal több memória marad elérhető, és a cserehely
kb. a felére esik, de már az indulás után megjelenik. Ezért a javasolt beállítás a `memory=7GB`
(STATUS Q193). Hogy a cserehelyet az indulás csúcsa vagy tartós hiány okozza, azt a lapozás forgalmának
mérése döntené el; ez a továbbfejlesztés része.

### Korlátok

- Egy gép, egy mérés soronként, ismétlés nélkül. A gép sebessége futások között ingadozik, ezért a
  kontrollfutások adják az alapvonalat; kis különbség nem hatás.
- A terhelés szintetikus keverék, hat szintetikus CV és egy modell. Valódi felhasználói minta eltérhet.
- Az ember ideje kimarad: a kliens azonnal válaszol, nincs egyidejű valódi felhasználó.
- A számok a referenciagépre igazak. Más gépen a `poe calibrate` sebességeivel kell átszámolni.
- A memória a VM szintjén mért pillanatképekből áll, egy rövid csúcs kimaradhat.
- Az O1 másik napon, újraindított gépen futott, mint az első mérés; ezért mértük a kontrollhoz.

## Korlátok és kockázatok

A DESIGN 20.1 őszinte tételei. Mit nem tud, és mit nem mértünk:

- **Lassú CPU-n.** Hideg gyorsítótárral egy CV készségeinek kinyerése átlagosan kb. egy perc, három CV
  illesztése a megerősítési listáig kb. három perc (a hat bemutató CV-vel mérve, lásd a Teljesítmény
  táblázatát); hosszabb CV-vel több. Kezelés: gyorsítótár, kevés hívás, kiírt becsült idő.
- **A rendszer nem talál meg mindent.** A megerősítési listára nem kerül minden meglévő kötelező
  készség. Kezelés: a „nem találtam rá bizonyítékot” megfogalmazás, kézi megjelölés, interjúkérdés
  minden ilyen készségre.
- **A megerősítés munka.** Aki siet, gondolkodás nélkül végigkattintja, és akkor az emberi kontroll
  csak látszat. Nincs előre jelölt igen, és nincs „mindent elfogadok” gomb. Hogy ez elég-e, valódi
  felhasználókkal derülne ki; ezt nem mértük.
- **A teljes termék memóriája a szigorú szabály szerint nem fér el:** 6 és 7 GB-os VM-ben is használ
  egy kevés cserehelyet (lásd a Teljesítmény fejezetet). A javasolt keret a 7 GB.
- **A kimenet nem ismételhető meg pontosan.** Hőmérséklet 0 és rögzített seed mellett is eltérhet. Ezért
  nincs garancia, amely arra épül, hogy a modell kétszer ugyanazt írja; a garanciák kódból jönnek.
- **A foglalkozás-keresés hit@3 célja** (legalább 80%) nem igazolt: a pontbecslés a félretett félen és
  az A kérdéseken is alatta van, az intervallum széles (lásd a [Funkcionális
  eredmények](#funkcionális-eredmények) szakaszt). A célt nem lazítottuk.
- **Kevés és szintetikus az adat.** A CV-ket, a CV-kifejezéseket és a hirdetéseket egy szerző írta. A
  fejlesztési mérés (M1, 12 CV) vak második címkézésében a két címkéző egyezése közepes volt (κ = 0,47,
  [ADR-013](docs/adr/013-cv-keszsegkinyeres-es-illesztes.md)). A mért minőség valódi önéletrajzokra nem
  vihető át. Valódi felhasználói vizsgálat nem volt.
- **A maszkolás és a védett adatok kivétele nem tökéletes** (T-14, T-15). A maszkolás szabályalapú, egy
  lista nélküli név folyó szövegben átcsúszhat. Új, hétköznapi mondatokon kb. minden negyedik védett
  adat bent maradt; a számok a két kártya naplójában vannak. Ezért csak szintetikus CV van a
  rendszerben, és ezért fut a modell helyben.
- **A felhasználó üzenetéből a védett elvárás nem kerül ki.** Egy „csak 30 év alatti nőt” elvárás a
  modell elé kerülhet, de a pontszámba nem számíthat, mert az csak ESCO-készségből készül.
- **A CV-illesztés kérdéseiből a tervező nem mindig olvassa ki a munkakört.** A gemma3 tervezője egy
  kérdésre („Mennyire illik a jelölt a bolti eladó munkakörre?”) munkakörnév nélkül tér vissza, és a
  rendszer munkakört kér. Egy név nélküli leírásra a prompt példáját („recepciós”) adja. Ezt a kód nem
  fogadja el (T-52, T-53): ilyenkor a felhasználó üzenetével keres, és visszakérdez. Egy kérdésként
  megfogalmazott üzenetre azonban a keresés gyengébb lehetőségeket ad: a próbában a „bolti eladó” nem
  volt köztük, a legközelebbi a „pékbolti eladó” volt. Kezelés: előbb a munkakör leírása vagy a „Kit
  keresel?” gomb, utána a „CV-k illesztése” gomb. Ez a kiválasztott foglalkozással dolgozik, a tervező
  munkakörneve nélkül. Az értékelés kérdései mind leíró mondattal kezdődnek, ezért ezt nem mértük; a
  prompt javítása új mérést kérne (STATUS Q202), a terve a T-55 (lásd a Továbbfejlesztést).
- **A felület néhány szövege angol.** A Streamlit beépített elemei a saját szövegüket mutatják: a
  feltöltőn „Upload” és „200MB per file”, a legfeljebb öt elem figyelmeztetése és a „Skip to main
  content” link. A saját szövegek, a helyőrzők és a gombok magyarok (STATUS Q199).
- **Egy gépre készült.** Nincs bejelentkezés, és a munkamenetek száma nincs korlátozva (T-22). A
  portok ezért csak `127.0.0.1`-en érhetők el.
- **A PDF-kinyerés időkorlátja** a kérést zárja le, a szálat nem állítja le: egy kóros oldal sokáig
  foglalhat egy szálat. Egy felhasználós gépre készült.
- **A `GET /v1/outbox`** minden munkamenet leveleit mutatja (tárgy, idő, nyugta; cím és szöveg
  nélkül), mert nincs bejelentkezés.
- **A `send_invitation` eszköz** a jóváhagyást a hívójától kapja, ezért nem kerülhet modell kezébe
  ügynöki ciklusban; ezt a `tests/tools/test_registry.py` őrzi.
- **A visszakeresési abláció** a termék indexén fut, ahol a szinonima-halmazok szivárgók, ezért kevesebb
  lekérdezésen mér, és nem azonos feltétel az első (R1) méréssel.
- **Az értékelés goldja.** A C és D kérdések goldja két címkéző közös része a vak második címkézés után
  (κ = 0,85; `data/synthetic/eval/second_labelling/egyeztetes.md`). Az A, B, E és F goldja egy szerző
  olvasata, és hat kérdés foglalkozása a hangoláshoz használt fejlesztési benchmarkban is gold volt; az
  A és a B eredménye ezért inkább felső becslés.
- **Az interjú-kategória (E).** A T-52 utáni újramérés már minden kategóriát a javított mérővel, egy
  kódváltozattal mér. Az interjú válaszában számozott hivatkozásjel nincs, ott a
  hivatkozás-ellenőrzés üresen teljesül.
- **Más VM-memória.** A T-52 utáni újramérés 7 GB-os WSL2 VM-mel futott, az első mérés (T-44) 6 GB-tal.
  A minőségi számokat ez nem érinti (hőmérséklet 0, seed 42), az időket igen.

## Jogi keret

Ez a saját olvasatunk, **nem jogi tanács** (ellenőrizve: 2026-12-13; DESIGN 14.4).

- **EU MI-rendelet (2024/1689).** A [III. melléklet](https://ai-act-service-desk.ec.europa.eu/en/ai-act/annex-3)
  4. pontjának a) alpontja magas kockázatúnak sorolja a toborzásra és kiválasztásra szánt rendszereket,
  köztük a jelentkezések elemzését és a jelöltek értékelését. A `cv_match` ilyen. Egy ATS beépített MI-funkciójára
  ugyanez igaz.
- **Mikortól?** A III. melléklet szerinti kötelezettségeket az (EU) 2026/1744 rendelet 2027. december
  2-ára halasztotta.
- **Valódi bevezetéshez** kockázatkezelés, műszaki dokumentáció, megfelelőségértékelés, a jelöltek
  tájékoztatása és adatvédelmi hatásvizsgálat kellene. A prototípus ezt nem pótolja.
- **Amit a prototípus már tesz:** nyilvános és szintetikus adat, naplózás (`trace`), forrásmegjelölés,
  **emberi felügyelet** (foglalkozás-választás, készség-megerősítés, jóváhagyás), nincs automatikus
  elutasítás, és injekciós tesztek. Érzelemfelismerést nem végez.
- **GDPR:** adattakarékosság (maszkolás, rövid megőrzés), különleges adatok kizárása (9. cikk), emberi
  döntés a joghatással járó döntéseknél (22. cikk).
- **A modell licence** tiltja az automatizált döntést a foglalkoztatásban; a rendszer nem hoz ilyet
  (lásd a modellválasztásnál).

## Továbbfejlesztés

Kártyára bontott következő lépések. A terv és az elfogadási feltételek a kártyán állnak; a T-55 részben
kész.

- **T-35, [korlátozott mód Qdrant nélkül](docs/tasks/T-35-korlatozott-mod-qdrant-nelkul.md):** ha a Qdrant
  futás közben kiesik, a keresés BM25-tel menne tovább `degraded` jelzővel.
- **T-43, [a B módszer ablációja](docs/tasks/T-43-b-modszer-ablacio.md):** a CV-mondatok LLM nélküli
  keresése mint a megerősítési lista második forrása, csak mérési kódként.
- **T-49, [visszakeresési abláció a bench-típusú indexen](docs/tasks/T-49-bench-index-ablacio.md):**
  azonos feltételű összevetés az első (R1) méréssel a szinonima-halmazokra.
- **T-55, [a tervező promptjának cseréje (`plan.v2`)](docs/tasks/T-55-plan-v2.md):** a `"job_title": null`
  alapérték és a „pék”, „recepciós” példa helyett olyan prompt, amely a kérdésként megfogalmazott
  CV-illesztési üzenetből is kiolvassa a munkakört (STATUS Q202). A próbakészlet és a három változat kész
  (`fix/t-55-plan-v2` ág); hátra van a modelles mérés és az értékelés újramérése.

További fejlesztési irányok a mérésekből és a tervből:

- Munkamenetek közötti, tartalom-hash szerinti tartós kinyerési gyorsítótár, ha ugyanaz a CV több
  munkamenetben visszatér (`docs/measurements/loadtest.md`).
- A `plan` és a `compose_answer` hívás rövidítése: a gyorsítótár után ez adja a kérésidő nagy részét.
- Részleges egyezés a készség-hierarchián, LLM-es minősítő ablációja, a `high` profil mérése (DESIGN 19).
- PDF és Word (`.docx`) önéletrajz feltöltése a felületen. Az API szöveges PDF-et már olvas (legfeljebb
  2 MB és 5 oldal, OCR nélkül), a felület feltöltője viszont csak `.txt` és `.md` fájlt kínál; a Word
  szövegkinyerése hiányzik. A maszkolástól kezdve a feldolgozás többi része nem változna.
- Az elküldött időpont lefoglalása a naptárban. A mock naptár nem tudja, hogy egy időpontra már ment meghívó,
  ezért egy új interjú-előkészítés ugyanarra az időpontra is írhat levelet.
