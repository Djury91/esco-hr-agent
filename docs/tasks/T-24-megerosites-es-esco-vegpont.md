# T-24 – Készség-megerősítés végpont, `esco_lookup` és `/v1/esco`

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-18, T-22, T-23 |
| Állapot | new |
| Ág | `feat/cs-09-futtatas-es-megerosites` |
| Design-hivatkozás | `docs/DESIGN.md` § 7 (`esco_lookup`), 11.1, 11.3 (A végpont szerződése), 13 (422); STATUS Q44 |

## Cél

A felhasználó kötegben menti a készség-megerősítéseit; a kód LLM nélkül újraszámolja a lefedettséget, és
a friss listát adja. Az ESCO-hivatkozásokat egy katalógus-végpont oldja fel.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/api/confirmations.py` (a két végpont: mentés és maszkolt CV), `api/routes_esco.py`, `api/schemas.py`,
  `api/cv_store.py` (`merge_confirmations`), `api/app.py` (a routerek bekötése)
- `src/esco_hr_agent/domain.py` és `graph/nodes/assess.py` (`CandidateAssessment.occupation_uri`, AC-15),
  `graph/nodes/select.py` (`occupation_ref` nyilvános lesz; az ESCO-linket az új `esco/links.py` adja)
- `src/esco_hr_agent/tools/esco_lookup.py`, `tools/registry.py`, `esco/links.py`
- `pyproject.toml`, `uv.lock`: a `langchain-core` közvetlen függőség (a kód már most is importálja, eddig csak a
  `langgraph` hozta magával); a zárolt verzió (1.9.4) nem változik
- `tests/api/test_confirmations.py`, `tests/api/test_esco_endpoint.py`, `tests/unit/test_esco_lookup.py`,
  `tests/tools/test_registry.py`; az AC-15 és az AC-16 egységtesztje a meglévő `assess`- és `cv_store`-tesztfájlba kerül

Nem része a kártyának:

- A megerősítési táblázat felülete (T-27). Az ember nélküli kliensek (T-40, T-45) csak ezt a végpontot
  hívják.

## Elfogadási kritériumok

- **AC-1:** `PUT /v1/sessions/{id}/confirmations` törzse: `occupation_uri` és `items` (`cv_id`, `skill_uri`,
  `decision`: `has` / `has_not`, `line`). A válasz a frissített jelöltlista: CV-nként a `rows`, a `gap`, és a
  `comparison` (vagy `None`). Alakja: `occupation_uri`, `candidates` (a T-23 `CandidateView`-ja), `comparison` (a T-23
  `ComparisonRowView` listája vagy `None`), `warnings` (AC-6). A listában azok a CV-k vannak, feltöltési sorrendben,
  amelyeknek ehhez a foglalkozáshoz van értékelésük.
- **AC-2 (negatív):** A kód ellenőrzi, hogy a készség a foglalkozásé (kötelező vagy opcionális), a `cv_id` a
  munkamenethez tartozik, és `has` esetén a megadott `line` létezik a maszkolt CV-ben. **Egyetlen hibás
  elem az egész köteget 422-vel utasítja vissza, és egyetlen elem sem mentődik.** A `detail` minden hibás elemet felsorol
  `{"loc": ["items", <sorszám>, <mező>], "type": <kód>}` alakban, a beküldött érték nélkül. Kódok: `unknown_cv` (idegen és
  nem létező egyformán), `not_assessed` (AC-15), `foreign_skill`, `line_required` (`has` sor nélkül), `unknown_line`
  (`has_not` mellé is, ha adtak meg sort), `duplicate` (ugyanaz a CV és készség kétszer a kötegben, `loc`: `skill_uri`).
  Üres `items`, ismeretlen mező, hibás típus (`"3"`, `true` sorszámnak): 422.
- **AC-3:** Az újraszámítás **nem hív LLM-et** (a mock hívásnaplója 0 új hívást mutat), a mentett
  `CandidateAssessment`-ből és a megerősítésekből számol (T-18 `build_rows` és `gap_of_rows(…, complete=fully_read(assessment))`).
- **AC-4:** A döntések a munkamenetben maradnak (`cv_id` + foglalkozás + készség kulccsal), a következő
  futás a `request.confirmations`-ben megkapja őket; ugyanazon kulcs újabb döntése felülír. A válasz mindig az említésekből és
  az **összes** eddigi döntésből számol, nem a mentett `rows`-ból: egy közben futó illesztés régi sorai nem írhatnak felül döntést.
- **AC-5:** „Később” (nincs döntés) elemet a végpont nem fogad (a kliens csak `has`/`has_not` elemet küld; a
  döntetlen sor marad `pending`).
- **AC-6:** Az injekciógyanús sor megadható `has` mellé, de a válasz `warnings` listája az elemhez
  `{"cv_id", "skill_uri", "warning": "injection_suspect"}` jelzést ad (a felület figyelmeztetést mutat; DESIGN 11.3).
- **AC-7:** Ha egy jelöltnél nincs több függő kötelező sor, a válasz `gap.essential_coverage` értéke szám
  (3 tizedes), kivéve a félig olvasott CV-t: ott minden döntés után is `None` (STATUS Q103). Ha minden jelöltnél van szám, és legalább kettő
  jelölt van, a `comparison` kitöltött; különben `None`.
- **AC-8:** Ismeretlen `occupation_uri`, a munkamenet foglalkozásától eltérő URI, vagy még nincs választott foglalkozás: 422,
  egyformán (`loc`: `["occupation_uri"]`, `type`: `other_occupation`); ismeretlen munkamenet: 404.
- **AC-9:** `tools/esco_lookup.py`: `esco_lookup(uri, catalogue)` a T-02 `Occupation`/`Skill` rekordját adja; ismeretlen URI
  `UnknownUri`.
- **AC-10:** `GET /v1/esco/{kind}?uri=` a rekordot adja JSON-ban (címkék, leírás, kötelező/opcionális
  készségek, `lang_fallback`, a rekord ESCO-linkje); `kind` csak `occupation` vagy `skill`. Mezők: `uri`, `kind`, `label`,
  `display_lang`, `preferred_label` (`hu`, `en`), `alt_labels` (`hu`, `en`), `description` (`hu`, `en`), `lang_fallback`,
  `esco_link`; foglalkozásnál `isco_code`, `essential_skills`, `optional_skills` (elemenként `uri`, `label`, `lang`);
  készségnél `skill_type`, `reuse_level`. A link: `https://esco.ec.europa.eu/hu/classification/{kind}?uri={uri}`
  (2026-12-14-én mindkét fajtára 200).
- **AC-11 (negatív):** Ismeretlen URI 404; hibás `kind` 422; a `kind` és az URI fajtája nem egyezik 404.
- **AC-12:** A nem-hu megnevezés jelölése: ha a magyar név hiányzik, a válasz `display_lang: "en"`.
- **AC-13:** `GET /v1/sessions/{id}/cvs/{cv_id}/masked` a maszkolt, számozott CV-t adja (`cv_id`, `alias`, `lines`:
  `{"number", "text"}` elemek sorrendben, `injection_lines`, `header_lines`), `Cache-Control: no-store` fejléccel; amelyik CV-t
  a bemeneti védelem elutasítaná, arra 422 (`loc`: `["cv_id"]`, `type`: `unreadable_cv`). Nincs benne nyers személyes adat nélkül; idegen `cv_id` 404 (ez a
  végpont a DESIGN 11.1 táblázatában nincs; a 11.3 „mellette látszik a teljes, maszkolt, számozott CV”
  követelménye hozza).
- **AC-14:** `langchain_tools(deps)` LangChain-eszközként is megadja a kész eszközöket (DESIGN 7): `search_esco`,
  `esco_lookup`, `skill_gap`, `compare_candidates`; mindegyiknek van neve, leírása és Pydantic bemeneti sémája, és
  `invoke` ugyanazt adja, mint a függvény (a `search_esco` aszinkron, ezért ott `ainvoke`). A csomópontok továbbra is a függvényeket hívják (ADR-002). A T-33 és
  a T-34 a saját eszközeivel bővíti.
- **AC-15 (negatív):** Az értékelés tudja, melyik foglalkozáshoz készült: `CandidateAssessment.occupation_uri` (`None`, ha
  foglalkozás nélkül futott vagy régi mentésből jött), amelyet az `assess_candidate` minden ágon kitölt. A végpont csak a
  kért foglalkozáshoz készült értékelésből számol. Ha a munkamenet foglalkozása közben megváltozott, és az új foglalkozáshoz
  még nem volt illesztés, a válasz 422 `not_assessed`, nem pedig „nem találtam rá bizonyítékot” sorok. A korábbi
  foglalkozásra adott döntések megmaradnak, és visszaváltás után újra érvényesek.
- **AC-16 (negatív):** Két egyszerre érkező mentés közül egyik döntése sem veszik el: a beolvasztás a tárban, egy zár alatt
  történik (`CvStore.merge_confirmations(session_id, items) -> Session`, kulcs: `cv_id` + `occupation_uri` + `skill_uri`).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/api/test_confirmations.py` | cv_match futás után mentés; válasz alakja | mock |
| AC-2 | `tests/api/test_confirmations.py` | idegen készség; idegen `cv_id`; nem létező sor; vegyes köteg → semmi sem mentődik | mock |
| AC-3 | `tests/api/test_confirmations.py` | a mock-hívások száma nem nő | mock |
| AC-4 | `tests/api/test_confirmations.py` | új futás megkapja; felülírás | mock |
| AC-5 | `tests/api/test_confirmations.py` | `decision="later"` 422 | mock |
| AC-6 | `tests/api/test_confirmations.py` | injekciós sor + figyelmeztetés | mock |
| AC-7 | `tests/api/test_confirmations.py` | lefedettség és összehasonlítás három állapota | mock |
| AC-8 | `tests/api/test_confirmations.py` | idegen foglalkozás; 404 | mock |
| AC-9 | `tests/unit/test_esco_lookup.py` | rekord; ismeretlen | mock |
| AC-10 | `tests/api/test_esco_endpoint.py` | mindkét fajta | mock |
| AC-11 | `tests/api/test_esco_endpoint.py` | 404, 422 | mock |
| AC-12 | `tests/api/test_esco_endpoint.py` | angol tartalék | mock |
| AC-13 | `tests/api/test_confirmations.py` | maszkolt CV; nyers adat nincs; idegen `cv_id` | mock |
| AC-14 | `tests/tools/test_registry.py` | nevek, sémák; egy `invoke` (`ainvoke`) eszközönként | mock |
| AC-15 | `tests/api/test_confirmations.py`, az `assess` tesztfájlja | foglalkozásváltás illesztés nélkül, majd illesztéssel; visszaváltás; a mező minden státusznál | mock |
| AC-16 | `tests/api/test_confirmations.py`, a `cv_store` tesztfájlja | párhuzamos mentések; felülírás kulcs szerint | mock |

## Megjegyzések az implementálónak

- Pontosítás: a DESIGN nem mondja meg, honnan veszi az API a mentett értékeléseket az újraszámításhoz; a T-23
  a munkamenetben tárolja a legutóbbi `CandidateAssessment`-et CV-nként.
- A `skill_gap` és a `compare_candidates` a T-18-ból jön; ez a kártya csak a sorokat frissíti (a T-18
  sor-építő függvényét a megerősítésekkel újrahívva). **Veszély** (2026-12-14, a kód olvasásakor): az említéseket a
  `normalise_mentions` csak az adott foglalkozás készségei között keresi, ezért egy másik foglalkozás sorai nem számolhatók
  belőlük; a munkamenet foglalkozását viszont minden futás átírhatja (AC-15). A `build_rows` a más CV-re vagy más foglalkozásra szóló döntést
  szándékosan figyelmen kívül hagyja, és az idegen készségre adott `has_not` hatástalan: ezeket a végpont nézze meg előbb, a
  teljes kötegre (AC-2, 422). A `has` sorát és készségét a `build_rows` ellenőrzi (`InvalidConfirmation`).
- A megerősítés kulcsa `(cv_id, occupation_uri, skill_uri)`; a döntés a `line`-t is tárolja
  (a bizonyító sor).
- A T-22-ből: a `/masked` végpont őre az `owned_cv` (404 idegen `cv_id`-ra), a megerősítéseket a `store.set_confirmations` menti (a teljes listát cseréli, blokkol: `asyncio.to_thread`), a maszkolt CV-t a
  `graph/nodes/guard.py` `masked_cv_or_none` függvénye adja, ugyanazt a szöveget, amelyet a modell kapott.
- A végpontok kész részei a T-22-ből és a T-23-ból: `LiveSession`, `ReadyDeps` (503), `read_body` (413), `errors.problems`, a nézetek
  (`CandidateView`, `ComparisonRowView`), a tesztekhez az `api_rig.py` és a `run_rig.py` (`scripted`, `serving`, `send`).
  A maszkolás, a katalógus és a tár hívásai blokkolnak: `asyncio.to_thread`. Megerősítés közben modellhívás nincs.
- A kérés és a napló: a végpont sem a beküldött értékeket, sem a munkamenet azonosítóját nem írja naplóba vagy hibaüzenetbe.

## Napló

- (üres)
