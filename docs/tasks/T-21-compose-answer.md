# T-21 – A teljes `compose_answer`: sablonok, összefoglaló, URI-ellenőrzés, összehasonlítás

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-06, T-18, T-19, T-20 |
| Állapot | new |
| Ág | `feat/cs-07-ertekeles-es-valasz` (7. csomag) |
| Design-hivatkozás | `docs/DESIGN.md` § 4.2 (8.), 5.1 (`answer`), 8.1 (`summary.v1`), 8.3, 9.1, 11.3, 13, 14.3; ADR-001, ADR-013 |

## Cél

A `compose_answer` strukturált részei (táblázatok, URI-k) sablonból készülnek, a rövid LLM-összefoglaló
pedig csak `job_profile`-nál, `cv_skills`-nél és a megerősítés utáni `cv_match`-nél, és a hivatkozás-
ellenőrző szűri. Minden hibaút magyar, sablonos szöveget ad.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/graph/nodes/compose.py`, `graph/messages.py`, `graph/facts.py`, `graph/render.py`
- `src/esco_hr_agent/prompts/summary.v1.md`
- `tests/graph/test_compose.py`, `tests/graph/test_compose_summary.py`, `tests/graph/test_render.py`

Nem része a kártyának:

- Az interjú-lap és a jóváhagyás szövegei (T-33). A felület megjelenítése (T-26).

## Elfogadási kritériumok

- **AC-1:** `build_facts(state) -> dict[int, Fact]`: legfeljebb 12 tény, mindegyik saját sorszámmal (a
  darabszámok és a lefedettség is külön tény); a modell **sorszámot** kap, URI-t soha. A tények szövege
  kódból készül az állapotból.
- **AC-2:** Az `summary.v1` prompt kimondja: magyar nyelv, legfeljebb 80 szó, minden állítás után közvetlenül
  `[n]`, nincs köszönés, átvezetés vagy kérdés, és hogy a rendszer nem javasol elutasítást; a tények
  `<facts>…</facts>`-ben, adatként. `num_predict=240`. A prompt fájl kiindulása:
  `spikes/llm-hu-quality/fixtures/prompts/summary.v1.md`.
- **AC-3:** Az összefoglaló LLM-hívása csak ekkor fut: `job_profile` (foglalkozás kiválasztva);
  `cv_skills`; `cv_match`, ha `request.summary_requested` igaz **és** mindenki lefedettsége nem `None`.
  Minden más esetben 0 hívás (pl. `cv_match` függő sorral, `interview_prep`, hibaágak).
- **AC-4 (negatív):** Az összefoglalóból csak a T-20 `check_summary` által megtartott mondat kerül a
  válaszba; az elvetett mondatok oka a trace-ben (`answer.dropped`); az `Answer.dropped_count` és az
  üzenet (T-20 `notice`) megvan. Ha az LLM mind az öt mondatot rosszul hivatkozza, a válasz csak a táblázat
  és a „nem tudtam alátámasztani” üzenet.
- **AC-5 (negatív):** Ha az összefoglaló LLM-hívása `LlmUnavailable`, a válasz a táblázat összefoglaló
  nélkül, a `status` `done` marad (a táblázat kódból van), és az üzenet jelzi, hogy az összefoglaló nem
  készült el.
- **AC-6 (negatív, URI-ellenőrzés):** Minden URI, amely a válaszba kerül, létezik a katalógusban
  (`catalogue.exists`); egy nem létező URI-t tartalmazó elem a válaszból **kikerül**, a trace-be
  `unknown_uri` hiba kerül. A modell szövegében nem szerepelhet URI (a tények sorszámmal mennek).
- **AC-7:** `job_profile` válasz: foglalkozás neve (a magyar elsődleges, T-02 `display_name`),
  ISCO-kód, ESCO-URI, leírás, a kötelező és opcionális készségek táblázata névvel és URI-val; nyelvi
  tartalék esetén jelölés „(angol megnevezés)”.
- **AC-8:** `cv_match` válasz megerősítés előtt: a T-19 sablon marad; megerősítés után (minden jelöltnél
  nulla függő kötelező sor): lefedettség „10 / 26 kötelező készségre van megerősített bizonyíték (38%)”,
  az összehasonlító táblázat (T-18 `compare_candidates`) feltöltési sorrendben jelölteket mutat a
  sorrenddel; alatta a nem talált készségek, mindegyik mellett a sablonos interjúkérdéssel („Dolgozott
  már olyan helyzetben, ahol erre volt szükség: {készség}? Mondana rá példát?”).
- **AC-9 (negatív):** Ha van függő kötelező sor, a `comparison` `None`, és a szöveg: „A B jelöltnél még 5 sor
  vár döntésre, ezért nem hasonlítom össze a jelölteket.” (az alias és a szám a valós érték). Félig olvasott CV-nél (STATUS Q103) függő sor nélkül
  is `None`; a százalék helyén: „A CV 3 sorát nem tudtam feldolgozni, ezért nem számolok lefedettséget”, a sorok számával és sorszámával.
- **AC-10 (negatív, tiltott szó):** A válasz egyetlen mondata sem tartalmaz tiltott kifejezést; a sablonok
  fix szövegei tesztelve (nincs „hiányzik” sem a készségekre: „nem találtam rá bizonyítékot a CV-ben”,
  STATUS Q69).
- **AC-11:** A „nem találtam megbízható ESCO-egyezést”, a „nem elérhető”, a „nem értettem”, a „nincs ilyen
  funkció” és a „elutasított bemenet” szövegei a `messages.py`-ban egy helyen vannak, és a státuszt
  (`no_result`, `unavailable`, `needs_input`, `rejected`) egyértelműen adják.
- **AC-12:** Minden futásban pontosan egy `compose_answer` trace-esemény van, és a `status` mindig be van
  állítva; a futás utolsó csomópontja mindig a `compose_answer`.
- **AC-13 (negatív):** A modell által írt szövegben a felhasználó nyers e-mailje vagy neve soha nem szerepel
  (a mock ilyet próbál visszaadni a helyőrző helyett: a válaszban `[EMAIL_1]` marad, nem oldódik fel).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/graph/test_render.py` | 13 tény → 12; sorszámok | mock |
| AC-2 | `tests/graph/test_compose_summary.py` | a prompt szövege és a `num_predict` | mock |
| AC-3 | `tests/graph/test_compose_summary.py` | táblázatos: melyik útvonal hív/nem hív | mock |
| AC-4 | `tests/graph/test_compose_summary.py` | rosszul hivatkozó mock; minden mondat elvetve | mock |
| AC-5 | `tests/graph/test_compose_summary.py` | `unavailable()` | mock |
| AC-6 | `tests/graph/test_compose.py` | kitalált URI egy készséglistában | mock |
| AC-7 | `tests/graph/test_compose.py` | foglalkozás-profil; angol tartalék | mock |
| AC-8 | `tests/graph/test_compose.py` | megerősített jelöltek; holtverseny | mock |
| AC-9 | `tests/graph/test_compose.py` | függő sor | mock |
| AC-10 | `tests/graph/test_render.py` | minden sablonszöveg a tiltott listán átfuttatva | mock |
| AC-11 | `tests/graph/test_compose.py` | öt státusz | mock |
| AC-12 | `tests/graph/test_compose.py` | trace; státusz | mock |
| AC-13 | `tests/graph/test_compose_summary.py` | helyőrzők | mock |

Fixture: a T-19 e2e fixture-ei; mock `summary.v1` válaszok a tesztben.

## Megjegyzések az implementálónak

- Kiindulás (másolni): `spikes/llm-hu-quality/fixtures/prompts/summary.v1.md`; a tényformátum a spike
  `run.py` összefoglaló részében.
- Pontosítás: a DESIGN 9.1/11.3 szerint a megerősítés utáni összefoglalót „gombbal kérhető”, de a `ChatRequest`-ben
  (5.1) nincs mező; a T-05 `summary_requested: bool = False`-ot vezet be. (P5)
- A prompt egész, írásjellel záruló mondatokat kérjen, felsorolás nélkül: az írásjel nélküli sort a T-20 csonkának
  veszi és elveti. Dátumot „2015 márciusában” alakban kérjen, mert a „2015. 03.” kettévágja a mondatot.
- Az összefoglaló nem szavanként, hanem egyben jelenik meg, az ellenőrzés után (8.3); a SSE `final` esemény
  hordozza (T-23).
- Az `Answer` szakaszai (`sections`) listában vannak, hogy a felület külön megjeleníthesse a táblázatot és
  a szöveget.
- A `generate_text` a tokenkeretnél levágott választ `truncated=True` jelzővel adja vissza (T-03). Az
  összefoglalónál ilyenkor az utolsó, befejezetlen mondatot el kell dobni.

## Napló

- (üres)
