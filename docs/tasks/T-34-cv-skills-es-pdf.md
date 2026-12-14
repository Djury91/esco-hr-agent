# T-34 – `cv_skills` útvonal és PDF-feltöltés

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 2. szelet (interjú és jóváhagyás) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-19, T-21, T-22 |
| Állapot | new |
| Ág | `feat/t-34-cv-skills-es-pdf` |
| Design-hivatkozás | `docs/DESIGN.md` § 4.3 (`cv_skills`), 7 (`extract_cv_text`), 9.1, 11.1, 11.3 (utolsó bekezdés), 13, 19.1 (OCR kimarad); ADR-013 |

## Cél

A `cv_skills` (UC2) útvonal végigfut a teljes katalógusban keresve, megerősítés és lefedettség nélkül; és a
PDF-ből is lehet CV-t feltölteni, olvashatatlan fájlnál őszinte hibával.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/tools/cv_text.py` (`extract_cv_text`), `tools/registry.py`, `api/routes_cv.py` (PDF-feltöltés), `api/cv_store.py`
- `src/esco_hr_agent/graph/build.py` (`features` + `cv_skills`), `graph/nodes/compose.py` (`cv_skills` szakasz)
- `pyproject.toml`, `uv.lock` (`api` csoport: `pypdf==7.3.*`)
- `tests/tools/test_cv_text.py`, `tests/graph/test_cv_skills_e2e.py`, `tests/api/test_pdf_upload.py`,
  `tests/fixtures/pdf/` (generált szintetikus PDF-ek)

Nem része a kártyának:

- OCR, szkennelt PDF (DESIGN 19.1). A `cv_match` (T-19).

## Elfogadási kritériumok

- **AC-1:** `extract_cv_text(data: bytes, filename) -> CvText(text, pages)`: szöveges PDF vagy szöveg. PDF-nél
  legfeljebb 2 MB és legfeljebb 5 oldal.
- **AC-2 (negatív):** `UnreadableDocument` (az `reason` mezőben: `encrypted`, `image_only`, `too_large`,
  `too_many_pages`, `corrupt`) jön: titkosított PDF; kép alapú (nincs kinyerhető szöveg); 2 MB fölötti; 5 oldalnál
  hosszabb; sérült fájl.
- **AC-3:** A `POST /v1/sessions/{id}/cvs` PDF-et is fogad (`multipart/form-data`); a válasz az oldalszámot
  tartalmazza; olvashatatlan fájlra 422 és a magyar ok („A fájl nem olvasható: kép alapú PDF, OCR nincs.”).
- **AC-4:** A `cv_skills` útvonal (`plan` → `assess_candidate` × N, `skills_only` módban → `compose_answer`):
  a kinyerés a **teljes katalógusban** keres (`filter_uris=None`, `tau_low` 0,851); nincs `select_occupation`,
  nincs foglalkozás, nincs `gap`, nincs lefedettség és nincs megerősítés.
- **AC-5:** A válasz CV-nként a javasolt ESCO-készségeket mutatja a bizonyító CV-sorral és az URI-val,
  „javaslat” felirattal; az `insufficient` említések az „egyeztetés nélküli” listában.
- **AC-6 (negatív):** A modell a `cv_skills`-nél sem ír összefoglalót (STATUS Q109): a `summary.v1` hívásszáma 0, a `build_facts` üres. A DESIGN 9.1
  szerint `2N + 1` alap hívás: `plan`, CV-nként kinyerés és folytatás.
- **AC-7 (negatív):** `cv_skills` CV nélkül → `needs_input`; N CV közül az egyik `llm_error` → a többi eredménye
  megvan.
- **AC-8:** Gyorsítótárból kiszolgált CV-nél a hívásszám 1 (`plan`) — a T-17 gyorsítótár hatása.
- **AC-9:** A `features` kiegészül `cv_skills`-szel; mind a négy szándék elérhető. Az `extract_cv_text` bekerül a
  `langchain_tools`-ba (T-24).
- **AC-10 (negatív, adatvédelem):** A PDF-ből kinyert szöveg nyersen a CV-tárba kerül, és csak a
  `guard_input`-on át jut a modellhez; a PDF metaadatai (szerző, cím) nem kerülnek a szövegbe.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/tools/test_cv_text.py` | szöveges PDF; szöveg | mock |
| AC-2 | `tests/tools/test_cv_text.py` | titkosított; kép; 2 MB+; 6 oldal; sérült | mock |
| AC-3 | `tests/api/test_pdf_upload.py` | sikeres; olvashatatlan 422 | mock |
| AC-4 | `tests/graph/test_cv_skills_e2e.py` | a keresés szűrő nélkül; `select_occupation` nem fut | mock |
| AC-5 | `tests/graph/test_cv_skills_e2e.py` | a válasz tartalma | mock |
| AC-6 | `tests/graph/test_cv_skills_e2e.py` | hívásszám 2N + 1, `summary.v1` nincs | mock |
| AC-7 | `tests/graph/test_cv_skills_e2e.py` | CV nélkül; egy hibás jelölt | mock |
| AC-8 | `tests/graph/test_cv_skills_e2e.py` | gyorsítótár | mock |
| AC-9 | `tests/graph/test_cv_skills_e2e.py` | mind a négy szándék elérhető | mock |
| AC-10 | `tests/tools/test_cv_text.py` | metaadat | mock |

Fixture: `tests/fixtures/pdf/` — a tesztben generált (pl. `reportlab`-szerű kis író vagy kézi PDF-bájtok;
új függőség a `dev` csoportban), szintetikus tartalommal; a titkosított és a kép alapú változat is.

## Megjegyzések az implementálónak

- A `pypdf` titkosított fájlkezelését és az oldalszám-API-t a 7.3-as telepített verzióban ellenőrizd. A
  PyMuPDF AGPL licenc miatt kimarad (DESIGN 18).
- A szintetikus PDF-et a teszt generálja, nagy bináris nem kerül a repóba (`*.pdf` git-ignorált).

- A T-19-ből: a `candidate_sends` a `cv_skills` útvonalra már jó, de a `build.py` `plan` elágazásának céllistájából az `assess_candidate` hiányzik; a csomópont `skills_only`
  módban üres `rows`-t és `None` `gap`-et ad. A `build_facts`-ot nem kell bővíteni (Q109).
- A T-22-ből: a feltöltés a `api/routes_cv.py`-ban van, ma csak `text/plain` és `application/json` jön át (más: 415), 1 MB törzskorláttal. A PDF-hez a 2 MB-os korlát külön, a tartalom típusa szerint járjon, a szövegé
  maradjon 1 MB. A `python-multipart` már telepítve van az `api` csoportban.

## Napló

- (üres)
