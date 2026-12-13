# T-13 – Betöltő pipeline (`poe ingest`): katalógus, indexek, jelentés

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-09, T-10, T-11, T-12 |
| Állapot | new |
| Ág | `feat/cs-04-kereso` |
| Design-hivatkozás | `docs/DESIGN.md` § 10.2 (5.–8. lépés), 12.1 (`ingest`), 13; ADR-003, ADR-008; STATUS Q26, Q47 |

## Cél

Egy parancs (`uv run poe ingest`) a repóban lévő snapshotból felépíti a katalógust, a BM25-indexeket és
a Qdrant-gyűjteményt, szakaszonként idempotensen, és jelentést ír. Hiba esetén nem nulla kilépési
kóddal áll le.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/ingest/pipeline.py`, `report.py`, `ingest/cli.py` (az `all`, `catalogue`,
  `lexical`, `dense` alparancsok)
- `CLAUDE.md` („Commands” tábla: az `ingest` leírása)
- `tests/ingest/test_pipeline.py`, `tests/ingest/test_pipeline_real.py` (`embed` jelölő)

Nem része a kártyának:

- A letöltés (T-08) és a snapshot-építés (T-09): a pipeline alapból a snapshotból indul. A
  gyorsítótár-melegítés (T-37).

## Elfogadási kritériumok

- **AC-1:** A szakaszok sorrendje: snapshot-ellenőrzés → katalógus (`data/index/catalogue.sqlite`) →
  lexikai index (négy BM25-fájl: fajta × nyelv) → sűrű index (beágyazás, Qdrant-gyűjtemény) → jelentés. Az alapértelmezett
  forrás a repóbeli snapshot (`SnapshotSource`).
- **AC-2:** Minden szakasz idempotens: a kimenetét a verzió és a tartalom-hash azonosítja
  (`data/index/manifest.json`). Változatlan bemenetnél a második futás minden szakaszt kihagy
  (a jelentés ezt kiírja); egy megváltozott rekordnál csak a sűrű index érintett rekordja íródik újra.
- **AC-3:** A sűrű szakasz 8 szálon fut (a beágyazó `threads=8`), 32-es, hossz szerint rendezett
  kötegekben, és a gyűjtemény neve a T-12 szabálya szerinti.
- **AC-4 (negatív):** A sűrű szakasz előtt a modellfájl SHA-256-ját ellenőrzi; hiányzó vagy eltérő
  fájlnál `ModelFileError` és nem nulla kilépési kód, a hibaüzenet megnevezi a fájlt (DESIGN 13).
- **AC-5 (negatív):** A snapshot hash-ének eltérése, vagy a T-09 `verify` hibája leállítja a futást, és
  nem épül részleges index. A `verify` a `SnapshotSource` rekordjain is lefut (a forrás csak a hash-t és a darabszámot
  nézi), és a snapshot kiadása egyezik a beállítottal.
- **AC-6:** Egy megszakadt futás folytatható: a már kész szakasz kimenete megmarad, a megszakított
  szakasz teljesen újraindul (nincs fél index, mert az épülő fájl ideiglenes néven készül).
- **AC-7:** A jelentés (`data/index/manifest.json` és konzol): darabszámok, szakaszonkénti idők, a
  gyűjtemény neve, a beágyazó azonosítója (modell, revízió, pontosság) és a kiadás.
- **AC-8:** `--stage` kapcsolóval egy szakasz külön futtatható; ismeretlen szakasznév hiba.
- **AC-9 (kézi, valódi modell):** A teljes build a repóbeli snapshotból és a valódi modellfájlból, a
  referenciagépen és valódi Qdranttal, 15 percen belül lefut (E1 becslés: 8,1 perc 8 szálon; a termék a
  konténerben a `calibrate`-tel újramér). Kézi parancs: `uv run poe ingest` az `embed` jelölésű
  `uv run poe test-manual`-lal együtt; az idő a `docs/measurements/ingest.md`-be kerül.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/ingest/test_pipeline.py` | mini-snapshot, `HashEmbedder`, memóriabeli Qdrant: minden kimenet létrejön | mock |
| AC-2 | `tests/ingest/test_pipeline.py` | második futás kihagy; egy módosított rekord | mock |
| AC-3 | `tests/ingest/test_pipeline.py` | a beágyazó spy a szálszámra és a kötegméretre | mock |
| AC-4 | `tests/ingest/test_pipeline.py` | hiányzó/hibás modellfájl: kilépési kód, üzenet | mock |
| AC-5 | `tests/ingest/test_pipeline.py` | módosított snapshot; sérült kapcsolat | mock |
| AC-6 | `tests/ingest/test_pipeline.py` | a sűrű szakasz megszakítva, majd újrafutás | mock |
| AC-7 | `tests/ingest/test_pipeline.py` | a manifest mezői | mock |
| AC-8 | `tests/ingest/test_pipeline.py` | `--stage lexical`; ismeretlen név | mock |
| AC-9 | `tests/ingest/test_pipeline_real.py` | teljes build | valódi fájl (`embed`) |

## Megjegyzések az implementálónak

- A kézi futáshoz (AC-9) kell egy Qdrant, a compose-fájl csak a T-28-ban készül el. Addig:
  `docker run --rm -p 127.0.0.1:6333:6333 -v qdrant-data:/qdrant/storage qdrant/qdrant:v1.20.3`.
- A `Source` protokoll és a `SnapshotSource` a T-09-ből van. A Qdrant elérése: `QDRANT_URL` beállítás
  (compose-ban `http://qdrant:6333`), tesztben helyi mód.
- Az `ingest` konténer CPU-korlát nélkül fut (DESIGN 12.1). A csúcsmemória kb. 1,7 GB (E1); ez nem teszt.
- A `docs/measurements/ingest.md` a kézi futás eredménye (idő, csúcsmemória, hardverprofil); a kártya
  naplója hivatkozza.

- A T-10-ből: a `Bm25Index.save` fájlonként atomi; a négy fájl összetartozása, a manifest utolsóként írása és a
  félbemaradt `.<név>.*.tmp` fájlok törlése a pipeline dolga. Az `.npz` bájtjai nem reprodukálhatók (zip-időbélyeg),
  ezért az idempotencia a bemenet tartalom-hash-ére épül, nem az indexfájl hash-ére.
- A T-11-ből: `ensure_model_files(data_dir, client)` szinkron `httpx.Client`-et kér, saját időkorlátokkal (olvasás 60 s;
  a httpx alapértéke 5 s). Nincs benne újrapróbálás: a pipeline hívja újra, legfeljebb háromszor. Kemény leállítás után
  `.<fájlnév>.*.part` maradhat (akár 470 MB), ezt a pipeline törli. A sűrű szakasz előtt `verify_model_files`, utána
  `OnnxE5Embedder.from_files(..., threads=INGEST_THREADS)`.
- A T-12-ből: a sűrű szakasz lépései: `embedder_collection_name(release, embedder)` → `ensure_collection()` →
  `stored_hashes()` (a változatlan rekordot nem kell beágyazni) → `upsert_if_changed(points)` → `delete_stale(uris)` →
  `compare({uri: content_hash(record)})`, amelynek `is_complete` értéke igaz kell legyen. A törlés az írás **után** jön, így
  egy megszakadt futás nem hagy üres indexet. `CollectionMismatch`: hibaüzenet, a gyűjteményt az üzemeltető törli.
- A `HybridRetriever` és a T-22 a katalógus URI-jait fajtánként várja: ide kell egy `Catalogue.uris_of(kind)`
  (`src/esco_hr_agent/esco/catalogue.py` + teszt), ez ennek a kártyának a része.
- A Qdrant címe `127.0.0.1`, nem `localhost` (Windowson kérésenként 2 s különbség, lásd `config.py`).

## Napló

- (üres)
