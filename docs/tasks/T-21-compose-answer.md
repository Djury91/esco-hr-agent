# T-21 – A teljes `compose_answer`: sablonok, összefoglaló, URI-ellenőrzés, összehasonlítás

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-06, T-18, T-19, T-20 |
| Állapot | implemented |
| Ág | `feat/cs-07-ertekeles-es-valasz` (7. csomag) |
| Design-hivatkozás | `docs/DESIGN.md` § 4.2 (8.), 5.1 (`answer`), 8.1 (`summary.v1`), 8.3, 9.1, 11.3, 13, 14.3; ADR-001, ADR-013 |

## Cél

A `compose_answer` strukturált részei (táblázatok, URI-k) sablonból készülnek, a rövid LLM-összefoglaló
pedig csak `job_profile`-nál, és a hivatkozás-ellenőrző szűri. Jelöltről vagy önéletrajzról a
modell nem ír (STATUS Q107, Q109). Minden hibaút magyar, sablonos szöveget ad.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/graph/nodes/compose.py`, `graph/messages.py`, `graph/facts.py`, `graph/render.py`
- `src/esco_hr_agent/prompts/summary.v1.md`
- `domain.py` (csak az `Answer` leírása: a `dropped` az okokat sorolja)
- `tests/graph/test_compose.py`, `tests/graph/test_compose_summary.py`, `tests/graph/test_render.py`; a T-19 szövegtesztje
  (`test_ac8_the_whole_text_of_the_candidates_reads_as_agreed`), ha az új szakaszok miatt változik

Nem része a kártyának:

- Az interjú-lap és a jóváhagyás szövegei (T-33). A felület megjelenítése (T-26). A `cv_skills` válasza (T-34).

## Elfogadási kritériumok

- **AC-1:** `build_facts(state) -> dict[int, Fact]`: legfeljebb 12 tény, mindegyik saját sorszámmal (a
  darabszámok és a lefedettség is külön tény); a modell **sorszámot** kap, URI-t soha. A tények szövege
  kódból készül az állapotból és a katalógusból; a felhasználó üzenetéből és a CV szövegéből semmi nem kerül bele. Az ellenőrző (T-20) bájtra ugyanazt a
  szöveget kapja, amit a modell. `Fact(text, uri)`; a tények sorrendje:
  - `job_profile`: a foglalkozás neve és ISCO-kódja; a leírás első mondatai (legfeljebb 300 karakter, mondathatáron vágva); a kötelező készségek száma; az
    opcionálisok száma; majd a kötelező készségek egyenként, katalógus-sorrendben, legfeljebb 12 tényig.
  - a leírás első mondata 300 karakter felett is bekerül (nélküle a modell kitalálja, mit csinál a szakma);
  - `cv_match`: nincs tény, jelöltről semmi nem megy a modellnek (Q107).
- **AC-2:** Az `summary.v1` prompt kimondja: magyar nyelv, legfeljebb 80 szó, egy mondat egy tény, a végén
  `[n]` (Q108), nincs köszönés, átvezetés vagy kérdés, és hogy a rendszer nem javasol elutasítást; a tények
  `<facts>…</facts>`-ben, adatként (`tagged`), soronként `[n] szöveg` alakban. `num_predict=240`. A prompt fájl kiindulása:
  `spikes/llm-hu-quality/fixtures/prompts/summary.v1.md`.
- **AC-3:** Az összefoglaló LLM-hívása csak ekkor fut: `job_profile`, kiválasztott foglalkozással.
  Minden más esetben 0 hívás (`cv_match` mindig, `interview_prep`, hibaágak).
- **AC-4 (negatív):** Az összefoglalóból csak a T-20 `check_summary` által megtartott mondat kerül a
  válaszba; az `Answer.dropped` mondatonként az elvetés okát sorolja (pl. `unsupported_number`), **a mondat szövegét nem**, mert az `Answer` változatlanul kimegy a
  klienshez (T-23); az `Answer.dropped_count` és az üzenet (T-20 `notice`) megvan. Az a mondat is kiesik, amelyben link áll (séma, `www.`, e-mail-cím, domain, útvonal; ok: `uri_in_summary`); a kód a mondatokra bontás előtt keresi.
  Az `Answer.citations` pontosan a megtartott mondatok által hivatkozott tényeket tartalmazza, a promptbeli sorszámukkal; a szövegben az összefoglaló alatt
  „Források” sorok adják meg, melyik szám mit jelent. Ha az LLM mind az öt mondatot rosszul hivatkozza, a válasz csak a táblázat
  és a „nem tudtam alátámasztani” üzenet.
- **AC-5 (negatív):** Ha az összefoglaló LLM-hívása `LlmUnavailable` vagy `LlmContextOverflow`, a válasz a táblázat összefoglaló
  nélkül, a `status` `done` marad (a táblázat kódból van), és az üzenet jelzi, hogy az összefoglaló nem
  készült el.
- **AC-6 (negatív, URI-ellenőrzés):** Minden URI, amely a válaszba kerül, létezik a katalógusban
  (`catalogue.exists`); egy nem létező URI-t tartalmazó elem a válaszból **kikerül**, az `errors`-ba egy
  `unknown_uri` kódú, nem végzetes hiba kerül rögzített szöveggel. Ha maga a foglalkozás ismeretlen, a válasz az általános „nem elérhető” üzenet. A modell szövegében nem szerepelhet URI (a tények sorszámmal mennek).
- **AC-7:** `job_profile` válasz: foglalkozás neve (a magyar elsődleges, T-02 `display_name`),
  ISCO-kód, ESCO-URI, leírás, a kötelező és opcionális készségek táblázata névvel és URI-val; nyelvi
  tartalék esetén jelölés „(angol megnevezés)”.
- **AC-8:** `cv_match` válasz: amíg egy jelöltnél van függő kötelező sor, nála a T-19 sablon marad. Amint egy jelöltnek van száma
  (`essential_coverage` nem `None`; DESIGN 11.3, a többiektől függetlenül), a darabszámok helyén: „10 / 26 kötelező készségre van megerősített bizonyíték (38%)” (a
  százalék a két egész számból, egészre kerekítve), és minden nem talált kötelező készség alatt a sablonos interjúkérdés („Dolgozott már olyan helyzetben, ahol
  erre volt szükség: {készség}? Mondana rá példát?”).
- **AC-8b:** Ha legalább két jelölt van és mindegyiknek van száma, az `Answer.comparison` a T-18 `compare_candidates` eredménye, és egy „Összehasonlítás” szakasz készül
  belőle **lefedettség szerint csökkenő** sorrendben, holtverseny jelölve (azonos értéknél feltöltési sorrend), azzal a mondattal, hogy a sorrend csak a megerősített
  kötelező készségekből számol, és a döntés a felhasználóé. A jelöltek saját szakaszai feltöltési sorrendben maradnak.
- **AC-8c:** A szakaszok sorrendje: „Foglalkozás”, „Összefoglaló” (csak `job_profile`-nál, sikertelen hívásnál is), „Összehasonlítás” (ha legalább két jelölt van: a sorrend vagy az AC-9 mondata), majd a többi. Szakaszos válasznál az
  `Answer.text` mindig a szakaszok összefűzése, semmi más (T-19).
- **AC-9 (negatív):** Ha van függő kötelező sor, a `comparison` `None`, és a szöveg: „A B jelöltnél még 5 sor
  vár döntésre, ezért nem hasonlítom össze a jelölteket.” (az alias és a szám a valós érték, több ilyen jelöltnél mindegyik; a névelő „Az A jelölt”, „A B
  jelölt”, „Az E jelölt”). Nem értékelhető vagy félig olvasott jelölt esetén a mondat őt nevezi meg okként; ha függő sora és olvasatlan sora is van, mindkét okot kiírja. Egyetlen jelöltnél nincs ilyen mondat. Félig olvasott CV-nél (STATUS Q103) függő sor nélkül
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
  (a modell nem is kap nyers adatot; ha helyőrzőt ír, például `[EMAIL_1]`, azt a kód nem oldja fel: a mondat vagy így marad, vagy kiesik).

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
- A prompt egész, írásjellel záruló mondatokat kérjen, felsorolás nélkül: az írásjel nélküli sort a T-20 csonkának
  veszi és elveti. Dátumot „2015 márciusában” alakban kérjen, mert a „2015. 03.” kettévágja a mondatot.
- Az összefoglaló nem szavanként, hanem egyben jelenik meg, az ellenőrzés után (8.3); a SSE `final` esemény
  hordozza (T-23).
- Az `Answer` szakaszai (`sections`) listában vannak, hogy a felület külön megjeleníthesse a táblázatot és
  a szöveget.
- A `generate_text` a tokenkeretnél levágott választ `truncated=True` jelzővel adja vissza (T-03). Az
  összefoglalónál ilyenkor az utolsó, befejezetlen mondatot el kell dobni.

## Napló

- 2026-12-14, vezénylő: a kártya a kész kóddal és a DESIGN 8.3, 11.3 fejezettel összevetve pontosítva, a tesztek előtt. Új: a tények pontos listája (AC-1), hivatkozáslista és
  URI-szűrés (AC-4), AC-8b, AC-8c. Eldöntött ellentmondás: az `Answer.dropped` csak az okokat tárolja. Átkerült a T-34-be: a `cv_skills` összefoglalója.
- 2026-12-14, tesztmérnök: a tesztek elkészültek (`tests/graph/test_render.py`, `test_compose.py`, `test_compose_summary.py`; segédek: `tests/support/compose.py`, `compose_routes.py`, a `compose_catalogue` fixture a `tests/conftest.py`-ban). Minden AC-hoz van teszt (1, 2, 3, 4, 5, 6, 7, 8, 8b, 8c, 9, 10, 11, 12, 13). Eldöntött nyitott nevek: `Fact(text, uri=None)`, `build_facts(state, catalogue)`, `MAX_FACTS = 12`, a név és az ISCO-kód egy tény; a nem készségtények `uri`-ja `None` vagy a foglalkozás URI-ja; holtverseny jelölő: „holtverseny”; a hivatkozáslista címe: „Források”; az AC-9 több várakozó jelölt esetén a mondat alakja `… jelöltnél még k sor`. Az AC-9 mondatát a kártya szó szerint idézi, azt szó szerint hasonlítják. A régi tesztek közül a `test_ac8_the_whole_text_of_the_candidates_reads_as_agreed` az új szakaszokhoz igazítva. A kész kódon a régi tesztek közül ezek bukhatnak, az implementáló igazítsa őket az AC-khoz: `test_cv_match_e2e.py` (ac3 a megerősítésekkel: `comparison is None`; ac5, ac6, ac8 a jelöltek felsorolása: az új Összehasonlítás szakasz; ac8 „nincs százalék és sorrend”; ac14 a profil útvonala), `test_skeleton_e2e.py` és `test_nodes_select.py` (a job_profile futásokban csak a terv van szkriptelve, az `summary.v1` hívás `UnscriptedCall`).
- 2026-12-14, implementáló: kész a `graph/facts.py` (tények, `vet_summary`), `graph/render.py` (szakaszok, URI-szűrő), a `compose.py` (esetek sorrendje, egy modellhívás) és a `messages.py` bővítése. A régi tesztek változtatás nélkül zöldek. Eltérés: a `prompts/summary.v1.md` fájlt a környezet nem engedte létrehozni (új `.md` írása tiltott), ezért a vezénylő hozza létre a megadott szöveggel; addig a prompt-fájlra támaszkodó tesztek `PromptNotFound`-dal buknak. Leggyengébb pont: a tények sablonszövege (`fact_not_found`) a valódi modellen még nincs mérve.
- 2026-12-14, vezénylő: átnézés. Javítva: a `compose` a `build_facts`-ot hívja (addig csak a tesztek használták); a hivatkozásszámok olvasása a T-20 kódjában van (`cited_numbers`), a `notice` az okok listáját is
  elfogadja; az `Answer` leírása; felesleges feltétel törölve; két új ellenőrzés a tesztekben (az ellenőrző a `tagged` utáni szöveget kapja; kihagyott készség a tényekbe sem kerül). Egy régi teszt törölve
  (`test_ac8_the_template_never_writes_a_percentage_or_an_order`): az AC-8 és AC-8b az ellenkezőjét kéri. 32 szándékos hibából 31-et elkapnak a tesztek, a 32. a törölt feltétel volt. A teljes tesztsor a `src` ideiglenes másolatán,
  helyettesítő prompttal zöld (6639); a repóban a `poe check` a prompt fájl nélkül piros. A javasolt prompt példamondata (`4 …[2]`) átment volna az ellenőrzőn, ha a modell lemásolja; a példa ezért `[31]`-re hivatkozzon, mert a legnagyobb sorszám 12.
- 2026-12-14, vezénylő: a `prompts/summary.v1.md` a felhasználó jóváhagyásával létrehozva (Q106); `poe check` zöld: 6639 teszt, 23 kihagyva (`embed`, `docker`, `network`, valódi modell).
- 2026-12-14, vezénylő: mérés a gemma3-mal (`spikes/summary-prompt/`). Foglalkozásnál a mostani prompttal 29 mondatból 14 marad meg, a `p3` változattal 47-ből 47. A `cv_match` összefoglalójában átcsúszik hamis mondat is (27-ből 6), mert az ellenőrző
  a számot a tényhez köti, nem a jelölthöz: Q107, Q108. Javítva: a leírás első mondata 300 karakter felett is bekerül a tényekbe (3039-ből 79 foglalkozásnál a leírás eddig teljesen kimaradt, és a modell kitalálta, mit csinál a szakma).
- 2026-12-14, vezénylő: Q107 és Q108 átvezetve, előbb a tesztek. A `cv_match`-ben nincs modellhívás, a `summary_requested` mező és a jelöltekről szóló tények törölve; a prompt a `p3` szöveg. Öt hosszú leírású foglalkozáson (köztük a „könyvelő”)
  a végleges prompttal 23 mondatból 23 marad meg, és a leírás a valódi leírásból jön.
- 2026-12-14, code-reviewer: a 7. csomag átnézve (T-19, T-21, Q102–Q108), ítélet: javítások után mehet. 24 szándékosan elrontott változatból 24-et elkaptak a tesztek.
- 2026-12-14, vezénylő: a megállapítások javítva, előbb a tesztek: egy URI vége nem marad bent önálló mondatként; a C++ és a C# külön név (T-18); ha döntés és olvasás is hiányzik,
  a mondat mindkettőt megmondja; teszt őrzi, hogy a valódi katalógusban minden foglalkozásnak van kötelező készsége; a T-05 kártya mezőlistája javítva. A linkkereső 20 017 valódi
  ESCO-névben és leírásban egyetlen szót sem nézett linknek. Nem változott: a „3. és 5. sora” alak helyes; a három hívás után is hiányos kinyerés gyorsítótárazása szándékos (ADR-013).
