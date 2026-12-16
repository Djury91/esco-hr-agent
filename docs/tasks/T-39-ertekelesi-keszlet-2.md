# T-39 – Értékelő készlet II: C és D kérdések, CV-k és gold készségek

| Mező | Érték |
|---|---|
| Fázis | F4 |
| Szelet | 3. szelet (mérés és dokumentáció) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-38 |
| Állapot | implemented |
| Ág | `feat/t-39-ertekelesi-keszlet-2` |
| Design-hivatkozás | `docs/DESIGN.md` § 15.1 (C, D), 15.2, 11.3 (ember nélküli kliensek); ADR-013; STATUS Q42, Q49, Q81 |

## Cél

Elkészül a C (3) és a D (2) kategória: kilenc szintetikus CV, CV-nkénti gold készség-URI-halmazokkal és a D
kérdések gold jelöltsorrendjével. Ezzel a 16 kérdés teljes.

## Hatókör

Módosítható fájlok:

- `eval/questions.hu.yaml` (a C és D kérdések), `eval/README.md`
- `data/synthetic/eval/cvs/` (C: 3 CV; D: 2 × 3 CV), `data/synthetic/eval/manifest.yaml`,
  `data/synthetic/eval/gold_skills.yaml`
- `tests/evaluation/test_questions_complete.py`, `tests/evaluation/test_gold_skills.py`,
  `tests/evaluation/test_leakage.py` (bővítés a kilenc CV-vel)

Nem része a kártyának:

- A mérőkód (T-40, T-41).

## Elfogadási kritériumok

- **AC-1:** A teljes készlet 16 kérdés: A 4, B 2, C 3, D 2, E 2, F 3; a teszt számolja.
- **AC-2 (C, 3 kérdés):** `intent: cv_skills`, egy CV-vel; `gold.skill_uris`: a CV-ből valóban kiolvasható
  készségek ESCO-URI-halmaza (3–10 URI egy CV-re; a teszt nem enged üreset).
- **AC-3 (D, 2 kérdés):** `intent: cv_match`, 3-3 CV, egy foglalkozás (`gold.occupation_uri`); `gold.covered_essential`
  jelöltenként (a megerősítés utáni kötelező lefedettség alapja: a CV által valóban bizonyított kötelező
  készség-URI-k), és `gold.order` a várt jelöltsorrend (kötelező lefedettség szerint csökkenő; holtverseny
  megjelölve).
- **AC-4:** A D két kérdésében a jelöltek lefedettsége egyértelműen eltér (legalább az egyik kérdésben a három
  jelölt lefedettsége páronként különbözik, a másikban van holtverseny), hogy a sorrend és a holtverseny
  kezelése is mérhető legyen.
- **AC-5 (negatív, gold érvényes):** Minden gold készség-URI létezik a valódi snapshotban; a `covered_essential`
  URI-k a D foglalkozás **kötelező** készségei közül valók; a C gold URI-k mind `skill` fajtájúak.
- **AC-6 (negatív, evidencia):** Minden gold készséghez van legalább egy CV-sor, amely bizonyítja (a
  `gold_skills.yaml` megadja a CV-sort sorszámmal); a teszt ellenőrzi, hogy a sorszám létezik a CV-ben.
- **AC-7 (negatív, szivárgás és fejlesztői készlet):** A T-38 szivárgás-tesztje (prompt, fixture, bemutató CV, M1
  CV-k, T-25 foglalkozások) a kilenc új CV-re is lefut és zöld.
- **AC-8:** A CV-k szintetikusak (T-25/T-38 szabályai: kitalált adatok, `example.invalid`, ≤ 5 500 karakter,
  maszkolás után ≤ 6 000), és mindegyik tartalmaz legalább 10 készséget kifejező sort.
- **AC-9:** A D kérdések CV-i között van olyan sor, amelyet a pontos címkeegyezés elkap, és olyan, amelyhez
  a megerősítés kell (a `gold_skills.yaml` jelöli: `match: exact|needs_confirmation`), hogy a megerősítési lista
  szerepe mérhető legyen.
- **AC-10:** Az `eval/README.md` a teljes 16 kérdésre kiegészül (kategória, darabszám, mit mér).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/evaluation/test_questions_complete.py` | 4/2/3/2/2/3 | mock |
| AC-2 | `tests/evaluation/test_gold_skills.py` | C gold mérete | mock |
| AC-3 | `tests/evaluation/test_gold_skills.py` | D gold mezői | mock |
| AC-4 | `tests/evaluation/test_gold_skills.py` | lefedettségek páronként; holtverseny | mock |
| AC-5 | `tests/evaluation/test_gold_skills.py` | URI-k a valódi snapshotban; kötelező/opcionális | mock |
| AC-6 | `tests/evaluation/test_gold_skills.py` | evidencia-sor létezik | mock |
| AC-7 | `tests/evaluation/test_leakage.py` | 15 eval CV | mock |
| AC-8 | `tests/evaluation/test_gold_skills.py` | hossz; sorok | mock |
| AC-9 | `tests/evaluation/test_gold_skills.py` | `match` jelölések | mock |
| AC-10 | `tests/evaluation/test_questions_complete.py` | README | mock |

## Megjegyzések az implementálónak

- A gold készségeket a CV **szövege** határozza meg, nem az, hogy mit talál meg a rendszer: a gold címkézése
  a rendszer kimenetének ismerete nélkül történjen (ADR-013: a címkék egy szerzőtől származnak, ezt a README
  mondja ki; a második, vak címkézés a jövőbeli munka).
- A D foglalkozását úgy válaszd, hogy a kötelező készségek száma legalább 8 legyen (a megerősítési lista
  érdemben nagy legyen).
- A kategóriák és a becsült idő: 15.4 (C 3 × 142 s, D 2 × 387 s); ne készíts hosszabb CV-t a 6 000 karakteres
  korlátnál.

## Napló

- 2026-12-15, implementáló (solo), `implemented`:
  - **Mi készült.** `eval/questions.hu.yaml` (C1–C3, D1–D2; most 16 kérdés), `data/synthetic/eval/cvs/` kilenc új CV (`eval-c1..c3`, `eval-d1-a..c`, `eval-d2-a..c`), `manifest.yaml`, `gold_skills.yaml` (62 bizonyító sor: CV, készség-URI, címke, a guard számozta sor, `match`), `eval/README.md` (a 16 kérdés táblája, a gold egy-szerzős jellege). `evaluation/questions.py`: `CvSkillsGold` (3–10 különböző készség-URI), `MatchGold` (egy foglalkozás, `covered_essential` CV-nként, `order` mint holtversenyt jelölő csoportok; `problems` ellenőrzi a CV-kört, a duplát, a sorrend szigorú csökkenését és a csoporton belüli egyenlőséget), kategóriánkénti CV-szám (C 1, D 3), `Question.gold_skill_uris`, `gold_problems` kiterjesztése (C: készség-fajta; D: a kötelező készségek közül való-e), `GoldSkill`, `load_gold_skills`, `gold_skill_problems`.
  - **A gold döntései** (a `note` is leírja; a CV szövegéből, a rendszer kimenetének ismerete nélkül). C1 cukrász, C2 állatgondozó, C3 karbantartó: egyenként tíz készség, mindegyiket egy sor bizonyítja (4–5 címkével kezdődő `exact`, 5–6 körülírt `needs_confirmation`); a CV a felsorolton kívül nem fejez ki más készséget, hogy a gold közel teljes legyen. D1 bébiszitter (10 kötelező készség): három CV 8, 5 és 2 kötelező készséget bizonyít, páronként eltérő, holtverseny nincs, a `cv_ids` sorrendje nem a gold sorrendje. D2 fényképész (16 kötelező készség): 7, 7 és 3; az első két jelölt holtversenyben (egyik 4 címkés + 3 körülírt sor, a másik 3 + 4), a harmadik utolsó. A foglalkozások (cukrász, állatgondozó, karbantartó, bébiszitter, fényképész) nem azonosak a bemutató, az M1 és az A–F kérdések foglalkozásaival (a teszt a jegyzékekből olvassa).
  - **Mérések (nem a gold választása).** A valódi `guard_input`-tal és címkeegyezéssel, modell nélkül: minden D CV-ben a megerősített kötelező készségek száma pontosan a `exact` bejegyzések száma; minden `exact` sor feje (kettőspontig) pontos címke, minden `needs_confirmation` soré nem. Az első futás egy valódi hibát talált: a „tizenéves” szót a maszkolás `[ÉLETKOR_1]éves`-re cserélte, és a sort a kinyerés eldobta (a CV-t átírtam, nem a tesztet).
  - **Eltérések a kártyától.** (1) A D gold `occupation_uris` egy elemmel, nem `occupation_uri` (az A/E/F gold és a `gold_uris` gép ezt használja). (2) A `gold.order` csoportok listája (`[[a, b], [c]]`), a holtverseny a csoport. (3) A kilenc CV mellett összesen 14 eval CV van (T-38: 5), a kártya „15 eval CV”-je a T-38 hat CV-jével számolt (lásd a T-38 naplóját). (4) A C kérdések goldjának nincs foglalkozása, ezért a T-38 `test_ac8_every_cv_belongs_to_the_occupation…` tesztjében a foglalkozás nélküli kérdést átlépem (`test_gold_in_catalogue.py`, a kártya fájllistáján kívül; a T-38 `test_ac1_the_categories_c_and_d_wait…` helyére két új séma-teszt került a `test_questions_schema.py`-ban, ahogy a vezénylő kérte). (5) A szivárgás-teszt a gold készség-URI-kat is keresi (`Question.gold_skill_uris`); küszöböt nem módosítottam.
  - **Parancsok.** `uv run pytest tests/evaluation -p no:cacheprovider -q` -> lásd a leadást; ruff check, ruff format --check, mypy zöld. A teljes `poe check` nincs futtatva (Q116).
  - **Mutációk:** 29 mutáció a `questions.py` új kódján és a teszt-segédeken (kategória-CV-szám, méretkorlátok, ismétlés, részhalmaz, szigorú csökkenés, csoport-egyenlőség, a kötelező/opcionális különbség, a fajta, a bizonyító bejegyzések összevetése, `line >= 1`, a címkeegyezés jelzői, a fej-elválasztó); két túlélő (a CV-körnél a részhalmaz-engedékenység és a `line` alsó határa) két új teszttel megszűnt, egy harmadik (D gold több foglalkozással) is. Minden fájl visszaállítva.
  - **Nincs lefuttatva:** valódi modell, Ollama, Docker, hálózat; a teljes `poe check`; a mérő (T-40, T-41).
  - **Leggyengébb pont:** a gold egyetlen ember szoros olvasata. A „gyermekfelügyelet” (ismeret) és a „gyermekeket felügyel” (készség) egy sorral is bizonyítható, és több körülírt sor két ESCO-készségre is illik; a D sorrendje ettől nem függ (a különbségek 3 készség fölött vannak), a C pontossága és visszahívása igen. Javítás: a T-44 előtt egy második, vak címkéző olvassa át a 62 sort (a `gold_skills.yaml` megadja a sort és a készséget), és a vitás sort vagy a készséget kivesszük.
- 2026-12-15, vezénylő, átnézés: a C és D kérdések, a 9 új CV és a 62 bizonyító sor rendben; a CV-k szintetikusak (kitalált nevek, `example.invalid`, `000`-s telefonszám); a gold a valódi snapshotból, a CV szövegéből döntve, indoklással. A `test_gold_in_catalogue` `continue`-ja nem lazítás: csak a foglalkozás nélküli (C) kérdést hagyja ki, az A, B, D, E, F továbbra is ellenőrzött. Az eltéréseket elfogadtam (Q137); az AC-3 alakja (egyelemű `occupation_uris`, csoportos `order`) és a 14 CV a naplóban marad, a kártya szövege nem változik. A leggyengébb pont (a gold egy ember olvasata) a felhasználó teendője a T-44 előtt; a T-40 pontosítást kapott a `match` jelzőkről, a holtverseny-csoportokról és a C pontosságról.
- 2026-12-15, vezénylő, csomag-átnézés (STATUS Q138): a C1 indoklása szerint a gold alsó korlát (egy-két további sor más készséget is kifejezhet); a T-40 a goldon kívüli találatot nem számolja automatikusan hamis pozitívnak, hanem listázza a második címkézésnek. Az átnéző a 62 bizonyító sort és a D lefedettségeket egyenként ellenőrizte, egyetértett.
- 2026-12-16, vezénylő, a vak második címkézés egyeztetése (STATUS Q182–Q184): a felhasználó a 9 CV 138 jelöltjét a gold ismerete nélkül címkézte (`data/synthetic/eval/second_labelling/answers.json`). Egyezés a „?” igenként 127/137, κ = 0,85; szigorúan 119/137, κ = 0,73 (`egyeztetes.md`, újraszámolható: `uv run python tests/support/second_labelling.py`; az `src`-n kívül, mert az `src` fája a futás hardverprofiljának része). A gold a két címkéző közös része: három „–”-es készség kikerült (C2: az állatok viselkedésének értékelése; C3: gépi szerszámok, házi fűtőrendszerek), a három sor-eltérés a gold sorával maradt, a hét csak a második címkéző által látott készség nem került be. 62 helyett 59 sor; a D lefedettsége és sorrendje változatlan. Új teszt: minden gold készséget a második címkéző is megerősített. A leggyengébb pont: a C3 „gépi szerszámokat használ” valószínűleg a félrevezető magyar ESCO-leírás miatt esett ki; a szabály szerint mégis kint marad, mert a döntést most már nem vakon hoznánk.
