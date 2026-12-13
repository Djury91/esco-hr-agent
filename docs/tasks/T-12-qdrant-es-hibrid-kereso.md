# T-12 – Qdrant-tár és a hibrid kereső

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-04, T-10, T-11 |
| Állapot | new |
| Ág | `feat/cs-04-kereso` |
| Design-hivatkozás | `docs/DESIGN.md` § 6.1 (`hybrid_retrieve`), 6.3 (Qdrant-pont), 10.2 (7. lépés), 13; ADR-004, ADR-006; STATUS Q37, Q39, Q41 |

## Cél

A `Retriever` valódi megvalósítása: két BM25-lista és egy pontos koszinuszos sűrű lista a Qdrantból,
fajtánként súlyozott RRF-fel, minden találathoz sűrű koszinusszal. A tesztek a Qdrant helyi (memóriabeli)
módját használják, konténer nélkül.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/retrieval/vector_store.py`, `hybrid.py`
- `pyproject.toml`, `uv.lock` (`ml` csoport: `qdrant-client==1.20.1`)
- `tests/retrieval/test_vector_store.py`, `tests/retrieval/test_hybrid.py`, `tests/rag/test_search_hybrid.py`

Nem része a kártyának:

- Az index építése a snapshotból (T-13). A Qdrant nélküli korlátozott mód (T-35): itt a Qdrant hiánya
  `ToolUnavailable`.

## Elfogadási kritériumok

- **AC-1:** `collection_name(release, model_id, revision, precision, doc_config)` a
  `esco_v1_2_1__e5small-614241f6-fp32-labels_desc` alakot adja (kiadás `v1.2.1` → `v1_2_1`, revízió első
  8 karaktere). Más modell, revízió, pontosság vagy dokumentum-konfiguráció más nevet ad (STATUS Q41).
- **AC-2:** A pont azonosítója `uuid5(NAMESPACE_URL, uri)`, a vektor 384 dimenziós, koszinusz-távolságú;
  a payload: `uri`, `kind`, `preferred_label`, `lang`, `isco_code` (foglalkozásnál), `skill_type`,
  `release`, `content_hash`.
- **AC-3:** `upsert_if_changed(points)`: csak a megváltozott `content_hash`-ű pontokat írja; egy
  változatlan második futás 0 írást jelent; a visszaadott összegzés megadja a beírt, kihagyott darabszámot.
- **AC-4:** `search(vector, kind, filter_uris, limit)` **pontos** keresés (`exact=True`), `kind` szerint
  szűrve; `filter_uris` esetén csak azon belül. A kimenet `(uri, koszinusz)`, csökkenő sorrendben.
- **AC-5:** `HybridRetriever.retrieve(variants, kind, filter_uris, limit)`: BM25-hu és sűrű a
  `variants.hu`-t, a BM25-en az `variants.en`-t kapja; mindhárom top-100; a fúzió a T-10 súlyozott RRF-je.
  A `filter_uris` mindhárom listára vonatkozik.
- **AC-6:** Minden visszaadott találathoz tartozik sűrű koszinusz. Ha a találat nincs a sűrű top-100-ban,
  a koszinuszt a tárolt vektorából számolja a kód (STATUS Q39). A tesztben kis listamélységgel
  kikényszerítve is helyes (a kézzel számolt értékkel egyezik).
- **AC-7:** A visszaadott találatok száma legfeljebb `limit` (a RAG 5-öt kér; a DESIGN nem rögzíti a
  `candidates` hosszát).
- **AC-8 (negatív):** Ha a gyűjtemény hiányzik (nincs index), `ToolUnavailable` jön, nem üres találat. A
  Qdrant **futás közbeni** kiesésének kezelése (BM25-es folytatás, `degraded`) a T-35 dolga (csak ha marad idő); ebben a
  kártyában a kapcsolati hiba is `ToolUnavailable`, amelyet a T-35 módosít. A kereső minden más saját hibája (beágyazó,
  index-fájl) is `ToolUnavailable`: más kivétel válasz nélkül szakítaná meg a futást.
- **AC-9:** Az `HybridRetriever` kielégíti a T-04 `Retriever` protokollt (csak katalógusbeli, a kért fajtájú és a szűrőn
  belüli URI-t ad, különben a T-04 AC-18 hibára fut): a T-04 RAG-algráf vele,
  `FakeRetriever` nélkül, a mini-katalóguson hibátlanul lefut (egy pontos és egy `ambiguous` eset).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/retrieval/test_vector_store.py` | névminta; négy változó külön-külön | mock |
| AC-2 | `tests/retrieval/test_vector_store.py` | pont-azonosító; payload mezők | mock (Qdrant helyi mód) |
| AC-3 | `tests/retrieval/test_vector_store.py` | első és második upsert; egy módosított rekord | mock |
| AC-4 | `tests/retrieval/test_vector_store.py` | fajta-szűrés; `filter_uris`; sorrend | mock |
| AC-5 | `tests/retrieval/test_hybrid.py` | a három lista bemenete (spy); szűrt keresés | mock |
| AC-6 | `tests/retrieval/test_hybrid.py` | koszinusz a tárolt vektorból | mock |
| AC-7 | `tests/retrieval/test_hybrid.py` | `limit` | mock |
| AC-8 | `tests/retrieval/test_hybrid.py` | hiányzó gyűjtemény; kapcsolati hiba | mock |
| AC-9 | `tests/rag/test_search_hybrid.py` | RAG-algráf valódi kereső-kötegen | mock |

Fixture: T-02 mini-katalógus, `HashEmbedder` (T-11), `QdrantClient(":memory:")`.

## Megjegyzések az implementálónak

- A pontos keresés indoka (STATUS Q37): a küszöböket pontos koszinuszon illesztettük, a HNSW
  visszahívását nem mértük.
- A Qdrant-kliens szűrő- és `exact` API-ját a telepített `qdrant-client` forrásából ellenőrizd.
- Kiindulás: `spikes/reranker/retrieval.py` (`fused`, `load_dense_matrix`) és
  `spikes/reverse-matching/m1_common.py::SkillSearch` (a szűrt keresés).
- A valódi indexminőséget ez a kártya nem méri (hamis beágyazó); az F4 visszakeresési értékelése
  (T-42) és a kézi `embed` próba méri.

- A T-10-ből: fajtánként és nyelvenként külön `Bm25Index` (négy fájl), `Bm25Index.load(path, lang)`; az `IndexFileError`
  itt `ToolUnavailable` lesz. Az `index.uris` egyezzen a katalógus adott fajtájú URI-jaival, különben szintén
  `ToolUnavailable`. A `fuse(...)` a három URI-listát várja, a `FusedHit.ranks` sorrendje BM25-hu, BM25-en, sűrű.
- A T-11-ből: üres vagy csak szóközös lekérdezéssel ne hívd az `embed_queries`-t (egységvektort ad, de értelme nincs).
  A gyűjtemény neve az `embedder.model_id`, `revision`, `precision` mezőkből készül.

## Napló

- (üres)
