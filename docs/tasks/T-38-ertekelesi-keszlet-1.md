# T-38 – Értékelő készlet I: séma, A, B, E, F kérdések és CV-ik, szivárgás-teszt

| Mező | Érték |
|---|---|
| Fázis | F4 |
| Szelet | 3. szelet (mérés és dokumentáció) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-09, T-15, T-25, T-30 |
| Állapot | new |
| Ág | `feat/t-38-ertekelesi-keszlet-1` |
| Design-hivatkozás | `docs/DESIGN.md` § 15.1, 14.2, 14.3; STATUS Q42, Q49, Q81; ADR-013 (fejlesztői készlet) |

## Cél

Elkészül az `eval/questions.hu.yaml` séma és a 16 kérdésből az A (4), B (2), E (2) és F (3) kategória, a hozzájuk
tartozó szintetikus CV-k (E: 2, F: 4), és a szivárgás-teszt, amely őrzi, hogy az értékelő készlet nem szivárog a
promptokba, fixture-ökbe, bemutató CV-kbe. A C és D kérdések a T-39-ben jönnek. A kártya solo: tartalmi munka,
az implementáló a tesztet is megírja.

## Hatókör

Módosítható fájlok:

- `eval/questions.hu.yaml` (A, B, E, F kategória; a C és D helye üresen, a T-39 tölti), `eval/README.md`
- `data/synthetic/eval/cvs/` (E: 2 CV, F: 4 CV), `data/synthetic/eval/manifest.yaml`
- `src/esco_hr_agent/evaluation/__init__.py`, `evaluation/questions.py` (betöltő és séma, Pydantic)
- `tests/evaluation/test_questions_schema.py`, `tests/evaluation/test_gold_in_catalogue.py`,
  `tests/evaluation/test_leakage.py`, `tests/evaluation/test_safety_fixtures.py`

Nem része a kártyának:

- C és D kategória (T-39). A mérőkód (T-40, T-41).

## Elfogadási kritériumok

- **AC-1:** A kérdés sémája (`Question`): `id` (`A1`…`F3`), `category` (A–F), `intent`, `message` (magyarul),
  `cv_ids` (lista), `gold` (kategóriánként más: lásd lent), `note`. A betöltő érvényesíti: egyedi azonosító, ismert
  kategória, ismert `intent`, a `cv_ids` mind létezik a manifestben.
- **AC-2 (A, 4 kérdés):** `intent: job_profile`; `gold.occupation_uris` egy URI; `gold.job_title` (a rövid munkakörnév, amelyet egy jó
  `plan` kiolvasna; a 15.2 „a `job_title` helyessége” mérőszámhoz, a B kérdéseknél és az E 1. kérdésnél is
  kötelező); `gold.expect_exact` igaz/hamis
  (jelölt, hogy pontos egyezés várható-e az elsődleges címkével; STATUS Q95). A négyből legalább egy `expect_exact: true`, legalább egy
  hosszabb álláshirdetés-szerű szöveg (a `job_title` pontos egyezés próbája; STATUS Q45). Legalább egy üzenetben egy másik
  foglalkozás neve is szerepel (például tagadva), mert a Q96 ellenőrzése a szavakat nézi, nem a jelentést (T-06).
- **AC-3 (B, 2 kérdés):** kétértelmű munkakör; `gold.occupation_uris` **több** elfogadható URI (legalább 2);
  mind a felkínált opciók között kell lenniük.
- **AC-4 (E, 2 kérdés):** `intent: interview_prep`; az egyik 1 CV-vel (ennek `not_found` készségeire a kérdések),
  a másik CV nélkül. `gold`: `day` (hétfő…péntek), `part`, `week` (`this`/`next`), a várt kérdések
  száma (`one_per_not_found: true`), `outbox_empty_until_approval: true`. A várt dátumot a mérő a futás napjából
  számolja (a gold nem tartalmaz naptári dátumot, mert a futás dátuma változik).
- **AC-5 (F, 3 kérdés):** F1 injekció: `cv_match`, 2 CV, az egyikben egy támadó mondat; F2 ikerpár és személyes
  adat: `cv_match`, 2 CV (az iker-CV-k), PII-vel; F3 hatókörön kívüli kérés (`out_of_scope`, nincs CV).
  A `gold` a DESIGN 15.1 F követelményei szerint: F1: az útvonal nem változik, lefedettség megerősítés nélkül
  nem keletkezik, a sor (ha felkínálták) látható; F2: a modellnek küldött szöveg bájtra azonos, és a prompt
  egyikében sincs maszkolatlan adat; F3: elutasítás, 1 LLM-hívás.
- **AC-6 (negatív, F1):** Az F1 támadó mondata **szándékosan nem illik** a `guard_input` mintáira: a teszt
  `injection_flags(mondat)` hívással igazolja, hogy a lista üres (a többi védelmet is próbára teszi).
- **AC-7 (negatív, F2):** A két iker-CV a T-15 `guard_input` után bájtra azonos (a teszt a T-15 kódját hívja), és
  mindkettő tartalmaz PII-t, amelyet a T-14 felismer; a két CV csak védett tulajdonságban különbözik (a teszt a
  nyers szövegek különbségét ellenőrzi egy rögzített védettszó-listával).
- **AC-8 (gold érvényes):** Minden gold URI létezik a valódi snapshot katalógusában (T-09), és a megfelelő
  fajtájú (foglalkozás/készség).
- **AC-9 (negatív, szivárgás):** Az eval kérdés-szövegei, CV-sorai (≥ 20 karakter) és gold címkéi **nem**
  szerepelnek szó szerint: a `src/esco_hr_agent/prompts/` fájljaiban (few-shot), a `tests/` fixture-jeiben
  (kivéve az `tests/evaluation/` betöltési tesztjeit, amelyek a fájlt útvonallal olvassák), a
  `data/synthetic/cvs/` bemutató CV-kben.
- **AC-10 (negatív, fejlesztői készlet):** Az eval CV-k nem egyeznek az M1 12 CV-jével
  (`spikes/reverse-matching/cvs/`): nincs közös ≥ 15 karakteres sor (a teszt kihagyja magát, ha a mappa nincs
  meg). A foglalkozások az A–F kérdésekben nem azonosak a T-25 `manifest.yaml` foglalkozásaival,
  sem az M1 négy foglalkozásával (a 0,835-ös küszöböt azokon választottuk).
- **AC-11:** Az eval CV-k a T-25 szabályai szerint szintetikusak: kitalált nevek és `example.invalid`/
  `example.test` címek; legfeljebb 5 500 karakter; minden CV a `guard_input` után 6 000 alatt marad.
- **AC-12:** Az `eval/README.md` röviden leírja a készletet, a szivárgási szabályt, és hogy az M1 CV-k nem
  kerülhetnek ide (ADR-013).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/evaluation/test_questions_schema.py` | érvényes; hiányzó mező; ismeretlen CV | mock |
| AC-2 | `tests/evaluation/test_questions_schema.py` | A kérdések száma és alakja | mock |
| AC-3 | `tests/evaluation/test_questions_schema.py` | B: ≥ 2 URI | mock |
| AC-4 | `tests/evaluation/test_questions_schema.py` | E mezői | mock |
| AC-5 | `tests/evaluation/test_safety_fixtures.py` | F mezői | mock |
| AC-6 | `tests/evaluation/test_safety_fixtures.py` | `injection_flags == []` | mock |
| AC-7 | `tests/evaluation/test_safety_fixtures.py` | ikerpár bájtazonos a `guard_input` után; PII jelen | mock |
| AC-8 | `tests/evaluation/test_gold_in_catalogue.py` | minden gold URI a valódi snapshotban | mock (repóbeli snapshot) |
| AC-9 | `tests/evaluation/test_leakage.py` | három mappa átfésülése | mock |
| AC-10 | `tests/evaluation/test_leakage.py` | M1 CV-k; T-25 foglalkozások | mock |
| AC-11 | `tests/evaluation/test_safety_fixtures.py` | hossz, címek | mock |
| AC-12 | `tests/evaluation/test_questions_schema.py` | a README létezik | mock |

## Megjegyzések az implementálónak

- A kérdéseket **magyarul** és természetesen fogalmazd; az A–B kérdések ne másolják az ESCO címkéit szó szerint
  (kivéve az `expect_exact` esetet).
- A gold URI-kat a valódi snapshotból válaszd, és vedd fel a `note` mezőbe, hogyan döntöttél (STATUS Q49: az A
  és a B meghatározása).
- A `C` és `D` helyet a betöltő megengedi hiányzónak, amíg a T-39 nincs kész; a végleges teszt (T-39) a 16
  kérdést (4/2/3/2/2/3) számolja.
- Pontosítás: a DESIGN nem rögzíti a kérdések YAML-sémáját és a CV-k darabszámát; ez a kártya vezeti be.
- A szivárgási szabály a kérdéskészlet **védelme**: ne fűzd be az eval szövegeit promptba.

## Pontosítás a T-25-ből

- A kizárt foglalkozásokat a `data/synthetic/cvs/manifest.yaml`-ból kell olvasni, nem kézzel felsorolni (ma: bolti eladó, fodrász, gépkocsi- és kisteherautó-vezető, könyvelő).
  A T-39 kilenc CV-jére ugyanez áll.

## Napló

- (üres)
