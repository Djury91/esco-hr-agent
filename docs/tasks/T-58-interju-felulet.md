# T-58 – A CV-k készségei, az interjú és a kipróbálási leírás a kézi kipróbálás után

| Mező | Érték |
|---|---|
| Fázis | F5 (a felhasználó kézi tesztje, STATUS Q195) |
| Szelet | leadás előtti javítás |
| Méret | M |
| Típus | solo (a vezénylő csinálja, teszttel előbb) |
| Függ ettől | T-36, T-57 (ugyanazokat a fájlokat érinti, ezért a T-57 ágára épül) |
| Állapot | done |
| Ág | `fix/t-58-interju-felulet` |
| Design-hivatkozás | `docs/DESIGN.md` § 11.1, 11.2, 11.3; T-36 AC-1, AC-7, AC-9 |

## A gond

A felhasználó 2026-12-17-én a `docs/kiprobalas.md` 4–6. forgatókönyvét próbálta végig a valódi modellel (a `main`
kódjával, a T-56 és a T-57 még nincs a felületen). A 4. forgatókönyvben nem talált újabb hibát.

| # | Észrevétel | Ok |
|---|---|---|
| 1 | A „CV-k készségei” után a RAG-panel megint tele van készségleírással; nem derül ki, mire való és melyik jelöltre vonatkozik | A T-57 a készségkereséseket már egy összecsukott táblába teszi, magyarázattal; a jelöltet viszont a keresés nem hordozza, és a magyarázat csak az illesztésről szól. |
| 2 | „A CV-k készségei” alatt a leírások egybefolynak | Minden javasolt készség és minden CV-sor egyforma szövegsor, tagolás nélkül. |
| 3 | A jóváhagyásnál a levél részei kicsit összefolynak | A címzett, a tárgy és az ellenőrzött időpont felirat- és szövegsorok, keret nélkül, a levél mezője fölött. |
| 4 | Nem egyértelmű, melyik a „Jóváhagyás” rész, és hova kell írni | A leírás a részt nevezi meg, nem a mezőt („A levél szövege (szerkeszthető)”). |
| 5 | Nem található a „Kimenő levelek (mock)” fül, és nem derül ki, mi a teendő küldés után | A fül a csevegés alatti fülsorban van, az „Interjú” mellett; a felület küldés után nem mutat rá. A leírás azt ígéri, hogy a listában a levél szövege is látszik, pedig az API tervezetten csak a tárgyat, az időpontot, a címzett helyettesítőjét és a küldés idejét adja ki (DESIGN 11.1). |
| 6 | Mit jelent a „hosszú önéletrajz” és a „tizenöt tapasztalati sor”? | A minta leírása a 15-ös korlátot nevezi meg, de nem mondja ki, hogy ez egy modellválasz legfeljebb 15 készségtalálata, nem a CV hossza. |
| 7 | A kipróbálási leírás legyen magyarázatból és Given–When–Then (Cucumber) lépésekből álló | Felhasználói kérés. |
| 8 | (6. forgatókönyv, második kör) Az átírt „Időpont:” sorral a „Jóváhagyom és elküldöm” után „nem történik semmi” | Az API elutasítja (422), és a felület ki is írja, de csak a csevegés alatt, a lap tetején; az „Interjú” fül gombjai messze vannak tőle. |
| 9 | Elutasítás után nem jelenik meg „A meghívót nem küldtem el.” | Ugyanaz: a válasz a csevegésbe kerül, a gomb mellé nem. |
| 11 | (mock mód) A kimenő levelek listája megnyitáskor üres, és csak egy küldés után jelenik meg az összes levél | A T-36 szerint a lista csak a gombra vagy küldés után töltődik be; a felhasználó azt kéri, hogy előre betöltődjön. |
| 10 | A 7–11. forgatókönyv leírása pontatlan: a feladaton kívüli kérésnél a „Tervezés” lefut; új munkamenetnél a kimenő levelek listája nem változik látványosan, az interjú-beállítások egy része megmarad; a PDF/Word feltöltés hiányzik | A leírás nem mondta ki, mi a helyes viselkedés. |

A hosszú CV és a token-számok elméleti magyarázata a felhasználó privát felkészítő anyagába kerül (nem a repóba).

## A megoldás

- **A RAG-panel készségkereséseinek táblája** első oszlopként a jelöltet is mutatja („Jelölt”). Az API `rag`
  eseménye új mezőt kap (`alias`): a jelölt betűjelét, ha a keresés egy jelölt értékeléséből jött (a csomópont
  frissítése pontosan egy jelöltet hoz), különben `null`. A magyarázat az illesztést és a „CV-k készségei” kérést is
  megnevezi.
- **„A CV-k készségei”:** minden javasolt készség keretes dobozban, a neve kiemelve, alatta a „javaslat” jelölés és a
  bizonyító CV-sorok; az ESCO-készség nélküli kifejezések egy külön dobozban. A bevezető mondat megmondja, mi a lista.
- **A jóváhagyás:** a címzett és a tárgy egy dobozban, az ellenőrzött időpont egy másikban; alatta a levél mezője. A
  bevezető megnevezi a mezőt.
- **Az interjú-lap:** a javasolt időpontok egy dobozban, minden kérdés külön dobozban.
- **Küldés után** a lap megmondja, hol a levél: „A „Kimenő levelek (mock)” fülön látod, az „Interjú” fül mellett.”
  A kimenő levelek magyarázata kimondja, hogy a levél szövegét és a címet a lista nem mutatja.
- **A minta leírása** („Zsigmond Tünde, könyvelő”) kimondja, mit jelent a hossz.
- **A levélről hozott döntés eredménye** (az API elutasító oka vagy a futás válasza) a gombok alatt is megjelenik,
  az „Interjú” fülön, nem csak a csevegésben; a következő kérés eltünteti. Más kérés hibája nem kerül a fülre.
- **A kimenő levelek listája** az oldal megnyitásakor egyszer betöltődik (és küldés után újra); egy sikertelen
  olvasást nem ismétel minden újrarajzoláskor, csak a gomb.
- **A `docs/kiprobalas.md`:** minden forgatókönyv egy magyarázatból és egy Gherkin-blokkból áll (`# language: hu`:
  Adott = Given, Amikor = When, Akkor = Then, És = And). A „Gyakori kérdések” a hosszú CV-vel, a tokenekkel, a levél
  mezőjével és a kimenő levelekkel bővül.

## Elfogadási kritériumok

- **AC-1:** A RAG-panel készségkeresési táblájának első oszlopa „Jelölt”; a magyarázat az illesztést és a „CV-k
  készségei” kérést is megnevezi (`test_t58_…rag…`).
- **AC-2:** Az API `rag` eseménye `alias` mezőt hordoz: a jelölt értékeléséből jött keresésnél a jelölt betűjele, a
  foglalkozás keresésénél `null` (`test_t58_…alias…`).
- **AC-3:** „A CV-k készségei” alatt minden javasolt készség külön keretes dobozban áll, a neve kiemelve, „javaslat”
  jelöléssel és a CV-soraival; az ESCO-készség nélküli kifejezések külön dobozban (`test_t58_…skills…`).
- **AC-4:** A jóváhagyásnál a címzett és a tárgy, valamint az ellenőrzött időpont külön dobozban áll; a bevezető
  megnevezi a levél mezőjét (`test_t58_…approval…`).
- **AC-5:** Az interjú-lap időpontjai egy dobozban, a kérdései külön dobozokban; küldés után a lap a „Kimenő levelek
  (mock)” fülre mutat; a kimenő levelek magyarázata kimondja, mit nem mutat a lista (`test_t58_…sheet…`,
  `test_t58_…outbox…`).
- **AC-6:** A `docs/kiprobalas.md` minden forgatókönyve magyarázat + Gherkin-blokk; a 5. és a 6. forgatókönyv a fenti
  pontosításokkal; a „Gyakori kérdések” bővül. A DESIGN 11.1–11.3 a változásokat írja le.
- **AC-7:** A teljes `poe check` zöld; a felhasználó a felület újraépítése után böngészőben látja a javításokat.
- **AC-8:** Az elutasított jóváhagyás oka (például az átírt időpont-sor), az elutasítás és a küldés válasza az
  „Interjú” fülön, a gombok alatt is megjelenik; a levél elutasított jóváhagyás után nyitva marad a javítással; a
  következő kérés eltünteti; egy másik kérés hibája nem kerül a fülre (`test_t58_…tab_of_the_letter…`,
  `test_t58_the_answer_of_a_decision_leaves_with_the_next_request`).
- **AC-9:** A `docs/kiprobalas.md` 6–11. forgatókönyve a második kör szerint: a gombnyomás eredményének helye, a
  másik időpont kérése, a mock naptár korlátja, a „Tervezés” a feladaton kívüli kérésnél, a fájltípusok, az új
  munkamenet hatása a kimenő levelekre és a beállításokra. A README „Továbbfejlesztés” a PDF/Word feltöltéssel és
  az időpont lefoglalásával bővül.
- **AC-10:** A kimenő levelek listája az oldal megnyitásakor kattintás nélkül betöltődik, egy újrarajzolás nem
  olvassa újra; egy sikertelen első olvasás hibát mutat a fülön, és nem ismétlődik, a „Lista frissítése” újra
  próbálja (`test_t58_the_outbox_lists_the_letters_when_the_page_opens`,
  `test_t58_a_failed_first_read_is_said_once_and_the_button_tries_again`).

## Napló

- 2026-12-17 16:55, vezénylő (a felhasználó 4–6. forgatókönyvről szóló észrevételei): a kártya. A T-57 ágára épül,
  mert ugyanazokat a fájlokat érinti; a három javítást (T-56, T-57, T-58) a felhasználó egy újraépítés után, egy
  körben nézi meg böngészőben.
- 2026-12-17 17:10, vezénylő:
  - **Teszt előbb:** a `tests/ui/test_interview_fixes.py` 15 tesztjéből 12 a javítás előtt bukott; a 3 zöld a
    megmaradó viselkedést védi (küldés előtt nincs utalás a kimenő levelekre, küldés után a lista kattintás nélkül
    frissül, esemény nélküli jelöltnél üres a cella). A `tests/api/test_messages_sse.py` új tesztje és a `rag`
    esemény mezőlistáját ellenőrző régi teszt bukott.
  - **A javítás után** az új tesztek zöldek; `tests/ui` 566 passed (a régi tesztek átírása után), `tests/api` és
    `tests/evaluation` 895 passed, mypy a felületen és az API-n tiszta.
  - **Szándékosan átírt régi tesztek** (nem lazítás, a viselkedés változott):
    - a `rag` esemény mezőlistája az `alias` mezővel bővült (T-23 AC-2);
    - a T-57 készségkeresési táblája az első „Jelölt” oszloppal és az új magyarázattal;
    - „A CV-k készségei” tesztjei a nevet kiemelve (`**név**`) keresik, a „javaslat” jelölést feliratként; a
      negatív teszt (más futás nem rajzol listát) a kiemelt neveket és a jelölést nézi, különben üresen menne át.
  - **A minta leírása** (`data/synthetic/cvs/manifest.yaml`, cv-06) kimondja, hogy a 15 egy válasz találatainak
    felső korlátja, és hogy a CV hossza a 6000 karakteres korlát alatt van. A gyorsítótár kulcsa a CV szövege, a
    leírás nem része, így a `warm-cache` eredménye érvényes marad.
  - **Egy elvárást javítottam:** a 6. forgatókönyv azt ígérte, hogy a kimenő levelek listáján a levél szövege is
    látszik. Az API ezt tervezetten nem adja ki (DESIGN 11.1, `OutboxEntryView`); a leírás most ezt mondja, és a
    felület is kimondja.
  - **AC-6:** a `docs/kiprobalas.md` magyarázat + Gherkin szerkezetű, a „Gyakori kérdések” négy új kérdéssel; a
    DESIGN 11.1 és 11.2 frissítve.
- 2026-12-17 20:40, vezénylő (a felhasználó 6–11. forgatókönyvről szóló második köre; a futó felület még a `main`
  kódja, ezért a 9. forgatókönyv 5 CV-s korlátja és a „már fel van töltve” üzenet, amelyek a T-57-ben készültek,
  ott még nem működhettek):
  - **Teszt előbb:** a `tests/ui/test_interview_fixes.py` 5 új tesztjéből 3 a javítás előtt bukott (az időpont-sor
    elutasítása, az elutasítás és a küldés válasza nem volt az „Interjú” fülön). A 2 zöld a megmaradó viselkedést
    védi: a következő kérés után nincs régi válasz a fülön, és más kérés hibája nem kerül oda.
  - **A javítás:** `UiData.decision_note` (`DecisionNote`), amelyet a `chat.run_pending` tölt egy jóváhagyási
    folytatás végén (az API hibája, különben a futás utolsó válasza), a `_queue` töröl, és az `interview.render` a
    gombok alatt rajzol. A csevegés ugyanúgy mutatja, mint eddig.
  - **AC-9:** a `docs/kiprobalas.md` 6–11. forgatókönyve, a README „Továbbfejlesztés” két új ponttal (PDF/Word, az
    időpont lefoglalása), a DESIGN 11.2 egy mondattal.
- 2026-12-17 21:25, vezénylő (Q205): a README „A RAG-algráf” szakasza az önálló ellenőrzés három szintjével. Egy
  pontatlanságot javítottam a második kör leírásában: az API szöveges PDF-et már olvas (T-34), csak a felület
  feltöltője kínál `.txt` és `.md` fájlt (a T-26 a T-34 előtt készült); a README „Továbbfejlesztés” és a
  `docs/kiprobalas.md` 9. forgatókönyve most ezt mondja.
- 2026-12-17 22:00, vezénylő (AC-10, a felhasználó észrevétele a mock módban: a kimenő levelek listája megnyitáskor
  üres):
  - **Teszt előbb:** 2 új teszt és a T-36 AC-9 egy átírt tesztje bukott a javítás előtt.
  - **Szándékosan átírt régi tesztek** (a viselkedés a felhasználó kérésére változott): a T-36 AC-9 tesztje eddig azt
    rögzítette, hogy a lista csak kérésre töltődik be; most azt, hogy megnyitáskor egyszer, és egy újrarajzolás nem
    olvassa újra. A küldés utáni és az elutasítás utáni olvasást mérő három teszt (T-36 AC-9, Q136) a megnyitáskori
    olvasáshoz képest számol. A hamis API alapból üres postaládát ad (`[]`); a `None` továbbra is hibát jelent.
  - **A javítás:** `interview._outbox_due`: a lista akkor olvasandó, ha küldés után elavult, vagy még sosem olvasták
    és nem volt hiba. A `tests/ui` 573 passed.
- 2026-12-17 22:20, vezénylő: **lezárva.** A teljes `poe check` a T-58 ágán, amely a T-56 és a T-57 commitjait is
  tartalmazza, zöld: ruff, formázás, mypy (390 fájl), 10 882 passed, 35 deselected (8 perc 33 mp). A böngészős próba:
  a felhasználó a T-58 ágából újraépített felületen, mock módban próbálta végig (2026-12-17 21:30–22:15; előtte a
  valódi modellel, a javítások előtti `main` kódjával az 1–11. forgatókönyvet), és jóváhagyta (Q195: „kész, tetszenek
  a javítások, sokkal emberibb, sokkal használhatóbb”). Az AC-7 teljesül.
