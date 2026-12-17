# T-53 – A CV-illesztés és az interjú az üzenettel keres, ha a munkakörnév nincs benne

| Mező | Érték |
|---|---|
| Fázis | F5 (a T-52 nyitott pontja, STATUS Q200) |
| Szelet | leadás előtti javítás |
| Méret | S |
| Típus | solo (a vezénylő csinálja, teszttel előbb) |
| Függ ettől | T-52 |
| Állapot | done |
| Ág | `fix/t-53-kereses-uzenettel` |
| Design-hivatkozás | `docs/DESIGN.md` § 4.2 (`resolve_occupation`), 6.1; STATUS Q96, Q198, Q200 |

## A hiba

A T-52 óta a tervező munkakörneve két esetben számít: ha szerepel a felhasználó üzenetében, vagy ha a keresés
is megtalálta a foglalkozását (`proposed_terms`). A `cv_match` és az `interview_prep` keresése azonban magával
a tervező munkakörnevével indult (`_query`, `src/esco_hr_agent/graph/nodes/resolve.py`), nem az üzenettel.

**Mi történt:** egy önmagában keresett munkakörnév mindig megtalálja a saját foglalkozását. Ezen a két úton
ezért a T-52 ellenőrzése üres volt. Ha a tervező téves nevet adott (a T-52 esete: a „recepciós” promptpélda egy
bolti eladó leírására), az a lista élére került. A rendszer ilyenkor is visszakérdezett (Q96), de a lista első
helye téves volt.

**Miért nem mérte az értékelés:** a C–F kérdéseiben a tervező munkakörneve mindig benne van az üzenetben. Ezt a
négy éjszakai futás nyers eredményei igazolják (lásd a naplót).

## A megoldás

Ha a tervező munkakörneve nincs az üzenetben, a `cv_match` és az `interview_prep` is az üzenettel keres, mint a
`job_profile`. A név ilyenkor is javaslat marad (`proposed_terms`): akkor kerül a lista élére, ha az üzenet
keresése is megtalálta a foglalkozását. Ha a felhasználó maga írta a nevet (ragozva is, `job_title_in_text`),
a keresés szövege továbbra is a rövid munkakörnév (T-06).

## Elfogadási kritériumok

- **AC-1:** A `cv_match` és az `interview_prep` az üzenettel keres, ha a tervező munkakörneve nincs benne. Ha a
  keresés nem találta meg a foglalkozását, a név nem nevez meg semmit: az ítélet nem `exact`, a foglalkozás nincs
  a lehetőségek között. A `cv_match` kérdése ugyanaz, mint a `job_profile`-é ugyanarra az üzenetre és tervre.
  Kinyerés nem indul. Tesztek: `test_t53_a_title_that_is_not_in_the_message_is_not_the_search_text` a
  `tests/graph/test_cv_match_e2e.py`-ban és a `tests/graph/test_interview_e2e.py`-ban; a javítás előtt buktak.
- **AC-2:** Az üzenetben szereplő munkakörnév továbbra is a keresés szövege
  (`test_t53_a_title_in_the_message_stays_the_search_text`).
- **AC-3:** Ha az üzenet keresése is megtalálta, a tervező neve a lista élére kerül, és a rendszer kérdez (Q96)
  (`test_t53_a_misread_title_the_message_search_also_finds_heads_the_list_and_asks`; a javítás előtt bukott,
  mert a keresés a névvel indult).
- **AC-4:** A teljes `poe check` zöld.
- **AC-5:** Az értékelés kérdéseinek útját nem érinti: a négy éjszakai futás (`t52-base-1`–`t52-base-3`,
  `t52-qwen3`) minden `cv_match` és `interview_prep` kérdésében a tervező neve az üzenetben van, vagy nincs
  név. Ezért újramérés nem kell.

## Napló

- 2026-12-17 07:10, vezénylő: a felhasználó döntése: Q200, „a te javaslatod”. A kártya a Q200 javaslatából.
  - **Teszt előbb:** három új teszt bukott az eredeti kódon, mind ugyanazon a ponton: a keresés a „szakács”
    szóval indult, nem az üzenettel. Az AC-2 tesztje az eredeti kódon is zöld; ez a meglévő viselkedést
    rögzíti. Az `interview_rig` új, választható `scripted` paramétert kapott, mint a `match_rig`.
  - **Az összevetés alapja:** a `cv_match` munkakörnév nélkül nem keres, hanem munkakört kér. Ezért az AC-1
    tesztje a `job_profile` kérdésével veti össze, nem egy név nélküli tervvel.
  - **A javítás:** a `_query` egy feltétellel bővült. Ha a név nincs az üzenetben, a keresés szövege a
    maszkolt üzenet.
  - **AC-5, a nyers eredményekből:** egy szkript minden futás minden kérdésére összeveti a tervező nevét
    (`plan.job_title`) az eval-kérdés üzenetével (`job_title_in_text`). 24 `cv_match`/`interview_prep`
    kérdés (4 futás × 6), 0 olyan, amelyen a javítás változtatna. A foglalkozás-keresés szövege mind a 23
    névvel bíró esetben a tervező neve volt („bébiszitter”, „fényképész”, „kertészt”, „pincér”,
    „pizzasütő”, „masszőr”); a qwen3 E1-ében nincs név és nincs foglalkozás-keresés.
  - **Két régi teszt** (AC-13 a két választással és AC-14 „egyik sem”) ugyanazt a munkakörnév nélküli
    üzenetet küldi a `cv_match`-nek, és arra épített, hogy a keresés a „szakács” szóval indul. A hamis
    kereső most az üzenetre ad ugyanolyan találatot; az elvárások nem változtak. A T-52-ben a profil-ágnál
    ugyanígy jártunk el.
  - **AC-4:** a teljes `poe check` zöld (10815 passed, 35 deselected, 517 s; ruff, formázás 608 fájl, mypy
    387 fájl).
  - **Böngészős próba:** a T-54 után, közös képpel (lásd lent). Összevonva: #39, `729afe2`.
  - **Leggyengébb pont:** a javítást csak a hamis keresőn látjuk. A valódi modellen a téves név ezen az
    úton nem fordult elő, ezért mérni sem tudjuk; a tesztek a mechanizmust rögzítik, nem a gyakoriságát.
- 2026-12-17 07:56–08:03, vezénylő, böngészős próba a termék-stacken (`main` `6dc3fc2`, gemma3, a termék
  alapbeállításai; Playwright és Edge). A szkript és a képek a vezénylő munkamappájában vannak.
  - **Az „a” lépés:** egy bemutató CV (Barta Noémi, bolti eladó) mellett munkakörnév nélküli kérdés: „Mennyire
    illik a jelölt egy olyan munkára, ahol vásárlókat kell kiszolgálni, a pénztárgépet kezelni és a polcokat
    feltölteni?”
    - **A tervező:** az API-n megismételve `cv_match` és „recepciós”. Ez ugyanaz a promptpélda, mint a T-52
      hibájában, most a CV-illesztés útján.
    - **A javítás hatása:** a keresési panel szerint a foglalkozás-keresés az üzenettel futott. A recepciós
      nincs a lehetőségek között, a rendszer kérdez. A régi kód a „recepciós” szóval keresett volna; egy
      „recepciós” szót tartalmazó üzenet keresésének mind az öt találata recepciós-foglalkozás volt
      (egészségügyi, állatorvosi rendelői, szépségszalonbeli…).
    - **A lehetőségek viszont gyengék:** bútor-disztribúciós vezető, irodagép-kölcsönzői munkatárs, pékbolti
      eladó, irodagép-nagykereskedő, régiségkereskedő. A „bolti eladó” nincs köztük: a kérdés szavai („mennyire
      illik a jelölt”) rontják a keresést. A „pékbolti eladó” választása után az illesztés lefutott (a CV a
      gyorsítótárból jött).
  - **A „b” lépés:** új lap, ugyanaz a CV, a munkakörnév az üzenetben: „Mennyire illik a jelölt a bolti eladó
    munkakörre?” A tervező munkakörnév nélkül tért vissza, és a rendszer munkakört kért; keresés nem volt.
    - **Megismételve az API-n** CV-vel és CV nélkül is: `cv_match`, `job_title: null`. Ezt a T-53 nem
      érinti: név nélkül a régi kód is munkakört kér.
    - **Az ok a `plan.v1` promptban van.** A válaszminta `"job_title": null`, a két példa „pék” és
      „recepciós”. Az eval `cv_match`/`interview_prep` kérdései mind leíró mondattal kezdődnek („Masszőrt
      keresünk…”, „Két jelölt jelentkezett pizzasütőnek…”); ezeken a gemma3 jó nevet ad.
  - **Hova került:** README-korlát; a prompt cseréje a továbbfejlesztés közé (új mérést kérne). A döntés a
    felhasználóé (STATUS Q202).
