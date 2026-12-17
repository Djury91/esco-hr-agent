# T-57 – A CV-illesztés felülete a kézi kipróbálás után

| Mező | Érték |
|---|---|
| Fázis | F5 (a felhasználó kézi tesztje, STATUS Q195, Q204) |
| Szelet | leadás előtti javítás |
| Méret | M |
| Típus | solo (a vezénylő csinálja, teszttel előbb) |
| Függ ettől | T-27, T-56 (ugyanazokat a fájlokat érinti, ezért a T-56 ágára épül) |
| Állapot | done |
| Ág | `fix/t-57-illesztes-felulet` |
| Design-hivatkozás | `docs/DESIGN.md` § 11.1, 11.2, 11.3; T-27 AC-2, AC-6, AC-9; STATUS Q204 |

## A gond

A felhasználó 2026-12-17-én a `docs/kiprobalas.md` 3. forgatókönyvét (CV-illesztés három jelölttel) próbálta végig
a valódi modellel. A folyamat működött, de a felület alig volt használható. A modellhez és a gráfhoz egyik észrevétel
sem nyúl; az API-hoz csak a duplikált feltöltés.

| # | Észrevétel | Ok |
|---|---|---|
| 1 | „18 / 22 átnézve”, pedig minden soron „Később” áll | A rádiógomb minden soron „Később” állásból indul, a már eldöntött („megvan”, „nem találtam rá bizonyítékot”) sorokon is. A 22 sorból csak 4 várt döntésre, a felület mégis 22 döntést sugallt. |
| 2 | A kérdés és a döntés összefolyik, nehezen olvasható | A sor neve, a CV-sor és a három gomb tagolás nélkül, két szűk oszlopban áll. |
| 3 | Görgetéskor a CV a sorok fölé szalad | Csak a CV-nek van saját görgetése; a sorok az oldallal együtt görögnek. |
| 4 | Egy kattintásra a képernyő fel-le ugrik | Minden kattintás újrafuttatja az oldalt. A jobb oldali paneleket egy-egy `st.empty()` hordozza, amelyet az újrafuttatás elején kiürít, és csak a végén rajzol újra. Illesztés után a RAG-panel a sok készségkereséssel magasabb a csevegésnél, így a kiürüléskor az alatta álló tábla felugrik, aztán visszaesik. |
| 5 | Illesztéskor „oldalt nagyon sok minden” jelenik meg | A RAG-panel a CV-k minden kifejezésének keresését külön táblával mutatja. |
| 6 | A nem talált készségek interjúkérdései összefolynak | A készség neve és a kérdés két egyforma szövegsor, tagolás nélkül. |
| 7 | Az első feltöltésnél „már fel van dolgozva” áll, ami megtévesztő | A bemutató CV-ket a `warm-cache` előre feldolgozta; a felirat nem mondja meg, mit jelent. |
| 8 | Ugyanaz a CV ötször feltölthető, és az összehasonlításban ötször szerepel; a hatodiknál jön csak hiba | Az API nem nézi, hogy a szöveg már fent van-e; a felület nem mutatja a korlátot. |
| 9 | Nem derül ki, mi a minta, miért van betűjel, mire valók az opcionális készségek, és hogyan azonosítható vissza a jelölt | Hiányzó magyarázatok a felületen és a kipróbálási leírásban. |

**Ami marad (a felhasználó döntése, Q204):** a „megerősítésre vár” sorokon semmi nincs előre bejelölve, és nincs
„mindent elfogadok” gomb. Ott ténylegesen dönteni kell; a gond csak az volt, hogy minden sor „Később” állásban
látszott.

## A megoldás

- **A tábla jelöltenként három részre bomlik:** felül, nyitva „Döntésre vár (n)” a „megerősítésre vár” sorokkal;
  alatta összecsukva „Nem találtam rá bizonyítékot a CV-ben (n)” és „Megvan (n)”, végül az opcionális készségek. A
  már eldöntött sorok gombja az állapotukat mutatja („Igen, bizonyítja” vagy „Nem bizonyítja”), „Később” nélkül;
  átfordítani továbbra is lehet, és a visszafordítás nem marad döntésként. A sor a mentésig abban a részben marad,
  ahol volt, nem ugrik el a kattintásra.
- **Állapotsor jelöltenként:** „A jelölt: 18 / 22 kötelező készség eldöntve, 4 vár döntésre.”; elmentetlen döntésnél
  „…, 1 elmentetlen döntés.”; ha semmi nem vár, de nincs mentve: „… 22 / 22 kötelező készség eldöntve, 3
  elmentetlen döntés: mentsd el.”; mentés után: „A jelölt: 22 / 22 kötelező készség eldöntve és elmentve.”
- **Egy sor egy keretes doboz:** a készség neve kiemelve, az állapota, a CV hivatkozott sora, majd a kérdés („Bizonyítja
  a CV ezt a készséget?”) a gombokkal.
- **Két külön görgethető ablak:** a sorok és a CV egymás mellett, egyforma rögzített magassággal. A gombok és az
  állapotsor fölöttük, mindig látszanak; az eredmény (lefedettség, interjúkérdések) alattuk.
- **A jobb oldali panelek rögzített magasságú, görgethető dobozban** vannak, így az újrarajzolás nem változtatja az
  oldal magasságát.
- **A RAG-panel** a foglalkozás keresését úgy mutatja, mint eddig; a CV-k kifejezéseinek készségkereséseit egy
  összecsukott részben, egyetlen táblában (kifejezés, első találat, hasonlóság, ítélet, találatok száma).
- **Az interjúkérdések** készségenként keretes dobozban: a készség neve kiemelve, alatta a kérdés.
- **Feltöltés:** a gyorsítótárban lévő CV-n „előre feldolgozva, nem kell rá várni”; a lista fejléce „Feltöltött
  önéletrajzok (3 / 5)”; ötnél a hozzáadás letiltva, az okkal együtt. A mintáknál a lista kiírja, melyik minta melyik
  betűjel (csak a böngészőben, a modellhez nem jut el). Az API a munkameneten belül visszautasítja ugyanazt a szöveget
  (a szóközök és sortörések különbsége nem számít): „Ez az önéletrajz már fel van töltve ebben a munkamenetben: A
  jelölt.”
- **Magyarázatok a felületen:** a minták, a betűjel és az anonimizálás, a megerősítés célja, az opcionális készségek
  (a sorrendet nem változtatják; az összehasonlító tábla „Opcionális” oszlopában jelöltenként látszik, hány van meg).
  A rendezést a táblában nem ígérjük: az oszlop szöveg („10 / 20”), a fejlécre kattintva betűrendben rendezne.
- **A `docs/kiprobalas.md`:** minden forgatókönyv elején „Mit tesztelünk, és miért”; a 3. forgatókönyv az új
  elrendezéssel és egy rövid úttal (2–3 sor alapos megnézése, a többire „A többi nem bizonyított”); a végén „Gyakori
  kérdések”.

## Elfogadási kritériumok

- **AC-1:** A „megerősítésre vár” sorok gombja „Később” állásból indul, három lehetőséggel; a „megvan” sor „Igen,
  bizonyítja”, a „nem találtam rá bizonyítékot” sor „Nem bizonyítja” állásban, két lehetőséggel. Ettől semmi nem lesz
  elmentetlen döntés; az átfordítás az, a visszafordítás megszünteti (`test_t57_…state…`).
- **AC-2:** A sorok jelöltenként „Döntésre vár (n)”, „Nem találtam rá bizonyítékot a CV-ben (n)”, „Megvan (n)” és
  „Opcionális készségek (n)” részben állnak; az első nyitva, a többi összecsukva (`test_t57_…groups…`).
- **AC-3:** Az állapotsor a fenti négy mondat egyike, a döntésekkel és a mentéssel együtt változik
  (`test_t57_…status…`).
- **AC-4:** A sor gombjainak felirata a kérdés; a készség neve kiemelve áll; az interjúkérdések készségenként külön
  dobozban, a névvel kiemelve (`test_t57_…question…`).
- **AC-5:** A RAG-panel a készségkereséseket egy összecsukott részben, egy táblában mutatja; a foglalkozás keresése
  változatlan (`test_t57_…rag…`).
- **AC-6:** A feltöltés felirata, a számláló, a korlát és a minta neve a listában; a magyarázó szövegek a mintáknál, a
  listánál, a táblánál, az opcionális készségeknél és az összehasonlításnál (`test_t57_…sidebar…`,
  `test_t57_…explain…`).
- **AC-7:** Az API ugyanazt a szöveget egy munkameneten belül 422-vel visszautasítja, a már feltöltött jelölt
  betűjelével; a szóközökben eltérő változatot is; más munkamenetben elfogadja (`test_t57_…duplicate…`).
- **AC-8:** A `docs/kiprobalas.md` és a DESIGN 11.1–11.3 a javításokat írják le.
- **AC-9:** A teljes `poe check` zöld; a felhasználó a felület újraépítése után böngészőben látja a javításokat,
  és a képernyő kattintásra nem ugrik.

## Napló

- 2026-12-17 13:50, vezénylő (a felhasználó döntése: Q204, „most már értem, akkor jó hogy nincs bejelölve semmi …
  mehet a javítás”, és a duplikált feltöltés kezelése): a kártya. A T-56 ágára épül, mert ugyanazokat a fájlokat
  érinti; a két javítást a felhasználó egy újraépítés után, egy körben nézi meg böngészőben.
- 2026-12-17 14:15, vezénylő:
  - **Teszt előbb:** a `tests/ui/test_cv_match_fixes.py` 22 tesztjéből 19 a javítás előtt bukott; a 3 zöld a
    megmaradó viselkedést védi (a várakozó sor „Később” állásból indul, az átfordított sor menthető, készségkeresés
    nélkül nincs összecsukott rész). A `tests/api/test_cv_upload.py` 3 új tesztjéből 2 bukott (a harmadik: más
    munkamenetben ugyanaz a szöveg elfogadható).
  - **A javítás után** a 22 + 3 új teszt zöld.
  - **Szándékosan átírt régi tesztek** (nem lazítás, a viselkedés változott):
    - a T-27 számlálója („átnézve”) az új állapotsorra;
    - a „minden sor Később állásból indul” teszt: csak a várakozó sor indul onnan, az eldöntött az állapotát mutatja;
    - a mentés után eldöntött sor gombja „Nem bizonyítja”, nem „Később”;
    - a készség neve kiemelve (`**név**`) áll, nem sima szövegként;
    - az oldalsáv két felirata („előre feldolgozva, nem kell rá várni”, a minta neve a listában);
    - a T-22 BOM-tesztje ugyanazt a CV-t két alakban töltötte fel egy munkamenetbe: most két munkamenetbe, mert
      ugyanaz a szöveg egy munkamenetben másodszor jogosan 422.
  - A felület tesztjei és mypy a felületen és az API-n tiszták; `tests/docs` 38 passed.
  - **AC-8:** a `docs/kiprobalas.md` (minden forgatókönyv elején „Mit tesztelünk, és miért”, a 3. és a 9.
    forgatókönyv az új viselkedéssel, „Gyakori kérdések”) és a DESIGN 11.1–11.3, 20.1 frissítve.
  - **Egy ígéretet kihagytam:** az összehasonlító tábla „Opcionális” oszlopa szöveg („10 / 20”), a fejlécre
    kattintva betűrendben rendezne; ezért a felület nem ígér rendezést, csak kimondja, mit mutat az oszlop.
  - **A képernyő ugrálásának oka** a kódból következtetve: a panelek `st.empty()` helye az újrafuttatás elején
    kiürül. A javítást (rögzített magasságú dobozok) csak a böngészős próba igazolja (AC-9).
- 2026-12-17 22:20, vezénylő: **lezárva.** A teljes `poe check` a T-58 ágán, amely a T-56 és a T-57 commitjait is
  tartalmazza, zöld: ruff, formázás, mypy (390 fájl), 10 882 passed, 35 deselected (8 perc 33 mp). A böngészős próba:
  a felhasználó a T-58 ágából újraépített felületen, mock módban próbálta végig (2026-12-17 21:30–22:15; előtte a
  valódi modellel, a javítások előtti `main` kódjával az 1–11. forgatókönyvet), és jóváhagyta (Q195: „kész, tetszenek
  a javítások, sokkal emberibb, sokkal használhatóbb”). Az AC-9-ből a `poe check` és a böngészős jóváhagyás
  teljesül; a második felét (a képernyő kattintásra nem ugrik) a felhasználó külön nem erősítette meg, a valódi
  modelles felület újraépítése után megnézheti.
- 2026-12-17 22:35, vezénylő: a felhasználó válasza a nyitott tételekre, köztük a képernyő ugrálására a valódi
  modelles felületen: „Minden ok” (STATUS Q207).
