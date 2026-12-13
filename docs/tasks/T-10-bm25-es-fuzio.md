# T-10 – Dokumentumszövegek, BM25-indexek és súlyozott RRF-fúzió

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-02 |
| Állapot | new |
| Ág | `feat/t-10-bm25-es-fuzio` |
| Design-hivatkozás | `docs/DESIGN.md` § 6.1 (`hybrid_retrieve`, állandók), 6.3, 10.2 (6. lépés); ADR-004 |

## Cél

A lexikai keresés kész: két BM25-index (magyar és angol szótövezéssel), a dokumentumszövegek a DESIGN 6.3
szerint, és a fajtánként súlyozott RRF-fúzió, a mért állandókkal.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/retrieval/documents.py`, `bm25.py`, `fusion.py`
- `pyproject.toml`, `uv.lock` (`ml` csoport: `bm25s==0.3.17`, `numpy`; a `PyStemmer` a T-06 óta fő függőség)
- `tests/retrieval/test_documents.py`, `tests/retrieval/test_bm25.py`, `tests/retrieval/test_fusion.py`,
  `tests/fixtures/golden_documents.json`

Nem része a kártyának:

- Beágyazás, Qdrant, a három lista összefogása (T-11, T-12).

## Elfogadási kritériumok

- **AC-1:** `dense_text(record)` a DESIGN 6.3 sűrű dokumentumát adja: `passage: ` + magyar elsődleges
  címke; magyar alternatív címkék; magyar leírás, majd angol elsődleges címke; angol alternatív címkék
  (`; `-vel fűzve). Kimenete bájtra egyezik a `spikes/embedding-retrieval/common.py::dense_text`
  (`labels_desc`, `prod`) kimenetével a fixture rekordokra (aranyfájl).
- **AC-2:** `bm25_hu_text(record)` a magyar címkék és a magyar leírás; `bm25_en_text(record)` az angol
  elsődleges és alternatív címkék. A készség típusa és a kapcsolatok nem szöveg (6.3).
- **AC-3:** `Bm25Index.build(records, lang)` és `.save(path)` / `.load(path)`: a betöltött index ugyanazt az
  eredményt adja. A magyar index Snowball `hungarian`, az angol `english` szótövezést használ; a tokenizálás
  kisbetűs, `\w{2,}`.
- **AC-4:** A magyar szótövezés hat: egy ragos lekérdezés („szakácsok”) megtalálja az alapalakos címkét
  („szakács”); az angol index az angol címkéken keres, és egy magyar lekérdezésre nem ad hasznos találatot.
- **AC-5:** `search(query, k, within=None) -> list[(uri, score)]`; `within` (URI-halmaz) esetén csak
  azon belül keres, és a halmazon kívüli URI sosem jön vissza (`filter_uris`).
- **AC-6:** `weighted_rrf(lists, weights, k, depth=100)`: `score(d) = Σ_j w_j / (k + rank_j(d))`, rang
  1-től, a három lista top-100-án. Azonos pontszámnál az URI szerinti sorrend dönt (determinisztikus).
  A találat megőrzi a három lista rangját (`None`, ha az adott listában nincs).
- **AC-7:** A fajtánkénti súlyok és `k` a `Settings.rag`-ból jönnek: foglalkozás 0,1 / 0,1 / 1, készség
  0,5 / 0,5 / 1, `k=20`. Egy kézzel számolt példa (két lista, három dokumentum) pontosan egyezik.
- **AC-8 (negatív):** Üres lekérdezés vagy üres index nem dob hibát, üres listát ad; ismeretlen
  nyelv/fajta `ValueError`.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/retrieval/test_documents.py` | aranyfájl a fixture 5 foglalkozására és 4 készségére | mock |
| AC-2 | `tests/retrieval/test_documents.py` | mezők; a készségtípus nincs a szövegben | mock |
| AC-3 | `tests/retrieval/test_bm25.py` | mentés-betöltés; tokenizálás | mock |
| AC-4 | `tests/retrieval/test_bm25.py` | ragozott lekérdezés; magyar lekérdezés az angol indexen | mock |
| AC-5 | `tests/retrieval/test_bm25.py` | `within`; kívüli URI soha | mock |
| AC-6 | `tests/retrieval/test_fusion.py` | kézi számítás; döntetlen; rangok | mock |
| AC-7 | `tests/retrieval/test_fusion.py` | a konfigurációs értékek; példa | mock |
| AC-8 | `tests/retrieval/test_bm25.py`, `tests/retrieval/test_fusion.py` | üres bemenetek; ismeretlen fajta | mock |

Fixture: T-02 mini-katalógus; `golden_documents.json` — a spike függvényének egyszeri futtatásával
előállított elvárt szövegek (a teszt nem importál a `spikes/` alól).

## Megjegyzések az implementálónak

- Kiindulás (másolni): `spikes/embedding-retrieval/common.py` (`dense_text`, `bm25_fields`, `Tokenizer`,
  `rrf`) és `spikes/reranker/retrieval.py` (`Bm25`, `Fusion`, `fused`, `topk`).
- A `bm25s` szűrési támogatását (`within`) a telepített verzióban ellenőrizd; ha nincs, számolj teljes
  pontszámot és szűrd utólag (kicsi korpusz, 16 978 dokumentum).
- A BM25 két index egyszerre legfeljebb 1,4 s alatt épül (E1); nincs időzítési teszt.
- Az állandókat nem illesztjük újra az F4 kérdésein (STATUS Q25).

## Napló

- (üres)
