# T-18 – ESCO-normalizálás, háromállapotú sorok, `skill_gap`, `compare_candidates`

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-02, T-04, T-16 |
| Állapot | new |
| Ág | `feat/t-18-illesztes-es-lefedettseg` |
| Design-hivatkozás | `docs/DESIGN.md` § 5.1 (`CandidateAssessment`, `SkillGapResult`), 7 (`skill_gap`, `compare_candidates`), 11.3; ADR-006, ADR-013; STATUS Q32, Q44 |

## Cél

A kinyert említésekből háromállapotú készségsorok lesznek az ESCO-ra normalizálva, és kód számol
lefedettséget és összehasonlítást. A lefedettség garanciája kódból jön: csak a pontos egyezés és az ember
által megerősített készség számít.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/extraction/normalise.py`, `extraction/rows.py` (említés → ESCO, háromállapotú sorok)
- `src/esco_hr_agent/tools/__init__.py`, `tools/skill_gap.py`, `tools/compare.py` (DESIGN 17: az eszközök
  a `tools/` csomagban vannak)
- `tests/matching/test_normalise.py`, `tests/matching/test_rows.py`, `tests/matching/test_gap.py`,
  `tests/matching/test_compare.py`

Nem része a kártyának:

- A gráf-csomópont és a `Send` (T-19). A megerősítések tárolása és végpontja (T-24).

## Elfogadási kritériumok

- **AC-1:** `normalise_mentions(mentions, occupation, search)` minden említésre egy `search_esco(...)`
  hívást végez `kind="skill"` mellett; `filter_uris` a foglalkozás kötelező és opcionális készségei
  (`cv_match` mód, `tau_low` 0,835), vagy `None` (`skills_only` mód, 0,851). A keresési szöveg a `hu_term`,
  az angol lista az `en_term`, a pontos egyezést mindkettőre nézi (T-04 `exact_terms`).
- **AC-2:** Minden említés ítéletet kap (`exact` / `ambiguous` / `insufficient`) és a jelöltlistát
  koszinusszal. `skills_only` módban nincs `rows`/`gap`; a „javasolt ESCO-készség” az első jelölt.
- **AC-3:** A `rows` a foglalkozás **minden** kötelező és opcionális készségére pontosan egy sort ad:
  URI, név (magyar; `lang_fallback` esetén angol, T-02), `required` (kötelező/opcionális), `state`
  (`confirmed` / `pending` / `not_found`), `origin` (`exact` / `user` / `None`), `evidence_lines`.
- **AC-4:** Állapotszabály: `exact` említés → `confirmed` (`origin="exact"`); egy említés top-5 jelöltje
  közé kerül a készség, de nincs döntés → `pending`; egy említés sem javasolta → `not_found`.
  Megerősítés `has` + létező sor → `confirmed` (`origin="user"`); `has_not` → `not_found`; „Később” vagy
  nincs döntés → marad `pending`.
- **AC-5 (negatív):** `insufficient` ítéletű említés nem ad sort, hanem az `unmatched` listába kerül; a
  kitalált (a foglalkozáson kívüli) készség soha nem lesz sor.
- **AC-6 (negatív):** Egy `has_not` döntés után a készség nem lesz újra `pending` ugyanabból az
  említésből (a döntés a kulcson, `cv_id`+foglalkozás+készség, marad).
- **AC-7:** `skill_gap(occupation_uri, confirmed_uris, pending_uris, catalogue) -> SkillGapResult` a DESIGN
  7. táblázata szerint: `essential_matched`, `essential_pending`, `essential_not_found`, ugyanez
  `optional_…` előtaggal; `essential_coverage = round(matched / összes kötelező, 3)`.
- **AC-8 (negatív, garancia):** `essential_coverage is None`, amíg az `essential_pending` nem üres. A függő
  készség soha nem számít hiánynak (`essential_not_found`-ban nincs).
- **AC-9 (negatív):** Ismeretlen foglalkozás-URI `UnknownUri`; ismeretlen készség-URI-k kimaradnak és az
  eredmény külön listában megnevezi őket.
- **AC-10:** Foglalkozás kötelező készségek nélkül (0 elem): a lefedettség `None`, nem nullával osztás.
- **AC-11:** `compare_candidates(gaps) -> Comparison | None`: a kötelező lefedettség szerint csökkenő sorrend,
  azonos értéknél holtverseny (`rank` azonos, `tied=True`). `None`, ha kettőnél kevesebb jelölt van, vagy
  bármelyiknél `None` a lefedettség. Az opcionális készségek nem döntenek.
- **AC-12 (negatív):** A bemenet sorrendje (feltöltési sorrend) nem módosul; a kimenet nem tartalmaz
  pontszámot az `essential_coverage`-en kívül (nincs súlyozott pontszám).
- **AC-13:** A megerősítés `has` döntése egy sorra, amelynek `line` értéke nem létezik, `InvalidConfirmation`
  (a végpont ezt 422-re képezi le, T-24).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/matching/test_normalise.py` | a hívott `filter_uris` és küszöb a két módban | mock |
| AC-2 | `tests/matching/test_normalise.py` | három ítélet | mock |
| AC-3 | `tests/matching/test_rows.py` | minden készséghez egy sor | mock |
| AC-4 | `tests/matching/test_rows.py` | táblázatos: minden állapotátmenet | mock |
| AC-5 | `tests/matching/test_rows.py` | `insufficient`; idegen készség | mock |
| AC-6 | `tests/matching/test_rows.py` | `has_not` tartósság | mock |
| AC-7 | `tests/matching/test_gap.py` | kézi számítás: 3/8, 0 kötelező | mock |
| AC-8 | `tests/matching/test_gap.py` | függő sorral `None`; függő nem hiány | mock |
| AC-9 | `tests/matching/test_gap.py` | ismeretlen URI-k | mock |
| AC-10 | `tests/matching/test_gap.py` | 0 kötelező készség | mock |
| AC-11 | `tests/matching/test_compare.py` | sorrend; holtverseny; 1 jelölt; `None` lefedettség | mock |
| AC-12 | `tests/matching/test_compare.py` | sorrend megmarad; nincs pontszámmező | mock |
| AC-13 | `tests/matching/test_rows.py` | nem létező sor | mock |

Fixture: T-02 mini-katalógus (egy 6 kötelező és 3 opcionális készségű foglalkozás), `FakeRetriever`
előre megadott találatokkal (T-04).

## Megjegyzések az implementálónak

- Kiindulás (másolni): `spikes/reverse-matching/m1_common.py::SkillSearch` (`search`, `grade`, `exact`) és
  `spikes/reverse-matching/method_a.py::normalise` (az említések illesztése, az `OFFERED = 5` jelöltszám).
- A `skill_gap` a `catalogue`-ot csak a kötelező/opcionális halmazokhoz használja; nincs I/O.
- A sorokhoz tartozó bizonyító sor szövege nem a modelltől, hanem a `MaskedCv.lines`-ből jön (ADR-013).
- Pontosítás: a DESIGN nem mondja ki, hogy ha ugyanazt a készséget két említés is javasolja, a `pending` sor
  `evidence_lines`-a mindkét sort tartalmazza; ez a kártya így dönt (P6).

## Napló

- (üres)
