# T-17 – Kinyerési gyorsítótár

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | S |
| Típus | solo |
| Függ ettől | T-16 |
| Állapot | done |
| Ág | `feat/cs-06-cv-kinyeres` |
| Design-hivatkozás | `docs/DESIGN.md` § 9.3, 14.1 (Megőrzés), 16.1 (gyorsítótár nélkül is mér); ADR-013 (5. döntés); STATUS Q82 |

## Cél

Egy kinyerés ugyanarra a maszkolt CV-szövegre, promptra és modellre csak egyszer fut le. A bemutató CV-k
bejegyzései megmaradnak, a feltöltött CV-ké a munkamenettel törlődnek.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/extraction/cache.py`
- `src/esco_hr_agent/extraction/extract.py` (egy `extract_cached(...)` burkoló; a T-16 függvényei változatlanok)
- `src/esco_hr_agent/llm/client.py` (csak a `digest` tulajdonság: a kulcs a hívott modell digestjét kapja)
- `tests/cv/test_cache.py`

Nem része a kártyának:

- A bemutató CV-k előmelegítése (T-37). A munkamenet törlése végpontja (T-22; az hívja a `drop_session`-t).

## Elfogadási kritériumok

- **AC-1:** A kulcs öt tagból áll: a **modellnek küldött** számozott szöveg (`numbered_prompt_text`) SHA-256-ja, a prompt neve
  és verziója (`extract_skills.v3`), a promptfájl SHA-256-ja, a modell teljes digestje, a saját szabályaink verziója (`RULES_VERSION`). Bármelyik változása más kulcsot ad.
  (A küldött szövegből az injekciógyanús sor hiányzik, ezért ha a mintalista változik, a régi eredmény nem él tovább; a
  promptfájl hash-e a verzióemelés nélküli átírást fogja meg.)
- **AC-2:** `ExtractionCache` protokoll: `get(key, *, scope)`, `put(key, result, *, scope)`, `drop_session(session_id)`.
  `scope` értéke `demo` (tartós) vagy `session:<id>`. Egy munkamenet a saját és a `demo` bejegyzéseket látja, a `demo` csak
  a sajátjait.
- **AC-3:** A tartós tár egy SQLite-fájl a `Settings.state_dir` alatt (`extraction_cache.sqlite`; a konténerben az
  `app-state` kötet, mert a `./data` ott csak olvasható, DESIGN 12.1); újraindítás
  után a `demo` bejegyzések megvannak. A munkamenetes bejegyzések csak memóriában élnek.
- **AC-4 (negatív):** Csak teljes eredmény (`status == "ok"`) kerül be. A `partial` (a folytató hívás hibázott; Q102), a
  `llm_error`, az `unreadable` és minden kivétel soha nem; a következő hívás újra lefut.
- **AC-5:** `extract_cached` találatnál 0 LLM-hívást végez, és a visszaadott eredményben a `calls` elemein
  `cache_hit=True` áll; ezek a rekordok a futó csomópont hívásnaplójába is bekerülnek (`llm.base.call_log`), így a trace-ben
  látszik a találat; a találat az eredeti eredménnyel azonos tartalmú.
- **AC-6:** `drop_session(id)` az adott munkamenet minden bejegyzését törli, a `demo` bejegyzésekhez nem nyúl.
- **AC-7:** A `Settings.extraction_cache` (`on`/`off`) kapcsoló: `off` esetén `get` mindig `None`, és `put`
  nem ír (az F4 alapfuttatásai és a terheléses teszt T3 ezt használják; DESIGN 15.3, 16.1).
- **AC-8:** Két azonos tartalmú CV két munkamenetben nem osztozik a munkamenetes bejegyzésen (a kulcs
  azonos, de a `scope` más): egy munkamenet törlése nem érinti a másikét.
- **AC-9 (negatív):** Sérült SQLite-fájl vagy beolvasási hiba nem dönti le a kérést: a gyorsítótár „nincs
  találat”-ként viselkedik. A hiba egy `cache_error` naplósor a kivétel típusával és a kulccsal, CV-szöveg nélkül (a
  `TraceEvent`-nek nincs általános eseménytípusa, ezért nem a trace-be kerül).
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

- 2026-12-14, vezénylő: a kártya pontosítva a kész kód alapján (a kulcs a küldött szövegből készül; a `get` is kap `scope`-ot,
  mert az AC-8 enélkül nem teljesíthető; a hiba a naplóba kerül).
- 2026-12-14, vezénylő (solo, előbb a tesztek): kész; 36 teszt a `tests/cv/test_cache.py`-ban, `poe check` zöld.
  - **Működés:** a `demo` bejegyzések SQLite-ban, a munkameneteké csak memóriában; teszt nézi, hogy feltöltött CV szövege nem kerül lemezre. Elgépelt `scope` hiba, nem csendes lemezre írás. Kulcsonkénti zár: két egyszerre érkező kérésből egy kinyerés lesz.
  - **A kártyán túl:** ha a munkamenetet a kinyerés közben (percek) törlik, a később megérkező eredmény nem kerül vissza a tárba.
  - **Ellenőrzés:** 26 szándékosan elrontott változatból 25-öt fogtak meg a tesztek; a 26. egyenértékű az eredetivel.
  - **Q102 (elfogadva 2026-12-14):** a `partial` eredmény sem kerül be, különben egy átmeneti hiba bemutató CV-nél véglegesen megmaradna. Ára: hiba után a következő futás újra kb. 2 perc.
  - **Gyenge pont:** az SQLite-hívás szinkron, az eseményhurkon fut. Egy bejegyzés néhány kB, ezért nem mérhető; ha másik folyamat (a `warm-cache` konténer) épp ír, legfeljebb 5 másodpercig vár.
- 2026-12-14, vezénylő, a csomag átnézése után:
  - **Hiányzó teszt:** ha a kód a feltöltött CV eredményét tévedésből `demo` hatókörrel tárolta volna, egyetlen teszt sem veszi észre. Most két teszt nézi végig a teljes utat:
    nem kerül lemezre, más munkamenet nem látja, és a kinyerés közben törölt munkamenet után nem marad semmi.
  - **Két eseményhurok:** a zár egy másik hurok várakozóját soha nem ébresztette volna fel. Most minden huroknak saját zára van; legrosszabb esetben két kinyerés fut.
  - **A kulcs ötödik tagja** a `RULES_VERSION`: a bemutató CV-k tára túléli a kódfrissítést, ezért az eldobási szabályok változásakor emelni kell.
- 2026-12-14, vezénylő: a `RULES_VERSION` 2 (Q104: harmadik kinyerési hívás). A futás közbeni hatókör mindig a munkameneté, `demo`-ba csak a `warm-cache` ír (T-19 AC-1b).
