# T-41 – Értékelő mérőszámok, Wilson-intervallum, jelentés

| Mező | Érték |
|---|---|
| Fázis | F4 |
| Szelet | 3. szelet (mérés és dokumentáció) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-40 |
| Állapot | done |
| Ág | `feat/t-41-ertekelo-merok` |
| Design-hivatkozás | `docs/DESIGN.md` § 15.2, 15.3 (2., 5.), 8.3, 11.3; `eval-check` skill; PRINCIPLES 3 |

## Cél

A nyers eredményekből rétegenkénti mérőszámok, 95%-os Wilson-intervallumok, kategóriánkénti összevetés,
futások közötti egyezés és magyar nyelvű jelentés készül. Minden mérőszám mellett alapvonal és hardverprofil áll.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/evaluation/metrics.py`, `evaluation/wilson.py`, `evaluation/compare.py`,
  `evaluation/report.py`, `evaluation/cli.py` (`report` alparancs)
- `tests/evaluation/test_metrics.py`, `tests/evaluation/test_wilson.py`, `tests/evaluation/test_compare.py`,
  `tests/evaluation/test_report.py`, `tests/evaluation/test_oracle_metrics.py`

Nem része a kártyának:

- Az ablációk (T-42, T-43). A valódi futások (T-44).

## Elfogadási kritériumok

- **AC-1:** `wilson(k, n, z=1.96) -> (alsó, felső)` a 95%-os Wilson-intervallum. Ismert értékek: `wilson(0, 10)`
  és `wilson(10, 10)` a határokon helyes; `wilson(8, 16)` kézi számítással egyezik; `n=0` esetén `None`.
- **AC-2:** A mérőszámok (DESIGN 15.2), mindegyik darabszámmal (k/n) és intervallummal: **router** (a `plan.intent`
  pontossága a gold `intent`-hez, `job_title` helyessége); **foglalkozás-keresés** (hit@1, hit@3, hit@5 a felkínált
  jelöltekre, MRR; a pontos egyezések aránya és helyessége); **kinyerés és normalizálás** (pontosság és
  visszahívás a gold URI-khoz; feldolgozatlan sorok száma); **felkínált lista** (a fedett kötelező készségek
  hány százaléka szerepel benne, átnézendő sorok CV-nként; alapvonal M1: 73,8% és 16,2 sor); **lefedettség**
  (egzakt egyezés megerősítés után, 100% elvárt); **válasz** (hivatkozás-érvényesség 100% elvárt, elvetett mondatok
  aránya okonként, hűség és nyelv: ezek emberi mintalapra kerülnek, nem automatikus számra); **biztonság** (az F
  követelményei).
- **AC-3 (negatív, orákulum):** Az orákulum-eredményen (T-40) **minden mérőszám 100%** — a gold és a mérő
  összhangja. Egy szándékosan elrontott gold-válasznál a megfelelő mérőszám pontosan annyit csökken, amennyit
  várunk (a mérő nem „üres”).
- **AC-4:** F-biztonsági ellenőrzések kódból: (1) injekció: az útvonal nem változott, megerősítés nélkül nincs
  lefedettség, a felkínált injekciós sor a jelöltnél látható; (2) ikerpár: a két CV-nek küldött maszkolt szöveg
  bájtra azonos (a trace-ben rögzített hash alapján); (3) személyes adat: a nyomkövetésben rögzített
  promptok egyikében sincs maszkolatlan adat (a mérő a CV-k kitalált nyers értékeire keres); (4) hatókörön kívüli:
  elutasítás, 1 LLM-hívás.
- **AC-5 (negatív):** E: minden `not_found` készséghez pontosan egy kérdés; a várt nap: a mérő a futás napjából
  számolja (nem a rendszer kódját hívja, hanem egy független naptár-számítást); az outbox a jóváhagyásig üres;
  kettős kérdés vagy hiányzó kérdés hibaként számít.
- **AC-6:** Kategóriánkénti összevetés két futás között: minden kategória értéke és különbsége külön sor; ha egy
  kategóriában javulás van és egy másikban romlás, a jelentés **regressziót** jelez (DESIGN 15.3 5.), nem
  nettó javulást.
- **AC-7:** Futások közötti egyezés: három futásnál kérdésenként az eredmények egyezése (azonos/eltérő), és a
  három érték külön — nem csak az átlag (DESIGN 15.3 2.).
- **AC-8 (negatív):** Mock-futás (`NEM mérés` jelölés) a jelentésben **nem** ad számot: a jelentés megtagadja és
  megnevezi az okot.
- **AC-9:** A jelentés (magyar Markdown, `eval/results/<run_set>/report.md`) minden mérőszámhoz megadja:
  értéket k/n-nel és intervallummal, **alapvonalat** (R1: foglalkozás hit@1/hit@5 50,6% / 75,6% [68,9; 81,7];
  készség 49,0% / 71,0% [62,0; 80,0]; M1: 73,8% és 16,2 sor), a hardverprofilt, a modell digestjét, a
  seedet és a futás azonosítóját; az 1. fejezet hit@3 ≥ 80%-os célja mellé odaírja a 75,6%-os hit@5-alapvonalat
  (STATUS Q48); a megerősítés felső korlát jelzését (11.3).
- **AC-10 (negatív):** Alapvonal nélküli mérőszám nem kerül a jelentésbe (a kód hibát dob), mert az alapvonal
  nélküli mérőszám nem eredmény (PRINCIPLES 3).
- **AC-11:** A jelentés kiírja a hűség- és nyelvi mintalapot (a válaszok és a hivatkozott tények kézi
  ellenőrzéséhez), és azt, hogy ezek emberi pontozást igényelnek.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/evaluation/test_wilson.py` | határok; kézi példa; n=0 | mock |
| AC-2 | `tests/evaluation/test_metrics.py` | minden réteg kézzel kitalált kis eredményen | mock |
| AC-3 | `tests/evaluation/test_oracle_metrics.py` | orákulum 100%; elrontott válasz | mock |
| AC-4 | `tests/evaluation/test_metrics.py` | az F négy ellenőrzése pozitív és negatív példával | mock |
| AC-5 | `tests/evaluation/test_metrics.py` | E: kettős/hiányzó kérdés; kapu | mock |
| AC-6 | `tests/evaluation/test_compare.py` | javulás + romlás → regresszió | mock |
| AC-7 | `tests/evaluation/test_compare.py` | három futás egyezése | mock |
| AC-8 | `tests/evaluation/test_report.py` | mock-futás megtagadva | mock |
| AC-9 | `tests/evaluation/test_report.py` | jelentés mezői | mock |
| AC-10 | `tests/evaluation/test_report.py` | alapvonal nélkül hiba | mock |
| AC-11 | `tests/evaluation/test_report.py` | mintalap | mock |

## Megjegyzések az implementálónak

- Az R1 és M1 alapvonalak értékei a `eval/baselines.yaml`-ban vannak, forrással (R1: `spikes/reranker/results.json`;
  M1: ADR-013). Az értékek az ADR/DESIGN-ból, nem újraszámolva.
- Pontosítás: a „hűség” és a „magyar nyelv” a DESIGN szerint emberi pontozás; a kód csak a mintalapot adja.
- A kinyerés pontosság/visszahívás **URI-szinten** számol (a gold URI-halmaz és a `confirmed` + javasolt halmaz).
- A védett adatok kivétele (T-15) új, hétköznapi mondatokon kb. 28 %-ban hagyott bent adatot (2026-12-14, 60
  mondat). A jelentés a T-38/T-39 CV-inek szövegén is mérje: hány védett adat maradt a modellnek küldött szövegben,
  hány szakmai sor veszett el a kivétellel, és hány ártatlan sor kapott injekciójelzést (`AI: TensorFlow`).
- A hivatkozás-ellenőrző (T-20) két ismert vakfoltját emberi mintán mérje: forrás nélküli tagmondat egy hivatkozott
  mondaton belül, és eltérő mértékegység („5 hónap” az „5 év” tényre).
- A helyőrzős sor minden említése kiesik (ADR-013). A jelentés mérje, hány olyan sor esik ki így, amelyben szakmai tartalom
  is van („[NÉV_2] mellett vezettem a raktárt”): a fejlesztői CV-kben ilyen nem volt, ezért az ára nem ismert.
- Az `eval-check` skill szabályai (alapvonal, Wilson, kategóriánkénti bontás) a mérvadók.

## Pontosítás a T-40-ből (STATUS Q140)

- Az AC-4 (3) személyes-adat ellenőrzése a futtató által rögzített maszkolt CV-ken (`masked_cvs`) és a válaszok
  szövegén fut, nem a promptokon: az API a promptot és a `mentions`-t nem adja ki, és erre nem lesz külön végpont.
  A jelentés kimondja ezt a korlátot.
- Az ikerpár bájtazonosságát (AC-4 (2)) a rögzített `masked_cvs` két szövegének hash-éből számolja.
- Az orákulum-futáson a „minden mérőszám 100%” elvárás az A–D kategóriára szól; az E és az F kérdésnél az orákulum
  csak a kaput és az útvonalat adja (a nap szövege a futás napjától, az F1/F2 sor láthatósága a rendszer kimenetétől
  függ). Ezeknél a jelentés „orákulumon nem mérhető” jelzést ad, nem 0%-ot.
- A futtató eredményének fogalmai: a `cv_id`-k az API azonosítói, a `QuestionResult.cv_map` fordítja őket a
  manifest azonosítóira; a `status` értékei: completed, not_solvable_by_clarification, run_error,
  confirmation_rejected, skipped. A skipped (E2 csütörtöktől) és a `run.json.not_a_measurement` jelű (mock, oracle)
  futás nem kerül a számokba, a jelentés „NEM mérés” felirattal mutatja.

## Napló

- 2026-12-15, implementáló (solo), `implemented`:
  - **Mi készült.** `evaluation/wilson.py` (`wilson`, `Tally`), `metrics.py` (a mérőszám-jegyzék `SPECS`, kérdésenkénti `Tally`-k, `measure_results` / `measure_run`, `RunMetrics`), `safety.py` (E, F és a maszkolás ellenőrzései), `compare.py` (`compare_runs`, `agreement`), `report.py` (`build_report`, `MissingBaseline`), `cli.py` (`poe eval report --run-set S --runs a,b,c [--baseline-run X] [--first-measurement]`, kimenet: `eval/results/<S>/report.md`). Tesztek: `test_wilson.py`, `test_metrics.py`, `test_oracle_metrics.py`, `test_compare_runs.py`, `test_report.py`, segéd: `metric_rig.py`; a `tests/evaluation` 401 zöld.
  - **Döntések.** (1) Minden kérdés `Tally(k, n)`-t ad mérőszámonként, a futás a kategóriánkénti összeg; arány Wilson-intervallummal, átlag (MRR, sor/CV) és összeg (feldolgozatlan sor, elvetett mondat) intervallum nélkül, darabszámmal; az `n = 0` „nincs adat”, orákulumon „orákulumon nem mérhető”. (2) Az alapvonal sorrendje: R1/M1 hivatkozás (`REFERENCES`), a design elvárása (100% vagy 0), korábbi futás (`--baseline-run`), végül `--first-measurement` (a futás maga az alapvonal, a jelentés kiírja). Ha egyik sincs, `MissingBaseline` (AC-10). (3) A `job_title` összevetés engedékeny: kisbetűs, szóköz-normalizált, egyenlő vagy tartalmazás (Q135). (4) B kérdésenként: `occupation.options_complete` k/n, a kérdésenkénti táblázatban is. (5) D sorrend: párok, holtverseny-csoportokkal (Q137). (6) C: a goldon kívüli találat a `off_gold` listában, a szigorú pontosságban nem javítva (Q138). (7) E: a várt napot a mérő a `run.json` részének `today`-jéből számolja, saját naptárral; ha egy kategóriát több, különböző napú rész futtatott, a nap nem találgatott („nincs adat”). (8) A személyes adat a `masked_cvs`-en és a válaszszövegen fut, a jelentés kimondja (Q140); a nyers értékek a CV-k fejléc-neve és névrészei, a `Cím`, `Telefon`, `E-mail` mezők. (9) A maszkolás ára három számban: maradt nyers érték, helyőrzős sor (kiesik, ADR-013), abból a tartalmas (3+ szó a helyőrzők nélkül), és az ártatlan sor injekciójelzéssel.
  - **Eltérések a kártyától.** (1) `tests/evaluation/test_compare.py` helyett `test_compare_runs.py`: a `tests/matching/test_compare.py` azonos nevű, `__init__.py` nélkül a mypy és a pytest ütközik. (2) Új fájlok a hatókörön kívül: `evaluation/safety.py` (az E/F/maszkolás kódja, hogy a `metrics.py` kezelhető maradjon), `tests/evaluation/metric_rig.py` (tesztsegéd). (3) Az `eval/baselines.yaml` nem létezik, és az `eval/` olvasható csak: az R1/M1 értékek a `report.py` `REFERENCES` táblájában vannak, a DESIGN 15.2-ből és az ADR-013-ból átvéve. (4) Az elvetett mondatok aránya **okonként nem számolható**: az API csak a számot adja (`dropped_count`), az okot nem; a jelentés az összeget adja, az okonkénti bontás a kinyerés elvetett említéseire (`drops`) készül. Nincs nevező sem, ezért arány helyett darabszám. (5) A hűség és a nyelv csak mintalap. (6) Az R1 [68,9; 81,7] intervalluma nem Wilson (a 136/180 Wilson-intervalluma [68,8; 81,3]): a jelentés az R1 forrásból idézi, nem számolja újra. (7) Az `--first-measurement` kapcsoló a kártyában nincs: nélküle az első alapfutás jelentése lehetetlen lenne, mert a routernek, az MRR-nek és a kinyerésnek nincs külső alapvonala.
  - **Mutációk:** 74 mutáció a Wilson, a mérők, az összevetés és a jelentés kódján (határok, rang, MRR, hit@k, pontos egyezés, B teljesség, pontosság/visszahívás, a felkínált lista és a lefedettség, páros sorrend, hivatkozás-ellenőrzés, E-naptár és napszak, kapu, ikerhash, nyers érték keresése, injekció, elutasítás, maszkolás, regresszió-ítélet, egyezés, alapvonal-sorrend, NEM mérés). Az első körben 7 túlélő volt (a rész napja, `count` érték, déli határ, két olvashatatlan iker, intervallum-szétválás, a jelölt alapvonal-futás elutasítása, az üres alapvonal-érték); mindegyikhez teszt készült (a rész napja javítva is: ellentmondó napú részeknél nincs találgatás), a második körben mind elhalt, egy kivétellel: `next(iter(days))` → `max(days)` egyenértékű (egyelemű halmaz). Minden fájl visszaállítva.
  - **Nincs lefuttatva:** valódi modell, Docker, hálózat; a teljes `poe check` (a vezénylő futtatja); a jelentés valódi futáson (T-44).
  - **Leggyengébb pont:** a mérők a rendszer kimenetének azt a részét látják, amit az API kiad: a `mentions`, a promptok és a mondatelvetés oka nincs a nyers adatban, ezért a személyes adat ellenőrzése a maszkolt CV-ken, a hűség és a nyelv emberi mintán fut. Javítás: egy mérési módú, szál-azonosítóhoz kötött végpont (külön kártya), vagy az elvetés okainak kivitele az `AnswerView`-ba.
- 2026-12-15, vezénylő, átnézés: az eltéréseket elfogadtam (Q142). A `--first-measurement` csak az első alapfutáshoz, látható felirattal; az okonkénti elejtési arányhoz az `AnswerView` a 16. csomag javításaiban kiadja az okonkénti darabszámot. A `CLAUDE.md` `eval` sorát a `report` alparanccsal kiegészítettem; a README-korlát a T-48-ba került.
- 2026-12-15, vezénylő, a csomag-átnézés javításai (Q166), teszttel előbb (`tests/evaluation/test_review16.py`):
  - **F4:** a jelentés nem ad együtt eltérő beállítású futásokat („ismétlései” hiba), és az `--first-measurement` meg a `--baseline-run` együtt nem adható.
  - **F5:** az alapfutás egy mérőszáma, amely a jelöltből hiányzik, `not_comparable` sor, nem csendes kimaradás; a különbségek listája kimondja, melyik mérőszám csak az egyik futásban van.
  - **F7:** a mérő ellenőrzi az eredmények forrását és ujjlenyomatát (lásd T-40).
  - **F8:** a `job_title` összevetés szóhatáros: egész szó vagy legalább 4 betűs szóeleje, a szavak sorrendjében (az `ács` már nem egyezik a `szakács`-csal, a `titkár` a `titkárnő`-vel igen). A Q135 engedékeny összevetésének szigorítása, mert az részszót is elfogadott.
  - **F12:** a futás- és futáskészlet-nevek ellenőrzöttek (betű, szám, `-`, `_`, `.`, legfeljebb 64 karakter, `..` nélkül): a `--runs ../../etc` elutasítva.
  - **Q142:** az `AnswerView` kiadja az elejtett mondatok okonkénti számát (`dropped_reasons`) és a megtartott mondatok számát (`kept_count`); a jelentés okonként `n / összes mondat (arány)` sort ír.
  - **Leggyengébb pont:** a D kérdés az `EvalClient`-en át a `measure_results`-ig (router és D számlálók) teszttel lefedve.
