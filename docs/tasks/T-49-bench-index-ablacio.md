# T-49 – Visszakeresési abláció a bench-típusú indexen (a szinonima-halmazokhoz)

| Mező | Érték |
|---|---|
| Fázis | F4 |
| Szelet | ha marad idő (STATUS Q93, Q145); a három szelet után |
| Méret | S |
| Típus | solo |
| Függ ettől | T-42 |
| Állapot | new |
| Ág | `feat/t-49-bench-index-ablacio` |
| Design-hivatkozás | `docs/DESIGN.md` § 15.2; ADR-004; STATUS Q30, Q48, Q145 |

## Cél

A T-42 a termék indexén mér, amely a magyar alternatív címkéket is tartalmazza; a `q_occ` és a `q_skill_alt`
lekérdezései éppen ilyen címkék, ezért a termék indexén mind „szivárgó” (150/150 és 50/50), és a T-42 csak 30
foglalkozás- és 50 készség-lekérdezést számol. Ez a kártya az R1 bench-típusú indexét (magyar alternatív címkék
nélkül) építi fel csak a méréshez, hogy mind a 180 és 100 lekérdezés mérhető legyen, azonos feltétellel az R1-gyel.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/evaluation/bench_index.py` (a bench-típusú dokumentumok, külön Qdrant-gyűjtemény és BM25-fájlok
  az `data/index/bench/` alatt), `evaluation/cli.py` (`retrieval --index bench`), `eval/retrieval/README.md`
- `tests/evaluation/test_bench_index.py`, `tests/evaluation/test_bench_index_real.py` (`embed`, `docker` jelölő)

Nem része a kártyának: a termék indexének és gyűjteményének bármilyen változása; súly, `k` vagy küszöb illesztése.

## Elfogadási kritériumok

- **AC-1:** A bench-dokumentum a termék `labels_desc` dokumentuma a magyar alternatív címkék nélkül (az R1
  módszere); a gyűjtemény neve és a BM25-fájlok útvonala különbözik a termékétől, a termék indexe érintetlen (a
  teszt a termék manifestjének hash-ét a futás előtt és után összeveti).
- **AC-2:** A bench-indexen a `q_occ` és a `q_skill_alt` lekérdezések nem szivárgók (a T-42 szivárgás-ellenőrzése
  a bench-index címkéin fut), így mind a 180 és 100 lekérdezés számít.
- **AC-3:** A jelentés a T-42 formájában, külön szakaszban („bench-index, azonos feltétel az R1-gyel”) adja a
  változatok tábláját; a termék-indexes szakasz változatlan.
- **AC-4 (negatív):** Semmilyen súly, `k` vagy küszöb nem íródik vissza (a T-42 AC-5 tesztje erre is fut).
- **AC-5 (kézi):** A bench-index építése és a mérés a csendes ablakban fut (indexépítés: egyszerre egy, Q116).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi |
|---|---|---|---|
| AC-1 | `test_bench_index.py` | nincs magyar alternatív címke; külön név; a termék manifestje változatlan | mock |
| AC-2 | `test_bench_index.py` | a mini-indexen a szinonima nem szivárgó | mock |
| AC-3, AC-4 | `test_bench_index.py` | a jelentés két szakasza; `Settings.rag` változatlan | mock |
| AC-5 | `test_bench_index_real.py` | 10 lekérdezés a valódi bench-indexen | valódi fájl |

## Napló

- 2026-12-15, vezénylő: a kártya a T-42 megállapításából született (STATUS Q145).
