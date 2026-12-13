# T-35 – Korlátozott mód Qdrant nélkül (`degraded`)

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | ha marad idő (STATUS Q93); a három szelet után |
| Méret | S |
| Típus | solo |
| Függ ettől | T-12, T-22 (és a kész termék) |
| Állapot | new |
| Ág | `feat/t-35-korlatozott-mod` |
| Design-hivatkozás | `docs/DESIGN.md` § 5.2 (`degraded`), 6.1 (`grade`), 13 (A Qdrant nem érhető el); ADR-006; STATUS Q46 |

## Cél

Ha a Qdrant futás közben kiesik, a keresés BM25-tel megy tovább `degraded` jelzővel. Koszinusz nélkül nincs
`insufficient`-vágás: a pontos egyezés működik, minden más találat `ambiguous`, tehát ember dönt róla.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/retrieval/hybrid.py`, `rag/nodes.py` (`grade`), `rag/search.py`, `api/ready.py`,
  `graph/messages.py`, `ui/degraded.py`, `ui/app.py`
- `tests/retrieval/test_hybrid_degraded.py`, `tests/rag/test_grade_degraded.py`, `tests/api/test_degraded_ready.py`,
  `tests/graph/test_degraded_e2e.py`, `tests/ui/test_degraded_banner.py`

Nem része a kártyának:

- Induláskori hiány: az a T-22 `/ready` hamis állapota.

## Elfogadási kritériumok

- **AC-1:** A `HybridRetriever` a Qdrant kapcsolati hibájára (futás közben) nem dob `ToolUnavailable`-t, hanem a
  két BM25-listából fúziót ad (a súlyok a T-10 szerintiek, a sűrű lista nélkül), `degraded=True`-val és
  `dense_cos=None` találatokkal.
- **AC-2:** Hiányzó **gyűjtemény** (nincs index) továbbra is `ToolUnavailable` (nincs mit keresni; a
  `/ready` ezt már induláskor hamissá teszi).
- **AC-3:** `grade` degraded esetén: (1) `exact` változatlanul működik (katalógus-címke); (2) az
  `insufficient`-vágás **kimarad**; (3) minden más találat `ambiguous` az első 5 jelölttel. A `RagResult.degraded`
  igaz.
- **AC-4 (negatív):** Degraded módban egy pontszám alapú automatikus elfogadás soha nem történik: egy nagy
  RRF-pontszámú első találat is csak `ambiguous`, és a foglalkozás-választás visszakérdez.
- **AC-5 (negatív):** Ha a BM25-listák üresek (nincs találat), az ítélet `insufficient` (nincs mit felkínálni;
  nulla találatnál), és a válasz a szokásos „nem találtam megbízható ESCO-egyezést”.
- **AC-6:** A `degraded` jelző a `RagResult`-ból a `rag` SSE-eseménybe és a futás trace-ébe is eljut; a válasz
  sablonja kiírja: „Korlátozott keresés: a vektoros keresés most nem elérhető, ezért minden találatot
  megerősítésre kínálok fel.”
- **AC-7:** Készségnél (`cv_match`) degraded módban minden nem pontos egyezés `pending` (megerősítésre vár), az
  `unmatched` lista üres, és a lefedettség továbbra is `None` a függő sorok miatt.
- **AC-8:** A Qdrant visszatérése után a következő kérés újra teljes (nem degraded); nincs „beragadt”
  állapot (a teszt két egymás utáni keresést futtat, a második előtt „helyreállítja” a hamis klienst).
- **AC-9:** A `/ready` futás közben nem lesz hamis csak a Qdrant kiesése miatt, hanem `degraded: true` mezőt
  ad; induláskor a Qdrant hiánya hamissá teszi (T-22).
- **AC-10:** A felületen „korlátozott keresés” jelzés áll, ha a `rag` esemény `degraded: true`, vagy a `/ready` `degraded`.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/retrieval/test_hybrid_degraded.py` | hamis kliens kapcsolati hibával | mock |
| AC-2 | `tests/retrieval/test_hybrid_degraded.py` | hiányzó gyűjtemény | mock |
| AC-3 | `tests/rag/test_grade_degraded.py` | exact; ambiguous; nincs insufficient | mock |
| AC-4 | `tests/rag/test_grade_degraded.py` | nagy pontszám is ambiguous | mock |
| AC-5 | `tests/rag/test_grade_degraded.py` | üres BM25 | mock |
| AC-6 | `tests/graph/test_degraded_e2e.py` | trace, `rag` esemény, szöveg | mock |
| AC-7 | `tests/graph/test_degraded_e2e.py` | cv_match degraded | mock |
| AC-8 | `tests/graph/test_degraded_e2e.py` | helyreállás | mock |
| AC-9 | `tests/api/test_degraded_ready.py` | futás közben; induláskor | mock |
| AC-10 | `tests/ui/test_degraded_banner.py` | `rag` esemény; `/ready` | mock |

## Megjegyzések az implementálónak

- Pontosítás: a DESIGN azt mondja, „minden más találat `ambiguous`”; nem mondja meg a nulla találat esetét. A kártya
  `insufficient`-et ír elő (P18).
- A `degraded` mezőt a T-04 már tartalmazza (`False`); itt kap értéket.

## Napló

- (üres)
