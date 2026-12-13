# T-30 – `find_interview_slots` és a szintetikus naptárak

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 2. szelet (interjú és jóváhagyás) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-01 |
| Állapot | new |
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

## Napló

- (üres)
