# T-54 – Az emberi mintalap külön fájlba kerül a jelentés mellé

| Mező | Érték |
|---|---|
| Fázis | F5 (a T-52 újramérésének maradéka, STATUS Q201) |
| Szelet | leadás előtti javítás |
| Méret | S |
| Típus | solo (a vezénylő csinálja, teszttel előbb) |
| Függ ettől | T-41, T-52 |
| Állapot | done |
| Ág | `fix/t-54-mintalap` |
| Design-hivatkozás | `docs/DESIGN.md` § 15.2, 15.3; T-41 AC-11; STATUS Q7, Q201 |

## A gond

A T-52 utáni újramérés jelentése (`eval/results/t52-base/report.md`, három futás) 540 009 bájt lett. Ez a
pre-commit `check-added-large-files` 500 KB-os korlátja fölött van, ezért a jelentés nem került a repóba. A
méret 90%-a (484 KB) a kitöltetlen emberi mintalap: futásonként és válaszonként egy blokk.

A korlátot nem lazítjuk (CLAUDE.md „Never”). A felhasználó döntése (Q201): a mintalap külön fájlba kerül.

## A megoldás

- **A jelentés-készítő** (`build_report`) a mintalap helyén csak egy rövid szakaszt ír. Ez kimondja, hogy a
  hűség és a nyelv emberi pontozást igényel, és hivatkozik a mintalap fájljára.
- **A mintalap új függvény:** `build_sample_sheet`. A jelentéshez hasonlóan elutasítja a „NEM mérés”
  futást.
- **Az `eval report` parancs** mindkét fájlt kiírja: `report.md` és mellette `mintalap.md`. Ha a jelentést
  elutasítja, egyiket sem.

**A meglévő jelentések:** a T-52 utáni kettő újragenerálva (`t52-base`, `t52-qwen3-ablacio`). A korábbiak
(T-44, T-51) maradnak, ahogy készültek. Ezeket a mai kód újragenerálva más számokkal írná le: a T-44 E-értékei
például a régi mérővel készültek. A jelentés a mérés idejének lenyomata.

## Elfogadási kritériumok

- **AC-1:** A jelentés nem tartalmazza a mintalapot, de kimondja, hogy emberi pontozás kell, és hivatkozik a
  `mintalap.md`-re (`test_t54_the_report_points_to_the_sheet_and_does_not_hold_it`).
- **AC-2:** A mintalap tartalma ugyanaz, mint eddig: a válaszok, a hivatkozott tények, a két vakfolt és a
  kitöltendő sor. A T-41 AC-11 tesztje változatlan állításokkal, a mintalap szövegén fut. A mintalap fejléce a
  jelentésmappát, a blokkok a futást és a kérdést nevezik meg (`test_t54_the_sheet_names_its_run_set_and_its_runs`).
- **AC-3:** „NEM mérés” futásra nincs mintalap (`test_t54_a_no_measurement_gets_no_sheet`). Az elutasított
  parancs egyik fájlt sem írja ki; a sikeres mindkettőt (a két parancs-teszt új állításai).
- **AC-4:** A `t52-base` jelentése a korlát alatt van, és a repóba kerül. A számok része ugyanaz, mint az
  együtt írt jelentésé.
- **AC-5:** A teljes `poe check` zöld.

## Napló

- 2026-12-17 07:55, vezénylő (a felhasználó döntése: Q201, „a te javaslatod”):
  - **Teszt előbb:** a tesztfájl a javítás előtt már a gyűjtésnél bukott (hiányzó `build_sample_sheet` és
    `SHEET_FILE`). A javítás után az értékelés 582 tesztje zöld.
  - **AC-4, a `t52-base` újragenerálva:**
    - **A méretek:** a jelentés 56 157 bájt, a mintalap 484 056 bájt, mindkettő a 500 KB (512 000 bájt) alatt.
    - **Az összevetés** a régi, együtt írt jelentéssel (a vezénylő munkamappájában volt): a mintalap előtti rész
      betűre azonos. Egy sor tér el, a korlátok közt: „(lásd a mintalapot: `mintalap.md`)”. A mintalap blokkjai
      is azonosak.
    - **A `t52-qwen3-ablacio` ugyanígy:** a jelentés 28 036, a mintalap 142 160 bájt; a számok része azonos.
  - **AC-5:** a teljes `poe check` zöld (10818 passed, 35 deselected, 537 s; ruff, formázás 611 fájl, mypy
    387 fájl).
  - **Leggyengébb pont:** a három futás mintalapja 484 KB, a korlát 95%-a. Negyedik futás vagy hosszabb
    válaszok esetén a mintalap maga lépné át a korlátot. A javítás akkor: futásonként egy mintalap
    (`mintalap-<futás>.md`). Most nem kell, mert a T-44 terve három alapfutással számol.
