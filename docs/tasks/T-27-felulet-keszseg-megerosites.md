# T-27 – Streamlit felület II: készség-megerősítési táblázat

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-24, T-26 |
| Állapot | new |
| Ág | `feat/t-27-felulet-keszseg-megerosites` |
| Design-hivatkozás | `docs/DESIGN.md` § 11.3 (Előtte, Közben, Utána), 14.2, 14.3; STATUS Q44, Q69 |

## Cél

A `cv_match` eredménye a háromállapotú megerősítési táblázatban látszik: a felhasználó a saját tempójában
dönt, kötegben ment, és csak akkor látja a lefedettséget és az összehasonlítást, amikor azok már számolhatók.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/ui/confirmations.py`, `ui/cv_view.py`, `ui/comparison.py`, `ui/texts.py`,
  `ui/app.py` (a `cv_match` eredmény bekötése), `ui/client.py` (`put_confirmations`)
- `tests/ui/test_confirmations.py`, `tests/ui/test_comparison.py`

Nem része a kártyának:

- A jóváhagyás és az interjú fül (T-36). A lefedettség számítása (T-18, T-24): a felület csak megjeleníti.

## Elfogadási kritériumok

- **AC-1:** A lista felett a szöveg: „{N} önéletrajzban {M} kötelező készséghez találtam lehetséges
  bizonyítékot. Nézd át őket; a lefedettséget és az összehasonlítást utána számolom ki.” (a számok a válaszból).
- **AC-2:** Jelöltenként egy fül, **feltöltési sorrendben**, százalék és sorrendet sugalló szín nélkül. Egy
  sor: a készség neve, a CV-mondat a sorszámával, és három gomb: „Igen, bizonyítja” / „Nem bizonyítja” /
  „Később”. Az alap a „Később”.
- **AC-3 (negatív):** Nincs „mindent elfogadok” gomb. Van „A többi nem bizonyított” gomb, külön kattintással:
  minden még „Később” állapotú kötelező sorra `has_not`-ot állít.
- **AC-4:** Mellette látszik a teljes, maszkolt, számozott CV; az injekciógyanús sort a felület megjelöli és a
  jelöltnél kiírja az emberi döntéshozónak.
- **AC-5:** A felhasználó **bármelyik** kötelező készséget megjelölheti meglévőként, a `not_found`
  állapotúakat is, a CV sorának megadásával; sor nélkül a gomb nem küld.
- **AC-6:** Számláló: „A jelölt: 12 / 16 átnézve”. Az opcionális készségek összecsukott listában vannak.
- **AC-7:** A mentés a `PUT /v1/sessions/{id}/confirmations`-t hívja kötegben (több részletben is); a válasz
  friss listájára frissül, LLM-hívás nélkül.
- **AC-8:** Az injekciógyanús sorra adott „igen” mellett a felület figyelmeztetést mutat: a mintalista
  tévedhet, a döntés az emberé.
- **AC-9:** Amikor egy jelöltnél nincs több függő kötelező sor, megjelenik a lefedettsége: „10 / 26 kötelező
  készségre van megerősített bizonyíték (38%)”, alatta a nem talált készségek mindegyike az interjúkérdéssel
  („Dolgozott már olyan helyzetben, ahol erre volt szükség: {készség}? Mondana rá példát?”).
- **AC-10 (negatív):** Amíg egy jelöltnél van függő kötelező sor, nem jelenik meg lefedettségi szám; és az
  összehasonlító táblázat csak akkor jelenik meg, ha legalább két jelölt van és **mindegyiknél** nulla a függő
  kötelező sor. Addig: „A B jelöltnél még 5 sor vár döntésre, ezért nem hasonlítom össze a jelölteket.” (valós
  alias és szám).
- **AC-10b (negatív):** Félig olvasott CV-nél (STATUS Q103) a döntések után sincs szám: „A CV 3 sorát nem tudtam feldolgozni, ezért nem számolok
  lefedettséget”, és a fel nem dolgozott sorok a CV-nézetben megjelölve. Ha egyetlen készség sem jött ki: „Nem találtam készséget ebben a CV-ben, ezért nem számolok
  lefedettséget.” Összehasonlítás ilyenkor sincs, és a felület megnevezi, melyik jelölt miatt.
- **AC-11:** Az összehasonlító táblázat a kötelező lefedettség szerint csökken, azonos értéknél holtversenyt ír,
  az opcionális készségek mellette láthatók, de nem döntenek. Modell által írt összefoglaló és ezt kérő gomb nincs
  (STATUS Q107).
- **AC-12 (negatív):** A nem talált készség felirata mindenhol „nem találtam rá bizonyítékot a CV-ben”; a
  „hiányzik”, „nem tudja” szavak nem szerepelnek (STATUS Q69).
- **AC-13 (negatív):** A 422-es mentés hibát mutat, és a köteg helyben nem tekinthető mentettnek.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/ui/test_confirmations.py` | szöveg a számokkal | mock |
| AC-2 | `tests/ui/test_confirmations.py` | fülek sorrendje; gombok; alap „Később” | mock |
| AC-3 | `tests/ui/test_confirmations.py` | nincs „mindent elfogadok”; „A többi nem bizonyított” hatása | mock |
| AC-4 | `tests/ui/test_confirmations.py` | CV-nézet; injekciós sor jelölése | mock |
| AC-5 | `tests/ui/test_confirmations.py` | `not_found` sor megjelölése sorral/sor nélkül | mock |
| AC-6 | `tests/ui/test_confirmations.py` | számláló; opcionális összecsukva | mock |
| AC-7 | `tests/ui/test_confirmations.py` | a `PUT` törzse és a frissítés | mock |
| AC-8 | `tests/ui/test_confirmations.py` | figyelmeztetés | mock |
| AC-9 | `tests/ui/test_confirmations.py` | lefedettség és interjúkérdés | mock |
| AC-10 | `tests/ui/test_comparison.py` | függő sor → nincs szám, nincs táblázat; üzenet | mock |
| AC-10b | `tests/ui/test_comparison.py` | olvasatlan sorok; nulla készség | mock |
| AC-11 | `tests/ui/test_comparison.py` | sorrend; holtverseny | mock |
| AC-12 | `tests/ui/test_confirmations.py` | tiltott szavak a kimenetben | mock |
| AC-13 | `tests/ui/test_confirmations.py` | 422 | mock |

## Megjegyzések az implementálónak

- A felület nem számol: minden szám az API válaszából jön (a lefedettség kódja a T-18-ban van).
- A „Később” nem küld elemet; csak az „igen” és „nem” döntéseket kell menteni.
- Egy jelölt fülén a sorok sorrendje: kötelező `pending`, majd `not_found`, majd `confirmed`.
- A CV-nézet a `GET /v1/sessions/{id}/cvs/{cv_id}/masked` végpontból épül (T-24 AC-13).
- A T-24-ből: a mentés válasza `occupation_uri`, `candidates`, `comparison`, `warnings`; a 422 `detail`-je minden hibás elem helyét és kódját
  adja (`["items", 3, "line"]`, `unknown_line`), ebből a felület a sorra tud mutatni. `not_assessed`: ehhez a foglalkozáshoz ezt a CV-t még
  nem (vagy nem sikerült) kiértékelni; ilyenkor a táblázat helyén új illesztést kell felajánlani, nem üres listát. Az olvashatatlan CV
  sorok és szám nélkül szerepel. A maszkolt CV-t a szerver minden hívásnál újra elkészíti (`no-store`): fülenként egyszer kérd le, ne
  minden újrarajzoláskor.

## Pontosítások (2026-12-14, a kész kódhoz igazítva)

- **A lista forrása:** a `final` esemény nem tartalmaz jelölteket. Futás közben a `candidate` események adják őket, elkészülésük sorrendjében; a felület a
  `GET /v1/sessions/{id}` `cvs` listája szerint rendezi feltöltési sorrendbe (AC-2). Mentés után a `PUT` válasza az egyetlen forrás.
- **Melyik foglalkozásé:** a táblázat megőrzi, melyik `occupation_uri`-hoz készült. Új illesztés indulásakor kiürül; ha a munkamenet foglalkozása közben
  megváltozott (mentéskor 422, `other_occupation`), a felület új illesztést ajánl fel, és a régi táblázatot nem engedi menteni.
- **Félbehagyott döntések:** a még el nem küldött gombállások a `session_state`-ben vannak, és sikertelen mentésnél megmaradnak (AC-13). Sikeres mentés után a
  szerver sorai az érvényesek.
- **Több bizonyíték egy sorhoz:** az `evidence_lines` több sort is felsorolhat. „Igen” mellett a felhasználó választ közülük; alapértelmezés az első.
  `not_found` készségnél nincs alapértelmezett sor.
- **Visszavonás:** már elmentett döntés megváltoztatható az ellenkezőjére; törlés nincs, ezt a felület nem ígéri.
- **Idegen szöveg:** a CV sorai `st.text`-tel jelennek meg, soha nem Markdownként (T-26).

Pontosítások a T-26 után (2026-12-15):

- **A táblázat saját memóriája:** a `UiData.candidates` minden új üzenetnél kiürül, ezért a táblázat nem állhat közvetlenül belőle: egy közbevetett kérdés elvinné a mentetlen
  döntéseket. Új mező kell (pl. `UiData.table`): `occupation_uri`, jelöltek, összehasonlítás, figyelmeztetések, elmentetlen gombállások, lekért maszkolt CV-k. Csak egy sikeres
  `cv_match` futás (`plan.intent`) tölti újra; más szándék (`cv_skills`, `interview_prep`) `candidate` eseményei nem. Új munkamenet, lejárt munkamenet és megváltozott foglalkozás törli.
- **Az interjúkérdés szövege az API-ból jön:** a felület nem importálhat szerverkódot (T-26 AC-12), a sablon pedig egy helyen él (`tools/questions.py`, `template_question`). A `RowView`
  kap egy `question: str | None` mezőt: csak kötelező, `not_found` sornál kitöltött. Módosul: `api/schemas.py`, `tests/api/test_confirmations.py` (csak bővítés).
- **Hely:** a táblázat a csevegés alatt, teljes szélességben áll, nem a keskeny oszlopban. Egy jelöltnek kb. 60 sora van: az opcionálisak összecsukva, a CV-nézet a sorok mellett.
- **Mentés gomb:** „Döntések mentése”, csak ha van elmentetlen döntés és nem fut kérés; mellette a számuk. Jelöltenként és az összes jelöltre egyszerre ugyanaz a köteg megy.
- **Hangnem:** a felület és a válaszok tegeznek. Angol nevű készségnél ott áll az „angol megnevezés” jelzés, ahogy a foglalkozásnál.
- **A T-26 átadásából:** (1) a tiltott funkció gombja ne nevezze meg a foglalkozást (`sidebar.py`, `_render_quick`); (2) egy teszt a `texts.py` összes szövegén és a kész oldalon nézi,
  hogy a „hiányzik” és a „nem tudja” nem szerepel (AC-12); (3) a „Modell” sor frissül, ha a `/ready` válasza hiba után újra elérhető.
- **Újrahasznosítandó:** `ui_data`, `chat.consume`/`_apply`, `chat.handle_error`, `ApiClient._call`, `safe_text.plain`, `payload.*`, a teszteknél `tests/ui/ui_rig.py`
  (`FakeApi`, `open_app`, `live_tree`, `markdown_surfaces`).

## Napló

- (üres)
