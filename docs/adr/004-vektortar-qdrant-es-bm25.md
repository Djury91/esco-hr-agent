# ADR-004: Keresési tár: Qdrant a sűrű vektoroknak, alkalmazáson belüli BM25 magyar szótövezéssel

- **Állapot:** Elfogadva; a szótövezés és a fúzió súlyai mérve, 2026-12-12 (E1, R1; STATUS Q25,
  Q34, Q36)
- **Dátum:** 2026-12-11 (a fúzió: 2026-12-12)
- **Kapcsolódik:** DESIGN 6. és 10. fejezet, ADR-006, ADR-008; S1, E1
  ([`spikes/embedding-retrieval/`](../../spikes/embedding-retrieval/README.md)), R1
  ([`spikes/reranker/`](../../spikes/reranker/README.md))

## Kontextus

A korpusz kicsi (3 039 foglalkozás + 13 939 készség = 16 978 dokumentum), de a feladat a
„skálázható adatintegrációt” hangsúlyozza, és több komponensű compose-t vár. Az S1 szerint a
magyar készség-szinonimák ritkák (14,7%), az angolok gazdagok, ezért lexikai keresés kell
magyarul és angolul is, plusz többnyelvű sűrű keresés. A három lista összefésülésének módja
(fúzió) az E1 szerint döntően befolyásolja a minőséget.

## Lehetőségek

### Tár

| Lehetőség | Előny | Hátrány |
|---|---|---|
| NumPy brute force (memóriában) | a legegyszerűbb; az E1-ben a pontos keresés 0,2–0,7 ms lekérdezésenként | nincs perzisztencia, szűrés, skálázási történet |
| Chroma (beágyazott) | egyszerű API | nehéz függőségek; kevésbé átlátható szűrés |
| **Qdrant** (szerver a compose-ban, *helyi mód* a tesztekben ugyanazzal a klienssel) | payload-szűrés (`filter_uris`), perzisztencia, skálázható, kis kép (77 MB) | egy további konténer |
| Postgres + pgvector | a checkpointokat is tárolhatná | séma, migráció, több üzemeltetés |
| BM25 a Qdrantban (beépített ritka vektor) | egy helyen minden | a magyar szótövezés és a tokenizálás kevésbé kontrollálható és tesztelhető |

### Fúzió (E1, R1)

Hardverprofil: Intel i7-1165G7 (4 mag / 8 szál), 16 GB RAM, Windows 11, Docker nélkül,
`onnxruntime` 1.32.0; beágyazó e5-small fp32, `labels_desc` (ADR-008). R1 félretett fél,
foglalkozás 180, készség 100 lekérdezés; hit@1 / hit@5 / MRR@10, %.

| Fúzió | Foglalkozás | Készség | Megjegyzés |
|---|---|---|---|
| csak `bm25_hu` (alapvonal) | 26,7 / 37,8 / 31,0 | 26,0 / 44,0 / 33,6 | |
| 1:1:1 RRF, k = 60 (az eredeti terv) | 38,9 / 61,7 / 49,5 | 42,0 / 64,0 / 51,9 | a gyenge lexikai listák leszavazzák az erős sűrűt |
| csak sűrű | **54,4** / 73,9 / **63,3** | 49,0 / 69,0 / 57,2 | a megnevezett eszközöket, rövidítéseket elveszti |
| közös illesztett súly (`0,5 / 0,5 / 1`, k = 20) | 42,2 / 74,4 / 56,2 | = fajtánkénti | |
| **fajtánként illesztett súly** | 50,6 / **75,6** / 61,6 | 49,0 / **71,0** / **58,5** | |

## Döntés

- **Qdrant** (`qdrant/qdrant:v1.20.3`) a sűrű vektoroknak; a tesztek és a CI a
  `qdrant-client` helyi (fájl/memória) módját használják, konténer nélkül. A keresés **pontos**
  (`exact=True`), mert a minősítési küszöböt (ADR-006) pontos koszinuszon illesztettük, és a
  HNSW közelítő visszahívását nem mértük; 16 978 × 384 vektornál ez olcsó (NumPy-jal 0,2–0,7 ms,
  E1; a Qdrant pontos keresését az F3 méri).
- **BM25 az alkalmazásban** (`bm25s` + `PyStemmer`), két index: magyar címkék és magyar leírás
  `hungarian` szótövezővel, angol elsődleges és alternatív címkék `english` szótövezővel; fájlba
  mentve, induláskor betöltve. Mindkettő marad (E1, lent).
- **Fúzió:** súlyozott reciprok rangösszeg, fajtánként külön állandókkal, a három lista top-100-án:
  `score(d) = Σ_j w_j / (k + rank_j(d))`.

  | Fajta | `w_bm25_hu` | `w_bm25_en` | `w_dense` | `k` |
  |---|---:|---:|---:|---:|
  | foglalkozás | 0,1 | 0,1 | 1 | 20 |
  | készség | 0,5 | 0,5 | 1 | 20 |

  Az állandók a konfigurációban vannak, forrásként az R1-gyel (`spikes/reranker/results.json` →
  `fitted_fusion_deployed`). Az R1 fejlesztői felén illesztettük őket (STATUS Q25); **az F4
  értékelő kérdésein soha nem illesztjük újra őket.** Foglalkozásnál a beillesztett súlyozott
  fúzió marad, nem a tiszta szemantikus keresés (STATUS Q34).
- A strukturált adatok (kapcsolatok, címkék, URI-validálás, a pontos címkeegyezés) **SQLite-
  katalógusban** vannak, nem a vektortárban.

## Következmények

- A keresés egy `Retriever` protokoll mögött van, így a sűrű tár cserélhető (például NumPy-ra
  a `low` profilban, ha a mérés ezt indokolja).
- Minden találat mellett a fúziós pontszám és a sűrű koszinusz is megmarad: a minősítés a
  fúzionált első találat **koszinuszán** dolgozik, nem az RRF-pontszámon (ADR-006), mert a
  rangalapú RRF-pontszám a listák egyetértését méri, nem a relevanciát (R1: 0% `insufficient`).
- **Ha a Qdrant kiesik** (STATUS Q46; csak ha marad rá idő, Q93), a BM25 korlátozott módban tovább működik: nincs koszinusz,
  ezért nincs `insufficient`-vágás; a pontos címkeegyezés változatlan, minden más találat
  `ambiguous` ítélettel és `degraded` jelzővel, emberi megerősítésre megy (DESIGN 13).
- Ismert ár: foglalkozásnál a beillesztett fúzió a hit@5-ért hit@1-et ad fel a tiszta sűrűhöz
  képest (−3,9 [−7,2; −0,6] pont, a CI kizárja a nullát). Ez csak akkor számítana, ha egy
  foglalkozást alternatívák mutatása nélkül fogadnánk el; a terv ezt nem teszi (ADR-006, STATUS
  Q31).
- A súlyokat szűretlen keresésen illesztettük. Illesztési módban (`filter_uris`, a célfoglalkozás
  készségei) az M1 ugyanezekkel a súlyokkal mért; ott a súlyok maradnak, a küszöb külön értéket kap
  (ADR-006, STATUS Q78).
- A szótövezés és a fúzió hatását az F4 is ablációként méri (DESIGN 15.3), de csak riportál,
  nem illeszt.

## Mérés

- **E1** (`spikes/embedding-retrieval/README.md` 2.2): a **magyar szótövezés marad**:
  `bm25_hu` − `bm25_hu_nostem` hit@5 Q-skill +6,0 [0,0; +12,0], Q-skill-cv +8,0 [−2,0; +20,0],
  Q-occ +1,3 [−1,7; +4,0] pont. A **BM25-en marad**: önmagában magyar lekérdezésre használhatatlan
  (hit@5 3,7% / 7,3%), de a fúzióban a CV-kifejezéseken +6 pontot ad az angol eszköznevekből. A
  fix 1:1:1 fúzió foglalkozásnál rontott a tiszta sűrűhöz képest (e5-small hit@5 −10,0 [−14,7;
  −5,7]), ezért a súlyokat illeszteni kellett.
- **R1** (`spikes/reranker/README.md` 2. fejezet): rács 104 ponttal (k ∈ {60, 20}, BM25-súlyok
  {0; 0,1; 0,25; 0,5; 0,75; 1; 1,5}, a csak sűrű és az 1:1 is rácspont), cél a fajta halmazain
  átlagolt hit@5 a fejlesztői félen. A félretett félen az illesztett fúzió az 1:1-hez képest
  hit@5 +13,9 [+8,3; +20,0] (foglalkozás) és +7,0 [+2,0; +12,0] (készség) pont; a csak sűrűhöz
  képest +1,7 [0,0; +3,9] és +2,0 [−3,0; +7,0]. Több rácspont 0,3 ponton belül egyezik a
  fejlesztői félen, így a pontos BM25-súly nincs jól meghatározva; a minta (BM25 ≤ 0,5 súllyal,
  k = 20) igen.
