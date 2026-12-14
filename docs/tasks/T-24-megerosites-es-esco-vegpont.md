# T-24 – Készség-megerősítés végpont, `esco_lookup` és `/v1/esco`

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-18, T-22, T-23 |
| Állapot | new |
| Ág | `feat/t-24-megerosites-es-esco-vegpont` |
| Design-hivatkozás | `docs/DESIGN.md` § 7 (`esco_lookup`), 11.1, 11.3 (A végpont szerződése), 13 (422); STATUS Q44 |

## Cél

A felhasználó kötegben menti a készség-megerősítéseit; a kód LLM nélkül újraszámolja a lefedettséget, és
a friss listát adja. Az ESCO-hivatkozásokat egy katalógus-végpont oldja fel.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/api/confirmations.py`, `api/routes_esco.py`, `api/schemas.py`, `api/sessions.py`
  (megerősítések tárolása)
- `src/esco_hr_agent/tools/esco_lookup.py`, `tools/registry.py`
- `tests/api/test_confirmations.py`, `tests/api/test_esco_endpoint.py`, `tests/unit/test_esco_lookup.py`,
  `tests/tools/test_registry.py`

Nem része a kártyának:

- A megerősítési táblázat felülete (T-27). Az ember nélküli kliensek (T-40, T-45) csak ezt a végpontot
  hívják.

## Elfogadási kritériumok

- **AC-1:** `PUT /v1/sessions/{id}/confirmations` törzse: `occupation_uri` és `items` (`cv_id`, `skill_uri`,
  `decision`: `has` / `has_not`, `line`). A válasz a frissített jelöltlista: CV-nként a `rows`, a `gap`, és a
  `comparison` (vagy `None`).
- **AC-2 (negatív):** A kód ellenőrzi, hogy a készség a foglalkozásé (kötelező vagy opcionális), a `cv_id` a
  munkamenethez tartozik, és `has` esetén a megadott `line` létezik a maszkolt CV-ben. **Egyetlen hibás
  elem az egész köteget 422-vel utasítja vissza, és egyetlen elem sem mentődik.**
- **AC-3:** Az újraszámítás **nem hív LLM-et** (a mock hívásnaplója 0 új hívást mutat), a mentett
  `CandidateAssessment`-ből és a megerősítésekből számol (T-18 `build_rows` és `gap_of_rows(…, complete=fully_read(assessment))`).
- **AC-4:** A döntések a munkamenetben maradnak (`cv_id` + foglalkozás + készség kulccsal), a következő
  futás a `request.confirmations`-ben megkapja őket; ugyanazon kulcs újabb döntése felülír.
- **AC-5:** „Később” (nincs döntés) elemet a végpont nem fogad (a kliens csak `has`/`has_not` elemet küld; a
  döntetlen sor marad `pending`).
- **AC-6:** Az injekciógyanús sor megadható `has` mellé, de a válasz az elemhez `warning:
  "injection_suspect"` jelzést ad (a felület figyelmeztetést mutat; DESIGN 11.3).
- **AC-7:** Ha egy jelöltnél nincs több függő kötelező sor, a válasz `gap.essential_coverage` értéke szám
  (3 tizedes), kivéve a félig olvasott CV-t: ott minden döntés után is `None` (STATUS Q103). Ha minden jelöltnél van szám, és legalább kettő
  jelölt van, a `comparison` kitöltött; különben `None`.
- **AC-8:** Ismeretlen `occupation_uri` vagy a munkamenet foglalkozásától eltérő URI: 422; ismeretlen
  munkamenet: 404.
- **AC-9:** `esco_lookup(uri, catalogue)` a T-02 `Occupation`/`Skill` rekordját adja; ismeretlen URI
  `UnknownUri`.
- **AC-10:** `GET /v1/esco/{kind}?uri=` a rekordot adja JSON-ban (címkék, leírás, kötelező/opcionális
  készségek, `lang_fallback`, a rekord ESCO-linkje); `kind` csak `occupation` vagy `skill`.
- **AC-11 (negatív):** Ismeretlen URI 404; hibás `kind` 422; a `kind` és az URI fajtája nem egyezik 404.
- **AC-12:** A nem-hu megnevezés jelölése: ha a magyar név hiányzik, a válasz `display_lang: "en"`.
- **AC-13:** `GET /v1/sessions/{id}/cvs/{cv_id}/masked` a maszkolt, számozott CV-t adja (`lines`,
  `injection_lines`, `header_lines`, `alias`), nyers személyes adat nélkül; idegen `cv_id` 404 (ez a
  végpont a DESIGN 11.1 táblázatában nincs; a 11.3 „mellette látszik a teljes, maszkolt, számozott CV”
  követelménye hozza).
- **AC-14:** `langchain_tools(deps)` LangChain-eszközként is megadja a kész eszközöket (DESIGN 7): `search_esco`,
  `esco_lookup`, `skill_gap`, `compare_candidates`; mindegyiknek van neve, leírása és Pydantic bemeneti sémája, és
  `invoke` ugyanazt adja, mint a függvény. A csomópontok továbbra is a függvényeket hívják (ADR-002). A T-33 és
  a T-34 a saját eszközeivel bővíti.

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
| AC-14 | `tests/tools/test_registry.py` | nevek, sémák; egy `invoke` eszközönként | mock |

## Megjegyzések az implementálónak

- Pontosítás: a DESIGN nem mondja meg, honnan veszi az API a mentett értékeléseket az újraszámításhoz; a T-23
  a munkamenetben tárolja a legutóbbi `CandidateAssessment`-et CV-nként.
- A `skill_gap` és a `compare_candidates` a T-18-ból jön; ez a kártya csak a sorokat frissíti (a T-18
  sor-építő függvényét a megerősítésekkel újrahívva). A `build_rows` a más CV-re vagy más foglalkozásra szóló döntést
  szándékosan figyelmen kívül hagyja, és az idegen készségre adott `has_not` hatástalan: ezeket a végpont nézze meg előbb, a
  teljes kötegre (AC-2, 422). A `has` sorát és készségét a `build_rows` ellenőrzi (`InvalidConfirmation`).
- A megerősítés kulcsa `(cv_id, occupation_uri, skill_uri)`; a döntés a `line`-t is tárolja
  (a bizonyító sor).
- A T-22-ből: a `/masked` végpont őre az `owned_cv` (404 idegen `cv_id`-ra), a megerősítéseket a `store.set_confirmations` menti (a teljes listát cseréli, blokkol: `asyncio.to_thread`), a maszkolt CV-t a
  `graph/nodes/guard.py` `masked_cv_or_none` függvénye adja, ugyanazt a szöveget, amelyet a modell kapott.

## Napló

- (üres)
