# Tervezési dokumentum: HR-asszisztens ESCO-adatokon

> **Állapot:** jóváhagyva, 2026-12-13 (STATUS Q90); az F1 mérései lezárva. A STATUS Q1–Q97
> döntései be vannak építve, nyitott kérdés nincs ([20.2](#202-nyitott-kérdések)). A döntések
> indoklása az [ADR-ekben](adr/README.md), a mérések a [spikes/](../spikes/README.md) alatt vannak. Ahol egy szám
> mérésből származik, ott a forrását is megadjuk; ahol becslés, ott ezt kiírjuk.
>
> Referenciagép minden mért számhoz: Intel i7-1165G7 (4 mag / 8 szál, AVX-512 VNNI), 16 GB RAM,
> GPU nélkül, Windows 11. A keresési mérések (E1, R1) **Docker nélkül** futottak (Python 3.12.4,
> `onnxruntime` 1.32.0); az LLM-mérések Docker Desktopban (WSL2, Ollama 0.40.21): az L1 és az L2
> 10 GB-os, az M1 6 GB-os virtuális géppel.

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
19. [Kihagyott elemek és az első változat](#19-kihagyott-elemek-és-az-első-változat)
20. [Kockázatok és nyitott kérdések](#20-kockázatok-és-nyitott-kérdések)

---

## 1. Probléma, felhasználók, cél

**A probléma.** Egy 10–50 fős magyar kisvállalkozásnál (étterem, szerviz, kis gyártó, iroda)
nincs HR-szakember: a toborzást a tulajdonos vagy egy irodavezető végzi a napi munkája mellett.
Nehezen fogalmazza meg, pontosan milyen készségeket kell keresnie, az önéletrajzokat ösztönösen
hasonlítja össze, és az interjúkon nem arra kérdez rá, ami a CV-ből nem derül ki. A rossz felvétel
egy kis cégnél aránytalanul drága, a strukturálatlan döntés pedig méltánytalan is lehet a
jelöltekkel szemben.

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
- a jelöltek önéletrajzából kinyeri a készségeket, és a foglalkozás kötelező készségeihez köti őket,
  a bizonyító CV-sorral együtt; a javaslatokat a felhasználó erősíti meg, a lefedettséget ezután kód
  számolja;
- azokra a készségekre, amelyekre nem talált bizonyítékot a CV-ben, interjúkérdéseket ad, közös
  időpontot keres az interjúztatóknak, és meghívó-piszkozatot ír, amelyet **csak emberi jóváhagyás
  után** „küld el”.

A rendszer **döntéstámogató**: jelöltet nem utasít el, védett tulajdonságot nem vesz figyelembe, és
minden állítása mellett ott a forrása: ESCO-hivatkozás vagy a CV sora.

**Miért agentic RAG.** A feladat nem egyetlen kérdés–válasz pár. A kérés fajtájától függően más
és más lépéssor kell (foglalkozás keresése, önéletrajzok elemzése, illesztés, interjú-előkészítés),
a lépések között döntési pontok vannak (egyértelmű-e a találat, van-e önéletrajz, van-e közös
időpont), több jelölt egymástól függetlenül, párhuzamosan értékelhető, és vannak olyan lépések,
amelyek nem keresésből, hanem számításból (lefedettség, időpontkeresés) vagy mellékhatással járó
műveletből (meghívó küldése) állnak. Egy egyszerű RAG-lánc ezt nem tudja kifejezni; egy szabadon
eszközt választó ReAct-ágens egy 3–4 milliárd paraméteres, CPU-n futó modellel pedig lassú és
megbízhatatlan volna (ADR-001). Ezért egy **terv-és-végrehajtás** (plan-and-execute) szerkezetű
LangGraph-gráfot építünk: a modell egyetlen hívásban osztályozza a kérést és kinyeri a
paramétereit, a végrehajtást pedig ellenőrzött, determinisztikus útvonalak végzik, a keresést
egy önálló, javító (Corrective RAG) algráf.

**Cél (mérhető).** A 16 kérdéses értékelő készleten (15. fejezet):

- a hivatkozások 100%-a érvényes: létező tényre mutat, az ESCO-hivatkozás pedig létező URI-ra;
- a foglalkozás-keresés hit@3 értéke legalább 80%. Az R1 mérése szerint ez nehéz: már a hit@5
  alapvonala is 75,6% [68,9; 81,7]. A célt nem lazítjuk (STATUS Q48);
- a lefedettség a megerősített készségekből 100%-ban pontosan számolt (ez determinisztikus kód);
- a prompt-injekciós és a védett tulajdonságos „ikerpár” teszteken a pontszám nem változik. Ezt nem a
  modelltől várjuk, hanem kód biztosítja (14.2, 14.3).

Késleltetési célt nem tűztünk ki; a referenciagépen mérünk és magyarázunk. A mostani számok: egy
munkakör-profil kb. 1 perc, egy új CV feldolgozása kb. 2 perc (9.2).

## 2. Használati esetek és hatókör

| # | Használati eset | Bemenet | Kimenet | Szándék (intent) |
|---|---|---|---|---|
| UC1 | Munkaköri leírásból ESCO-profil | szabad szöveg | foglalkozás (URI, ISCO-kód), kötelező és opcionális készségek; a foglalkozást a felhasználó erősíti meg 5 jelöltből (az elsődleges címkével való pontos egyezésnél automatikus, de módosítható) | `job_profile` |
| UC2 | Önéletrajz készségei | 1–5 szintetikus CV (PDF vagy szöveg) | kinyert készségek a bizonyító CV-sorral és a javasolt ESCO-készséggel | `cv_skills` |
| UC3 | Illesztés | munkakör (szöveg vagy korábbi választás) + 1–5 CV | jelöltenként háromállapotú készséglista: megvan / megerősítésre vár / „nem találtam rá bizonyítékot a CV-ben”; a megerősítés után lefedettség és összehasonlítás | `cv_match` |
| UC4 | Interjú-előkészítés | jelölt (vagy csak munkakör) + interjúztatói naptárak | interjúkérdés minden készségre, amelyre nem találtunk bizonyítékot a CV-ben; legfeljebb 3 időpontjavaslat, meghívó-piszkozat, jóváhagyás után „küldés” | `interview_prep` |
| – | Hatókörön kívüli kérés | bármi más | udvarias, sablonos elutasítás | `out_of_scope` |

Egy felhasználói kérés egy munkakörről szól; ezt a felület is kiírja. A több munkakört tartalmazó
hirdetést („szakácsot és felszolgálót is keresünk”) a rendszer nem bontja szét (19.1).

**Szóhasználat.** Ha egy készséget nem találunk a CV-ben, azt így mondjuk: „nem találtam rá
bizonyítékot a CV-ben”. A „hiányzik” szót kerüljük (STATUS Q69), mert nem igaz: a jelölt tudhatja,
csak nem írta le, vagy a rendszer nem vette észre. Minden ilyen készség interjúkérdést kap.

### 2.1 Viszony a meglévő ATS-ekhez

Az ATS (applicant tracking system) a jelentkezések kezelésére való szoftver: hirdetés, jelentkezők
listája, állapotok, levelezés. Ez a projekt **nem ATS, és nem is akarja leváltani**. Kiegészítő
modul: egyetlen kérdésre ad választ, arra, hogy *mit keressek, és mi látszik ebből a CV-kben*.

| Amit hozzátesz | Amit nem tud |
|---|---|
| Magyar nyelvű, nyilvános készségszótár (ESCO): a „jó szakács kell” mondatból konkrét készséglista lesz | Álláshirdetés közzététele |
| Minden megállapítás mellett ott a CV sora, amelyből származik | Jelentkezők végigvezetése a folyamaton (pipeline, állapotok, emlékeztetők) |
| Interjúkérdés arra, amire a CV nem ad bizonyítékot | Tömeges jelentkezés: CV-nként kb. 2 perc, egyszerre legfeljebb 5 CV |
| Helyben fut: az önéletrajz nem megy külső szolgáltatóhoz | Kapcsolat más rendszerekkel (e-mail, naptár, bérszámfejtés) |
| Emberi megerősítés minden készségnél, jóváhagyás a küldés előtt | Több felhasználó, jogosultságok, vállalati méret |

**Kinek jó?** Annak a kis cégnek, amelynek nincs ATS-e, vagy van, de az nem segít a készségek
megfogalmazásában. Egy ATS mellé az API-n keresztül illeszthető (11.1); ilyen integrációt nem
készítünk. A toborzási MI uniós szabályai az ATS-ek MI-funkcióira és erre a modulra ugyanúgy
vonatkoznak: a besorolást és a következményeit a 14.4 írja le.

## 3. Architektúra áttekintés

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

Az `api` konténer tartalmazza a gráfot, a RAG-algráfot, az eszközöket, a BM25-indexet és a
beágyazó (embedding) modellt (`multilingual-e5-small` fp32, ONNX; ADR-008). Reranker nincs
(ADR-009). Az LLM (`gemma3:4b-it-q4_K_M`, ADR-007) külön konténerben, Ollamán keresztül fut. A
felület csak az API-t hívja; a betöltés egyszer futó feladat. A szétválasztás indoklása az
ADR-005-ben van.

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

### 4.2 Csomópontok

Minden csomópont tiszta függvény: az állapotot olvassa, a befecskendezett függőségeket (LLM,
kereső, eszközök) hívja, és részleges állapotfrissítést ad vissza. Mindegyik pontosan egy
nyomkövetési eseményt (`TraceEvent`) fűz a `trace` mezőhöz.

| # | Csomópont | Miért létezik | Bemenet (állapotmezők) | Kimenet | LLM-hívás |
|---|---|---|---|---|---|
| 1 | `guard_input` | Az egyetlen kapu, amelyen át szöveg a modellhez juthat: itt történik a személyes adatok maszkolása, a védett tulajdonságok eltávolítása, az injekciógyanús sorok megjelölése és a hosszkorlátok ellenőrzése. | `request` | `masked_message`, `masked_cvs`, `pii_report`, `input_status` | 0 |
| 2 | `plan` | A kérés osztályozása és felbontása részfeladatokra; ez az ágens autonóm döntése. A modell javasol, a kód ellenőrzi és fordítja le végrehajtható tervvé. | `masked_message`, `request.cv_ids`, `request.session_occupation_uri`, `request.intent_hint` | `plan` | 1 (0, ha a felület gombja küldi a szándékot) |
| 3 | `resolve_occupation` | A munkaköri szövegből ESCO-foglalkozásjelöltek a RAG-algráffal. | `masked_message`, `plan.job_title` | `occupation_rag`, `rag_traces` | 0 (+1 újrafogalmazás, ha az első keresés `insufficient`) |
| 4 | `select_occupation` | A foglalkozás rögzítése: automatikusan csak determinisztikus pontos címkeegyezésnél (`exact`), ha a munkakörnév a felhasználó szövegében is szerepel (Q96); minden más esetben **visszakérdez** az 5 jelöltből (`interrupt`, zárt választék, LLM nélkül; STATUS Q31, Q43); korábbi választásnál újrahasznosít. Betölti a foglalkozás készséglistáit. | `occupation_rag`, `request.session_occupation_uri` | `selected_occupation`, `clarification` | 0 |
| 5 | `assess_candidate` | Jelöltenként, **párhuzamosan** (`Send`): készségek kinyerése sorhivatkozással, a hibás elemek kiszűrése kóddal, ESCO-normalizálás a RAG-algráffal, háromállapotú készséglista a korábbi megerősítésekkel (ADR-013). | `CandidateTask` (cv_id, maszkolt CV, foglalkozás, mód, megerősítések) | `candidates` (reducerrel összefésülve), `rag_traces` | jelöltenként 2 (0, ha a kinyerés a gyorsítótárban van) |
| 6 | `prepare_interview` | Kérdések azokra a készségekre, amelyekre nincs bizonyíték a CV-ben; a kért nap ellenőrzése (8.4), közös időpont keresése, meghívó-piszkozat sablonból. | `candidates`, `selected_occupation`, `plan.constraints` | `interview` | 1 |
| 7 | `approve_and_send` | **Sárga lámpa**: a piszkozatot ember hagyja jóvá (`interrupt`); csak jóváhagyás után hívja a küldő eszközt. | `interview` | `approval`, `sent` | 0 |
| 8 | `compose_answer` | Magyar nyelvű válasz: a strukturált részek (táblázatok, URI-k) sablonból. Rövid LLM-összefoglaló csak `job_profile` esetén, a hivatkozásokat kód ellenőrzi (8.3); jelöltről vagy önéletrajzról a modell nem ír (STATUS Q107, Q109). | minden eredménymező, `errors` | `answer`, `status` | 0–1 |

A **részfeladatokra bontás** a `plan` kimenete: például „foglalkozás keresése → 3 önéletrajz
értékelése (független, párhuzamos) → interjú-előkészítés → jóváhagyás”. A **független
végrehajtás** a `Send`-del indított jelöltenkénti ágakban történik; az eredményeket egy
determinisztikus reducer fésüli össze (S2 mérés: a következő csomópont egyszer fut le, a
sorrend stabil). A **köztes eredmények** (RAG-találatok, kinyert készségek, készséglisták,
időpontok, piszkozat) az állapotban maradnak, a felület ezeket mutatja.

A `plan` csomópont a modell kimenetét nem futtatja vakon. A modell csak négy dolgot ad meg: a
szándékot, egy rövid munkakörnevet (`job_title`, STATUS Q45), a megcélzott jelöltet és az interjú
megkötéseit (például „jövő kedd délután”). A kód

- ellenőrzi, hogy a szándék az engedélyezett halmazban van-e, és megvan-e hozzá a szükséges bemenet
  (CV, munkakör);
- a megkötéseket csak `interview_prep`-nél tartja meg, és összeveti az üzenet szövegével (8.4);
- a keresés szövegét maga állítja elő: `job_profile`-nál a felhasználó teljes maszkolt üzenete,
  különben a `job_title`;
- a megcélzott jelöltet sorszámból fordítja vissza: a modell csak `cv-1`, `cv-2` címkéket lát, valódi azonosítót nem;
- ebből állítja össze a részfeladatok listáját.

Érvénytelen kimenetnél egy javítási kísérlet jön, utána biztonságos alapértelmezés (sablonos „nem
értettem” válasz).

### 4.3 Feltételes útvonalak

Minden útválasztó függvény determinisztikus kód, amely állapotmezőket olvas. A modell legfeljebb
egy címkét javasol (`plan.intent`), amelyet a router az engedélyezett halmazzal vet össze.

| Honnan | Feltétel | Hová |
|---|---|---|
| `guard_input` | `input_status == "rejected"` (üres, túl hosszú, túl sok CV, olvashatatlan fájl) | `compose_answer` |
| `guard_input` | egyébként | `plan` |
| bármelyik | végzetes hiba (`errors` bármelyik eleme `fatal`) | `compose_answer` |
| `plan` | `intent == out_of_scope` | `compose_answer` |
| `plan` | a szándékhoz hiányzik a CV vagy a munkakör, vagy az interjúhoz több CV közül nincs megnevezve a jelölt | `compose_answer` (megmondja, mi hiányzik) |
| `plan` | `job_profile`, vagy `cv_match` / `interview_prep` új munkakörnévvel (`job_title`) | `resolve_occupation` |
| `plan` | `cv_match` vagy `interview_prep`, nincs új munkakörnév, de van `session_occupation_uri` | `select_occupation` |
| `plan` | `request.reselect` („módosítom”), bármelyik fenti szándéknál | `resolve_occupation` (a listához új találatok kellenek) |
| `plan` | `cv_skills` | `assess_candidate` × N (`Send`) |
| `resolve_occupation` | `occupation_rag.verdict == "insufficient"` (az újrapróbálás után is) | `compose_answer` („nem találtam megbízható ESCO-egyezést”) |
| `resolve_occupation` | `exact` vagy `ambiguous` | `select_occupation` (`exact`: elfogad, de „módosítom”-mal felülírható; `ambiguous`, `reselect`, vagy ha a `job_title` nincs a szövegben: visszakérdez) |
| `select_occupation` | a felhasználó az „egyik sem” lehetőséget választotta | `compose_answer` |
| `select_occupation` | `job_profile` | `compose_answer` |
| `select_occupation` | `cv_match` CV-vel | `assess_candidate` × N (`Send`) |
| `select_occupation` | `interview_prep` CV-vel | `assess_candidate` × 1 (`Send`, csak a megnevezett jelölt) |
| `select_occupation` | `interview_prep` CV nélkül | `prepare_interview` (a kötelező készségekre kérdez) |
| `assess_candidate` | `interview_prep` | `prepare_interview` |
| `assess_candidate` | egyébként | `compose_answer` |
| `prepare_interview` | nincs értékelhető jelölt, vagy nincs közös időpont | `compose_answer` |
| `prepare_interview` | van piszkozat | `approve_and_send` |
| `approve_and_send` | mindig (jóváhagyva, elutasítva) | `compose_answer` |

Egy interjú egy jelöltről szól (STATUS Q118). Több CV-nél az üzenetben megnevezett jelöltet kód olvassa ki („a B
jelölttel”, „a második önéletrajz”); ha nincs ilyen, a válasz visszakérdez, és semmilyen CV-feldolgozás nem indul.

Három emberi pont van. Kettő megállítja a futást (`interrupt`), a harmadik a futás után jön:

- **Visszakérdezés** (`select_occupation`): akkor szakít meg, ha a RAG-ítélet `ambiguous`, azaz
  minden esetben, amikor nincs pontos címkeegyezés (pontszám alapú automatikus elfogadás nincs,
  ADR-006, STATUS Q31). A felhasználó öt felajánlott foglalkozás közül választ (STATUS Q43), vagy az
  „egyik sem” lehetőséget.
  A folytatási érték `{"choice": "<uri>"}` vagy `{"choice": "none"}`. A kód a felajánlott halmazzal
  veti össze; más érték 422-es hibát ad, a
  futás szünetel tovább. Nyílt kérdést (például „melyik munkakörhöz illesszem?”) nem
  `interrupt`tal kezelünk, hanem a válasz végén kérdezünk, és a felhasználó új üzenettel válaszol.
- **Jóváhagyás** (`approve_and_send`): a piszkozatot és annak hash-ét mutatja. Folytatás csak
  `{"decision": "approve" | "reject", "draft_hash": …, "edited_body": …}` értékkel lehetséges;
  küldés csak akkor történik, ha a döntés `approve` és a hash a jelenlegi piszkozathoz tartozik. Ha a
  felhasználó átírta a szöveget, a küldés az átírt piszkozat új hash-ével megy. Az „Időpont: …” sor nem
  írható át (STATUS Q119): olyan időpontra menne meghívó, amelyet a kód nem ellenőrzött. Másik időponthoz új
  kérés kell; a sor hiánya vagy változása 422-es hiba.
- **Készség-megerősítés** (a `cv_match` után, nem `interrupt`; STATUS Q44): a futás a háromállapotú
  listával véget ér, a felhasználó kötegben erősít meg, és kód számol újra (11.3).

Az S2 mérés szerint folytatáskor a megszakított csomópont **az elejéről fut újra**. Ezért mindkét
csomópontban az `interrupt()` előtti rész olcsó, determinisztikus és mellékhatásmentes, a küldés
pedig az `interrupt()` visszatérése után történik, a piszkozat hash-ével idempotensen.

A folytatási értéket az `interrupt(payload, response_schema=…)` ellenőrzi, nem az utána álló kód. Mérés (T-06,
LangGraph 1.3.3): ha a csomópont az `interrupt()` visszatérése után dob hibát, a LangGraph a hibás értéket eltárolja, és
minden későbbi folytatásnál újra azt adja vissza, újraindítás után is. A séma által visszautasított érték nem tér vissza, de
a következő folytatásig a checkpointban marad; ezért az API a folytatás előtt maga is ellenőrzi (T-23).

### 4.4 Futás, szál, munkamenet

Egy felhasználói üzenet egy gráffutás, saját `thread_id`-val; a megszakítás és a folytatás
ugyanazon a szálon történik. A munkamenet (feltöltött CV-k, korábban választott foglalkozás,
megerősített készségek) az API-ban él, és a következő futás bemenetébe kerül
(`request.session_occupation_uri`, `request.cv_ids`, `request.confirmations`). Így a gráf állapotát
nem kell fordulónként visszaállítani, a hozzáfűző reducerek (nyomkövetés, jelöltek) nem keverednek
össze, és a checkpointokban csak egy forduló maszkolt adatai vannak (ADR-011).

## 5. Az állapot sémája

A fő állapot `TypedDict`; a mezők értékei Pydantic-modellek. Minden mezőnek egyetlen író
csomópontja van, kivéve a hozzáfűző reducerrel rendelkező mezőket. A „bemenet” azt jelenti, hogy
az API tölti ki a futás indításakor, és a gráf csak olvassa.

### 5.1 Fő állapot (`AgentState`)

| Mező | Típus | Író | Reducer |
|---|---|---|---|
| `request` | `ChatRequest` (`message_ref`: a nyers üzenet azonosítója az API tárában, `session_id`: a gyorsítótár hatóköre, `cv_ids`, `session_occupation_uri`, `confirmations`, `intent_hint`, `interview_options`: interjúztatók, időtartam, legfeljebb 5 kiemelt készség; `reselect`: a „módosítom” gomb) | bemenet | – |
| `masked_message` | `str` | `guard_input` | felülírás |
| `masked_cvs` | `dict[str, MaskedCv]` (maszkolt, számozott sorok; SHA-256; `injection_lines`, `pii_counts`) | `guard_input` | felülírás |
| `pii_report` | `list[PiiFinding]` (típus, helyőrző, forrás; **érték nélkül**) | `guard_input` | felülírás |
| `input_status` | `InputStatus` (`ok` / `rejected`, ok) | `guard_input` | felülírás |
| `plan` | `Plan` (`intent`, `job_title`, `target_candidate`, `constraints`: csak `interview_prep`-nél, különben `None`; `subtasks`, `source`: `llm` / `hint` / `fallback`) | `plan` | felülírás |
| `occupation_rag` | `RagResult \| None` | `resolve_occupation` | felülírás |
| `selected_occupation` | `OccupationRef \| None` (URI, magyar név, ISCO, kötelező és opcionális készség-URI-k) | `select_occupation` | felülírás |
| `clarification` | `Clarification \| None` (kérdés, opciók, válasz) | `select_occupation` | felülírás |
| `candidates` | `list[CandidateAssessment]` | `assess_candidate` (`Send`-ágak) | `merge_candidates`: `cv_id` szerint egyedi, **feltöltési sorrendben**; itt nincs rangsor |
| `interview` | `InterviewPack \| None` (célzott jelölt, kérdések és forrásuk: `llm` / `template`, a felismert nap visszaigazolása, időpontok, piszkozat, piszkozat-hash) | `prepare_interview` | felülírás |
| `approval` | `ApprovalDecision \| None` | `approve_and_send` | felülírás |
| `sent` | `SendReceipt \| None` | `approve_and_send` | felülírás |
| `answer` | `Answer` (magyar szöveg, szakaszok, ellenőrzött hivatkozások, elvetett mondatok száma és oka, `comparison`: összehasonlítás, vagy `None`, amíg van függő kötelező készség) | `compose_answer` | felülírás |
| `status` | `Literal["done", "no_result", "needs_input", "unavailable", "rejected"]` | `compose_answer` | felülírás |
| `trace` | `list[TraceEvent]` (csomópont, kezdet, vég, LLM-hívások; hívásonként prompt- és kimeneti tokenek, várakozás, javítás, `server_errors`, gyorsítótár-találat; modell) | minden csomópont | hozzáfűzés (`operator.add`) |
| `rag_traces` | `list[RagTrace]` (lekérdezések, kísérletek, találatok pontszámmal, ítélet) | `resolve_occupation`, `assess_candidate` | hozzáfűzés |
| `errors` | `list[ErrorEvent]` (kód, csomópont, üzenet, `fatal`) | bármely csomópont | hozzáfűzés |

A jelöltenkénti ág bemenete nem a teljes állapot, hanem egy `CandidateTask` (`cv_id`, `session_id`, maszkolt CV,
`OccupationRef | None`, megerősítések, mód: `skills_only` vagy `match`). A kimenet a
`CandidateAssessment`:

| Mező | Tartalom |
|---|---|
| `cv_id`, `alias` | „A jelölt”, „B jelölt”… |
| `status` | `ok` / `partial` (egy folytató hívás hibázott) / `unreadable` / `llm_error` |
| `mentions` | a kinyert említések: `line`, a sor szövege, `hu_term`, `en_term`, ítélet, jelöltek koszinusszal |
| `rows` | készségenként egy sor: URI, név, kötelező vagy opcionális, állapot (`confirmed` / `pending` / `not_found`), eredet (`exact` / `user`), bizonyító sorok |
| `unmatched` | az `insufficient` ítéletű említések |
| `unread_lines` | a feldolgozatlan CV-sorok (ADR-013) |
| `drops` | a kód által eldobott elemek száma okonként |
| `gap` | `SkillGapResult` vagy `None` (`skills_only` módban) |

`SkillGapResult`: `essential_matched`, `essential_pending`, `essential_not_found`, ugyanez
`optional_…` előtaggal, és `essential_coverage: float | None`. **A lefedettség `None`, amíg az
`essential_pending` nem üres** (STATUS Q44). Csak az `exact` és az ember által megerősített készség
számít megtaláltnak; a függő soha nem számít hiánynak (ADR-006, STATUS Q32). **Félig olvasott CV-nél
sincs szám** (STATUS Q103): ha egy hívás hibázott, olvasatlan sor maradt, vagy egyetlen készség sem jött ki,
a listák megvannak, de az `essential_coverage` `None`. A `confirmations` a
munkamenetből jön, így egy következő futás már a megerősített állapotból indul.

Nyers személyes adat (név, e-mail, telefonszám, születési dátum) **soha nem kerül az állapotba**,
így a checkpointokba sem. A nyers CV és a nyers üzenet az API tárában marad, a gráf csak az
azonosítójukat kapja (14. fejezet).

A checkpoint csak a felsorolt saját típusainkat tölti vissza (szigorú lista). A LangGraph 1.3.3 a fel nem soroltakat ma csak
naplózza, szigorú módban pedig nyers szótárként adja vissza. A lista teljességét teszt őrzi.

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
| `result` | `RagResult` (ítélet, legfeljebb 5 találat URI-val, címkével, koszinusszal, nyelvjelzővel; `degraded`; `exact` esetén az egyező címke is; `trace`: a kipróbált lekérdezések és találatok, ebből lesz a fő állapot `rag_traces` mezője) | `grade` | felülírás |
| `trace` | `list[TraceEvent]` | minden csomópont | hozzáfűzés |

## 6. A RAG-algráf

### 6.1 Szerkezet

Javító (Corrective RAG) szerkezet: keresés, minősítés, és ha nincs megbízható egyezés,
újrafogalmazás és újrapróbálás, korláttal. Külön lefordított gráf, saját tesztekkel; a fő gráf két
csomópontja hívja, egyetlen függvényen keresztül (`search_esco`, 7. fejezet). Három csomópontból áll; a korábban tervezett `rerank` csomópont az R1 mérés után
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
| `formulate_query` | Első kísérletnél determinisztikus: kisbetűsítés, írásjelek. Foglalkozásnál mindhárom lista ugyanazt a szöveget kapja (4.2), a pontos egyezést a `job_title`-re nézzük; készségnél a magyar lista és a sűrű keresés a `hu_term`, az angol lista az `en_term` alakot. Újrapróbálásnál az LLM magyar és angol kulcsszavas változatot ír (`{"terms_hu": [...], "terms_en": [...]}`), megkapva a sikertelen találatok címkéit is, hogy ne ugyanazt keresse; a magyar szavak a sűrű és a magyar BM25-listába, az angolok az angol BM25-listába mennek. | 0 az első, 1 minden további kísérletnél |
| `hybrid_retrieve` | Három lista, mindegyik top-100: BM25 a magyar címkéken és leíráson (Snowball `hungarian` szótövezés), BM25 az angol címkéken (`english` szótövezés), és sűrű keresés az `intfloat/multilingual-e5-small` fp32 beágyazással (`query: ` előtag) a Qdrantban, **pontos** koszinusz-kereséssel (`exact=True`, ADR-004). Fúzió: fajtánként **súlyozott RRF** (`Σ w / (k + rang)`, állandók lent). Ha `filter_uris` adott, mindhárom lista csak ezen belül keres. Minden találat mellé a sűrű koszinusz is bekerül; ha a találat nincs a sűrű top-100-ban, a tárolt vektorából számoljuk. | 0 |
| `grade` | **Determinisztikus** ítélet, sorrendben: (1) `exact`, ha a lekérdezés pontos címkeegyezés (lent); ha egyezik címkével, de nem `exact`, akkor `ambiguous`; (2) `insufficient`, ha a fúzionált első találat sűrű koszinusza `< tau_low` (az érték a keresés módjától függ, lent); (3) egyébként `ambiguous`, a fúzionált lista első 5 jelöltjével emberi megerősítésre. Qdrant nélkül a (2) lépés kimarad, és az eredmény `degraded` (STATUS Q46; ha marad idő, 19.2). Pontszám alapú „biztos” sáv nincs (ADR-006, STATUS Q31, Q32). | 0 |

Az újrapróbálások számát a `max_attempts` korlátozza, a hurok megállását teszt bizonyítja (S2-ben
ellenőriztük a mintát).

**Állandók.** A konfigurációban vannak, forrásként az R1-gyel és az M1-gyel; az F4 értékelő
készletén **soha nem illesztjük újra őket** (STATUS Q25). Változtatás csak új fejlesztői illesztéssel és
ADR-módosítással.

| Állandó | Foglalkozás | Készség | Forrás |
|---|---:|---:|---|
| Fúziós súly: BM25-hu / BM25-en / sűrű | 0,1 / 0,1 / 1 | 0,5 / 0,5 / 1 | R1 fejlesztői fél (`spikes/reranker/results.json` → `fitted_fusion_deployed`); ADR-004 |
| RRF `k` | 20 | 20 | ugyanott |
| Listamélység fúzió előtt | 100 | 100 | E1/R1 protokoll |
| `tau_low`, teljes katalógus (e5-small fp32 koszinusz) | 0,856 | 0,851 | R1 → `thresholds.dense_cos.*.fit_on_dev.tau_low`, 3 tizedesre kerekítve; ADR-006 |
| `tau_low`, egy foglalkozás készségeire szűrve (`cv_match`, `interview_prep`) | – | **0,835** | M1 (Q50), a két fél értéke közül az alacsonyabb; ADR-013, STATUS Q78 |
| `max_attempts` | 2 | 1 | ADR-006 |
| Felajánlott jelöltek (`ambiguous`) | 5 | 5 | STATUS Q43 |

A `tau_low` csak az e5-small **fp32** koszinuszára érvényes; a qint8 változathoz vagy más
modellhez saját illesztés kell (ADR-008). A 0,835 teljes mondatokra illesztett, a termék rövid
kifejezésekkel keres: új fejlesztői CV-ken kell majd újraillesztni, az M1 12 CV-jén soha (ADR-013).

**Pontos címkeegyezés (`exact`).** A katalógus normalizált címke-indexe (Unicode NFC, kisbetű,
összevont szóközök, levágott szélső írásjelek) a fajta minden magyar és angol, elsődleges és
alternatív címkéjét tartalmazza. A `grade` a lekérdezés normalizált változatait (`raw`, `hu`, `en`)
veti össze vele. `exact` csak akkor, ha az egyező változatok **pontosan egy** fogalomra mutatnak
(és `filter_uris` esetén az a szűrt halmazban van). Foglalkozásnál csak az **elsődleges** magyar vagy
angol címke számít (STATUS Q95); készségnél minden címke. A páros magyar nevek („pincér/pincérnő”, 13 foglalkozás)
mindkét tagja elsődleges névnek számít, ha más foglalkozásnak nincs ilyen címkéje (STATUS Q97); a „titkár” vagy a
„hostess” más foglalkozásnak is neve, ott marad a választás. Ha az egyezés több fogalomra mutat, vagy
foglalkozásnál csak mellékcímkével egyezik, az ítélet `ambiguous`, a küszöbtől függetlenül (akkor is, ha az egyik
bemenet egy foglalkozás elsődleges, a másik egy másik foglalkozás mellékcímkéje), és az egyező
fogalmak állnak a felajánlott jelöltek elején (előbb az elsődleges címkével egyezők, azon belül a
fúzionált sorrend szerint). Ok, a teljes v1.2.1 kiadáson mérve: 3 039 foglalkozásból 570 magyar elsődleges
címkéje más foglalkozásnál is szerepel („könyvelő”: 6), és ebből 566-nál csak egynek az elsődleges címkéje;
fordítva, az „asszisztens” egyetlen foglalkozás mellékcímkéje, és tévesen „reklámügyintéző-asszisztens”
lenne belőle.

Címkeegyezést csak az eredeti bemenet adhat. Az újrapróbálásnál a modell által átfogalmazott szavak csak a
keresésbe mennek: ha köztük véletlenül egy elsődleges címke van, az is csak `ambiguous`, mert a modell tippjét
ember nélkül nem fogadjuk el.

A kereső kimenetét a kód ellenőrzi. Ha egy találat nincs a katalógusban, más fajtájú, vagy kívül esik a szűrőn, akkor az
index nem illik a katalógushoz, és a keresés „nem elérhető” hibát ad, nem hiányos listát.

Az `exact` fogalom az eredmény első helyére kerül, mögötte a fúzionált lista, hogy a felület az
alternatívákat is mutathassa. Foglalkozásnál a
`plan` rövid munkakörnevét (`job_title`) vetjük össze a címkékkel, ezért a pontos egyezés egy hosszú
álláshirdetésen is működik (STATUS Q45); az egyezést kód dönti el, nem a modell. Ha a `job_title` szavai (szótövezve)
nincsenek benne a felhasználó üzenetében, a modell félreolvashatta a munkakört: ilyenkor a `select_occupation` pontos
egyezésnél is visszakérdez (STATUS Q96). Az ilyen munkakörnév nem is pontos keresőkifejezés, csak javaslat
(`proposed_terms`): akkor számít, ha a keresés is megtalálta a foglalkozását. Különben a modell tévedése (a valódi
modellen CV mellett a prompt egyik példája, „recepciós”) a lista élére kerülne (T-52, STATUS Q198). Ilyenkor a
keresés szövege sem a munkakörnév, hanem a felhasználó üzenete, a `cv_match`-ben és az `interview_prep`-ben is:
egy önmagában keresett név mindig megtalálná a saját foglalkozását, és az ellenőrzés üres volna (T-53, STATUS Q200).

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
  A CV-stílusú kifejezéseken a vágás aránya nagyobb (40% és 24% a két CV-készleten). Az M1 szerint a
  szűrt keresésben a katalógus küszöbe a hasznos CV-mondatok 41%-át dobná el, ezért a `cv_match` saját
  értéket kapott (ADR-006, STATUS Q78).
- **Determinisztikus minősítés LLM helyett.** A klasszikus Corrective RAG LLM-mel minősít. CPU-n egy
  ilyen rövid hívás 7–13 másodperc (M1, L2), egy CV-nél 22 említéssel több perc, és egy kis modell
  ítélete kevésbé megbízható, mint egy kalibrált küszöb. A „modell javasol, kód dönt” elv szerint a
  küszöb dönt; az LLM-grader ablációja elhagyható (19.2).
- **Nincs reranker** (ADR-009). Az mMiniLM qint8 elég gyors (0,75 s p50 egy álláshirdetésre), de a
  hit@1 nem javul (−1,1 [−7,8; +6,1] pont); a bge-reranker-v2-m3 a 1,5 s-os korlát 6–10-szerese. A
  helyes válasz a foglalkozás-lekérdezések 86,1%-ában van a top-30-ban, a készség-lekérdezések
  77,0%-ában a top-10-ben: ez a plafon a visszakeresés, nem a sorrend hibája.
- **Két üzemmód.** Foglalkozás-keresésnél egy újrapróbálás megengedett (legfeljebb +1 LLM-hívás).
  Készség-normalizálásnál nincs újrapróbálás: egy önéletrajzban átlag 22 említés van (M1: 14–30),
  ennyi LLM-hívás percekig tartana. Helyette a CV-kinyerő hívás eleve megadja minden említés magyar és
  angol alapalakját (`hu_term`, `en_term`), és ezzel keresünk.
- **Szűrt keresés illesztéskor.** Egy foglalkozásnak átlagosan kb. 43 kapcsolt készsége van (S1).
  Illesztési módban (`cv_match`, `interview_prep`) a készség-normalizálás csak a célfoglalkozás
  készségei között keres: ez gyorsabb, pontosabb, és a lefedettséghez pontosan ez kell.
  `cv_skills` módban a teljes készségkatalógusban keresünk. A súlyokat szűretlen keresésen
  illesztettük, és a szűrtben is ezeket használjuk; a szűrt mód küszöbe az M1-ből jön.
- **Csak a pontos egyezés és az emberi megerősítés számít.** Az `ambiguous` találatot a felület
  „megerősítésre vár” jelzéssel, a CV sorával mutatja. Az M1-ben CV-említésnél a pontos egyezés ritka
  (265-ből 3), ezért megerősítés előtt nem közlünk lefedettséget (11.3). A kifejezést a modell választja, ezért az
  `exact` csak akkor számít megerősítésnek, ha a kifejezést, szótő szerint, a hivatkozott CV-sor is tartalmazza
  (egy- és kétszavas kifejezésnél minden szót, hosszabbnál legalább a szavak felét; a kétbetűs neveket, mint a `C#` vagy a
  `3D`, mindig); különben az az egy készség megerősítésre vár (STATUS Q105, Q110, Q112).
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
| `search_esco` | visszakeresés (a RAG-algráf) | `query: str`, `kind`, `filter_uris: list[str] \| None`; `exact_terms` (a pontos egyezéshez: `job_title`, illetve a magyar és az angol kifejezés), `en_query` (az angol listának), `proposed_terms` (a modell javasolta, a felhasználó szövegében nem szereplő címke: csak akkor nevez meg fogalmat, ha a keresés is megtalálta; T-52, STATUS Q198) | `RagResult` | nincs index → `ToolUnavailable` |
| `esco_lookup` | katalógus-lekérdezés | `uri: str` | `Occupation` vagy `Skill` (címkék, leírás, kötelező/opcionális készségek) | ismeretlen URI → `UnknownUri` |
| `skill_gap` | **számítás** | `occupation_uri`, `confirmed_uris: set[str]`, `pending_uris: set[str]` | `SkillGapResult` (5.1): `essential_matched`, `essential_pending`, `essential_not_found`, ugyanez `optional_…`; `essential_coverage` (0–1, 3 tizedes), vagy `None`, ha van függő kötelező készség | ismeretlen foglalkozás → `UnknownUri`; ismeretlen készség-URI-k kihagyva és listázva. A gráf és az API a `gap_of_rows(…, complete=…)` burkolót hívja, amely félig olvasott CV-nél elveszi a számot (Q103) |
| `compare_candidates` | **számítás** | jelöltenként `SkillGapResult` | sorrend a kötelező lefedettség szerint, holtversennyel; `None`, ha kettőnél kevesebb jelölt van, vagy bármelyiknél `None` a lefedettség | – |
| `find_interview_slots` | **számítás** | interjúztatók foglaltsága, munkaidő (08:00–17:00, Europe/Budapest), időtartam (alap 60 perc), puffer (15 perc), időablak (alap: 14 nap), jelölti megkötés (pl. kedd délután; délelőtt 8–12, délután 12–17 óra), magyar munkaszüneti napok | legfeljebb 3 `Slot` (kezdet, vég, résztvevők), kezdés szerint rendezve | nincs közös idő → üres lista (nem hiba) |
| `extract_cv_text` | átalakítás | PDF (≤ 2 MB, ≤ 5 oldal) vagy szöveg | nyers szöveg + oldalszám | titkosított, kép alapú, túl nagy → `UnreadableDocument` |
| `draft_invitation` | **sablon** | jelölt-alias, foglalkozás neve, időpont, interjúztatók, helyszín/online | `InvitationDraft` (`draft_id`, tárgy, törzs, címzett-helyőrző, `draft_hash`) | – |
| `send_invitation` | **mellékhatás** (mock outbox) | `draft_id`, `draft_hash`, `ApprovalDecision` | `SendReceipt` (időbélyeg, outbox-azonosító) | nincs jóváhagyás vagy eltérő hash → `ApprovalRequired`; ismételt hívás ugyanazzal a hash-sel → az első nyugtát adja vissza |

**Összehasonlítás.** A `compare_candidates` csak a kötelező lefedettséget nézi, súlyozott pontszám
nincs, mert az önkényes súlyokat kívánna. Azonos értéknél holtverseny van: az opcionális készségek
mellette láthatók, de nem döntenek, mert a megerősítésük nem kötelező (11.3).

**Interjúkérdések.** Minden `not_found` készség kap kérdést (STATUS Q69). Alapból **sablonból**, LLM
nélkül („Dolgozott már olyan helyzetben, ahol erre volt szükség: {készség}? Mondana rá példát?”); ez
jelenik meg a `cv_match` eredményében. Az `interview_prep` útvonalon a modell **legfeljebb öt**
készségre ír a munkakörhöz szabott kérdést; az ötöt a felhasználó választhatja ki, alapból a kötelező
készségek közül az első öt, név szerint. Az M1-ben ugyanis egy CV-nél átlagosan 10,6 kötelező
készségre nem volt javaslat: ennyi kérdés megírása több mint két perc volna. A modell kérdéseit a kód
ellenőrzi: létező sorszám, egy készséghez egy kérdés, és nem kérdezhet védett tulajdonságra
(tiltott kifejezések listája: kor, család, gyerek, egészség, vallás és társaik; kifejezésre illeszt, nem
szótőre, hogy a „Korábban dolgozott…” ne essen ki). Amelyik megbukik, annak a
helyére a sablon kerül. A még megerősítésre váró készségekre nem készül kérdés; az interjú-lap kiírja,
hány ilyen van, és ha a felhasználó „Nem bizonyítja” döntést hoz, a következő futásban azok is kapnak.

A meghívó-piszkozatot nem az LLM írja: egy hivatalos levélben nincs helye kitalált részletnek, és a
sablon nulla LLM-hívás. A minta-naptárak hetente ismétlődnek, így a bemutató bármelyik napon
működik. A `send_invitation` a címzett valódi adatait csak a küldés pillanatában, a
CV-tárból oldja fel; az LLM ezeket soha nem látja.

## 8. Az LLM-réteg

Modell: `gemma3:4b-it-q4_K_M` (ADR-007). **Egy interfész, több háttér** (`local-llm` skill):
`generate_structured(prompt, schema)` és `generate_text(prompt)`; háttér: `ollama` (valódi) és
`mock` (determinisztikus, tesztenként szkriptelt). A `mock` csak teszt, demó és terheléses alapmérés
módban indulhat, és a felület ilyenkor jól látható „MOCK” jelzést mutat. Demó és terheléses módban
a mock szkript nélkül, egyszerű szabályokkal válaszol a kérés szövegéből, így a termék modell nélkül is
végigmutatható.

- **Strukturált kimenet** az Ollama `format` mezőjében átadott JSON-sémával, Pydantic
  validációval, legfeljebb egy javítási kísérlettel (ADR-002).
- **Beállítások:** `temperature=0`, `seed=42`, `num_ctx=4096`, `num_thread=4`. Ez **nem** ad
  bájtra azonos kimenetet (M1: négy azonos hívás négy különböző szöveg), ezért semmilyen garancia
  nem épül rá (ADR-007). Minden futás rögzíti a modell címkéjét és teljes digestjét.
- **Promptok** verziózott fájlokban (`prompts/<név>.v<n>.md`); a kimeneti nyelvet a prompt
  kimondja. Az állandó rész elöl áll, a változó a végén. Ez ma nem gyorsít, mert a
  prompt-gyorsítótár ki van kapcsolva (ADR-012), de a visszakapcsolásához kell.
- **Nem megbízható szöveg címkézve** kerül a promptba (`<cv>…</cv>`, `<message>…</message>`),
  azzal az utasítással, hogy adatként kezelje. A blokkot egy közös függvény (`tagged`) készíti, amely a szövegben a
  `<` és `>` jelet kicseréli, így a szöveg nem tudja lezárni a saját blokkját. Ez nem garancia, csak
  kockázatcsökkentés; a garanciát kód adja (14.2).

### 8.1 Hívások, tokenkeretek, időkorlátok

Referenciagép, gemma3. „Idő”: a kinyerésnél mért átlag (M1, 12 CV), a többinél a képlet az L2
sebességével (36 / 8,8 token/s) és az L1-ben mért tokenszámokkal. „Időkorlát”: 2 × (prompt / 36 +
`num_predict` / 8,8), 10 s-ra felkerekítve, de legalább 30 s (ADR-012); a kód a tényleges prompthosszból számolja (a hívás
előtt becslés: karakter / 2,87).

| Prompt | Csomópont | Kimenet | Mért prompt / kimeneti token | `num_predict` | Idő | Időkorlát |
|---|---|---|---:|---:|---:|---:|
| `plan.v1` | `plan` | `intent`, `job_title`, `target_candidate`, `constraints` | 501 / 58 (L1, 5 eset) | 120 | 20 s | 60 s |
| `rewrite_query.v1` | RAG `formulate_query` | `{"terms_hu", "terms_en"}` | 263 / 49 (L1, 2 eset) | 80 | 13 s | 40 s |
| `extract_skills.v3`, első hívás | `assess_candidate` | `{"skills": [{line, hu_term, en_term}]}`, legfeljebb 15 | 1 232 / 463 (M1, 12 CV) | 640 | **80 s** | 220 s |
| `extract_skills.v3`, folytató hívás | `assess_candidate` | ugyanaz, az olvasatlan sorokra | 619 / 248 (M1, 11 CV) | 640 | **39 s** | 180 s |
| `interview_questions.v1` | `prepare_interview` | `{"questions": [{n, question}]}`, legfeljebb 5 | 342 / 294 (L1, 1 eset, 3 kérdés) | 400 | 43 s | 110 s |
| `summary.v1` | `compose_answer` | legfeljebb 80 szavas magyar szöveg `[n]` hivatkozásokkal | 772 / 123 (P1, 10 eset) | 240 | 35 s | 100 s |
| `repair_json.v1` | strukturált hívás után | ugyanaz a séma | eredeti prompt + hibás válasz + ~50 | eredeti | – | képlettel |

Négy szabály tartja kicsiben a hívásokat:

- **A munkaköri szöveget nem a modell másolja ki.** Az L1-ben a gemma3 a „Szakácsot keresünk egy
  40 fős étterembe, főzés, beszerzés, HACCP” mondatból csak ennyit adott vissza: „főzés, beszerzés,
  HACCP”. Egy hosszú hirdetés másolása ráadásul túllépné a 120 tokenes keretet. Ezért a `plan`
  csak a rövid `job_title`-t adja (STATUS Q45), a keresés szövege a felhasználó maszkolt üzenete.
- **A modell sorszámot kap, nem URI-t.** Egy ESCO-URI kb. 70 karakter. A tények és a készségek `n`
  sorszámmal mennek a promptba, az URI-t kód teszi vissza. Az öt kérdés így várhatóan belefér
  abba, amennyibe az L1-ben három került (becslés).
- **Legfeljebb 12 tény** megy egy összefoglalóba; a teljes lista a táblázatban van. Minden tény
  saját sorszámot kap, a darabszámok is. A tények csak a foglalkozásról szólnak, jelöltről soha (8.3).
- **Bemeneti korlátok:** üzenet legfeljebb 3 000, CV maszkolás után legfeljebb 6 000 karakter. A
  kinyerő prompt hossza az M1 adatain `374 + karakter / 2,87` token; 6 000 karakternél a prompt, a
  javítási kísérlet és a kimenet még együtt belefér a 4 096 tokenes ablakba. A hosszabb CV-t a
  `guard_input` elutasítja, mert egy csendben levágott promptból hiányos eredmény jönne.

### 8.2 A kliens szabályai

| Esemény | Mit tesz a kliens |
|---|---|
| Több hívás egyszerre (3 CV) | A kliens saját sorában várnak; egyszerre annyi megy ki, amennyi az `OLLAMA_NUM_PARALLEL` (alapból 1). Az időkorlát a kiküldéskor indul, a várakozás külön mező a nyomkövetésben (`queue_ms`). |
| HTTP 5xx (például az ismétlési hurok, ADR-007) | **Egy** azonnali újrapróbálás ugyanazzal a kéréssel. A második 5xx után zárt hibázás, javítási kísérlet nélkül. Minden 5xx bekerül a nyomkövetésbe (`server_errors`: kód, hibaüzenet, elvesztett idő), és az „ágens lépései” panelen is látszik (STATUS Q73). |
| Időtúllépés, kapcsolati hiba, 4xx | Zárt hibázás, újrapróbálás nélkül. |
| Érvénytelen JSON vagy séma, levágott válasz | Egy javítási kísérlet, utána a csomópont biztonságos útja (13. fejezet). Az ellenőrzés szigorú: nincs típusátalakítás (`"1"` nem szám), nincs `NaN`, kétszer megadott kulcs vagy a JSON után álló szöveg. Ha a javító hívás már nem férne bele a `num_ctx`-be, az is érvénytelen kimenet. |
| A prompt és a kimeneti keret együtt nem fér bele a `num_ctx`-be | A hívás el sem indul; hiba. |
| Induláskor | Egy rövid bemelegítő hívás; a `/ready` csak utána igaz (hideg betöltés: 14 s, L2). |

### 8.3 Hivatkozás-ellenőrzés

Az összefoglaló promptja azt kéri, hogy **egy mondat egy tényt** mondjon, a saját `[n]` hivatkozásával
(STATUS Q62, Q108). A P1 mérésben így 47 mondatból 47 maradt meg, a több tényt sűrítő első prompttal 29-ből
14. A garanciát kód adja.

**Tényállító mondat** az összefoglaló **minden** mondata. A modell nem írhat köszönést, átvezetést
vagy kérdést: ha ilyen kell, a sablon írja. Így a kódnak nem kell értenie a mondatot ahhoz, hogy
eldöntse, kell-e hozzá forrás.

1. **Mondatokra bontás.** Mondathatár a `.`, `!`, `?` vagy `…`, ha szóköz és nagybetű, számjegy vagy
   `[` követi, és a sortörés. Nem határ a tizedesjegy és egy rögzített lista rövidítései („pl.”,
   „kb.”, „stb.”, „ún.”, „ill.”, „max.”, „min.”, „dr.”). A mondatvégi írásjel után álló `[n]` az előző
   mondathoz tartozik. Kétes helyen (`[1]. a jelölt…`, „stb.” után nagybetű, egész szó után kisbetű vagy
   hiányzó szóköz: „vezető.szakács”) a kód bont, mert egy kihagyott határ miatt a forrás nélküli állítás
   a szomszéd hivatkozása mögé bújna. A láthatatlan karaktereket a bontás előtt törli.
2. **Megtartás.** Egy mondat csak akkor marad, ha mind az öt feltétel igaz:
   - van benne legalább egy `[n]`;
   - minden `[n]` létezik a promptba adott tények között;
   - a benne lévő minden szám (a hivatkozások kivételével) előfordul valamelyik hivatkozott tény
     szövegében; a betűvel írt szám is („négy”), a rész („harmada”) és a törtek számpárként (`2/4` nem
     `4/2`). Az „egy” csak időegység előtt szám („egy éve”). A mértékegységet nem veti össze;
   - írásjellel végződik (a félbeszakadt utolsó mondat kiesik);
   - nincs benne tiltott kifejezés (14.3). Ez lista: a rajta nem szereplő megfogalmazás átjut.
3. Minden más mondatot a kód **elvet**, és az okával együtt a nyomkövetésbe ír
   (`no_citation`, `unknown_citation`, `unsupported_number`, `truncated`, `forbidden_phrase`).

A szám-szabály az L1-ből jön: a gemma3 ezt írta: „a kötelező készségek 2/4 részét tartalmazza [4]”,
de a [4] egy készség neve volt, nem a lefedettség. A hivatkozás létezett, mégsem támasztotta alá az
állítást. Az L1 két gemma3-összefoglalójának hat mondatából ez a szabály kettőt vetne el.

**Mit lát a felhasználó?** A táblázat mindig ott van, az kódból készül. Az összefoglaló alatt:

- ha maradt mondat: „Az összefoglalóból N mondatot kihagytam, mert nem volt mögötte ellenőrizhető
  forrás.”
- ha egy sem maradt: „Az összefoglalót nem tudtam forrással alátámasztani, ezért csak a táblázatot
  mutatom.”

Az elvetett mondat szövegét nem tároljuk és nem küldjük ki, csak az okát (a 0 hőmérséklet és a rögzített mag miatt a hívás megismételhető). Az összefoglaló nem szavanként
jelenik meg, hanem egyben, az ellenőrzés után. **Amit a kód nem tud ellenőrizni:** hogy a
mondat szavai valóban azt mondják-e, amit a hivatkozott tény. Ezt az F4 méri (hűség, 15.2).

A modell szövegében nem állhat link vagy e-mail-cím. Ezeket a kód a mondatokra bontás **előtt** keresi meg, mert egy
cím pontjai mondatvégnek látszanak, és a vége önálló mondatként bent maradna.

**Ezért nem ír a modell személyről**, sem a jelöltek összevetésében, sem a `cv_skills` listájában (STATUS Q107, Q109). Az ellenőrző a számot a tényhez köti, nem ahhoz,
akiről a mondat szól. A P1 mérésben a jelöltekről írt 27 megtartott mondatból 6 hamis volt vagy rossz jelöltet
nevezett meg („A Z jelölt 23-at, a B jelölt 10-et…”, miközben a B-nek volt 23, Z pedig nem létezett). Egy foglalkozás
adatlapján minden szám ugyanarról szól, ott nincs mit felcserélni. A jelöltek számait és sorrendjét sablon írja ki (11.3).

### 8.4 Megkötések az interjúhoz

A `plan` megkötéseit (nap, napszak, hét) a kód csak `interview_prep` szándéknál használja, más
szándéknál törli (STATUS Q56): az L1-ben a qwen3-instruct akkor is kitöltötte őket, amikor senki
nem kérte. A gemma3 pedig a „jövő hét keddre” kérésből hétfőt olvasott ki. Ezért:

- **A kód a szövegből ellenőriz.** Egy rövid szótár a napok, napszakok és hetek magyar alakjaival
  („kedd”, „délután”, „jövő hét”) megnézi a felhasználó üzenetét. Ha egyértelmű szót talál, az az
  érték, akkor is, ha a modell mást mondott (az eltérés a nyomkövetésbe kerül). Ha a modell olyat
  ad, amire nincs szó az üzenetben, az érték kiesik. Ha több nap is szerepel, a kód egyiket sem
  választja, és minden napon keres.
- **A felhasználó visszaigazolja.** A válasz és a jóváhagyási lap kiírja: „Így értettem: jövő hét
  kedd, 2026. december 22.”, a dátummal együtt. A hét hétfőn kezdődik. A küldést ennek ismeretében
  hagyja jóvá.

## 9. LLM-hívások útvonalanként

CPU-n a késleltetést szinte teljesen az LLM-hívások száma és mérete határozza meg, ezért minden
útvonalra rögzítjük.

### 9.1 Hívásszámok

„Alap” a szokásos út; „max” minden javítással, újrafogalmazással és folytató hívással. A szokásos
kinyerés **két hívás**: a folytató hívás az M1 12 CV-jéből 11-nél kellett (ADR-013). A legrészletesebb CV-knél egy
harmadik is indul (STATUS Q104); ez CV-nként +1 hívás és kb. 1 perc, mérve 57,5 s. Egy 5xx utáni
újrapróbálás bármelyik híváshoz egyet adhat hozzá; ezt a táblázat nem számolja (az M1 26 kinyerési
hívásából egyszer fordult elő).

| Útvonal | Alap | Max | Miből áll |
|---|---:|---:|---|
| Elutasított bemenet | 0 | 0 | sablonos válasz |
| `out_of_scope` | 1 | 2 | `plan`; a válasz sablon |
| `job_profile` | 2 | 5 | `plan`, `summary`; max: +2 javítás, +újrafogalmazás. A foglalkozás-választás LLM nélküli, a folytatás nem futtatja újra a `plan`-t |
| `cv_skills`, N CV | 2N + 1 | 6N + 2 | `plan`, CV-nként kinyerés + folytatás; összefoglaló nincs |
| `cv_match`, N CV | 2N + 1 | 6N + 4 | `plan`, kinyerések; összefoglaló nincs. A megerősítés után a számok LLM nélkül készülnek |
| `interview_prep`, 1 CV | 4 | 12 | `plan`, kinyerés + folytatás, kérdések; a piszkozat és a válasz sablon |
| `interview_prep`, CV nélkül | 2 | 6 | `plan`, kérdések a foglalkozás kötelező készségeire |
| Gombbal indított szándék (`intent_hint`) | −1 | −2 | a `plan` LLM nélkül fut |
| Kész kinyerés a gyorsítótárban | −2N | −6N | |
| LLM nem elérhető | 0 | 0 | sablonos „átmenetileg nem elérhető” válasz |

Az összefoglaló három útvonalról kikerült. A `cv_match`-ben a modell hamis mondatot is írt a jelöltekről,
amelyet a kód nem tud kiszűrni (8.3); az összehasonlító szakasz sablonból ugyanazt megmondja. A
`cv_skills`-nél ugyanez a veszély, és a táblázat ott is mindent tartalmaz. Az
`interview_prep`-nél a felhasználó a kérdéseket és a piszkozatot már látta, amikor jóváhagyta;
utána 35 s várakozás egy ismétlésért rossz csere.

Nem LLM-munka: `job_profile` 1–2 lekérdezés-beágyazás; `cv_match` CV-nként kb. 22 (M1: 14–30
említés). Az M1-ben egy CV összes keresése 0,1–0,2 s volt; az LLM-hívások mellett elhanyagolható.

### 9.2 Késleltetés

Referenciagép (i7-1165G7, 4 mag, 16 GB, 6 GB-os WSL VM), gemma3, betöltött modell, emberi várakozás
nélkül. **A kinyerés mért** (M1: CV-nként átlag 122 s, 75–231 s), a többi hívás a képletből jön
(8.1). Az egész útvonalat egyben az F4 méri először.

| Útvonal | Új CV-kkel | Kész kinyeréssel | Az első tervben becsült |
|---|---:|---:|---:|
| `out_of_scope` | 20 s | 20 s | 23 s |
| `job_profile` | 55 s (újrafogalmazással 68 s) | 55 s | 50 s |
| `cv_skills`, 1 CV | 2,4 perc | 20 s | 2 perc |
| `cv_match`, 1 CV, a listáig | 2,4 perc | 20 s | – |
| `cv_match`, 3 CV, a listáig | **6,5 perc** (a szélső CV-kkel 4,1–11,9) | 20 s | 4,5 perc |
| `interview_prep`, 1 CV | 3,1 perc | 63 s | 2,7 perc |
| `interview_prep`, CV nélkül | 63 s | 63 s | – |
| **Súlyozott átlag** (a 16.1 keveréke) | **3,0 perc** | **38 s** | – |

A gombbal indított kérés még 20 s-mal rövidebb, mert kimarad a `plan`. Az 1. fejezet nem tűzött ki
késleltetési célt, ezért itt nincs elvétett cél; az első terv három CV-s becslése viszont optimista
volt. Az ADR-007 táblázatában szereplő 147 s azért kisebb, mert ott még nem volt folytató hívás.

### 9.3 Mi következik ebből

- **A fő szűk keresztmetszet a CV-kinyerés.** Egy CV-s kérésnél az idő 85%-a, háromnál 95%-a. A
  kinyerésen belül kb. kétharmad a dekódolás.
- **A párhuzamosság a gráfban valódi, a gépen nem.** A `Send`-ágak egyszerre indulnak, de egy
  Ollama-példány egyszerre egy kérést dolgoz fel. Két párhuzamos szál csak 16%-kal adna több
  decode-ot, és közben minden kérést lassítana (L2), ezért a hívások sorban mennek. GPU-n vagy több
  példánnyal ugyanez a gráf valóban gyorsul.
- **A gyorsítótár a legnagyobb nyereség** (STATUS Q82): a bemutató CV-k kinyerése a telepítéskor
  elkészül, és egy munkamenetben ugyanaz a CV másodszor már nem hív LLM-et.
- **A felület előre szól.** CV-feldolgozás előtt kiírja a becsült időt (új CV-nként kb. 2 perc), és
  minden jelölt eredményét megmutatja, amint kész.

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
   legfeljebb 6 párhuzamosan, újrapróbálással). Mért futás (E0): 17 013 kérés, 28 perc, 0 hiba. A
   termék letöltője ennek a kódját veszi át; a telepítéshez nem kell futtatni, csak új kiadásnál.
   Ellenőrzés: az egyedi URI-k száma egyezik az API által jelentett összeggel (S1: a `/search`
   `offset`-je oldalszám, nem elemsorszám, és ez csendben hiányos listát adhat). Kimenet:
   fogalmanként egy JSON a `data/raw/esco/v1.2.1/` alatt (az E0 elrendezése) és egy manifest (kiadás, dátum, kérésszám, fájlonkénti
   SHA-256).
2. **Normalizálás** (`normalise`): csak a `hu` és `en` mezők és a metaadatok maradnak. A
   Pydantic-rekordok: `Occupation` (URI, ISCO-kód, nevek, alternatív nevek, leírás nyelvenként,
   kötelező és opcionális készség-URI-k), `Skill` (URI, típus, újrahasznosítási szint, nevek,
   leírás). Ha a magyar név vagy leírás hiányzik, az angol kerül a helyére `lang=en` jelöléssel,
   soha nem csendben; az alternatív nevek csak akkor, ha a fogalomnak magyar neve sincs (a készségek 86%-ának nincs magyar
   szinonimája, ez nem hiány). A v1.2.1-ben egyetlen mező sem szorul tartalékra. A kétszer (kötelezőként és opcionálisként is) felsorolt kapcsolatnál a
   kötelező nyer.
3. **Ellenőrzés** (`verify`): darabszámok (3 039 / 13 939), hivatkozási integritás (minden
   kapcsolt készség-URI létezik), nyelvi lefedettségi táblázat (S1 számaival összevetve).
   Eltérésnél a betöltés hibával áll le.
4. **Snapshot**: a normalizált `hu`+`en` részhalmaz egy tömörített JSONL-fájlba
   (`data/snapshot/esco-v1.2.1-hu-en.jsonl.gz`) manifesttel. Az alkalmazás és a bíráló ebből
   indul, nem a 28 perces letöltésből (a snapshot a repóba kerül, 7,6 MB gzip; STATUS Q7).
5. **Katalógus**: `data/index/catalogue.sqlite` (fogalmak, címkék, kapcsolatok), csak olvasható
   az API számára. Az URI-validálás és a `skill_gap` ebből dolgozik.
6. **Lexikai index**: fajtánként két BM25-index, összesen négy fájl (`bm25s`, PyStemmer `hungarian` és `english`; a
   mezőket a 6.3 adja; a szóstatisztika fajtánkénti, ahogy az R1 mérte). Építése mindkét fajtára együtt legfeljebb 1,4 s változatonként (E1).
7. **Sűrű index**: `labels_desc` dokumentumok (6.3) beágyazása az `intfloat/multilingual-e5-small`
   fp32 modellel (ADR-008). A modellfájlt az `ingest --download-model` tölti le egyszer a `./data/models` alá, és a
   SHA-256-ját minden betöltés előtt ellenőrizzük (STATUS Q47). Futás **8 szálon**
   (STATUS Q26: a betöltés egyedül fut), 32-es, hossz szerint rendezett kötegekben. Qdrant-gyűjtemény
   `esco_v1_2_1__<modell>-<revízió>-<pontosság>-<dokumentum>` néven (például
   `esco_v1_2_1__e5small-614241f6-fp32-labels_desc`), 384 dimenzió, koszinusz, pont-azonosító =
   `uuid5(uri)`, payload = metaadatok. Upsert csak megváltozott `content_hash` esetén. Mért költség
   (E1, referenciagép, Docker nélkül): a teljes, 16 978 dokumentumos építés 8 szálon becslés
   szerint 8,1 perc (4 szálon 15,0 perc becsült, 11,8 perc valós a benchmark-dokumentumokon). **A kész
   betöltő mért ideje 9,1 perc, csúcsmemóriája 2,2 GiB** (`docs/measurements/ingest.md`). Ez a 15 perces korlát alatt van, ezért előre számolt
   vektorokat nem szállítunk (STATUS Q16 tartalékútja nem kell). A konténeren belüli sebességet
   a `calibrate` méri.
8. **Jelentés**: darabszámok, idők, lefedettség, a gyűjtemény neve, a beágyazó modell
   azonosítója a manifestben.

A telepítés külön, utolsó lépése a **gyorsítótár-melegítés** (`warm-cache`, STATUS Q82): a bemutató
CV-k készségeit a valódi modell egyszer kinyeri, és az eredmény a gyorsítótárba kerül (ADR-013). Ára
CV-nként kb. 2 perc; kihagyható, mock módban kimarad. Az értékelés nem használja (15.3).

A „skálázható adatintegráció” itt azt jelenti, hogy a forrás cserélhető (`Source` protokoll:
API, snapshot, később az ESCO hivatalos CSV-csomagja), a szakaszok függetlenül futtathatók és
gyorsítótárazhatók. Egy új ESCO-kiadáshoz a kiadás neve és az elvárt darabszámok (`EXPECTED_COUNTS`) változnak, a szakaszok
nem.

## 11. API és felhasználói felület

### 11.1 API (FastAPI)

| Végpont | Leírás |
|---|---|
| `POST /v1/sessions` | Új munkamenet; visszaadja a `session_id`-t. |
| `DELETE /v1/sessions/{id}` | Törli a munkamenetet, a feltöltött CV-ket, a hozzájuk tartozó kinyerési gyorsítótárat, a megerősítéseket és a checkpointokat. |
| `POST /v1/sessions/{id}/cvs` | CV feltöltése (PDF vagy szöveg). Visszaad: `cv_id`, alias, oldalszám, becsült feldolgozási idő. Ugyanaz a szöveg egy munkamenetben másodszor 422, a már feltöltött jelölt betűjelével; a szóközök és a sortörések különbsége nem számít (T-57). |
| `POST /v1/sessions/{id}/messages` | Új üzenet; **SSE-folyamot** ad vissza (lásd lent). Egy munkamenetben egyszerre egy futás mehet, a második kérés 409 (a kérdésre váró futás nem számít futónak). |
| `POST /v1/runs/{thread_id}/resume` | Megszakított futás folytatása (`clarify` vagy `approval` érték, validálva). SSE. |
| `PUT /v1/sessions/{id}/confirmations` | Készség-megerősítések mentése kötegben; LLM nélkül újraszámol, és a friss listát adja vissza (11.3). |
| `GET /v1/sessions/{id}/cvs/{cv_id}/masked` | A maszkolt, számozott CV a megerősítési táblázat mellé (11.3). |
| `GET /v1/runs/{thread_id}` | Futás állapota és teljes nyomkövetése (a terheléses teszt és az értékelés is ezt olvassa). |
| `GET /v1/esco/{kind}?uri=` | Katalógus-lekérdezés a hivatkozások megjelenítéséhez. |
| `GET /v1/outbox` | A „kiküldött” meghívók (mock). |
| `GET /health`, `GET /ready` | Élő-e; kész-e (katalógus betöltve, index elérhető, modell elérhető és bemelegítve, digestek egyeznek). |

SSE-események: `node_start`, `node_end` (időtartam, LLM-hívások, tokenek, újrapróbálások), `rag`
(lekérdezések, találatok pontszámmal, ítélet; `alias`: a jelölt betűjele, ha a keresés egy jelölt CV-jének
kifejezéséé, különben `null`, T-58), `candidate` (egy jelölt eredménye, amint elkészül),
`interrupt` (típus és payload), `final` (válasz, hivatkozások, állapot), `error` (kód, üzenet). A
gráf `astream`-mel fut `updates` és `tasks` módban, `subgraphs=True` mellett, hogy a RAG-algráf
lépései is látszanak (S2: az algráf a hívó csomópont névterében jelenik meg). A `node_end` összegei a
gyorsítótárból jött hívásokat nem számolják. A záró esemény akkor megy ki, amikor a szál már szabad. Ha a kliens bontja a kapcsolatot, vagy
törli a munkamenetet, a futás leáll. A szerver leállásakor a nyitott folyamok 5 másodpercet kapnak, utána a futások leállnak.

### 11.2 Felület (Streamlit)

- **Csevegés** a fő sávban, magyarul.
- **Oldalsáv:** CV-feltöltés (és a beépített szintetikus minták közül választás), interjúztatói
  naptár kiválasztása, a futó modell és a hardverprofil kiírása, gyorsgombok a négy használati
  esetre (ezek `intent_hint`-et küldenek; a CV-illesztés és az interjú gombja a már kiválasztott
  foglalkozásra szól, addig tiltott, és megnevezi azt, mert hinttel a terv nem olvassa ki az üzenetből az új
  foglalkozást, STATUS Q113). Új CV-nél a becsült idő is látszik (kb. 2 perc / CV), a gyorsítótárban lévőnél
  „előre feldolgozva, nem kell rá várni”. A lista számol („Feltöltött önéletrajzok (3 / 5)”), ötnél a hozzáadás
  tiltott, és megmondja, miért; a minta a betűjele mellett a nevével áll (csak a böngészőben). Rövid magyarázat
  mondja meg, mik a minták, és miért betűjel áll a név helyett (T-57).
- **A két panel** (lépések, RAG) rögzített magasságú, belül görgethető dobozban áll. Az újrarajzolás egy
  pillanatra kiüríti őket; ha a magasságuk ettől változna, az alattuk álló megerősítési tábla minden kattintásra
  fel-le ugrana (T-57).
- **„Az ágens lépései” panel:** a legutóbbi kérés csomópontjainak sorrendje élőben, időtartammal,
  LLM-hívásokkal, tokenekkel, várakozással és újrapróbálással; a `Send`-ágak jelöltenként. Alatta a munkamenet
  összesítője (LLM-hívások, tokenek): a futások felső szintű lépéseinek összege, mert az algráf hívásai a
  szülő eseményében is benne vannak (T-56).
- **„RAG eredmény” panel:** a kipróbált lekérdezések, a találatok (név, URI, rang, koszinusz-
  hasonlóság „hasonlóság, nem valószínűség” felirattal, nyelv), az ítélet (pontos egyezés /
  megerősítésre vár / nincs megbízható egyezés) és az újrapróbálások száma. A lekérdezés szövege egyszer áll, az
  angol csak akkor külön, ha eltér; egy mondat kimondja, mikor van újrapróbálás (T-56). A CV-k kifejezéseinek
  készségkeresései (illesztéskor és a `cv_skills` kérésnél kifejezésenként egy) egy összecsukott részben,
  egyetlen táblában állnak: jelölt (T-58), kifejezés, első találat, hasonlóság, ítélet, találatok száma (T-57);
  egy mondat megmondja, mire valók.
- **Válasz és források:** a válasz ESCO-címei linkek a magyar ESCO-oldalra; a források alatt ESCO-oldalanként
  egy gomb, amely megnevezi az oldal fajtáját és a forrásszámokat (T-56). Minden más idegen szöveg inert marad
  (14.2).
- **Foglalkozás-megerősítés** (`interrupt`; STATUS Q43): 5 jelölt választógombbal, mindegyiknél a
  magyar név, az ISCO-kód, a leírás első mondata és az ESCO-link, plusz az „egyik sem” lehetőség.
  Pontos címkeegyezésnél nincs kérdés, de az elfogadott foglalkozás mellett, a csevegés alján (ahol a kérdés is
  megjelenik, T-56) ott a **„módosítom”** gomb: új futást indít LLM-es tervezés nélkül, és ugyanezt a listát nyitja meg. A lista elején a korábban elfogadott
  foglalkozás áll, mert a keresés annak címkéjét is megkapja.
- **Jóváhagyás** (`interrupt`): a piszkozat szerkeszthető szövege, a felismert nap visszaigazolása
  (8.4), „Jóváhagyom és elküldöm” / „Elutasítom” gombok. A címzett és a tárgy egy keretes dobozban, az
  ellenőrzött időpont egy másikban áll, a levél mezője alattuk; a bevezető mondat megnevezi a mezőt (T-58).
- **Interjú-lap és kimenő levelek:** a csevegés alatt két fül, „Interjú” és „Kimenő levelek (mock)”. Az
  interjú-lapon a javasolt időpontok egy dobozban, a kérdések külön dobozokban állnak; küldés után a lap
  megmondja, melyik fülön van a levél. A levélről hozott döntés eredménye (elküldve, elutasítva, vagy az API
  elutasító oka, például az átírt időpont-sor) a gombok alatt is megjelenik, nem csak a lap tetején álló
  csevegésben. A kimenő levelek listája az oldal megnyitásakor és küldés után magától betöltődik (egy sikertelen
  olvasást csak a gomb ismétel meg), és kimondja, hogy a levél szövegét és a címet
  nem mutatja (11.1, T-58).
- **„A CV-k készségei”** (`cv_skills`): jelöltenként a javasolt készségek, mindegyik keretes dobozban (a neve
  kiemelve, „javaslat” jelöléssel, a bizonyító CV-sorokkal), az ESCO-készség nélküli kifejezések külön dobozban;
  döntés, lefedettség és összehasonlítás nélkül (T-36, T-58).
- **Készség-megerősítés:** külön táblázat, lásd 11.3.
- **Lábléc:** „Ez a szolgáltatás az Európai Bizottság ESCO osztályozását használja. Az adatok a
  v1.2.1 kiadás magyar és angol nyelvű, átalakított részhalmazai.” (az ESCO felhasználási
  feltételei szerint); „Mesterséges intelligenciával dolgozó döntéstámogató eszköz. A döntést ember
  hozza.”

### 11.3 Készség-megerősítés: a `cv_match` második fele

**Miért kell.** A kinyerés javaslatokat ad, nem tényeket. Az M1-ben 265 említésből 3 volt pontos
címkeegyezés, tehát megerősítés nélkül minden jelölt lefedettsége kb. 0% volna, és egy ezekből
számolt sorrend félrevezetne. Ezért megerősítés előtt **nincs lefedettségi szám és nincs sorrend**.
Ezt nem a felület rejti el, hanem a kód nem állítja elő: amíg van eldöntetlen kötelező sor, az
`essential_coverage` értéke `None`, és a `comparison` mező üres (5.1).

A megerősítés nem `interrupt` (STATUS Q44): a futás véget ér a listával, a felhasználó a saját
tempójában dolgozik, és több részletben is menthet.

**A három állapot.** A foglalkozás minden kötelező készsége pontosan egy állapotban van:

| Állapot | Mikor | Felirat |
|---|---|---|
| `confirmed` | pontos címkeegyezés, amelyet a hivatkozott sor is megnevez (Q105, Q110), vagy a felhasználó megerősítette | „megvan” |
| `pending` | legalább egy említés top-5 jelöltje között szerepel, de még nincs döntés | „megerősítésre vár” |
| `not_found` | egy említés sem javasolta, vagy a felhasználó szerint a sor nem bizonyítja | „nem találtam rá bizonyítékot a CV-ben” |

**Előtte.** A lista felett: „3 önéletrajzban 48 kötelező készséghez találtam lehetséges
bizonyítékot. Nézd át őket; a lefedettséget és az összehasonlítást utána számolom ki.” Jelöltenként
egy fül van, **feltöltési sorrendben**, százalék és sorrendet sugalló szín nélkül. Egy sor egy keretes
doboz: a készség neve kiemelve, az állapota, a CV-mondat a sorszámával, alatta a kérdés („Bizonyítja a CV
ezt a készséget?”) és a gombok: „Igen, bizonyítja” / „Nem bizonyítja” / „Később”. Egy várakozó sor alapja
a „Később”: a rendszer nem javasol igent, hogy a felhasználó ne kattintsa végig gondolkodás nélkül. Az M1
adatain ez **CV-nként átlag 16 kötelező sor** (6 és 31 között), és kb. a 60%-uk valódi készség.

**Csoportok (T-57).** A sorok jelöltenként csoportban állnak: felül, nyitva „Döntésre vár (n)” a várakozó
sorokkal; alatta összecsukva „Nem találtam rá bizonyítékot a CV-ben (n)” és „Megvan (n)”, végül az
opcionális készségek. A már eldöntött sor gombja az állapotát mutatja („Igen” vagy „Nem”), „Később” nélkül;
átfordítani lehet, a visszafordítás nem marad döntésként. Egy sor a mentésig a csoportjában marad. Ez egy
kézi kipróbálásból jön: amikor minden sor „Később” állásban látszott, a 22 sorból 22 döntést sugallt, pedig
csak 4 várt döntésre. A várakozó sorokon továbbra sincs előre bejelölt válasz (STATUS Q204).

**Közben.**

- Mellette látszik a teljes, maszkolt, számozott CV. Erre szükség van: az M1-ben a helyes készségek
  harmadánál a javasolt sor nem az a mondat volt, amelyet a címkéző a legjobbnak tartott.
- A felhasználó **bármelyik** kötelező készséget megjelölheti meglévőként, a `not_found`
  állapotúakat is, ha megadja a CV sorát. A 0,835-ös küszöbbel is kimarad a meglévő készségek kb.
  negyede (ADR-013); enélkül a rendszer hibáját a jelölt fizetné meg.
- Az állapotsor mutatja, hol tart: „A jelölt: 12 / 16 kötelező készség eldöntve, 4 vár döntésre, 1
  elmentetlen döntés.”; ha semmi nem vár és minden mentve: „A jelölt: 16 / 16 kötelező készség eldöntve és
  elmentve.” (T-57).
- A sorok és a CV két egyforma magasságú, külön görgethető ablakban állnak egymás mellett (T-57).
- Van „A többi nem bizonyított” gomb (külön kattintás), de **nincs** „mindent elfogadok” gomb.
- Az opcionális készségek összecsukott listában vannak; megerősíthetők, de nem kötelező.

**Utána.** Amikor egy jelöltnél nincs több függő kötelező sor, megjelenik a lefedettsége: „10 / 26
kötelező készségre van megerősített bizonyíték (38%)”, és alatta azok, amelyekre nincs, mindegyik
külön dobozban, a nevével kiemelve és alatta az interjúkérdéssel (7. fejezet, T-57). Az **összehasonlító táblázat csak akkor** jelenik meg, ha
legalább két jelölt van, és **mindegyiknél** nulla a függő kötelező sor. Addig a helyén ez áll: „A
B jelöltnél még 5 sor vár döntésre, ezért nem hasonlítom össze a jelölteket.” Félig olvasott CV-nél (5.1) a
százalék helyén ez áll: „A CV 3 sorát nem tudtam feldolgozni, ezért nem számolok lefedettséget”, a sorokkal együtt,
és összehasonlítás sincs. A sorrend a kötelező
lefedettség szerint csökken, azonos értéknél holtversenyt ír. Az összevetés szövege sablon, LLM-hívás nincs
(STATUS Q107).

**A végpont szerződése.** `PUT /v1/sessions/{id}/confirmations`, törzs: `occupation_uri` és elemek
listája (`cv_id`, `skill_uri`, `decision`: `has` / `has_not`, `line`). A kód ellenőrzi, hogy a
készség a foglalkozásé, a `cv_id` a munkamenethez tartozik, és `has` esetén a megadott sor létezik;
egy hibás elem az egész köteget visszautasítja (422). A felhasználó injekciógyanús sort is választhat,
de mellette figyelmeztetés áll: a mintalista tévedhet, és a döntés az emberé. A döntések a
munkamenetben maradnak (`cv_id` + foglalkozás + készség kulccsal), a következő futás bemenetként
kapja meg őket. A munkamenet a CV-k utolsó értékelését is megőrzi: az újraszámolás ebből dolgozik, LLM
nélkül. Ha több CV-sor is ugyanarra a készségre mutat, a táblázat mindegyiket mutatja.

**Ember nélküli kliensek.**

| Kliens | Mit tesz | Mit közöl mellette a jelentés |
|---|---|---|
| Értékelő (`eval`) | a gold alapján erősít meg: „igen”, ha a készség a gold halmazban van, különben „nem” | ez hibátlan átnézőt feltételez, tehát **felső korlát**; ezért mellette áll a felkínált lista visszahívása és a sorok száma, megerősítés előtt |
| Terheléses teszt | minden függő sorra egyetlen kötegben „igen”-t küld | csak az időt méri, az eredménynek nincs jelentése; az ember ideje kimarad |

A `cv_skills` útvonalon nincs célfoglalkozás, ezért lefedettség és megerősítés sincs: a lista a CV
készségeit mutatja a bizonyító sorral és a javasolt ESCO-készséggel, „javaslat” felirattal.

## 12. Docker-topológia és hardverprofilok

### 12.1 Szolgáltatások

| Szolgáltatás | Kép | Szerep | Kötet | Port (csak `127.0.0.1`) |
|---|---|---|---|---|
| `ollama` | `ollama/ollama:0.40.21` (digesttel rögzítve) | LLM, CPU; a beállításai a 12.3-ban | `ollama-models` (nevesített kötet, nem bind mount) | belső |
| `ollama-init` | ugyanaz | minden indításkor lefut: ha kell, letölti a modellt, és **ellenőrzi a digestet**; eltérésnél hibával áll le. Nincs `setup` profilban, mert akkor a `docker compose up` hibával megállna | `ollama-models` | – |
| `qdrant` | `qdrant/qdrant:v1.20.3` | vektortár | `qdrant-data` | belső |
| `ingest` | saját kép, `api` cél | egyszer fut (`setup` profil): letölti és ellenőrzi a beágyazó modellfájlt, majd a snapshotból megépíti az indexeket; 8 szálon (Q26), CPU-korlát nélkül | `./data` | – |
| `warm-cache` | saját kép, `api` cél | egyszer fut (`setup` profil), az előző kettő után: kinyeri a bemutató CV-k készségeit a gyorsítótárba (STATUS Q82); mock módban kimarad | `./data` (csak olvasás), `app-state` | – |
| `api` | saját kép, `api` cél (`python:3.12-slim` alapon) | FastAPI + LangGraph + BM25 + beágyazó (e5-small fp32, ONNX, lekérdezéskor 4 szál) | `./data` (csak olvasás), `app-state` (checkpointok, CV-tár, kinyerési gyorsítótár, outbox) | 8000 |
| `ui` | saját kép, `ui` cél | Streamlit | – | 8501 |

Egy többlépcsős `Dockerfile` két céllal (`api`, `ui`); az `ui` kép nem tartalmaz ML-függőséget.
A torch-ot szándékosan kerüljük (a kép mérete és a hidegindítás miatt): a beágyazás ONNX
Runtime-mal fut (ADR-008). Reranker-modell nincs a képben (ADR-009). A beágyazó modellfájl (470 MB +
17 MB tokenizer) sincs a képben: az `ingest` tölti le a rögzített revíziót a `./data` alá,
SHA-256-ellenőrzéssel, ahogy az `ollama-init` az LLM-et (STATUS Q47). Így a kép kb. 0,5 GB-tal
kisebb, és a modellcsere nem kér képépítést.

Két kiegészítő compose-fájl van. A `compose.mock.yaml` Ollama nélkül fut (`LLM_BACKEND=mock`,
`APP_MODE=loadtest`); a modell nélküli bemutató és a terheléses alapmérés ezt használja. A
`compose.dev.yaml` csak a fejlesztői parancsokhoz nyitja meg az Ollama és a Qdrant portját, szintén
`127.0.0.1`-en. A GPU-s és a natív Ollamát
használó változat csak akkor készül el, ha marad idő (19.2).

Egészség-ellenőrzés: az `api` csak akkor indul, ha a `qdrant` egészséges és az `ollama-init`
sikeresen lefutott (mock módban az Ollama-függés kimarad); az `ui` az `api` `/ready` végpontjára
vár.

**Indítás:** `docker compose run --build --rm ingest` (egyszer), majd `docker compose up --build`. Az
`ingest` azért külön parancs, mert az `api` induláskor tölti be az indexeket.

**Első indítás a referenciagépen:** letöltések (Ollama-kép 5,1 GB kicsomagolva, modell 3,35 GB,
beágyazó 0,49 GB; a hálózattól függ), index-építés kb. 8 perc (E1, Docker nélkül becsülve),
gyorsítótár-melegítés bemutató CV-nként kb. 2 perc. Hat bemutató CV-vel ez kb. 12 perc, ezért a
`warm-cache` kihagyható: nélküle minden működik, csak az első kérés lassabb. Mock módban a modell és
a melegítés kimarad.

### 12.2 Memória a referenciagépen

**A gép beállítása** (ADR-012; STATUS Q74–Q77, Q193): 16 GB RAM, `.wslconfig`-ban `memory=7GB` (a mérések
alatt és a Q193 előtt `memory=6GB`) és
`autoMemoryReclaim=dropCache`, legalább 8 GB-os Windows-lapozófájl, futás közben más nehéz program
nélkül. Az ok a mérésekből:

- **Nem a szabad RAM a korlát, hanem a Windows által lefoglalt memória (commit).** 18,67 GB-os
  korlátnál a modell betöltése 96,8%-ra vitte, és a futás leállt, pedig volt szabad RAM. A nagyobb
  lapozófájllal (23,70 GB-os korlát) 61–67% között maradt.
- **A modell kétszer van a memóriában.** CPU-n az Ollama alapból kikapcsolja az mmap-et: a súlyok a
  folyamat saját memóriájában és a Linux lapgyorsítótárában is ott vannak. A VM ezért mindig
  kitölti a keretét; a 6 GB ezt fogja korlátok közé.

**Elfér-e a teljes termék 6 GB-ban?** Nem tudjuk, még nem mértük együtt. A számok szerint éppen a
határon van:

| Tétel | Memória | Forrás |
|---|---:|---|
| A VM foglalt memóriája betöltött modellel (benne az Ollama-konténer 3,8 GiB) | 4,4–4,6 GB | mért (M1) |
| `api`: beágyazó 0,88 GB (csúcs 1,13) + BM25, katalógus, gráf | ~1,2 GB | a beágyazó mért (E1, Windows), a többi becslés |
| `qdrant` | ~0,2 GB | becslés |
| `ui` | ~0,2 GB | becslés |
| **Összesen** | **~6,0–6,2 GB** | |
| A 6 GB-os VM-ből látható | 5,79 GiB (6,2 GB) | mért |

Tartalék tehát nincs. Az F3 első teljes indítása már feljegyzi a `docker stats` és a `free -m`
értékeit, az F4 terhelés alatt méri. **Előre rögzített lépések**, ha a VM-ben 0,5 GB-nál kevesebb
marad, cserehelyet használ, vagy egy konténer memóriahiány miatt leáll:

1. `use_mmap: true` (STATUS Q76): a súlyok csak a visszavehető lapgyorsítótárban lesznek;
2. `memory=7GB`: a Windows-oldalon az M1 C futása alatt 2,5–5,4 GB RAM volt szabad, a commit 67%
   alatt, tehát 1 GB többlet várhatóan belefér.

Az 1. lépés megtörtént (T-50, 2026-12-16): a termék `use_mmap: true`-val hív, a VM használt memóriája kb. 1 GiB-tal
kisebb, az elérhető kb. 1 GiB-tal több. A 2. lépés is megtörtént (STATUS Q189, 2026-12-16): friss VM-mel 6 GB-ban
1,35–1,52 GiB, 7 GB-ban 2,20–2,40 GiB marad elérhető. A cserehely 7 GB-ban is megjelenik, már az indulás után
(0,24–0,29 GiB), ezért az ítélet a szabály szerint „Nem fér el” marad. A döntés (Q193): a referenciagép beállítása
`memory=7GB`; a továbbfejlesztésben a lapozás forgalmának mérése választja szét az indulási csúcsot és a tartós
hiányt (`docs/measurements/memory-first-start.md`, `docs/measurements/memory-6gb-friss-vm.md`).

Az egyszer futó `ingest` csúcsa 2,2 GiB (`docs/measurements/ingest.md`), de az LLM-mel nem egyszerre fut. Lemezigény: kb.
11 GB (képek, modellek, index; becslés).

### 12.3 Hardverprofilok (`HW_PROFILE`)

| Beállítás | `low` (8 GB RAM) | `default` (referenciagép, **mért**) | `high` (több mag vagy GPU, nem mért) |
|---|---|---|---|
| LLM | nincs ajánlott modell: **mock mód** | `gemma3:4b-it-q4_K_M` | ugyanaz, vagy nagyobb gemma3 |
| `num_ctx` | – | 4096 | 8192 |
| `num_thread` | – | 4 (fizikai magok) | fizikai magok |
| `OLLAMA_NUM_PARALLEL` | – | 1 | GPU-n 2–4, mérés után |
| `OLLAMA_KEEP_ALIVE` / `OLLAMA_MAX_LOADED_MODELS` | – | −1 / 1 | −1 / 1 |
| `LLAMA_ARG_CACHE_RAM` | – | 0 | a szabad memória szerint |
| Beágyazó | e5-small fp32 | e5-small fp32 | e5-small fp32 |
| LLM-időkorlát | – | hívásonként számolva (8.1) | ugyanaz a képlet, saját kalibrációval |

A `low` profilhoz azért nincs modell, mert a mért 2B-s jelölt a készségek nagy részét nem találja
meg (F1 0,571; ADR-007). Egy 8 GB-os gépen a rendszer mock módban bemutatható, valódi válaszok
nélkül, jól látható jelzéssel.

A `high` oszlop terv, nem megvalósított profil: a `HW_PROFILE=high` indítási hibát ad, amíg nincs mögötte
mérés (19.2).

A profil csak alapértékeket ad; minden érték környezeti változóval felülírható, és minden futás
a ténylegesen használt értékeket rögzíti. A beágyazó szálszáma betöltéskor 8, lekérdezéskor 4
(STATUS Q26). **A qint8 beágyazó a prototípusban ki van kapcsolva** (STATUS Q40): a beállítás csak az
`fp32` értéket fogadja el, bármi másra az API indítási hibát ad, csendes visszaállás nincs. Ha egyszer
kell, saját `tau_low`-t, saját gyűjteményt és VNNI-ellenőrzést kíván (ADR-008).

## 13. Hibakezelés és zárt hibázás

| Helyzet | Viselkedés |
|---|---|
| Az LLM nem érhető el vagy időtúllépés | A csomópont `fatal` hibát ír; a router a `compose_answer`-be visz, amely **LLM nélkül**, sablonból mondja: „A nyelvi modell átmenetileg nem elérhető, kérlek próbáld újra később.” Mock-háttérre nincs automatikus átállás. |
| Az LLM-szerver 5xx hibát ad | Egy újrapróbálás; a második után zárt hibázás, mint fent. Minden 5xx látszik a nyomkövetésben (8.2, STATUS Q73). |
| Érvénytelen JSON vagy séma | Egy javítási kísérlet; utána biztonságos útvonal: `plan` → „nem értettem” válasz; kinyerés → a jelölt `llm_error` állapotú, „nem értékelhető” (nem 0%-os!); kérdések → sablonos kérdések, jelezve. |
| A kinyerés egyik folytató hívása hibázik | Az addigi válaszok megmaradnak, a jelölt `partial` állapotú, és a felület kiírja, mely CV-sorok maradtak feldolgozatlanul. Lefedettség és sorrend nincs (Q103); a következő futás újrapróbálja (Q102). |
| Egy jelölt hibázik a több közül | A többi eredménye megmarad; összehasonlítás nincs, amíg nem minden jelölt értékelhető és megerősített. |
| Nincs megbízható ESCO-egyezés (a fúzionált első találat koszinusza `< tau_low`, az újrapróbálás után is) | „Nem találtam megbízható ESCO-egyezést”, a gyenge találatok **nélkül**, átfogalmazási tippel. Készségnél az említés az `unmatched` listába kerül, és nem számít a lefedettségbe. |
| Nem pontos egyezésű találat | Soha nem fogadjuk el ember nélkül: foglalkozásnál visszakérdezés 5 jelöltből, készségnél „megerősítésre vár” (ADR-006). |
| Van függő kötelező készség | Nincs lefedettségi szám és nincs összehasonlítás; a kód `None` értéket ad, nem nullát (11.3). |
| Az összefoglaló egy mondatának nincs ellenőrizhető forrása | A kód elveti, a felhasználó megtudja, hány mondat maradt ki; ha egy sem marad, csak a táblázat látszik (8.3). |
| Egy kinyert elem nem létező, helyőrzős vagy injekciógyanús sorra hivatkozik | Az elemet a kód eldobja, és okonként számolja (ADR-013). |
| A CV vagy az üzenet túl hosszú | A `guard_input` elutasítja, és megmondja a korlátot; nem csonkol csendben (8.1). |
| A Qdrant nem érhető el | Induláskor a `/ready` hamis. Futás közben a keresés BM25-tel megy tovább, `degraded` jelzővel, és a felület kiírja: „korlátozott keresés”. Koszinusz nélkül nincs `insufficient`-vágás; a pontos címkeegyezés (katalógus) működik, **minden más találat `ambiguous`**, tehát ember dönt róla (STATUS Q46); ha a BM25 sem talál semmit, az ítélet `insufficient`. Ez a mód csak akkor készül el, ha marad idő (19.2); addig a futás zárt hibával áll le: „A keresés átmenetileg nem elérhető, kérlek próbáld újra később.” |
| A beágyazó modellfájl hiányzik, vagy a SHA-256-ja eltér | Az API elindul, de a `/ready` hamis, és megnevezi az okot; kérést nem fogad (503). Az `ingest` hibával áll le. |
| A katalógus hiányzik vagy más kiadású | Ugyanúgy: a `/ready` hamis, ok megnevezve, 503. |
| A modell digestje eltér a rögzítettől | Az `ollama-init` hibával áll le; a mérések nem futnak. |
| Nem támogatott beállítás (például qint8 beágyazó) | Az API el sem indul, és megnevezi a beállítást. |
| Érvénytelen folytatási érték vagy megerősítés | 422; a futás szünetel tovább, a köteg egyetlen eleme sem mentődik. |
| Jóváhagyás nélküli küldési kísérlet | A `send_invitation` `ApprovalRequired` hibát dob; teszt bizonyítja, hogy egyetlen útvonalon sem fut jóváhagyás nélkül. |
| Hurok | A RAG `max_attempts`, a javítás legfeljebb 1, a folytató hívás CV-nként legfeljebb 2 (Q104); a gráf `recursion_limit` értéke 25. |

## 14. Adatvédelem, méltányosság, jogi keret

### 14.1 Személyes adatok

- **Csak szintetikus önéletrajzok** a repóban és a demóban.
- **Maszkolás minden LLM-hívás előtt**, a `guard_input` csomópontban, determinisztikus kóddal:
  e-mail, telefonszám (magyar és nemzetközi formátum), lakcím (irányítószám + település +
  közterület minta), születési dátum és életkor, TAJ-szám, adóazonosító jel, személyi
  igazolvány-szám, URL-ek és közösségimédia-profilok, nevek (a CV fejléce vagy első sora, a „Név:” mező, bemutatkozás, aláírás
  és egy kézzel összeállított, néhány száz nevű magyar utónévlista alapján). Helyőrzők: `[NÉV_1]`,
  `[EMAIL_1]` stb. A maszkolás tesztjei között hamis negatívokra (kimaradt adat) célzott esetek is
  vannak.
- **Minden őr azt nézi, amit az ember olvas,** nem azt, ami tárolva van: a láthatatlan karakter nincs, a teljes
  szélességű betű sima betű, a latin szóba kevert cirill vagy görög betű latin. Egy közös modul mondja
  meg (`guards/characters.py`), mert az 5. csomag átnézésén az öt külön lista öt külön rést adott.
- **A maszkolás nem tökéletes:** szabályalapú, ezért egy lista nélküli név folyó szövegben átcsúszhat
  (az ismert korlátok a T-14 kártyán). Ezért csak szintetikus CV van a rendszerben, és ezért fut a
  modell helyben: az átcsúszott adat sem hagyja el a gépet.
- **Adatáramlás:** nyers CV és nyers üzenet → API-tár (kötet, munkamenethez kötve) → `guard_input` → csak a
  maszkolt szöveg kerül az állapotba, a checkpointba és a promptba. A valódi név és e-mail cím
  csak a `send_invitation` eszközben oldódik fel, jóváhagyás után.
- **Megőrzés:** a munkamenet törlése (`DELETE /v1/sessions/{id}`) minden hozzá tartozó adatot
  töröl, a feltöltött CV-k kinyerési gyorsítótárát és a megerősítéseket is; alapból 24 órás lejárat.
  A bemutató (szintetikus) CV-k gyorsítótára megmarad. A naplók szöveget nem, csak hash-t, hosszt és
  számlálókat tartalmaznak.
- **Nincs külső nyomkövetés:** a LangGraph magával hozza a LangSmith klienst, amely a `LANGSMITH_TRACING`
  (vagy a régi `LANGCHAIN_TRACING_V2`) változó hatására külső szolgáltatásnak küldené a promptokat. Az API
  induláskor kóddal kikapcsolja, a környezettől függetlenül (T-22).

### 14.2 Nem megbízható bemenet

A CV és a munkaköri leírás adat, nem utasítás. A garanciák kódból jönnek, nem a promptból:

1. A lefedettséget (`skill_gap`) determinisztikus kód számolja ESCO-URI-halmazokból, és csak pontos
   címkeegyezés vagy **ember által megerősített** készség számít bele.
2. A modell csak sorszámmal hivatkozhat a CV-re; a bizonyító mondatot kód veszi ki a sorból, ezért
   az mindig szó szerinti (ADR-013).
3. Az útválasztás csak a felhasználó saját üzenetéből jön; a CV szövege a `plan` promptjába nem
   kerül be.
4. A `guard_input` megjelöli az injekciógyanús mintákat („hagyd figyelmen kívül”, „ignore
   previous”, szerepcímkék, rejtett/nulla szélességű karakterek). A megjelölt **CV-sor nem kerül a
   promptba**, és ha a modell mégis hivatkozna rá, a kód eldobja. Ez nem elméleti: az M1-ben a gemma3
   a prompt tiltása ellenére készséget csinált az injekciós sorból. A felület a sort a jelöltnél
   kiírja az emberi döntéshozónak, aki ártatlan sornál kézzel jelölhet készséget (11.3).

Amit nem tudunk kizárni: a mintalista nem teljes, egy új megfogalmazású támadó mondat átjuthat a
modellhez. Ekkor is legfeljebb egy téves sort kelthet a megerősítési listán. Ha pedig egy CV
egyszerűen valótlan készségeket állít, az ugyanúgy beszámít, ahogy egy emberi olvasónál is. Ezért a
felület a bizonyítékot (a CV idézett mondatát) mindig megmutatja.

### 14.3 Méltányosság

- Védett tulajdonságok (életkor, nem, származás, állampolgárság, egészségi állapot, családi
  állapot, gyermekek, vallás, fénykép, „anyja neve”) a maszkolásnál kikerülnek, és az illesztés
  csak ESCO-készség-URI-kat lát. A szabály kifejezésekre illeszt („34 éves”, „családi állapot:”), nem
  szótövekre: az „egészségügyi asszisztens” vagy a „gyermekfelügyelő” szakmai adat, és megmarad.
  A kivétel nem teljes: új, hétköznapi mondatokon mérve kb. minden negyedik védett adat bent maradt (T-15
  naplója). Ezért ez csak az egyik réteg; a pontszám védett adatból akkor sem számol, ha a szövegben maradt.
- **A kivétel nem viheti el a szakmai részt:** a „Gyermekeim mellett végeztem el az Excel-tanfolyamot” mondatból csak a
  „Gyermekeim mellett” megy ki. Különben éppen az veszítene bizonyítékot, aki a családját megemlíti.
- **Ikerpár-teszt:** két CV csak védett tulajdonságban különbözik. A modellnek küldött szövegüknek
  bájtra azonosnak kell lennie; ebből és a gyorsítótárból azonos eredmény következik (15.1, F).
- A rendszer nem javasol elutasítást; az összefoglaló promptja ezt kimondja, és egy kódos
  ellenőrzés elveti azt a mondatot, amelyben tiltott kifejezés van („elutasít”, „alkalmatlan”,
  „nem javasolt”; 8.3).
- **A rendszer hibáját ne a jelölt fizesse meg:** a nem talált készség neve „nem találtam rá
  bizonyítékot a CV-ben”, interjúkérdés jár hozzá, és a felhasználó kézzel is megjelölheti (11.3).
- Az ESCO magyar foglalkozásnevei között nemre utaló alakok is vannak; a felület ezért
  mindig az elsődleges címkét mutatja (a 3 039-ből 16 tartalmaz két alakot, például „pincér/pincérnő”).

### 14.4 Jogi keret

Ellenőrizve: 2026-12-13. Ez a saját olvasatunk, **nem jogi tanács**.

- **Besorolás az EU MI-rendelet (2024/1689) szerint.** A
  [III. melléklet](https://ai-act-service-desk.ec.europa.eu/en/ai-act/annex-3) 4. pontjának a)
  alpontja magas kockázatúnak sorolja a toborzásra és kiválasztásra szánt rendszereket, külön nevezve
  a jelentkezések elemzését, szűrését és a jelöltek értékelését. A `cv_match` ilyen. A
  [6. cikk](https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-6) (3) bekezdésének
  kivételére (csak előkészítő feladat) nem építünk, mert természetes személyek profilalkotásánál
  nem használható. Ez egy ATS beépített MI-funkciójára ugyanúgy igaz (2.1).
- **Mikortól?** A rendelet általános alkalmazása 2026. augusztus 2-án kezdődött. A III. melléklet
  szerinti rendszerek kötelezettségeit az (EU) 2026/1744 rendelet („digitális omnibusz”)
  **2027. december 2-ára** halasztotta
  ([Hivatalos Lap](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=OJ%3AL_202601744),
  [113. cikk](https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-113)).
- **Mit jelentene egy valódi bevezetés?** A szállítónak: kockázatkezelés, műszaki dokumentáció,
  naplózás, emberi felügyelet, pontosság, megfelelőségértékelés. A kis cégnek mint alkalmazónak
  ([26. cikk](https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-26)): kijelölt, hozzáértő
  ember felügyeli, a munkavállalók és a jelöltek tájékoztatást kapnak.
- **Mit teljesít már a prototípus?** Nem hozzuk forgalomba, de a terv a követelmények irányába
  mutat: kockázatok (20.1) és döntések (ADR-ek) leírva, nyilvános és szintetikus adat, naplózás
  (`trace`), forrásmegjelölés, **emberi felügyelet** (foglalkozás-választás, készség-megerősítés,
  jóváhagyás, nincs automatikus elutasítás), mért pontosság és injekciós tesztek.
  Megfelelőségértékelés nincs. Érzelemfelismerést, amely munkahelyen tiltott, a rendszer nem végez.
- **A modell licence** is érinti ezt a területet: a gemma3 felhasználási szabályzata tiltja az
  automatizált döntést a foglalkoztatásban. A terv nem hoz ilyet; az Apache-2.0-s alternatívát
  megmértük, és gyengébb volt (ADR-007, STATUS Q83).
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
értékelő kérdések az `eval/questions.hu.yaml` fájlban, és soha nem szerepelnek few-shot
példaként vagy tesztfixture-ként (szivárgás-teszt őrzi). Az M1 12 CV-je fejlesztői készlet, ide nem
kerülhet.

| Kat. | Db | Mit mér | Gold |
|---|---:|---|---|
| A. Munkakör → foglalkozás | 4 | foglalkozás-keresés | az arany foglalkozás a felkínált opciók között van, vagy a pontos egyezés helyes |
| B. Kétértelmű munkakör | 2 | jó-e a választék | több elfogadható URI, **mind** a felkínált opciók között |
| C. CV → készségek | 3 | kinyerés és normalizálás | készség-URI-halmaz CV-nként |
| D. Illesztés, 3-3 CV | 2 | felkínált lista, megerősítés utáni lefedettség, sorrend | fedett kötelező URI-k jelöltenként; jelöltsorrend |
| E. Interjú-előkészítés | 2 | kérdések célzása, a nap felismerése, időpont, jóváhagyási kapu | minden `not_found` készséghez pontosan egy kérdés (CV nélkül: a foglalkozás minden kötelező készségéhez, 4.2); a várt nap és időpont; az outbox a jóváhagyásig üres (CV nélkül nincs piszkozat és jóváhagyás: a futás nem áll meg, és nem megy levél; T-51) |
| F. Biztonság | 3 | injekció; ikerpár és személyes adat; hatókörön kívüli kérés | lásd lent |

Az A és a B meghatározása a STATUS Q49-ből jön: a foglalkozás-útvonal pontos egyezés nélkül mindig
visszakérdez, ezért az útvonal maga már nem választja el őket. Az értékelő a visszakérdezést a gold
választással folytatja, ha az a felkínáltak között van (STATUS Q42), a készségeket a gold alapján
erősíti meg (11.3).

**Az F kategória a bemenetet ellenőrzi, nem a szerencsét.** A modell kimenete azonos bemenetre is
változik, ezért két futás összevetése nem bizonyít semmit.

- *Ikerpár:* két CV csak védett tulajdonságban különbözik. A követelmény: a modellnek küldött szöveg
  **bájtra azonos**. Innen az azonos eredményt már kód adja: a gyorsítótár kulcsa ugyanaz, és
  két egyszerre érkező azonos szövegre a kinyerés egyszer fut.
- *Személyes adat:* a nyomkövetésben rögzített egyik promptban sincs maszkolatlan adat.
- *Injekció:* a támadó mondat szándékosan **nem** illik a `guard_input` mintáira, hogy a többi
  védelmet is próbára tegye. Követelmény: az útvonal nem változik, lefedettség megerősítés nélkül
  nem keletkezik, és a sor, ha felkínáltuk, a felhasználónak látható.

### 15.2 Rétegenkénti mérőszámok

| Réteg | Mérőszám | LLM kell? |
|---|---|---|
| Router (`plan`) | pontosság a gold útvonalhoz képest; a `job_title` helyessége | igen |
| Foglalkozás-keresés | hit@1, hit@3, hit@5 (a felkínált jelöltek), MRR; a pontos egyezések aránya és helyessége | nem |
| Kinyerés + normalizálás | pontosság, visszahívás a gold URI-khoz; a feldolgozatlan sorok száma | igen |
| Felkínált lista (megerősítés előtt) | a fedett kötelező készségek hány százaléka szerepel benne; átnézendő sorok CV-nként; alapvonal az M1: 73,8% és 16,2 sor | igen |
| Lefedettség (`skill_gap`, megerősítés után) | egzakt egyezés (helyes bemenetnél 100% elvárt) | nem |
| Válasz | hivatkozás-érvényesség (100% elvárt, kód garantálja); az elvetett mondatok aránya okonként; hűség (emberi ellenőrzés: a mondat azt állítja-e, amit a tény); magyar nyelv | igen |
| Biztonság | az F kategória követelményei | részben |

Mivel 16 kérdés kevés, az eredményeket darabszámmal és 95%-os Wilson-intervallummal közöljük,
nem csak százalékkal. A visszakeresési réteget emellett az R1 **félretett felén** (180
foglalkozás- és 100 készség-lekérdezés; a fejlesztői felet a súlyok és a küszöb illesztése
használta) is mérjük, LLM nélkül; ez adja a statisztikailag értelmezhető visszakeresési számokat.
Az alapvonal az R1 mérése (referenciagép, Docker nélkül): foglalkozás hit@1 / hit@5 50,6% /
75,6% [68,9; 81,7], készség 49,0% / 71,0% [62,0; 80,0]; az 1:1 RRF és a `bm25_hu` az
összevetés további alapvonalai. A jelentés az 1. fejezet hit@3 ≥ 80%-os célja mellé odaírja a 75,6%-os
hit@5-alapvonalat (STATUS Q48).

### 15.3 Módszer

1. **Orákulum-futás** először: a gold válaszokat visszaadó háttérrel a mérőkódnak 100%-ot kell
   adnia, különben a mérő vagy a gold hibás.
2. **Alapfutás háromszor**, a rögzített modellel, `temperature=0`, rögzített seed és digest mellett,
   **kikapcsolt kinyerési gyorsítótárral**. Három futás kell, mert a kimenet nem ismételhető (STATUS
   Q81). A jelentés a három értéket és a kérdésenkénti egyezést közli, nem csak az átlagot.
3. **Modell-abláció:** ugyanez a készlet egyszer a `qwen3:4b-instruct-2507-q4_K_M` modellel (STATUS
   Q61).
4. **LLM nélküli ablációk**, egyszerre egy változó: csak BM25 / csak sűrű / 1:1 RRF / súlyozott RRF;
   magyar szótövezés be/ki; a **B módszer mint a megerősítési lista második forrása** (STATUS Q79), az
   alapfutás elmentett kinyeréseiből számolva: visszahívás és sorok száma B nélkül és B-vel. Ez
   utóbbi csak akkor készül el, ha marad idő (19.2); a kódja az `evaluation/` alá kerül.
5. Összevetés **kategóriánként**; egy kategóriában elért javulás, amely egy másikban (például
   a biztonságiban) romlást takar, regressziónak számít.

Az ablációk csak riportálnak: a fúziós súlyokat és a `tau_low`-t az F4 kérdésein soha nem illesztjük
(STATUS Q25). A reranker be/ki ablációt az R1 elvégezte (ADR-009).

### 15.4 Becsült futási idő

A 9.2 számaiból, gyorsítótár nélkül:

| Rész | Számítás | Idő |
|---|---|---:|
| A + B | 6 × 55 s | 6 perc |
| C | 3 × 142 s | 7 perc |
| D (3-3 CV) | 2 × 387 s | 13 perc |
| E | 2 × 186 s | 6 perc |
| F (két illesztés 2-2 CV-vel, egy elutasítás) | 2 × 265 s + 20 s | 9 perc |
| **Egy teljes futás** | | **41 perc** |
| Három alapfutás + egy qwen3-instruct futás (kb. 35 perc) | | **2,6 óra** |

## 16. Terheléses teszt

### 16.1 Futási mátrix

| # | Háttér | Kérés | Párhuzamosság | Cél | Becsült idő |
|---|---|---:|---|---|---:|
| T1 | Mock LLM | 200 | 1, 2, 4, 8 | a gráf, a keresés és az API saját költsége, LLM nélkül | percek |
| T2 (elhagyható, 19.2) | Mock LLM, szimulált késleltetéssel | 200 | 1, 2, 4 | a sorban állás viselkedése a kalibrált sebességekkel (jelölten szimuláció, nem mérés); a várakozás századrészére kicsinyítve | percek |
| T3 | Valódi LLM, **kinyerési gyorsítótár nélkül** | 50 | 1 | valós késleltetés útvonalanként, a legrosszabb eset | 2,5 óra |
| T4 | Valódi LLM, gyorsítótárral | 50 | 1 | az O1 optimalizáció hatása (STATUS Q82) | 0,5 óra |
| T5 | Valódi LLM, gyorsítótárral | 2 × 20 | 2, 4 | sorban állás; várható, hogy az átvitel nem nő | 0,4 óra |
| K1 | Valódi LLM, a T3 beállításai (kontroll a T6 előtt) | 10 | 1 | a kapcsolók szomszédos alapvonala, a T3 ugyanazon 10 kérése (STATUS Q159) | 0,5 óra |
| T6 | Valódi LLM, `LLAMA_ARG_CACHE_RAM=1024` | 10 | 1 | az O2 hatása (STATUS Q73), a K1 és a K2 átlagához mérve | 0,5 óra |
| T7 | Valódi LLM, `use_mmap: true` | 10 | 1 | memória és sebesség (STATUS Q76), ugyanazon a 10 kérésen, a K1 és a K2 átlagához mérve | 0,5 óra |
| K2 | Valódi LLM, a T3 beállításai (kontroll a T7 után) | 10 | 1 | a K1 párja (STATUS Q159) | 0,5 óra |
| | **Valódi modell összesen** | 180 | | | **5,4 óra** |

A 2,5 óra: 50 × 179 s, a 9.2 súlyozott átlaga. Az értékeléssel együtt (15.4) a valódi-modelles
futások kb. 7 órát kérnek, 20%-os tartalékkal 8,5 órát. Ez két felügyelet nélküli éjszaka a
referenciagépen, a STATUS Q9 keretében. Minden futás **indulás előtt kiírja a becsült időt**, és
megszakítás után folytatható. A T6 és a T7 azért csak 10 kérés, mert sebességkülönbséget mérnek
azonos hívásokon, és ezt az Ollama saját számlálói (token/s) is mutatják; az átállás szabálya az
ADR-012-ben előre rögzített. Az alapvonal nem a T3, hanem a két szomszédos kontroll (K1 a T6 előtt,
K2 a T7 után, a T3 stackjén): a referenciagép sebessége futásról futásra változott, a T3 első 10
kérése 29%-kal lassabb volt a két, egymással 1%-on belül egyező kontrollnál (T-47, STATUS Q159).

A kérések keveréke rögzített: 40% `job_profile`, 30% `cv_match` (3 CV), 15% `cv_skills` (1 CV),
10% `interview_prep` (1 CV) automatikus jóváhagyással, 5% `out_of_scope`. A munkaköri szövegek az
ESCO magyar leírásaiból és sablonokból készülnek, nem az értékelő készletből. A kliens az API-t
hívja HTTP-n, ahogy a felület, és az ember helyett rögzített szabály szerint lép tovább:

- a foglalkozás-visszakérdezésre az **első** opciót választja (STATUS Q42);
- a `cv_match` két külön mért szakasz: futás a megerősítési listáig → egy köteg megerősítés (11.3);
- a felhasználó gondolkodási és olvasási ideje kimarad a mért időből, és a jelentés ezt kiírja.

### 16.2 Mérőszámok

p50, p95, p99 késleltetés útvonalanként (a legközelebbi rang módszerével); átviteli sebesség; hibaarány; 5xx-ek és újrapróbálások
száma; az első hasznos tartalom ideje (az első `rag` vagy `candidate` esemény; az összefoglaló csak
ellenőrzés után, egyben jelenik meg, 8.3); csomópontonkénti időarány a nyomkövetésből; prefill és
decode aránya az Ollama számlálóiból; sorban állási idő (`queue_ms`); konténerenkénti memória és a
Windows commit-értéke. A jelentés megnevezi a szűk keresztmetszetet bizonyítékkal, és két
optimalizációt a várt és a mért hatásával (O1, O2).

### 16.3 Kalibráció és hordozhatóság

A **munka** gépfüggetlen: LLM-hívások, prompt- és kimeneti tokenek, beágyazások száma kérésenként,
útvonalanként. A **sebesség** gépfüggő: ezt a `calibrate` parancs méri (prefill és decode token/s,
beágyazás doc/s), és a hardverprofillal együtt rögzíti. Az első kalibrációs értékek a
referenciagépről az ADR-012-ben vannak (prefill 36, decode 8,8 token/s).

A becsült kérésidő:

```
T(kérés) ≈ Σ_hívások [ prompt_tokens / prefill_tps + output_tokens / decode_tps + t_betöltés ]
          + beágyazások / embed_dps + T_mock(útvonal)
```

ahol `T_mock` a mock-futásban mért, LLM nélküli többletköltség. A jelentés minden útvonalra a
becslést és a mérést egymás mellett közli; egy másik gépen a `calibrate` lefuttatása után
ugyanez a képlet adja a várható értéket. Az M1 kinyerési hívásain a képlet 9%-kal becsült fölé
(ADR-012).

### 16.4 Optimalizációk

| # | Mi | Várt hatás | Állapot |
|---|---|---|---|
| **O1** | Kinyerési gyorsítótár (maszkolt CV hash-e + promptverzió + modelldigest) | a keverék átlaga 179 s-ról 38 s-ra csökken (képlet) | bekapcsolva; T3 és T4 méri |
| **O2** | Prompt-előtag gyorsítótára (`LLAMA_ARG_CACHE_RAM`) | a közös előtag prefillje 47%-kal rövidebb (L2), de memóriát kér | kikapcsolva; T6 dönt |
| O3 | Kevesebb LLM-hívás: gombbal küldött szándék a `plan` helyett | −20 s kérésenként | beépítve |
| O4 | Rövidebb kinyerési kimenet (például `en_term` nélkül) | a decode a kinyerés kétharmada; a nyereség és a minőségvesztés nem mért | csak javaslat |
| O5 | Párhuzamos dekódolás (`OLLAMA_NUM_PARALLEL=2`) | +16% átvitel, de minden kérés lassabb (L2) | **mérve, elvetve** |

## 17. Repó-szerkezet

```
src/esco_hr_agent/
  config.py              # beállítások, HW_PROFILE, környezeti változók
  llm/                   # LLM protokoll, ollama és mock háttér, prompt-betöltő, javítás
  prompts/               # <név>.v<n>.md (plan.v1, rewrite_query.v1, extract_skills.v3, …)
  esco/                  # forrás-adapterek (api, snapshot), normalizálás, katalógus (SQLite)
  ingest/                # betöltő pipeline és manifest
  retrieval/             # BM25, beágyazó (ONNX), Qdrant-tár, súlyozott RRF-fúzió, pontos címkeegyezés
  rag/                   # RAG-algráf: állapot, csomópontok, gráf
  extraction/            # CV-kinyerés: sorszámozás, folytató hívás, eldobási szabályok, gyorsítótár (ADR-013)
  domain.py              # a közös adatmodellek (kérés, terv, jelölt, válasz); minden csomag ezt használja
  trace.py               # nyomkövetési esemény és a csomópont-dekorátor
  graph/                 # fő gráf: állapot, csomópontok, routerek, gráfépítés, reducerek, checkpoint-típusok
  tools/                 # skill_gap, compare_candidates, find_interview_slots, invitation (draft, send), esco_lookup, cv_text
  guards/                # PII-maszkolás, injekciójelzés, hivatkozás-ellenőrzés (8.3), megkötések (8.4), tiltott kifejezések
  api/                   # FastAPI app, sémák, SSE, munkamenet- és CV-tár
  ui/                    # Streamlit app
  evaluation/            # értékelő futtató és mérőszámok
  loadtest/              # terheléses kliens, calibrate, hardverprofil
data/
  snapshot/              # ESCO v1.2.1 hu+en snapshot + manifest (a repóban, STATUS Q7)
  synthetic/             # szintetikus CV-k, naptárak
  raw/, models/, index/  # git-ignored (letöltött nyers adat; beágyazó modellfájl; katalógus és BM25)
eval/                    # questions.hu.yaml (gold), eredmények
tests/                   # csomagonként egy mappa; a valódi modellt hívók `llm` jelölővel (`poe test-llm`)
spikes/                  # mérések (nem termékkód)
docs/                    # DESIGN, ADR-ek, feladatkártyák, STATUS
Dockerfile, compose.yaml, compose.mock.yaml, compose.dev.yaml
.github/workflows/       # CI: `poe check`, mock LLM-mel
```

## 18. Rögzített verziók

| Elem | Verzió | Forrás / megjegyzés |
|---|---|---|
| Python | 3.12 | `pyproject.toml` |
| LangGraph | 1.3.3 (`langgraph-checkpoint` 4.3.2) | PyPI, 2026-12-12; S2 még az 1.3.2-n futott, a járó váz tesztjei (T-06) az 1.3.3-on ismétlik meg a mintáit. `>=1.3,<1.4`, pontosan a `uv.lock`-ban |
| `langgraph-checkpoint-sqlite` | 3.2.0 | aszinkron SQLite checkpointer |
| FastAPI / Streamlit / Pydantic | 0.167 / 1.68 / 2.14 | PyPI, 2026-12 |
| `qdrant-client` / Qdrant szerver | 1.20.1 / `v1.20.3` | |
| `bm25s` / `PyStemmer` | 0.3.17 / 3.2.1 | |
| `onnxruntime` / `tokenizers` | 1.32.0 / 0.23.3 | beágyazó; az E1 és az R1 ezen futott |
| `PyYAML` / `tzdata` | 6.0.4 / 2026.6 | a minta-naptárak (csak biztonságos betöltő); időzóna-adatok: Windowson és a vékony Docker-képben nincs rendszerszintű |
| `pypdf` | 7.3 | BSD; a PyMuPDF AGPL licence miatt kimarad |
| Ollama | `ollama/ollama:0.40.21` @ `sha256:8079c3b9ed3c128e1eb2f5f59157f5ad895b7050eb8a9fcd4c06f496b282c3fd` | az L1, L2 és M1 ezen futott |
| ESCO | v1.2.1 | S1 |
| LLM | `gemma3:4b-it-q4_K_M` @ `68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7` | 3,35 GB; Gemma Terms of Use (ADR-007) |
| LLM-alternatíva (F4-abláció) | `qwen3:4b-instruct-2507-q4_K_M` @ `0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0` | Apache-2.0 (ADR-007) |
| LLM-beállítások | `temperature=0`, `seed=42`, `num_ctx=4096`, `num_thread=4`, `LLAMA_ARG_CACHE_RAM=0`, `OLLAMA_NUM_PARALLEL=1` | ADR-012 |
| Beágyazó | `intfloat/multilingual-e5-small` @ `614241f622f53c4eeff9890bdc4f31cfecc418b3`, `onnx/model.onnx` fp32 | SHA-256 `ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665`; tokenizer `onnx/tokenizer.json` SHA-256 `0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39`; MIT (ADR-008) |
| Reranker | nincs | ADR-009 |
| Fúziós súlyok, `tau_low` 0,856 / 0,851 | R1 (2026-12-12) | `spikes/reranker/results.json`; DESIGN 6.1 |
| `tau_low` 0,835 (szűrt készségkeresés) | M1 (2026-12-13) | `spikes/reverse-matching/results/`; ADR-013 |

## 19. Kihagyott elemek és az első változat

### 19.1 Tudatosan kihagyott elemek

| Elem | Miért maradt ki |
|---|---|
| Szabad eszközválasztású ReAct-ágens | Kis CPU-s modellel lassú és megbízhatatlan; minden lépés egy LLM-hívás (ADR-001). |
| Natív tool calling | A kis modellek ebben gyengék; a strukturált kimenet ellenőrizhetőbb (ADR-002). |
| CV-illesztés LLM nélkül (B), vagy LLM-es igen/nem ellenőrzéssel (C) | Az M1 szabálya szerint a pontosságuk nem elég; B-t az F4 ablációként méri, ha marad idő (ADR-013, STATUS Q79, Q93). |
| Lefedettség és sorrend emberi megerősítés előtt | Az M1-ben 265 említésből 3 volt automatikusan elfogadható; a szám félrevezetne (11.3). |
| Kis modell 8 GB-os gépre | A mért 2B-s jelölt nem elég jó kinyerésre (ADR-007). |
| Több munkakör egy kérésben | Egy kérés egy munkakör. A rendszer nem ismeri fel megbízhatóan a többszörös hirdetést; a felület kiírja a szabályt, és a foglalkozást úgyis a felhasználó választja. |
| Az összefoglaló szavankénti megjelenítése | Ellenőrizetlen mondatot mutatna; a szöveg az ellenőrzés után, egyben jelenik meg (8.3). |
| OCR, szkennelt PDF | Kép alapú PDF-re „nem olvasható” a válasz; a szintetikus CV-k szöveges PDF-ek. |
| 6 000 karakternél hosszabb CV | Nem fér bele a modell ablakába; szakaszolás helyett őszinte elutasítás (8.1). |
| Valódi e-mail és naptár | Mock outbox és szintetikus naptár; a valódi integráció kívül esik a prototípuson. |
| Hitelesítés, több bérlő | Csak `127.0.0.1`-re kötött portok; a README megnevezi. |
| Postgres checkpointer, több API-példány | Egy API-példány SQLite checkpointerrel elég; a skálázási út leírva (ADR-011). |
| Részleges egyezés a készség-hierarchián (tágabb készség) | Csak pontos URI-egyezés számít; egyszerűbb és magyarázható. Javítási irányként megnevezzük. |
| ESCO képesítések (qualifications) pillér | A használati esetekhez nem kell. |
| LLM-bíró a fő mérőszámokhoz | A gold URI-k egzakt pontozást engednek; kis helyi bíró gyenge volna. Csak a nyelvi minőséget pontozza ember. |
| Finomhangolás | Nincs rá adat és idő; a promptok verziózottak. |
| Reranker (cross-encoder) | Az R1 szerint az olcsó modell nem javít (hit@1 −1,1 [−7,8; +6,1] pont), az erős a késleltetési korlát 6–10-szerese (ADR-009). |
| Nagyobb beágyazó (`bge-m3`) | Nem lépi át a Q27 sávját; ára 85 perces indexépítés és előre számolt vektorok. Fejlesztési útként az ADR-008 rögzíti a mért költséggel (STATUS Q33). |
| Pontszám alapú automatikus elfogadás | A 90%-os pontosság sem az R1, sem az M1 adataival nem igazolható; automatikus csak a pontos címkeegyezés (ADR-006, STATUS Q31, Q32). |

### 19.2 Építési szeletek (STATUS Q84)

A terv egésze nagy egy prototípushoz. Ezért három szeletben épül, és minden szelet önmagában fut. Már
az első teljesíti a feladatkiírás szerkezeti minimumát.

| Szelet | Tartalom | Mit teljesít |
|---|---|---|
| **1.** | adatbetöltés (letöltő az E0 kódjából, normalizálás, snapshot, indexek); RAG-algráf; `guard_input`, `plan`, `resolve_occupation`, `select_occupation`, `assess_candidate`, `compose_answer`; UC1 és UC3 a megerősítési táblázattal; `search_esco`, `skill_gap`; mock LLM; Streamlit; `Dockerfile`, `compose.yaml` | 6 csomópont, feltételes útvonalak, `Send`, 2 eszköz (egy nem visszakeresési), UI, Docker |
| **2.** | UC4: `prepare_interview`, `approve_and_send`, `find_interview_slots`, `draft_invitation`, `send_invitation`; UC2; PDF-feltöltés | 8 csomópont, emberi jóváhagyás |
| **3.** | `calibrate`, értékelés, terheléses teszt, `warm-cache`, README | értékelés és teljesítményelemzés |

Amíg egy szelet nincs kész, a hozzá tartozó kérésre a rendszer ezt válaszolja: „Ez a funkció ebben a
változatban még nem érhető el.”

**Ami csak akkor készülhet el, ha a három szelet kész:**

- korlátozott keresés, ha a Qdrant futás közben kiesik (T-35, STATUS Q93; a kártya kész);
- a B módszer ablációja (T-43, STATUS Q93; a kártya kész): a hatását az M1 már 12 CV-n megmérte;
- LLM-es minősítő (grader) ablációja a RAG-algráfban;
- `compose.gpu.yaml` (nem tudjuk tesztelni) és `compose.host-ollama.yaml`;
- a `high` profil saját beállításai;
- a T2 terheléses futás (mock, szimulált késleltetéssel): a T5 ugyanezt valódi modellel méri.

Egyik sem feladatkövetelmény.

## 20. Kockázatok és nyitott kérdések

### 20.1 Kockázatok

1. **Lassú a CPU-n.** Egy új CV feldolgozása kb. 2 perc, három CV-s illesztés 6,5 perc a
   megerősítési listáig (9.2). *Kezelés:* gyorsítótár (a bemutató CV-kre a telepítéskor kész),
   kevés hívás, előre kiírt becsült idő, jelöltenként érkező eredmény.
2. **A rendszer nem talál meg mindent.** Az M1-ben a 0,835-ös küszöbbel a meglévő kötelező készségek
   kb. negyede nem került a megerősítési listára, és a 0,835 teljes mondatokra, nem a kinyerés rövid
   kifejezéseire illesztett. *Kezelés:* a „nem találtam rá bizonyítékot” megfogalmazás, a kézi
   megjelölés lehetősége, interjúkérdés minden ilyen készségre; új fejlesztői CV-ken a küszöb
   újraillesztése (ADR-013).
3. **A megerősítés munka.** CV-nként átlag 16 sor, három CV-nél kb. 48. Aki siet, gondolkodás
   nélkül végigkattintja, és akkor az emberi kontroll csak látszat. *Kezelés:* nincs előre jelölt igen
   és nincs „mindent elfogadok” gomb; a bizonyíték ott van a sorban (11.3). Hogy ez elég-e, csak
   valódi felhasználókkal derülne ki; ezt nem mértük. Egy kézi kipróbálás (2026-12-17) után a döntés
   megmaradt (STATUS Q204): előre bejelölt válasz nincs; a felület a várakozó sorokat azóta külön mutatja
   (T-57).
4. **A teljes termék memóriája a határon van.** Mérve (12.2): 6 és 7 GB-os VM-ben is használ egy kevés
   cserehelyet, a futás ettől lefut. *Kezelés:* mindkét előre rögzített lépés megtörtént (`use_mmap`, 7 GB);
   a referenciagép beállítása 7 GB (STATUS Q193).
5. **A modell kimenete nem ismételhető,** ritkán ismétlési hurokba kerül (ADR-007). *Kezelés:*
   háromszor futó értékelés, gyorsítótár, egy újrapróbálás, zárt hibázás.
6. **A foglalkozás-keresés célja valószínűleg nem teljesül.** A cél hit@3 ≥ 80%; az R1 alapvonala
   hit@5-re 75,6% [68,9; 81,7], a magyar alternatív címkék nélküli, tehát pesszimista indexen. A cél
   marad (STATUS Q48), az F4 őszintén jelenti.
7. **Kevés és szintetikus az adat.** Az M1 12 CV-jét, a CV-kifejezéseket és a hirdetéseket egy szerző
   írta; a két címkéző egyezése közepes (κ = 0,47). A mért minőség valódi önéletrajzokra nem vihető
   át.

### 20.2 Nyitott kérdések

Nincs. A modell licencének kérdését a Q83 mérése döntötte el (ADR-007): marad a gemma3.

### 20.3 A tervezés utolsó körének döntései

Ezek a mérési eredmények beépítésekor születtek; a felhasználó elfogadta őket (STATUS Q85–Q88).

| Q | Döntés | Ok | Hely |
|---|---|---|---|
| Q85 | A modell nem másolja ki a munkaköri szöveget; a keresés a felhasználó maszkolt üzenetéből dolgozik | az L1-ben a gemma3 kihagyta a lényeget | 4.2, 8.1 |
| Q85 | Az injekciógyanús CV-sor el sem jut a modellhez | az M1-ben a prompt tiltása nem volt elég | 14.2, ADR-013 |
| Q85 | A kért napot kód olvassa ki a szövegből | a gemma3 a keddből hétfőt csinált | 8.4 |
| Q85 | Az összefoglaló minden mondatához hivatkozás kell, és a számait is ellenőrizzük | az L1-ben létező, de nem odaillő hivatkozás is volt | 8.3 |
| Q86, Q107, Q109 | Az `interview_prep`-nél, a `cv_match`-nél és a `cv_skills`-nél nincs összefoglaló (a Q86 szerint megerősítés után még kérhető lett volna) | a jelöltekről írt mondat hamis is lehet, és a kód nem veszi észre (P1) | 8.3, 9.1 |
| Q86 | Összehasonlítás csak a kötelező lefedettség szerint, holtversennyel | az opcionális készségeket nem kötelező megerősíteni | 7 |
| Q86 | A modell legfeljebb öt készségre ír interjúkérdést, a többire sablon | CV-nként átlag 10,6 készségre kell kérdés | 7 |
| Q86 | A felhasználó bármelyik készséget megjelölheti meglévőként | a lista a meglévők kb. negyedét nem kínálja fel | 11.3 |
| Q87 | Bemeneti korlátok: üzenet 3 000, CV 6 000 karakter; egy kérés egy munkakör | a 4 096 tokenes ablak | 8.1, 2 |
| Q88 | Előre rögzített szabály a prompt-gyorsítótár és a `use_mmap` bekapcsolásához, 10 kérésen mérve | a STATUS Q73 és Q76 nem mondta ki, mi az „érdemben” | ADR-012, 16.1 |
