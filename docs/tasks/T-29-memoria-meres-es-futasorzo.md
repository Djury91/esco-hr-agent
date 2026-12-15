# T-29 – Memóriamérés (12.2), futásőr és hardverprofil-rögzítés

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-28 |
| Állapot | done |
| Ág | `feat/t-29-memoria-meres` |
| Design-hivatkozás | `docs/DESIGN.md` § 12.2, 12.3, 16.1 (indulás előtt becsült idő, folytathatóság), 16.2, 20.1; ADR-012; STATUS Q72, Q74–Q77, Q88, Q89 |

## Cél

Az első teljes indítás feljegyzi, elfér-e a teljes termék a 6 GB-os VM-ben (DESIGN 12.2), és a döntési
szabály kódból adja a következő lépést. Ugyanez a kártya adja a közös futásőrt: egyszerre csak egy
valódi-modelles futás, memória-őr, és rövid részekben folytatható futás. Az eval és a terheléses teszt erre épít.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/loadtest/__init__.py`, `hardware.py` (hardverprofil és beállítások rögzítése),
  `memory.py` (mérés és az 12.2 szabály), `runguard.py` (zár, memória-őr, folytatható futás)
- `pyproject.toml`, `uv.lock` (poe feladat: `measure-memory`; `psutil` az `ml`/`dev` csoportban)
- `CLAUDE.md` („Commands” tábla: `measure-memory`)
- `docs/measurements/memory-first-start.md` (a kézi mérés eredménye)
- `tests/loadtest/test_memory_rule.py`, `tests/loadtest/test_runguard.py`,
  `tests/loadtest/test_hardware.py`, `tests/loadtest/test_memory_real.py` (`docker` jelölő)

Nem része a kártyának:

- A `calibrate` (T-37). A terheléses kliens és mátrix (T-45, T-46). Az eval-harness (T-40): ezek ezt a kártyát használják.

## Elfogadási kritériumok

- **AC-1:** `hardware_profile()` egy szótárt ad: CPU típus, fizikai és logikai magok, RAM, OS, a WSL beállításai
  (`memory`, `swap`, `autoMemoryReclaim` a `.wslconfig`-ból, ha elérhető), a lapozófájl-beállítás, az Ollama
  verziója és képdigestje, a modell címkéje és digestje, `HW_PROFILE` és minden használt beállítás (DESIGN 12.3:
  „minden futás a ténylegesen használt értékeket rögzíti”). A hiányzó adat `null`, nem kivétel és nem találgatás.
- **AC-2:** `MemorySnapshot`: a VM `free -m` értékei (összes, szabad, használt, cserehely), konténerenkénti
  `docker stats` (memóriahasználat és -korlát), a Windows szabad memóriája (GB) és a commit hányada
  (használt / korlát); a forrásokat egy `SnapshotSource` protokoll adja, így a logika hamis forrással tesztelhető.
- **AC-3:** `evaluate_memory(snapshot) -> MemoryVerdict` a DESIGN 12.2 szabálya szerint: ha a VM-ben **kevesebb
  mint 0,5 GB** a szabad memória, **vagy** cserehelyet használ, **vagy** egy konténer memóriahiány (OOM) miatt
  leállt, a javaslat az 1. lépés: `use_mmap: true`; ha az 1. lépés után is fennáll, a 2. lépés:
  `memory=7GB`. Egyébként „elfér”.
- **AC-4 (negatív):** A határon: pontosan 0,5 GB szabad memória még „elfér” (a szabály „kevesebb, mint”); 0,499
  GB már nem. Cserehelyhasználat 0 bájt „elfér”, 1 bájt nem.
- **AC-5:** `host_guard(snapshot) -> bool`: a Windows szabad memóriája legalább 1,5 GB **és** a commit hányada
  90% alatt (STATUS Q72); különben a futás leáll és folytatható állapotot ír. (Az értékeket a
  `Settings`/állandó adja, ADR-012.)
- **AC-6:** `RunLock`: egyszerre csak egy valódi-modelles futás indulhat (fájlzár a `data/index/` alatt, a
  folyamat azonosítójával); egy második indítás `AlreadyRunning` hibát ad, amely megnevezi az első futás
  azonosítóját. Mock-futásra a zár nem vonatkozik. Egy elhalt folyamat zárát a kód felismeri és felülírja.
- **AC-7:** `ResumableRun(run_id, items)` rövid részekben folytatható futás: minden elem lezárásakor egy
  JSONL-sort ír (`eredmény`, hardverprofil-hash), induláskor kihagyja a lezárt elemeket, és kiírja a
  **becsült hátralévő időt** (indulás előtt is; DESIGN 16.1). A megszakított elem újrafut.
- **AC-8 (negatív):** Ha a hardverprofil (vagy a modell digestje) megváltozott egy futás közepén, a folytatás
  megáll, és megnevezi az eltérést (a mérés nem keveredhet profilok között).
- **AC-9:** A `measure-memory` parancs a teljes indítás utáni pillanatképet és egy terhelés alatti mintát
  (a `compose.yaml` és a `compose.dev.yaml` futása mellett) a `docs/measurements/memory-first-start.md`-be írja; a tartalom a
  hardverprofil, a konténerenkénti memória, a verdikt.
- **AC-10 (docker, kézi, hardver):** Az **első teljes indítás** a referenciagépen: `docker compose run --build
  --rm ingest`, majd `docker compose -f compose.yaml -f compose.dev.yaml up --build`, `uv run poe measure-memory`. A mért értékek és a verdikt a
  `docs/measurements/memory-first-start.md`-ben vannak; ha a verdikt nem „elfér”, a kártya naplója megnevezi a
  követendő lépést (12.2: 1. `use_mmap`, 2. `memory=7GB`), és a döntés a vezénylőé.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/loadtest/test_hardware.py` | hamis forrás; hiányzó adat `null` | mock |
| AC-2 | `tests/loadtest/test_memory_rule.py` | pillanatkép hamis forrásból | mock |
| AC-3 | `tests/loadtest/test_memory_rule.py` | négy ok (szabad, csere, OOM, mind jó); két lépés | mock |
| AC-4 | `tests/loadtest/test_memory_rule.py` | 0,5/0,499 GB; 0/1 bájt csere | mock |
| AC-5 | `tests/loadtest/test_runguard.py` | 1,5/1,49 GB; 89/90% commit | mock |
| AC-6 | `tests/loadtest/test_runguard.py` | két folyamat; elhalt zár; mock-futás | mock |
| AC-7 | `tests/loadtest/test_runguard.py` | megszakítás és folytatás; hátralévő idő | mock |
| AC-8 | `tests/loadtest/test_runguard.py` | profilváltozás | mock |
| AC-9 | `tests/loadtest/test_memory_rule.py` | jelentés mezői | mock |
| AC-10 | `tests/loadtest/test_memory_real.py` | teljes indítás | Docker + modell + hardver (`docker`) |

## Megjegyzések az implementálónak

- Kiindulás (másolni, nem importálni): `spikes/reverse-matching/m1_common.py` — `commit_state`,
  `mem_snapshot`, `memory_ok`, `preflight`, `hardware_no_powershell`, `wsl_config`, `pagefile_config`, és az
  `MIN_HOST_AVAILABLE_GB = 1.5`, `MAX_COMMIT_FRACTION = 0.90` állandók; `spikes/llm-speed/ollama_lib.py`
  (`hardware_profile`, `ensure_container`).
- A Windows-specifikus forrás (commit, lapozófájl) a `platform`-függő rész; Linuxon `None`-t ad, és a teszt
  hamis forrással fut.
- Ez a kártya a **(a) pont**: a teljes termék memóriája a 6 GB-os VM-ben, az első teljes indításkor
  (DESIGN 12.2). A két nyitott kapcsoló (**(b) pont**, gyorsítótár 1024 és `use_mmap`) szabályát a T-46 kódolja.
- Hosszú valódi futás előtt a parancs kiírja a becsült időt, és megerősítést kér (`--yes` felülírja).
- STATUS Q89: a hosszú futások rövid, folytatható részekből állnak; ezt a `ResumableRun` adja, nem egyedi
  szkriptek.

## Napló

- 2026-12-15, implementáló (solo, teszt előbb): elkészült a `src/esco_hr_agent/loadtest/` csomag (`hardware.py`, `memory.py`, `runguard.py`), a `uv run poe measure-memory` parancs, a `psutil` a `dev` csoportba (`uv add --group dev psutil`, zárolva; a mypy-nak `ignore_missing_imports` bejegyzés, hogy ne kelljen `types-psutil`), a `CLAUDE.md` „Commands” táblájának egy sora és a `docs/measurements/memory-first-start.md` sablonja (címsorok és „még nem mérve”, szám nincs). AC-1–AC-9 kész; **AC-10 nyitva**: a kézi mérés a referenciagépen a vezénylő dolga.
  - Tesztek: `tests/loadtest/test_hardware.py`, `test_memory_rule.py`, `test_runguard.py` és a `docker` jelölős, nem futtatott `test_memory_real.py`. `uv run pytest tests/loadtest -q` -> `157 passed, 1 deselected`; `ruff check`, `ruff format --check`, `mypy` tiszta (`Success: no issues found in 281 source files`). A teljes `poe check` nincs futtatva (a vezénylő futtatja).
  - Döntések: (1) A „szabad memória” a VM-ben a `free` **`available`** oszlopa, nem a `free` oszlop: a VM a lapgyorsítótárral mindig kitölti a keretét (DESIGN 12.2), így a `free` oszlop szinte mindig 0,5 GB alatt lenne, és a szabály mindig az 1. lépést javasolná. A `free` oszlopot is rögzíti és kiírja a pillanatkép, az egy soros átállás a `_reasons`-ban van. (2) A VM értékei bájtban, a `free -m` MiB-jából szorozva, így a „1 bájt csere” határ pontos; a 0,5 GB 512 MiB. (3) Ismeretlen érték (`None`) nem „elfér”: a verdikt harmadik állapota `UNKNOWN`, és megnevezi, mi nem olvasható; ha egy olvasható jel már hibát mutat, az `UNKNOWN` fölé kerül (`DOES_NOT_FIT`). (4) A 2. lépés csak az 1. után jön (`use_mmap` beállítva), és ha a `.wslconfig` már 7 GB-os, a javaslat `NO_STEP_LEFT`: a döntés a vezénylőé. (5) A `host_guard` a `windows_free_gb` és `commit_fraction` mezőkön, `Protocol`-lal dolgozik (nincs körkörös importja a `memory.py`-val); ismeretlen érték esetén nem enged (fail closed). A küszöbök egy helyen: `runguard.MIN_HOST_FREE_GB`/`MAX_COMMIT_FRACTION`, `memory.MIN_VM_AVAILABLE_BYTES`/`MAX_VM_SWAP_USED_BYTES`. (6) `RunLock`: a zárfájl a `data/index/run.lock`, teljesen megírva kerül a helyére (ideiglenes fájl + `os.link`), így más folyamat nem lát félig írt zárat; a gazda élő voltát a folyamatazonosító és a folyamat indulási ideje együtt dönti el (újrahasznosított PID nem számít élőnek); sérült zárfájl elhaltnak számít. (7) `ResumableRun`: a fájl első sora fejléc a teljes hardverprofillal; a folytatás a profilt kulcsonként veti össze, az eltérés nevesítve jön (`model.digest: 'aaaa' -> 'bbbb'`), és semmi nem íródik; a csonka utolsó sort eldobja. A `Settings` minden mezője a profilban van, ezért a `seed` vagy a `num_thread` változása is megállítja a folytatást. (8) A parancs alapból `LLM_BACKEND=ollama`, `APP_MODE=normal` beállítással számol (a környezet felülírja), mert a mérés a valódi csomagot méri; így a zár és a kérdés érvényes.
  - Parancsok: `uv run pytest tests/loadtest -q -p no:cacheprovider` -> `157 passed, 1 deselected`; `uv run pytest tests/docker tests/unit/test_markers.py -q` -> `134 passed, 12 deselected` (a `compose.yaml`-t és a függőségeket nem rontottam el).
  - 26 mutáció (határok: `<`/`<=` a 0,5 GB-nál és a cserehelynél, a küszöbállandók, a hibás 1,5 GB / 90%, `None` esetén engedő őr, a zár nélküli mock, az elhalt zár nem felülírása, az élő-döntés elhagyása és a PID-újrahasználat, a nem saját zár törlése, a profilösszevetés kihagyása, a lezárt elemek újrafuttatása, a csonka sor, a `guard` megfordítása, a becslés előzményei, a JSONL sor fajtája és profil-hash-e, a verdikt-sorrend, az OOM-jel, az 1. lépés feltétele): mind elbukott egy teszten, nem maradt túlélő. Nem fedett: az indulási idő tűrés pontos határa (1,0 s), mert ott az eltérés nem lényeges.
  - **Nincs lefuttatva (AC-10):** a `wsl -d docker-desktop -e free -m` és a `docker stats` / `docker inspect` hívás a valódi gépen; a hamis futtató a várt kimenetek alakját kapja (`free -m` procps-alakja, `docker stats --format '{{json .}}'`). A `uv run poe measure-memory` valódi futása és a `test_memory_real.py` nem futott.
  - Leggyengébb pont: a VM-memóriát a `wsl -d docker-desktop -e free -m` adja, ezt a gépen nem próbáltam; ha a `docker-desktop` disztró nem érhető el, a második jelölt a `wsl -e free -m`, és ha az sem, a VM-értékek `None`, a verdikt `UNKNOWN`. Javítás: az AC-10 első futásakor a `VM összes` oszlopot a `docker info` `MemTotal` értékéhez (≈ 5,79 GiB) kell hasonlítani; ha eltér vagy `nincs adat`, a parancs `docker run --rm --pid=host alpine free -m`-re váltható. Második gyenge pont: a terhelés egyetlen állásfoglalás-üzenet; ha a foglalkozás-visszakérdezésnél megáll, rövidebb a terhelés, mint a 3 CV-s illesztés (a beágyazó és a modell együtt itt a legnagyobb). Javítás: a T-45 kliens használata (első opció választása, 3 CV-s `cv_match`).
- 2026-12-15, vezénylő, átnézés: a kód és a tesztek rendben, az eltéréseket elfogadtam. (1) A VM „szabad memóriája” a `free` `available` oszlopa, nem a `free` oszlopa (STATUS Q128): a VM a lapgyorsítótárral szándékosan kitölti a keretét, így a `free` oszlop szinte mindig 0,5 GB alatt van, és a szabály mindig az 1. lépést mondaná. A jelentés mindkét oszlopot rögzíti. (2) A GB itt GiB (0,5 GB = 512 MiB), a határok bájtban pontosak. (3) A harmadik állapot (`UNKNOWN`) zárt hibázás: olvashatatlan értékre soha nem mondja, hogy „elfér”. Javítva, tesztekkel előbb (7 bukott): az ADR-012 felvételéből hiányzott az AVX-jelzők (`avx`, `avx2`, `avx512f`), a Docker verziója és a futó kód. A kód a `src` fa és az `uv.lock` git-azonosítója, plusz hogy van-e ott nem commitolt változás; a commit azonosítója csak tájékoztató, a folytatás összevetéséből kimarad, mert egy dokumentum-commit nem új kód. Ezen a gépen olvasva: AVX, AVX2, AVX-512 igen, Docker 27.2.0. `uv run pytest -q tests/loadtest` → „163 passed, 1 deselected”.
- 2026-12-15, vezénylő: `uv run poe check`: ruff és formázás tiszta (468 fájl), mypy „no issues found in 281 source files”, „8850 passed, 33 deselected in 472.47s”.
- 2026-12-15, vezénylő, a 11. csomag átnézése után (code-reviewer: „javítások után mehet”), tesztek előbb: a régi kódon 23 új teszt bukott el a `tests/loadtest`-ben, a javítás után mind zöld. (1) A `RunLock` elhalt zárának átvétele nem volt atomi: két folyamat egyszerre átvehette. Most az átvétel külön operációsrendszer-zár alatt fut (`run.lock.guard`, Windowson `msvcrt.locking`, máshol `fcntl.flock`), és a gazdát a zár alatt újra elolvassa; ha közben más átvette, `AlreadyRunning` (`test_two_takeovers_of_one_stale_lock_leave_one_holder`, `test_a_takeover_while_another_one_runs_is_refused_and_touches_nothing`). (2) A létező, de olvashatatlan zárat elhaltnak vette és törölte; most a futás megáll (`AlreadyRunning`, gazda nélkül), a zár helyén álló mappa is (`test_a_lock_that_exists_but_cannot_be_read_is_not_taken`, `test_a_folder_in_the_place_of_the_lock_refuses_the_run`). Ez a korábbi 6. döntést („sérült zárfájl elhaltnak számít”) felülírja: zárt hibázás. (3) Ha egy konténer sem látszik, a verdikt `UNKNOWN`, és kimondja, hogy egy sem látszik (`test_no_container_at_all_is_unknown_not_fits`). (4) Ha a terhelés nem futott végig, vagy nincs egy terhelés alatti minta sem, nincs „elfér”: `UNKNOWN`, és a kilépési kód 1. A terhelés után még egy pillanatkép készül („terhelés után”), így az utolsó szakaszban történt OOM sem marad ki (`test_measure_takes_one_more_snapshot_after_the_load`, `test_an_oom_seen_only_after_the_load_does_not_fit`, `test_a_load_that_failed_or_left_no_sample_gives_no_verdict_and_a_failed_exit`). (5) A Docker törli az `OOMKilled` jelet, amikor az újraindítási szabály újraindítja a konténert; most a `docker inspect` az `RestartCount`-ot is kéri, és újraindult konténernél a `false` ismeretlen (`test_a_restarted_container_has_an_unknown_oom_state`). Korlát: az `RestartCount` a konténer létrehozása óta összesít, ezért egy korábban más okból újraindult konténer is `UNKNOWN`-t ad; a mérés előtt `docker compose up --force-recreate` tisztítja. (6) A `compose.dev.yaml` nélkül a modell digestje sosem volt olvasható; most a valódi mérés (`LLM_BACKEND=ollama`) el sem indul, ha a futó modell digestje nem olvasható vagy nem a rögzített: kilépési kód 2, a teendőt megnevezi, és nem ír semmit (`test_a_real_measurement_needs_the_pinned_model_running`). Az Ollama-kép digestje a futó `ollama` szolgáltatás konténerének képéből jön (`docker ps` a compose-címkével → `docker inspect {{.Image}}` → `RepoDigests`), nem a címkéből, mert a címke máshová mutathat, mint ami fut (`test_image_digest_is_read_from_the_running_ollama_container`, `test_no_or_two_ollama_containers_give_no_image_digest`). Ezért módosult az AC-9 és az AC-10 parancsa és a `CLAUDE.md` sora. (7) Az `ApiLoad.stop` nem azonnali: döntés szerint nem változik. Az SSE-folyam 15 másodpercenként pingel, és a szerver megszakítja a futást, ha a kliens elmegy, így a leállás legfeljebb kb. 15 s alatt hat, és a modellhívás a szerveren is megáll. (10) A `vm_memory` az első értelmezhető válasznál megállt, akkor is, ha abban nem volt `available` oszlop; most továbbmegy, és ha egyikben sincs, az első válasz összesítői kerülnek a jelentésbe, a verdikt `UNKNOWN` (`test_vm_memory_goes_on_when_a_command_has_no_available_column`, `test_vm_memory_without_any_available_column_keeps_the_totals`). (12) A `ResumableRun` hiányos fejlécre vagy sorra csupasz `KeyError`-t dobott; most `RunStateError`, és nem folytatja. A csonka utolsó sort ideiglenes fájlon és `replace`-en át írja újra (`test_a_header_or_a_line_with_missing_fields_is_not_resumed`). `uv run pytest -q tests/loadtest tests/docker -m "not docker"` → „316 passed, 13 deselected”; ruff, formázás és mypy tiszta.
- 2026-12-15, vezénylő, AC-10 (kézi, a referenciagépen; STATUS Q156): `LLM_BACKEND=ollama DATA_DIR=<fő checkout>/data uv run poe measure-memory --yes`, kétszer, mindkétszer exit 0 és ugyanaz az ítélet: **„Nem fér el: a VM cserehelyet használ. 1. lépés: `use_mmap: true` (STATUS Q76), majd új mérés.”** (1) Az ingest után, ugyanabban a VM-ben: VM használt 5,05 -> 5,15 GiB az 5,79-ből, elérhető 0,52 -> 0,41 GiB, cserehely 0,36 -> 0,44 GiB; Windows szabad 4,0–4,5 GB, commit 65%. (2) A Docker Desktop újraindítása és `up --force-recreate` után, tiszta VM-ről (Q155): VM használt 4,94 -> 5,14 GiB, elérhető 0,63 -> 0,43 GiB, cserehely 0,27 -> 0,33 GiB; Windows szabad 3,76–3,78 GB, commit 65%; a `wsl -d docker-desktop -e free -m` a mérés előtt is 275 MiB cserehelyet mutatott, tehát nem az ingest maradéka. Konténerek: `ollama` 3,69–3,77 GiB, `api` 0,90–0,91, `qdrant` 0,08, `ui` 0,05–0,06 GiB; OOM sehol. A `docs/measurements/memory-first-start.md` a második mérés. A mérés előtt a felhasználó kérésére leállt egy másik munkamenet 132 árva folyamata (2,9 GB; Q154). A VM-értékeket a `wsl -d docker-desktop -e free -m` adta (a kártya leggyengébb pontja: működik), a `docker info` `MemTotal` 5,79 GiB, egyezik.
  - Korlát: a terhelés kb. 1 perc volt (a kártya ismert gyenge pontja: egy foglalkozás-visszakérdezésnél megálló üzenet). A valódi terhelés alatti VM-memóriát a T-47 mátrixa méri, kérésenkénti pillanatképekkel; a tartaléklépésről (`use_mmap`) a T7 sor és az ADR-012 szabálya dönt.
  - A `test_report_headings_match_the_template_file` a mérés után elbukott („még nem mérve” a fájlban), mert csak a sablonra volt igaz. A mért állapotra szigorúbb feltételt kapott (STATUS Q157): időbélyeg, commit `dirty: false`, 64 jegyű modell-digest és ítélet nélkül nincs szám; a sablon ága változatlan. `uv run pytest tests/loadtest/test_memory_rule.py tests/loadtest/test_memory_real.py -q` -> `85 passed`.
