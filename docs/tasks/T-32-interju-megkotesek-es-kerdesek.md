# T-32 – Interjú-megkötések (8.4) és interjúkérdések

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 2. szelet (interjú és jóváhagyás) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-03, T-18 |
| Állapot | new |
| Ág | `feat/t-32-interju-megkotesek-es-kerdesek` |
| Design-hivatkozás | `docs/DESIGN.md` § 7 (Interjúkérdések), 8.1 (`interview_questions.v1`), 8.4, 9.1; STATUS Q56, Q69, Q86 |

## Cél

A `plan` megkötéseit kód ellenőrzi az üzenet szövegéből, és a felhasználó visszaigazolást kap a dátummal. Minden
`not_found` készséghez pontosan egy interjúkérdés jár: legfeljebb öt LLM-es, a többi sablon, a modell kérdéseit
a kód ellenőrzi.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/guards/constraints.py`, `guards/forbidden.py`
- `src/esco_hr_agent/tools/questions.py`
- `src/esco_hr_agent/prompts/interview_questions.v1.md`
- `tests/guard/test_constraints.py`, `tests/tools/test_questions.py`, `tests/tools/test_question_checks.py`

Nem része a kártyának:

- A `prepare_interview` csomópont (T-33). A `plan` csomópont módosítása a megkötés-összevetés bekötéséhez
  (T-33).

## Elfogadási kritériumok

- **AC-1:** `resolve_constraints(message, llm_constraints, today) -> ResolvedConstraints(day, part, week,
  confirmation_text, mismatch)`. A kód a magyar nap-, napszak- és hétszótár alapján a **felhasználó üzenetéből**
  olvas: „hétfő … péntek” (ragozva is: „kedden”, „keddre”), „délelőtt”, „délután”, „ezen a héten”, „jövő hét”.
- **AC-2:** Ha az üzenetben egyértelmű szó van, az az érték, akkor is, ha a modell mást mondott; az eltérés
  `mismatch`-ben (a trace-be kerül). Példa: üzenet „jövő hét keddre”, modell „hétfő” → kedd.
- **AC-3 (negatív):** Ha a modell olyat ad, amire az üzenetben nincs szó, az érték kiesik (`None`).
- **AC-4:** Több nap az üzenetben: a kód egyiket sem választja, minden napon keres (`days` lista), a
  visszaigazolás mindet kiírja.
- **AC-5:** Visszaigazolás: „Így értettem: jövő hét kedd, 2026. december 22.” (a dátum az adott `today`-ből
  számolt; a hét hétfőtől vasárnapig tart; a dátumformátum „ÉÉÉÉ. hónapnév N.” magyar hónapnévvel).
- **AC-6 (negatív):** A megkötéseket a kód **csak `interview_prep`** szándéknál tartja meg; minden más
  szándéknál `None` (az L1-ben a qwen3 akkor is kitöltötte).
- **AC-7:** `template_question(skill_name)` = „Dolgozott már olyan helyzetben, ahol erre volt szükség:
  {készség}? Mondana rá példát?”. A `questions_for(gap_rows, options, llm, ...)`: minden `not_found` kötelező
  készséghez pontosan egy kérdés (STATUS Q69); a `pending` készségre nem készül kérdés, és a visszaadott
  `pending_count` megadja, hányra nem.
- **AC-8:** Az LLM legfeljebb **5** készségre ír kérdést (`interview_questions.v1`, `num_predict=400`, séma:
  `{"questions":[{n, question}]}`, legfeljebb 5); az ötöt `interview_options.highlighted` adja (legfeljebb 5), alap:
  a kötelező készségek közül az első öt, név szerint rendezve. A többire sablon; a `source` mező mindenhol
  `llm` vagy `template`.
- **AC-9 (negatív):** A modell kérdéseit a kód ellenőrzi; a kérdés a **sablonra cserélődik**, ha: a sorszám nem
  létezik a promptban; egy készséghez több kérdés jön (az első marad, a többi eldobva); védett tulajdonságra
  kérdez (DESIGN 7: kor, család, gyerek, egészség, vallás és társaik); üres. A tiltás kifejezésekre illeszt („életkor”,
  „hány éves”, „családi állapot”, „gyereke”, „gyermeket tervez”, „egészségi állapot”), nem szótövekre, és nem
  számít a szó, ha a készség nevében is benne van. Ezért a „Korábban dolgozott…”, a „korszerű” és a
  gyermekfelügyelethez írt kérdés megmarad.
  Minden csere okkal a trace-be kerül.
- **AC-10 (negatív):** Érvénytelen JSON kétszer, vagy `LlmUnavailable`: az összes kérdés sablonos, a
  `source="template"`, a `fallback_reason` kitöltve; nincs hiba a válaszban.
- **AC-11:** CV nélküli út (`interview_prep` CV nélkül): a kérdések a foglalkozás kötelező készségeire szólnak
  (`rows` helyett a készséglista), ugyanazokkal a szabályokkal.
- **AC-12:** A modell sorszámot kap (nem URI-t), a készség-URI-t a kód teszi vissza.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/guard/test_constraints.py` | kedd/kedden/keddre; délután; jövő hét | mock |
| AC-2 | `tests/guard/test_constraints.py` | modell: hétfő, üzenet: kedd | mock |
| AC-3 | `tests/guard/test_constraints.py` | modell: péntek, üzenet nem említ napot | mock |
| AC-4 | `tests/guard/test_constraints.py` | „kedd vagy csütörtök” | mock |
| AC-5 | `tests/guard/test_constraints.py` | 2026. december 22. szöveg; hét határa | mock |
| AC-6 | `tests/guard/test_constraints.py` | nem `interview_prep` szándék | mock |
| AC-7 | `tests/tools/test_questions.py` | sablon; pending nincs | mock |
| AC-8 | `tests/tools/test_questions.py` | 8 készség: 5 llm + 3 sablon; kiemelt készségek | mock |
| AC-9 | `tests/tools/test_question_checks.py` | rossz sorszám; kettős kérdés; tiltott szavak; üres; „Korábban…” és gyermekfelügyelet → megmarad | mock |
| AC-10 | `tests/tools/test_questions.py` | kétszer rossz JSON; `unavailable()` | mock |
| AC-11 | `tests/tools/test_questions.py` | CV nélkül | mock |
| AC-12 | `tests/tools/test_questions.py` | a prompt szövegében nincs URI | mock |

## Megjegyzések az implementálónak

- Kiindulás (másolni): `spikes/llm-hu-quality/fixtures/prompts/interview_questions.v1.md` és a spike
  sémája (`questions_model`, `fixtures/schemas.py`); a tiltott kifejezések listája a `guards/forbidden.py`-ban
  van, a T-20 is innen olvashat (a T-20 saját listája azonos marad; ha közös, egy helyre vigyétek át, jelezd).
- Pontosítás: a „hét” kezdete és a dátumformátum a DESIGN-ban nincs rögzítve; a hétfő a hét első napja.
- A `today` paraméter a hívótól jön (nincs rendszeróra).

## Napló

- (üres)
