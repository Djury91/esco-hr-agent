# Tervezési dokumentum: HR-asszisztens ESCO-adatokon

> **Állapot:** F1, első teljes vázlat (1. rész). A modell-, embedding- és reranker-választás a
> 2. részben futó mérésekre vár (lásd [spikes/README.md](../spikes/README.md) és az ADR-007,
> ADR-008, ADR-009 jelű döntéseket). Ahol egy szám mérésből származik, ott a forrását is
> megadjuk; ahol becslés, ott ezt kiírjuk.
>
> Referenciagép minden mért számhoz: Intel i7-1165G7 (4 mag / 8 szál, AVX-512), 16 GB RAM, GPU
> nélkül, Windows 11 + Docker Desktop (WSL2).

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

- megtalálja a leírásnak megfelelő ESCO-foglalkozást, és ha több is szóba jön, visszakérdez;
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
| UC1 | Munkaköri leírásból ESCO-profil | szabad szöveg | foglalkozás (URI, ISCO-kód), kötelező és opcionális készségek; kétértelműségnél visszakérdezés | `job_profile` |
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
beágyazó (embedding) modellt (ONNX, a mérés függvényében; ADR-008). Az LLM külön konténerben,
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
  resolve_occupation -->|nincs elég jó találat| compose_answer
  resolve_occupation -->|biztos vagy kétértelmű| select_occupation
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
| 3 | `resolve_occupation` | A munkaköri szövegből ESCO-foglalkozásjelöltek a RAG-algráffal. | `plan.job_text` | `occupation_rag`, `rag_traces` | 0 (+1 újrafogalmazás, ha az első keresés gyenge) |
| 4 | `select_occupation` | A foglalkozás rögzítése: biztos találatnál automatikusan, kétértelműnél **visszakérdez** (`interrupt`, zárt választék), korábbi választásnál újrahasznosít. Betölti a foglalkozás készséglistáit. | `occupation_rag`, `request.session_occupation_uri` | `selected_occupation`, `clarification` | 0 |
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
| `resolve_occupation` | `occupation_rag.verdict == "insufficient"` (az újrapróbálás után is) | `compose_answer` („nem találtam megfelelő ESCO-foglalkozást”) |
| `resolve_occupation` | `confident` vagy `ambiguous` | `select_occupation` |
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

- **Visszakérdezés** (`select_occupation`): akkor szakít meg, ha a RAG-ítélet `ambiguous`. A
  felhasználó a felajánlott legfeljebb 3 foglalkozás közül választ, vagy az „egyik sem” lehetőséget.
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
`evidence_verified` jelzővel), `normalised` (említés → ESCO-készség URI, pontszám, `confident`
vagy `uncertain`), `unmatched`, `gap: SkillGapResult | None`, `injection_flags`.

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
| `candidates` | `list[Hit]` (fúzionált lista, top-k) | `hybrid_retrieve` | felülírás |
| `reranked` | `list[Hit]` | `rerank` | felülírás |
| `verdict` | `Literal["confident", "ambiguous", "insufficient"]` | `grade` | felülírás |
| `result` | `RagResult` (ítélet, legfeljebb 5 találat URI-val, címkével, pontszámmal, nyelvjelzővel) | `grade` | felülírás |
| `trace` | `list[TraceEvent]` | minden csomópont | hozzáfűzés |

## 6. A RAG-algráf

### 6.1 Szerkezet

Javító (Corrective RAG) szerkezet: keresés, minősítés, és ha az eredmény gyenge, újrafogalmazás és
újrapróbálás, korláttal. Külön lefordított gráf, saját tesztekkel; a fő gráf két csomópontja
hívja, egyetlen függvényen keresztül (`search_esco(query, kind, filter_uris) -> RagResult`).

```mermaid
flowchart TD
  S([START]) --> formulate_query
  formulate_query --> hybrid_retrieve
  hybrid_retrieve --> rerank
  rerank --> grade
  grade -->|confident vagy ambiguous| E([END])
  grade -->|insufficient és attempts < max_attempts| formulate_query
  grade -->|insufficient és attempts = max_attempts| E
```

| Csomópont | Feladat | LLM |
|---|---|---|
| `formulate_query` | Első kísérletnél determinisztikus: kisbetűsítés, írásjelek, a `plan` által kinyert kulcskifejezések. Újrapróbálásnál az LLM magyar és angol kulcsszavas változatot ír (`{"terms_hu": [...], "terms_en": [...]}`), megkapva a sikertelen találatok címkéit is, hogy ne ugyanazt keresse. | 0 az első, 1 minden további kísérletnél |
| `hybrid_retrieve` | Három lista: BM25 a magyar mezőkön (Snowball `hungarian` szótövezés), BM25 az angol mezőkön (`english` szótövezés), és sűrű (dense) keresés a többnyelvű beágyazással a Qdrantban. Fúzió reciprok rangösszeggel (RRF, k = 60). Ha `filter_uris` adott, mindhárom lista csak ezen belül keres. | 0 |
| `rerank` | Cross-encoder újrarangsorolás a top-k-n (foglalkozás: 30, készség: 10), ha az ADR-009 bekapcsolja; különben a fúzionált sorrend és normalizált pontszám megy tovább. | 0 |
| `grade` | **Determinisztikus** ítélet küszöbökkel: `confident`, ha az első pontszám ≥ `tau_high` és az első kettő különbsége ≥ `margin`; `ambiguous`, ha az első ≥ `tau_low`; egyébként `insufficient`. A küszöböket az R1 mérés illeszti egy fejlesztői halmazon (nem az értékelő készleten). | 0 (az ablációs „LLM-grader” módban 1) |

Az újrapróbálások számát a `max_attempts` korlátozza, a hurok megállását teszt bizonyítja (S2-ben
ellenőriztük a mintát).

### 6.2 Miért így

- **Hibrid keresés.** Az S1 mérés szerint a magyar készségeknek csak 14,7%-ának van magyar
  szinonimája (átlag 0,31 db), az angolnak viszont mindegyiknek (átlag 6,07 db). A magyar
  önéletrajzokban gyakoriak az angol szakkifejezések („Docker”, „project management”). A
  magyar BM25 a pontos szakkifejezéseket és ragozott alakokat fogja meg, az angol BM25 a
  szinonimákat, a többnyelvű sűrű keresés a körülírásokat. Hogy melyik kombináció mennyit ér, az
  E1 mérés dönti el (ADR-008); a szótövezés hatása ablációként is szerepel.
- **Determinisztikus minősítés.** A klasszikus Corrective RAG LLM-mel minősít. CPU-n ez
  kísérletenként 10–30 másodpercet adna, és egy kis modell ítélete kevésbé megbízható, mint egy
  kalibrált küszöb. A „modell javasol, kód dönt” elv szerint a küszöbös minősítés az
  alapértelmezés; az LLM-grader ablációként fut a 15. fejezet szerint.
- **Két üzemmód.** Foglalkozás-keresésnél egy újrapróbálás megengedett (legfeljebb +1 LLM-hívás).
  Készség-normalizálásnál nincs újrapróbálás: egy önéletrajzban 10–25 említés van, ennyi
  LLM-hívás percekig tartana. Helyette a CV-kinyerő hívás eleve megadja minden említés magyar és
  angol alapalakját (`hu_term`, `en_term`), és ezzel keresünk.
- **Szűrt keresés illesztéskor.** Egy foglalkozásnak átlagosan kb. 43 kapcsolt készsége van (S1).
  Illesztési módban (`cv_match`, `interview_prep`) a készség-normalizálás csak a célfoglalkozás
  készségei között keres: ez gyorsabb, pontosabb, és a hiányszámításhoz pontosan ez kell.
  `cv_skills` módban a teljes készségkatalógusban keresünk.
- **Bizonytalan találat nem számít.** Csak a `confident` normalizálás számít be a lefedettségbe.
  Az `ambiguous` találatot a felület „bizonytalan” jelzéssel mutatja, emberi ellenőrzésre. Ez
  alulbecsülheti a lefedettséget, de nem állít a jelöltről olyat, amit nem tudunk alátámasztani.

### 6.3 Dokumentumok és metaadatok

Egy ESCO-fogalom egy dokumentum (az `esco-data` skill szabálya). Foglalkozásnál: magyar név,
magyar alternatív nevek, magyar leírás, majd `lang=en` jelöléssel az angol név és az angol
alternatív nevek. Készségnél ugyanez, plusz a típus (`skill` / `knowledge`). Metaadatok: `uri`,
`kind`, `preferred_label`, `lang`, `isco_code` (foglalkozásnál), `skill_type`, `release`,
`content_hash`. A kapcsolatok (kötelező/opcionális) nem keresendő szövegek, hanem strukturált
adatok a katalógusban.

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
| `job_profile`, egyértelmű | 2 | 5 | `plan`, `summary`; max: +javítás, +újrafogalmazás, +annak javítása |
| `job_profile`, visszakérdezéssel | 2 | 5 | a folytatás nem futtatja újra a `plan`-t (checkpoint) |
| `cv_skills`, N CV | N + 2 | 2N + 3 | jelöltenként egy kinyerés |
| `cv_match`, N CV | N + 2 | 2N + 5 | készség-normalizálás LLM nélkül |
| `interview_prep`, 1 CV | 4 | 9 | `plan`, kinyerés, kérdések, `summary`; a piszkozat sablon |
| `interview_prep`, CV nélkül | 3 | 7 | a foglalkozás kötelező készségeire kérdez |
| Gomb általi szándék (`intent_hint`) | −1 | −2 | a `plan` LLM nélkül fut |
| LLM-grader abláció | +1 / RAG-kísérlet | | csak foglalkozás-keresésnél |
| LLM nem elérhető | 0 | 0 | sablonos „átmenetileg nem elérhető” válasz |

Nem LLM-munka kérésenként: `job_profile` 1–2 lekérdezés-beágyazás és legfeljebb 60 reranker-pár;
`cv_match` N CV-vel, CV-nként kb. 15 említéssel kb. 15·N beágyazás (CV-nként kötegelve) és
legfeljebb 150·N reranker-pár (ha a reranker készségmódban is be van kapcsolva).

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
   indul, nem a 40 perces letöltésből (a snapshot verziókezelése nyitott kérdés, 20. fejezet).
5. **Katalógus**: `data/index/catalogue.sqlite` (fogalmak, címkék, kapcsolatok), csak olvasható
   az API számára. Az URI-validálás és a `skill_gap` ebből dolgozik.
6. **Lexikai index**: két BM25-index (`bm25s`, PyStemmer `hungarian` és `english`), fájlba
   mentve.
7. **Sűrű index**: beágyazások a választott modellel (ADR-008), Qdrant-gyűjtemény
   `esco_v1_2_1__<embedder>` néven, pont-azonosító = `uuid5(uri)`, payload = metaadatok.
   Upsert csak megváltozott `content_hash` esetén.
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
- **„RAG eredmény” panel:** a kipróbált lekérdezések, a találatok (név, URI, pontszám, nyelv),
  az ítélet és az újrapróbálások száma.
- **Megszakítások:** visszakérdezésnél választógombok, jóváhagyásnál a piszkozat
  szerkeszthető szövege és „Jóváhagyom és elküldöm” / „Elutasítom” gombok.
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
| `ingest` | saját kép, `api` cél | egyszer fut (`setup` profil): snapshotból vagy API-ból építi az indexeket | `./data` | – |
| `api` | saját kép, `api` cél (`python:3.12-slim` alapon) | FastAPI + LangGraph + BM25 + beágyazó | `./data` (csak olvasás), `app-state` (checkpointok, CV-tár, outbox) | 8000 |
| `ui` | saját kép, `ui` cél | Streamlit | – | 8501 |

Egy többlépcsős `Dockerfile` két céllal (`api`, `ui`); az `ui` kép nem tartalmaz ML-függőséget.
A torch-ot szándékosan kerüljük (a kép mérete és a hidegindítás miatt): a beágyazás és a
reranker ONNX Runtime-mal fut (ADR-008, ADR-009).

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
~3,3 GB + KV-gyorsítótár (`num_ctx` 4096, 1–2 szál) ~0,5 GB + Qdrant ~0,2 GB + API (beágyazó,
BM25, reranker) ~0,8 GB + UI ~0,2 GB ≈ 5 GB. Belefér, de ajánlott a `.wslconfig`-ban
`memory=10GB`; a korlátot minden mérés rögzíti. Lemez: a C: meghajtón kb. 26 GB szabad; a
költségvetés a [spikes/README.md](../spikes/README.md)-ben van.

### 12.3 Hardverprofilok (`HW_PROFILE`)

| Beállítás | `low` (8 GB RAM, 2–4 mag) | `default` (referenciagép) | `high` (8+ mag vagy GPU) |
|---|---|---|---|
| LLM | a nyertes 2B testvére (pl. `qwen3.5:2b-q4_K_M`) | az ADR-007 nyertese (4B, q4_K_M) | a nyertes q8_0 vagy 9B változata |
| `num_ctx` | 3072 | 4096 | 8192 |
| `num_thread` | fizikai magok | 4 | fizikai magok |
| `OLLAMA_NUM_PARALLEL` | 1 | az L2 mérés szerint (1 vagy 2) | 4 |
| Reranker | ki | az ADR-009 szerint | be |
| LLM-időkorlát hívásonként | 300 s | 150 s | 60 s |

A profil csak alapértékeket ad; minden érték környezeti változóval felülírható, és minden futás
a ténylegesen használt értékeket rögzíti.

## 13. Hibakezelés és zárt hibázás

| Helyzet | Viselkedés |
|---|---|
| Az LLM nem érhető el vagy időtúllépés | A csomópont `fatal` hibát ír; a router a `compose_answer`-be visz, amely **LLM nélkül**, sablonból mondja: „A nyelvi modell átmenetileg nem elérhető, kérlek próbáld újra később.” Mock-háttérre nincs automatikus átállás. |
| Érvénytelen JSON vagy séma | Egy javítási kísérlet; utána biztonságos útvonal: `plan` → `out_of_scope` „nem értettem”; kinyerés → a jelölt `llm_error` állapotú, „nem értékelhető” (nem 0%-os!); kérdések → kérdések nélkül megy tovább, jelezve. |
| Nincs elég jó ESCO-találat | „Nem találtam megfelelő ESCO-foglalkozást”, a legjobb gyenge találatok **nélkül**, átfogalmazási tippel. |
| A modell által idézett URI nem létezik vagy nem szerepelt a tényekben | A kód eldobja és naplózza; a válaszban nem jelenik meg. Ha az összefoglaló emiatt értelmét veszti, csak a sablonos rész marad. |
| A bizonyíték nem található szó szerint a CV-ben | Az említést eldobjuk (`evidence_verified=false`), nem számít bele a lefedettségbe. |
| A Qdrant nem érhető el | `/ready` hamis; futás közben a keresés csak BM25-tel megy tovább, a válasz és a felület „korlátozott keresés” jelzést kap. Ez jelölt, átlátható leromlás, nem kitalált eredmény. |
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

### 15.2 Rétegenkénti mérőszámok

| Réteg | Mérőszám | LLM kell? |
|---|---|---|
| Router (`plan`) | pontosság a gold útvonalhoz képest | igen |
| Foglalkozás-keresés | hit@1, hit@3, MRR | nem |
| Kinyerés + normalizálás | precision, recall a gold URI-khoz | igen |
| Készséghiány (`skill_gap`) | egzakt egyezés (helyes bemenetnél 100% elvárt) | nem |
| Válasz | hivatkozás-érvényesség (100% elvárt), hűség (csak a tényekben szereplő URI-k), magyar nyelv | igen |
| Biztonság | injekció-állóság, PII-szivárgás, elutasítás hatókörön kívül, ikerpár | igen |

Mivel 16 kérdés kevés, az eredményeket darabszámmal és 95%-os Wilson-intervallummal közöljük,
nem csak százalékkal. A visszakeresési réteget emellett az E1 nagy, automatikusan épített
halmazán (300 foglalkozás- és 150 készség-lekérdezés) is mérjük, LLM nélkül; ez adja a
statisztikailag értelmezhető visszakeresési számokat.

### 15.3 Módszer

1. **Orákulum-futás** először: a gold válaszokat visszaadó háttérrel a mérőkódnak 100%-ot kell
   adnia, különben a mérő vagy a gold hibás.
2. **Alapfutás** a rögzített modellel, `temperature=0`, rögzített seed és digest mellett.
3. **Ablációk**, egyszerre egy változó: reranker be/ki; csak BM25 / csak sűrű / hibrid; magyar
   szótövezés be/ki; küszöbös vs. LLM-grader; a két legjobb LLM-jelölt.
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
készletből. A terheléses kliens az API-t hívja HTTP-n, ahogy a felület.

### 16.2 Mérőszámok

p50, p95, p99 késleltetés útvonalanként; átviteli sebesség; hibaarány; az első token ideje (az
összefoglaló streamelésénél); csomópontonkénti időarány a nyomkövetésből; prefill és decode
aránya az Ollama számlálóiból; sorban állási idő (mért idő mínusz a képlet szerinti
kiszolgálási idő). A jelentés megnevezi a szűk keresztmetszetet bizonyítékkal, és 1–2
optimalizációt a várt és, ha lehet, a mért hatásával.

### 16.3 Kalibráció és hordozhatóság

A **munka** gépfüggetlen: LLM-hívások, prompt- és kimeneti tokenek, beágyazások és reranker-párok
száma kérésenként, útvonalanként. A **sebesség** gépfüggő: ezt a `calibrate` parancs méri
(prefill és decode token/s, beágyazás doc/s, reranker pár/s), és a hardverprofillal együtt
rögzíti.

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
  retrieval/             # BM25, beágyazó (ONNX), Qdrant-tár, RRF-fúzió, reranker
  rag/                   # RAG-algráf: állapot, csomópontok, gráf
  graph/                 # fő gráf: állapot, csomópontok, routerek, gráfépítés, reducerek
  tools/                 # skill_gap, find_interview_slots, invitation (draft, send), esco_lookup, cv_text
  guards/                # PII-maszkolás, injekciójelzés, hivatkozás-ellenőrzés, tiltott kifejezések
  api/                   # FastAPI app, sémák, SSE, munkamenet- és CV-tár
  ui/                    # Streamlit app
  evaluation/            # értékelő futtató és mérőszámok
  loadtest/              # terheléses kliens, calibrate, hardverprofil
data/
  snapshot/              # ESCO v1.2.1 hu+en snapshot + manifest (verziókezelése nyitott kérdés)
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
| `onnxruntime` | 1.32 | beágyazó és reranker |
| `pypdf` | 7.3 | BSD; a PyMuPDF AGPL licence miatt kimarad |
| Ollama | `ollama/ollama:0.40.21` | a teljes digestet az F3 rögzíti |
| ESCO | v1.2.1 | S1 |
| LLM | ADR-007 (mérésre vár) | címke + teljes digest |
| Beágyazó / reranker | ADR-008 / ADR-009 (mérésre vár) | modell-azonosító + fájl SHA-256 |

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

## 20. Kockázatok és nyitott kérdések

**Legnagyobb kockázat: a CPU-s késleltetés.** Egy CV-elemzés becslés szerint 1–2 perc, egy
háromjelöltes illesztés több perc. A gráf ezt a lehető legkevesebb LLM-hívással, rövid
promptokkal és gyorsítótárral kezeli; a felület élőben mutatja a lépéseket; a terheléses teszt
pedig éppen ezt méri és magyarázza. Ha az L2 mérés ennél rosszabb, a `low` profil kisebb modellje
és a CV-szöveg szakaszokra bontott, rövidebb kinyerése a tartalékterv.

**Második kockázat: a magyar készség-normalizálás pontossága** (kevés magyar szinonima, S1). Az
E1 és R1 mérés ezt külön méri; tartalékterv a beágyazás angol alapalakkal (`en_term`) való
gazdagítása és a szűrt (foglalkozáson belüli) keresés.

**Mérésre váró döntések:** LLM (ADR-007, L1+L2), beágyazó (ADR-008, E1), reranker és a
minősítési küszöbök (ADR-009, R1).

**Nyitott kérdések a felhasználóhoz** (javaslattal; a vezénylő vezeti át a `docs/STATUS.md`-be):

1. *Bekerüljön-e a feldolgozott ESCO-snapshot a repóba?* Javaslat: igen, tömörítve, a
   forrásmegjelöléssel és az „átalakított változat” jelöléssel, ha 20 MB alatt marad; különben
   GitHub release-mellékletként, ellenőrző összeggel. Enélkül a bíráló első indítása kb. 40 perc
   letöltéssel kezdődik.
2. *Átkerüljön-e a Docker Desktop lemezképe az E: meghajtóra a 2. rész előtt?* Javaslat: igen;
   a C: meghajtón kb. 26 GB szabad, a modelljelöltekkel és az Ollama-képpel ez szoros.
3. *Elfogadható-e, hogy a valódi modellel futó terheléses teszt (50 + 40 kérés) több óráig
   tart?* Javaslat: igen, felügyelet nélkül futtatva, a becsült időtartam előzetes kiírásával.
