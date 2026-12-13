# T-01 – Projektváz, beállítások, tesztjelölők

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | – |
| Állapot | done |
| Ág | `feat/t-01-projektvaz` |
| Design-hivatkozás | `docs/DESIGN.md` § 6.1 (állandók), 8, 12.3, 13 (nem támogatott beállítás), 17, 18; ADR-008, ADR-012 |

## Cél

A repóban van egy típusos `Settings` osztály, amely minden későbbi kártya közös állandóit adja, és
elutasítja a nem támogatott beállításokat. A tesztfuttatás kezeli az aszinkron teszteket és a
jelölt (lassú) teszteket. Ez a kártya az alap: minden más kártya erre épít.

## Hatókör

Módosítható fájlok:

- `pyproject.toml`, `uv.lock`
- `src/esco_hr_agent/config.py`
- `tests/unit/test_config.py`, `tests/unit/test_markers.py`, `tests/conftest.py`
- `CLAUDE.md` (csak a „Commands” tábla: `test-manual` sor)
- `.github/workflows/check.yml`, `.gitignore` (`app-state/`)

Nem része a kártyának:

- Bármilyen üzleti logika. Az `ollama`, `qdrant` és más függőségek a saját kártyájukkal jönnek.
- A `high` profil saját beállításai (DESIGN 19.2: nem kap kártyát).

## Elfogadási kritériumok

- **AC-1:** `Settings.from_env({})` hiba nélkül épül, és az alapértékek: `llm_backend="mock"`,
  `app_mode="demo"`, `hw_profile="default"`, `embedder_precision="fp32"`.
- **AC-2:** A DESIGN értékei megvannak az alapértelmezésekben: modell `gemma3:4b-it-q4_K_M` és a
  DESIGN 18 teljes digestje, `temperature=0`, `seed=42`, `num_ctx=4096`, `num_thread=4`,
  `ollama_num_parallel=1`, `llama_arg_cache_ram=0`, üzenetkorlát 3 000 karakter, CV-korlát 6 000
  karakter, legfeljebb 5 CV, `recursion_limit=25`, munkamenet-lejárat 24 óra, kalibrált sebesség
  prefill 36 és decode 8,8 token/s.
- **AC-3:** A RAG-állandók a DESIGN 6.1 táblázatából: fúziós súly (BM25-hu / BM25-en / sűrű)
  foglalkozásra 0,1 / 0,1 / 1, készségre 0,5 / 0,5 / 1; RRF `k`=20 mindkettőre; listamélység 100;
  `tau_low` foglalkozásra 0,856, készségre (teljes katalógus) 0,851, készségre (szűrt) 0,835;
  `max_attempts` foglalkozásra 2, készségre 1; felajánlott jelöltek száma 5.
- **AC-4 (negatív):** `LLM_BACKEND=mock` és `APP_MODE=normal` együtt `ConfigError`, amely megnevezi az
  `LLM_BACKEND` változót (mock csak `test`, `demo`, `loadtest` módban indulhat; DESIGN 8).
- **AC-5 (negatív):** `HW_PROFILE=low` és `LLM_BACKEND=ollama` együtt `ConfigError` (a `low`
  profilhoz nincs modell; DESIGN 12.3). `HW_PROFILE=low` alap háttérrel (mock) rendben van.
- **AC-6 (negatív):** `HW_PROFILE=high` `ConfigError` „nem támogatott profil” üzenettel (a
  `high` saját beállításai nem kapnak kártyát).
- **AC-7 (negatív):** `EMBEDDER_PRECISION=qint8` `ConfigError`, amely megnevezi az
  `EMBEDDER_PRECISION` változót; csendes visszaállás `fp32`-re nincs (STATUS Q40).
- **AC-8 (negatív):** Nem szám érték egész mezőre, ismeretlen `LLM_BACKEND` érték, ismeretlen
  `APP_MODE` érték: `ConfigError`, amely a változó nevét tartalmazza.
- **AC-9:** Az alap `uv run poe test` kihagyja az `llm`, `embed`, `docker`, `network` jelölésű
  teszteket; mind a négy jelölő regisztrált (`--strict-markers`). A `poe test-manual` ezeket futtatja
  (`embed or docker or network`), a `poe test-llm` csak az `llm`-et.
- **AC-10:** Az `async def` tesztek külön jelölő nélkül lefutnak (`asyncio_mode = "auto"`).
- **AC-11:** A telepített `langgraph` verziója `>=1.3,<1.4` (DESIGN 18).
- **AC-12:** A `Settings` tartalmazza a később használt helyeket és kapcsolókat: `ollama_url`, `qdrant_url`,
  `data_dir` (`./data`), `state_dir` (`./app-state`), `extraction_cache` (`on`/`off`, alap `on`), `use_mmap`
  (alap: nincs megadva). Más kártya a `config.py`-t nem bővíti.
- **AC-13 (CI):** A `.github/workflows/check.yml` minden PR-re és a `main`-re lefuttatja a `uv run poe check`-et
  Linuxon, titok és modell nélkül; az actionök commit-hash-re rögzítve, `permissions: contents: read`.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/unit/test_config.py` | üres környezet; alapértékek | mock |
| AC-2 | `tests/unit/test_config.py` | minden felsorolt érték egyenként | mock |
| AC-3 | `tests/unit/test_config.py` | a táblázat minden cellája | mock |
| AC-4 | `tests/unit/test_config.py` | mock + normal; mock + demo/loadtest/test rendben | mock |
| AC-5 | `tests/unit/test_config.py` | low + ollama; low + mock | mock |
| AC-6 | `tests/unit/test_config.py` | high | mock |
| AC-7 | `tests/unit/test_config.py` | qint8; fp32 rendben | mock |
| AC-8 | `tests/unit/test_config.py` | `NUM_CTX=abc`, `LLM_BACKEND=x`, `APP_MODE=x` | mock |
| AC-9 | `tests/unit/test_markers.py` | a `pytestconfig` jelölői és `addopts`; egy `embed` jelölésű minta-teszt kimarad | mock |
| AC-10 | `tests/unit/test_markers.py` | egy `async def` teszt | mock |
| AC-11 | `tests/unit/test_markers.py` | `importlib.metadata.version("langgraph")` | mock |
| AC-12 | `tests/unit/test_config.py` | alapértékek; felülírás környezetből; hibás `extraction_cache` → `ConfigError` | mock |
| AC-13 | `tests/unit/test_markers.py` | a YAML tartalma; a tényleges futás a PR-en látszik | mock |

## Megjegyzések az implementálónak

- `Settings` egy Pydantic-modell, `Settings.from_env(env: Mapping[str, str]) -> Settings`. A
  környezeti változó neve a mező neve nagybetűvel (`llm_backend` → `LLM_BACKEND`). Nincs
  `pydantic-settings` függőség. `ConfigError` saját kivétel, a hibás változó nevével.
- `app_mode` értékei: `normal`, `demo`, `loadtest`, `test` (a DESIGN csak a `loadtest` nevet
  adja; a többi itt dől el). A `llm_backend` értékei: `ollama`, `mock`.
- A RAG-állandók külön `RagConstants` modellben vannak, a `Settings.rag` mezőben. Forrásuk az R1/M1
  (`spikes/reranker/results.json`); a kódba számként kerülnek, a spike-ot nem importáljuk.
- Függőségek: magba `pydantic>=2.14,<3`, `langgraph>=1.3,<1.4`, `httpx`; fejlesztői csoportba
  `pytest-asyncio`. Dependency-csoportok a későbbi kártyáknak: `ml`, `api`, `ui` (üresen is
  létrehozhatók); `[tool.uv] default-groups = ["dev", "ml", "api", "ui"]`, hogy a helyi `uv sync` és a
  `poe check` mindent lásson. A Docker `ui` célja később csak a `ui` csoportot telepíti (T-28).
- A `pyproject.toml` `addopts`-a: `-m "not llm and not embed and not docker and not network"`. A
  `poe test-llm` (`pytest -m llm`) felülírja, mert az utolsó `-m` nyer.
- Ha egy DESIGN 18 verzió nem létezik a PyPI-n, ne találj ki másikat: jelentsd.

## Napló

- 2026-12-13, implementer (solo): tesztek előbb (`test_config.py`, `test_markers.py`, `conftest.py`), utána `config.py`, `pyproject.toml` (függőségek, csoportok, `asyncio_mode`, jelölők, `poe test-manual`), `check.yml` (commit-hashre rögzített actionök, uv 0.13.5), `.gitignore`, `CLAUDE.md`. Eredmény: `uv run poe check` zöld (58 teszt, 4 kimaradt jelölt); `poe test-llm` 1, `poe test-manual` 3 mintatesztet választ ki. A telepített `langgraph` 1.3.3 (a DESIGN 18 1.3.2-t ír; a tartományon belül van). A jelölt mintatesztek (`test_sample_*`) azért vannak, hogy a két parancs ne a 5-ös kilépési kóddal álljon meg, amíg nincs valódi jelölt teszt. Leggyengébb pont: a CI-t még nem futtatta valódi PR, és a YAML-ellenőrzés szövegmintákra épül (nincs YAML-elemző a függőségek közt); javítás: az első PR-en megnézni a futást.
- 2026-12-13 – átnézés (code-reviewer) és javítás (vezénylő): a végtelen és az üres érték hiba; a szolgáltatáscímben gépnév kell, jelszó nem lehet, és a hibaüzenet sem ismétli meg. A meglévő tesztek mellé 12 új eset.
