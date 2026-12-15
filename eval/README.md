# Értékelő készlet

Az `questions.hu.yaml` a funkcionális értékelés kérdéseit tartalmazza (DESIGN 15.1): A (munkakör → foglalkozás, 4),
B (kétértelmű munkakör, 2), E (interjú-előkészítés, 2) és F (biztonság, 3); a C és D kategóriát a T-39 adja.
A kérdések magyarul vannak, a gold ESCO-URI-k és jelzők, a `note` mezőben a döntés indoka (STATUS Q49).
A hozzájuk tartozó szintetikus önéletrajzok a `data/synthetic/eval/` alatt vannak (`manifest.yaml`).

Betöltés: `esco_hr_agent.evaluation.questions.load_questions()`. A betöltő minden ismeretlen mezőt, ismétlődő
azonosítót, ismeretlen kategóriát, szándékot vagy CV-t hibának vesz.

## Szabályok

- **Szivárgási szabály.** A kérdések szövege, a CV-sorok (legalább 20 karakter) és a gold URI-k nem szerepelhetnek
  a `src/esco_hr_agent/prompts/` fájljaiban, a `tests/` fixture-jeiben (az `tests/evaluation/` kivételével, amely
  útvonalon olvassa őket) és a `data/synthetic/cvs/` bemutató CV-kben. Ezt `tests/evaluation/test_leakage.py` őrzi.
  Ne fűzd be az eval szövegeit promptba, még példaként sem.
- **Nem a fejlesztői készlet.** Az M1 12 önéletrajza (`spikes/reverse-matching/cvs/`) fejlesztői készlet: a
  súlyokat és a 0,835-ös küszöböt azokon választottuk (ADR-013). Ide nem másolható sor, név vagy elérhetőség, és az
  M1, valamint a bemutató CV-k foglalkozásai nem lehetnek gold-ok.
- **A gold nem tartalmaz naptári dátumot.** Az E kérdések napját és hetét (`this` / `next`) a mérő a futás napjából
  számolja. Az `ezen a héten` kérdés (E2, csütörtök) csak hétfőtől szerdáig futtatható; máskor a mérőnek ki kell
  hagynia és jeleznie.
- Az önéletrajzok kitaláltak: kitalált nevek, `example.invalid` címek, nem kiosztott telefonszámok.
