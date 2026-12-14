# T-24 – Készség-megerősítés végpont, `esco_lookup` és `/v1/esco`

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-18, T-22, T-23 |
| Állapot | implemented |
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
  foglalkozásra adott döntések megmaradnak, és visszaváltás után újra érvényesek. Ugyanígy `not_assessed` az olyan CV-re
  küldött döntés, amelyet nem sikerült elolvasni (`unreadable`, `llm_error`): különben egyetlen döntéstől a többi
  készsége „nem találtam rá bizonyítékot” sorrá válna. A listában ez a CV sorok és szám nélkül szerepel.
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

- 2026-12-14, test-engineer: a tesztek megírva, még nincs hozzájuk implementáció (104 új teszt).
  Fájlok: `tests/api/test_confirmations.py` (50: AC-1–8, 13, 15, 16), `tests/api/test_esco_endpoint.py` (18: AC-10–12),
  `tests/unit/test_esco_lookup.py` (12: AC-9), `tests/tools/test_registry.py` (8: AC-14), a meglévő
  `tests/graph/test_assess_node.py` végére 10 (AC-15 mező), `tests/api/test_sessions.py` végére 6 (AC-16 tár);
  közös segéd: `tests/api/confirm_rig.py` (tárba tett értékelések, `Overlap`: a két írás találkozása várakozás nélkül).
  Hibaigazolás: a `test_confirmations` 50 tesztje mind elbukik (41 a hiányzó `CandidateAssessment.occupation_uri` miatt a
  felvételnél, 8 a hiányzó útvonal 404-e miatt, 1 AttributeError), az `esco_endpoint` 18 tesztje 404-gyel, a
  `test_esco_lookup` és a `test_registry` gyűjtéskor (`ModuleNotFoundError`), a `test_sessions` 6 és az
  `test_assess_node` 10 új tesztje hiányzó metódus/mező miatt; a régi tesztek zöldek maradtak. Mivel a felvétel a
  mező hiánya miatt a legtöbb tesztnél a végpont elé esik, a teszttörzseket egy eldobható, a repón kívüli referencia-
  megvalósítással (scratchpad, nem része a repónak) futtattam: mind a 160 érintett teszt zöld, és 5 szándékos hiba
  (zár nélküli beolvasztás, mentett sorok használata, bármely foglalkozás értékelése, félig olvasott CV száma, részleges
  mentés visszautasításkor) mindegyikét elkapta legalább egy teszt.
  Nyitott pontok (a kártya nem mondja ki, a jelöltet védő olvasatot választottam): (1) a `not_assessed` `loc`-ja
  `["items", n, "cv_id"]`; (2) `duplicate`-nél a második előfordulás sorszáma szerepel, az elsőé nem kötelező; (3) olvashatatlan
  (`unreadable`/`llm_error`) CV a listában szerepel, de szám és `not_found` sor nélkül; (4) a `line` kulcs mindig jelen van a
  kérésben (`null`, ha nincs), és `has_not` mellé valós sor megadható; (5) az ESCO-link az URI-t kódolatlanul fűzi a
  `?uri=` után, mint a `select.py` `ESCO_PORTAL`; (6) a `/v1/esco` 404 `detail`-je nem lehet a keretrendszer "Not Found" szövege.
  Leggyengébb pont: az AC-16 tesztek a tár `_lock` és `_connection` mezőjét cserélik le, tehát egy másik néven elnevezett zárral
  jó megvalósítás is elbukhat; javítás: ha az implementáló átnevezi, a `confirm_rig.Overlap` két sorát kell igazítani.
- 2026-12-14, implementáló: kész, a 162 érintett teszt zöld (a tesztek nem módosultak). Megépült: `api/confirmations.py`
  (`PUT …/confirmations`, `GET …/cvs/{cv_id}/masked`), `api/routes_esco.py` (`GET /v1/esco/{kind}`), `esco/links.py`,
  `tools/esco_lookup.py`, `tools/registry.py` (`langchain_tools(deps)`), `CvStore.merge_confirmations`,
  `CandidateAssessment.occupation_uri` (az `assess_candidate` minden ágon kitölti), a nézetek a `schemas.py`-ban; a
  `select.py` `occupation_ref` nyilvános, az ESCO-linket az `esco/links.py` adja (a payload változatlan). A
  `langchain-core` közvetlen függőség (`>=1.9.4,<1.10`); az `uv.lock` diffje két sor, verzió nem mozdult.
  Döntések, amelyeket a kártya nem mondott ki: (1) a végpont a mentés pillanatában újra olvassa a munkamenetet egy
  munkaszálban (a `LiveSession` csak a 404-sorrendet adja), és a foglalkozást, az elemeket és a beolvasztást ugyanabból az
  állapotból ellenőrzi; (2) a maszkolt CV-t CV-nként egyszer maszkolja (`functools.cache`), ugyanazt használja az ellenőrzés,
  a figyelmeztetés és az újraszámolás; (3) olyan CV, amelyet a védelem most elutasítana, `not_assessed`, a listában pedig sor
  és szám nélkül áll (zárt hibázás); (4) egy elemnél a `unknown_cv` vagy a `not_assessed` az egyetlen hiba, a készséget és a
  sort ilyenkor nem nézi; (5) `has_not` mellé adott valós sor eltárolódik, de a sor állapotát nem befolyásolja; (6) a
  `/v1/esco` két nézetet ad (`OccupationView`, `SkillView`), a hivatkozott készségek nyelvjelzőjét a katalógus
  `display_name`-je adja.
  Eltérések: (a) `uv run poe check` a `lint` lépésnél elbukik a két tesztfájl import-sorrendje miatt
  (`tests/tools/test_registry.py`, `tests/unit/test_esco_lookup.py`: az `esco_hr_agent.tools.esco_lookup` /
  `…registry` import a harmadik fél csoportban áll, mert a modul íráskor még nem létezett; I001, `ruff check --fix`
  egy lépésben javítja, jelentéstartalmat nem érint); a tesztet nem módosítottam. (a2) A `tests/graph/test_checkpoint.py::test_the_full_state_and_task_fill_every_field_of_every_type_the_state_can_hold`
  elbukik, mert a `tests/support/graph_state.py` `full_state()` nem tölti ki az új `CandidateAssessment.occupation_uri` mezőt;
  a fájl nincs a kártya listáján, ezért nem nyúltam hozzá (javítás: `occupation_uri=COOK` az első `CandidateAssessment`-hez). Egy
  repón kívüli másolaton a két javítással a `ruff`, a `format` és a `test_checkpoint` zöld; a teljes futásban ez az egyetlen
  bukó teszt (6987 sikeres, 1 bukó). (a3) Szándékos hibákkal ellenőrizve: a foglalkozás-szűrés kivétele a válasz listájából
  (`_view`) egyik tesztet sem buktatta, mert a tesztek mindig egyetlen foglalkozáshoz értékelt CV-ket tartanak a tárban; hiányzó
  teszt: egy CV a főzőre, egy a pincérre értékelve, a lista csak a kért foglalkozásé. (b) A `_parsed` segéd a `routes_runs.py`-ban és a `confirmations.py`-ban is megvan (a
  `routes_runs.py` nincs a kártya fájljai között); javaslat: az `errors.py`-ba költöztetni.
  Leggyengébb pont: az ellenőrzés és a beolvasztás két külön lépés, így egy közben érkező futás, amely átírja a CV
  értékelését, a mentés után is kaphat döntést olyan CV-re, amely már nem ehhez a foglalkozáshoz értékelt; ez ártalmatlan
  (a döntés kulcsa tartalmazza a foglalkozást, és a válasz az új állapotból számol), de a válaszból a CV ilyenkor hiányzik.
  Javítás: a `merge_confirmations` fogadjon el egy ellenőrző függvényt, amely a zár alatt fut.
- 2026-12-14, vezénylő (átnézés): a kód rendben, a teljes ellenőrzés két tesztoldali igazítás után zöld: importsorrend két új
  tesztfájlban, és a `tests/support/graph_state.py` mintaállapota kitölti az új `occupation_uri` mezőt (az implementálónak ezeket
  tiltottam, ezért jelezte). Pótoltam a jelentésében talált teszthiányt: más foglalkozáshoz értékelt CV nincs a listában, és nem
  akadályozza az összehasonlítást (a szűrő kivételét most elkapja). A kétszer szereplő törzsellenőrzés az `api/errors.py`
  `parsed_body` függvénye lett. A két lépés közti rés (fent, „leggyengébb pont”) marad: ártalmatlan, mert a döntés kulcsa
  tartalmazza a foglalkozást.
