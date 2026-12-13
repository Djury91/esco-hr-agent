# T-12 – Qdrant-tár és a hibrid kereső

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-04, T-10, T-11 |
| Állapot | done |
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
- `tests/retrieval/test_vector_store.py`, `tests/retrieval/test_hybrid.py`, `tests/rag/test_search_hybrid.py`,
  `tests/retrieval/test_vector_store_server.py` (`docker` jelölő)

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

- 2026-12-13 – implementer (solo): tesztek előbb (103 új teszt: `test_vector_store.py` 52, `test_hybrid.py` 44, `test_search_hybrid.py` 7; mind Qdrant helyi módban, `HashEmbedder`-rel), majd kód. `qdrant-client==1.20.1` az `ml` csoportban (a zárfájlban csak hozzáadás: `grpcio`, `h2`, `hpack`, `hyperframe`, `portalocker`). A `pyproject.toml`-ban két `filterwarnings` sor: a helyi kliens egyszer figyelmeztet, hogy a payload-indexet és az `exact` jelzőt figyelmen kívül hagyja (a kód mindkettőt a valódi szervernek kéri). `poe check`: 1679 átment, 17 kihagyva.
  - **Felület a T-13-nak (`vector_store.py`):** `collection_name(...)` és `embedder_collection_name(release, embedder)`; `point_id(uri)`; `content_hash(record)` és `point_from_record(record, vektor, release)` (a hash a sűrű szöveget és a metaadatokat fedi, a modellt és a kiadást a gyűjteménynév); `VectorStore(client, név)`: `ensure_collection()` (létrehoz, vagy a meglévőt ellenőrzi, soha nem töröl), `check_config()`, `upsert_if_changed(pontok, batch_size)` (az egészet előre ellenőrzi, kötegenként hasonlít és ír, `UpsertSummary(written, skipped)`), `stored_hashes()` (a beágyazás kihagyásához), `compare({uri: hash})` → `CollectionReport(missing, changed, stale)` és `is_complete` (ebből tudja a T-13, hogy a kész gyűjtemény egyezik-e a rekordokkal), `delete_stale(megtartott_urik)`. A `hybrid.py`-ban: `HybridRetriever(store=, embedder=, lexical=, catalogue_uris=, rag=)`, `LexicalIndexes(hu, en)`, `load_lexical_indexes(hu_path, en_path)` (`IndexFileError` → `ToolUnavailable`), `unavailable_reason(kind)`.
  - **Esetek, amelyeket külön tesztelek:** (1) *Elavult pont* (a rekord kikerült a snapshotból): a kereső a katalógusban nem szereplő URI-t eldobja a sűrű listából (a hely nem kerül a fúzióba), a `compare` `stale`-ként jelzi, a `delete_stale` törli; a `payload` nélküli pont is elavult (azonosító szerint törlődik). (2) *Más vektorméret vagy távolság:* a `search` és a `vectors` az első használatkor ellenőrzi a gyűjteményt (`CollectionMismatch`), a `Dot` távolságú gyűjteményre egyetlen keresés sem megy ki (különben nem koszinuszt kapnánk, és semmi nem venné észre); a sikertelen ellenőrzés nem gyorsítótárazódik. Nevesített vektorok is eltérésnek számítanak. (3) *Részben töltött gyűjtemény:* az `upsert_if_changed` kötegenként ír, a megszakadt futást a következő kiegészíti (`compare.missing` mutatja); a keresésnél a BM25-ből jövő találat, amelynek nincs pontja, `ToolUnavailable` („a gyűjtemény hiányos”), nem hiányzó koszinusz. (4) *Üres vagy üres szóközös változat:* a `hu` üres/szóköz → nincs találat és semmit nem hív (se beágyazó, se index, se Qdrant); az `en` üres → a BM25-en lista üres, a másik kettő fut. (5) *Üres `filter_uris`:* nincs jelölt, a Qdrantot sem kérdezi; a `None` nem azonos vele; a fajtán kívüli URI-kat a szűrő eldobja, így egy csak más fajtájú szűrő is üres. (6) *Holtverseny:* a sűrű lista 6 tizedesre egyező koszinuszait URI szerint rendezi (a helyi kliensben két azonos vektor koszinusza 1e-10-zel eltért: a skalárszorzat kerekítési zaja), a BM25 és a fúzió URI szerint dönt (T-10); három azonos szövegű készségnél a sorrend három futáson át azonos. A `limit`-nél levágott lista szélén a holtversenyt a Qdrant dönti (nem ellenőrizhető). (7) *Több szál:* a kereső nem változtatja az állapotát `__init__` után, a blokkoló rész (beágyazás, BM25, Qdrant) `asyncio.to_thread`-ben fut; 40 egyidejű keresés ugyanazt adja, mint egymás után, és több munkaszálon futott; egy 0,3 s-os beágyazás közben az eseményhurok tovább ketyeg.
  - **Koszinusz (Q39):** a sűrű listában lévő találat a Qdrant pontszámát kapja; a többi a tárolt (normalizált) vektorból, kettős pontossággal, mindkét vektor normájával osztva (`cosine`). Ez a tárolt vektor valódi koszinusza, nem becslés. Teszt: `list_depth=1` kényszerítéssel a kézzel (a teszt saját numpy-kódjával) számolt értékkel egyezik 1e-6-on belül, és ugyanaz a találat mélységtől függetlenül ugyanazt a koszinuszt kapja.
  - **Ami csak a helyi módban volt ellenőrizhető (nem valódi szerveren):** (a) az `exact=True` jelzőt a helyi kliens figyelmen kívül hagyja (mindig nyers erő); teszt csak azt látja, hogy a kód átadja (rögzítő kliens). (b) A payload-index (`kind`, kulcsszó) létrehozása a helyi módban hatástalan; szerveren a szűrés gyorsítására van, hatását nem mértem. (c) A szűrés az azonosítókra (`HasIdCondition`) épül, nem a `uri` payloadra: indexet nem igényel, 13 939 URI-val a helyi módban hibátlan; a szerver kérésméret-korlátját, a hálózati időt és a szűrt pontos keresés idejét nem mértem. (d) A hibatípusok szerveren mások (`UnexpectedResponse`, `ResponseHandlingException`); a kereső minden kivételt `ToolUnavailable`-lé alakít, a tesztben egy `ResponseHandlingException`-t dobó kliens szerepel. (e) A helyi kliens párhuzamos olvasása; a szerver kliense szálbiztos. (f) A `PyStemmer` példány szálbiztonságát nem a forrásból, hanem a 40 párhuzamos kereséssel ellenőriztem.
  - **Eltérések:** (1) A katalógusnak nincs fajtánkénti URI-listája (`catalogue.py` nem része a kártyának), ezért a `HybridRetriever` a `catalogue_uris` paramétert kéri, és az index-eltérést a keresésnél (fajtánként) jelzi `ToolUnavailable("index", …)`-ként, nem a konstruktorban. (2) A `HybridRetriever` konstruktora csak kulcsszavas. (3) Üres `hu` változatnál üres kimenet jön (a kártya ezt nem rögzíti). (4) A `kind` payload-index létrehozása a kártyában nem szerepel.
  - **Leggyengébb pont:** a valódi szerveren mért viselkedés (szűrt pontos keresés 13 939 azonosítóval, a payload-index hatása, a hibatípusok) hiányzik; a következő `docker`-jelölésű kézi próba (vagy a T-13/T-42) pótolja.
- 2026-12-13, vezénylő: átnézés és próba **valódi Qdrant v1.20.3** kiszolgálón, konténerben (i7-1165G7, Windows 11; a teljes katalógus mérete, 16 978 pont, véletlen vektorokkal):
  - feltöltés 6,2 s, változatlan második futás 1,1 s (0 írás), `compare` 0,5 s; a keresés pontos, szűrővel is; a tárolt vektor a megadott;
  - egy keresés mediánja 18 ms szűrő nélkül, 114 ms a legnagyobb, 13 939 elemű szűrővel, 6 ms 50 elemű szűrővel; a szűrést tehát nem kell a kódba áthozni;
  - leállított kiszolgálónál `ToolUnavailable` jön.
  - **Javítva:** a szótövező (PyStemmer) példányát a csomag leírása szerint egyszerre csak egy szál hívhatja, a kereső viszont több szálból hívta: zár került a `Tokenizer`-be, teszttel. A `localhost` cím Windowson kérésenként 2 070 ms-ot adott a 3 ms-hoz (IPv6-próba, és a kliens helyi címnél nem tartja nyitva a kapcsolatot): az alapcímek `127.0.0.1`-re álltak. Egy megszakadt létrehozás után a `kind` payload-index is pótlódik.
  - A kiszolgálós ellenőrzés tesztként megmaradt: `tests/retrieval/test_vector_store_server.py` (`docker` jelölő, 5 teszt).
- 2026-12-13, code-reviewer (a teljes csomag, „összevonható javítások után”; 28 beépített hibából 23-at elkaptak a tesztek) és vezénylő: egy hiányzó Qdrant-pontot a kereső csak akkor vett észre, ha egy BM25-találatnak kellett; különben csendben egy jelölttel kevesebbel válaszolt. **Javítva:** fajtánként az első keresés minden pontot ellenőriz (`check_points`, kb. 0,4 s), és minden keresés ellenőrzi a sűrű lista hosszát. Új teszt a döntetlen hat tizedesére is.
