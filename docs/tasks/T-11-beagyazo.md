# T-11 – Beágyazó (e5-small ONNX) és a modellfájl letöltése, ellenőrzése

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-01 |
| Állapot | done |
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

- 2026-12-13 – implementer (solo): tesztek előbb (75 modell nélküli teszt + 12 `embed` jelölésű a `tests/retrieval/` alatt), majd kód. `onnxruntime==1.32.0` és `tokenizers==0.23.3` az `ml` csoportban; a zárfájlban csak hozzáadás van (a `tokenizers` hozza a `huggingface-hub`, `hf-xet`, `click`, `fsspec`, `tqdm` csomagokat, az `onnxruntime` a `flatbuffers`, `protobuf` csomagot), egyetlen korábbi verzió sem változott. Mypy-felülbírálás az `onnxruntime`-ra (nincs típusinformáció). A valódi fájlok a meglévő `data/models/intfloat__multilingual-e5-small/614241f622f5/onnx/` alatt vannak; semmit nem írtam oda, a letöltő tesztjei ideiglenes mappát és `MockTransport`-ot használnak.
  - **Mérés (i7-1165G7, Windows 11, `onnxruntime` 1.32.0, 4 szál):** a teljes SHA-256 a két fájlra (487 MB) 0,33–0,36 s gyorsítótárból (3 futás), egyetlen hideg olvasásnál kb. 11 s (a lemez; a munkamenet betöltése ugyanezeket a bájtokat olvassa). Ezért a `verify_model_files` mindig a teljes hash-t számolja, méretellenőrzéssel együtt; „gyors” ellenőrzés külön nincs, mert nem fogna meg egy azonos méretű, megváltozott bájtot.
  - **Hűség a spikehoz:** a spike 450 lekérdezés-vektorához (`data/index/e1/e5-small-fp32/queries.npz`, 1-es köteg, 4 szál) képest a legnagyobb eltérés 0,0 (bitre azonos); 400 véletlen dokumentumra (négy rész a hossz szerint rendezett indexből, `bench-labels_desc`) szintén 0,0, egyenként és kötegelve is, 4 és 8 szálon is; a 450 lekérdezés legjobb találata a 400 dokumentum között mind azonos. A kötegbeli kitöltés (padding) hatása: egy rövid szöveg egyedül és egy 512 tokenes mellé kitöltve 0,0 eltérés (a figyelem-maszk a kitöltött helyeket kizárja, a pooling is maszkol). Az elfogadott tűrés a tesztekben 1e-5 abszolút: más CPU más kerekítést adhat, a küszöbök (0,835–0,856) ennél nagyságrendekkel durvábbak. A számított `tau_low` tehát nem mozdul.
  - **Szöveg-tisztítás:** a valódi tokenizálón az NFC és az NFD ugyanazt a token-sorozatot adja (a modell saját normalizálója NFKC-t végez), a lágy elválasztójel viszont külön tokenné válik és megváltoztatja a vektort; ezért a beágyazó a T-10 tokenizálójához hasonlóan NFC-re hoz és törli a lágy elválasztót (a katalógusban egyik sem fordul elő, a vektorok nem változtak). Üres és csak szóközös szöveg: véges, egységnyi hosszú vektor (csak az előtagot kódolja, értelme nincs: a keresés ne hívja üres lekérdezéssel). 512 tokennél hosszabb szöveg: az első 512 token számít (teszt: a farok hozzáadása nem változtat a vektoron). Üres lista: `(0, 384)` alakú mátrix.
  - **Letöltés:** a Hugging Face 302-vel a CDN-re irányít, a `httpx` alapból nem követi: kézzel követjük, legfeljebb 5 lépésben, csak `https` címre (a CDN-gazdagép nincs rögzítve, a végeredmény SHA-256-ja dönt). Megszakadt kapcsolat, időtúllépés, HTTP-hiba, `Content-Length` eltérés, a vártnál hosszabb törzs, kódolt (tömörített) válasz, tele lemez és nem írható mappa: mind `ModelFileError`, az ideiglenes fájl törlődik, a végleges hely változatlan marad (valódi tele lemezt nem próbáltam, az `fsync` hibáját szimuláltam). A kérés fejléce csak `User-Agent` és `Accept-Encoding: identity`; token, süti, gépnév nincs. Nincs újrapróbálás és folytatás: egy sikertelen futást újra kell indítani, a már jó fájlt kihagyja.
  - **Szálbiztonság:** egy példány megosztható több szál között (az `onnxruntime` dokumentációja szerint a `run` párhuzamosan hívható; a `tokenizers` csomag leírása szerint a párhuzamos kódolás olvasási zárat vesz; a példány `__init__` után nem változik). Hat szálból 24 lekérdezés ugyanazt adta, mint egyenként (valódi fájllal). Az `onnxruntime` dokumentációját nem a telepített csomagból olvastam. A hálózat: a betöltés csak helyi fájlokat nyit, csak a `CPUExecutionProvider` kérhető, a telemetria ki van kapcsolva (`disable_telemetry_events`); egy teszt a Python-szintű socket-kapcsolatot tiltja le, a natív kódot ez nem látja.
  - **Eltérések:** (1) `ensure_model_files(data_dir, client, spec=E5_SMALL_FP32)` szinkron `httpx.Client`-et kér (a betöltő szinkron), és a tesztekhez `spec` paramétere van. (2) `embed_passages` nem tesz második `passage: ` előtagot, ha a szöveg már azzal kezdődik (a `dense_text` ilyen), egyébként hozzáteszi; `embed_queries` mindig `query: ` előtagot tesz. (3) A `HashEmbedder` az előtagot nem kódolja (a `passage: ` kezdetet eldobja), így ugyanaz a szöveg lekérdezésként és dokumentumként ugyanazt a vektort adja; `model_id` `test/hash-embedder`, `precision` `none`. (4) A „gyors ellenőrzés” (AC-6) teljes hash (lásd fent). (5) A `from_files` nem hash-el (a hívó előbb hívja a `verify_model_files`-t, T-13, T-22).
  - **Leggyengébb pont:** a letöltésnek nincs folytatása és újrapróbálása: egy 470 MB-os letöltés megszakadása után az egész fájlt újra kell kezdeni, és a hideg 11 s-os hash az API első indulásánál késlelteti a `/ready`-t. Javítás: `Range`-es folytatás a `.part` fájlból (a hash az eddigi bájtokon újraszámolható), a T-13 hívja újra legfeljebb háromszor; az induláskor a hash háttérszálon fusson, amíg a `/ready` hamis (T-22).
- 2026-12-13, vezénylő: hibás átirányítási cím (`InvalidURL`) is `ModelFileError`, teszttel; a láthatatlan karakter a forráskódban `\u00ad` alakra cserélve. Az AC-6 „gyors” szava: teljes SHA-256, kb. 0,35 s gyorsítótárból.
- 2026-12-13, code-reviewer (a teljes csomag, „összevonható javítások után”; 28 beépített hibából 23-at elkaptak a tesztek) és vezénylő: nincs találat.
