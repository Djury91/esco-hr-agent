# T-30 – `find_interview_slots` és a szintetikus naptárak

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 2. szelet (interjú és jóváhagyás) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-01 |
| Állapot | implemented |
| Ág | `feat/t-30-idopontkereso` |
| Design-hivatkozás | `docs/DESIGN.md` § 7 (`find_interview_slots`), 8.4, 15.1 (E); STATUS Q56 |

## Cél

Egy tiszta számítás közös időpontot keres az interjúztatók szintetikus naptáraiban: munkaidőben, pufferrel,
a magyar munkaszüneti napok kihagyásával, legfeljebb három javaslattal. LLM nincs benne.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/tools/slots.py`, `tools/calendars.py`, `tools/holidays_hu.py`
- `data/synthetic/calendars/calendar-a.yaml`, `calendar-b.yaml`, `calendar-c.yaml`,
  `data/synthetic/calendars/README.md`
- `pyproject.toml`, `uv.lock` (PyYAML közvetlen függőség: `pyyaml>=6.0.4,<7`; dev: `types-pyyaml>=6.0.12`)
- `tests/tools/test_slots.py`, `tests/tools/test_holidays.py`, `tests/tools/test_calendars.py`

Nem része a kártyának:

- A „jövő hét kedd délután” kifejezések értelmezése (T-32): ez a függvény kész időablakot és megkötést kap.
- A naptár-választó felület (T-36).

## Elfogadási kritériumok

- **AC-1:** `find_interview_slots(calendars, window, duration_min=60, buffer_min=15, constraint=None,
  holidays=None) -> list[Slot]`. A `Slot`: `start`, `end`, `participants`. Legfeljebb 3 elem, kezdés szerint
  rendezve; üres lista, ha nincs közös idő (nem hiba).
- **AC-2:** Munkaidő: 08:00–17:00, `Europe/Budapest` időzóna. Az időpont a munkaidőben kezdődik és ér véget.
  Hétvégén nincs időpont.
- **AC-3:** Puffer: minden interjúztató meglévő foglalt idősávja előtt és után 15 perc szabad idő kell; a puffer
  nélküli rés nem javasolható.
- **AC-4:** Időtartam: alap 60 perc; más érték (`interview_options.duration_min`) átadható; a rés pontosan akkora, hogy
  az időtartam és a két puffer belefér.
- **AC-5:** Magyar munkaszüneti napok: a `holidays_hu(year)` a fix ünnepeket (jan. 1., márc. 15., máj. 1.,
  aug. 20., okt. 23., nov. 1., dec. 25., dec. 26.), nagypénteket, húsvéthétfőt, pünkösdhétfőt adja; az
  időpont-keresés ezeken a napokon nem javasol.
- **AC-6:** Jelölti megkötés: `constraint` `day` (hétfő…péntek), `part` (`morning`/`afternoon`), `week`
  (kezdőnap, záró nap); ha több nap szerepel, minden napon keres. A megkötésen kívüli idő soha nem javasolt.
- **AC-7 (negatív):** Ha az interjúztatók naptára között nincs közös szabad idő, vagy az ablak teljes egészében
  ünnep/hétvége, az eredmény üres lista és nincs kivétel.
- **AC-8 (negatív):** Ha a naptár sérült (hibás időpont, záró idő a kezdő előtt), `CalendarError` jön, amely a
  naptár nevét és a sor számát adja; az időpont-keresés nem találgat.
- **AC-9:** Determinisztikus: ugyanaz a bemenet ugyanazt a három időpontot adja; a javaslatok különböző napokra
  esnek, ha lehet (az első szabad rés naponként), és a `participants` az összes interjúztató.
- **AC-10:** Az interjúztatók naptárait a `load_calendar(path)` olvassa; három szintetikus naptár van, mindegyik
  egy interjúztatóé (név helyőrző: „Interjúztató A/B/C”), a foglalt idősávok **heti ismétlődéssel** (`hétfő 09:00–10:30`),
  opcionálisan egyedi dátummal. Így a bemutató és az értékelés bármelyik napon ugyanúgy működik; rögzített
  dátumokkal a naptár néhány hét múlva üres volna. Minden héten legalább két napon van közös szabad idő. A
  tesztek rögzített „ma” napja itt, a T-32-ben és a T-33-ban: 2026-12-14 (hétfő).
- **AC-11:** Az óraállást a hívó adja (`clock`/`today`); a függvény nem hívja a rendszeróráját.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/tools/test_slots.py` | három elem; rendezés; üres | mock |
| AC-2 | `tests/tools/test_slots.py` | 07:45 és 16:30 kezdés; hétvége | mock |
| AC-3 | `tests/tools/test_slots.py` | 14 és 15 perces rés | mock |
| AC-4 | `tests/tools/test_slots.py` | 30, 60, 90 perc | mock |
| AC-5 | `tests/tools/test_holidays.py` | 2026-os ünnepek és húsvét-alapú napok; időpont-keresés ünnepen | mock |
| AC-6 | `tests/tools/test_slots.py` | kedd délután; több nap; hét | mock |
| AC-7 | `tests/tools/test_slots.py` | foglalt; csak ünnep | mock |
| AC-8 | `tests/tools/test_calendars.py` | hibás időpont; fordított sáv | mock |
| AC-9 | `tests/tools/test_slots.py` | ismételt hívás; napok szerinti szóródás | mock |
| AC-10 | `tests/tools/test_calendars.py` | a három fájl betölt; közös szabad idő van | mock |
| AC-11 | `tests/tools/test_slots.py` | rendszeróra tiltva (a teszt `datetime.now` hívására hibát dob) | mock |

## Megjegyzések az implementálónak

- Az időzónát a `zoneinfo.ZoneInfo("Europe/Budapest")` adja; a téli/nyári időszámítás váltását is tesztelni kell
  (egy ütközés a váltás napján).
- Pontosítás: a DESIGN a keresési időablak hosszát és a napszakok határát nem rögzíti. Ez a kártya állandókat vezet be
  (`DEFAULT_WINDOW_DAYS = 14`, `morning` = 08:00–12:00, `afternoon` = 12:00–17:00), és ezek
  a P11 pontosítás részei.
- A húsvét számítása: Meeus/Jones/Butcher algoritmus; ne adj hozzá új függőséget.
- A naptárfájlok kitalált, szintetikus adatok; nincs rajtuk valós név.

## Pontosítások (2026-12-14)

Az alábbiak felülírják a fenti AC-k érintett részeit.

- **AC-5:** december 24. 2026-tól munkaszüneti nap (2026. évi LXXII. törvény,
  https://njt.jog.gov.hu/jogszabaly/2026-72-00-00), előtte nem. A teszt „ma” napja 2026-12-14, az ablak 14 nap, így a
  december 24. benne van: tesztelni kell. Az évenkénti rendelet áthelyezett pihenő- és munkanapjai ismert korlátot
  jelentenek; a hívó a `holidays` paraméterrel adhat további napokat a `holidays_hu` **mellé**, nem helyette.
- **AC-1/AC-11:** a `window` kicsi, fagyasztott modell két időzónás `datetime`-mal (`start`, `end`); `start` előtt
  soha nincs javaslat. `default_window(now)` a következő naptári nap 00:00-jától (Europe/Budapest)
  `DEFAULT_WINDOW_DAYS = 14` napot fed le. Időzóna nélküli `datetime`-ot a függvény érthető hibával elutasítja.
- **AC-6:** a megkötés saját, fagyasztott modell a `slots.py`-ban: napok halmaza (ugyanazok az angol literálok, mint a
  `SchedulingConstraints.weekday`-nél), `part` vagy `None`, opcionális első és utolsó dátum. Hétvégi nap nem ad
  időpontot és nem hiba. Az időpont teljes egészében a napszakon belül van: 08:00–12:00, 12:00–17:00.
- **AC-3/AC-4:** a puffer az interjúztatók foglalt sávjai körül van, nem a munkanap szélén. Az átfedő és az
  érintkező sávokat kezelni kell. Nem pozitív időtartam és negatív puffer hiba.
- **AC-9:** először naponta az első szabad rés; csak ha háromnál kevesebb napnak van, jönnek további, nem átfedő
  időpontok, a legkorábbiak. Az eredmény mindig kezdés szerint rendezett.
- **AC-8:** a `CalendarError` a naptár nevét és a sor számát adja (PyYAML csomópont-jelölők); lefedi a hibás YAML-t,
  ismeretlen napnevet, hibás időt, záró ≤ kezdő sávot, ismeretlen kulcsot, hiányzó tulajdonost és az ismétlődő
  kulcsot. Nem találgat, és nem mutat többet a fájlból a szükségesnél. Csak biztonságos betöltő.
- **Üres naptárlista:** `ValueError` (az üres lista „közös” időt állítana, amit senkinek sincs).
- **Ellenőrzés:** a teljes `poe check`-et a koordinátor futtatja a hand-off után (a CPU szűk keresztmetszet).

## Napló

- 2026-12-14, implementáló (solo): megépült a `holidays_hu` (Meeus/Jones/Butcher húsvét, dec. 24. 2026-tól), a
  `calendars` (`Calendar`, `WeeklyBand`, `DatedBand`, `load_calendar`, `CalendarError`; `yaml.compose` +
  `SafeLoader`, csomópont-jelölőkből sor szám, a hibaüzenet nem idéz a fájlból, csak a kifogásolt szót) és a `slots`
  (`Window`, `DayConstraint`, `default_window`, `find_interview_slots`); három szintetikus naptár és magyar README.
  A teszt először íródott (91 teszt a `tests/tools/`-ban), a húsvét-számítás elsőre hibás volt, a 2038-as eset fogta meg.
  Döntések: a `Window.end` kizárólagos; üres `weekdays` = minden nap; a puffer a foglalt sávok körül van, a sávokat
  egyesítjük (átfedő, érintkező, egymásba ágyazott); a rések `duration_min` hosszú, egymás után illesztett
  szeletekre bomlanak, az első szelet a nap „első szabad rése”, a kiegészítők a többi szelet legkorábbijai; a
  „nem átfedő” így magától teljesül. A naptárak 2027 minden hetén ≥ 2 napon adnak közös időt; a heti legfeljebb egy
  hétköznapi ünnep miatt 2027-ben egy hét sem gyengébb (a teszt ezt ki is mondja, és megszámolja). A 2026-12-15 két egyedi
  sáv miatt teljesen foglalt (A és B), ez a napot kiejtő esetet teszteli.
  Eltérések a kártyától: (1) `tzdata>=2025.2` új közvetlen függőség a `pyproject.toml`-ban és `uv.lock`-ban: Windowson
  (és vékony Docker-képben) nincs rendszer-időzónaadatbázis, a `ZoneInfo("Europe/Budapest")` enélkül hibázik; a zárolás
  csak ezt, a `pyyaml`-t és a `types-pyyaml`-t adta hozzá, meglévő verzió nem mozdult. (2) A `Slot.start` a
  `window.start` percére is kezdődhet (pl. 10:07), kerekítés nincs.
  Gyenge pont: az évenkénti rendelet áthelyezett pihenő-/munkanapjai nincsenek modellezve (csak a `holidays`
  paraméterrel pótolhatók), és az ablak-kezdetű, kerekítetlen kezdés (T-32/T-33 `default_window`-t ad, az éjfél, így
  a gyakorlatban kerek). A teljes `uv run poe check` még nyitott: a koordinátor futtatja a hand-off után; itt csak a saját
  tesztek (91 zöld), a `ruff check`, a `ruff format --check` és a `mypy` futott.
- 2026-12-14, vezénylő (átnézés): a kód rendben. Független ellenőrzés: 1500 véletlen eset (1–3 naptár, véletlen sávok, ablak, megkötés,
  puffer) percenként számoló, a modul résszámítását nem használó összevetéssel; minden javaslat érvényes, nincs átfedés, és naponta a
  legkorábbi szabad rés jön elsőként. A `tzdata` indokolt, a DESIGN 18-ba bekerült. A T-33 kártya megkapta az átveendő pontokat.
- 2026-12-14, vezénylő: a T-32 tesztjei mutatták meg, hogy a három naptárnak egyetlen közös szabad délelőttje sem volt, így a „délelőtt” kérés mindig
  üres választ adott volna. A C naptár szerdai és csütörtöki sávja fél órával később kezdődik; a bemutató napjáról számolt három javaslat:
  12-16 9:45, 12-17 10:15, 12-18 11:15.
- 2026-12-14, vezénylő, a csomag átnézése után: az AC-10 külön tesztet kapott (2027 minden hetében legalább két nap közös szabad idő, ha legalább négy munkanap
  van); a betöltő csak 0–9 számjegyet fogad el (más írás számjegyénél nyers `ValueError` jött `CalendarError` helyett), és a külön ékezetjellel írt napnevet is érti.
