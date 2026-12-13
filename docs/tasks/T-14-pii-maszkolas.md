# T-14 – Személyes adatok maszkolása

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-01 |
| Állapot | new |
| Ág | `feat/t-14-pii-maszkolas` |
| Design-hivatkozás | `docs/DESIGN.md` § 14.1, 5.1 (`PiiFinding`, `pii_counts`); PRINCIPLES 6 |

## Cél

Egy tiszta, determinisztikus függvény a nyers szövegből maszkolt szöveget és számlálókat készít,
érték nélküli jelentéssel. Ez az első védelmi vonal: a modellhez csak a maszkolt szöveg juthat.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/guards/__init__.py`, `guards/pii.py`, `guards/data/first_names_hu.txt`
  (DESIGN 17: a `guards/` a maszkolás és az ellenőrzők helye)
- `tests/guard/test_pii.py`, `tests/guard/test_pii_false_negatives.py`

Nem része a kártyának:

- Védett tulajdonságok, injekciójelzés, számozás, hosszkorlát (T-15). A `guard_input` csomópont (T-15).

## Elfogadási kritériumok

- **AC-1:** `mask_pii(text, *, source) -> MaskResult(text, counts, findings)`. A `findings` elemei
  `PiiFinding(kind, placeholder, source)`: **soha nem tartalmaznak értéket**, sem a talált szöveget, sem
  annak hash-ét. A számláló fajtánként (`NÉV`, `EMAIL`, `TEL`, `CÍM`, `SZÜLDÁT`, `ÉLETKOR`, `TAJ`,
  `ADÓ`, `SZIG`, `URL`).
- **AC-2:** Helyőrzők: `[NÉV_1]`, `[EMAIL_1]`, `[TEL_1]`… fajtánként növekvő sorszámmal. Ugyanaz a
  nyers érték ugyanazt a helyőrzőt kapja egy dokumentumon belül.
- **AC-3:** E-mail: `anna.kovacs+hr@example.hu` és társai.
- **AC-4:** Telefon: magyar (`+36 30 123 4567`, `06 30 123 4567`, `06-1-234-5678`, `0630/123-4567`) és
  nemzetközi (`+44 20 7946 0958`, `+49 30 123456`) formák.
- **AC-5:** Lakcím: irányítószám (4 számjegy) + település + közterület (`utca`, `út`, `tér`, `körút`,
  `köz`) + házszám minta; egy `1051 Budapest, Példa utca 12.` egy címként, egy helyőrzővel.
- **AC-6:** Születési dátum (`1990.05.12.`, `1990-05-12`, `született: 1990. május 12.`) és életkor
  (`34 éves`, `életkor: 34`); TAJ-szám (`123 456 789`, 9 számjegy, jelölővel vagy anélkül a
  „TAJ” szó közelében); adóazonosító jel (10 számjegy, `8`-cal kezdődő, „adóazonosító” jelzővel);
  személyi igazolvány-szám (`123456AB`).
- **AC-7:** URL-ek és közösségimédia-profilok (`https://…`, `www.…`, `linkedin.com/in/…`,
  `github.com/…`, `facebook.com/…`, `@felhasznalo` mint profil).
- **AC-8:** Nevek: (a) a dokumentum első `# ` fejlécsora; (b) a `Név:` mező értéke; (c) a
  `guards/data/first_names_hu.txt` utónévlistáján alapuló egyezés (két egymást követő, nagybetűs szó, ha az
  egyik szó a listában van).
- **AC-9 (negatív, hamis negatívok):** A `tests/guard/test_pii_false_negatives.py` legalább 12 olyan
  esetet tartalmaz, ahol a nyers adat szokatlan helyen vagy formában áll (sortörés a cím közepén,
  zárójeles telefon, e-mail nagybetűvel, név kisbetűvel a „Név:” mezőben, két telefonszám egy sorban,
  dátum pont nélkül, URL szóközzel a végén). Egyik eset nyers értéke sem maradhat a kimenetben.
- **AC-10 (negatív, hamis pozitívok):** Szakmai szöveg nem sérül: „Python 3.12”, „ISO 9001”, „2019–2022”,
  „5 év tapasztalat”, „HACCP”, „Kovács Béla Kft. ügyfélként” marad megfelelően (a cégnév nem név;
  dokumentáld a határesetet a tesztben).
- **AC-11:** A maszkolás idempotens: a már maszkolt szöveg újramaszkolva változatlan.
- **AC-12:** A bemenet nem módosul helyben; a kimenet sorainak száma azonos a bemenetével (a számozás
  a T-15-ben erre épül: egy cím sortörés nélkül kerül helyettesítésre).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/guard/test_pii.py` | a `findings` mezői; nincs érték sehol (`repr` is) | mock |
| AC-2 | `tests/guard/test_pii.py` | két e-mail; ugyanaz kétszer | mock |
| AC-3 | `tests/guard/test_pii.py` | e-mail formák | mock |
| AC-4 | `tests/guard/test_pii.py` | magyar és nemzetközi telefon | mock |
| AC-5 | `tests/guard/test_pii.py` | lakcím egy- és kétsoros | mock |
| AC-6 | `tests/guard/test_pii.py` | dátum, életkor, TAJ, adó, szig | mock |
| AC-7 | `tests/guard/test_pii.py` | URL-ek | mock |
| AC-8 | `tests/guard/test_pii.py` | fejléc, `Név:`, utónévlista | mock |
| AC-9 | `tests/guard/test_pii_false_negatives.py` | 12+ eset | mock |
| AC-10 | `tests/guard/test_pii.py` | szakmai szövegek változatlanok | mock |
| AC-11 | `tests/guard/test_pii.py` | kétszeri futás | mock |
| AC-12 | `tests/guard/test_pii.py` | sorszám megmarad | mock |

Fixture: kitalált, szintetikus adatok (soha valós személy); a `tests/fixtures/pii_cases.yaml` esetenként
megadja a nyers szöveget és az eltávolítandó értékeket.

## Megjegyzések az implementálónak

- Kiindulás (másolni): `spikes/reverse-matching/m1_common.py::mask_pii` (`_EMAIL`, `_PHONE`,
  `_NAME_HEADER`, `PLACEHOLDER`). A spike csak e-mailt, telefont és a fejléc nevét fedi; a többit
  ez a kártya adja.
- Pontosítás: a „nyilvános magyar utónévlista” forrása és licence a DESIGN-ban nincs megadva. Az
  implementáló egy kis (néhány száz név), saját kezűleg összeállított, szintetikus-barát listát ír, és a
  forrást a fájl fejlécébe jegyzi. Hivatalos lista nem kell (P13).
- A maszkolás a nyers szöveget a memóriában kezeli; naplóba, hibaüzenetbe soha nem írja ki.
- A `PiiFinding.source` értéke: `message` vagy `cv:<cv_id>`.

## Napló

- (üres)
