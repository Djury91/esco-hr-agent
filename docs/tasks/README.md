# Feladatkártyák

49 kártya: a DESIGN 19.2 szerinti 48 és a T-49 (STATUS Q145); 46 a három szeletben, három (T-35, T-43, T-49) csak akkor, ha marad idő. Az állapotuk a [STATUS](../STATUS.md) „Kártyák”
táblájában van. Egy kártya egy implementáló egy munkamenete.

## Munkacsomagok (STATUS Q92)

Kártyánként külön PR és külön átnézés 48 kört jelentene. Ehelyett az összetartozó kártyák egy
csomagban készülnek: **egy ág, egy PR, egy átnézés csomagonként**. Az implementáló továbbra is
kártyánként dolgozik. Az ág neve `feat/cs-NN-…` (NN a csomag száma); a kártyák saját `Ág` sora nem
használt.

| # | Kártyák | Mi lesz kész a végén |
|---:|---|---|
| | **1. szelet** | |
| 1 | T-01, T-02, T-03 | beállítások, katalógus, mock LLM |
| 2 | **T-04**, **T-05**, T-06 | **járó váz**: egy munkakör-kérdés végigfut modell nélkül |
| 3 | T-08, T-09 | valódi ESCO-adat a repóban |
| 4 | T-10, T-11, T-12, T-13 | valódi keresés, `poe ingest` |
| 5 | **T-14**, **T-15**, **T-20** | maszkolás, bemeneti védelem, hivatkozás-ellenőrzés |
| 6 | **T-16**, T-17, **T-18** | CV-kinyerés, gyorsítótár, lefedettség |
| 7 | **T-19**, **T-21** | a CV-illesztés végigfut |
| 8 | T-07, T-22 | valódi modell, az API alapja |
| 9 | T-23, **T-24** | futtatás, folytatás, megerősítés az API-n |
| 10 | T-25, T-26, T-27 | felület, bemutató CV-k, bemutató mock |
| 11 | T-28, T-29 | Docker, memóriamérés: **az 1. szelet kész** |
| | **2. szelet** | |
| 12 | T-30, **T-31**, **T-32** | időpontkereső, meghívó, interjúkérdések |
| 13 | **T-33**, T-34 | interjú és jóváhagyás végigfut; CV-készségek, PDF (Q122) |
| 14 | T-36 | felület az interjúhoz és a CV-készségekhez: **a 2. szelet kész** |
| | **3. szelet** | |
| 15 | T-37, T-38, T-39 | kalibráció, a 16 értékelő kérdés |
| 16 | T-40, T-41, T-42 | értékelő kód |
| 17 | T-45, T-46 | terheléses kód |
| 18 | T-44, T-47 | a két éjszakai futás |
| 19 | T-48 | README |
| | **Ha marad idő** (STATUS Q93) | |
| 20 | T-35, T-43, T-49 | korlátozott keresés Qdrant nélkül; a B módszer ablációja; visszakeresés a bench-indexen (STATUS Q145) |

**Vastagon** a 13 garancia-kártya: itt külön test-engineer írja meg előre a teszteket, mert ezeken
múlik, hogy a rendszer nem talál ki készséget, nem enged ki személyes adatot, és nem küld levelet
jóváhagyás nélkül. A többi kártyánál az implementáló maga írja a teszteket, a kód előtt (`solo`).
Az M méretű kártyát az implementer ágens készíti el, az S méretűt a vezénylő (STATUS Q101).

**Két szál** (STATUS Q114, Q115, Q117): egyszerre legfeljebb két csomag készül, külön munkapéldányban (git worktree) és külön
ágon. Próba: a 10. és a 12. csomag. Az összevonás egyesével megy, utána a másik ág a friss `main`-re kerül. Visszaállunk egy
szálra, ha az összevonásnál kódban vagy tesztben kell kézzel ütközést feloldani, vagy a párhuzamos futás miatt buknak tesztek. A
kártyák és a STATUS szövegének ütközése nem ok.

| 1. szál | 2. szál |
|---|---|
| T-25, T-26, T-27, T-28 (felület, Docker) | T-30, T-32, T-31, T-33, T-34 (interjú, PDF) |
| T-40, T-41, T-42 (értékelő kód) | T-45, T-46 (terheléses kód) |

Sorban, csendes gépen: T-29, T-37, T-44, T-47 és minden valódi modellfutás. Egyszerre csak egy: teljes `poe check`,
Docker- és indexépítés, mutációs futás (Q116); két szál alatt az ágens csak a kártyája tesztjeit futtatja, a teljes ellenőrzést a vezénylő. Közös fájlok, amelyekre összevonáskor figyelni kell:
`pyproject.toml`, `uv.lock`, `llm/demo_mock.py` (T-25, T-33).

## Pontosítások a tervhez (STATUS Q94)

A kártyák írásakor és átnézésekor ezek a hézagok derültek ki a DESIGN.md-ben. 2026-12-13-án bekerültek
a megnevezett fejezetekbe; a kártyák a `P` számmal hivatkoznak rájuk.

| # | Pontosítás | DESIGN | Kártya |
|---|---|---|---|
| P1 | A gráf nem a nyers üzenetet kapja, hanem egy azonosítót (`message_ref`). A nyers szöveg a CV-khez hasonlóan az API tárában marad, így a checkpointba sem kerül. Az 5.1 táblázata eddig ellentmondott a fejezet utolsó bekezdésének. | 5.1, 14.1 | T-05, T-06, T-15, T-22, T-23 |
| P2 | A `search_esco` két bemenettel bővül: `exact_terms` és `en_query`. Nélkülük a rövid munkakörnév és az angol kifejezés nem ér el a kereséshez. | 7 | T-04 |
| P3 | Újrafogalmazáskor a magyar kifejezések a sűrű és a magyar BM25-listába mennek, az angolok az angol BM25-listába. | 6.1 | T-04 |
| P4 | Az LLM-időkorlát legalább 30 s (ADR-012). A hívás előtt a token száma becslés: karakter / 2,87. | 8.1 | T-07 |
| P5 | Új kérésmező: `reselect` („módosítom” gomb). A `summary_requested` mezőt a Q107 törölte. | 5.1 | T-05, T-21, T-23 |
| P6 | A munkamenet megőrzi a CV-k utolsó értékelését, ebből számol újra a megerősítés. Új végpont adja a maszkolt CV-t a táblázat mellé. Ha több CV-sor is ugyanarra a készségre mutat, mindegyik látszik. | 11.1, 11.3 | T-18, T-23, T-24 |
| P7 | A foglalkozás-választás folytatási értéke: `{"choice": "<uri>"}` vagy `{"choice": "none"}`. | 4.3 | T-06, T-23 |
| P8 | A még el nem készült funkció őszinte választ ad: „ebben a változatban még nem érhető el”. | 19.2 | T-06, T-26 |
| P9 | `HW_PROFILE=high` indítási hiba, mert a beállításait nem mértük. | 12.3 | T-01, T-22 |
| P10 | Hiányzó adatnál az API elindul, de a `/ready` hamis, és megnevezi az okot. Nem támogatott beállításnál el sem indul. | 13 | T-22 |
| P11 | Interjú: 14 napos keresési ablak, délelőtt 8–12, délután 12–17 óra, a hét hétfőn kezdődik. A minta-naptárak hetente ismétlődnek, különben néhány hét múlva üresek volnának. | 7, 8.4 | T-30, T-32 |
| P12 | Szerkesztett meghívónál az új szöveg hash-e számít. | 4.3 | T-31, T-33 |
| P13 | Az utónévlista kézzel írt, néhány száz név. | 14.1 | T-14 |
| P14 | „Semleges megnevezés” = mindig az ESCO elsődleges magyar címkéje. A 3 039 címkéből 16 tartalmaz két alakot („pincér/pincérnő”); a nemre utaló alternatív címkéket a felület nem mutatja. | 14.3 | T-02 |
| P15 | A B módszer ablációs kódja az `evaluation/` alá kerül, a termék nem használja. | 15.3, ADR-013 | T-43 |
| P16 | Bemutató mock háttér: a `demo` és a `loadtest` módban egyszerű szabályokkal, szkript nélkül válaszol. Nélküle a modell nélküli bemutató és a T1 terheléses futás minden hívásnál hibával állna meg. | 8, 12.3 | T-25, T-33 |
| P17 | Az `ollama-init` nincs `setup` profilban, mert akkor a `docker compose up` hibával megáll (kipróbálva). Az `ingest` külön parancs. Új `compose.dev.yaml` nyitja meg `127.0.0.1`-en az Ollama és a Qdrant portját a fejlesztői parancsokhoz. | 12.1, 17 | T-28 |
| P18 | Korlátozott módban, ha a BM25 sem talál semmit: „nem találtam megbízható egyezést”. | 13 | T-35 |
| P19 | Ha két azonos szövegű CV egyszerre érkezik, a kinyerés egyszer fut. Az ikerpár-garancia (15.1) csak így igaz párhuzamos ágakon. | 15.1 | T-17, T-19 |
| P20 | A védett és a tiltott szavak kifejezésekre illesztenek, nem szótövekre: az „egészségügyi asszisztens” és a „Korábban dolgozott…” nem eshet ki. | 7, 14.3 | T-15, T-32 |
| P21 | Apróságok: a nyers ESCO-fájlok elrendezése az E0 szerinti (fogalmanként egy JSON); a tesztmappák a csomagokat követik; a p50/p95/p99 a legközelebbi rang módszerével készül; a CI a `poe check`-et futtatja GitHub Actionsben. | 10.2, 16.2, 17 | T-01, T-08, T-45 |
| P22 | A `TraceEvent` és a `traced` a közös `trace.py`-ba kerül (T-04), mert a RAG-algráf is használja, és a T-05 épül a T-04-re. | 4.2, 5.2 | T-04 |
| P23 | Az átfogalmazott lekérdezés nem adhat `exact` ítéletet: címkeegyezést csak az eredeti bemenet adhat. | 6.1 | T-04 |
| P24 | A `RagResult` a kipróbált kereséseket is visszaadja (`trace`), ebből lesz a fő állapot `rag_traces` mezője. | 5.1, 5.2 | T-04 |
| P25 | Ha a felhasználó szövege és a kiemelt munkakörnév két különböző foglalkozásra mutat, akkor sincs automatikus egyezés, ha csak az egyik elsődleges címke. | 6.1 | T-04 |
| P26 | A katalógushoz nem illő találat (ismeretlen, más fajtájú, szűrőn kívüli URI) „nem elérhető” hiba, nem csendes eldobás. | 6.1 | T-04, T-12 |
| P27 | A nem megbízható szöveg blokkját egy közös függvény (`tagged`) készíti, amely nem engedi a blokk lezárását a szövegből. | 8 | T-04, T-06, T-16 |
| P28 | Végzetes hiba után minden router a `compose_answer`-hez megy, nem csak a `plan` utáni. | 4.3 | T-05, T-06 |
| P29 | A „módosítom” új keresést futtat. Eddig a `select_occupation`-re ment, ahol az új futásban nincs lista, ezért ugyanazt a foglalkozást fogadta volna el újra. | 4.3, 11.2 | T-05, T-06, T-23 |
| P30 | A közös adatmodellek a `domain.py`-ba kerülnek, mert a `guards/`, a `tools/` és az `api/` is használja őket. | 17 | T-05 |
| P31 | A checkpoint szigorú típuslistával dolgozik, és az állapot típusai pontosan visszatöltődnek. | 5.1 | T-05, T-22 |
| P32 | A `plan` promptja a CV-k sorszámát kapja, nem a valódi azonosítójukat; a célzott jelöltet a kód fordítja vissza. | 4.2 | T-06 |
| P33 | Az alternatív nevek angol tartaléka csak akkor él, ha a fogalomnak magyar neve sincs; különben angol szinonimák kerülnének a magyar keresőindexbe. | 10.2 | T-09, T-10 |
