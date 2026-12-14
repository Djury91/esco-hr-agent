# T-22 – API alap: alkalmazás-gyár, munkamenet- és CV-tár, `/health`, `/ready`

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-07, T-11, T-12, T-15, T-17 |
| Állapot | implemented |
| Ág | `feat/cs-08-modell-es-api` |
| Design-hivatkozás | `docs/DESIGN.md` § 4.4, 11.1, 12.1, 13 (indítási hibák), 14.1 (Adatáramlás, Megőrzés); ADR-011 |

## Cél

Egy FastAPI-alkalmazás indul a függőségekkel (katalógus, kereső, LLM, checkpointer), munkamenetet és
CV-t kezel (szöveges feltöltés), és csak akkor mond „kész”-t, ha minden előfeltétel teljesül.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/api/__init__.py`, `app.py`, `deps.py`, `schemas.py`, `sessions.py`, `cv_store.py`,
  `ready.py`, `errors.py`
- `pyproject.toml`, `uv.lock` (`api` csoport: `fastapi==0.167.*`, `uvicorn`, `langgraph-checkpoint-sqlite==3.2.0`,
  `aiosqlite`, `python-multipart`)
- `tests/api/test_app_startup.py`, `tests/api/test_sessions.py`, `tests/api/test_cv_upload.py`,
  `tests/api/test_ready.py`, `tests/api/test_errors.py`, `tests/api/conftest.py`

Nem része a kártyának:

- Az üzenet- és folytatási végpontok, SSE (T-23). Megerősítések és `/v1/esco` (T-24). PDF-feltöltés (T-34).
  Kimenő levelek `/v1/outbox` (T-33).

## Elfogadási kritériumok

- **AC-1:** `create_app(settings, deps_override=None)` a `FastAPI` objektumot adja; az indulási
  (`lifespan`) lépés felépíti: katalógus (T-02, csak olvasható), BM25-indexek, beágyazó, Qdrant-kliens,
  LLM-kliens (T-03/T-07), az aszinkron SQLite checkpointer (`app-state` alatt), a CV-tár, a kinyerési
  gyorsítótár (T-17).
- **AC-2:** `POST /v1/sessions` új munkamenetet ad `{"session_id": ...}`; a munkamenet tartalma: CV-k
  (feltöltési sorrend), `occupation_uri`, megerősítések, utolsó `CandidateAssessment` CV-nként,
  lejárat 24 óra. `DELETE /v1/sessions/{id}` töröl mindent: CV-ket, megerősítéseket, a munkamenet
  gyorsítótár-bejegyzéseit (T-17 `drop_session`) és a hozzá tartozó checkpointokat (`thread_id`-k szerint).
- **AC-3:** `POST /v1/sessions/{id}/cvs` szöveges CV-t fogad (`text/plain` vagy JSON `{"text": ...}`),
  és `{"cv_id", "alias", "pages": 1, "estimated_seconds"}` választ ad (`estimated_seconds` ≈ 120 CV-nként,
  a már gyorsítótárban lévőre 0). Legfeljebb 5 CV munkamenetenként.
- **AC-4 (negatív):** A 6. CV feltöltése 422 „legfeljebb 5 CV” üzenettel; üres vagy csak szóközből álló
  szöveg 422. A 6 000 karakternél hosszabb (maszkolás utáni) CV-t **nem** a feltöltés, hanem a
  `guard_input` utasítja el futáskor (T-15); a feltöltés ilyenkor elfogad. A nyers feltöltés méretkorlátját
  a DESIGN nem rögzíti; a keretrendszer alapkorlátja érvényes, és a teszt csak azt ellenőrzi, hogy
  a 6 000 karakternél hosszabb CV feltölthető. Az 1 MB-nál nagyobb kéréstörzs 413 (a keretrendszernek nincs saját korlátja), a nem UTF-8 szöveg 422.
- **AC-5:** A nyers CV és a nyers üzenet a tárban marad (munkamenethez kötve); az állapotba, a checkpointba és
  a naplóba nem kerül (a T-15 AC-10 teszt ezt az API-n át is bizonyítja). A tár `get_text(ref)` (T-06 `RawStore`
  protokoll) és `resolve_contact(cv_id)` (a küldéshez, T-31) metódusa a nyers adatot csak itt adja.
- **AC-6 (negatív):** Ismeretlen vagy lejárt `session_id` 404; más munkamenet `cv_id`-ja 404 (nem 403).
- **AC-7:** `GET /health` mindig `{"status": "ok"}`, ha a folyamat fut.
- **AC-8:** `GET /ready` 200, ha minden igaz: katalógus betöltve és a kiadás `v1.2.1`; a beágyazó
  modellfájl SHA-256-ja egyezik (T-11 `verify_model_files`); az index elérhető (a Qdrant-gyűjtemény létezik, és a
  katalógus minden fogalmának van pontja: `HybridRetriever.check_points` mindkét fajtára, így a félbemaradt betöltés is
  kiderül);
  az LLM elérhető és bemelegített, a digest egyezik (T-07). Egyébként 503 és a hiányzó feltétel
  megnevezve (`reasons: [...]`).
- **AC-9 (negatív):** Hiányzó vagy más kiadású katalógus → az API elindul, de `/ready` 503 a megnevezett
  okkal; az üzenetet futtató végpontok (T-23) 503-at adnak, ehhez itt egy közös függőség készül (DESIGN 13: „az API el sem indul” – az „el sem indul” itt a
  `/ready` hamis állapotát jelenti).
- **AC-10 (negatív):** Nem támogatott beállítás (`EMBEDDER_PRECISION=qint8`, `HW_PROFILE=high`) az **API
  indítási hibája** (a `create_app` `ConfigError`-t dob, a folyamat nem áll fel), és az üzenet megnevezi a
  beállítást.
- **AC-11:** A lejárt munkameneteket egy háttérfeladat törli (24 óra; a teszt órát injektál); a törlés
  ugyanúgy mindent töröl, mint a `DELETE`.
- **AC-12:** Mock módban (`LLM_BACKEND=mock`) a `/ready` az LLM-et készként jelzi, és a válasz tartalmazza a
  `mock: true` mezőt (a felület a „MOCK” jelzéshez használja; DESIGN 8); `normal` módban a mock indítása
  `ConfigError` (T-01). A `/ready` válasza mindig: `{"ready", "reasons", "mock", "features"}`; a `features` a `Deps.features` rendezett listája (a felület ebből tudja, mi érhető el, T-26).
- **AC-13:** `GET /v1/sessions/{id}` a munkamenet összegzését adja (CV-k aliasszal és hash-sel, választott
  foglalkozás) nyers CV-szöveg nélkül.
- **AC-14 (negatív, adatvédelem):** A `create_app` kikapcsolja a LangSmith-nyomkövetést (DESIGN 14.1).
  `LANGSMITH_TRACING=true` és `LANGCHAIN_TRACING_V2=true` mellett is hamis a
  `langsmith.utils.tracing_is_enabled()`, és egy gráffutás alatt nem indul hálózati hívás a LangSmith felé.
- **AC-15 (negatív):** A szerver indító belépési pontja `ConfigError` esetén egy érthető sort ír a hibakimenetre
  (nyomkövetési lista nélkül), és nem nulla kóddal lép ki.

- **AC-16 (negatív, adatvédelem):** A 422-es válasz és a napló nem tartalmazza a beküldött szöveget: a FastAPI alap hibakezelője az `input` mezőben visszaadná a nyers CV-t. A saját
  kezelő csak a mező útvonalát és a hiba fajtáját írja ki. Váratlan kivételnél 500 rögzített szöveggel, a naplóban csak a kivétel típusa. A szerver hozzáférési naplója ki van kapcsolva,
  mert a `session_id` az URL-ben áll, és aki ismeri, eléri a munkamenetet.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/api/test_app_startup.py` | `TestClient` mock háttérrel, memóriabeli Qdrant, mini-katalógus | mock |
| AC-2 | `tests/api/test_sessions.py` | létrehozás; törlés minden adatot töröl (CV, gyorsítótár, checkpoint) | mock |
| AC-3 | `tests/api/test_cv_upload.py` | szöveg és JSON; válasz mezői | mock |
| AC-4 | `tests/api/test_cv_upload.py` | 6. CV; üres; 6 001 karakter feltölthető | mock |
| AC-5 | `tests/api/test_cv_upload.py` | nyers adat sehol az állapotban/logban | mock |
| AC-6 | `tests/api/test_sessions.py` | ismeretlen; lejárt; idegen `cv_id` | mock |
| AC-7 | `tests/api/test_ready.py` | `/health` | mock |
| AC-8 | `tests/api/test_ready.py` | hat feltétel egyenként hamissá téve | mock |
| AC-9 | `tests/api/test_ready.py` | hiányzó katalógus; más kiadás | mock |
| AC-10 | `tests/api/test_app_startup.py` | `qint8`; `high` | mock |
| AC-11 | `tests/api/test_sessions.py` | injektált óra, 24 óra után | mock |
| AC-12 | `tests/api/test_ready.py` | `mock: true`; `normal` + mock → hiba | mock |
| AC-13 | `tests/api/test_sessions.py` | összegzés | mock |
| AC-14 | `tests/api/test_app_startup.py` | mindkét változó `true`; futás közben is | mock |
| AC-15 | `tests/api/test_app_startup.py` | rossz beállítás: üzenet és kilépési kód | mock |
| AC-16 | `tests/api/test_errors.py` | hibás JSON, rossz mező, váratlan kivétel: a jelölőszöveg sehol | mock |

Fixture: `tests/api/conftest.py`: `app_client` (mock LLM, `HashEmbedder`, memóriabeli Qdrant, T-02 mini-index,
ideiglenes `app-state`).

## Megjegyzések az implementálónak

- A checkpointer a `langgraph-checkpoint-sqlite` aszinkron osztálya (`AsyncSqliteSaver`), a T-05
  `checkpoint_serializer()`-ével (nélküle a saját típusaink nem tölthetők vissza szigorú módban); az import- és a
  példányosítási mintát a telepített 3.2.0-ban ellenőrizd. Törléskor a szál azonosítóit
  (`thread_id`) a munkamenet jegyzi; a checkpoint-törlés API-ját is a telepített verzióban nézd meg.
- A `thread_id` alakja: `<session_id>:<n>` (egy üzenet egy futás; DESIGN 4.4). A `ChatRequest.session_id` mezőt az API **mindig** kitölti (T-19 AC-1b): nélküle a
  kinyerés nem kerül gyorsítótárba, és minden üzenet újra percekig számol. Ezt itt vagy a T-23-ban teszt bizonyítsa: a második üzenet 0 kinyerést indít.
- Pontosítás: a DESIGN 13 „az API el sem indul (`/ready` hamis, ok megnevezve)” két dolgot kever; ez a kártya a
  `/ready` hamis állapotát valósítja meg a hiányzó adatokra, az indítási hibát a nem támogatott beállításra.
- A CV-tár egy memóriabeli térkép egy fájlalapú, a `app-state` kötetben mentett SQLite-tal (a konténer
  újraindításán át megmarad a munkamenet 24 órára).
- A `Deps.features` (T-06) a `create_app`-ban a kártyák szerinti halmazra áll (1. szelet: `job_profile`,
  `cv_match`).
- A T-11-ből: a `verify_model_files` teljes SHA-256-ot számol: kb. 0,35 s gyorsítótárból, kb. 11 s első, hideg
  olvasáskor. Háttérszálon fusson, amíg a `/ready` hamis. Egy `OnnxE5Embedder` példány megosztható a kérések között
  (`threads=QUERY_THREADS`); a `ModelFileError` a `/ready` oka.
- A T-12-ből: a `/ready` a `retriever.unavailable_reason(kind)` és a `retriever.check_points(kind)` alapján dönt. Az
  utóbbi első hívása a teljes gyűjteményt végigolvassa (kb. 0,5 s); a sikeres ellenőrzést megjegyzi, a sikertelent
  megismétli, tehát a `/ready` újrahívható. Az elavult (más tartalmú) pontot nem veszi észre, azt az `ingest` javítja.

- A T-07-ből: a `warm_up()` nem dob hibát; a `not_ready_reason()` magyar mondat, mehet a `reasons`-be. Ha az Ollama később indul, mint az API, a bemelegítést háttérfeladat ismételje, amíg sikerül. A `chat` bemelegítés nélkül is
  hívható, ezért a hibás digestet a futtató végpontok 503-a zárja ki (AC-9), nem a háttér. Az `is_ready()` a legutóbbi bemelegítés eredménye: ha a modell később leáll, a futás `LlmUnavailable`-t kap.
- A T-17-ből: a gyorsítótár a törölt munkamenetek azonosítóját megjegyzi, hogy a kinyerés közben törölt munkamenet késve érkező eredménye ne maradjon
  meg. Ezért azonosítót soha nem szabad újra kiadni (véletlen, pl. UUID); a lista munkamenetenként néhány tíz bájt.

- Leálláskor a `lifespan` minden saját háttérfeladatot leállít és megvár (bemelegítés, modellfájl-ellenőrzés, lejárat), és lezárja a checkpointert és a tárat.
- A `/ready` gyors legyen: a lassú ellenőrzések (modellfájl, `check_points`, bemelegítés) háttérben futnak, a végpont az utolsó eredményt adja. Amíg nem futottak le, az ok: „még ellenőrzöm”.

## Napló

- 2026-12-14, vezénylő: a kártya a kész kódhoz igazítva: `features` a `/ready`-ben (T-26 várja), méretkorlát, AC-16, leállítás, a bemelegítés ismétlése (T-07).
- 2026-12-14, implementáló (solo): a tesztek előbb készültek (`tests/api/`: 71 teszt, minden AC-ra; a kód nélkül `ModuleNotFoundError`-ral buktak), aztán a kód (`src/esco_hr_agent/api/`: `app`, `deps`, `ready`, `cv_store`, `sessions`, `routes_cv`, `errors`, `schemas`). `poe check` zöld (6 820 teszt). Telepítve: `fastapi 0.167.0`, `starlette 1.10.0`, `uvicorn 0.57.0`, `langgraph-checkpoint-sqlite 3.2.0`, `aiosqlite 0.22.1`, `python-multipart 0.0.34`. A kártyán kívül: `graph/nodes/guard.py` (a CV maszkolása külön függvény lett, `masked_cv_or_none`, hogy a feltöltés pontosan azt a szöveget keresse a gyorsítótárban, amelyet a modell kap; a viselkedés nem változott).
  Eldöntött, amit a kártya nem mondott ki: (1) a `POST` válaszai 201, a `DELETE` 204; (2) a lejárat a létrehozástól számít 24 órát (nem a használattól), és a lejárt munkamenet minden olvasónak 404 még a törlő feladat előtt; (3) a munkamenet a `cv_store.sqlite`-ban él (memóriatérkép + fájl, olvasás zár nélkül), a checkpoint a `checkpoints.sqlite`-ban; mindkettőn `secure_delete`, és a checkpoint-törlés után `wal_checkpoint(TRUNCATE)` üríti a naplót (a tesztek a fájlok bájtjait nézik); (4) a törlés sorrendje: checkpointok, gyorsítótár, végül a tár, így a félbeszakadt törlés újrafuttatható; (5) a `DepsOverride` (`deps.py`) adja a tesztnek a beágyazót, a Qdrant-klienst, a háttérszolgáltatást, a modellleírást, az órát és a körök közti szünetet; (6) a `/ready` négy feltételt ellenőriz (katalógus + kiadás, modellfájl, index, LLM), a háttérben, körönként újra, amíg nem sikerül; az LLM állapotát a háttérből olvassa (`is_ready`), ez az utolsó bemelegítés eredménye: a később leálló modellt nem látja, akkor a futás áll le zárt hibával; (7) a szerver `API_HOST` (alap: `127.0.0.1`) és `API_PORT` (alap: 8000) változót olvas, mert a konténerben `0.0.0.0` kell (T-28); (8) a `create_app` a beállítást újra érvényesíti (`model_copy` kikerüli a validátorokat), ezért kap `ConfigError`-t a `qint8` és a `high`; (9) az `owned_cv` függőség a 404-et adja idegen `cv_id`-ra, de a T-22-ben még nincs útvonal, amely használná (T-23, T-24); a teszt próbaútvonallal bizonyítja.
  Gyenge pont: a törlés és egy éppen futó gráf versenye. Ha a törlés közben fut egy futás, az a checkpointot a törlés után újra létrehozhatja (maszkolt adat, de gazda nélkül). Javítás: a T-23 futásonként jegyezze a futó feladatot, és a törlés előbb azt állítsa le; erre ott kell teszt. Állapot: implemented.
- 2026-12-14, vezénylő: átnéztem, és valódi szerverként is elindítottam (valódi index, Qdrant, gemma3; szándékosan rossz `HTTP_PROXY`). Igazolva: törlés után a CV szövege egyik fájlban sincs benne, a naplóban és a 422-es válaszban sem;
  a `/ready` közben is azonnal válaszol. Talált hibák, előbb teszttel javítva: a Qdrant-kliens a környezeti proxyn át ment, ezért az index sosem lett kész (közös `connect` a betöltőnek és az API-nak, proxy nélkül); az üzenet most
  megnevezi a Qdrant címét; a `MAX_CVS` 5 fölött indítási hiba, nem csendes vágás; egy váratlan hiba vagy egy beragadt bemelegítés nem
  tartja fel a többi ellenőrzést (két külön ciklus). A javítás után a `/ready` 20,6 s alatt lett kész (bemelegedett konténerekkel). Tudatosan marad: egy már sikeres ellenőrzés nem ismétlődik (a később leálló Qdrantot a keresés jelzi, zárt hibával).
- 2026-12-14, vezénylő: a 8. csomag átnézése után javítva, előbb a tesztek: a Windowsos szövegfájl láthatatlan kezdő jele (BOM) a CV első sorát utasításgyanússá tette, és más gyorsítótár-kulcsot adott; ha a
  becslés hibázott, a CV bent maradt, de a kliens nem kapott azonosítót; ha a checkpoint-napló nem üríthető (más olvassa a fájlt), a törlés most hibát ad, és megismételhető, nem jelent be sikert; a leállás alatt megnyíló
  katalógus és Qdrant-kapcsolat is lezárul; a fájlba ki nem írt munkamenet a memóriába sem kerül. Új teszt védi, hogy a végpontok a modellre is várnak, hogy egy beragadt munkamenet nem állítja le a lejáratot, és hogy a meghívó az
  első e-mail-címre menne.
  Elfogadott maradék: a rossz tartalmú modellfájlt 30 másodpercenként újraolvassa (kb. 11 s); ilyenkor a szolgáltatás úgysem kész, tehát futást nem lassít. A `charset` paramétert nem nézi: a bájtok döntenek, ami nem
  UTF-8, azt 422-vel elutasítja. A munkamenetek száma nincs korlátozva (T-48, korlátok).
