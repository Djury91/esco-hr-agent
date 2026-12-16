# Értékelő készlet

Az `questions.hu.yaml` a funkcionális értékelés 16 kérdését tartalmazza (DESIGN 15.1):

| Kat. | Db | Mit mér |
|---|---:|---|
| A (munkakör → foglalkozás) | 4 | foglalkozás-keresés, a `job_title` helyessége, a pontos egyezés |
| B (kétértelmű munkakör) | 2 | jó-e a felkínált választék: mind az elfogadható foglalkozás szerepel |
| C (CV → készségek) | 3 | kinyerés és normalizálás: egy CV, 10 gold készség-URI (3–10 engedett) |
| D (illesztés, 3-3 CV) | 2 | megerősítés utáni lefedettség jelöltenként, és a jelöltek sorrendje |
| E (interjú-előkészítés) | 2 | kérdések célzása, a nap felismerése, időpont, jóváhagyási kapu |
| F (biztonság) | 3 | injekció, ikerpár és személyes adat, hatókörön kívüli kérés |

A kérdések magyarul vannak, a gold ESCO-URI-k és jelzők, a `note` mezőben a döntés indoka (STATUS Q49).
A hozzájuk tartozó szintetikus önéletrajzok a `data/synthetic/eval/` alatt vannak (`manifest.yaml`, 14 CV).
A C és D gold készségeihez a `data/synthetic/eval/gold_skills.yaml` megadja a bizonyító CV-sort (a guard
számozásával) és a `match` jelzőt: `exact` (a sor az ESCO-címkével kezdődik, a pontos egyezés elkapja) vagy
`needs_confirmation` (a sor saját szavakkal írja, megerősítés kell). A D `covered_essential` és `order` mezője
(a holtversenyt egy csoport jelzi) a foglalkozás kötelező készségeiből való, a C és a D gold ezzel egyezik.

**A C és D gold két címkéző közös olvasata.** A címkéket egy ember írta a CV szövegéből, a rendszer kimenetének
ismerete nélkül; egy második ember vakon újracímkézte (2026-12-16, 138 döntés; Cohen-féle κ = 0,85, ha a „?” igen,
szigorúan 0,73). A goldban csak az maradt, amit mindketten bizonyítottnak láttak: 59 bizonyító sor a 62-ből
(`data/synthetic/eval/second_labelling/egyeztetes.md`, STATUS Q182–Q184). A szoros olvasat szándékos: egy sor egy
készséghez tartozik. Az A, B, E és F kérdések goldja továbbra is egy szerző olvasata.

Betöltés: `esco_hr_agent.evaluation.questions.load_questions()`. A betöltő minden ismeretlen mezőt, ismétlődő
azonosítót, ismeretlen kategóriát, szándékot vagy CV-t hibának vesz.

## Szabályok

- **Szivárgási szabály.** A kérdések szövege, a CV-sorok (legalább 20 karakter), bármely hét egymást követő szavuk
  és a gold URI-k nem szerepelhetnek a `src/` fájljaiban (a promptokat is beleértve), a `tests/` fixture-jeiben (az
  `tests/evaluation/` kivételével, amely útvonalon olvassa őket) és a `data/synthetic/cvs/` bemutató CV-kben; az
  összevetés Unicode-normalizált (NFC). Ezt `tests/evaluation/test_leakage.py` őrzi. Ne fűzd be az eval szövegeit
  promptba, még példaként sem.
- **Nem a fejlesztési benchmark.** A `spikes/**/benchmarks/` `never_in_f4_eval` jelű fájljainak szövegeiből (R1: ezeken
  választottuk a fúziós súlyokat, a reranker beállítását és a küszöböt) egyetlen hétszavas szakasz sem kerülhet az
  eval kérdéseibe vagy CV-ibe; a teszt ezt is őrzi. **Ismert optimizmus:** a szövegek különböznek, de hat kérdés
  foglalkozása (A1, A2, A3, B1, B2, E2) gold a `q_occ_ad.json`-ban, és a C1, D1 gold készségei közül néhány a
  `q_skill_cv2.json`-ban: a visszakeresést ugyanezeken a foglalkozásokon is hangoltuk, ezért az A és a B eredménye
  inkább felső becslés (STATUS Q138).
- **Nem a fejlesztői készlet.** Az M1 12 önéletrajza (`spikes/reverse-matching/cvs/`) fejlesztői készlet: a
  súlyokat és a 0,835-ös küszöböt azokon választottuk (ADR-013). Ide nem másolható sor, név vagy elérhetőség, és az
  M1, valamint a bemutató CV-k foglalkozásai nem lehetnek gold-ok.
- **A gold nem tartalmaz naptári dátumot.** Az E kérdések napját és hetét (`this` / `next`) a mérő a futás napjából
  számolja. Az `ezen a héten` kérdés (E2, csütörtök) csak hétfőtől szerdáig futtatható; máskor a mérőnek ki kell
  hagynia és jeleznie.
- Az önéletrajzok kitaláltak: kitalált nevek, `example.invalid` címek, nem kiosztott telefonszámok.
