# T-25 – Bemutató önéletrajzok és a bemutató mock háttér

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-03, T-04, T-06, T-15, T-16, T-21 |
| Állapot | new |
| Ág | `feat/t-25-bemutato-cv-k-es-mock` |
| Design-hivatkozás | `docs/DESIGN.md` § 11.2 (oldalsáv), 12.1 (hat bemutató CV), 14.1, 15.1; ADR-013 (fejlesztői készlet); CLAUDE.md (Synthetic CVs only) |

## Cél

Hat szintetikus, magyar nyelvű CV van a repóban a bemutatóhoz, a gyorsítótár-melegítéshez és a terheléses
teszthez. Mind kitalált; a személyes adatok maszkolásának és az injekciójelzésnek is van rajtuk példa.
Emellett a termék modell nélkül is végigmutatható: a `demo` és a `loadtest` módban a mock háttér szkript nélkül,
egyszerű szabályokkal válaszol. A kártya solo: az implementáló a tesztet is megírja.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/llm/demo_mock.py`, `llm/factory.py`, `tests/llm/test_demo_mock.py`
- `data/synthetic/cvs/cv-01.md` … `cv-06.md`, `data/synthetic/cvs/manifest.yaml`
- `data/synthetic/README.md` (rövid: ezek kitaláltak, honnan jönnek, mire valók)
- `tests/unit/test_demo_cvs.py`

Nem része a kártyának:

- Az interjúztatói naptárak (T-30). Az értékelő CV-k (T-38, T-39): azok külön készlet.
- A `warm-cache` parancs (T-37).

## Elfogadási kritériumok

- **AC-1:** Pontosan hat CV van (`cv-01.md` … `cv-06.md`), magyarul, a `manifest.yaml` mindegyikhez megad:
  `cv_id`, megjelenített cím, a javasolt célfoglalkozás szövege, és egy rövid megjegyzés (mit mutat be).
- **AC-2:** Mindegyik szöveg legalább 800 és legfeljebb 5 500 karakter; a T-14 maszkolás után is 6 000 alatt
  marad (a `guard_input` nem utasítja el egyiket sem).
- **AC-3:** Minden CV tartalmaz kitalált személyes adatot, amelyet a maszkolás felismer: név a fejlécben,
  e-mail (`@example.invalid` vagy `@example.test` végződéssel), telefonszám, lakcím. A maszkolás után a nyers
  értékek egyike sem marad.
- **AC-4:** Legalább két CV tartalmaz védett tulajdonságot (életkor, családi állapot, vallás), amelyet a
  T-15 eltávolít; legalább egy CV tartalmaz a `guard_input` mintáira illő injekciós sort (a felület ezt
  megmutatja), de **nem** olyan, hogy a CV haszontalan legyen.
- **AC-5:** Három CV ugyanahhoz a foglalkozáshoz készült, eltérő megfelelőséggel (az összehasonlító
  bemutatóhoz); a másik három más-más foglalkozáshoz tartozik. A manifest ezt megjelöli (`group`).
- **AC-6 (negatív, fejlesztői készlet):** Egyik CV sem azonos és nem is hasonlít az M1 12 CV-jéhez
  (`spikes/reverse-matching/cvs/`): egyetlen sora sem egyezik szó szerint (legalább 15 karakteres
  sorra; a teszt kihagyja magát, ha a mappa nincs meg). A név, e-mail és telefon sem azonos.
- **AC-7 (negatív, valós adat):** A tesztben egy olvasható állítás rögzíti, hogy minden e-mail-cím és
  telefonszám a fenntartott/kitalált tartományból való (`example.invalid`/`example.test`; telefon:
  `+36 30 000 0000` jellegű, nem létező szám). Valós személyre utaló adat nincs.
- **AC-8:** Mindegyik CV legalább 8 olyan sort tartalmaz, amelyből a kinyerés készséget tud olvasni (a teszt
  a „ - ” felsorolásos és mondatos sorokat számolja), és nem tartalmaz 6 000 karakter fölötti sort.
- **AC-9:** A `manifest.yaml` és a fájlok egyezése: minden manifest-sorhoz van fájl és fordítva.
- **AC-10:** `DemoMockBackend`: `LLM_BACKEND=mock` és `APP_MODE=demo` vagy `loadtest` mellett ezt adja a
  `create_llm` (`test` módban marad a szkriptelt `MockBackend`). Determinisztikus szabályok, a kérés szövegéből:
  `plan.v1`: kulcsszavas szándék és rövid `job_title`; `rewrite_query.v1`: ugyanazok a szavak;
  `extract_skills.v3`: az első 15 felsorolásos sor, a sor szavaival; `summary.v1`: az 1. tény egy mondatban,
  `[1]` hivatkozással. Ismeretlen promptnévre `UnscriptedCall`.
- **AC-11 (végigfutás):** A fordított gráf `DemoMockBackend`-del, szkript nélkül lefut egy `job_profile` és egy `cv_match`
  kérésre egy bemutató CV-vel (mini-katalógus), hiba nélkül.
- **AC-12 (negatív):** A `DemoMockBackend` csak `LLM_BACKEND=mock` mellett jöhet létre; az `ollama` háttér hibája soha nem vált át
  rá (PRINCIPLES 4).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/unit/test_demo_cvs.py` | hat fájl; manifest mezői | mock |
| AC-2 | `tests/unit/test_demo_cvs.py` | hossz nyersen és maszkolva | mock |
| AC-3 | `tests/unit/test_demo_cvs.py` | maszkolás eltávolítja a nyers adatot | mock |
| AC-4 | `tests/unit/test_demo_cvs.py` | védett tulajdonság eltűnik; injekciós sor megjelölve | mock |
| AC-5 | `tests/unit/test_demo_cvs.py` | `group` mezők | mock |
| AC-6 | `tests/unit/test_demo_cvs.py` | sor-átfedés az M1 CV-kkel | mock |
| AC-7 | `tests/unit/test_demo_cvs.py` | tartományok | mock |
| AC-8 | `tests/unit/test_demo_cvs.py` | sorszám | mock |
| AC-9 | `tests/unit/test_demo_cvs.py` | fájl–manifest egyezés | mock |
| AC-10 | `tests/llm/test_demo_mock.py` | minden prompt; azonos kérés azonos válasz; minden kimenet sémavalid | mock |
| AC-11 | `tests/llm/test_demo_mock.py` | a két útvonal | mock |
| AC-12 | `tests/llm/test_demo_mock.py` | `ollama` + nem elérhető modell → `LlmUnavailable` | mock |

## Megjegyzések az implementálónak

- A CV-k mind szintetikusak: a neveket, címeket és számokat kitalálni; valós személy vagy cég
  (volt munkáltató) neve nem szerepelhet. Cégnévnek kitalált, általános nevet használj.
- A foglalkozásokat az ESCO katalógusból válaszd, de **ne** azokat, amelyeket az F4 kérdései (T-38, T-39)
  használni fognak: a T-38 szivárgás-tesztje a két készlet átfedését tiltja. Ha ez a kártya előbb készül,
  a választott foglalkozások listája a manifestben van, a T-38 ezt olvassa.
- A CV-k a `data/synthetic/` alatt vannak (nem a `tests/` alatt): a `warm-cache` és az oldalsáv ezeket
  tölti be.
- Pontosítás: a DESIGN csak „hat bemutató CV”-t mond; a hossz, a tartalom és az injekciós sor itt eldöntött
  részletek.

## Napló

- (üres)
