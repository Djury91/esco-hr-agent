# T-42 – Visszakeresési értékelés a félretett félen és az LLM nélküli ablációk

| Mező | Érték |
|---|---|
| Fázis | F4 |
| Szelet | 3. szelet (mérés és dokumentáció) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-12, T-13, T-41 |
| Állapot | new |
| Ág | `feat/t-42-visszakereses-ablaciok` |
| Design-hivatkozás | `docs/DESIGN.md` § 15.2 (visszakeresési réteg), 15.3 (4.), 6.1 (állandók); ADR-004, ADR-009; STATUS Q19, Q25, Q30, Q48 |

## Cél

A visszakeresési réteget az R1 félretett felén mérjük, LLM nélkül (180 foglalkozás- és 100 készség-lekérdezés), és
egyszerre egy változót váltva: csak BM25 / csak sűrű / 1:1 RRF / súlyozott RRF; magyar szótövezés be/ki. A
fúziós súlyokat és a `tau_low`-t **soha nem illesztjük újra**.

## Hatókör

Módosítható fájlok:

- `eval/retrieval/q_occ.heldout.json`, `q_occ_ad.heldout.json`, `q_skill_alt.heldout.json`,
  `q_skill_cv.heldout.json`, `q_skill_cv2.heldout.json`, `eval/retrieval/split.json` (másolatok a spike
  benchmark-fájljaiból, csak a félretett fél), `eval/retrieval/README.md`
- `src/esco_hr_agent/evaluation/retrieval_eval.py`, `evaluation/variants.py`, `evaluation/cli.py`
  (`retrieval` alparancs), `pyproject.toml` (poe feladat: `eval-retrieval`)
- `tests/evaluation/test_retrieval_eval.py`, `tests/evaluation/test_variants.py`,
  `tests/evaluation/test_retrieval_data.py`, `tests/evaluation/test_retrieval_real.py` (`embed` jelölő)

Nem része a kártyának:

- A B módszer ablációja (T-43). A rerankerek (ADR-009: az R1 elvégezte).

## Elfogadási kritériumok

- **AC-1:** Az `eval/retrieval/` mappa a spike `benchmarks/` halmazainak **félretett felét** tartalmazza
  (a `split.json` szerint: `q_occ` 150, `q_occ_ad` 30, `q_skill_alt` 50, `q_skill_cv` 25, `q_skill_cv2` 25);
  a másolatok SHA-256-ja a `split.json`-ban rögzített forrás-hash-ekkel egyezik. Az összeg: **180**
  foglalkozás- és **100** készség-lekérdezés.
- **AC-2 (negatív):** A fejlesztői (dev) fél lekérdezései **nem** kerülnek az `eval/retrieval/`-be, és a
  kód nem tud dev-lekérdezést jelenteni (a teszt a fájlok azonosítóit a `split.json` dev-listájával veti
  össze: nincs átfedés).
- **AC-3:** A `evaluate_retrieval(variant, kind, queries, retriever_factory)` kiszámolja: hit@1, hit@3, hit@5
  és MRR@10 darabszámmal (k/n) és 95%-os Wilson-intervallummal (T-41 `wilson`).
- **AC-4:** A változatok: `bm25_only` (a két BM25-lista fúziója, sűrű nélkül), `dense_only` (csak a sűrű
  lista), `rrf_1_1` (a három lista RRF-je 1:1:1 súllyal), `weighted` (a **telepített** súlyok: foglalkozás
  0,1 / 0,1 / 1, készség 0,5 / 0,5 / 1; `k` = 20); és `stemming_off`: a `weighted` a magyar szótövezés nélkül
  (az angol index marad). Egyszerre egy változó változik.
- **AC-5 (negatív, nincs újrailleszés):** A kód semmilyen súlyt vagy küszöböt nem ír vissza a
  konfigurációba; egy teszt a futtatás előtt és után összeveti a `Settings.rag` értékeit (változatlanok), és
  a modul nem tartalmaz illesztő (fit) függvényt (a teszt a modul publikus neveit ellenőrzi).
- **AC-6:** A jelentés (a T-41 jelentésformátumával) minden változatra és fajtára a táblát adja, mellette az R1
  alapvonallal: foglalkozás hit@1 / hit@5 50,6% / 75,6% [68,9; 81,7], készség 49,0% / 71,0% [62,0; 80,0]; az
  1:1 RRF és a `bm25_hu` további alapvonalként. A hit@3 ≥ 80%-os célt a hit@5-alapvonal mellett jelzi (STATUS Q48).
- **AC-7:** Az indexet a termék mintája szerint építi (a T-13 pipeline; **`labels_desc` dokumentumok, magyar
  alternatív címkékkel**) — az R1 a bench-változatot (magyar alternatív címkék nélkül) használta, ezért a mért
  értékek nem azonosak az R1-ével; a jelentés ezt kimondja.
- **AC-8 (negatív, szivárgás):** Egy lekérdezés, amely szó szerint egyezik valamely `hu`/`en` elsődleges vagy
  alternatív címkével az indexben, a jelentésben „szivárgó” jelölést kap és nem számít bele (a T-42 a
  spike-ellenőrzést megismétli a termék indexén).
- **AC-9 (valódi fájlok, kézi):** `uv run poe eval-retrieval` a valódi indexen és a valódi beágyazón lefut, és
  a `eval/results/retrieval/report.md`-ben tárolja a táblát a hardverprofillal. Kézi parancs: `uv run poe
  test-manual` (`embed` jelölő, csak egy gyors, 10 lekérdezéses próba).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/evaluation/test_retrieval_data.py` | darabszámok; hash-ek | mock |
| AC-2 | `tests/evaluation/test_retrieval_data.py` | nincs dev-azonosító | mock |
| AC-3 | `tests/evaluation/test_retrieval_eval.py` | mini-index, `HashEmbedder`: kézi hit@k és MRR | mock |
| AC-4 | `tests/evaluation/test_variants.py` | öt változat; egyszerre egy változó | mock |
| AC-5 | `tests/evaluation/test_retrieval_eval.py` | `Settings.rag` változatlan; nincs fit-függvény | mock |
| AC-6 | `tests/evaluation/test_retrieval_eval.py` | a jelentés alapvonal-oszlopa | mock |
| AC-7 | `tests/evaluation/test_retrieval_eval.py` | az index típusa a jelentésben | mock |
| AC-8 | `tests/evaluation/test_retrieval_eval.py` | szivárgó lekérdezés kizárása | mock |
| AC-9 | `tests/evaluation/test_retrieval_real.py` | 10 lekérdezés a valódi indexen | valódi fájl (`embed`) |

## Megjegyzések az implementálónak

- A halmazokat a `spikes/reranker/benchmarks/` (`q_occ_ad.json`, `q_skill_cv2.json`, `split.json`) és a
  `spikes/embedding-retrieval/benchmarks/` (`q_occ.json`, `q_skill_alt.json`, `q_skill_cv.json`) fájljaiból
  kell kimásolni; a termék **nem importál** a `spikes/` alól, a másolat az `eval/retrieval/` alatt él.
- Kiindulás (másolni): `spikes/reranker/retrieval.py` (`Fusion`, `fused`, `topk`) és a `spikes/reranker/README.md`
  1. fejezete (a módszer és a hit@k számítás).
- Pontosítás: DESIGN 15.2 azt írja, az R1 alapvonal „referenciagép, Docker nélkül”, magyar alternatív címkék nélküli
  indexen; a termék indexe tartalmazza ezeket, ezért az összehasonlítás nem azonos feltételű. A jelentés kiírja.
- A gazdagépről futtatva a Qdrant a `compose.dev.yaml`-lal érhető el (T-28 AC-15).
- Ez a kártya LLM-et nem használ: gyors, a valódi futás nem terheli a modellt.

## Pontosítás indítás előtt (STATUS Q143)

- A `split.json` szabálya: „Fit on dev only; report on heldout. Never the F4 eval set.” A félretett fél tehát a
  visszakeresési jelentés készlete; a „F4 eval set” a 16 kérdés és CV-i, ezekbe továbbra sem kerülhet benchmark-szöveg
  (a `test_leakage.py` ezt őrzi, és a másolatok nem kerülnek az `eval_texts` forrásai közé).
- Az AC-1 hash-feltétele: a `split.json` a **teljes forrásfájl** SHA-256-ját rögzíti, ezért a félretett felet
  tartalmazó másolat hash-e nem egyezhet vele. Helyette: a másolat fejléce rögzíti a forrás útvonalát és a
  `split.json` szerinti `source_sha256`-ot, a `split` mezője `heldout`; a teszt (ha a `spikes/` megvan) ellenőrzi,
  hogy a forrásfájl hash-e a `split.json`-belivel egyezik, és hogy a másolat tételei pontosan a félretett azonosítók,
  tartalmukban változatlanul. A másolat nem viszi tovább a `never_in_f4_eval` jelzőt (ez a fejlesztési forrásfájlé).
- A poe `eval-retrieval` sor a `pyproject.toml`-ban közvetlenül az `eval = …` sor után, a `CLAUDE.md` sora közvetlenül
  az `eval` sor után áll (STATUS Q139: a párhuzamos 17. csomag máshova ír).

## Napló

- (üres)
