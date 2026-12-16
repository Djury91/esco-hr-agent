# T-44 – Az értékelés lefuttatása: orákulum, három alapfutás, qwen3-abláció

| Mező | Érték |
|---|---|
| Fázis | F4 |
| Szelet | 3. szelet (mérés és dokumentáció) |
| Méret | S |
| Típus | solo |
| Függ ettől | T-37, T-41, T-42 |
| Állapot | done |
| Ág | `feat/t-44-ertekeles-futtatasa` |
| Design-hivatkozás | `docs/DESIGN.md` § 15.3, 15.4, 16.1 (futás előtt becsült idő, folytathatóság); ADR-007, ADR-012; STATUS Q9, Q61, Q81, Q89; `eval-check` skill |

## Cél

A tervezett értékelés lefut a referenciagépen: orákulum-futás, három alapfutás gyorsítótár nélkül, egy
qwen3-instruct futás, a LLM-mentes ablációk; az eredmények és a jelentés a repóba kerülnek. A **kód** (a futás
tervezője) tesztelhető mock-kal; a **futás** hosszú, kézi, két éjszakára osztható, és rövid, folytatható részekből áll.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/evaluation/plan.py`, `evaluation/cli.py` (`plan` és `status` alparancs)
- `tests/evaluation/test_plan.py`
- `docs/measurements/eval-f4.md` (a kézi futás eredménye és értelmezése)
- `eval/results/` (a futások kis méretű eredménye: a jelentések és kérdésenkénti JSON-ok, ha összesen 5 MB alatt
  vannak)

Nem része a kártyának:

- Új mérőkód (T-40–T-43). A küszöbök és súlyok **módosítása** az eredmény alapján (tilos; STATUS Q25).

## Elfogadási kritériumok

- **AC-1:** `plan_runs()` visszaadja a futások sorrendjét: (0) orákulum-futás (mock háttér, 0 perc), (1) a három
  `base-N` futás a rögzített modellel (gemma3, digest a DESIGN 18 szerint), (2) egy `qwen3` futás a
  `qwen3:4b-instruct-2507-q4_K_M` modellel (digest `0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0`),
  és mellette az LLM-mentes futás (T-42; a T-43 csak ha elkészült). Mindegyik futás részekre van bontva: `[A,B]`, `[C]`, `[D]`, `[E]`,
  `[F]`; a részenkénti becsült idő a DESIGN 15.4 szerint (6, 7, 13, 6, 9 perc, összesen 41 perc), a
  qwen3-futásé 38 perc.
- **AC-2:** Az összesített becslés: 3 × 41 + 35 = 158 perc (2,6 óra); 20%-os tartalékkal kiírva; a terv egy
  éjszakánkénti részre osztja úgy, hogy egy rész se legyen hosszabb, mint amennyi a felügyelet nélküli ablakba fér
  (a rész hossza kapcsoló, alap: egy kategória).
- **AC-3 (negatív, kapu):** A valódi-modelles `base-1` rész nem indul, amíg az orákulum-futás eredménye (T-41) nem
  tartalmaz 100%-ot minden mérőszámra (a terv `status` parancsa megtagadja, megnevezve az okot).
- **AC-4 (negatív):** A terv minden `base-N` és `qwen3` futásra előírja a kikapcsolt kinyerési gyorsítótárat
  (`extraction_cache=off`), `temperature=0`, seed 42; ha a `run.json` ettől eltér, a futás érvénytelen.
- **AC-5 (negatív):** Egyszerre csak egy valódi-modelles futás megy: a terv a `RunLock`-ot (T-29) használja; egy
  második indítás `AlreadyRunning`.
- **AC-6:** `status` megmutatja: melyik rész kész, melyik hiányzik, mennyi a hátralévő becsült idő.
- **AC-7 (kézi, valódi modell):** A futások lefutnak. Parancsok: `uv run poe eval --run base-1 --categories A,B`
  stb. (részenként), `uv run poe eval --run qwen3 ...` (a modell cseréje az `ollama-init` felülírható digestjével,
  T-28), `uv run poe eval-retrieval`. A három alapfutás és a qwen3 futás eredménye
  a `eval/results/<run>/`-ban van, a jelentések a T-41 formátumában.
- **AC-8 (kézi):** A `docs/measurements/eval-f4.md` tartalmazza: a három alapfutás értékeit és a kérdésenkénti
  egyezést; a qwen3-összevetést kategóriánként (regresszió jelzéssel); a visszakeresési táblát a félretett
  fél alapján; a hardverprofilt, a digesteket, a seedet; és az őszinte ítéletet a hit@3 ≥ 80%-os
  célról a 75,6%-os hit@5-alapvonal mellett (STATUS Q48).
- **AC-9 (negatív):** Az eredmény alapján sem a fúziós súlyok, sem a `tau_low`, sem egy teszt vagy validátor nem
  módosul ebben a kártyában; ha egy eredmény hibát mutat, az új kártya, ADR-módosítás vagy a README
  korlátai-fejezetének tétele lesz, nem ennek a kártyának a javítása (PRINCIPLES 8).
- **AC-10 (kézi):** Minden futás előtt kiírja a becsült időt, és a megszakított futás folytatódik (STATUS Q89);
  a naplóban szerepel a tényleges idő is.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/evaluation/test_plan.py` | sorrend; részek; becsült idők | mock |
| AC-2 | `tests/evaluation/test_plan.py` | 170 perc; tartalék; éjszakai felosztás | mock |
| AC-3 | `tests/evaluation/test_plan.py` | orákulum nélkül; 99%-os orákulummal | mock |
| AC-4 | `tests/evaluation/test_plan.py` | rossz `run.json` érvénytelen | mock |
| AC-5 | `tests/evaluation/test_plan.py` | zár | mock |
| AC-6 | `tests/evaluation/test_plan.py` | státusz részleges futásnál | mock |
| AC-7 | – | a parancsok futtatása | valódi modell, kézi |
| AC-8 | – | a jelentés elkészítése | kézi |
| AC-9 | `tests/evaluation/test_plan.py` | a `Settings.rag` változatlan a plan után | mock |
| AC-10 | – | időnapló | kézi |

## Megjegyzések az implementálónak

- A kézi futások közben egyszerre csak egy valódi modellt használó folyamat fusson (CLAUDE.md); mérés közben
  más nehéz program ne fusson (ADR-012).
- A futásonkénti `run.json` a T-29 hardverprofilját tartalmazza; ha a profil megváltozik a részek között, a
  folytatás megáll (T-40 AC-7).
- A `docs/measurements/eval-f4.md` a README (T-48) funkcionális eredményfejezetének forrása.

## Pontosítás a T-40-ből (STATUS Q140)

- Az értékelő stack `EXTRACTION_CACHE=off` beállítással indul (a kinyerési gyorsítótár szerverbeállítás, a kliens nem
  látja); a futtató a saját beállítását a `run.json`-ba írja, a futtatási napló a stack indító parancsát is rögzíti.
- Az E2 („ezen a héten csütörtök”) csak hétfőtől szerdáig futtatható; a futás napját ehhez kell választani.
- Az E kategória egy részben vagy minden része ugyanazon a napon fusson, különben a várt nap ellenőrzése „nincs adat”
  (T-41, STATUS Q142).
- Az első alapfutás jelentése `--first-measurement`-tel készül, a 2. és 3. futásé `--baseline-run base-1`-gyel; a
  mock- és orákulum-futás nem kerül commitba az `eval/results/` alá.

## Napló

- 2026-12-15, vezénylő (solo; S kártya, Q101), a kód, `implemented`:
  - **Mi készült.** `evaluation/plan.py` (`plan_runs`, `total_minutes`, `with_reserve`, `schedule`, `run_problems`,
    `run_state`, `oracle_gate`, `next_command`, `render_plan`, `render_status`), `evaluation/cli.py`: `eval plan` és
    `eval status [--results-dir D]`; `tests/evaluation/test_plan.py` (10 teszt); a `CLAUDE.md` parancssora.
  - **AC-lefedés:** AC-1 sorrend, részek, 6/7/13/6/9 perc, qwen3 35 perc; AC-2 158 perc, 190 tartalékkal, ablakokra
    osztás és a túl hosszú rész elutasítása; AC-3 a kapu orákulum nélkül zárva, a valódi `OracleClient` futása a
    valódi kérdésekre és goldra megnyitja, egy elrontott orákulum-eredmény bezárja és megnevezi a mérőszámot;
    AC-4 a bekapcsolt gyorsítótár, a más seed és a szennyezés érvénytelen; AC-5 a zárat tartó másik futás mellett
    a rész nem indul (`EXIT_STOPPED`); AC-6 a részleges futás állása; AC-9 a `Settings.rag` változatlan.
  - **Eltérések.** (1) A qwen3-futás **35 perc** (DESIGN 15.4 és AC-2), nem 38 (AC-1): a kártya két helyen mást
    mond, a 158 perces összeg a 35-tel jön ki; a tesztterv 170 perce is ellentmond az AC-2-nek. (2) Az orákulum-futás
    háttere `oracle` (szerver nélkül), nem `mock`: a T-40 így adja a gold válaszait. (3) A kapu minden **mért arányt**
    nézi (átlag és összeg nem 100%-os mérőszám); ami orákulumon nem mérhető, nem számít.
  - **Ma éjjel (Q164, Q165):** az orákulum és a három alapfutás `[A,B]`, `[E]`, `[F]` része, idő esetén a qwen3-é; a
    `[C]` és `[D]` szerdán, a vak második címkézés után. Az eval rögzített munkapéldányból fut, hogy a kód (a
    hardverprofil `src_tree`-je) a szerdai részekig ne változzon.

- 2026-12-16, vezénylő, a futások és a jelentések, `done`:
  - **Futások (AC-7).** Az orákulum (az új C és D golddal is, minden arány 100%), a `base-1`–`base-3` és a `qwen3`
    mind a 16 kérdése: az `[A,B]`, `[E]`, `[F]` rész 00:24–01:34, a `[C]` és `[D]` rész 18:16–19:05 (Q185), a
    rögzített `src`-fával (`8972b041`), taint nélkül. A `poe eval-retrieval` a félretett félen.
  - **Jelentések (AC-8).** `eval/results/base/report.md` (`--first-measurement`), `eval/results/qwen3-ablacio/report.md`
    (`--baseline-run base-1`), `eval/results/retrieval/report.md`; az értelmezés a `docs/measurements/eval-f4.md`.
    A három alapfutás mind a 153 ellenőrzésben egyezik. A hit@3 ≥ 80%-os cél nem igazolt (73,3% a félretett félen,
    3/4 az A kérdéseken, mindkét intervallum tartalmazza a 80%-ot). A qwen3 ítélete regresszió, egy intervallum sem
    válik szét.
  - **Egy változás a kódban, teszttel előbb:** a jelentés korlát-szövege eddig azt mondta, hogy vak második
    címkézés nincs. Most a C és D gold két címkéző közös része (Q182–Q184), a többi egy szerzőé
    (`test_the_limits_say_which_gold_was_labelled_twice`). Mérőszám, küszöb, súly nem változott (AC-9).
  - **Leggyengébb pont:** az E kategória három értéke a mérőeszköz hibája. A kliens a választ a jóváhagyási
    szünetnél veszi fel, a válasz viszont utána készül (E1). Jelölt nélkül a gráf terv szerint nem áll meg
    jóváhagyásnál, a mérőszám mégis szünetet vár (E2 kapu). A „felesleges kérdés” a jelölt hiányzó készségeihez
    mér, jelölt nélkül ilyen nincs (E2). Az orákulum ezt nem láthatta, mert a kaput a goldból állítja be, nem a gráf
    útvonalából. A javítás: a válasz felvétele a jóváhagyás után; jelölt nélkül a kapu „nincs szünet és az outbox
    nem nő”; a kérdések összevetése a kötelező készségekkel; és egy orákulum-teszt, amely a gold útvonalát a DESIGN
    4.1 folyamatával veti össze. A döntés a felhasználóé (STATUS Q190).
