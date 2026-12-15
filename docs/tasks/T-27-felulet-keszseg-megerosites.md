# T-27 – Streamlit felület II: készség-megerősítési táblázat

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-24, T-26 |
| Állapot | done |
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

- 2026-12-15, implementáló (solo, tesztek előbb): a készség-megerősítési táblázat kész. **Új:** `ui/confirmations.py` (táblázat, mentés, gombállások), `ui/cv_view.py` (maszkolt CV egyszer lekérve, jelölt sorok), `ui/comparison.py` (a jelölt „állása”, a számok az API listáiból, összehasonlító táblázat); `tests/ui/test_confirmations.py` (88 teszt), `tests/ui/test_comparison.py` (27). **Módosult:** `ui/state.py` (`TableState`, `Choice`, `CvText`, `fresh_serial`), `ui/chat.py` (`update_table`, `note_failure`), `ui/client.py` (`put_confirmations`, `get_masked_cv`, `BatchRejectedError`), `ui/app.py`, `ui/sidebar.py`, `ui/texts.py`, `api/schemas.py` (`RowView.question`), `tests/api/test_confirmations.py` (egy új teszt), `tests/ui/ui_rig.py` (`FakeApi` PUT és maszkolt CV útvonal, `open_table`).
  - **Döntések, amelyeket a kártya nem hozott meg.**
    (1) **A táblázat saját memóriája** `UiData.table` (`TableState`): csak egy `done` állapotú `cv_match` futás (`plan.intent`) tölti újra, a régit **a sikeres futás végén** cseréli, nem az indulásakor: egy hibás illesztés nem viszi el a mentetlen döntéseket. Törli: új és lejárt munkamenet (`forget_session`), megváltozott foglalkozás (`update_table`), sikeres mentés csak a mentett elemeket.
    (2) **Widget-kulcs**: `{fajta}-{sorszám}-{cv}-{készség}`; a sorszám folyamatosan új (`fresh_serial`, folyamatszintű számláló), mentés és „A többi nem bizonyított” után új értéket kap, így a gombok a `choices`-ból állnak vissza. Egy új táblázat sorszáma sosem egyezik egy régiével: enélkül a régi `has_not` állás visszajött volna az új táblázatba (a „új illesztés” teszt fogta meg).
    (3) **Döntés** `st.radio` (három gomb, sorrend: Igen / Nem / Később, alap Később), `on_change` visszahívással írja a `choices`-t (a mentés gomb száma így a rajzolás elején is friss). Sor: több bizonyíték sornál `st.selectbox` (alap az első), egyébként `st.number_input` (egy bizonyíték sor az alap, `not_found` sornál üres); sor nélküli „Igen” nem megy el és a sor alatt szöveg kéri a számot; a CV-ben nem létező sor sem megy el (ha a CV szövege nincs meg, a szerver ellenőriz).
    (4) **„A többi nem bizonyított”** jelöltenként, csak a *függő kötelező* sorokon, amelyekhez még nincs saját döntés; megerősített és `not_found` sort nem érint, nem ment.
    (5) **Mentés**: „Döntések mentése” jelöltenként, „Minden jelölt döntéseinek mentése” az összesre, ugyanaz a `save`; mellette „N elmentetlen döntés”. 422 (`BatchRejectedError`, a `loc`/`type` párokkal): `other_occupation` és `not_assessed` az egész táblázatot menthetetlenné teszi és új illesztést ajánl (gomb); más hibánál a sor neve mellett a hiba (`texts.BATCH_PROBLEMS`), a döntések megmaradnak. 404 a munkamenetet is lezárja (`handle_error`).
    (6) **Az „átnézve” számláló** a kötelező sorok közül azokat számolja átnézettnek, amelyek nem függők, vagy van rá teljes (küldhető) döntés; a bevezető mondat M száma (kötelező sor bizonyító sorral) a táblázat megnyitásakor kerül rögzítésre, mentés után nem változik.
    (7) **Százalék** (`comparison.percent`): a két megjelenített darabszámból, félre felfelé kerekítve, ahogy a válasz szövege írja (`graph/messages.py`); egy teszt 1–40 összes sorra összeveti vele. A `GapView.essential_coverage` az API száma, ezt a felület csak jelenlétre nézi („van-e szám”).
    (8) **A mondatok eltérnek a `graph/messages.py` mondataitól** (vezénylő kérése: szó szerint egy sem ismétlődhet), ezért a kártya AC-9/AC-10/AC-10b mondatai kissé mások: „Megerősített bizonyíték: 10 / 26 kötelező készségre (38%).”, „B jelölt: még 5 sor vár döntésre, ezért nem hasonlítom össze a jelölteket.”, „Az önéletrajz 3 sorát nem tudtam feldolgozni, ezért a lefedettséget nem számolom ki. A sorokat megjelöltem a szövegben.”, „Ebből az önéletrajzból nem sikerült készséget kinyernem, ezért nincs lefedettségi szám.”. Névelő nincs (a szerver `_the()` betűlistáját nem másolom).
    (9) **T-26 átadásából**: a nem működő funkció gombja nem nevezi meg a foglalkozást; az AC-12 teszt a `texts.py` összes szövegét és egy kész oldalt nézi; a „Modell” sor frissül: `/ready` újra kérve, ha egy hívás szolgáltatás-hibával (elérhetetlen, időtúllépés, 503, 5xx, megszakadt folyam) végződött, és ha az újrakérés is hibázik, a működő oldal marad.
  - **Valódi végpróba (modell nélkül):** a valódi FastAPI-alkalmazás (mini világ, memóriabeli Qdrant, `APP_MODE=demo`, demó mock) külön folyamatban `uvicorn` alatt (a folyamat azonosítója alapján leállítva), a felület `AppTest`-tel, valódi HTTP-n: két beillesztett CV, „szakácsot keresek”, „CV-k illesztése: szakács” → a táblázat két fülön (A jelölt 3 / 6, B jelölt 1 / 6 megerősítve, a demó mockkal nincs függő sor, ezért a szám és az összehasonlítás azonnal látszik), a `not_found` kötelező sorra „Igen” sor nélkül (a mentés gomb tiltva), a 6. sorral, a B jelölt egy megerősített sorára „Nem”, mentés A-nak külön, majd mindenkinek: „4 / 6 (67%)” és „0 / 6 (0%)”, összehasonlítás 1. A, 2. B, a 4 nem talált készséghez az API interjúkérdése. Kivétel nincs.
  - **Mérés (AppTest, nem böngésző):** 5 jelölt × 60 sor = 300 rádió: első rajzolás 1,34 s, egy kattintás utáni újrarajzolás 0,88 s, a maszkolt CV-ből 5 lekérés összesen (nem rajzolásonként).
  - **Szándékos hibák** (másolatban a kódon, a két új tesztfájl ellen; 35 különböző): első körben 31 megfogta a teszt, 4 átment: M01 (sor nélküli „Igen” kész, ha a CV szövege nem ismert: a második feltétel eltakarta), M14 (a menthetetlen táblázat mentése: a gomb tiltása eltakarta a `save` védelmét), M23 és M30 (egyenértékű a `_on_decision` miatt, de a tiszta függvényre nem volt teszt). Mind a négyre új teszt készült, újrafuttatva mind elbukik. Megfogta: sor nélküli/ismeretlen sorú „Igen” elmegy (M01, M02), „A többi” minden állapotot / a már döntött sort / az opcionálisat átír (M03–M05), szám függő sornál elhiszve (M06), félig olvasott CV nem tiltja az összehasonlítást (M07), egy jelöltnek összehasonlító szakasza (M08), táblázat a tiltó okok mellett (M09), a százalék lefelé kerekítve (M10), mentés után megmaradó / minden döntést törlő köteg (M11, M12), elutasított köteg törli a döntéseket (M13), menthetetlen táblázat menthető (M14), másik foglalkozás megtartja a táblázatot (M15), nem illesztő futás / nem kész illesztés nyit táblázatot (M16, M17), új munkamenet megtartja (M18), a CV újra lekérve minden rajzoláskor (M19), a számláló nem számol (M20), az M szám az opcionálisat is számolja (M21), lefedettség függő sornál (M22), „Nem” gyanús soron figyelmeztet (M23), a gyanús sor nincs jelölve (M24), a jelöltek érkezési sorrendben (M25), a jelölt mentése mindenkit küld (M26), `/ready` sosem frissül (M27, M32), a hiányzó funkció gombja megnevezi a foglalkozást (M28), „hiányzik” a nem talált felirat (M29), „Nem” sort küld (M30), a sorok rendezetlenek (M31), az opcionálisak nyitva (M34), a mentett sor figyelmeztetése megmarad (M35), „Mindent elfogadok” gomb (M36).
  - **Parancsok:** `uv run pytest tests/ui tests/api/test_confirmations.py tests/api/test_ready.py tests/graph/test_compose.py` → „567 passed in 128.72s”; `uv run ruff check .` → „All checks passed!”; `uv run ruff format --check .` → „453 files already formatted”; `uv run mypy` → „Success: no issues found in 267 source files”. A teljes `poe check`-et nem futtattam (vezénylő).
  - **Leggyengébb pont:** a „nincs készség” ág a válaszból következtetés: ha a jelöltnek nincs szám, nincs függő sora, és a CV-t végigolvasták (`ok`, nincs `unread_lines`), a felület „nem sikerült készséget kinyernem”-et ír, mert a `CandidateView` nem hordozza az említések számát; egy olyan foglalkozásnál, amelynek nincs kötelező készsége, ugyanez jelenne meg tévesen. Javítás: `CandidateView.mentions: int` (vagy `GapView.essential_total`) az API-ba (T-24 bővítés), a felület pedig a százalékot és a nevezőt is onnan olvasná, nem a listák hosszából. Második: a böngészős viselkedést (fülek megtartása újrarajzoláskor, 300 widget renderelése) csak `AppTest` mérte, böngésző nem; javítás: egy `manual` jelű böngészős próba a T-26 gyengepontjával együtt.
- 2026-12-15, vezénylő, átnézés: a kód és a tesztek rendben. Két eltérést elfogadtam. (1) A százalékot a felület számolja a két számból: ugyanaz a képlet, mint a szerveren, egy teszt köti a
  `graph/messages.py`-hoz, és szám csak ott látszik, ahol az API lefedettséget adott. A listák az összes kötelező készséget lefedik (`skill_gap._split`), így a nevező azonos. (2) A „nem találtam
  készséget” üzenetet a felület ugyanabból a három jelből következteti ki, mint a szerver (`render._reason`). A gyenge pontként említett eset, a kötelező készség nélküli foglalkozás, a v1.2.1-ben
  nem fordul elő: 3039 foglalkozásból 0 ilyen (lekérdezés a `catalogue.sqlite`-on). Ezért API-bővítés most nem kell. Javítva: a felület alapcíme `http://127.0.0.1:8000`, mert az API csak ott
  figyel, és Windowson a `localhost` előbb az IPv6-ot próbálja. Mérve el nem érhető címre: `localhost` 4,75 s, `127.0.0.1` 2,59 s.
- 2026-12-15, vezénylő: `uv run poe check`: ruff és formázás tiszta (453 fájl), mypy „no issues found in 267 source files”, „8538 passed, 24 deselected in 439.47s”.
- 2026-12-15, vezénylő, a 10. csomag átnézése után (egy ágens, csak olvasott), javítva, tesztekkel előbb (mind bukott előtte):
  (1) A válasz hivatkozásainál a valódi API-val sosem jelent meg az „ESCO oldalán” gomb: a `CitationView.uri` a fogalom URI-ja (`http://data.europa.eu/esco/...`), a felület pedig csak portálcímet
  fogad el; a teszt portálcímet hamisított. Most a `CitationView` kap egy `esco_link` mezőt (`esco.links.portal_link`, csak foglalkozás- és készség-URI-ból, szigorú mintával), a felület azt
  használja, és a teszt valódi URI-val fut. (2) Futás közbeni második kattintás: a Streamlit leállítja a folyamot olvasó futást, és a kattintás visszahívása utána fut le. Eddig a `finally`
  felszabadította az oldalt, így a második kattintás második kérést küldött, az első futás pedig szó nélkül megszakadt. Most az oldal foglalt marad, a sorban álló kattintás elvész, a következő
  rajzolás szabadít fel, és a felület megmondja, hogy a futás megszakadt. (3) Elmentetlen döntésnél a táblázat figyelmeztet, hogy egy új illesztés elveti őket. (4) Mentés után jelölt nélküli
  válasz: nem „Elmentettem”, hanem értelmezési hiba, a döntések maradnak. (5) Ha minden szám megvan, de az API nem adott sorrendet, a szakasz kimondja, hogy nincs összehasonlítás. (6) A
  maszkolt CV szám nélküli sora kimarad (eddig a 0-s kulcson ütközött). (7) Az álláshirdetés szövegét a gomb visszahívása olvassa, nem a rajzoláskor kötött érték (ugyanabban a körben
  változhat). (8) A bemutató CV-k címe nem minősít („(erős)”, „(részleges)”, „(gyenge)” kikerült): a cím döntés előtt látszik. A jegyzet marad, mert a bemutatót vezetőnek szól.
  (9) Váratlan hibánál a napló a kivétel típusát rögzíti, a szövegét nem.
  Elfogadott, nem javított pontok: a felület maga számolja a bevezető „N önéletrajzban M készséghez” számait, az „átnézve” számlálót (a saját, még el nem mentett kattintásokkal együtt) és az
  összehasonlító táblázat celláját a hiánylistákból. Mind kijelzés az API soraiból, döntést nem hoz; a cella ugyanazt adja, mint a `coverage` mező, mert a listák az összes kötelező
  készséget lefedik. A tabulátorral kezdődő CV-sor kódblokként jelenik meg: csak a kinézet hibás, link vagy HTML így sem él. Böngészős kézi teszt még nincs; a próbaablakban (Q121) készül.
- 2026-12-15, vezénylő: `uv run poe check` a javítások után: ruff és formázás tiszta (454 fájl), mypy „no issues found in 268 source files”, „8565 passed, 24 deselected in 426.39s”.
