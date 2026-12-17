# T-58 – A CV-k készségei, az interjú és a kipróbálási leírás a kézi kipróbálás után

| Mező | Érték |
|---|---|
| Fázis | F5 (a felhasználó kézi tesztje, STATUS Q195) |
| Szelet | leadás előtti javítás |
| Méret | M |
| Típus | solo (a vezénylő csinálja, teszttel előbb) |
| Függ ettől | T-36, T-57 (ugyanazokat a fájlokat érinti, ezért a T-57 ágára épül) |
| Állapot | in_progress |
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
