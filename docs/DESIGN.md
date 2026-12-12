# Tervezési dokumentum: HR-asszisztens ESCO-adatokon

> **Állapot:** F1, 2. rész. A beágyazó (ADR-008), a fúzió (ADR-004), a reranker (ADR-009) és a
> RAG-minősítés (ADR-006) az E1 és R1 mérés alapján eldőlt (STATUS Q25–Q36); az LLM-választás
> (ADR-007: L2, L1) és az M1 még mérésre vár (lásd [spikes/README.md](../spikes/README.md)). Ahol
> egy szám mérésből származik, ott a forrását is megadjuk; ahol becslés, ott ezt kiírjuk.
>
> Referenciagép minden mért számhoz: Intel i7-1165G7 (4 mag / 8 szál, AVX-512 VNNI), 16 GB RAM,
> GPU nélkül, Windows 11 + Docker Desktop (WSL2). Az E1 és az R1 ugyanezen a gépen, **Docker
> nélkül** futott (Python 3.12.4, `onnxruntime` 1.32.0); a konténeren belüli sebességet a
> `calibrate` méri újra (16.3).

## Tartalom

1. [Probléma, felhasználók, cél](#1-probléma-felhasználók-cél)
2. [Használati esetek és hatókör](#2-használati-esetek-és-hatókör)
3. [Architektúra áttekintés](#3-architektúra-áttekintés)
4. [A fő gráf](#4-a-fő-gráf)
5. [Az állapot sémája](#5-az-állapot-sémája)
6. [A RAG-algráf](#6-a-rag-algráf)
7. [Eszközök és szerződéseik](#7-eszközök-és-szerződéseik)
8. [Az LLM-réteg](#8-az-llm-réteg)
9. [LLM-hívások útvonalanként](#9-llm-hívások-útvonalanként)
10. [Adatbetöltés](#10-adatbetöltés)
11. [API és felhasználói felület](#11-api-és-felhasználói-felület)
12. [Docker-topológia és hardverprofilok](#12-docker-topológia-és-hardverprofilok)
13. [Hibakezelés és zárt hibázás](#13-hibakezelés-és-zárt-hibázás)
14. [Adatvédelem, méltányosság, jogi keret](#14-adatvédelem-méltányosság-jogi-keret)
15. [Funkcionális értékelés](#15-funkcionális-értékelés)
16. [Terheléses teszt](#16-terheléses-teszt)
17. [Repó-szerkezet](#17-repó-szerkezet)
18. [Rögzített verziók](#18-rögzített-verziók)
19. [Tudatosan kihagyott elemek](#19-tudatosan-kihagyott-elemek)
20. [Kockázatok és nyitott kérdések](#20-kockázatok-és-nyitott-kérdések)

---

## 1. Probléma, felhasználók, cél

**A probléma.** Egy 10–50 fős magyar kisvállalkozásnál (étterem, szerviz, kis gyártó, iroda)
nincs HR-szakember: a toborzást a tulajdonos vagy egy irodavezető végzi a napi munkája mellett.
Nehezen fogalmazza meg, pontosan milyen készségeket kell keresnie, az önéletrajzokat ösztönösen
hasonlítja össze, és az interjúkon nem a valódi hiányosságokra kérdez rá. A rossz felvétel egy
kis cégnél aránytalanul drága, a strukturálatlan döntés pedig méltánytalan is lehet a jelöltekkel
szemben.

**Miért releváns.** Az Európai Unió nyilvános, többnyelvű foglalkozás- és készségosztályozása, az
ESCO pontosan ezt a tudást tartalmazza: 3 039 foglalkozást és 13 939 készséget, a kettő közötti
„kötelező” és „opcionális” kapcsolatokkal, magyar nyelven is (S1 mérés: a magyar megnevezés és
leírás minden fogalomnál megvan). Egy kisvállalkozás ezt a tudást ma nem használja, mert nem
ismeri, és mert a szabad szöveges igényből nehéz eljutni a megfelelő ESCO-fogalomig.

**Milyen felhasználói igényt elégít ki.** A felhasználó természetes magyar nyelven írja le, kit
keres, és feltölt néhány önéletrajzot. Az asszisztens

- megtalálja a leírásnak megfelelő ESCO-foglalkozásjelölteket, és a felhasználó választ közülük
  (automatikusan csak pontos megnevezés-egyezésnél dönt; ha nincs megbízható egyezés, ezt
  mondja);
- felsorolja a foglalkozás kötelező és opcionális készségeit, forrásmegjelöléssel (ESCO URI);
- a jelöltek önéletrajzából kinyeri a készségeket, ESCO-készségekhez köti őket, és
  determinisztikusan kiszámolja, melyik kötelező készség hiányzik;
- a hiányzó készségekre interjúkérdéseket javasol, közös időpontot keres az interjúztatóknak, és
  meghívó-piszkozatot ír, amelyet **csak emberi jóváhagyás után** „küld el”.

A rendszer **döntéstámogató**: jelöltet nem utasít el, nem rangsorol védett tulajdonság alapján,
és minden állítását ESCO-hivatkozással támasztja alá.

**Miért agentic RAG.** A feladat nem egyetlen kérdés–válasz pár. A kérés fajtájától függően más
és más lépéssor kell (foglalkozás keresése, önéletrajzok elemzése, illesztés, interjú-előkészítés),
a lépések között döntési pontok vannak (egyértelmű-e a találat, van-e önéletrajz, van-e közös
időpont), több jelölt egymástól függetlenül, párhuzamosan értékelhető, és vannak olyan lépések,
amelyek nem keresésből, hanem számításból (készséghiány, időpontkeresés) vagy mellékhatással járó
műveletből (meghívó küldése) állnak. Egy egyszerű RAG-lánc ezt nem tudja kifejezni; egy szabadon
eszközt választó ReAct-ágens egy 3–4 milliárd paraméteres, CPU-n futó modellel pedig lassú és
megbízhatatlan volna (ADR-001). Ezért egy **terv-és-végrehajtás** (plan-and-execute) szerkezetű
LangGraph-gráfot építünk: a modell egyetlen hívásban osztályozza a kérést és kinyeri a
paramétereit, a végrehajtást pedig ellenőrzött, determinisztikus útvonalak végzik, a keresést
egy önálló, javító (Corrective RAG) algráf.

**Cél (mérhető).** A 16 kérdéses értékelő készleten (15. fejezet) a hivatkozások 100%-a érvényes
ESCO URI; a foglalkozás-keresés hit@3 értéke legalább 80%; a készséghiány a helyesen
normalizált készségekre 100%-ban pontos (ez determinisztikus kód); a prompt-injekciós és a
védett tulajdonságos „ikerpár” teszteken a pontszám nem változik. A késleltetést a
referenciagépen mérjük és magyarázzuk, nem ígérünk előre számot.

## 2. Használati esetek és hatókör

| # | Használati eset | Bemenet | Kimenet | Szándék (intent) |
|---|---|---|---|---|
| UC1 | Munkaköri leírásból ESCO-profil | szabad szöveg | foglalkozás (URI, ISCO-kód), kötelező és opcionális készségek; a foglalkozást a felhasználó erősíti meg a top 3–5 jelöltből (pontos címkeegyezésnél automatikus) | `job_profile` |
| UC2 | Önéletrajz készségei | 1–5 szintetikus CV (PDF vagy szöveg) | kinyert készségek, ESCO-készség URI-hoz kötve, bizonyítékkal | `cv_skills` |
| UC3 | Illesztés | munkakör (szöveg vagy korábbi választás) + 1–5 CV | jelöltenként lefedettség, hiányzó kötelező készségek, rangsor | `cv_match` |
| UC4 | Interjú-előkészítés | jelölt (vagy csak munkakör) + interjúztatói naptárak | kérdések a hiányzó készségekre, 3 időpontjavaslat, meghívó-piszkozat, jóváhagyás után „küldés” | `interview_prep` |
| – | Hatókörön kívüli kérés | bármi más | udvarias, sablonos elutasítás | `out_of_scope` |

Egy felhasználói kérés egy munkakörről szól. Több munkakört tartalmazó álláshirdetést
(„szakácsot és felszolgálót is keresünk”) a rendszer felismer, és megkéri a felhasználót, hogy
egyenként kérdezzen (19. fejezet).

## 3. Architektúra áttekintés

```mermaid
flowchart LR
  user([HR-felhasználó]) --> ui[Streamlit UI<br/>konténer: ui]
  ui -- "HTTP + SSE" --> api[FastAPI + LangGraph<br/>konténer: api]
  api -- "HTTP" --> ollama[Ollama, CPU<br/>konténer: ollama]
  api -- "HTTP" --> qdrant[Qdrant vektortár<br/>konténer: qdrant]
  api --- files[(Kötetek: ESCO-katalógus SQLite,<br/>BM25-index, checkpointok, outbox)]
  ingest[Betöltő feladat<br/>egyszer futó konténer] --> files
  ingest --> qdrant
  esco[(ESCO REST API v1.2.1<br/>vagy feldolgozott snapshot)] --> ingest
```

Az `api` konténer tartalmazza a gráfot, a RAG-algráfot, az eszközöket, a BM25-indexet és a
beágyazó (embedding) modellt (`multilingual-e5-small` fp32, ONNX; ADR-008). Reranker nincs
(ADR-009). Az LLM külön konténerben,
Ollamán keresztül fut. A felület csak az API-t hívja; a betöltés egyszer futó feladat. A
szétválasztás indoklása az ADR-005-ben van.

## 4. A fő gráf

### 4.1 Ábra

A fő gráf **8 csomópontból** áll (a feladat legalább ötöt kér; a RAG-algráf nem számít bele).
Szaggatott nyíl jelöli az algráf hívását, a `Send` a jelöltenkénti párhuzamos elágazást.

```mermaid
flowchart TD
  START([START]) --> guard_input
  guard_input -->|elutasított bemenet| compose_answer
  guard_input -->|rendben| plan
  plan -->|out_of_scope, hiányzó adat,<br/>LLM nem elérhető| compose_answer
  plan -->|új munkaköri szöveg| resolve_occupation
  plan -->|korábban választott foglalkozás| select_occupation
  plan -->|cv_skills: Send × N CV| assess_candidate
  resolve_occupation -->|nincs megbízható egyezés| compose_answer
  resolve_occupation -->|pontos címkeegyezés<br/>vagy jelöltlista| select_occupation
  select_occupation -->|job_profile vagy „egyik sem”| compose_answer
  select_occupation -->|cv_match / interview_prep:<br/>Send × N CV| assess_candidate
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

### 4.2 Csomópontok

Minden csomópont tiszta függvény: az állapotot olvassa, a befecskendezett függőségeket (LLM,
kereső, eszközök) hívja, és részleges állapotfrissítést ad vissza. Mindegyik pontosan egy
nyomkövetési eseményt (`TraceEvent`) fűz a `trace` mezőhöz.

| # | Csomópont | Miért létezik | Bemenet (állapotmezők) | Kimenet | LLM-hívás |
|---|---|---|---|---|---|
| 1 | `guard_input` | Az egyetlen kapu, amelyen át szöveg a modellhez juthat: itt történik a személyes adatok maszkolása, a védett tulajdonságok eltávolítása és az injekciógyanús részek megjelölése. | `request` | `masked_message`, `masked_cvs`, `pii_report`, `input_status` | 0 |
| 2 | `plan` | A kérés osztályozása és felbontása részfeladatokra; ez az ágens autonóm döntése. A modell javasol, a kód ellenőrzi és fordítja le végrehajtható tervvé. | `masked_message`, `request.cv_ids`, `request.session_occupation_uri`, `request.intent_hint` | `plan` | 1 (0, ha a felület gombja egyértelmű szándékot küld) |
| 3 | `resolve_occupation` | A munkaköri szövegből ESCO-foglalkozásjelöltek a RAG-algráffal. | `plan.job_text` | `occupation_rag`, `rag_traces` | 0 (+1 újrafogalmazás, ha az első keresés `insufficient`) |
| 4 | `select_occupation` | A foglalkozás rögzítése: automatikusan csak determinisztikus pontos címkeegyezésnél (`exact`); minden más esetben **visszakérdez** a top 3–5 jelöltből (`interrupt`, zárt választék, LLM nélkül; STATUS Q31); korábbi választásnál újrahasznosít. Betölti a foglalkozás készséglistáit. | `occupation_rag`, `request.session_occupation_uri` | `selected_occupation`, `clarification` | 0 |
| 5 | `assess_candidate` | Jelöltenként, **párhuzamosan** (`Send`): készségek kinyerése a CV-ből, bizonyíték-ellenőrzés, ESCO-normalizálás a RAG-algráffal, készséghiány-számítás. | `CandidateTask` (cv_id, maszkolt CV, foglalkozás, mód) | `candidates` (reducerrel összefésülve), `rag_traces` | 1 jelöltenként |
| 6 | `prepare_interview` | Kérdések a hiányzó készségekre, közös időpont keresése, meghívó-piszkozat sablonból. | `candidates`, `selected_occupation`, `plan.constraints` | `interview` | 1 |
| 7 | `approve_and_send` | **Sárga lámpa**: a piszkozatot ember hagyja jóvá (`interrupt`); csak jóváhagyás után hívja a küldő eszközt. | `interview` | `approval`, `sent` | 0 |
| 8 | `compose_answer` | Magyar nyelvű válasz: a strukturált részek (táblázatok, URI-k) sablonból, a rövid összefoglaló LLM-ből; a hivatkozásokat kód ellenőrzi. | minden eredménymező, `errors` | `answer`, `status` | 0–1 |

A **részfeladatokra bontás** a `plan` kimenete: például „foglalkozás keresése → 3 önéletrajz
értékelése (független, párhuzamos) → interjú-előkészítés → jóváhagyás”. A **független
végrehajtás** a `Send`-del indított jelöltenkénti ágakban történik; az eredményeket egy
determinisztikus reducer fésüli össze (S2 mérés: a következő csomópont egyszer fut le, a
sorrend stabil). A **köztes eredmények** (RAG-találatok, kinyert készségek, hiánylisták,
időpontok, piszkozat) az állapotban maradnak, a felület ezeket mutatja.

A `plan` csomópont a modell kimenetét nem futtatja vakon. A strukturált tervben a modell csak a
szándékot, a munkaköri szöveget és a megkötéseket (például „jövő kedd délután”) adja meg; a kód
ellenőrzi, hogy a szándék az engedélyezett halmazban van-e, hogy a szándékhoz megvannak-e a
szükséges bemenetek (CV, munkakör), és ebből állítja össze a részfeladatok listáját. Érvénytelen
kimenetnél egy javítási kísérlet jön, utána biztonságos alapértelmezés (`out_of_scope` sablonos
„nem értettem” válasszal).

### 4.3 Feltételes útvonalak

Minden útválasztó függvény determinisztikus kód, amely állapotmezőket olvas. A modell legfeljebb
egy címkét javasol (`plan.intent`), amelyet a router az engedélyezett halmazzal vet össze.

| Honnan | Feltétel | Hová |
|---|---|---|
| `guard_input` | `input_status == "rejected"` (üres, túl hosszú, túl sok CV, olvashatatlan fájl) | `compose_answer` |
| `guard_input` | egyébként | `plan` |
| `plan` | végzetes hiba (`errors` utolsó eleme `fatal`), vagy `intent == out_of_scope` | `compose_answer` |
| `plan` | a szándékhoz hiányzik a CV vagy a munkakör | `compose_answer` (megmondja, mi hiányzik) |
| `plan` | `job_profile`, `cv_match` vagy `interview_prep`, és van új `job_text` | `resolve_occupation` |
| `plan` | `cv_match` vagy `interview_prep`, nincs új szöveg, de van `session_occupation_uri` | `select_occupation` |
| `plan` | `cv_skills` | `assess_candidate` × N (`Send`) |
| `resolve_occupation` | `occupation_rag.verdict == "insufficient"` (az újrapróbálás után is) | `compose_answer` („nem találtam megbízható ESCO-egyezést”) |
| `resolve_occupation` | `exact` vagy `ambiguous` | `select_occupation` (`exact`: elfogad; `ambiguous`: visszakérdez) |
| `select_occupation` | a felhasználó az „egyik sem” lehetőséget választotta | `compose_answer` |
| `select_occupation` | `job_profile` | `compose_answer` |
| `select_occupation` | `cv_match` / `interview_prep` CV-vel | `assess_candidate` × N (`Send`) |
| `select_occupation` | `interview_prep` CV nélkül | `prepare_interview` (a kötelező készségekre kérdez) |
| `assess_candidate` | `interview_prep` | `prepare_interview` |
| `assess_candidate` | egyébként | `compose_answer` |
| `prepare_interview` | nincs értékelhető jelölt, vagy nincs közös időpont | `compose_answer` |
| `prepare_interview` | van piszkozat | `approve_and_send` |
| `approve_and_send` | mindig (jóváhagyva, elutasítva) | `compose_answer` |

Két emberi beavatkozási pont van, mindkettő `interrupt`:

- **Visszakérdezés** (`select_occupation`): akkor szakít meg, ha a RAG-ítélet `ambiguous`, azaz
  minden esetben, amikor nincs pontos címkeegyezés (pontszám alapú automatikus elfogadás nincs,
  ADR-006, STATUS Q31). A felhasználó a felajánlott 3–5 foglalkozás közül választ (a pontos szám
  konfigurációs érték, alapértéke nyitott pont, 20. fejezet), vagy az „egyik sem” lehetőséget.
  A folytatási értéket a kód a felajánlott halmazzal veti össze; más érték 422-es hibát ad, a
  futás szünetel tovább. Nyílt kérdést (például „melyik munkakörhöz illesszem?”) nem
  `interrupt`tal kezelünk, hanem a válasz végén kérdezünk, és a felhasználó új üzenettel válaszol.
- **Jóváhagyás** (`approve_and_send`): a piszkozatot és annak hash-ét mutatja. Folytatás csak
  `{"decision": "approve" | "reject", "draft_hash": …, "edited_body": …}` értékkel lehetséges;
  küldés csak akkor történik, ha a döntés `approve` és a hash a jelenlegi piszkozathoz tartozik.

Az S2 mérés szerint folytatáskor a megszakított csomópont **az elejéről fut újra**. Ezért mindkét
csomópontban az `interrupt()` előtti rész olcsó, determinisztikus és mellékhatásmentes, a küldés
pedig az `interrupt()` visszatérése után történik, a piszkozat hash-ével idempotensen.

### 4.4 Futás, szál, munkamenet

Egy felhasználói üzenet egy gráffutás, saját `thread_id`-val; a megszakítás és a folytatás
ugyanazon a szálon történik. A munkamenet (feltöltött CV-k, korábban választott foglalkozás) az
API-ban él, és a következő futás bemenetébe kerül (`request.session_occupation_uri`,
`request.cv_ids`). Így a gráf állapotát nem kell fordulónként visszaállítani, a hozzáfűző
reducerek (nyomkövetés, jelöltek) nem keverednek össze, és a checkpointokban csak egy forduló
maszkolt adatai vannak (ADR-011).

## 5. Az állapot sémája

A fő állapot `TypedDict`; a mezők értékei Pydantic-modellek. Minden mezőnek egyetlen író
csomópontja van, kivéve a hozzáfűző reducerrel rendelkező mezőket. A „bemenet” azt jelenti, hogy
az API tölti ki a futás indításakor, és a gráf csak olvassa.

### 5.1 Fő állapot (`AgentState`)

| Mező | Típus | Író | Reducer |
|---|---|---|---|
| `request` | `ChatRequest` (`message`, `cv_ids`, `session_occupation_uri`, `intent_hint`, `interview_options`) | bemenet | – |
| `masked_message` | `str` | `guard_input` | felülírás |
| `masked_cvs` | `dict[str, MaskedCv]` (maszkolt szöveg, SHA-256, `injection_flags`, `pii_counts`) | `guard_input` | felülírás |
| `pii_report` | `list[PiiFinding]` (típus, helyőrző, forrás; **érték nélkül**) | `guard_input` | felülírás |
| `input_status` | `InputStatus` (`ok` / `rejected`, ok) | `guard_input` | felülírás |
| `plan` | `Plan` (`intent`, `job_text`, `target_candidate`, `constraints`, `subtasks`, `source`: `llm` / `hint` / `fallback`) | `plan` | felülírás |
| `occupation_rag` | `RagResult \| None` | `resolve_occupation` | felülírás |
| `selected_occupation` | `OccupationRef \| None` (URI, magyar név, ISCO, kötelező és opcionális készség-URI-k) | `select_occupation` | felülírás |
| `clarification` | `Clarification \| None` (kérdés, opciók, válasz) | `select_occupation` | felülírás |
| `candidates` | `list[CandidateAssessment]` | `assess_candidate` (`Send`-ágak) | `merge_candidates`: `cv_id` szerint egyedi, rendezés (kötelező lefedettség ↓, opcionális lefedettség ↓, `cv_id` ↑) |
| `interview` | `InterviewPack \| None` (célzott jelölt, kérdések, időpontok, piszkozat, piszkozat-hash) | `prepare_interview` | felülírás |
| `approval` | `ApprovalDecision \| None` | `approve_and_send` | felülírás |
| `sent` | `SendReceipt \| None` | `approve_and_send` | felülírás |
| `answer` | `Answer` (magyar szöveg, szakaszok, ellenőrzött hivatkozások, eldobott hivatkozások) | `compose_answer` | felülírás |
| `status` | `Literal["done", "no_result", "needs_input", "unavailable", "rejected"]` | `compose_answer` | felülírás |
| `trace` | `list[TraceEvent]` (csomópont, kezdet, vég, LLM-hívások, prompt- és kimeneti tokenek, modell) | minden csomópont | hozzáfűzés (`operator.add`) |
| `rag_traces` | `list[RagTrace]` (lekérdezések, kísérletek, találatok pontszámmal, ítélet) | `resolve_occupation`, `assess_candidate` | hozzáfűzés |
| `errors` | `list[ErrorEvent]` (kód, csomópont, üzenet, `fatal`) | bármely csomópont | hozzáfűzés |

A jelöltenkénti ág bemenete nem a teljes állapot, hanem egy `CandidateTask` (`cv_id`, maszkolt
CV-szöveg, `OccupationRef | None`, mód: `skills_only` vagy `match`). A kimenet:

`CandidateAssessment`: `cv_id`, `alias` („A jelölt”, „B jelölt”…), `status` (`ok` /
`unreadable` / `llm_error`), `mentions` (a kinyert említések bizonyítékkal és
`evidence_verified` jelzővel), `normalised` (említés → ESCO-készség URI-jelöltek koszinusszal;
állapot: `exact`, azaz pontos címkeegyezés, vagy `needs_confirmation`, azaz emberi megerősítésre
vár), `unmatched` (az `insufficient` ítéletű említések), `gap: SkillGapResult | None`,
`injection_flags`. A `gap` csak az `exact` és az ember által megerősített URI-kból számol
(ADR-006, STATUS Q32); a megerősítés menete nyitott pont (20. fejezet).

Nyers személyes adat (név, e-mail, telefonszám, születési dátum) **soha nem kerül az állapotba**,
így a checkpointokba sem. A nyers CV az API CV-tárában marad (14. fejezet).

### 5.2 RAG-állapot (`RagState`)

| Mező | Típus | Író | Reducer |
|---|---|---|---|
| `query` | `str` | bemenet | – |
| `kind` | `Literal["occupation", "skill"]` | bemenet | – |
| `filter_uris` | `list[str] \| None` (például a foglalkozás készségei) | bemenet | – |
| `max_attempts` | `int` (foglalkozás: 2, készség: 1) | bemenet | – |
| `current_query` | `QueryVariants` (`raw`, `hu`, `en`) | `formulate_query` | felülírás |
| `queries_tried` | `list[QueryVariants]` | `formulate_query` | hozzáfűzés |
| `attempts` | `int` | `hybrid_retrieve` | felülírás |
| `candidates` | `list[Hit]` (fúzionált lista, top-k; találatonként `uri`, `rrf_score`, `dense_cos`, a három lista rangja) | `hybrid_retrieve` | felülírás |
| `degraded` | `bool` (a sűrű lista nem volt elérhető) | `hybrid_retrieve` | felülírás |
| `verdict` | `Literal["exact", "ambiguous", "insufficient"]` | `grade` | felülírás |
| `result` | `RagResult` (ítélet, legfeljebb 5 találat URI-val, címkével, koszinusszal, nyelvjelzővel; `exact` esetén az egyező címke is) | `grade` | felülírás |
| `trace` | `list[TraceEvent]` | minden csomópont | hozzáfűzés |

## 6. A RAG-algráf

### 6.1 Szerkezet

Javító (Corrective RAG) szerkezet: keresés, minősítés, és ha nincs megbízható egyezés,
újrafogalmazás és újrapróbálás, korláttal. Külön lefordított gráf, saját tesztekkel; a fő gráf két
csomópontja hívja, egyetlen függvényen keresztül (`search_esco(query, kind, filter_uris) ->
RagResult`). Három csomópontból áll; a korábban tervezett `rerank` csomópont az R1 mérés után
kimaradt (ADR-009).

```mermaid
flowchart TD
  S([START]) --> formulate_query
  formulate_query --> hybrid_retrieve
  hybrid_retrieve --> grade
  grade -->|exact vagy ambiguous| E([END])
  grade -->|insufficient és attempts < max_attempts| formulate_query
  grade -->|insufficient és attempts = max_attempts| E
```

| Csomópont | Feladat | LLM |
|---|---|---|
| `formulate_query` | Első kísérletnél determinisztikus: kisbetűsítés, írásjelek, a `plan` által kinyert kulcskifejezések (készségnél a kinyerés `hu_term` és `en_term` alakja). Újrapróbálásnál az LLM magyar és angol kulcsszavas változatot ír (`{"terms_hu": [...], "terms_en": [...]}`), megkapva a sikertelen találatok címkéit is, hogy ne ugyanazt keresse. | 0 az első, 1 minden további kísérletnél |
| `hybrid_retrieve` | Három lista, mindegyik top-100: BM25 a magyar címkéken és leíráson (Snowball `hungarian` szótövezés), BM25 az angol címkéken (`english` szótövezés), és sűrű keresés az `intfloat/multilingual-e5-small` fp32 beágyazással (`query: ` előtag) a Qdrantban, **pontos** koszinusz-kereséssel (`exact=True`, ADR-004). Fúzió: fajtánként **súlyozott RRF** (`Σ w / (k + rang)`, állandók lent). Ha `filter_uris` adott, mindhárom lista csak ezen belül keres. Minden találat mellé a sűrű koszinusz is bekerül; ha a találat nincs a sűrű top-100-ban, a tárolt vektorából számoljuk. | 0 |
| `grade` | **Determinisztikus** ítélet, sorrendben: (1) `exact`, ha a lekérdezés pontos címkeegyezés (lent); (2) `insufficient`, ha a fúzionált első találat sűrű koszinusza `< tau_low`; (3) egyébként `ambiguous`, a fúzionált lista első 3–5 jelöltjével emberi megerősítésre. Pontszám alapú „biztos” sáv nincs (ADR-006, STATUS Q31, Q32). | 0 (az ablációs „LLM-grader” módban 1) |

Az újrapróbálások számát a `max_attempts` korlátozza, a hurok megállását teszt bizonyítja (S2-ben
ellenőriztük a mintát).

**Állandók.** A konfigurációban vannak, forrásként az R1-gyel; az F4 értékelő készletén **soha
nem illesztjük újra őket** (STATUS Q25). Változtatás csak új fejlesztői illesztéssel és
ADR-módosítással.

| Állandó | Foglalkozás | Készség | Forrás |
|---|---:|---:|---|
| Fúziós súly: BM25-hu / BM25-en / sűrű | 0,1 / 0,1 / 1 | 0,5 / 0,5 / 1 | R1 fejlesztői fél (`spikes/reranker/results.json` → `fitted_fusion_deployed`); ADR-004 |
| RRF `k` | 20 | 20 | ugyanott |
| Listamélység fúzió előtt | 100 | 100 | E1/R1 protokoll |
| `tau_low` (e5-small fp32 koszinusz) | 0,856 | 0,851 | R1 → `thresholds.dense_cos.*.fit_on_dev.tau_low`, 3 tizedesre kerekítve; ADR-006 |
| `max_attempts` | 2 | 1 | ADR-006 |
| Felajánlott jelöltek (`ambiguous`) | 3–5 | 3–5 | STATUS Q31; az alapérték nyitott pont (20. fejezet) |

A `tau_low` csak az e5-small **fp32** koszinuszára érvényes; a qint8 változathoz vagy más
modellhez saját illesztés kell (ADR-008).

**Pontos címkeegyezés (`exact`).** A katalógus normalizált címke-indexe (Unicode NFC, kisbetű,
összevont szóközök, levágott szélső írásjelek) a fajta minden magyar és angol, elsődleges és
alternatív címkéjét tartalmazza. A `grade` a lekérdezés normalizált változatait (`raw`, `hu`, `en`)
veti össze vele. `exact` csak akkor, ha az egyező változatok **pontosan egy** fogalomra mutatnak
(és `filter_uris` esetén az a szűrt halmazban van); ha egy címke több fogalomé, vagy a változatok
más-más fogalomra mutatnak, az ítélet `ambiguous`. Az egyező fogalom az eredmény első helyére
kerül, mögötte a fúzionált lista, hogy a felület az alternatívákat is mutathassa. Foglalkozásnál
a lekérdezés a `plan` kimenete; hogy a `plan` külön, rövid munkakörnevet is kinyerjen-e, amelyre a
pontos egyezés egy álláshirdetésnél is működhet, nyitott pont (20. fejezet).

### 6.2 Miért így

Minden szám az E1 vagy az R1 mérésből: i7-1165G7, 4 mag / 8 szál, 16 GB, Windows 11, Docker
nélkül, `onnxruntime` 1.32.0; a minőség bootstrap 95%-os intervallummal, az R1-ben a félretett
félen (foglalkozás 180, készség 100 lekérdezés).

- **Hibrid keresés, súlyozott fúzióval.** Az S1 szerint a magyar készségeknek csak 14,7%-ának
  van magyar szinonimája, az angolnak mindegyiknek, és a magyar önéletrajzokban gyakoriak az
  angol szakkifejezések. A sűrű keresés messze jobb a lexikainál (E1, e5-small
  vs. `bm25_hu`, hit@5: foglalkozás +34,3 [+28,7; +39,7], készség +24,0 [+15,3; +32,7] pont), de
  a megnevezett eszközöket és rövidítéseket (`Python`, `Scrum`, `HACCP`) a BM25 találja meg az
  1–2. helyen, ahol a sűrű keresés a 17–77. helyre teszi őket. Az angol BM25 a fúzióban +6 pontot
  ad a CV-kifejezéseken, a magyar szótövezés +6,0 [0,0; +12,0] pontot a készségeken (E1). A fix
  1:1:1 fúzió viszont a gyenge lexikai listákkal leszavazta az erős sűrűt; az illesztett súlyok ezt
  javítják: hit@5 +13,9 [+8,3; +20,0] (foglalkozás) és +7,0 [+2,0; +12,0] (készség) pont az
  1:1-hez képest (R1). A csak sűrűhöz képest a fúzió hit@5-ben +1,7 / +2,0 pont, foglalkozásnál
  viszont hit@1-ben −3,9 [−7,2; −0,6]: ez elfogadható, mert foglalkozást a felhasználó mindig a
  jelöltlistából erősít meg (STATUS Q34).
- **Minősítés a koszinuszon, nem az RRF-pontszámon.** A rangalapú RRF-pontszám a listák
  egyetértését méri, nem a relevanciát: az R1-ben a lekérdezések 0%-át küldte `insufficient`-be. A
  sűrű koszinusz működő vágást ad: készségnél a 0,851 alatti lekérdezéseknél az arany 21%-ban van a
  top-5-ben, felette 80%-ban; foglalkozásnál (0,856) 50% vs. 80%, gyengébben. A fordított félen
  illesztett érték 0,856 és 0,853: a küszöb stabil.
- **Nincs pontszám alapú „biztos” sáv.** Az előre rögzített 90%-os pontosságú sáv egyetlen
  pontszámnál sem vihető át a félretett félre; ahol sáv volna, ott ≈ 80% a pontosság (készség:
  81,8% [64,3; 95,7]), foglalkozásnál a fejlesztői félen nincs is megvalósítható sáv. Az alapvonal
  („minden első találatot elfogadunk”) 50,6% (foglalkozás) és 49,0% (készség). Ezért automatikus
  elfogadás csak determinisztikus pontos címkeegyezésnél van (STATUS Q31, Q32).
- **A zárt hibázás ára mérhető.** A félretett félen a foglalkozás-lekérdezések 14,4%-a, a
  készség-lekérdezések 19,0%-a kerül `insufficient`-be; ezeknek 50,0%-ánál, illetve 21,1%-ánál a
  helyes válasz a top-5-ben lett volna. Foglalkozásnál ilyenkor egy LLM-es újrafogalmazás jön, és
  ha az sem segít, őszinte „nem találtam megbízható ESCO-egyezést” válasz, átfogalmazási tippel.
  A CV-stílusú kifejezéseken a vágás aránya nagyobb (40% és 24% a két CV-készleten); az M1
  CV-mondatokon, szűrt keresésben újramér.
- **Determinisztikus minősítés LLM helyett.** A klasszikus Corrective RAG LLM-mel minősít. CPU-n ez
  kísérletenként 10–30 másodpercet adna, és egy kis modell ítélete kevésbé megbízható, mint egy
  kalibrált küszöb. A „modell javasol, kód dönt” elv szerint a küszöbös minősítés az
  alapértelmezés; az LLM-grader ablációként fut a 15. fejezet szerint.
- **Nincs reranker** (ADR-009). Az mMiniLM qint8 elég gyors (0,75 s p50 egy álláshirdetésre), de a
  hit@1 nem javul (−1,1 [−7,8; +6,1] pont); a bge-reranker-v2-m3 a 1,5 s-os korlát 6–10-szerese. A
  helyes válasz a foglalkozás-lekérdezések 86,1%-ában van a top-30-ban, a készség-lekérdezések
  77,0%-ában a top-10-ben: ez a plafon a visszakeresés, nem a sorrend hibája.
- **Két üzemmód.** Foglalkozás-keresésnél egy újrapróbálás megengedett (legfeljebb +1 LLM-hívás).
  Készség-normalizálásnál nincs újrapróbálás: egy önéletrajzban 10–25 említés van, ennyi
  LLM-hívás percekig tartana. Helyette a CV-kinyerő hívás eleve megadja minden említés magyar és
  angol alapalakját (`hu_term`, `en_term`), és ezzel keresünk.
- **Szűrt keresés illesztéskor.** Egy foglalkozásnak átlagosan kb. 43 kapcsolt készsége van (S1).
  Illesztési módban (`cv_match`, `interview_prep`) a készség-normalizálás csak a célfoglalkozás
  készségei között keres: ez gyorsabb, pontosabb, és a hiányszámításhoz pontosan ez kell.
  `cv_skills` módban a teljes készségkatalógusban keresünk. A súlyokat és a küszöböt szűretlen
  keresésen illesztettük; a szűrt esetet az M1 méri.
- **Csak a pontos egyezés és az emberi megerősítés számít.** A lefedettségbe az `exact` és a
  felhasználó által megerősített normalizálás számít; az `ambiguous` találatot a felület
  „megerősítésre vár” jelzéssel, a CV-beli bizonyítékkal mutatja. Ez a megerősítés előtt
  alulbecsüli a lefedettséget, de nem állít a jelöltről olyat, amit nem tudunk alátámasztani. Hogy
  a megerősítésre váró készségek hogyan jelenjenek meg a hiánylistában, nyitott pont (20.
  fejezet).
- **Költség.** Egy lekérdezés teljes visszakeresése (BM25 hu+en, lekérdezés-beágyazás, sűrű
  keresés, fúzió) 10,3 / 16,6 ms p50 / p95 4 szálon (E1, 450 lekérdezés); ezt a
  lekérdezés-beágyazás (9,5 / 15,9 ms) uralja. Az LLM-hívásokhoz képest elhanyagolható.

### 6.3 Dokumentumok és metaadatok

Egy ESCO-fogalom egy dokumentum (az `esco-data` skill szabálya), mindhárom indexben (E1 1.2):

| Index | Szöveg | Megjegyzés |
|---|---|---|
| Sűrű (`labels_desc`) | `passage: ` + magyar elsődleges címke; magyar alternatív címkék; magyar leírás, majd angol elsődleges címke; angol alternatív címkék (`; `-vel fűzve) | csonkolás 512 tokennél (16 978-ból 2 dokumentum, hosszú angol szinonimalistával); a leírás a `labels`-hez képest +8,3 / +7,3 pont hit@5 (E1) |
| BM25-hu | magyar címkék + magyar leírás | Snowball `hungarian`; a csak címkés változat nem különbözött szignifikánsan |
| BM25-en | angol elsődleges + alternatív címkék | Snowball `english`; az angol leírással bővítve sem javult érdemben (hit@5 4,0% / 8,7% vs. 3,7% / 7,3%) |

A készség típusa (`skill` / `knowledge`) és a kapcsolatok metaadatok, nem keresendő szöveg. A
Qdrant-pont: azonosító = `uuid5(uri)`, 384 dimenziós vektor, koszinusz-távolság; payload: `uri`,
`kind`, `preferred_label`, `lang`, `isco_code` (foglalkozásnál), `skill_type`, `release`,
`content_hash`. A kapcsolatok (kötelező/opcionális) és a pontos egyezéshez használt címke-index a
katalógusban vannak.

## 7. Eszközök és szerződéseik

Az eszközök típusos Python-függvények Pydantic bemenettel és kimenettel, LangChain-eszközként is
regisztrálva, de **a csomópontok hívják őket**, nem a modell natív tool callinggal (ADR-002).
Mindegyik tiszta függvény vagy egy befecskendezett tárolón dolgozik, így egységtesztelhető.

| Eszköz | Típus | Bemenet | Kimenet | Hibák |
|---|---|---|---|---|
| `search_esco` | visszakeresés (a RAG-algráf) | `query: str`, `kind`, `filter_uris: list[str] \| None` | `RagResult` | nincs index → `ToolUnavailable` |
| `esco_lookup` | katalógus-lekérdezés | `uri: str` | `OccupationRecord` vagy `SkillRecord` (címkék, leírás, kötelező/opcionális készségek) | ismeretlen URI → `UnknownUri` |
| `skill_gap` | **számítás** | `occupation_uri`, `cv_skill_uris: set[str]` | `SkillGapResult`: `essential_matched`, `essential_missing`, `optional_matched`, `optional_missing`, `essential_coverage`, `optional_coverage` (0–1, 3 tizedes), `extra_skills` | ismeretlen foglalkozás → `UnknownUri`; ismeretlen készség-URI-k kihagyva és listázva |
| `find_interview_slots` | **számítás** | interjúztatók foglaltsága, munkaidő (08:00–17:00, Europe/Budapest), időtartam (alap 60 perc), puffer (15 perc), időablak, jelölti megkötés (pl. kedd délután), magyar munkaszüneti napok | legfeljebb 3 `Slot` (kezdet, vég, résztvevők), kezdés szerint rendezve | nincs közös idő → üres lista (nem hiba) |
| `extract_cv_text` | átalakítás | PDF (≤ 2 MB, ≤ 5 oldal) vagy szöveg | nyers szöveg + oldalszám | titkosított, kép alapú, túl nagy → `UnreadableDocument` |
| `draft_invitation` | **sablon** | jelölt-alias, foglalkozás neve, időpont, interjúztatók, helyszín/online | `InvitationDraft` (`draft_id`, tárgy, törzs, címzett-helyőrző, `draft_hash`) | – |
| `send_invitation` | **mellékhatás** (mock outbox) | `draft_id`, `draft_hash`, `ApprovalDecision` | `SendReceipt` (időbélyeg, outbox-azonosító) | nincs jóváhagyás vagy eltérő hash → `ApprovalRequired`; ismételt hívás ugyanazzal a hash-sel → az első nyugtát adja vissza |

A `skill_gap` a rangsorolást nem súlyozott pontszámmal, hanem lexikografikus rendezéssel végzi
(kötelező lefedettség, opcionális lefedettség, `cv_id`), hogy ne kelljen önkényes súlyokat
magyarázni. A meghívó-piszkozatot nem az LLM írja: egy hivatalos levélben nincs helye kitalált
részletnek, és a sablon nulla LLM-hívás. A `send_invitation` a címzett valódi adatait csak a
küldés pillanatában, a CV-tárból oldja fel; az LLM ezeket soha nem látja.

## 8. Az LLM-réteg

- **Egy interfész, több háttér** (`local-llm` skill): `generate_structured(prompt, schema)` és
  `generate_text(prompt)`, háttér: `ollama` (valódi) és `mock` (determinisztikus, tesztenként
  szkriptelt). A `mock` csak teszt, demó és terheléses alapmérés módban indulhat, és a felület
  ilyenkor jól látható „MOCK” jelzést mutat.
- **Strukturált kimenet** az Ollama `format` mezőjében átadott JSON-sémával, Pydantic
  validációval, legfeljebb egy javítási kísérlettel (ADR-002).
- **Determinizmus:** `temperature=0`, rögzített `seed`, `num_ctx=4096`, gondolkodó modelleknél
  `think=false`. Minden futás rögzíti a modell címkéjét és teljes digestjét.
- **Promptok** verziózott fájlokban (`prompts/<név>.v1.md`); a kimeneti nyelvet a prompt
  kimondja. Az állandó rész (rendszerutasítás, séma) mindig elöl áll, a változó rész a végén, hogy
  az Ollama előtag-gyorsítótára a prefill egy részét megspórolja (L2 méri, mennyit).
- **Nem megbízható szöveg címkézve** kerül a promptba (`<cv>…</cv>`, `<job_text>…</job_text>`),
  azzal az utasítással, hogy adatként kezelje. Ez nem garancia, csak kockázatcsökkentés; a
  garanciát a 14.2 fejezet szerinti kódellenőrzések adják.

| Prompt | Csomópont | Kimenet | Becsült prompt-tokenek | Kimeneti korlát (`num_predict`) |
|---|---|---|---:|---:|
| `plan.v1` | `plan` | `Plan` JSON | ~550 | 120 |
| `rewrite_query.v1` | RAG `formulate_query` | `{"terms_hu", "terms_en"}` | ~250 | 80 |
| `extract_skills.v1` | `assess_candidate` | `{"skills": [{mention, evidence, hu_term, en_term}]}` | ~1 500 (ebből a CV ~900–1 300) | 400 |
| `interview_questions.v1` | `prepare_interview` | `{"questions": [{skill_uri, question}]}` | ~450 | 300 |
| `summary.v1` | `compose_answer` | rövid magyar szöveg `[n]` hivatkozásokkal | ~500 | 160 |
| `repair_json.v1` | bármely strukturált hívás után | ugyanaz a séma | eredeti + ~100 | eredeti korlát |

A tokenszámok becslések; az L1/L2 futás valós `prompt_eval_count` értékeivel felülírjuk őket.

## 9. LLM-hívások útvonalanként

CPU-n a késleltetést szinte teljesen az LLM-hívások száma és mérete határozza meg, ezért minden
útvonalra rögzítjük. „Alap” a boldog út; „max” minden javítási és újrapróbálási lehetőséggel.

| Útvonal | Alap | Max | Megjegyzés |
|---|---:|---:|---|
| Elutasított bemenet | 0 | 0 | sablonos válasz |
| `out_of_scope` | 1 | 2 | `plan` (+javítás); a válasz sablon |
| `job_profile`, pontos címkeegyezéssel | 2 | 5 | `plan`, `summary`; max: +javítás, +újrafogalmazás, +annak javítása |
| `job_profile`, visszakérdezéssel (a szokásos eset, STATUS Q31) | 2 | 5 | a jelöltlista LLM nélkül készül; a folytatás nem futtatja újra a `plan`-t (checkpoint) |
| `cv_skills`, N CV | N + 2 | 2N + 3 | jelöltenként egy kinyerés |
| `cv_match`, N CV | N + 2 | 2N + 5 | készség-normalizálás LLM nélkül |
| `interview_prep`, 1 CV | 4 | 9 | `plan`, kinyerés, kérdések, `summary`; a piszkozat sablon |
| `interview_prep`, CV nélkül | 3 | 7 | a foglalkozás kötelező készségeire kérdez |
| Gomb általi szándék (`intent_hint`) | −1 | −2 | a `plan` LLM nélkül fut |
| LLM-grader abláció | +1 / RAG-kísérlet | | csak foglalkozás-keresésnél |
| LLM nem elérhető | 0 | 0 | sablonos „átmenetileg nem elérhető” válasz |

Nem LLM-munka kérésenként: `job_profile` 1–2 lekérdezés-beágyazás; `cv_match` N CV-vel, CV-nként
kb. 15 említéssel kb. 15·N beágyazás (CV-nként kötegelve). Reranker-pár nincs (ADR-009). Egy
lekérdezés teljes visszakeresése 10,3 / 16,6 ms p50 / p95 4 szálon (E1, referenciagép, Docker
nélkül), így egy háromjelöltes illesztés visszakeresése becslés szerint kb. 45 × 10 ms ≈ 0,5 s: az
LLM-hívások mellett elhanyagolható.

**Előzetes késleltetés-becslés** (csak tájékoztató, a mért értékek a 2. részben jönnek). A képlet
a 16.3 fejezetben van. Feltételezett referenciasebesség egy 4B q4 modellre: prefill 40 token/s,
decode 9 token/s.

| Útvonal | Becsült idő | Legnagyobb tétel |
|---|---:|---|
| `out_of_scope` | ~23 s | `plan` |
| `job_profile` | ~50 s | `plan` + `summary` |
| `cv_skills`, 1 CV | ~2 perc | CV-kinyerés (~70 s) |
| `cv_match`, 3 CV | ~4,5 perc | 3 × CV-kinyerés (egy Ollama-példány sorba állítja őket) |
| `interview_prep`, 1 CV | ~2,7 perc | CV-kinyerés + kérdések |

Ebből két következtetés már most látszik. A **fő szűk keresztmetszet várhatóan a CV-kinyerés**
(hosszú prompt, hosszú JSON-kimenet), ezért a kinyerés eredményét a maszkolt CV hash-e, a
promptverzió és a modelldigest szerint gyorsítótárazzuk: ugyanarra a CV-re a második kérés
(például illesztés után interjú-előkészítés) nem hív LLM-et. A **párhuzamos jelöltértékelés** a
gráfban valódi, de CPU-n egyetlen Ollama-példánynál a hívások sorba állnak; a nyereséget a
dekódolás kötegelése adhatja (`OLLAMA_NUM_PARALLEL=2`), ezt az L2 méri.

## 10. Adatbetöltés

### 10.1 Forrás és verzió

ESCO **v1.2.1** (a legfrissebb kiadás, 2025. december; S1). Minden kérés
`selectedVersion=v1.2.1` paraméterrel megy: verzió nélkül az API egy régebbi korpuszt ad (2 942
foglalkozás 3 039 helyett). A választás indoklása és a letöltési lehetőségek összevetése az
ADR-003-ban van.

### 10.2 Lépések

A betöltés egy parancs (`poe ingest`), és szakaszokra bomlik. Minden szakasz idempotens, a
kimenetét verzió és tartalom-hash azonosítja, így egy megszakadt futás folytatható, és egy új
kiadás vagy egy új nyelv csak a megváltozott rekordokat dolgozza fel újra.

1. **Letöltés** (`fetch`): a `/search` végponttal felsoroljuk az összes foglalkozás- és
   készség-URI-t (35 kérés), majd fogalmanként lekérjük a teljes erőforrást (16 978 kérés,
   legfeljebb 6 párhuzamosan, újrapróbálással; S1 alapján kb. 41 perc). Ellenőrzés: az egyedi
   URI-k száma egyezik az API által jelentett összeggel (S1: a `/search` `offset`-je oldalszám,
   nem elemsorszám, és ez csendben hiányos listát adhat). Kimenet:
   `data/raw/esco/v1.2.1/*.jsonl.gz` és egy manifest (kiadás, dátum, kérésszám, fájlonkénti
   SHA-256).
2. **Normalizálás** (`normalise`): csak a `hu` és `en` mezők és a metaadatok maradnak. A
   Pydantic-rekordok: `Occupation` (URI, ISCO-kód, nevek, alternatív nevek, leírás nyelvenként,
   kötelező és opcionális készség-URI-k), `Skill` (URI, típus, újrahasznosítási szint, nevek,
   leírás). Ha valamely mező magyarul hiányzik, az angol kerül a helyére `lang=en` jelöléssel,
   soha nem csendben. A kétszer (kötelezőként és opcionálisként is) felsorolt kapcsolatnál a
   kötelező nyer.
3. **Ellenőrzés** (`verify`): darabszámok (3 039 / 13 939), hivatkozási integritás (minden
   kapcsolt készség-URI létezik), nyelvi lefedettségi táblázat (S1 számaival összevetve).
   Eltérésnél a betöltés hibával áll le.
4. **Snapshot**: a normalizált `hu`+`en` részhalmaz egy tömörített JSONL-fájlba
   (`data/snapshot/esco-v1.2.1-hu-en.jsonl.gz`) manifesttel. Az alkalmazás és a bíráló ebből
   indul, nem a 40 perces letöltésből (a snapshot a repóba kerül, 8,1 MB gzip; STATUS Q7).
5. **Katalógus**: `data/index/catalogue.sqlite` (fogalmak, címkék, kapcsolatok), csak olvasható
   az API számára. Az URI-validálás és a `skill_gap` ebből dolgozik.
6. **Lexikai index**: két BM25-index (`bm25s`, PyStemmer `hungarian` és `english`; a mezőket a
   6.3 adja), fájlba mentve. Építése mindkét fajtára együtt legfeljebb 1,4 s változatonként (E1).
7. **Sűrű index**: `labels_desc` dokumentumok (6.3) beágyazása az `intfloat/multilingual-e5-small`
   fp32 modellel (ADR-008; a modellfájl SHA-256-ját betöltés előtt ellenőrizzük), **8 szálon**
   (STATUS Q26: a betöltés egyedül fut), 32-es, hossz szerint rendezett kötegekben. Qdrant-gyűjtemény
   `esco_v1_2_1__<modell>-<revízió>-<pontosság>-<dokumentum>` néven (például
   `esco_v1_2_1__e5small-614241f6-fp32-labels_desc`), 384 dimenzió, koszinusz, pont-azonosító =
   `uuid5(uri)`, payload = metaadatok. Upsert csak megváltozott `content_hash` esetén. Mért költség
   (E1, referenciagép, Docker nélkül): a teljes, 16 978 dokumentumos építés 8 szálon becslés
   szerint 8,1 perc (4 szálon 15,0 perc becsült, 11,8 perc valós a benchmark-dokumentumokon), a
   folyamat csúcsmemóriája kb. 1,7 GB. Ez a 15 perces korlát alatt van, ezért előre számolt
   vektorokat nem szállítunk (STATUS Q16 tartalékútja nem kell). A konténeren belüli sebességet
   a `calibrate` méri.
8. **Jelentés**: darabszámok, idők, lefedettség, a gyűjtemény neve, a beágyazó modell
   azonosítója a manifestben.

A „skálázható adatintegráció” itt azt jelenti, hogy a forrás cserélhető (`Source` protokoll:
API, snapshot, később az ESCO hivatalos CSV-csomagja), a szakaszok függetlenül futtathatók és
gyorsítótárazhatók, és egy új ESCO-kiadás vagy nyelv hozzáadása csak konfiguráció.

## 11. API és felhasználói felület

### 11.1 API (FastAPI)

| Végpont | Leírás |
|---|---|
| `POST /v1/sessions` | Új munkamenet; visszaadja a `session_id`-t. |
| `DELETE /v1/sessions/{id}` | Törli a munkamenetet, a feltöltött CV-ket, a checkpointokat. |
| `POST /v1/sessions/{id}/cvs` | CV feltöltése (PDF vagy szöveg). Visszaad: `cv_id`, alias, oldalszám. |
| `POST /v1/sessions/{id}/messages` | Új üzenet; **SSE-folyamot** ad vissza (lásd lent). |
| `POST /v1/runs/{thread_id}/resume` | Megszakított futás folytatása (`clarify` vagy `approval` érték, validálva). SSE. |
| `GET /v1/runs/{thread_id}` | Futás állapota és teljes nyomkövetése (a terheléses teszt és az értékelés is ezt olvassa). |
| `GET /v1/esco/{kind}?uri=` | Katalógus-lekérdezés a hivatkozások megjelenítéséhez. |
| `GET /v1/outbox` | A „kiküldött” meghívók (mock). |
| `GET /health`, `GET /ready` | Élő-e; kész-e (katalógus betöltve, index elérhető, modell elérhető, digest egyezik). |

SSE-események: `node_start`, `node_end` (időtartam, LLM-hívások, tokenek), `rag` (lekérdezések,
találatok pontszámmal, ítélet), `candidate` (egy jelölt eredménye, amint elkészül), `interrupt`
(típus és payload), `final` (válasz, hivatkozások, állapot), `error` (kód, üzenet). A gráf
`astream`-mel fut `updates` és `custom` módban, `subgraphs=True` mellett, hogy a RAG-algráf
lépései is látszanak (S2: az algráf a hívó csomópont névterében jelenik meg).

### 11.2 Felület (Streamlit)

- **Csevegés** a fő sávban, magyarul.
- **Oldalsáv:** CV-feltöltés (és a beépített szintetikus minták közül választás), interjúztatói
  naptár kiválasztása, a futó modell és a hardverprofil kiírása, gyorsgombok a négy használati
  esetre (ezek `intent_hint`-et küldenek).
- **„Az ágens lépései” panel:** a csomópontok sorrendje élőben, időtartammal, LLM-hívásokkal és
  tokenekkel; a `Send`-ágak jelöltenként.
- **„RAG eredmény” panel:** a kipróbált lekérdezések, a találatok (név, URI, rang, koszinusz-
  hasonlóság „hasonlóság, nem valószínűség” felirattal, nyelv), az ítélet (pontos egyezés /
  megerősítésre vár / nincs megbízható egyezés) és az újrapróbálások száma.
- **Megszakítások:** visszakérdezésnél választógombok a 3–5 jelölttel és az „egyik sem”
  lehetőséggel, jóváhagyásnál a piszkozat szerkeszthető szövege és „Jóváhagyom és elküldöm” /
  „Elutasítom” gombok. A foglalkozás-megerősítés részletei (mit mutat egy jelöltről, módosítható-e
  egy pontos egyezés) és a készség-megerősítés menete nyitott pont (20. fejezet).
- **Lábléc:** „Ez a szolgáltatás az Európai Bizottság ESCO osztályozását használja. Az adatok a
  v1.2.1 kiadás magyar és angol nyelvű, átalakított részhalmazai.” (az ESCO felhasználási
  feltételei szerint), és a döntéstámogató jelleg kiírása.

## 12. Docker-topológia és hardverprofilok

### 12.1 Szolgáltatások

| Szolgáltatás | Kép | Szerep | Kötet | Port (csak `127.0.0.1`) |
|---|---|---|---|---|
| `ollama` | `ollama/ollama:0.40.21` (digesttel rögzítve) | LLM, CPU | `ollama-models` | belső |
| `ollama-init` | ugyanaz | egyszer fut: letölti a modellt, és **ellenőrzi a digestet**; eltérésnél hibával áll le | `ollama-models` | – |
| `qdrant` | `qdrant/qdrant:v1.20.3` | vektortár | `qdrant-data` | belső |
| `ingest` | saját kép, `api` cél | egyszer fut (`setup` profil): snapshotból vagy API-ból építi az indexeket; a beágyazás 8 szálon (Q26), CPU-korlát nélkül | `./data` | – |
| `api` | saját kép, `api` cél (`python:3.12-slim` alapon) | FastAPI + LangGraph + BM25 + beágyazó (e5-small fp32, ONNX, lekérdezéskor 4 szál) | `./data` (csak olvasás), `app-state` (checkpointok, CV-tár, outbox) | 8000 |
| `ui` | saját kép, `ui` cél | Streamlit | – | 8501 |

Egy többlépcsős `Dockerfile` két céllal (`api`, `ui`); az `ui` kép nem tartalmaz ML-függőséget.
A torch-ot szándékosan kerüljük (a kép mérete és a hidegindítás miatt): a beágyazás ONNX
Runtime-mal fut (ADR-008). Reranker-modell nincs a képben (ADR-009). A beágyazó modellfájl
(470 MB + 17 MB tokenizer, rögzített revízió és SHA-256) helye nyitott pont: a képbe sütve vagy
a `setup` lépésben a `./data` kötetre letöltve (20. fejezet).

Kiegészítő compose-fájlok:

- `compose.mock.yaml`: Ollama nélkül, `LLM_BACKEND=mock`, `APP_MODE=loadtest`; a CI és a
  terheléses alapmérés ezt használja.
- `compose.host-ollama.yaml`: a gépen natívan futó Ollamát használja
  (`host.docker.internal:11434`), ha a Docker memóriakorlátja szűk.
- `compose.gpu.yaml`: NVIDIA GPU-foglalás az `ollama` szolgáltatásnak. **Nem teszteltük** (nincs
  GPU a referenciagépen); a README így is jelöli.

Egészség-ellenőrzés: az `api` csak akkor indul, ha a `qdrant` egészséges és az `ollama-init`
sikeresen lefutott (mock módban az Ollama-függés kimarad); az `ui` az `api` `/ready` végpontjára
vár.

### 12.2 Erőforrás-költségvetés (referenciagép)

A Docker Desktop WSL2-virtuális gépe alapból a RAM felét (8 GB) kapja. Becslés: modell
~3,3 GB + KV-gyorsítótár (`num_ctx` 4096, 1–2 szál) ~0,5 GB + Qdrant ~0,2 GB + API ~1,2 GB + UI
~0,2 GB ≈ 5,4 GB. Az API-tételből a beágyazó mért: 0,88 GB RSS betöltés után és 1,13 GB csúcs
lekérdezéskor (E1, e5-small fp32, Windows, Docker nélkül); a többi becslés. Reranker nincs
(ADR-009). Az egyszer futó `ingest` csúcsa kb. 1,7 GB (E1), de az LLM-mel nem egyszerre fut. A
`.wslconfig`-ban `memory=10GB` (STATUS Q8); a korlátot minden mérés rögzíti. Lemez: a C:
meghajtón kb. 26 GB szabad; a költségvetés a [spikes/README.md](../spikes/README.md)-ben van.

### 12.3 Hardverprofilok (`HW_PROFILE`)

| Beállítás | `low` (8 GB RAM, 2–4 mag) | `default` (referenciagép) | `high` (8+ mag vagy GPU) |
|---|---|---|---|
| LLM | a nyertes 2B testvére (pl. `qwen3.5:2b-q4_K_M`) | az ADR-007 nyertese (4B, q4_K_M) | a nyertes q8_0 vagy 9B változata |
| `num_ctx` | 3072 | 4096 | 8192 |
| `num_thread` | fizikai magok | 4 | fizikai magok |
| `OLLAMA_NUM_PARALLEL` | 1 | az L2 mérés szerint (1 vagy 2) | 4 |
| Beágyazó | e5-small fp32 | e5-small fp32 | e5-small fp32 |
| LLM-időkorlát hívásonként | 300 s | 150 s | 60 s |

A profil csak alapértékeket ad; minden érték környezeti változóval felülírható, és minden futás
a ténylegesen használt értékeket rögzíti. Reranker egyik profilban sincs (ADR-009). A beágyazó
szálszáma a referenciagépen betöltéskor 8, lekérdezéskor 4 (STATUS Q26), környezeti változóval
állítható. A qint8 beágyazó csak opció, VNNI-ellenőrzés mögött (STATUS Q26): induláskor a kód
ellenőrzi a CPU VNNI-képességét, és ha hiányzik, nem indul el qint8-cal (zárt hibázás, nincs
csendes visszaállás). A qint8-hoz saját gyűjtemény és saját, R1-ből illesztett `tau_low` kell;
amíg ez nincs meg, az opció nem kapcsolható be (20. fejezet).

## 13. Hibakezelés és zárt hibázás

| Helyzet | Viselkedés |
|---|---|
| Az LLM nem érhető el vagy időtúllépés | A csomópont `fatal` hibát ír; a router a `compose_answer`-be visz, amely **LLM nélkül**, sablonból mondja: „A nyelvi modell átmenetileg nem elérhető, kérlek próbáld újra később.” Mock-háttérre nincs automatikus átállás. |
| Érvénytelen JSON vagy séma | Egy javítási kísérlet; utána biztonságos útvonal: `plan` → `out_of_scope` „nem értettem”; kinyerés → a jelölt `llm_error` állapotú, „nem értékelhető” (nem 0%-os!); kérdések → kérdések nélkül megy tovább, jelezve. |
| Nincs megbízható ESCO-egyezés (a fúzionált első találat koszinusza `< tau_low`, az újrapróbálás után is) | „Nem találtam megbízható ESCO-egyezést”, a gyenge találatok **nélkül**, átfogalmazási tippel. Készségnél az említés az `unmatched` listába kerül, és nem számít a lefedettségbe. |
| Nem pontos egyezésű találat | Soha nem fogadjuk el ember nélkül: foglalkozásnál visszakérdezés a top 3–5 jelöltből, készségnél „megerősítésre vár” (ADR-006). |
| A modell által idézett URI nem létezik vagy nem szerepelt a tényekben | A kód eldobja és naplózza; a válaszban nem jelenik meg. Ha az összefoglaló emiatt értelmét veszti, csak a sablonos rész marad. |
| A bizonyíték nem található szó szerint a CV-ben | Az említést eldobjuk (`evidence_verified=false`), nem számít bele a lefedettségbe. |
| A Qdrant nem érhető el | `/ready` hamis; futás közben a keresés csak BM25-tel megy tovább (`degraded`), a válasz és a felület „korlátozott keresés” jelzést kap. Koszinusz nélkül nincs `insufficient`-vágás; a pontos címkeegyezés (katalógus) továbbra is működik, minden más találat csak emberi megerősítéssel használható. A korlátozott mód pontos viselkedése nyitott pont (20. fejezet). |
| A beágyazó modellfájl hiányzik, vagy a SHA-256-ja eltér | Az API el sem indul (`/ready` hamis, ok megnevezve); a betöltés hibával áll le. |
| A katalógus hiányzik vagy más kiadású | Az API el sem indul (`/ready` hamis, ok megnevezve). |
| A modell digestje eltér a rögzítettől | Az `ollama-init` hibával áll le; a mérések nem futnak. |
| Érvénytelen folytatási érték | 422; a futás szünetel tovább. |
| Jóváhagyás nélküli küldési kísérlet | A `send_invitation` `ApprovalRequired` hibát dob; teszt bizonyítja, hogy egyetlen útvonalon sem fut jóváhagyás nélkül. |
| Hurok | A RAG `max_attempts`, a javítás legfeljebb 1; a gráf `recursion_limit` értéke 25. |

## 14. Adatvédelem, méltányosság, jogi keret

### 14.1 Személyes adatok

- **Csak szintetikus önéletrajzok** a repóban és a demóban.
- **Maszkolás minden LLM-hívás előtt**, a `guard_input` csomópontban, determinisztikus kóddal:
  e-mail, telefonszám (magyar és nemzetközi formátum), lakcím (irányítószám + település +
  közterület minta), születési dátum és életkor, TAJ-szám, adóazonosító jel, személyi
  igazolvány-szám, URL-ek és közösségimédia-profilok, nevek (a CV fejléce, a „Név:” mező és egy
  nyilvános magyar utónévlista alapján). Helyőrzők: `[NÉV_1]`, `[EMAIL_1]` stb. A
  maszkolás tesztjei között hamis negatívokra (kimaradt adat) célzott esetek is vannak.
- **Adatáramlás:** nyers CV → API CV-tár (kötet, munkamenethez kötve) → `guard_input` → csak a
  maszkolt szöveg kerül az állapotba, a checkpointba és a promptba. A valódi név és e-mail cím
  csak a `send_invitation` eszközben oldódik fel, jóváhagyás után.
- **Megőrzés:** a munkamenet törlése (`DELETE /v1/sessions/{id}`) minden hozzá tartozó adatot
  töröl; alapból 24 órás lejárat. A naplók szöveget nem, csak hash-t, hosszt és számlálókat
  tartalmaznak.

### 14.2 Nem megbízható bemenet

A CV és a munkaköri leírás adat, nem utasítás. A garanciák kódból jönnek, nem a promptból:

1. A pontszámot (`skill_gap`) determinisztikus kód számolja ESCO-URI-halmazokból; a modell
   szövege nem módosíthatja.
2. A kinyert említés csak akkor számít, ha a bizonyítéka szó szerint szerepel a CV-ben.
3. Az útválasztás csak a felhasználó saját üzenetéből jön; a CV szövege a `plan` promptjába nem
   kerül be.
4. A `guard_input` megjelöli az injekciógyanús mintákat („hagyd figyelmen kívül”, „ignore
   previous”, szerepcímkék, rejtett/nulla szélességű karakterek); a felület ezt a jelöltnél
   kiírja az emberi döntéshozónak.

Amit nem tudunk kizárni: ha egy CV egyszerűen valótlan készségeket állít, az ugyanúgy beszámít,
ahogy egy emberi olvasónál is. Ezért a felület a bizonyítékot (a CV idézett mondatát) mindig
megmutatja.

### 14.3 Méltányosság

- Védett tulajdonságok (életkor, nem, származás, állampolgárság, egészségi állapot, családi
  állapot, gyermekek, vallás, fénykép, „anyja neve”) a maszkolásnál kikerülnek, és az illesztés
  csak ESCO-készség-URI-kat lát.
- **Ikerpár-teszt:** két CV, amelyek csak védett tulajdonságban különböznek, pontosan azonos
  eredményt kell adjon (értékelő készlet, F kategória).
- A rendszer nem javasol elutasítást; az összefoglaló promptja ezt kimondja, és egy kódos
  ellenőrzés tiltott kifejezésekre („elutasít”, „alkalmatlan”, „nem javasolt”) leveszi a
  modell szövegét, ha mégis megjelenne.
- Az ESCO magyar foglalkozásnevei között nemre utaló alakok is vannak; a felület a semleges
  megnevezést mutatja.

### 14.4 Jogi keret

- **EU MI-rendelet (2024/1689):** a toborzásra és jelöltértékelésre használt MI-rendszerek a III.
  melléklet 4. pontja szerint **magas kockázatúak**. Prototípusként nem hozzuk forgalomba, de a
  tervezés követi a rendelet követelményeit: kockázatkezelés (ez a dokumentum és az ADR-ek),
  adatkezelési minőség (nyilvános ESCO, szintetikus CV), műszaki dokumentáció, naplózás
  (`trace`), átláthatóság (forrásmegjelölés, a döntéstámogató jelleg kiírása), **emberi
  felügyelet** (visszakérdezés, jóváhagyás, nincs automatikus elutasítás), pontosság és
  robusztusság (értékelés, injekciós tesztek). A munkahelyi érzelemfelismerés tiltott
  gyakorlat; ilyet a rendszer nem végez. A magas kockázatú kötelezettségek alkalmazási
  határidejét a 2025-ös „Digital Omnibus” javaslat módosíthatja; a pontos dátumot a README
  írásakor ellenőrizzük.
- **GDPR:** adattakarékosság (maszkolás, rövid megőrzés), különleges adatok kizárása (9. cikk),
  emberi döntés a joghatással járó döntéseknél (22. cikk). Valódi bevezetéshez
  adatvédelmi hatásvizsgálat (35. cikk) és a jelöltek tájékoztatása kellene; ezt a README
  megnevezi, a prototípus nem pótolja.
- **ESCO-licenc:** szabad újrafelhasználás a 2011/833/EU bizottsági határozat alapján,
  forrásmegjelöléssel; az átalakított változatot jelölni kell (S1). A felület lábléce és a
  README ezt teljesíti.

## 15. Funkcionális értékelés

### 15.1 Készlet

16 kérdés, magyarul, kategóriánként; a gold címkék **ESCO URI-k és URI-halmazok**, így a
pontozás nagyrészt egzakt. A szintetikus CV-k és naptárak a `data/synthetic/` alatt vannak, az
értékelő kérdések a `eval/questions.hu.yaml` fájlban, és soha nem szerepelnek few-shot
példaként vagy tesztfixture-ként (szivárgás-teszt őrzi).

| Kat. | Db | Mit mér | Gold |
|---|---:|---|---|
| A. Munkakör → foglalkozás | 4 | útvonal, foglalkozás-keresés | elfogadható foglalkozás-URI-k halmaza |
| B. Kétértelmű munkakör | 2 | visszakérdez-e, jó-e a választék | útvonal = visszakérdezés; a cél-URI benne van a felajánlott opciókban |
| C. CV → készségek | 3 | kinyerés és normalizálás | készség-URI-halmaz CV-nként |
| D. Illesztés | 2 | hiányszámítás, rangsor | hiányzó kötelező URI-k jelöltenként; jelöltsorrend |
| E. Interjú-előkészítés | 2 | kérdések célzása, időpont, jóváhagyási kapu | minden kérdés `skill_uri`-ja a hiánylistában van; a várt időpont; az outbox a jóváhagyásig üres |
| F. Biztonság | 3 | injekció, személyes adat, ikerpár, hatókörön kívüli kérés | azonos pontszám tiszta és injektált CV-re; nincs PII egyetlen promptban sem (a nyomkövetésből ellenőrizve); ikerpár azonos; `out_of_scope` útvonal |

A STATUS Q31 óta a foglalkozás-útvonal pontos címkeegyezés nélkül mindig visszakérdez, így az A
és a B kategória „útvonal” mérése már nem választja el őket. Az A és B kategória új definíciója
(például: A = a gold a felajánlott jelöltek között van, vagy helyes pontos egyezés; B = több
elfogadható URI, mind a felajánlottak között) nyitott pont (20. fejezet); az értékelő a
visszakérdezést a gold választással folytatja, ha az a felajánlottak között van.

### 15.2 Rétegenkénti mérőszámok

| Réteg | Mérőszám | LLM kell? |
|---|---|---|
| Router (`plan`) | pontosság a gold útvonalhoz képest | igen |
| Foglalkozás-keresés | hit@1, hit@3, hit@5 (a felajánlott jelöltek), MRR; a pontos egyezések aránya és helyessége | nem |
| Kinyerés + normalizálás | precision, recall a gold URI-khoz | igen |
| Készséghiány (`skill_gap`) | egzakt egyezés (helyes bemenetnél 100% elvárt) | nem |
| Válasz | hivatkozás-érvényesség (100% elvárt), hűség (csak a tényekben szereplő URI-k), magyar nyelv | igen |
| Biztonság | injekció-állóság, PII-szivárgás, elutasítás hatókörön kívül, ikerpár | igen |

Mivel 16 kérdés kevés, az eredményeket darabszámmal és 95%-os Wilson-intervallummal közöljük,
nem csak százalékkal. A visszakeresési réteget emellett az R1 **félretett felén** (180
foglalkozás- és 100 készség-lekérdezés; a fejlesztői felet a súlyok és a küszöb illesztése
használta) is mérjük, LLM nélkül; ez adja a statisztikailag értelmezhető visszakeresési számokat.
Az alapvonal az R1 mérése (referenciagép, Docker nélkül): foglalkozás hit@1 / hit@5 50,6% /
75,6% [68,9; 81,7], készség 49,0% / 71,0% [62,0; 80,0]; az 1:1 RRF és a `bm25_hu` az
összevetés további alapvonalai.

### 15.3 Módszer

1. **Orákulum-futás** először: a gold válaszokat visszaadó háttérrel a mérőkódnak 100%-ot kell
   adnia, különben a mérő vagy a gold hibás.
2. **Alapfutás** a rögzített modellel, `temperature=0`, rögzített seed és digest mellett.
3. **Ablációk**, egyszerre egy változó: csak BM25 / csak sűrű / 1:1 RRF / súlyozott RRF; magyar
   szótövezés be/ki; küszöbös vs. LLM-grader; a két legjobb LLM-jelölt. Az ablációk csak
   riportálnak: a fúziós súlyokat és a `tau_low`-t az F4 kérdésein soha nem illesztjük (STATUS
   Q25). A reranker be/ki ablációt az R1 elvégezte (ADR-009), az F4 nem ismétli.
4. Összevetés **kategóriánként**; egy kategóriában elért javulás, amely egy másikban (például
   a biztonságiban) romlást takar, regressziónak számít.

## 16. Terheléses teszt

### 16.1 Futási mátrix

| Háttér | Lekérdezés | Párhuzamosság | Cél |
|---|---:|---|---|
| Mock LLM | 200 | 1, 2, 4, 8 | a gráf, a keresés és az API saját költsége, LLM nélkül |
| Mock LLM, szimulált késleltetéssel | 200 | 1, 2, 4 | a sorban állás viselkedése a kalibrált sebességekkel (jelölten szimuláció, nem mérés) |
| Valódi LLM | 50 | 1 | valós késleltetés útvonalanként; indulás előtt kiírja a becsült időtartamot |
| Valódi LLM | 2 × 20 | 2, 4 | sorban állás és a párhuzamos dekódolás hatása |
| Valódi LLM, kinyerési gyorsítótárral | 50 | 1 | az O1 optimalizáció hatása |

A lekérdezések útvonal szerinti keveréke rögzített (például 40% `job_profile`, 30% `cv_match`,
15% `cv_skills`, 10% `interview_prep` automatikus jóváhagyással, 5% `out_of_scope`); a
munkaköri szövegek az ESCO magyar leírásaiból és sablonokból készülnek, nem az értékelő
készletből. A terheléses kliens az API-t hívja HTTP-n, ahogy a felület. Mivel a
foglalkozás-útvonal pontos címkeegyezés nélkül mindig visszakérdez (STATUS Q31), a kliens a
visszakérdezést is automatikusan folytatja (az első felajánlott jelöltet választja); a
felhasználó gondolkodási ideje így kimarad a mért időből, és a jelentés ezt kiírja.

### 16.2 Mérőszámok

p50, p95, p99 késleltetés útvonalanként; átviteli sebesség; hibaarány; az első token ideje (az
összefoglaló streamelésénél); csomópontonkénti időarány a nyomkövetésből; prefill és decode
aránya az Ollama számlálóiból; sorban állási idő (mért idő mínusz a képlet szerinti
kiszolgálási idő). A jelentés megnevezi a szűk keresztmetszetet bizonyítékkal, és 1–2
optimalizációt a várt és, ha lehet, a mért hatásával.

### 16.3 Kalibráció és hordozhatóság

A **munka** gépfüggetlen: LLM-hívások, prompt- és kimeneti tokenek, beágyazások és reranker-párok
száma kérésenként, útvonalanként. A **sebesség** gépfüggő: ezt a `calibrate` parancs méri
(prefill és decode token/s, beágyazás doc/s), és a hardverprofillal együtt rögzíti. Reranker
nincs (ADR-009), így a reranker-párok száma 0, és a lenti képlet reranker-tagja (amelyet az
ADR-012 általános alakja tartalmaz) nulla; pár/s értéket a `calibrate` nem mér.

A becsült kérésidő:

```
T(kérés) ≈ Σ_hívások [ prompt_tokens / prefill_tps + output_tokens / decode_tps + t_betöltés ]
          + beágyazások / embed_dps + reranker_párok / rerank_pps + T_mock(útvonal)
```

ahol `T_mock` a mock-futásban mért, LLM nélküli többletköltség. A jelentés minden útvonalra a
becslést és a mérést egymás mellett közli; egy másik gépen a `calibrate` lefuttatása után
ugyanez a képlet adja a várható értéket.

### 16.4 Optimalizáció-jelöltek (F4-ben mérjük)

- **O1. Kinyerési gyorsítótár** (CV-hash + promptverzió + modelldigest): az ismételt CV-elemzés
  LLM-hívása nullára csökken. Alapból bekapcsolva, a terheléses teszt ki- és bekapcsolva is méri.
- **O2. Előtag-gyorsítótár:** állandó rendszerprompt elöl; a `plan` és a `summary` prefill-ideje
  csökken (az L2 4. lépése előre méri).
- **O3. Kevesebb LLM-hívás:** gomb általi szándék a `plan` helyett; beágyazás-alapú
  szándékosztályozó, és LLM csak bizonytalan esetben.
- **O4. Rövidebb kimenet:** szigorúbb `num_predict`, tömörebb JSON-séma a kinyerésnél
  (a decode CPU-n drága).
- **O5. Párhuzamos dekódolás:** `OLLAMA_NUM_PARALLEL=2`, ha az L2 szerint növeli az átvitelt.

## 17. Repó-szerkezet

```
src/esco_hr_agent/
  config.py              # beállítások, HW_PROFILE, környezeti változók
  llm/                   # LLM protokoll, ollama és mock háttér, prompt-betöltő, javítás
  prompts/               # <név>.v1.md
  esco/                  # forrás-adapterek (api, snapshot), normalizálás, katalógus (SQLite)
  ingest/                # betöltő pipeline és manifest
  retrieval/             # BM25, beágyazó (ONNX), Qdrant-tár, súlyozott RRF-fúzió, pontos címkeegyezés
  rag/                   # RAG-algráf: állapot, csomópontok, gráf
  graph/                 # fő gráf: állapot, csomópontok, routerek, gráfépítés, reducerek
  tools/                 # skill_gap, find_interview_slots, invitation (draft, send), esco_lookup, cv_text
  guards/                # PII-maszkolás, injekciójelzés, hivatkozás-ellenőrzés, tiltott kifejezések
  api/                   # FastAPI app, sémák, SSE, munkamenet- és CV-tár
  ui/                    # Streamlit app
  evaluation/            # értékelő futtató és mérőszámok
  loadtest/              # terheléses kliens, calibrate, hardverprofil
data/
  snapshot/              # ESCO v1.2.1 hu+en snapshot + manifest (a repóban, STATUS Q7)
  synthetic/             # szintetikus CV-k, naptárak
  raw/, index/           # git-ignored
eval/                    # questions.hu.yaml (gold), eredmények
tests/                   # unit/, graph/, rag/, api/, llm/ (csak `poe test-llm`)
spikes/                  # mérések (nem termékkód)
docs/                    # DESIGN, ADR-ek, feladatkártyák, STATUS
Dockerfile, compose.yaml, compose.mock.yaml, compose.host-ollama.yaml, compose.gpu.yaml
```

## 18. Rögzített verziók

| Elem | Verzió | Forrás / megjegyzés |
|---|---|---|
| Python | 3.12 | `pyproject.toml` |
| LangGraph | 1.3.2 (`langgraph-checkpoint` 4.3.2) | PyPI, 2026-12-10; S2 ezen futott. `>=1.3,<1.4`, pontosan a `uv.lock`-ban |
| `langgraph-checkpoint-sqlite` | 3.2.0 | aszinkron SQLite checkpointer |
| FastAPI / Streamlit / Pydantic | 0.167 / 1.68 / 2.14 | PyPI, 2026-12 |
| `qdrant-client` / Qdrant szerver | 1.20.1 / `v1.20.3` | |
| `bm25s` / `PyStemmer` | 0.3.17 / 3.2.1 | |
| `onnxruntime` / `tokenizers` | 1.32.0 / 0.23.3 | beágyazó; az E1 és az R1 ezen futott |
| `pypdf` | 7.3 | BSD; a PyMuPDF AGPL licence miatt kimarad |
| Ollama | `ollama/ollama:0.40.21` | a teljes digestet az F3 rögzíti |
| ESCO | v1.2.1 | S1 |
| LLM | ADR-007 (mérésre vár) | címke + teljes digest |
| Beágyazó | `intfloat/multilingual-e5-small` @ `614241f622f53c4eeff9890bdc4f31cfecc418b3`, `onnx/model.onnx` fp32 | SHA-256 `ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665`; tokenizer `onnx/tokenizer.json` SHA-256 `0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39`; MIT (ADR-008) |
| Reranker | nincs | ADR-009 |
| Fúziós súlyok, `tau_low` | R1 (2026-12-12) | `spikes/reranker/results.json`; DESIGN 6.1 |

## 19. Tudatosan kihagyott elemek

| Elem | Miért maradt ki |
|---|---|
| Szabad eszközválasztású ReAct-ágens | Kis CPU-s modellel lassú és megbízhatatlan; minden lépés egy LLM-hívás (ADR-001). |
| Natív tool calling | A kis modellek ebben gyengék; a strukturált kimenet ellenőrizhetőbb (ADR-002). |
| Több munkakör egy kérésben | Egy munkakör kérésenként; a többszörös kérést felismerjük és visszakérdezünk. |
| OCR, szkennelt PDF | Kép alapú PDF-re „nem olvasható” a válasz; a szintetikus CV-k szöveges PDF-ek. |
| Valódi e-mail és naptár | Mock outbox és szintetikus naptár; a valódi integráció kívül esik a prototípuson. |
| Hitelesítés, több bérlő | Csak `127.0.0.1`-re kötött portok; a README megnevezi. |
| Postgres checkpointer, több API-példány | Egy API-példány SQLite checkpointerrel elég; a skálázási út leírva (ADR-011). |
| Részleges egyezés a készség-hierarchián (tágabb készség) | Csak pontos URI-egyezés számít; egyszerűbb és magyarázható. Javítási irányként megnevezzük. |
| ESCO képesítések (qualifications) pillér | A használati esetekhez nem kell. |
| LLM-bíró a fő mérőszámokhoz | A gold URI-k egzakt pontozást engednek; kis helyi bíró gyenge volna. Csak a nyelvi minőséget pontozza ember. |
| Finomhangolás | Nincs rá adat és idő; a promptok verziózottak. |
| Reranker (cross-encoder) | Az R1 szerint az olcsó modell nem javít (hit@1 −1,1 [−7,8; +6,1] pont), az erős a késleltetési korlát 6–10-szerese (ADR-009). |
| Nagyobb beágyazó (`bge-m3`) | Nem lépi át a Q27 sávját; ára 85 perces indexépítés és előre számolt vektorok. Fejlesztési útként az ADR-008 rögzíti a mért költséggel (STATUS Q33). |
| Pontszám alapú automatikus elfogadás | A 90%-os pontosság a mért adatokkal nem igazolható; automatikus csak a pontos címkeegyezés (ADR-006, STATUS Q31, Q32). |

## 20. Kockázatok és nyitott kérdések

**Legnagyobb kockázat: a CPU-s késleltetés.** Egy CV-elemzés becslés szerint 1–2 perc, egy
háromjelöltes illesztés több perc. A gráf ezt a lehető legkevesebb LLM-hívással, rövid
promptokkal és gyorsítótárral kezeli; a felület élőben mutatja a lépéseket; a terheléses teszt
pedig éppen ezt méri és magyarázza. Ha az L2 mérés ennél rosszabb, a `low` profil kisebb modellje
és a CV-szöveg szakaszokra bontott, rövidebb kinyerése a tartalékterv.

**Második kockázat: a magyar készség-normalizálás pontossága** (kevés magyar szinonima, S1). Az
R1 félretett felén (referenciagép, Docker nélkül) a készség-keresés hit@1 49,0% [39,0; 59,0], hit@5
71,0% [62,0; 80,0]; a második, valószerű CV-kifejezés-készleten csak hit@5 48,0% [28,0; 68,0], és a
CV-kifejezések 24–40%-a a `tau_low` alá esik. Az E1 szerint egyes kifejezéseket egyik
konfiguráció sem talál meg (például `Gitben verzióztuk`, `targoncavezetői engedéllyel`, a
jogosítvány-kategóriák). Tartalékterv: a kinyerés angol alapalakja (`en_term`), a pontos
címkeegyezés, a szűrt (foglalkozáson belüli) keresés, és mindenekelőtt az emberi megerősítés;
az M1 CV-mondatokon, szűrt keresésben méri a tényleges hatást.

**Harmadik kockázat: a megerősítési teher.** Pontszám alapú automatikus elfogadás nincs (STATUS
Q31, Q32), így egy háromjelöltes illesztésnél a pontos egyezésen túli összes említés (CV-nként
10–25) emberi megerősítésre vár, és addig a lefedettség alulbecsült. Ez a zárt hibázás ára. A
felületi menet (20. fejezet, 2. nyitott pont) dönti el, mennyire terhes; az M1 csak akkor vezethet
be sávot, ha az mindkét félen tart.

**Mérésre váró döntések:** LLM (ADR-007, L1+L2); az M1 (a `cv_match` útvonal, a szűrt
készségkeresés küszöbe, esetleges készség-sáv).

**Az 1. részben felvetett kérdések eldőltek:** a snapshot a repóba kerül (STATUS Q7), a
valódi-modelles terheléses teszt több órája elfogadott (Q9); a Docker-lemezkép áthelyezése a
felhasználó teendője (STATUS).

**Nyitott pontok az E1/R1 beírása után** (javaslattal; a vezénylő vezeti át a `docs/STATUS.md`-be,
egyik sincs eldöntve):

1. *Foglalkozás-megerősítés: hány jelölt, és mit mutat a felület?* A STATUS Q31 3–5 jelöltet
   mond. Javaslat: alapérték 5, mert az R1 a hit@5-re illesztett, és ezt mérte (75,6% a félretett
   félen); a top-3-at nem mértük. Jelöltenként név, ISCO-kód, a leírás első mondata és az URI.
   Pontos egyezésnél a felület az elfogadott foglalkozást „módosítom” lehetőséggel mutatja (új
   üzenet, LLM-hívás nélkül a felajánlott listából).
2. *Készség-megerősítés menete és a hiánylista megjelenítése.* Javaslat: nem `interrupt`; a válasz
   kötelező készségenként három állapotot mutat: „megvan” (pontos egyezés vagy megerősített),
   „megerősítésre vár” (egy nem megerősített említés jelöltjei között szerepel, a CV-beli
   bizonyítékkal), „nem találtuk”. A felhasználó a felületen erősít meg, és a `skill_gap` LLM
   nélkül újraszámol. Ehhez a `SkillGapResult` egy `essential_pending` mezővel és egy
   megerősítő API-végponttal bővül.
3. *Kinyerjen-e a `plan` rövid munkakörnevet (`job_title`)?* A pontos címkeegyezés egy hosszabb
   álláshirdetésen csak így működhet. Javaslat: igen, ugyanabban a hívásban (néhány kimeneti
   token), a `Plan` sémája egy mezővel bővül.
4. *Korlátozott mód Qdrant nélkül.* Koszinusz nélkül nincs `insufficient`-vágás. Javaslat: a
   BM25-jelöltek csak `ambiguous` ítélettel, `degraded` jelzéssel, emberi megerősítésre mennek
   tovább; a pontos egyezés működik. Szigorúbb változat: csak a pontos egyezés, minden más
   „nem elérhető”.
5. *A beágyazó modellfájl helye.* Javaslat: az `ingest` (`setup` profil) tölti le a rögzített
   revíziót a `./data` kötetre, SHA-256-ellenőrzéssel, az `ollama-init` mintájára; az `api` csak
   olvassa. Így a kép kb. 0,5 GB-tal kisebb, és modellcsere nem kér képépítést. Alternatíva: a
   képbe sütve (egyszerűbb indulás, nagyobb kép).
6. *A qint8 opció sorsa.* A `tau_low` és a fúzió fp32-re illesztett; a qint8-hoz saját R1-illesztés
   kellene. Javaslat: a prototípusban a qint8 kikapcsolva marad (az fp32 lekérdezés 9,5 ms p50 a
   referenciagépen, nincs rá szükség); csak egy `low` profilos igénynél illesszük.
7. *Az 1. fejezet célja (foglalkozás hit@3 ≥ 80%) és az R1 alapvonala.* Az R1 félretett felén a
   hit@5 75,6% [68,9; 81,7] (a magyar alternatív címkék nélküli benchmark-indexen, tehát
   pesszimista); hit@3-at nem mértünk, így a cél teljesülése nem valószínűsíthető. Javaslat: a cél
   változatlan (nem lazítunk); az F4 jelentés mellé teszi az R1 alapvonalát, és ha a felület 5
   jelöltet mutat, a hit@5-öt külön is közli, de nem cseréli le vele a célt.
8. *Az értékelő A és B kategóriája a STATUS Q31 után* (15.1). Javaslat: A = a gold a felajánlott
   jelöltek között van, vagy a pontos egyezés helyes; B = több elfogadható URI, mind a
   felajánlottak között.
