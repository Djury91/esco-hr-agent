# T-48 – README (F5)

| Mező | Érték |
|---|---|
| Fázis | F5 |
| Szelet | 3. szelet (mérés és dokumentáció) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-28, T-36, T-44, T-47 |
| Állapot | done (2026-12-16) |
| Ág | `docs/t-48-readme`, `docs/memoria-7gb-klon` (Q193, AC-14) |
| Design-hivatkozás | `docs/DESIGN.md` § 1, 2, 3, 6.2, 12, 14.4, 19.1, 20; ADR-001–013; STATUS Q83 |

## Cél

A README egy olvasónak egy helyen elmondja, mi a probléma és miért releváns, kinek szól, miért ágens-alapú RAG, hogyan
épül fel és miért így, melyik modellt választottuk és mi az ára (licenccel együtt), mit mértünk, és hogyan indítható egy
tiszta klónból. A kártya solo: az implementáló a (dokumentum-)teszteket is megírja.

## Hatókör

Módosítható fájlok:

- `README.md`
- `docs/README-ellenorzes.md` (a tiszta klónos próba naplója; rövid)
- `tests/docs/test_readme.py`

Nem része a kártyának:

- Új mérés, új funkció. A DESIGN és az ADR-ek módosítása.

## Elfogadási kritériumok

A feladatkiírás kérdései mind külön, jól címkézett szakaszt kapnak (magyarul):

- **AC-1:** **A probléma és a relevancia.** A kis cégek HR-problémája (nincs HR-szakember, rossz felvétel ára, az ATS-ek
  hatóköre; DESIGN 1, 2.1), számokkal és forrással, ahol a DESIGN megadja.
- **AC-2:** **A felhasználói igény.** A négy használati eset (UC1–UC4), és ki használja (DESIGN 2).
- **AC-3:** **Miért ágens-alapú RAG.** Mit tud az ágens egy sima RAG-hoz képest: terv, feltételes útvonalak, `Send`, két
  emberi pont (interrupt), eszközök; ADR-001, ADR-002 hivatkozva; mit **nem** csinál (kihagyott elemek, DESIGN 19.1).
- **AC-4:** **Az architektúra és indoklása.** A fő gráf és a RAG-algráf ábrája (mermaid vagy kép), a csomópontok, az
  eszközök, az adatfolyam és az adatvédelmi sorrend (maszkolás az LLM előtt), és minden fő döntés mellett a miért
  (ADR-hivatkozással); a Docker-topológia (DESIGN 12).
- **AC-5:** **Modellválasztás és kompromisszumok.** A `gemma3:4b-it-q4_K_M` választása és a mért alternatívák
  (qwen3-instruct, 2B-s jelölt), **a licenc**: a Gemma Terms of Use tiltja az automatizált döntést a
  foglalkoztatásban, és a rendszer nem hoz ilyet; az Apache-2.0-s alternatíva és gyengébb mérése (ADR-007, STATUS Q83);
  a beágyazó (MIT) és az ESCO-licenc forrásmegjelöléssel.
- **AC-6:** **Funkcionális eredmények.** A `docs/measurements/eval-f4.md` számai: rétegenkénti mérőszámok
  darabszámmal és Wilson-intervallummal, az alapvonallal együtt; a három futás és a qwen3-abláció; a hit@3 ≥ 80%-os
  célról az őszinte ítélet a 75,6%-os hit@5-alapvonal mellett (Q48); és hogy a megerősítés „felső korlát”.
- **AC-7:** **Teljesítmény.** A `docs/measurements/loadtest.md` számai: útvonalankénti késleltetés, a szűk keresztmetszet,
  az O1 és O2 hatása, a két kapcsoló döntése, a memória; a hardverprofillal és a korlátokkal.
- **AC-8:** **Telepítési útmutató, amely tiszta klónból működik.** Előfeltételek (Docker, WSL beállítások: `.wslconfig`
  `memory=7GB` (a STATUS Q193 óta; eredetileg `memory=6GB`), `autoMemoryReclaim=dropCache`, legalább 8 GB-os lapozófájl), a lépések (`docker compose run --build --rm ingest`,
  `docker compose up --build`, opcionálisan `docker compose run --rm warm-cache`), a mock mód (`compose.mock.yaml`) és a `HW_PROFILE` profilok (`low` mock módban); a fejlesztői
  parancsok (`uv run poe check`, `test`, `test-llm`, `ingest`, `eval`, `calibrate`, `loadtest`); első indítás ideje.
- **AC-9:** **Korlátok és kockázatok.** A DESIGN 20.1 őszinte tételei (lassúság, hiányzó készségek, a megerősítés munka, a
  memória, a nem ismételhető kimenet, a hit@3 cél, a szintetikus adat) és a jogi keret (EU MI-rendelet III. melléklet,
  GDPR, nem jogi tanács; DESIGN 14.4); a bemutató nem valódi jelöltekre készült.
- **AC-10 (negatív, szabályok):** A README nem nevez meg volt munkáltatót vagy belső rendszert, nem hivatkozik a
  `private/` tartalmára, és nem tartalmaz valós személyes adatot; csak szintetikus példák vannak benne.
- **AC-11 (negatív, ESCO):** A README tartalmazza az ESCO forrásmegjelölést és az átalakított változat jelölését
  (ugyanaz a szöveg, mint a felület láblécében, T-26 AC-11).
- **AC-12:** Minden relatív hivatkozás és minden említett fájl létezik; minden README-ben említett `poe` parancs és
  `docker compose` fájl létezik a repóban (dokumentum-teszt).
- **AC-13:** Minden README-ben szereplő mérési szám megtalálható a `docs/measurements/` valamelyik fájljában (a teszt a
  `README.md` számtáblázatát veti össze vele); nincs forrás nélküli szám (PRINCIPLES 3).
- **AC-14 (docker, kézi):** **Tiszta klónos próba.** Egy új mappába klónozva, a README lépéseit szó szerint követve a
  mock-mód (`ingest`, majd `up`, a `compose.mock.yaml`-lal; T-28 AC-13) elindul, a felület elérhető, és egy `job_profile` kérés
  válaszol. A próba dátuma, gépe és eredménye a `docs/README-ellenorzes.md`-ben van; a valódi-modelles indítást a T-28/T-29
  kézi lépései fedik.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/docs/test_readme.py` | szakasz-cím és tartalom (kulcsszavak) | mock (dokumentum-teszt) |
| AC-2 | `tests/docs/test_readme.py` | UC1–UC4 említve | mock |
| AC-3 | `tests/docs/test_readme.py` | ADR-001/002 hivatkozás; kihagyott elemek | mock |
| AC-4 | `tests/docs/test_readme.py` | ábra jelen van; ADR-hivatkozások léteznek | mock |
| AC-5 | `tests/docs/test_readme.py` | licenc-kulcsszavak; ADR-007 | mock |
| AC-6 | `tests/docs/test_readme.py` | eval-számok és a 75,6% | mock |
| AC-7 | `tests/docs/test_readme.py` | teljesítmény-szakasz | mock |
| AC-8 | `tests/docs/test_readme.py` | minden parancs és fájl létezik | mock |
| AC-9 | `tests/docs/test_readme.py` | korlátok szakasz; jogi keret | mock |
| AC-10 | `tests/docs/test_readme.py` | tiltott szavak és a `private/` említése | mock |
| AC-11 | `tests/docs/test_readme.py` | ESCO-szöveg | mock |
| AC-12 | `tests/docs/test_readme.py` | linkek; `poe` feladatok a `pyproject.toml`-ban | mock |
| AC-13 | `tests/docs/test_readme.py` | számok a `docs/measurements/`-ben | mock |
| AC-14 | – | tiszta klónos próba | Docker, kézi |

## Megjegyzések az implementálónak

- A README magyarul, rövid mondatokkal; a kód és a fájlnevek angolul. Az **olvasó** a bíráló: legyen az első képernyőn
  a lényeg, és a telepítés a tetején (a „Állapot: fejlesztés alatt” sor helyére).
- Az ábrákat a DESIGN 4.1 és 6.1 mermaid-diagramjaiból vedd át; ne találj ki új szerkezetet.
- Nincs benne olyan állítás a rendszerről, amelyet nem mértünk vagy nem a DESIGN mond; a korlátok mondják ki,
  mit nem mértünk (pl. valódi felhasználói vizsgálat, κ = 0,47).
- A „nem jogi tanács” kitétel kötelező (DESIGN 14.4).
- A korlátok között szerepeljen a maszkolás (T-14) és a védett adatok kivételének (T-15) mért tökéletlensége: új
  mondatokon kb. minden negyedik védett adat bent maradt; a számok a két kártya naplójában.
- A korlátok között szerepeljen az is, hogy a felhasználó **üzenetéből** a védett elvárás („csak 30 év alatti nőt”) nem
  kerül ki: a modell látja, de a pontszámba nem számíthat, mert az csak ESCO-készségből készül.
- A korlátok között szerepeljen, hogy a prototípus egy gépre készült: nincs bejelentkezés, és a munkamenetek száma nincs korlátozva (T-22); a portok ezért csak `127.0.0.1`-en érhetők el.
- A korlátok között szerepeljen (STATUS Q133, a 13. csomag átnézése): a PDF-kinyerés időkorlátja a kérést zárja le,
  a szálat nem állítja le, így egy kóros oldal sokáig foglalhat egy szálat (egy felhasználós gépre készült);
  a `GET /v1/outbox` minden munkamenet leveleit mutatja (tárgy, idő, nyugta; cím és szöveg nélkül), mert nincs
  bejelentkezés; a `send_invitation` eszköz a jóváhagyást a hívójától kapja, ezért nem kerülhet modell kezébe
  ügynöki ciklusban (ezt a `tests/tools/test_registry.py` őrzi).
- A telepítési és mérési részben (STATUS Q134): a `calibrate` után az API-t újra kell indítani, mert a modell-háttér
  egyszer, induláskor olvassa a `calibration.json`-t; a memória-őr Windows-memóriaszámokat vár, ezért Linuxon a
  `calibrate` és a `measure-memory` mindig megáll; a `calibration.json` gépenként készül, másik gépre nem másolható
  (a fájl csak a modell digestjét és a 0,1–1000 token/s tartományt ellenőrzi, a hardverprofilt nem; STATUS Q138).
- A visszakeresési abláció (T-42, STATUS Q145) a termék indexén 30 foglalkozás- és 50 készség-lekérdezést mér (a
  szinonima-halmazok a termék indexén szivárgók); a README az n-t, a Wilson-intervallumot és a „nem azonos feltétel
  az R1-gyel” mondatot közli, nem a 180/100-at; az MRR átlag, intervallum nélkül; nincs páros különbségteszt, csak
  pontkülönbség a `weighted` változathoz. Ha a T-49 elkészül, annak bench-indexes táblája az R1-gyel azonos feltételű.
- Az értékelés korlátai között (STATUS Q140, Q142): a személyes adat ellenőrzése a maszkolt CV-ken és a válaszokon
  fut, nem a promptokon (az API a promptot nem adja ki); az R1 és az M1 alapértéke más készleten készült, ezért nem
  azonos feltételű összevetés; a hűség és a nyelv emberi mintalapon mérve.
- Az értékelés korlátai között (STATUS Q138): a gold egy szerző olvasata, amíg a második címkézés el nem készül; hat
  kérdés foglalkozása a visszakeresés hangolásához használt fejlesztési benchmarkban is gold volt (a szövegek mások),
  ezért az A és a B eredménye inkább felső becslés.

## Napló

- **2026-12-16, implementáló (részleges szállítás):** a `tests/docs/test_readme.py` (32 teszt, előbb írva) és a
  `README.md` kész az AC-1–5, AC-7–13 pontokra. **Nyitott:** az AC-6 (a `docs/measurements/eval-f4.md` még nincs;
  a README-ben csak a szakaszcím és egy helyőrző-mondat áll, értékelési szám nincs, a tesztje nincs megírva; a
  `PENDING_FILES` a tesztben az `eval-f4.md`-t engedi, az AC-6 kiveszi) és az AC-14 (a tiszta klónos próba,
  `docs/README-ellenorzes.md`, a vezénylő péntek). Az AC-13 számtáblázata a Teljesítmény szakaszban van, minden
  sor a `docs/measurements/loadtest.md` vagy az `ingest.md` megnevezett számait idézi; a modellválasztás számai
  az ADR-007-ből jönnek, nem a méréseket tartalmazó mappából. A `use_mmap` alapértelmezéssé tétele a T-50 dolga,
  a README nem állítja késznek. Tesztek: `uv run pytest tests/docs/test_readme.py` 32 zöld; ruff és mypy tiszta.
  A teljes `poe check`-et a vezénylő futtatja. **Leggyengébb pont:** az AC-10 tiltott-szó tesztje nem tartalmaz
  megnevezett volt munkáltatót (a nevet a repóba sem írom), csak a `private/`, `.env` és személyesadat-mintákat
  keresi; ha van tiltott névlista, a vezénylő adja meg, hogy a teszt hash-ekkel ellenőrizhesse.

- 2026-12-16, vezénylő (átnézés): a README négy pontja javítva. (1) A `warm-cache` parancsa `docker compose run --build --rm warm-cache` (a CLAUDE.md alakja; a kártya AC-8-a `--build` nélkül írja, akkor egy régi kép futhat), a teszt ezt keresi. (2) A „Lassú CPU-n” korlát a DESIGN 20.1 tervbecslése (2 perc, 6,5 perc) helyett a mért időt közli: a T3-ban `cv_skills` átlag 69,8 s, `cv_match` 3 CV-vel 172,0 s; a szám a teljesítmény-táblában, forrással. (3) Az O1 szövegében a „másfél-két és fél perc” helyett a kontrollok mért 150–157 s-a. (4) A κ = 0,47 az M1 fejlesztési készlet (12 CV) vak második címkézése (ADR-013), nem az értékelés goldja; a README ezt most kimondja.

- 2026-12-16, vezénylő (solo, AC-6 és a T-50 utáni frissítés):
  - **Tesztek előbb** (`tests/docs/test_readme.py`). A „Funkcionális eredmények” táblázata csak az
    `eval-f4.md`-re hivatkozik, és minden száma ott van (az AC-13 módszerével). Minden arány mellett darabszám és
    intervallum áll, a szöveg egyetlen százaléka sem forrás nélküli. Benne van a hit@3-ítélet a 75,6%-os
    alapvonal mellett (Q48), a „felső korlát”, a három alapfutás, a qwen3-regresszió és a Q190. Egyetlen mondat
    sem vár már az értékelésre. A `PENDING_FILES` kikerült, mert az `eval-f4.md` megvan.
  - **README.** A „Funkcionális eredmények” 13 soros táblázattal és hat bekezdéssel készült el. A korlát-fejezet
    hit@3-tétele most „nem igazolt”, a gold-tétel két címkézőt nevez a C és D-nél (κ = 0,85), és új tétel lett
    az E-mérés hibája (Q190). A Teljesítmény `use_mmap`-sora a T-50 óta alapértelmezést mond. A memória-ítélet
    mellé került a T-50 utáni mérés sora (`memory-first-start.md`) és a friss VM-es újramérés (Q188, Q189).
  - **Leggyengébb pont:** a memória-sor és az ítélet a csütörtök reggeli friss VM-es méréssel (Q188) változhat.
    Akkor a README táblázatsorát és a Teljesítmény bekezdését újra kell írni; ezt a teszt nem kényszeríti ki,
    csak azt, hogy a szám a mérési fájlban legyen. Nyitott még az AC-14 (péntek).
- 2026-12-16 este, vezénylő:
  - **A memória (Q188, Q189, Q193).** A friss VM-es mérés 6 és 7 GB-tal is „Nem fér el”. A README előfeltétele
    azóta `memory=7GB`, a teszt ezt várja. A Teljesítmény táblázatában a 9 órás VM, a friss 6 GB-os és a friss
    7 GB-os VM sora van, a bekezdés és a korlát-tétel ezt mondja.
  - **AC-14, a tiszta klónos próba (Q194).** A nyilvános repó klónja (`75f1396`), a README mock-lépései szó
    szerint, a `-d` kivételével. Az ingest 624 s, az indítás után a felület HTTP 200-at adott, és egy `job_profile`
    kérés a raktáros foglalkozást adta hivatkozással. Részletek: `docs/README-ellenorzes.md`. A próba két hibája a
    próbaszkriptben volt, nem a termékben.
  - **Leggyengébb pont.** A próba előmelegített Docker-gyorsítótárral futott, csak Windows-on. Egy friss gépen az
    első építés tovább tart, és Linuxon vagy macOS-en nem próbáltuk; a jegyzőkönyv ezt kimondja.
