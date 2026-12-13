# T-17 – Kinyerési gyorsítótár

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | S |
| Típus | solo |
| Függ ettől | T-16 |
| Állapot | new |
| Ág | `feat/t-17-kinyeresi-gyorsitotar` |
| Design-hivatkozás | `docs/DESIGN.md` § 9.3, 14.1 (Megőrzés), 16.1 (gyorsítótár nélkül is mér); ADR-013 (5. döntés); STATUS Q82 |

## Cél

Egy kinyerés ugyanarra a maszkolt CV-szövegre, promptra és modellre csak egyszer fut le. A bemutató CV-k
bejegyzései megmaradnak, a feltöltött CV-ké a munkamenettel törlődnek.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/extraction/cache.py`
- `src/esco_hr_agent/extraction/extract.py` (egy `extract_cached(...)` burkoló; a T-16 függvényei változatlanok)
- `tests/cv/test_cache.py`

Nem része a kártyának:

- A bemutató CV-k előmelegítése (T-37). A munkamenet törlése végpontja (T-22; az hívja a `drop_session`-t).

## Elfogadási kritériumok

- **AC-1:** A kulcs: `sha256(maszkolt CV szöveg) + prompt verziója (extract_skills.v3) + a modell teljes
  digestje`. A kulcs bármelyik tagjának változása más kulcsot ad.
- **AC-2:** `ExtractionCache` protokoll: `get(key)`, `put(key, result, *, scope)`, `drop_session(session_id)`.
  `scope` értéke `demo` (tartós) vagy `session:<id>`.
- **AC-3:** A tartós tár egy SQLite-fájl a `Settings.state_dir` alatt (`extraction_cache.sqlite`; a konténerben az
  `app-state` kötet, mert a `./data` ott csak olvasható, DESIGN 12.1); újraindítás
  után a `demo` bejegyzések megvannak. A munkamenetes bejegyzések csak memóriában élnek.
- **AC-4 (negatív):** Csak érvényes eredmény (`status in {ok, partial}`) kerül be. `llm_error`,
  `unreadable` és minden kivétel soha nem; a következő hívás újra lefut.
- **AC-5:** `extract_cached` találatnál 0 LLM-hívást végez, és a visszaadott eredményben a `calls` elemein
  `cache_hit=True` áll (a trace-ben látszik); a találat az eredeti eredménnyel azonos tartalmú.
- **AC-6:** `drop_session(id)` az adott munkamenet minden bejegyzését törli, a `demo` bejegyzésekhez nem nyúl.
- **AC-7:** A `Settings.extraction_cache` (`on`/`off`) kapcsoló: `off` esetén `get` mindig `None`, és `put`
  nem ír (az F4 alapfuttatásai és a terheléses teszt T3 ezt használják; DESIGN 15.3, 16.1).
- **AC-8:** Két azonos tartalmú CV két munkamenetben nem osztozik a munkamenetes bejegyzésen (a kulcs
  azonos, de a `scope` más): egy munkamenet törlése nem érinti a másikét.
- **AC-9 (negatív):** Sérült SQLite-fájl vagy beolvasási hiba nem dönti le a kérést: a gyorsítótár „nincs
  találat”-ként viselkedik, és a hiba a trace-ben `cache_error` esemény.
- **AC-10:** Két egyidejű, azonos kulcsú kérés egy kinyerést futtat: a második megvárja az elsőt, és az eredményét
  kapja (kulcsonkénti zár). Ha az első hibázik, a második saját hívást indít.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/cv/test_cache.py` | négy kulcstag külön-külön | mock |
| AC-2 | `tests/cv/test_cache.py` | protokoll; `scope` | mock |
| AC-3 | `tests/cv/test_cache.py` | újranyitás után `demo` megvan, `session` nincs | mock |
| AC-4 | `tests/cv/test_cache.py` | `llm_error`, `unreadable`, `partial` | mock |
| AC-5 | `tests/cv/test_cache.py` | második hívás 0 mock-hívás; `cache_hit` | mock |
| AC-6 | `tests/cv/test_cache.py` | törlés; `demo` megmarad | mock |
| AC-7 | `tests/cv/test_cache.py` | `off` | mock |
| AC-8 | `tests/cv/test_cache.py` | két munkamenet | mock |
| AC-9 | `tests/cv/test_cache.py` | sérült fájl | mock |
| AC-10 | `tests/cv/test_cache.py` | két párhuzamos hívás, 1 LLM-hívás; az első hibázik | mock |

## Megjegyzések az implementálónak

- A modell digestje a `Settings`-ből jön (T-01); mock háttérnél a háttér rögzített `digest` értéke (`"mock"`, T-03), hogy a
  tesztek kulcsa stabil legyen.
- Az eredmény sorosítása a T-16 `ExtractionResult` Pydantic-modelljéből (`model_dump_json`).
- Az ikerpár-teszt (T-15) bájtra azonos maszkolt szövegéből azonos kulcs és így azonos eredmény következik;
  ezt a T-19 e2e tesztje ellenőrzi.
- Találatnál a hívásrekord a tárolt rekord másolata: `dataclasses.replace(record, cache_hit=True)` (T-03).

## Napló

- (üres)
