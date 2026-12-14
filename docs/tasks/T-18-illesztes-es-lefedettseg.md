# T-18 – ESCO-normalizálás, háromállapotú sorok, `skill_gap`, `compare_candidates`

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-02, T-04, T-16 |
| Állapot | done |
| Ág | `feat/cs-06-cv-kinyeres` |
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
- `tests/matching/test_normalise_mentions.py`, `tests/matching/test_rows.py`, `tests/matching/test_gap.py`,
  `tests/matching/test_compare.py`

Nem része a kártyának:

- A gráf-csomópont és a `Send` (T-19). A megerősítések tárolása és végpontja (T-24).

## Elfogadási kritériumok

- **AC-1:** `async normalise_mentions(mentions: Sequence[ExtractedMention], occupation: OccupationRef | None, search: SearchEsco)
  -> tuple[Mention, ...]`, a bemenet sorrendjében. Minden említésre egy `search_esco(...)`
  hívást végez `kind="skill"` mellett; `filter_uris` a foglalkozás kötelező és opcionális készségei
  (`cv_match` mód, `tau_low` 0,835), vagy `None` (`skills_only` mód, 0,851). A keresési szöveg a `hu_term`,
  az angol lista az `en_term` (`en_query`), a pontos egyezést mindkettőre nézi (T-04 `exact_terms`). A keresés hibáját
  (`ToolUnavailable`) nem nyeli el. A T-16 `ExtractedMention`-jéből itt lesz `domain.Mention`.
- **AC-2:** Minden említés ítéletet kap (`exact` / `ambiguous` / `insufficient`) és a jelöltlistát
  koszinusszal. Az `exact` csak akkor marad meg, ha a `hu_term` vagy az `en_term`, szótő szerint, a hivatkozott sorban is
  megvan (egy- és kétszavas kifejezésnél minden szó, hosszabbnál legalább a fele; a legfeljebb kétbetűs szavak közül a névelő, kötőszó, igekötő és rag nem számít, a többi név, és mindig kell); különben `ambiguous`, és csak az
  egyező készség a jelöltje (STATUS Q105, Q110, Q112). A `+` és a `#` a név része: a C, a C++ és a C# három külön név. `skills_only` módban nincs `rows`/`gap`; a „javasolt ESCO-készség” az első jelölt.
- **AC-3:** A `rows` a foglalkozás **minden** kötelező és opcionális készségére pontosan egy sort ad:
  URI, név (magyar; `lang_fallback` esetén angol, T-02), `required` (kötelező/opcionális), `state`
  (`confirmed` / `pending` / `not_found`), `origin` (`exact` / `user` / `None`), `evidence_lines`.
  Belépési pont: `build_rows(cv: MaskedCv, mentions, occupation, confirmations, catalogue) -> tuple[SkillRow, ...]`. Sorrend:
  előbb a kötelezők, aztán az opcionálisak, a katalógus sorrendjében.
- **AC-4:** Állapotszabály: `exact` említés → `confirmed` (`origin="exact"`); egy említés top-5 jelöltje
  közé kerül a készség, de nincs döntés → `pending`; egy említés sem javasolta → `not_found`.
  Megerősítés `has` + létező sor → `confirmed` (`origin="user"`); `has_not` → `not_found`; „Később” vagy
  nincs döntés → marad `pending`. A részletek:
  - A pontos egyezésű említés **csak a saját készségét** adja (az első jelöltet), a többi jelöltjéből nem lesz függő sor. Az M1
    „hibátlan átnéző” mérése is így számolt (`evaluate.py::a_preds`, `oracle` mód); 265 említésből 3-at érint.
  - Az ember döntése mindig erősebb a kódénál: `has_not` egy `exact` sort is `not_found`-ra állít. Ugyanarra a készségre az
    utolsó döntés számít.
  - Csak az a megerősítés számít, amelynek a `cv_id`-je és a foglalkozása egyezik; a többi a munkamenet más jelöltjéé.
  - `evidence_lines`: növekvő, ismétlés nélkül. `exact`: a pontosan egyező említések sorai; `pending`: minden olyan említés
    sora, amely a készséget felkínálta; `origin="user"`: az a sor, amelyet az ember megadott; `not_found`: üres.
- **AC-5 (negatív):** `insufficient` ítéletű említés nem ad sort, hanem az `unmatched` listába kerül; a
  kitalált (a foglalkozáson kívüli) készség soha nem lesz sor.
- **AC-6 (negatív):** Egy `has_not` döntés után a készség nem lesz újra `pending` ugyanabból az
  említésből (a döntés a kulcson, `cv_id`+foglalkozás+készség, marad).
- **AC-7:** `skill_gap(occupation_uri, confirmed_uris, pending_uris, catalogue) -> SkillGapResult` a DESIGN
  7. táblázata szerint: `essential_matched`, `essential_pending`, `essential_not_found`, ugyanez
  `optional_…` előtaggal; `essential_coverage = round(matched / összes kötelező, 3)`.
  A listák a katalógus sorrendjét követik, az `unknown_skills` URI szerint rendezett: ugyanaz a bemenet ugyanazt adja.
- **AC-8 (negatív, garancia):** `essential_coverage is None`, amíg az `essential_pending` nem üres. A függő
  készség soha nem számít hiánynak (`essential_not_found`-ban nincs).
- **AC-9 (negatív):** Ismeretlen foglalkozás-URI `UnknownUri`; a nem a foglalkozáshoz tartozó (vagy nem létező) készség-URI-k
  kimaradnak, és az `unknown_skills` megnevezi őket. Ha egy URI a megerősítettek és a függők között is ott van, megerősített.
- **AC-10:** Foglalkozás kötelező készségek nélkül (0 elem): a lefedettség `None`, nem nullával osztás.
- **AC-11:** `compare_candidates(gaps: Sequence[CandidateGap]) -> Comparison | None`, ahol `CandidateGap(cv_id, alias, gap)` a
  `tools/compare.py` kis modellje: a kötelező lefedettség szerint csökkenő sorrend,
  azonos értéknél holtverseny (`rank` azonos, `tied=True`; a következő helyezés kihagyja a megosztott helyeket: 1, 1, 3;
  holtversenyben a feltöltési sorrend marad). `None`, ha kettőnél kevesebb jelölt van, vagy
  bármelyiknél `None` a lefedettség. Az opcionális készségek nem döntenek.
- **AC-12 (negatív):** A bemenet sorrendje (feltöltési sorrend) nem módosul; a kimenet nem tartalmaz
  pontszámot az `essential_coverage`-en kívül (nincs súlyozott pontszám).
- **AC-13:** A megerősítés `has` döntése egy sorra, amelynek `line` értéke hiányzik vagy nem létezik, `InvalidConfirmation`
  (`extraction/rows.py`; a végpont ezt 422-re képezi le, T-24); ugyanez, ha a készség nem a foglalkozásé (egy ilyen `has_not` hatástalan). Injekciógyanús sor
  választható: a döntés az emberé (DESIGN 11.3).
- **AC-14 (garancia):** `gap_of_rows(occupation_uri, rows: Sequence[SkillRow], catalogue, *, complete: bool) -> SkillGapResult`
  (`tools/skill_gap.py`) a sorok állapotából hívja a `skill_gap`-et. Ha `complete` hamis, a listák megmaradnak, de az `essential_coverage`
  `None` (STATUS Q103). A `complete` értéke mindig `fully_read(...)`: `ok` állapot, nincs olvasatlan sor, és van legalább egy említés. A T-19 és a T-24 csak ezen át számol lefedettséget, hogy a „függő sor nem hiány” szabály egy helyen legyen.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/matching/test_normalise_mentions.py` | a hívott `filter_uris` és küszöb a két módban | mock |
| AC-2 | `tests/matching/test_normalise_mentions.py` | három ítélet | mock |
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
| AC-13 | `tests/matching/test_rows.py` | nem létező sor; idegen készség | mock |
| AC-14 | `tests/matching/test_gap.py` | állapotonként a saját lista; egy függő sor → nincs szám; végigfutó lánc | mock |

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

- 2026-12-14, vezénylő: a kártya pontosítva a kész kód és az M1 kiértékelője alapján, a tesztek előtt (belépési pontok, a pontos
  említés jelöltjei, az emberi döntés elsőbbsége, a bizonyító sorok, a holtverseny számozása).
- 2026-12-14, test-engineer: tesztek kész (126 eset, 4 fájl + `tests/support/matching.py`), állapot `tests-ready`. Döntések, ahol a kártya
  nem egyértelmű: (1) a fájl neve `test_normalise_mentions.py`, mert a `tests/ingest/test_normalise.py` azonos nevű, és `__init__.py` nélkül
  a pytest a teljes csomagot nem gyűjti össze („import file mismatch”); (2) `has` egy `exact` soron `origin="user"` és a megadott sor
  (az ember döntése erősebb, a kártya 4. pont); (3) a `skill_gap` listáinak sorrendjét nem rögzítik a tesztek, csak a halmazt és az
  ismétlés hiányát; (4) a más `cv_id`-jű vagy más foglalkozású megerősítést előbb szűri a kód, és nem ellenőrzi (egy nem létező sorú
  idegen döntés nem hiba); (5) `has_not` idegen készségre nincs tesztelve (a kártya csak a `has`-ról szól); (6) az `exact_terms` tartalmát
  a tesztek nem látják (a `FakeRetriever` nem rögzíti), csak azt, hogy a pontos egyezés a `hu_term`-re és az `en_term`-re is működik;
  (7) egy 6. jelölt a hibásan kézzel épített említésben nem tesztelt (az `offered_candidates` = 5 a keresésnél érvényesül).
  Leggyengébb pont: a `build_rows` és a `skill_gap` kapcsolata csak az egy végigfutó tesztben van összefűzve.
- 2026-12-14, vezénylő, a tesztek átnézése: rendben. A leggyengébb pontra közös függvény lesz (AC-14), hogy a sorokból két helyen
  ne lehessen kétféleképp számolni; rögzítve a listák sorrendje (AC-7, AC-9) és az idegen készségre adott `has_not` (AC-13). +7 teszt.
- 2026-12-14, implementáló: kész, állapot `implemented`; a `tests/matching` teljes egészében zöld, `uv run poe check` zöld. Fájlok:
  `extraction/normalise.py`, `extraction/rows.py`, `tools/__init__.py`, `tools/skill_gap.py`, `tools/compare.py`; modell nem hívódik sehol.
  Döntések: (1) a `gap_of_rows` csak a `confirmed` és `pending` sorok URI-jait adja át a `skill_gap`-nek, a szabály egy helyen él; a `not_found` sor
  nem kerül át, mert a katalógus kötelező/opcionális halmazából úgyis `not_found` lesz; (2) a `build_rows` előbb eldobja a más `cv_id`-jű vagy más
  foglalkozású döntést, utána ellenőrzi az összes `has`-t (egy rossz az egész kötegre `InvalidConfirmation`), és csak ezután épít sort; a hibaüzenet nem
  idéz értéket; (3) a `normalise_mentions` az említéseket egyenként, sorban keresi (CPU-n nincs haszna a párhuzamosságnak, és a `ToolUnavailable`
  azonnal felszáll), a `exact_terms` a `hu_term` és az `en_term`; (4) a jelölt-felkínálás határa `RagConstants().offered_candidates`;
  (5) a helyezés: 1 + a szigorúan jobbak száma, a holtverseny: az azonos értékűek száma > 1. A `tests/matching/*.py` fájlokban csak az importok sorrendje
  változott (`ruff check --fix`, mert az új modulok first-party lettek), más nem.
  Leggyengébb pont: az `OFFERED` szabály (top-5 felkínált jelölt) a `build_rows`-ban a keresés `offered_candidates` értékének másolata,
  nem a keresés ténylegesen visszaadott listájáé; ha a keresés több jelöltet adna, a `build_rows` csendben levágná. Javítás: a T-19-ben a
  `build_rows` hívásakor a `RagConstants`-ot injektálni (vagy a `Mention`-ből kiolvasni), és egy tesztet írni a 6. jelöltre (a test-engineer 7. pontja).
- 2026-12-14, vezénylő, a megvalósítás átnézése: rendben, egy javítással. A `build_rows` nem vágja le újra a jelöltlistát: a hosszát
  a kereső adja, és egy itt levágott jelölt „megerősítésre vár” helyett hamis hiány lenne. Teszt: kilenc jelölt, mind `pending`.
- 2026-12-14, vezénylő, a csomag átnézése után: a sorok, a lefedettség és a sorrend kódjában 9000 véletlen esetből egy sem sértette a garanciát. Két terméki kérdés maradt:
  a kinyerés állapota nem jut el a lefedettségig (Q103), és a pontos egyezéshez nem kell, hogy a kifejezés a hivatkozott sorban is szerepeljen (Q105).
  **Mérés a mentett M1-válaszokon:** a két modell 572 említéséből 7 pontos egyezés volt, mind a 7 helyes készség; háromnál a sor és a kifejezés között nincs közös szótő, és az egyik
  bizonyíték egy munkahely címsora volt („### Eladó – …” → „áruátvétel”). Az `exact_terms` szűkítését a tesztek nem látják, mert a kereső az `en_query`-t is nézi: azonos működés.
- 2026-12-14, vezénylő: Q103 és Q105 beépítve, előbb a tesztek. A `complete` kötelező névvel megadott paraméter, hogy a T-19 és a T-24 ne felejthesse el. A szótő
  a szó első kétharmada (legalább 4 betű): a „recepciós” nem „recept”. Az M1 mentett válaszain a termék kódja azt adja, ami a Q105-ben szerepelt: gemma3 3-ból 2,
  qwen3 4-ből 2 megy megerősítésre. 18 szándékosan elrontott változatból 17-et elsőre, a 18.-at egy új tesztsorral fogják meg a tesztek.
- 2026-12-14, vezénylő: a 7. csomag átnézése után javítva: a „C# fejlesztő” sor eddig a C++-t is megerősítette, mert a szóból kiesett a jel. Előbb a teszt (8 eset).
- 2026-12-14, vezénylő: Q110 beépítve, előbb a tesztek: egy- és kétszavas kifejezésnél minden szó kell. Egy régi teszteset eredménye a döntés miatt változott („RECEPTEK alapján
  főztem”), egy másiké a szótőszabály miatt („Recepteket követtem”): mindkettő emberre vár. Az M1 mentett válaszain a 7 pontos egyezésből egy sem marad automatikus.
- 2026-12-14, vezénylő: a 8. csomag átnézése után javítva: a kód minden legfeljebb kétbetűs szót kihagyott, így a „Java programozás” sor megerősítette a „C# programozás”-t, a „Windows Server” a „Windows 10”-et.
  Előbb a teszt (10 eset, ebből 5 bukott). Mérés a valódi ESCO-címkéken: 20 000 kifejezés, egyenként 10 olyan sorral, amellyel van közös szava: a régi szabály 42 559 párt fogadott el, az új 42 040-et, új elfogadás nincs;
  mind a 118 488 címke megnevezi önmagát (STATUS Q112).
