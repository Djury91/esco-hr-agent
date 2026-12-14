# T-39 – Értékelő készlet II: C és D kérdések, CV-k és gold készségek

| Mező | Érték |
|---|---|
| Fázis | F4 |
| Szelet | 3. szelet (mérés és dokumentáció) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-38 |
| Állapot | new |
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
- A kategóriák és a becsült idő: 15.4 (C 3 × 178 s, D 2 × 387 s); ne készíts hosszabb CV-t a 6 000 karakteres
  korlátnál.

## Napló

- (üres)
