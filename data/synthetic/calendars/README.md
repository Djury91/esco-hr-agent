# Szintetikus interjúztatói naptárak

Három kitalált naptár (`calendar-a.yaml`, `calendar-b.yaml`, `calendar-c.yaml`), mindegyik egy
interjúztatóé. A tulajdonos neve helyőrző („Interjúztató A/B/C”); valós név nincs rajtuk.

## Formátum

```yaml
owner: Interjúztató A
weekly:                      # heti ismétlődő foglalt sávok
  - hétfő 09:00–10:30
dates:                       # egyedi dátumú foglalt sávok
  - 2026-12-15 08:00–12:00
```

- Kulcsok: `owner` (kötelező), `weekly`, `dates`. Más kulcs, vagy ugyanaz kétszer: hiba.
- Napnevek: hétfő, kedd, szerda, csütörtök, péntek, szombat, vasárnap.
- Idő: `ÓÓ:PP–ÓÓ:PP` (kötőjel is jó), `Europe/Budapest` helyi idő; a záró idő a kezdő után van.
- Hiba esetén a betöltő `CalendarError`-t dob a fájl nevével és a sor számával; nem találgat.

## Miért heti ismétlődés

Rögzített dátumokkal a naptár néhány hét múlva üres volna. A heti minta miatt a bemutató és az
értékelés bármelyik napon ugyanúgy működik. A tesztek „ma” napja 2026-12-14 (hétfő).

## Ismert tulajdonságok

- Mind a három naptárnak minden munkanapon marad közös szabad ideje (a tesztek ellenőrzik 2027
  minden hetére). 2027-ben egy hétre legfeljebb egy hétköznapi ünnep esik, így hetente legalább
  négy munkanapból legalább kettő közös időt ad.
- Szerdán és csütörtökön délelőtt is van közös szabad idő, a többi napon csak délután vagy délben. A „hétfő délelőtt” kérésre ezért
  „nincs közös idő” a helyes válasz.
- 2026-12-15 az A és a B egyedi sávjai miatt teljesen foglalt: a keresés erről a napról nem
  javasol időpontot.
- A magyar munkaszüneti napokat nem a naptár, hanem a `holidays_hu` adja.
