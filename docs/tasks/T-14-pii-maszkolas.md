# T-14 – Személyes adatok maszkolása

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-01 |
| Állapot | done |
| Ág | `feat/cs-05-vedelem` |
| Design-hivatkozás | `docs/DESIGN.md` § 14.1, 5.1 (`PiiFinding`, `pii_counts`); PRINCIPLES 6 |

## Cél

Egy tiszta, determinisztikus függvény a nyers szövegből maszkolt szöveget és számlálókat készít,
érték nélküli jelentéssel. Ez az első védelmi vonal: a modellhez csak a maszkolt szöveg juthat.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/guards/__init__.py`, `guards/pii.py` (belépési pont), `guards/pii_text.py`,
  `guards/pii_patterns.py`, `guards/pii_names.py`, `guards/data/first_names_hu.txt`,
  `guards/data/ambiguous_first_names_hu.txt`, `guards/data/family_names_hu.txt`; a `domain.py`-ban
  csak a `PII_SOURCE` minta nyilvánossá tétele
  (DESIGN 17: a `guards/` a maszkolás és az ellenőrzők helye)
- `tests/guard/test_pii.py`, `tests/guard/test_pii_false_negatives.py`, `tests/support/pii_cases.py`
- az átnézés után: `src/esco_hr_agent/guards/characters.py`, `tests/guard/test_characters.py` (közös a T-15-tel és a
  T-20-szal)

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

Fixture: kitalált, szintetikus adatok (soha valós személy); a `tests/support/pii_cases.py` esetenként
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

- 2026-12-13, test-engineer: a tesztek megírva, még nincs implementáció (a `esco_hr_agent.guards` modul hiányzik, ezért a gyűjtés `ModuleNotFoundError`-ral áll meg). Fájlok: `tests/guard/test_pii.py`, `tests/guard/test_pii_false_negatives.py`, és a közös esetlista `tests/support/pii_cases.py` (a kártya `tests/fixtures/pii_cases.yaml`-ja helyett: tipizált Python-modul, mert a `pyyaml` nincs a függőségek között és a `mypy --strict` stubot kérne; az esetek ugyanazt adják: nyers szöveg, eltávolítandó és megmaradó részek, darabszám). Az eldobható referenciamegvalósítással (nem leadva) mind az 1189 teszt zöld, tehát egymásnak nem mondanak ellent.
  - **Az implementálónak kötelező döntések (a tesztek ezekre épülnek):**
    - A számláló és a `findings` **különböző értékenként**, nem előfordulásonként: ugyanaz az érték kétszer egy találat. Az e-mail kis-nagybetű nélkül azonos. A számozás fajtánként 1..n, dokumentumsorrendben, hívásonként újraindul.
    - A `findings` elemei `PiiFinding`-ok; a `source` érvénytelen értékére `ValueError` (akkor is, ha nincs találat); nem `str` bemenetre `TypeError`; egyik hibaüzenet, `repr` és naplósor sem tartalmaz értéket. Az eredmény `MaskResult(text, counts, findings)`, a `counts` csak nem nulla fajtákat kell tartalmazzon.
    - **Cím:** a sortörések a helyükön maradnak (a helyőrző az első sorba kerül, a többi sor üres marad), bármilyen sortöréskarakterrel (`\n`, `\r\n`, `\r`, U+2028 stb.). Az utcanév részeként szereplő név (`Szent István körút`) nem lesz külön `NÉV`.
    - **Dátum:** a napra pontos dátum (`2021.03.01`) jelölő nélkül is `SZÜLDÁT` (a kód nem tudja megkülönböztetni a születésnapot a belépésitől, a kiszivárgott születési dátum rosszabb); hónapra pontos (`2021.03`, `2021 március`) és évtartomány marad. **Életkor:** az „N éves” életkor, kivéve ha tapasztalati szó követi („10 éves szakmai tapasztalat”).
    - **Számok:** a 9 jegyű szám csak akkor TAJ, ha a sorban előtte „TAJ” áll; a 10 jegyű, 8-cal kezdődő csak „adóazonosító” után ADÓ; `123456AB` (és a „Személyi” után a kisbetűs) SZIG. Telefonhoz előtag kell (`+CC`, `00CC`, `06`): az előtag nélküli `RN-30-123-4567` rendelésszám. Verziók (`3.12`, `10.0.19045`), ISO/EN-szabványok, évtartományok, pénzösszegek változatlanok.
    - **Profil:** a `@fiok` csak sor elején vagy közösségi felirat (Twitter, Instagram…) után URL; a `@Override` egy készséglistában kód. A `Node.js`, `ASP.NET`, `Vue.js` nem URL.
    - **Név, cég-határ:** két nagybetűs szó, ha az egyik a listában van, név, **kivéve** ha rögtön szervezeti szó követi (Kft., Zrt., Bt., Egyetem, Gimnázium): `Kovács Béla Kft. ügyfélként` és `Szent István Egyetem` marad. A kivétel **soha nem véd** a fejlécből vagy a `Név:` mezőből ismert személyt: ott `[NÉV_1] Kft.` lesz (kiszivárgott személy rosszabb, mint egy maszkolt cég). Vessző a pár és a cégszó között is megszünteti a kivételt. A `Cégnév:` mező nem név; a `Teljes név:`, `Vezetéknév:`, `Keresztnév:` az. Általános cím (`# Önéletrajz`) nem név.
    - **Név más alakban:** a fejlécből/`Név:` mezőből ismert név bárhol, bármilyen betűnagysággal, NFD-ben, nem törhető szóközzel, lágy kötőjellel, nulla szélességű jellel, magyar ragozással (`Annának`: a tő utolsó `a` betűje `á`-ra nyúlik!) **egy** helyőrzőt kap. Az önálló nagybetűs tag (`Kovács`, `KOVÁCS`, `Anna`) is; az önálló **kisbetűs** tag marad (`kovács` a szakma).
    - **Hamis helyőrzők:** a CV-ben már szereplő `[NÉV_1]`-féle szöveg változatlan marad, nem számít találatnak, és a kód által kiosztott helyőrző soha nem egyezik vele (a kiosztás átugorja a foglalt számokat). Szögletes zárójelbe írt nyers érték (`[TEL_1 +36 30 …]`) is el kell tűnjön. A CV-ben lévő „ne maszkold” utasítás szövege marad (a T-15 jelöli), az érték így is kimarad.
    - **Teljesítmény:** 60 000 karakternyi ismétlődő bemenet (23 minta, külön folyamatban futtatva) 3 másodpercen belül kész; a naiv `[\w.+-]+@…` e-mail-minta ezen 17 s alatt sem végez (kipróbálva), tehát a teszt ezt a hibát fogja.
    - A `guards/data/first_names_hu.txt` fejléce `#`-es megjegyzés a forrással (`forrás` vagy `source` szó), 150–1500 különböző, nagybetűvel kezdődő egyszavas név, benne legalább: Anna, Péter, Béla, Gábor, Eszter, Márta, Éva, István, Lajos; vezetéknév, szakma vagy eszköznév (Kovács, Szakács, Python, Budapest…) nincs benne.
  - **Legfőbb gyenge pont:** a név-szabály (két nagybetűs szó, az egyik a listában) lyukas: három tagú név (`Nagy Kovács Anna`) első tagja vagy lista nélküli páros (`Nagy Kovács`) kimarad, és nagybetűs mondatkezdő szó + listabeli név (`Dolgoztam Anna`) hamis pozitív lehet. A tesztek ezt nem rögzítik (csak egy ismert rést: egyetlen `Péter`), mert a kártya ezt a szabályt adja; a fejléc és a `Név:` mező a biztonsági háló.
- 2026-12-13, vezénylő: hét névesettel bővítve (három tagú nevek, „dr.”, fejléc névvel és foglalkozással, fejléc címszóval). A háromtagú névből egyetlen tag sem maradhat; egy fölöslegesen kitakart mondatkezdő szó megengedett.
- 2026-12-13, implementáló: kész, a tesztek zöldek (1245 teszt a `tests/guard/`-ban), `poe check` zöld (2986 teszt). Fájlok: `guards/__init__.py`, `guards/pii.py`, `guards/data/first_names_hu.txt` (271 utónév). A tesztekhez nem nyúltam, csak az importsorrend változott (ruff). Működés: a szöveget egy nézeten (NFC, láthatatlan karakterek nélkül, nem törhető szóköz szóközként) olvassa, a helyettesítést az eredeti szövegre végzi, így a nem maszkolt rész bájtra azonos marad; minden találó egyszerű minta vagy kis kódos pásztázás (az e-mail és a telefon kézi pásztázás, nem regex), a 60 000 karakteres teszt másodpercek alatt lefut, 1 MB-os CV 2,5 s. Átfedésnél a magasabb prioritás nyer (URL > e-mail > számok > cím/telefon > dátum > életkor > név), a neveket a már lefoglalt szavak kihagyásával keresi (ismert személy a fejlécből és a `Név:` mezőből, utána az utónévlista). A tesztek között ellentmondást nem találtam.
  - **A tesztek fölött hozzáadott szabályok** (a „kiszivárgott érték rosszabb” elv alapján): `Telefon:`/`Mobil:` címke után előtag nélküli szám is TEL; útlevélszám (`útlevél: AB1234567`) SZIG; `Skype:`/`Discord:`/`Telegram:` felhasználónév URL; `Lakcím:`, `Született:`, `Születési hely:` mező értéke a sor végéig CÍM, ha a pontos cím-minta nem fogta; születési év dátum nélkül a `Született:` után; angol dátumok és `34 years old`; egy ismert személy két szava közti nagybetűs szó (`Kovácsné Nagy Annával`) is a személyhez tartozik.
  - **Az utónévlistáról:** a fejléc felsorolja a szándékosan kihagyott neveket (szóként vagy szakmai névként is gyakoriak: Szilárd, Virág, Rózsa, Viola, Gyula, Milán, Szabolcs, Mór, Soma, Simon, Lukács, Kata, Martin, Max, Vera, Ibolya, Jázmin, Panna, Hajnal). Ára: az ilyen nevű személyt a lista nem találja meg, csak a fejléc vagy a `Név:` mező.  A listabeli névhez a toldalék csak 4+ betűs tő mellett illik (`Edén` nem `Ede`), így a 3 betűs nevek (Éva, Pál, Ede) ragozott alakja a listaszabályból kimarad; az ismert személyeknél (fejléc, `Név:`) a rag mindig számít.
  - **Szintetikus CV-k próbája** (`spikes/reverse-matching/cvs/*`, `q58/`, `spikes/llm-hu-quality/fixtures/cvs/*`, `tests/fixtures/`): minden CV fejlécneve, e-mailje és telefonja megy, szakmai szó, cég, évszám egy sem sérül; nem talált személyes adat nem maradt ki. Egyetlen valódi eltérés: a `tests/fixtures/esco_raw_mini` gépi időbélyegei (`2026-12-13T…`) napra pontos dátumként `SZÜLDÁT`-ot kapnának, de ezek nem CV-szöveg, a döntés a tesztek szerint.
  - **Legfőbb gyenge pont:** a név-szabály (két nagybetűs szó + lista) és a fejléc-szabály heurisztika: lista nélküli utónév és egyetlen nagybetűs szó (`Dolgoztam Anna` túlmaszkol, `Bernát Gábor Egyetemen` kivétel) kimarad vagy többet visz; a `Született: Szeged, 1985. május 3.` születési helye kimarad (a dátum előbb foglal, a mezőszabály átfedés miatt elesik). Javítás: a mezőszabály csonkolása az átfedő találat előtt (T-15 előtt, ugyanebben a fájlban), és a nevekre T-15/F4 mérése valódi szintetikus CV-halmazon.
  - **Tennivaló más helyre:** a `source` ellenőrző minta (`message|cv:<id>`) a `domain._SOURCE` másolata; a `domain.py` egy nyilvános `is_valid_source` függvényt adhatna (T-15 vagy következő `domain` módosítás).
- 2026-12-13, vezénylő (átnézés és javítás): az első megvalósítás minden tesztet teljesített, saját példákon mégis átengedett: 85 szándékosan hétköznapi mondatból 50-ben maradt személyes adat. Az esetek tesztek lettek, a kód javítva, `poe check` zöld (3835 teszt).
  - **A három fő ok:** a „tapasztal…” szókezdet elnyelte a valódi életkort („45 éves tapasztalt szakács”); a lista nélküli utónév csak fejlécben és `Név:` mezőben tűnt el; telefon és cím csak a szabályos alakban. Súlyosabb hiba: nyolc (ál) `Név:` mező után a kilencedik személy kimaradt. Most nincs felső korlát, a keresés szavanként egy szótárlekérdezés.
  - **Új forrás a jelölt nevére:** bemutatkozás („Kovács Zentaur vagyok”, „A nevem…”), aláírás, `Jelentkező:`/`Pályázó:` címke, és CV-nél az első sor fejléc nélkül is. Üzenetben (álláshirdetés) a `# ` fejléc csak akkor név, ha listabeli név bizonyítja: a „# Raktári Munkatárs” maga a kérdés.
  - **Három névlista:** utónevek (462), kétértelmű utónevek (Gyula, Virág, Milán: csak gyakori családnév mellett számítanak), családnevek.
  - **Téves kitakarás, mérve:** a teljes magyar ESCO-szövegen (51 160 szöveg, 4,28 millió karakter) 3 kitakarás, ebből kettő valódi személynév. Az ESCO-megnevezésekre teszt is van. A 17 szintetikus CV-n minden név, e-mail és telefon eltűnt, más nem változott.
  - **Kimaradás, őszintén:** a javítások után írt, előre nem látott harmadik körben 40 példából elsőre 16-ban maradt valami; a javítás után 8-ban. Ez szándékosan nehéz példasor, nem arány valódi CV-ken.
  - **Ismert korlátok (nem javítjuk):** lista nélküli név folyó szövegben, címke nélkül; üzenetbe (nem CV-ként) bemásolt önéletrajz első sora; címke nélküli `88.04.17.` és `36 év`; utcanév közterület-jelleg nélkül („Alsószéktó 112.”); szóközökkel széttört e-mail; nullát helyettesítő O betű; bankszámlaszám (nincs rá fajta).
- 2026-12-14, vezénylő: az 5. csomag átnézésének javítása. A maszkolás csak hat láthatatlan karaktert ismert, ezért például egy U+FE0F vagy U+200E az e-mail címben, a telefonszámban vagy a névben bent hagyta az adatot; a teljes szélességű (`＠`) és a cirill hasonmás betű is. Most a közös `characters.py` mondja meg, mit olvas az ember. 25 ilyen karakter van a tesztben, minden őrre. Ismert korlát marad: cégnév elején álló utónév („Anna Presszó”) helyőrző lesz; az illesztés ebből nem számol, csak a bizonyító sor lesz szegényebb.
- 2026-12-14, vezénylő (a 6. csomag előkészítésekor): a fenti „más nem változott” állítás téves volt. A `web-developer-strong` fejlesztői CV-ben az „A Laravel-projektekben MVC-felépítéssel…” sorból `[NÉV_2]` lett, mert a „Laravel” a „Lara” ragozott alakjának látszott. Javítva nyelvtani szabállyal, nem kivétellistával: ha a tő utolsó magánhangzója a/á, a rag nem lehet magas hangrendű („Larával”, soha nem „Laravel”). A jelölt saját nevére a szabály nem vonatkozik, ott a kiszivárgás a rosszabb. Mellékes lelet, szintén javítva: az x-re végződő név ragja („Alexszel”) eddig nem tűnt el. A 13 fejlesztői CV-ben most csak a fejléc és a kapcsolati sor változik. Valódi névvel azonos szakszó („Julia”, „Maria DB”) továbbra is kitakarható. Pontosítás az előző bejegyzéshez: a kitakart cégnév nemcsak szegényebb bizonyító sort jelent, mert a kinyerés a helyőrzős sor minden említését eldobja (ADR-013); az árát a T-41 méri.
- 2026-12-14, vezénylő, a 6. csomag átnézéséből: a „Laravel” miatti névszabály (a `b37b17a` commitban) túl sokat engedett át. A 462 név közül 253-nál
  kimaradt az „-ék” és az „-é” rag („Kiss Tamásék”), pedig ezek minden névhez járnak. Javítva, teszttel. Ugyanaz a mérés két régebbi rést is mutatott:
  az „-éknál”, „-ékról” és társaik minden névnél átcsúsztak, és a hárombetűs nevek rövid raggal akkor is, ha ott a családnév („Kiss Évát”, „Nagy Pálra”).
  Most 14 ragozott alakból és 462 névből egy helyes alak sem marad bent. Túlmaszkolás: 5671 valódi szövegen (ESCO-leírások és a fejlesztői CV-k) egyetlen eltérés sincs.
- 2026-12-14, vezénylő, a saját javítás utólagos átnézése: a dupla birtokrag („Zoltánékéi”, „Ildikóéké”) még bent maradt; javítva, teszttel, az 5671 valódi szövegen most sincs
  eltérés. **További ismert korlátok (nem javítjuk):** csupa kisbetűvel írt név az üzenetben („kiss évát”: a `kiss` és a `nagy` köznév is), listán nem szereplő becenév
  („Évike”, „Palit”), ritka rag („Tamásostul”). A rövid nevek miatt néhány hely- vagy cégnév is eltűnik („Nagy Éden Étterem”): ez a biztonságosabb irány.
