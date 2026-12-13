# T-43 – A B módszer mint a megerősítési lista második forrása (ablációs kód)

| Mező | Érték |
|---|---|
| Fázis | F4 |
| Szelet | ha marad idő (STATUS Q93); a három szelet után |
| Méret | S |
| Típus | solo |
| Függ ettől | T-18, T-41 |
| Állapot | new |
| Ág | `feat/t-43-b-modszer-ablacio` |
| Design-hivatkozás | `docs/DESIGN.md` § 15.3 (4.), 19.1; ADR-013 (4. döntés: B nem kerül az első változatba); STATUS Q79 |

## Cél

A B módszer (CV-mondatok keresése a foglalkozás készségei között, LLM nélkül) csak mérési kódként él az
`evaluation/` alatt, és az alapfutás elmentett kinyeréseiből kiszámolja a megerősítési lista visszahívását és sorszámát
B nélkül és B-vel (STATUS Q79). A termékbe a B nem kerül be.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/evaluation/method_b.py`, `evaluation/ablation_b.py`, `evaluation/cli.py` (`ablation-b`)
- `tests/evaluation/test_method_b.py`, `tests/evaluation/test_ablation_b.py`

Nem része a kártyának:

- A termék gráfja: a B **nem** kerül a `graph/` vagy a `tools/` alá (ADR-013).

## Elfogadási kritériumok

- **AC-1:** `propose_by_sentence(cv, occupation, search)`: a CV mondatonként (a `MaskedCv` sorai,
  felsorolásjel levágva, a mondathatár `[.!?]` után szóköz és nagybetű), a foglalkozás kötelező és opcionális
  készségei között szűrt keresés (`filter_uris`, `tau_low` 0,835), mondatonként a fúzionált első **3** találat
  (`K_PROPOSE = 3`) javaslat; a fejléc-, helyőrzős és injekciós sorokat kihagyja (T-15 szabályai).
- **AC-2 (negatív):** A B nem hív LLM-et (a mock hívásnaplója üres), és a termék (`src/esco_hr_agent/` a
  `evaluation/` nélkül) nem importálja az `evaluation.method_b`-t (a teszt az importgráfot ellenőrzi).
- **AC-3:** `ablation_b(base_run_dir, questions)`: az elmentett alapfutás-eredményekből (T-40) kiszámolja a D
  kérdésekre: a felkínált lista visszahívását a gold fedett kötelező készségekre és az átnézendő kötelező sorok
  számát CV-nként **B nélkül** (az A lista) és **B-vel** (az A és a B javaslatainak uniója).
- **AC-4:** A kimenet mellett áll az M1 alapvonal (A lista 73,8% és 16,2 sor, B-vel az M1-ben 88,5% és kb. 22,1 sor
  a 26,75 kötelező készségből; ADR-013 4. döntés) és Wilson-intervallum a visszahívásra (T-41).
- **AC-5 (negatív):** Ha az alapfutás-könyvtár hiányos (hiányzó D-kérdés eredmény) vagy mock-futás, az abláció
  megtagadja a számolást és megnevezi az okot.
- **AC-6:** A jelentés kimondja a kapcsolódó ítéletet: mennyit szűr még a lista (a „nincs szűrés” határ a
  kötelező készségek száma), és hogy a B csak ablációként készült.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/evaluation/test_method_b.py` | mondatbontás; top-3; kihagyott sorok; hamis kereső | mock |
| AC-2 | `tests/evaluation/test_method_b.py` | nincs LLM-hívás; importgráf | mock |
| AC-3 | `tests/evaluation/test_ablation_b.py` | kézzel készített alapfutás-fixture | mock |
| AC-4 | `tests/evaluation/test_ablation_b.py` | alapvonal és intervallum a jelentésben | mock |
| AC-5 | `tests/evaluation/test_ablation_b.py` | hiányos; mock-futás | mock |
| AC-6 | `tests/evaluation/test_ablation_b.py` | a jelentés ítélete | mock |

## Megjegyzések az implementálónak

- Kiindulás (másolni): `spikes/reverse-matching/method_b.py` (`run_config`) és a `m1_common.py` (`cv_text`, `Unit`,
  `_SENTENCE_END`, `_BULLET`, `K_PROPOSE`, `SkillSearch.search`). A spike-ot nem importáljuk.
- Pontosítás: az ADR-013 szerint „B és C kódja a spike-ban marad”, a DESIGN 15.3 mégis B-ablációt kér; ez a kártya az
  `evaluation/` alatt újraírja (mérési kód, nem termék).
- Az abláció az alapfutás elmentett eredményeiből számol: nem indít új LLM-futást.

## Napló

- (üres)
