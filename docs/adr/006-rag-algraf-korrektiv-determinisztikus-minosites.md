# ADR-006: RAG-algráf: Corrective RAG szerkezet, determinisztikus minősítéssel

- **Állapot:** Elfogadva, 2026-12-12: szerkezet, pontszám és küszöbök (R1; STATUS Q31, Q32, Q35,
  Q36, Q38, Q39, Q43, Q44, Q46); 2026-12-13: külön küszöb a `cv_match`-hez (M1; STATUS Q50, Q78),
  foglalkozásnál csak az elsődleges címke `exact` (STATUS Q95), a páros nevek mindkét tagjával (STATUS Q97)
- **Dátum:** 2026-12-11 (a küszöbök és a `rerank` csomópont elhagyása: 2026-12-12)
- **Kapcsolódik:** DESIGN 4.3, 5.2, 6., 11.3 fejezet, ADR-004, ADR-008, ADR-009, ADR-013; mérés:
  [`spikes/reranker/`](../../spikes/reranker/README.md) (R1, 5. fejezet),
  [`spikes/reverse-matching/`](../../spikes/reverse-matching/README.md) (M1, „Q50”)

## Kontextus

A feladat dedikált, moduláris RAG-algráfot kér. Két helyen keresünk: munkaköri szövegből
foglalkozást (kérésenként egyszer), és CV-említésből készséget (CV-nként átlag 22-szer, M1). A
klasszikus Corrective RAG LLM-mel minősíti a találatokat, és rossz eredménynél újrafogalmaz.
CPU-n egy ilyen rövid LLM-hívás is 7–13 másodperc (M1, L2).

A minősítés két kérdésre felel: (1) van-e egyáltalán megbízható ESCO-egyezés (ha nincs, őszinte
„nem találtam”), és (2) elfogadható-e az első találat ember nélkül. Egy rosszul elfogadott
foglalkozás csendben megváltoztatja a teljes választ; egy rosszul elfogadott készség a jelölt
lefedettségét.

## Lehetőségek

### Szerkezet

| Lehetőség | Előny | Hátrány |
|---|---|---|
| Egyszerű retrieve → generate | gyors | nincs önjavítás; a gyenge találat hallucinációhoz vezet |
| CRAG LLM-graderrel minden kísérletnél | a „tankönyvi” változat | +1 hívás kísérletenként; készségmódban CV-nként percek; kis modell ítélete ingadozó |
| **CRAG küszöbös graderrel**: `formulate_query` → `hybrid_retrieve` → `grade` → (újra \| vége), LLM csak az újrafogalmazásban | a „modell javasol, kód dönt” elvet követi; olcsó; kalibrálható | a küszöböket mérni kell |

### Minősítő pontszám (R1)

Hardverprofil: Intel i7-1165G7 (4 mag / 8 szál), 16 GB RAM, Windows 11, Docker nélkül,
`onnxruntime` 1.32.0; e5-small fp32 a beillesztett fúzióval (ADR-004). Illesztés a fejlesztői
félen, mérés a félretett félen (foglalkozás 180, készség 100 lekérdezés), majd fordítva
(STATUS Q19). Alapvonal: „minden első találatot elfogadunk”, ennek pontossága a hit@1:
foglalkozás 50,6% [42,8; 57,8], készség 49,0% [39,0; 59,0].

| Pontszám | Tud-e „nincs egyezést” mondani? | Tud-e 90%-os pontosságú „biztos” sávot? |
|---|---|---|
| fúziós RRF-pontszám (normalizálva) | **nem**: a lekérdezések 0%-a kerül `insufficient`-be; rangalapú, a listák egyetértését méri, nem a relevanciát | foglalkozás: nincs megvalósítható pont; készség: 66,7% [41,7; 90,9] a félretett félen |
| **a fúzionált első találat sűrű koszinusza** | **igen** (lent) | foglalkozás: nincs a fejlesztői félen; fordított félen 67,2% [55,4; 78,7]; készség: 81,8% [64,3; 95,7] 22%-os részaránynál, fordított félen nem megvalósítható |
| cross-encoder logit | a legjobban szétválaszt | nem elérhető: nincs reranker (ADR-009) |

## Döntés

- **Három csomópont:** `formulate_query` → `hybrid_retrieve` → `grade`. A korábbi `rerank`
  csomópont megszűnt (ADR-009).
- **A `grade` determinisztikus, sorrendben:**
  1. **`exact`**, ha a normalizált lekérdezés (NFC, kisbetű, szóközök és szélső írásjelek
     egységesítve) pontosan egy, az adott fajtájú (és `filter_uris` esetén a szűrt halmazba eső)
     fogalom címkéjével egyezik: készségnél bármelyik magyar vagy angol címkével, foglalkozásnál
     csak az **elsődlegessel** (STATUS Q95). Más címkeegyezésnél (több fogalom, vagy foglalkozásnál csak
     mellékcímke) az ítélet `ambiguous`, az egyező fogalmakkal a lista elején. Ez katalógus-
     lekérdezés, nem pontszám. Ez az egyetlen automatikus elfogadás (STATUS Q31, Q32).
  2. **`insufficient`**, ha a fúzionált első találat sűrű koszinusza `< tau_low`:
     **foglalkozás 0,856; készség a teljes katalógusban 0,851; készség egy foglalkozás készségeire
     szűrve (`filter_uris`) 0,835** (STATUS Q78). A válasz: „nem találtam megbízható
     ESCO-egyezést”, gyenge találatok nélkül.
  3. **`ambiguous`** egyébként: a fúzionált lista első 5 jelöltje megy tovább, emberi
     megerősítésre (STATUS Q43).
- **Pontszám alapú `confident` sáv nincs, egyik fajtánál sem.** A `tau_high` és a `margin`
  megszűnt. Foglalkozásnál a felhasználó mindig megerősít az 5 jelöltből, LLM-hívás nélkül
  (STATUS Q31, Q43). Készségnél csak a pontos címkeegyezés automatikus, minden más emberi
  megerősítésre vár (STATUS Q32), és a pontos egyezés is csak akkor automatikus, ha a hivatkozott CV-sor is megnevezi a
  készséget (STATUS Q105, Q110, ADR-013). Az M1 ezt megerősítette: 90%-os pontosságú sáv ott sincs; a 15
  legjobb pontszámú párnak a két félen 73%-a, illetve 67%-a volt helyes.
- Újrapróbálás csak `insufficient` ítéletnél, `max_attempts` korláttal: foglalkozásnál 2
  (legfeljebb +1 LLM-hívás az újrafogalmazásra), készségnél 1 (nincs LLM).
- Illesztési módban a készségkeresés a célfoglalkozás készségeire szűr (`filter_uris`).
- A lefedettségbe csak az `exact` és az ember által megerősített normalizálás számít be.
- Az LLM-grader nem készül el az első változatban; ha marad idő, ablációként mérhető (DESIGN 19.2).

## Következmények

- A boldog úton a RAG nulla LLM-hívás; ez a legnagyobb egyedi megtakarítás CPU-n.
- **Zárt hibázás kódból:** a „nincs megbízható egyezés” döntést a koszinusz-küszöb hozza, nem a
  modell; a nem pontos egyezést soha nem fogadja el kód ember nélkül. Ennek ára mérhető (lent):
  a vágás alá kerülő lekérdezések egy részénél a helyes válasz a top-5-ben lett volna.
- A foglalkozás-útvonalak többsége így emberi visszakérdezéssel jár (`interrupt`): 5 jelölt,
  ISCO-kóddal és a leírás első mondatával; a pontos egyezést a felhasználó „módosítom”-mal
  felülírhatja (STATUS Q43; DESIGN 11.2).
- Készségnél a pontos egyezésen túli normalizálás megerősítésig nem számít. Megerősítés előtt
  nincs lefedettségi szám, csak háromállapotú lista, kötegelt megerősítéssel, `interrupt` nélkül
  (STATUS Q44; DESIGN 11.3). Az M1-ben 265 említésből csak 3 volt pontos címkeegyezés, tehát a
  megerősítés nem ritka kivétel, hanem a szokásos út.
- A küszöbök a konfigurációban vannak, forrásként az R1-gyel (`spikes/reranker/results.json` →
  `thresholds.dense_cos.*.fit_on_dev.tau_low`, három tizedesre kerekítve); az F4 értékelő
  készletén soha nem illesztjük újra őket. Az e5-small fp32 koszinuszához tartoznak: más modell
  vagy a qint8 változat saját illesztést kíván (ADR-008).
- A sűrű koszinusz akkor is kell, ha az első találat csak a BM25-listákból jött: ilyenkor a kód a
  tárolt vektorából számolja (a fúzionált első találat a sűrű top-100-ban jellemzően benne van).
- Foglalkozásnál a mellékcímke nem elég az automatikus elfogadáshoz (Q95, a teljes v1.2.1 kiadáson mérve):
  570 foglalkozás magyar elsődleges címkéje más foglalkozásnál is szerepel, és ebből 566-nál csak egynek az
  elsődleges címkéje, tehát a régi szabály fölöslegesen kérdezett volna. Fordítva, 37 206 címke egyetlen
  foglalkozás mellékcímkéje, és ezek közt van téves megfelelés is (területfejlesztő → ingatlanfejlesztő). Az
  ára egy kattintás olyankor, amikor a felhasználó mellékcímkét ír be („titkárnő”).
- A pontos címkeegyezés aránya az R1 készletein nem mérhető (a lekérdezések szerkezetükből
  adódóan nem címkék); CV-említéseken 1,1% (3/265, M1), foglalkozásnévre az F4 méri.
- Az algráf külön lefordított gráf, saját tesztekkel; a fő gráf a `search_esco` függvényen át
  hívja.

## Mérés

R1 (`spikes/reranker/README.md` 5. fejezet, `results.json` → `thresholds`). Előre rögzített cél:
(1) a „biztos” sáv pontossága ≥ 90%, legalább 15 fejlesztői lekérdezéssel a sávban, különben nincs
sáv; (2) a `tau_low` a legnagyobb érték, amely a hasznos (top-5-ben aranyat tartalmazó) fejlesztői
lekérdezések legfeljebb 10%-át küldi `insufficient`-be.

| Fajta | `tau_low` (fejlesztői fél) | Fordított fél `tau_low` | `insufficient` arány (félretett) | Ebből arany a top-5-ben | `ambiguous` arány | Ebből arany a top-5-ben |
|---|---:|---:|---:|---:|---:|---:|
| foglalkozás | 0,856 | 0,856 | 14,4% [9,4; 20,0] | 50,0% | 85,6% | 79,9% |
| készség | 0,851 | 0,853 | 19,0% [12,0; 27,0] | 21,1% | 59,0% + 22,0% (az R1-ben még `confident` sáv, amely most `ambiguous`) | 79,7% (a 59,0%-os részen) |

- A 90%-os cél **egyetlen pontszámnál sem vihető át** a félretett félre (a reranker kivételével,
  amely nincs). 15–25 lekérdezéses sávban az intervallum ±15–25 pont, így 90%-os garancia ezzel az
  adattal nem igazolható; ahol sáv volna, ott a mért pontosság ≈ 80%. Ezért a Q14 óvatos szabálya
  szerint nincs pontszám alapú sáv.
- A koszinusz-vágás készségnél jól szétválaszt: a 0,851 alatti lekérdezéseknél az arany 21%-ban
  van a top-5-ben, felette 80%-ban. Foglalkozásnál gyengébb: 50% vs 80%.
- A CV-kifejezéseken (a tényleges készség-használat) a vágás aránya nagyobb: a félretett
  `q_skill_cv` 40%-a, a `q_skill_cv2` 24%-a `insufficient`. A szűrt keresést (`filter_uris`) az R1
  nem szimulálta; ezt az M1 mérte (lent).

**M1 (Q50), szűrt keresés CV-mondatokon** (i7-1165G7, 16 GB, Docker nélkül; 12 szintetikus CV, 377
mondat, ugyanaz a 10%-os szabály, kétszeres keresztillesztés):

| | 1. fél | 2. fél |
|---|---:|---:|
| Újraillesztett `tau_low` | **0,835** | 0,839 |
| Elveszett hasznos mondat a másik félen, újraillesztett értékkel | 4/51 (7,8%) | 7/56 (12,5%) |
| Ugyanez a katalógus 0,851-es értékével | 21/51 (41,2%) | 23/56 (41,1%) |
| Megállított haszontalan mondat, új / régi érték | 65,0% / 80,8% | 63,5% / 80,9% |

A katalógus küszöbe tehát nem vihető át a szűrt keresésre. Az új érték teljes mondatokra illesztett;
a termék rövid kifejezésekkel keres, ezért új fejlesztői CV-ken újra kell illeszteni, ezen a 12-n
soha (ADR-013, 3. döntés).

Az LLM-grader ablációja elmarad az első változatból (DESIGN 19.2).
