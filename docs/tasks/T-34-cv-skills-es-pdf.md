# T-34 – `cv_skills` útvonal és PDF-feltöltés

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 2. szelet (interjú és jóváhagyás) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-19, T-21, T-22 |
| Állapot | implemented |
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

## Pontosítások (2026-12-15, a kész kódhoz igazítva)

Az alábbiak felülírják a fenti AC-k érintett részeit.

- **Sorrend (Q122):** a kártya a 13. csomagban készül, a T-33 gráf-lépése után, a T-33 API-lépése előtt. Ezért a `features` itt `cv_skills`-szel bővül, az `interview_prep` a T-33 B lépésében kerül
  bele; az AC-9 „mind a négy” része ott teljesül.
- **`cv_skills` a gráfban:** a `plan` elágazásának céllistájába az `assess_candidate` is bekerül (`graph/build.py`). CV nélkül a `plan.subtasks` és a nyomkövetés egyezzen (csak „válasz”). Az
  `interview_prep` és a `cv_match` útvonala nem változhat.
- **A válasz** sablonból készül, jelöltenként egy szakasz: készség neve, a CV-sor száma, az ESCO-link, „javaslat” felirat; angol nevű készségnél az „angol megnevezés” jelzés. Egy említésnél az első
  (legjobb) jelölt a javaslat; ugyanaz a készség több sorból egyszer szerepel, minden sorszámmal. Az `insufficient` említések külön listában. Félig olvasott és olvashatatlan CV-nél ugyanazok a mondatok, mint a
  `cv_match`-nél (`graph/messages.py`, `graph/render.py`). A „hiányzik” szó tiltott, a hangnem tegező. Hivatkozás csak a katalógusban létező URI-ra.
- **Az API-ban:** a `CandidateView` kap egy `suggested` listát (`uri`, `label`, `lang`, `lines`, `exact`), amely csak `cv_skills` futásnál kitöltött, és egy `unmatched` listát (`text`, `line`); ebből rajzol a
  T-36. Az említés szövege (`text`) a maszkolt CV-ből való. A `rows` és a `gap` ilyenkor üres marad.
- **PDF-feltöltés:** `multipart/form-data`, egyetlen `file` mező, vagy `application/pdf` törzs. A PDF korlátja 2 MB, a többi törzsé 1 MB marad; a korlát olvasás közben él (`read_body` mintájára), nem utólag. A
  típust a tartalom dönti el (`%PDF-`), nem a fájlnév és nem a fejléc. A fájlnév sehova nem kerül (személynév lehet benne): sem a naplóba, sem a válaszba.
- **A kinyerés munkaszálon fut**, és védett a „PDF-bomba” ellen: a kicsomagolt szöveg legfeljebb `max_cv_chars` többszöröse (konstans, indoklással), és időkorlátja is van. A `pypdf` bármely kivétele
  `UnreadableDocument("corrupt")` lesz, a kivétel szövege nélkül. A 7.3-as `pypdf` korlátait a telepített csomagban ellenőrizd.
- **Oldaltörés és sorok:** a kinyert szöveg ugyanazon a normalizáláson megy át, mint a beillesztett (a CV-sorok számozása erre épül); az `ő` és `ű` külön ékezettel írt alakja is.
- **Teszt-PDF-ek:** a tesztben készülnek, ha lehet, új függőség nélkül (kézi PDF-bájtok, a titkosítás a `pypdf` írójával).

## Napló

- 2026-12-15, implementáló (solo, a 13. csomag 2. lépése): **kész, `implemented`.** Tesztek: `tests/tools/test_cv_text.py` (46: AC-1, AC-2, AC-9 az eszköz, AC-10 a metaadat, PDF-bomba, idő),
  `tests/api/test_pdf_upload.py` (39: AC-3, AC-10), `tests/graph/test_cv_skills_e2e.py` (37: AC-4–AC-9, AC-10 a gráfon át, a `CandidateView`); a PDF-eket a `tests/support/pdf.py` írja kézi bájtokból
  (a titkosítás a `pypdf` írójával, új függőség nincs). Parancsok: `uv run pytest tests/graph tests/api tests/tools` → `2205 passed in 201.48s`; `ruff check --no-cache .` → `All checks passed!`;
  `ruff format --check .` → `424 files already formatted`; `mypy` → `Success: no issues found in 245 source files`. A teljes `poe check`-et az orchestrator futtatja.
  Döntések: (1) `extract_cv_text(data, *, max_cv_chars)`: **nincs `filename` paraméter**, mert a típust a tartalom (`%PDF-`) dönti el, a fájlnév sehova nem kerül; a `read_cv_text` munkaszálon fut, időkorláttal
  (10 s, az oldalak között is ellenőrzi). (2) A `pypdf` **szigorú módban** fut (`strict=True`): a toleráns olvasó egy hiányzó oldalobjektumot szó nélkül kihagy, és fél szöveget adna, ami a „soha nem részleges szöveg”
  szabályt sérti. (3) Bármely `pypdf`-kivétel `UnreadableDocument("corrupt")`, `from None`-nal, a kivétel szövege nélkül; a nulla oldalas fájl is `corrupt`, nem `image_only`. (4) A „PDF-bomba” ellen a
  `pypdf` kicsomagolási korlátja 8 MiB/folyam (az alap 75 MB; `apply_configuration`, a szálra szűkítve), a kinyert szöveg legfeljebb `max_cv_chars × 10` (a guard `RAW_FACTOR`-a: ennél hosszabb nyers CV-t a guard úgyis
  elutasít), és időkorlát. (5) `ő`/`ű`: NFC és a szóköz nélküli `o˝`/`u˝` (U+02DD) átírása; a lapok `\n`-nel fűződnek. (6) Feltöltés: `multipart/form-data` (egyetlen `file` mező, a Starlette
  parsere, `max_files=1`, `max_fields=0`, a fájl a memóriában marad, nem lesz belőle ideiglenes fájl) vagy `application/pdf` törzs; a korlát olvasás közben él (`_limited_chunks`), PDF 2 MB, a többi 1 MB, 413-mal;
  a `text/plain` és a JSON útja változatlan. (7) A válasz sablon, jelöltenként egy szakasz: javaslatok (a legjobb jelölt, egy készség egyszer az összes sorszámával, „(angol megnevezés)” jelzéssel, „javaslat”
  felirattal), az „egyeztetés nélküli” lista a maszkolt CV-sorral; félig olvasott CV-nél a `cv_match` mondata a „lefedettség” tag nélkül (`skills_half_read_note`), olvashatatlan és hibás CV-nél ugyanaz a
  mondat, mint a `cv_match`-nél. (8) A `CandidateView` `suggested` és `unmatched` listája csak akkor kitöltött, ha `occupation_uri is None` (a `cv_skills` futás ismérve); a `cv_match` jelöltjénél üres.
  (9) `extract_cv_text` mint `langchain_tools` eszköz: bemenete `content_base64`. (10) A `FEATURES` `cv_skills`-szel bővült, ezért két meglévő teszt (`test_ready.py`, `test_app_startup.py`) várt értéke egy
  elemmel nőtt; az `interview_prep` a T-33 B lépésében kerül be (Q122).
  Mutáció: 52 szándékos hiba (méret-, oldal-, szövegkorlát, titkosítás, szigorúság, idő, szál, NFC, a ő/ű átírás, a típus a tartalomból, a 413-korlátok, a mezőnév, a szóró fájl, az oldalszám, a javaslat
  sorrendje, a `exact` jelző, a sorszámok egyesítése, az ismeretlen URI, az angol jelzés, az injekciós sor, az állapot, a hangnem, a „hiányzik”, a gráf-él, a `FEATURES`, az eszköz, a nézet); 46 elbukott, 6
  túlélte: a nulla oldalas PDF, az `exact` jelző megőrzése, az `insufficient` jelölt-listával, az egyeztetés nélküliek sorrendje (mind a négyhez új teszt készült, és újrafuttatva elbukik), valamint a
  `max_files=1` és `max_fields=0` (ekvivalens: a `_form_file` ellenőrzése úgyis 422-t ad, ezek csak korábban állítják meg az olvasást).
  Leggyengébb pont: a szigorú `pypdf`-mód valódi, enyhén szabálytalan PDF-et is `corrupt`-nak mondhat (fail closed, de használhatatlan lehet); javítás: a demó-CV-k PDF-változatán (T-36/T-44) mérni, és ha
  kell, oldalanként, hibatűréssel olvasni, de csak ha az oldalszám egyezik a `/Count`-tal.
- 2026-12-15, vezénylő, átnézés: a kód és a tesztek rendben, az eltéréseket elfogadtam (nincs `filename` paraméter, szigorú olvasó, a túl hosszú kicsomagolás és az időtúllépés is `too_large`,
  a `suggested` és az `unmatched` csak `cv_skills` futásnál). Az említés szövege a CV saját sora, kód másolja (`ExtractedMention`), tehát maszkolt. Nyitva maradt, helyükkel:
  (1) A szigorú `pypdf` valódi, kissé hibás PDF-et `corrupt`-ként utasíthat el; eddig csak kézzel írt PDF-eken futott. Hely: a próbaablak (Q121), valódi szövegszerkesztőből mentett PDF-ekkel; ha
  ott bukik, oldalanként olvasás a tűrő olvasóval, és csak akkor fogadjuk el, ha a beolvasott oldalak száma egyezik a `/Count`-tal. (2) A munkaszál nem állítható le: az időkorlát az oldalak között
  él, egy oldal szövegét a 8 MB-os folyamkorlát határolja. Sok egyszerre érkező PDF a közös szálkészletet foglalhatja. Hely: a T-46 terhelési próba; ha ott látszik, egy egyszerre-olvasási korlát.
  (3) Az API `CandidateView.suggested` listája nincs a katalógusra szűrve, csak a válasz szövege; a találatok a katalógusból épült indexből jönnek, ma nem térhetnek el. Hely: a T-33 B lépése
  (ott úgyis változik a `schemas.py`). (4) A `deps.read_body` és a `routes_cv._limited_chunks` ugyanazt a korlátot kezeli kétszer; a T-33 B lépésében a `read_body` kap egy `limit` paramétert.
- 2026-12-15, vezénylő: `uv run poe check`: ruff és formázás tiszta (424 fájl), mypy „no issues found in 245 source files”, „8503 passed, 24 deselected in 393.56s”.
- 2026-12-15, vezénylő, a 13. csomag átnézése után (F3, Q133): az `asyncio.wait_for` a `to_thread`-ben futó pypdf-kinyerést nem állítja le, a kérés 422-t kap, de a szál az oldal végéig dolgozik (a határidőt oldalanként nézi). Egy felhasználós prototípusban marad; a T-48 korlátai közé került. Ha kell: külön folyamat kemény leállítással, vagy kisebb (1–2 MB) folyamkorlát.
