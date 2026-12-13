# T-11 – Beágyazó (e5-small ONNX) és a modellfájl letöltése, ellenőrzése

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-01 |
| Állapot | new |
| Ág | `feat/cs-04-kereso` |
| Design-hivatkozás | `docs/DESIGN.md` § 6.3, 10.2 (7. lépés), 12.1, 12.3, 13 (beágyazó modellfájl); ADR-008; STATUS Q26, Q40, Q47 |

## Cél

A termék beágyaz szöveget az `intfloat/multilingual-e5-small` fp32 ONNX-modellel (torch nélkül), a
modellfájlt rögzített revízióról tölti le SHA-256-ellenőrzéssel, és modell nélküli tesztekhez van egy
determinisztikus hamis beágyazója.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/retrieval/embedder.py`, `model_files.py`
- `pyproject.toml`, `uv.lock` (`ml` csoport: `onnxruntime==1.32.0`, `tokenizers==0.23.3`)
- `tests/retrieval/test_embedder_logic.py`, `tests/retrieval/test_hash_embedder.py`,
  `tests/retrieval/test_model_files.py`, `tests/retrieval/test_embedder_real.py` (`embed` jelölő)

Nem része a kártyának:

- Qdrant és az index (T-12, T-13). Qint8 (STATUS Q40: kikapcsolva).

## Elfogadási kritériumok

- **AC-1:** `Embedder` protokoll: `model_id`, `revision`, `precision`, `dim` (384),
  `embed_queries(texts) -> ndarray`, `embed_passages(texts, batch_size=32) -> ndarray`.
- **AC-2:** `OnnxE5Embedder`: a lekérdezés `query: `, a dokumentum `passage: ` előtagot kap (a T-10
  `dense_text` már tartalmazza a `passage: ` előtagot, ezért az `embed_passages` nem tesz hozzá másodikat);
  csonkolás 512 tokennél; átlagolt (mean) pooling a figyelem-maszkkal; L2-normalizált kimenet.
- **AC-3:** A szálak száma paraméter: ingestkor 8, lekérdezéskor 4 (STATUS Q26). `embed_passages` a
  szövegeket hossz szerint rendezve, 32-es kötegekben dolgozza fel, és az eredmény az eredeti sorrendben jön.
- **AC-4:** `ModelSpec`: repó `intfloat/multilingual-e5-small`, revízió
  `614241f622f53c4eeff9890bdc4f31cfecc418b3`; `onnx/model.onnx` (470 268 510 bájt, SHA-256
  `ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665`) és `onnx/tokenizer.json`
  (SHA-256 `0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39`).
  `ensure_model_files(data_dir, client)` a `data/models/…` alá tölti le, a SHA-256-ot ellenőrzi, és már
  meglévő, jó fájlt nem tölt le újra.
- **AC-5 (negatív):** Hash-eltérés vagy hiányzó fájl `ModelFileError`, amely megnevezi a fájlt és a két
  hash-t; hibás fájl nem marad a végleges helyén (DESIGN 13: az `ingest` hibával áll le, az API `/ready`
  hamis).
- **AC-6:** `verify_model_files(data_dir)` gyors ellenőrzés (az API induláskor hívja, T-22).
- **AC-7 (negatív):** `EMBEDDER_PRECISION` más, mint `fp32`: a `Settings` már elutasítja (T-01); az
  `OnnxE5Embedder` maga is `ValueError`-t dob nem `fp32` pontosságra (nincs csendes visszaállás).
- **AC-8:** `HashEmbedder(dim=384)`: determinisztikus, L2-normalizált; szózsák-jellegű, ezért két, közös
  szavakat tartalmazó szöveg koszinusza nagyobb, mint két idegené; ugyanaz a szöveg ugyanazt a vektort adja.
  `query:`/`passage:` előtagot az interfész kezeli (a hamis beágyazó is).
- **AC-9 (valódi modell fájl, kézi):** Az `OnnxE5Embedder` valódi fájllal: 384 dimenziós, normált vektor;
  „szakács” lekérdezés koszinusza a „szakács” foglalkozás-dokumentumhoz nagyobb, mint egy idegen
  dokumentumhoz. Kézi parancs: `uv run poe test-manual` (`embed` jelölő; előfeltétel: a modellfájlok
  a `data/models` alatt).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/retrieval/test_hash_embedder.py` | protokoll-mezők | mock |
| AC-2 | `tests/retrieval/test_embedder_logic.py` | hamis ONNX-session: az előtag, a pooling, a normálás | mock |
| AC-3 | `tests/retrieval/test_embedder_logic.py` | rendezés és visszarendezés; szálszám átadása | mock |
| AC-4 | `tests/retrieval/test_model_files.py` | `MockTransport`: letöltés, hash, kihagyás | mock |
| AC-5 | `tests/retrieval/test_model_files.py` | rossz hash; hiányzó fájl; nincs fél fájl | mock |
| AC-6 | `tests/retrieval/test_model_files.py` | gyors ellenőrzés | mock |
| AC-7 | `tests/retrieval/test_embedder_logic.py` | `qint8` | mock |
| AC-8 | `tests/retrieval/test_hash_embedder.py` | determinizmus; hasonlóság; norma | mock |
| AC-9 | `tests/retrieval/test_embedder_real.py` | valódi modell | valódi fájl (`embed`) |

## Megjegyzések az implementálónak

- Kiindulás (másolni): `spikes/embedding-retrieval/embed.py::Encoder` (tokenizálás, kötegelés, pooling),
  `spikes/embedding-retrieval/download_models.py` és `common.py::ModelSpec` (URL-ek, hash-ek).
- A letöltési URL a Hugging Face `resolve/<revízió>/onnx/...` alakja; a spike scriptje ezt használta.
- A modellfájl 470 MB: soha nem kerül a képbe vagy a repóba (`data/models/` git-ignorált; STATUS Q47).
- A `tokenizers` truncation-t és paddingot a modell beállításai szerint kell megadni; a pontos hívást
  a telepített `tokenizers` 0.23.3-on ellenőrizd.

- A beillesztett szövegben lehetnek szétbontott (NFD) ékezetek és lágy elválasztójelek (a T-10 tokenizálója ezen bukott
  el). Ugyanannak a szövegnek NFC és NFD alakban ugyanazt a vektort kell adnia.

## Napló

- (üres)
