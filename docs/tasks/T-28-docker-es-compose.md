# T-28 – Dockerfile, `compose.yaml`, `compose.mock.yaml`

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-13, T-22, T-26 |
| Állapot | implemented |
| Ág | `feat/t-28-docker-es-compose` |
| Design-hivatkozás | `docs/DESIGN.md` § 12.1, 12.3, 13 (digest), 17, 18; ADR-008, ADR-012; STATUS Q47 |

## Cél

Egy tiszta klónból `docker compose` indítja a teljes terméket (valódi modellel), és a `compose.mock.yaml`
modell nélkül, mock háttérrel (CI, terheléses alapmérés). A kártya solo: az implementáló a teszteket is
megírja. A Docker-futtatás kézi ellenőrzése külön lépés (nem `poe check`).

## Hatókör

Módosítható fájlok:

- `Dockerfile`, `.dockerignore`, `compose.yaml`, `compose.mock.yaml`, `compose.dev.yaml`
- `docker/ollama-init.sh` (a digest-ellenőrző belépési pont)
- `pyproject.toml`, `uv.lock` (csak ha a csoportok szétválasztása módosítást kér)
- `tests/docker/test_compose_static.py`, `tests/docker/test_dockerfile_static.py`,
  `tests/docker/test_ollama_init.py`, `tests/docker/test_docker_run.py` (`docker` jelölő)
- `tests/unit/test_markers.py` (csak a négy `test_sample_*` helykitöltő cseréje)
- `CLAUDE.md` („Commands” tábla: `docker compose` sorok)

Nem része a kártyának:

- A `warm-cache` szolgáltatás (T-37). A `compose.gpu.yaml` és a `compose.host-ollama.yaml` (DESIGN 19.2: nem
  kap kártyát). A memóriaméret mérése (T-29).

## Elfogadási kritériumok

- **AC-1:** A `Dockerfile` többlépcsős, két céllal: `api` (`python:3.12-slim` alapon) és `ui`. A `ui` kép csak a
  `ui` függőségi csoportot telepíti (nincs `onnxruntime`, `qdrant-client`, `bm25s`, `tokenizers`, `langgraph`).
- **AC-2:** Az `api` képben nincs beágyazó modellfájl és nincs torch; az ESCO snapshot (`data/snapshot/`) a
  `./data` kötetből jön, nem a képből.
- **AC-3:** A `compose.yaml` szolgáltatásai: `ollama`, `ollama-init`, `qdrant`, `ingest`, `api`, `ui`. Az
  `ollama` képe `ollama/ollama:0.40.21@sha256:8079c3b9ed3c128e1eb2f5f59157f5ad895b7050eb8a9fcd4c06f496b282c3fd`;
  a `qdrant` képe `qdrant/qdrant:v1.20.3`. A nevesített kötetek: `ollama-models`, `qdrant-data`, `app-state`.
- **AC-4:** Az `ollama` környezete: `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_KEEP_ALIVE=-1`,
  `OLLAMA_MAX_LOADED_MODELS=1`, `LLAMA_ARG_CACHE_RAM=0`; a modell nincs a repóban vagy a képben.
- **AC-5 (negatív):** Minden közzétett port `127.0.0.1`-re kötött (`127.0.0.1:8000:8000`,
  `127.0.0.1:8501:8501`); a `qdrant` és az `ollama` portja belső (nincs `ports` bejegyzés vagy `127.0.0.1`).
  A teszt minden `ports` elemet ellenőriz.
- **AC-6:** Az `ingest` a `setup` profilban van, egyszer fut, a `./data` kötettel, CPU-korlát nélkül.
  Az `ollama-init` **nincs** profilban: minden indításkor lefut, meglévő modellnél csak a digestet ellenőrzi. (Ha
  profilban volna, az `api` `depends_on`-ja miatt a sima `docker compose up` hibával megállna; 2026-12-13-án a
  Compose 2.29.2-vel kipróbálva.) Az `api` csak akkor indul, ha a `qdrant` egészséges és az
  `ollama-init` sikeresen lefutott (`depends_on` feltételek); az `ui` az `api` `/ready` végpontjára vár
  (healthcheck).
- **AC-7:** Az `api` a `./data` kötetet csak olvasásra kapja, az `app-state` kötet írható (checkpointok,
  CV-tár, kinyerési gyorsítótár, outbox).
- **AC-8:** `docker/ollama-init.sh` letölti a `gemma3:4b-it-q4_K_M` modellt, és az Ollama API-ból kapott
  digestet összeveti a
  `68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7` értékkel (környezeti változóból
  felülírható az F4 qwen3-ablációhoz). Eltérésnél **nem nulla kilépési kóddal** áll le és kiírja a két
  digestet.
- **AC-9 (negatív):** Az `ollama-init` tesztje egy hamis `ollama` paranccsal/szerverrel fut: egyező digest →
  0; eltérő digest → nem 0 és az üzenet tartalmazza a várt és a kapott értéket; a letöltés hibája → nem 0.
- **AC-10:** A `compose.mock.yaml` nem tartalmaz `ollama` és `ollama-init` szolgáltatást, az `api` környezete
  `LLM_BACKEND=mock` és `APP_MODE=loadtest`, és az `api` nem függ az Ollamától; a
  `qdrant` és az `ingest` itt is megvan (a keresés mock módban is valódi); a `ui` MOCK jelzéssel indul.
- **AC-11:** A `.dockerignore` kizárja: `private/`, `.env`, `.env.*`, `data/raw/`, `data/index/`,
  `data/models/`, `spikes/`, `.git/`, `*.sqlite`.
- **AC-12 (negatív):** A repó egyik compose- vagy Docker-fájlja sem tartalmaz `.env` fájlra mutató
  `env_file`-t és titkot; nincs `privileged: true`; nincs hitelesítő adat.
- **AC-13 (docker, kézi):** `docker compose -f compose.mock.yaml run --build --rm ingest`, majd `docker compose -f
  compose.mock.yaml up --build` után a `GET
  http://127.0.0.1:8000/ready` 200, a `ui` elérhető a 8501-es porton, és egy `job_profile` kérés válaszol.
  Kézi parancs: `uv run poe test-manual` (`docker` jelölő); a kimenet a naplóba kerül.
- **AC-14 (docker, kézi):** A tiszta klónon, valódi modellel: `docker compose run --build --rm ingest`, majd
  `docker compose up --build`. Az `ingest` kész, az `ollama-init` 0-val végez, a `/ready` 200. (Az `ingest` külön
  fut, mert az `api` induláskor tölti be az indexeket.) A futás eredménye és ideje a naplóba kerül (az első teljes
  indítás memóriamérését a T-29 végzi).
- **AC-15 (fejlesztői elérés):** A `compose.dev.yaml` csak portokat ad hozzá, `127.0.0.1`-en: `ollama` 11434, `qdrant` 6333. Ez kell a
  gazdagépről futó parancsokhoz (`poe test-llm`, `ingest`, `calibrate`, `eval-retrieval`); az alap
  `compose.yaml`-ban ezek a portok belsők maradnak.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/docker/test_dockerfile_static.py` | célok; az `ui` telepítési sora csak az `ui` csoport | mock |
| AC-2 | `tests/docker/test_dockerfile_static.py` | nincs `torch`, nincs modellfájl-`COPY` | mock |
| AC-3 | `tests/docker/test_compose_static.py` | szolgáltatások, képek és digestek, kötetek | mock |
| AC-4 | `tests/docker/test_compose_static.py` | környezeti változók | mock |
| AC-5 | `tests/docker/test_compose_static.py` | minden port | mock |
| AC-6 | `tests/docker/test_compose_static.py` | profilok; `depends_on` feltételek | mock |
| AC-7 | `tests/docker/test_compose_static.py` | `:ro` és írható kötetek | mock |
| AC-8 | `tests/docker/test_ollama_init.py` | a szkript tartalma (digest-sor) | mock |
| AC-9 | `tests/docker/test_ollama_init.py` | hamis `ollama`: három eset | mock |
| AC-10 | `tests/docker/test_compose_static.py` | `compose.mock.yaml` | mock |
| AC-11 | `tests/docker/test_dockerfile_static.py` | `.dockerignore` sorai | mock |
| AC-12 | `tests/docker/test_compose_static.py` | tiltott kulcsok | mock |
| AC-13 | `tests/docker/test_docker_run.py` | `docker compose` mock-módban | Docker (`docker`) |
| AC-14 | `tests/docker/test_docker_run.py` | `ingest`, majd `up` | Docker + hálózat + modell (`docker`) |
| AC-15 | `tests/docker/test_compose_static.py` | csak `ports` kulcsok, csak `127.0.0.1` | mock |

## Megjegyzések az implementálónak

- A YAML-ellenőrzés `PyYAML`-lal megy (fejlesztői függőség). A tesztek nem indítanak Dockert.
- A `./data` kötet `data/snapshot/` mappáját az `ingest` olvassa; a `data/models/` és a `data/index/`
  az `ingest` kimenete (git-ignorált).
- A digest-lekérdezés mintája a spike-ban: `spikes/llm-speed/ollama_lib.py` (`hardware_profile`,
  `ensure_container`). A pontos Ollama-parancsot és az API mezőt az 0.40.21 verzión ellenőrizd.
- Pontosítás: a Qdrant képét a DESIGN tag-gel rögzíti (`v1.20.3`), digest nélkül; a tag marad, és a kérdés az
  átadásban szerepel.
- A Windows- és WSL-beállítások (`.wslconfig` `memory=6GB`, lapozófájl) nem a repó részei: a README
  (T-48) írja le; a T-29 ellenőrzi őket.
- Üres környezeti változó (`NUM_CTX=`) indítási hiba (T-01): a compose-fájlok csak kitöltött értéket adjanak át.
- A T-01 négy `test_sample_*` helykitöltő tesztje itt törlendő, mert addigra mindegyik jelölőnek van valódi
  tesztje; a kiválasztást ellenőrző tesztek ezekre álljanak át.
- A `compose.yaml` `ollama` szolgáltatása nem állít `num_thread`-et: azt a kérés `options`-e adja (T-07).
- A T-13-ból: az `ingest` szolgáltatás parancsa `ingest all --download-model` (kapcsoló nélkül csak ellenőriz, nem tölt
  le); csúcsmemóriája 2,2 GiB, első futása kb. 9 perc a gazdagépen. Két egyidejű betöltés ellen nincs zár: a compose-ban
  egyetlen `ingest` fusson.
- A T-22-ből: az API indítása `python -m esco_hr_agent.api.app`; a konténerben `API_HOST=0.0.0.0` kell (az alap `127.0.0.1`), a port `API_PORT` (alap 8000). A `STATE_DIR` az `app-state` kötetre mutasson: ott van a
  `cv_store.sqlite` és a `checkpoints.sqlite`. Az `api` kép a `ml` és az `api` függőségi csoportot telepíti.
- A `/ready` a legelső indításkor a modellfájl ellenőrzése (hidegen kb. 11 s) és a bemelegítés (legfeljebb 120 s) után lesz 200: a healthcheck `start_period` értéke ezt fedje le.
- A szerver leálláskor 5 s után szakítja meg a nyitott folyamokat (`api/app.py`), utána zárja a fájljait: az `api` szolgáltatás `stop_grace_period`
  értéke legalább 15 s legyen, hogy a Docker ne lője le közben.

## Pontosítás a T-26-ból

- A `ui` kép a `data/synthetic/cvs/` mappát csak olvasásra kapja (a beépített minták listája a felületen). A képben csak a `ui` csoport van; a csomag a `src`
  mappából, a közös függőségek (`langgraph`, `pydantic`) telepítése nélkül töltődik be. Teszt: a kész képben `import esco_hr_agent.ui.app` lefut.

## Pontosítások (2026-12-15, a kész kódhoz igazítva)

- **`ui` kép:** `uv sync --frozen --no-install-project --only-group ui`, a csomag `PYTHONPATH=/app/src`-ről töltődik be (a projekt telepítése a `langgraph`-ot is behozná). Környezet:
  `API_URL=http://api:8000`, `SAMPLE_CVS_DIR=/app/data/synthetic/cvs`; a mappa csak olvasható kötet. Indítás: `streamlit run` a `ui/app.py`-ra, `--server.address 0.0.0.0`,
  `--server.headless true`, `--browser.gatherUsageStats false`.
- **`api` kép:** `--no-default-groups --group ml --group api`; `DATA_DIR=/app/data` (csak olvasható), `STATE_DIR=/app/app-state`. Az `ingest` ugyanez a kép, de a `./data` írható kötet.
- **Nem root felhasználó** mindkét képben. Az `app-state` mappát a kép hozza létre a felhasználó tulajdonában, különben az első induláskor a névvel ellátott kötet a rooté lesz, és a SQLite nem tud írni.
- **Healthcheck a vékony képben:** nincs `curl`; `python -c` és `urllib` kell. A Qdrant képében sincs `curl`: a próba módját a `v1.20.3` képen kell kipróbálni (pl. `bash` és `/dev/tcp`).
- **Naptárak:** a T-33 után az `api` a `data/synthetic/calendars/` mappát is olvassa; ez a `./data` kötetben benne van, külön teendő nincs. A kimenő levelek (`outbox.sqlite`) az `app-state` kötetbe kerülnek.
- **`.dockerignore`:** a `data/` egésze kizárható (kötetből jön), így a kép nem függ a helyi adatoktól; a `.claude/`, a `tests/` és a `**/__pycache__/` is.
- **Sorvégek:** a `.gitattributes` már LF sorvéget ír elő; teszt nézze, hogy a `docker/ollama-init.sh`-ban nincs `\r` (különben a konténerben „not found” hibával áll le).
- **Párhuzamosság (Q116):** képépítés és a `docker` jelölőjű próba csak akkor futhat, amikor más nehéz lépés nem.

## Napló

- 2026-12-15, implementáló (solo, teszt előbb): elkészült a `Dockerfile` (uv, `api`/`ui` cél, digesttel rögzített `python:3.12-slim` és `uv:0.13.5`, `uid 1000` nem root felhasználó, az `app-state` mappa a felhasználóé), a `.dockerignore`, a `compose.yaml`, `compose.mock.yaml`, `compose.dev.yaml` és a `docker/ollama-init.sh`. Tesztek: `tests/docker/` (statikus: 106 + `ollama-init`: 16 eset hamis szerverrel és hamis `ollama` paranccsal; `docker` jelölővel 12), a `tests/unit/test_markers.py` négy helykitöltője a valódi jelölt fájlokra állt át.
  - Döntések: (1) a digestet az `ollama-init` a `/dev/tcp`-vel olvassa az `/api/tags`-ből, mert a képben nincs `curl` és a CLI nem ad teljes digestet; a modellt csak akkor tölti le, ha hiányzik. (2) Az `ollama-init` nem csatolja az `ollama-models` kötetet (a letöltést a szerver végzi), ez eltér a DESIGN 12.1 kötet-oszlopától, kevesebb jogot ad. (3) `cap_drop: [ALL]` és `no-new-privileges` a három saját szolgáltatáson (a kártya nem kérte). (4) Az `api` és az `ingest` ugyanaz a kép, két `build` bejegyzéssel; `image:` nincs megadva, így a kép a projektnévhez kötött és nem ütközik más buildekkel. (5) A `compose.mock.yaml` önálló fájl (a kártya `-f` egyedül használja), ezért a `qdrant`/`ingest`/`api`/`ui` blokkok ismétlődnek a `compose.yaml`-lal. (6) Az `ui` `src` mappát kap, `PYTHONPATH=/app/src`-szel; a `uv.lock`-ból számolt `ui` zárás tesztelve: nincs benne `onnxruntime`, `qdrant-client`, `bm25s`, `tokenizers`, `langgraph`. (7) uid 1000: tipikus Linux-gazdán így írható a kötetként csatolt `./data` az `ingest`nek.
  - Parancsok (a gépen, mock háttér, saját `-p esco-t28-*` projektek, utána `down -v --rmi local`): `docker compose -p esco-t28-images -f compose.mock.yaml --profile setup build` 2 p 58 s (hideg), képek: `api` 361 MB, `ingest` 361 MB, `ui` 518 MB (a Streamlit pandas/pyarrow-t hoz). `uv run pytest tests/docker tests/unit/test_markers.py -q` -> `134 passed, 12 deselected`. `uv run pytest tests/docker/test_docker_run.py -m docker -k "not after_ingest and not real_stack"` -> `10 passed, 2 deselected in 44.25s` (képek: uid 1000, nincs torch/modellfájl/adat, az `ui`-ban nincs ML-csomag és az `import esco_hr_agent.ui.app` lefut, friss névvel ellátott kötet írható; verem index nélkül: `/health` 200, `/ready` 503 indokkal, `127.0.0.1:18000`-ra kötve, a Qdrant portja zárt; az `ui` `/_stcore/health` `ok`). Kézi próba a fő checkout `data/` mappájával csak olvasásra: az `api` betölti a katalógust és a BM25-öt, a `/ready` egyetlen okot ad: `A Qdrant-gyűjtemény nem létezik` (üres Qdrant-kötet, az index építése nincs futtatva). `docker compose run ... ingest python -m esco_hr_agent.ingest.cli all --help` fut (a `setup` profil a `run` célpontnál bekapcsol).
  - 30 mutáció, 27 elsőre elbukott egy teszten (0.0.0.0 port, közzétett Qdrant-port, root `api`, hiányzó `.dockerignore`-sor, `--group api` az `ui`-ban, kötetlen alapkép, `ollama` háttér a mockban, `ollama-init` profilban, írható `./data` az `api`-nál, rontott digest, `COPY . .`, `env_file`, `latest` címke, `torch`, `service_started` az `ui`-nál, rövid `stop_grace_period`, extra kulcs a dev-fájlban, hiányzó `--locked`, `API_HOST=127.0.0.1`, elírt változónév, üres érték, hiányzó `cap_drop`, hibás digest-szkript változatai, CRLF); 3 túlélt, ezekhez teszt született (utána mindhárom elbukik): a letöltési hiba kilépési kódját figyelmen kívül hagyó szkript (a hamis `ollama` most a modellt a hibás letöltés után is megjeleníti), a 12 karakteres előtagot összevető szkript, és a `pyproject.toml` `ui` csoportjába vett `langgraph`.
  - **Nincs lefuttatva:** AC-13 teljes folyama (`ingest` kb. 9 perc + a beágyazó letöltése; `test_mock_stack_serves_a_job_profile_after_ingest`, `docker` + `network`) és AC-14 (`ESCO_DOCKER_REAL_MODEL=1`, 3,35 GB-os modell; `test_real_stack_is_ready_with_the_pinned_model`). Az `ollama-init.sh` a valódi `ollama` képben sem futott (az Ollama-konténer indítása a próbán nem engedélyezett): a hamis szerver az Ollama `/api/tags` formáját követi (`{"models":[{"name","model","modified_at","size","digest","details"}]}`, ahogy a spike és a `llm/ollama.py` olvassa), de a valódi kimenetet a kézi futás igazolja.
  - Leggyengébb pont: az `/api/tags` JSON-t a szkript `bash` sztringműveletekkel olvassa (a képben nincs `curl`, `python`, `jq`); ha az Ollama a mezők sorrendjét vagy a `}`-t tartalmazó mezőt változtat, a szkript zárt hibával áll le (nem téved, de a stack nem indul). Javítás: az `ollama-init` kapjon saját, `python:3.12-slim` alapú, digesttel rögzített képet az `ollama` CLI nélkül (`/api/pull` és `/api/tags` `urllib`-lel), vagy az `api` `/ready` ellenőrzése (`llm/ollama.py` digest-vizsgálata) maradjon a második védvonal (az már így van: eltérő digestnél az `api` nem lesz kész).
- 2026-12-15, vezénylő, átnézés: rendben. A modell digestje a `compose.yaml`-ban egyezik a `Settings` alapértékével és az ADR-007-tel; minden közzétett port `127.0.0.1`-en; mindkét saját kép nem root felhasználóval fut, az `app-state` kötet az övé; a `ui` kép függőségi lezárása nem tartalmaz API-csomagot. Az eltéréseket elfogadtam (az `ollama-init` nem csatolja a modellkötetet, `cap_drop` és `no-new-privileges`, uid 1000). Nyitva: az AC-13 teljes folyamata, az AC-14 és az `ollama-init.sh` a valódi Ollamán (az ágensnek a jogosultság-ellenőrzés nem engedte elindítani az Ollama-konténert; STATUS Q127). A `/api/tags` szöveges feldolgozása törékeny: ha a valódi próbán gond van, a javítás egy digesttel rögzített `python:3.12-slim` init-kép `urllib`-bal és `json`-nal.
- 2026-12-15, vezénylő: `uv run poe check`: ruff és formázás tiszta (459 fájl), mypy „no issues found in 273 source files”, „8687 passed, 32 deselected in 467.32s”.
- 2026-12-15, vezénylő, a 11. csomag átnézése után, tesztek előbb: a régi fájlokon 10 új teszt bukott el, a javítás után mind zöld. (8) A `ui` közös hálózaton volt a `qdrant`-tal és az `ollama`-val. Most két hálózat van: a `front`-on csak az `ui` és az `api`, a `back`-en az `api` és a többi szolgáltatás. Mindkét compose-fájlban így van (`test_the_ui_reaches_only_the_api`). (9) A `.dockerignore` a `private/`, `.env` és `.env.*` mintát csak a gyökérben fogta; most a `**/` alakok is benne vannak (`test_dockerignore_excludes_the_sensitive_and_built_paths`). (11) Az `ollama-init.sh` olvasásának nem volt időkorlátja: egy válaszát be nem fejező Ollama örökre megakasztotta az indulást. Most `read -t` és teljes időkorlát van (`OLLAMA_INIT_READ_TIMEOUT_S`, alapból 10 s), lejártakor zárt hibával áll le („az Ollama nem válaszolt időben”). Az `LLM_DIGEST`-nek pontosan 64 kisbetűs hexa jegynek kell lennie: a `sha256:` előtag, a nagybetű és a rövidebb vagy hosszabb érték letöltés előtt megállítja, ugyanúgy, ahogy a `Settings` is elutasítja (`test_a_digest_setting_the_api_refuses_stops_the_script`, `test_a_server_that_never_finishes_its_answer_fails_in_time`). A tesztsegéd a szkriptet saját folyamatfájával futtatja, és lejáratkor az egész fát leállítja: a `subprocess.run(timeout=...)` csak a fő `bash`-t állította le, a kimenetet tartó alhéj Windowson örökre várakoztatta a tesztet. A kimenetet UTF-8-ként olvassa. `uv run pytest -q tests/loadtest tests/docker -m "not docker"` → „316 passed, 13 deselected”.
- 2026-12-15, vezénylő, AC-14 (kézi, valódi modell, a referenciagépen; STATUS Q149, Q155): a `main` (`f262e85`) fő checkoutjából, nem tiszta klónon: a `data/raw` és a `data/models` megvolt, a `data/index` régi építése is, de az ingest mindhárom szakaszt újraépítette (az új compose-kötet üres volt). `docker compose --profile setup build` -> négy image (`chatbot-api`, `-ingest`, `-warm-cache`, `-ui`); az első kísérletet a Claude Code memóriahiány miatt leállította (a Docker Desktop SBOM-indexelése két `docker-scout` folyamattal 1,6 GB-ot foglalt; kikapcsolva, Q149), a második a gyorsítótárból 3 s. `docker compose run --rm ingest` -> exit 0, 8 p 13 s: katalógus 21,1 s, lexikai 2,0 s, sűrű 456,9 s, 16978 pont, gyűjtemény `esco_v1_2_1__e5small-614241f6-fp32-labels_desc`. `docker compose -f compose.yaml -f compose.dev.yaml up -d --wait` -> exit 0, 17 p 13 s (a gemma3 letöltésével); az `ollama-init` 0-val végzett, a `/ready` 200: `{"ready":true,"mock":false, ... "model":{"label":"gemma3:4b-it-q4_K_M","digest":"68ceab7e…"}, "stack":{"extraction_cache":"on","use_mmap":null}}`. A Docker Desktop újraindítása után `up -d --wait --force-recreate` -> exit 0, kb. 1 perc. Az AC-13 (mock-stack) bizonyítékát a T-47 T1 lépése adja.
