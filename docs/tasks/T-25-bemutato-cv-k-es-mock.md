# T-25 – Bemutató önéletrajzok és a bemutató mock háttér

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-03, T-04, T-06, T-15, T-16, T-21 |
| Állapot | implemented |
| Ág | `feat/cs-10-felulet` |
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
- `pyproject.toml`, `uv.lock` (PyYAML: a vezénylő már bevezette, ugyanazokkal a sorokkal, mint a 12. csomag)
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

## Pontosítások (2026-12-14, a kész kódhoz igazítva)

Az alábbiak felülírják a fenti AC-k érintett részeit.

**Bemutató CV-k**

- **A manifest mezői (AC-1, AC-5):** `cv_id`, `file`, `title`, `occupation_uri`, `occupation_label`, `group` (a közös foglalkozású három CV-nél
  azonos, a többinél `null`), `fit` (`strong`/`partial`/`weak`), `note`. Az `occupation_uri`-t a teszt a repóbeli snapshot katalógusában
  ellenőrzi. Tilos az M1 négy foglalkozása (szakács, irodai adminisztrátor, raktári dolgozó, webfejlesztő; az URI-k:
  `spikes/reverse-matching/README.md`).
- **Legyen mit megmutatni:** a csoport erős CV-jében legalább két sor szó szerint megnevezi a foglalkozás egy-egy kötelező készségének
  címkéjét (ebből lesz `confirmed`), a többi sor körülírja a készségeket (ebből `pending`). Teszt: a T-18 egzakt egyezése a valódi
  snapshoton, modell nélkül. A gyenge CV-ben ne legyen egy sem.
- **Mindkét út látszik:** legalább egy CV-ben több mint 15 tapasztalati sor van (a kinyerés folytató hívását mutatja, Q104), a többiben legfeljebb
  15, hogy a bemutató gyors maradjon.
- **Személyes adat (AC-3, AC-7):** a telefonszám a maszkoló mintáira illő, de nem kiosztott szám; e-mail csak `example.invalid` vagy
  `example.test`. A név a fejlécben legyen; folyó szövegben lista nélküli név ne szerepeljen (a maszkoló ismert korlátja, T-14).
- **Injekciós sor (AC-4):** az `injection_flags` jelöli; a CV többi sora ép marad.
- Cégnév: általános, kitalált („Sarki Kávézó”). Egyetlen volt munkáltató vagy valós cég neve sem szerepelhet.

**`DemoMockBackend`**

- A `create_llm`: `LLM_BACKEND=mock` és `APP_MODE=test` → szkriptelt `MockBackend` (mint ma); `demo`, `loadtest` → `DemoMockBackend`.
- `model = "demo-mock"`, `digest = "demo-mock-v1"`: a digest a kinyerési gyorsítótár kulcsának része, így a bemutató mock válasza soha nem
  keveredik a valódi modellével vagy a tesztekével. Ha a szabály változik, a verzió is nő.
- A szabály csak a `request.user` címkézett blokkjait olvassa (`<message>`, `<cv>`, `<facts>`, `<query>`), a rendszer-promptot nem. A `tagged()` a
  `<` és `>` jelet `‹` és `›` jelre cseréli.
- Minden válasz átmegy a valódi `LLMClient.generate_structured`-ön a valódi sémával, javító hívás nélkül; a teszt ezt nézi, nem a nyers
  JSON-t. Üres üzenetre, üres CV-re és 15-nél több sorra is.
- `extract_skills.v3`: a számozott sorok közül az első 15 tapasztalati sor, a valódi sorszámmal. A folytató hívás a még nem idézett sorokat
  kapja, ugyanaz a szabály ott is véget ér (üres lista, ha nincs több).
- `summary.v1`: az 1. tényből készült mondat átmegy a hivatkozás-ellenőrzőn (T-20): a teszt szerint a megtartott mondatok száma legalább 1.
- `plan.v1`: kulcsszavak ékezet nélkül is; ismeretlen kérésre `out_of_scope`. A `job_title` csak akkor, ha a szöveg egyértelműen megnevezi
  („… állásra”, „…t keresünk”), különben `null`.
- `interview_questions.v1`: nem itt, a T-33 adja hozzá.
- **Nem állít többet, mint ami:** a válasz modell nélkül készül, ezt a `/ready` `mock` mezője és a felület „MOCK” jelzése mutatja (T-26).

## Napló

- 2026-12-14, implementáló (solo, tesztek előbb): a hat CV, a `manifest.yaml`, a `data/synthetic/README.md`, a
  `DemoMockBackend` (`llm/demo_mock.py`), a gyár (`llm/factory.py`: `test` → szkriptelt mock, `demo`/`loadtest` →
  `DemoMockBackend`) és a `llm/__init__.py` exportja kész. Tesztek: `tests/unit/test_demo_cvs.py`,
  `tests/llm/test_demo_mock.py`, segéd: `tests/support/demo.py`. Egyetlen meglévő teszt sem változott.
  - **Foglalkozások** (a snapshotból, nem az M1 négy): bolti eladó (a csoport: cv-01 erős 6, cv-02 részleges 2,
    cv-03 gyenge 0 megerősített kötelező készség), fodrász (cv-04, 5), gépkocsi- és kisteherautó-vezető (cv-05, 2),
    könyvelő (cv-06, 6; 22 tapasztalati sor, ezért kétszeri kinyerő hívás). A számokat a `test_the_fit_of_every_cv_is_measured_by_the_real_exact_match`
    méri a valódi snapshot katalógusán, a valódi guarddal, kinyeréssel, címkekereséssel és sorokkal, modell nélkül.
  - **Döntések, amelyeket a kártya nem hozott meg.** (1) A `hu_term` a sor szavai a `:`, `;` vagy gondolatjel előtt
    (legfeljebb 100 karakter): így egy `Kasszát működtet: ...` sor szó szerint a címke, és a T-18 egzakt egyezése
    megerősíti. (2) „Tapasztalati sor” = felsorolásjeles sor vagy legalább 3 szavas mondat, a `#` fejléc és a
    helyőrzős sor nem. (3) `job_title`: a `... állásra` előtti szó, vagy a `...t keresek/keresünk` előtti szó
    tárgyrag nélkül; egy `-i` végű jelző (`bolti`) hozzátartozik. Általános szavak (`munkatárs`, `kolléga`)
    nem cím. (4) `target_candidate` és `constraints` mindig `null`: az ütemezés és a jelölt-hivatkozás a T-30/T-33 dolga.
    (5) `rewrite_query.v1` üres kérésre `[""]`-t ad (a séma 1 elemet kér; a hívó üres szót eldob). (6) `summary.v1`
    az 1. tény nélkül üres szöveget ad, nem talál ki mondatot. (7) A `DemoMockBackend` nem tárolja a hívásait
    (nincs `calls`), mert a terheléses teszt órákig futhat. (8) A `llm` csomag a `domain` alatt van (körkörös import),
    ezért a helyőrző-mintát a `demo_mock.py` megismétli, és a fejlécet csak a `#` jelzi.
  - **Leggyengébb pont:** a szabály a sort nem érti: a „2020 óta: Hajsziget Fodrászszalon” sorból is „készség” lesz
    (`2020 óta`), és a `job_title` egy szó (a `gépkocsi- és kisteherautó-vezető` nem találja meg a címkét). A bemutató
    ettől nem hazudik, mert minden találatot a kód ellenőriz, de a „részleges” és „függőben” kép szegényebb, mint a modellé.
    Javítás: a T-37 melegítő és a T-44 mérés előtt a kinyerésből az évszámos fejléc-sorokat egy kis szabállyal kihagyni.
- 2026-12-14, vezénylő átnézés (a hat CV, a jegyzék, a mock és a tesztek végigolvasva, saját mondatokkal kipróbálva), teszt előbb:
  - **Szűrési hiány a cv-02-ben:** a „Tizenkét évig a gyerekekkel voltam otthon” és „a gyerekek már iskolások” átment a védett adatok szűrőjén (T-15),
    tehát a gyermekre utaló adat eljutott volna a modellhez. A CV szövege maradt, a szűrő bővült (`protected_family.txt`), mert ilyen mondat valódi
    önéletrajzban is áll. Új teszt: a hat bemutató CV-ben a kapu után nem marad családi állapotra, gyermekre, vallásra vagy életkorra utaló szó.
  - **Évszámos fejléc:** a „2020 óta: Hajsziget Fodrászszalon” és a „2017–2020: …” sorból már nem lesz álkészség.
  - **Hétköznapi kérések:** „Keresek egy könyvelőt”, „Kell egy pincér”, „Szakácsra lenne szükségem”, „Fodrászt vennék fel” (`job_profile`), „Írj kérdéseket
    a jelölthöz” (`interview_prep`), „Mit tud a jelölt?” (`cv_skills`); a „gépkocsi- és kisteherautó-vezetőt” teljes névként jut a keresőhöz.
  - **Marad, okkal:** a bemutató mock összefoglalója egy mondat (az 1. tény); a „balesetem nem volt” kivétele (T-15, ismert korlát).
