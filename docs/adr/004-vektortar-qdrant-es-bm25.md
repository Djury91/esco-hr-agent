# ADR-004: Keresési tár: Qdrant a sűrű vektoroknak, alkalmazáson belüli BM25 magyar szótövezéssel

- **Állapot:** Elfogadva
- **Dátum:** 2026-12-11
- **Kapcsolódik:** DESIGN 6. és 10. fejezet, S1 mérés

## Kontextus

A korpusz kicsi (3 039 foglalkozás + 13 939 készség = 16 978 dokumentum), de a feladat a
„skálázható adatintegrációt” hangsúlyozza, és több komponensű compose-t vár. Az S1 szerint a
magyar készség-szinonimák ritkák (14,7%), az angolok gazdagok, ezért lexikai keresés kell
magyarul és angolul is, plusz többnyelvű sűrű keresés.

## Lehetőségek

| Lehetőség | Előny | Hátrány |
|---|---|---|
| NumPy brute force (memóriában) | a legegyszerűbb; 17k × 384 skalárszorzat néhány ms | nincs perzisztencia, szűrés, skálázási történet |
| Chroma (beágyazott) | egyszerű API | nehéz függőségek; kevésbé átlátható szűrés |
| **Qdrant** (szerver a compose-ban, *helyi mód* a tesztekben ugyanazzal a klienssel) | payload-szűrés (`filter_uris`), perzisztencia, skálázható, kis kép (77 MB) | egy további konténer |
| Postgres + pgvector | a checkpointokat is tárolhatná | séma, migráció, több üzemeltetés |
| BM25 a Qdrantban (beépített ritka vektor) | egy helyen minden | a magyar szótövezés és a tokenizálás kevésbé kontrollálható és tesztelhető |

## Döntés

- **Qdrant** (`qdrant/qdrant:v1.20.3`) a sűrű vektoroknak; a tesztek és a CI a
  `qdrant-client` helyi (fájl/memória) módját használják, konténer nélkül.
- **BM25 az alkalmazásban** (`bm25s` + `PyStemmer`), két index: magyar mezők `hungarian`
  szótövezővel, angol mezők `english` szótövezővel; fájlba mentve, induláskor betöltve.
- **Fúzió** reciprok rangösszeggel (RRF, k = 60), determinisztikusan.
- A strukturált adatok (kapcsolatok, címkék, URI-validálás) **SQLite-katalógusban** vannak, nem
  a vektortárban.

## Következmények

- A keresés egy `Retriever` protokoll mögött van, így a sűrű tár cserélhető (például NumPy-ra
  a `low` profilban, ha a mérés ezt indokolja).
- Ha a Qdrant kiesik, a BM25 jelölt, korlátozott módban tovább működik (DESIGN 13).
- A szótövezés hatását ablációként mérjük (E1, és az értékelés 15.3).

## Mérés

Az S1 lefedettségi számai indokolják a kétnyelvű lexikai indexet. A BM25-változatok és a hibrid
fúzió tényleges nyereségét az E1 méri; ha a magyar szótövezés nem javít, kikapcsoljuk.
