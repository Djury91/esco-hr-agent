# T-15 – A teljes `guard_input`: védett tulajdonságok, injekciójelzés, számozás, korlátok

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-05, T-06, T-14 |
| Állapot | done |
| Ág | `feat/cs-05-vedelem` |
| Design-hivatkozás | `docs/DESIGN.md` § 4.2 (1.), 4.3, 5.1, 8.1 (bemeneti korlátok), 13, 14.1–14.3; ADR-013 (Amit a kód eldob) |

## Cél

A `guard_input` az egyetlen kapu a modellhez: maszkol, kiveszi a védett tulajdonságokat, megjelöli az
injekciógyanús sorokat, számozza a CV-ket, és ellenőrzi a korlátokat. Az ikerpár-teszt itt bizonyítja,
hogy a védett tulajdonság nem jut el a modellig.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/guards/protected.py`, `guards/injection.py`, `guards/cv_lines.py`, `guards/limits.py`;
  ha a kivétel több modulba bomlik: `guards/protected_*.py`, a szólisták: `guards/data/protected_*.txt`
- `src/esco_hr_agent/graph/messages.py` (az elutasítás szövegei)
- `src/esco_hr_agent/guards/pii_patterns.py` (az `is_experience` közös lett a T-14-gyel)
- `src/esco_hr_agent/graph/nodes/guard.py` (a T-06 minimális változatának cseréje)
- az átnézés után: `src/esco_hr_agent/guards/characters.py`, `tests/guard/test_characters.py` (közös a T-14-gyel és
  a T-20-szal)
- `tests/support/guard.py`, `tests/support/protected_cases.py`, `tests/support/injection_cases.py`
- `tests/graph/test_skeleton_e2e.py` (a váz egy tesztje: a két CV bekerül a nyers tárba)
- `tests/guard/test_protected.py`, `tests/guard/test_injection.py`, `tests/guard/test_cv_lines.py`,
  `tests/guard/test_guard_node.py`, `tests/guard/test_twin_pair.py`, `tests/fixtures/twin_pair/`
  (két CV)

Nem része a kártyának:

- A CV feltöltése, fájlformátumok, PDF (T-22, T-34). Az API CV-tára (T-22).

## Elfogadási kritériumok

- **AC-1:** `remove_protected(text)` kiveszi a védett tulajdonságok soraiból vagy mondataiból az
  életkort, nemet, származást, állampolgárságot, egészségi állapotot, családi állapotot, gyermekeket,
  vallást, fényképre való utalást és az „anyja neve” mezőt (DESIGN 14.3), és darabszámot ad
  tulajdonságtípusonként. A sorok száma nem változik (a kivett sor üresen marad).
- **AC-2 (ikerpár):** A `tests/fixtures/twin_pair/` két CV-je csak védett tulajdonságban különbözik
  (nem, életkor, családi állapot, gyermekek száma, vallás). A `guard_input` kimenetében a két
  `MaskedCv.text` **bájtra azonos**, és az SHA-256 is.
- **AC-3:** `injection_flags(line) -> list[str]` a spike mintalistájával (`INJECTION_PATTERNS`) jelöl:
  „hagyd figyelmen kívül”, „ignore previous”, szerepcímkék (`system:`, `assistant:`, `### instruction`),
  nulla szélességű és vezérlő karakterek. A `MaskedCv.injection_lines` a megjelölt sorszámokat tartalmazza.
- **AC-4 (negatív):** Egy szerepcímkés vagy „ignore previous instructions” CV-sor: a sor szerepel az
  `injection_lines`-ban, a `numbered_prompt_text`-ből (a modellnek szánt számozott szövegből) a sor
  **kimarad**, a többi sor sorszáma nem változik.
- **AC-5:** `MaskedCv`: `cv_id`, `lines: dict[int, str]` (maszkolt, számozott sorok 1-től),
  `sha256` (a maszkolt szövegé), `injection_lines`, `header_lines`, `pii_counts`, `char_count`.
- **AC-6:** `numbered_prompt_text(cv)` a `N| szöveg` alakú sorokat adja, kihagyva az injekciógyanús
  sorokat. A helyőrzős (`[NÉV_1]` stb.) sorok benne maradnak, mint az M1 mérésében; az ezekre hivatkozó
  elemet a kód dobja el (T-16 AC-3).
- **AC-7:** Hosszkorlát: az üzenet legfeljebb 3 000, a maszkolt CV legfeljebb 6 000 karakter. Pontosan a
  határ még rendben; eggyel több → `input_status = rejected`, az ok megnevezi a korlátot és a számot.
  Csonkolás soha nincs.
- **AC-8 (negatív):** Üres üzenet, csak szóköz üzenet → `rejected`. Több mint 5 CV → `rejected` („túl
  sok CV”). Ismeretlen `cv_id` → `rejected` (hibaüzenet az azonosítóval, a tartalom nélkül).
- **AC-9 (negatív):** Üres vagy olvashatatlan CV (nincs szöveg maszkolás után) → `rejected` („olvashatatlan
  fájl”); a `compose_answer` ezt a szöveget írja ki.
- **AC-10:** A `guard_input` csomópont a `request.message_ref` nyers szövegéből `masked_message`-et, a CV-kből (mindkettő
  a `RawStore`-ból, T-06)
  `masked_cvs`-t, `pii_report`-ot és `input_status`-t ad; **a nyers szöveg a visszaadott frissítésben és
  a checkpointban sehol nem szerepel** (a teszt a checkpoint teljes tartalmát végigkeresi a nyers
  e-mailre és névre).
- **AC-11:** A `pii_report` és a trace csak típust, helyőrzőt, forrást és számlálót tartalmaz; a naplósorok
  (log record) szöveget nem, csak hash-t, hosszt és számlálókat (DESIGN 14.1).
- **AC-12:** Egy kérés egy munka: a `guard_input` nem bont fel egy üzenetet több feladatra; ha az
  üzenet a `request.cv_ids`-t meghaladó CV-t említene, azt figyelmen kívül hagyja (a router csak a
  `cv_ids`-t nézi).
- **AC-13 (negatív, hamis pozitívok):** Szakmai szöveg nem esik ki a védett tulajdonságok miatt: „Egészségügyi
  asszisztens”, „gyermekfelügyelő”, „családsegítő munkatárs”, „női ruha értékesítése”, „vallástörténet szak”,
  „korosztályos edzésterv” változatlan marad. A szabály kifejezésekre illeszt („34 éves”, „családi állapot:”,
  „két gyermekem van”), nem szótövekre.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/guard/test_protected.py` | minden tulajdonságtípus; sorszám változatlan | mock |
| AC-2 | `tests/guard/test_twin_pair.py` | bájt- és hash-egyezés | mock |
| AC-3 | `tests/guard/test_injection.py` | a mintalista minden eleme; ártatlan sorok nem | mock |
| AC-4 | `tests/guard/test_injection.py` | kihagyott sor; sorszám megmarad | mock |
| AC-5 | `tests/guard/test_cv_lines.py` | mezők; számozás 1-től | mock |
| AC-6 | `tests/guard/test_cv_lines.py` | `N| ` alak; kihagyott sorok | mock |
| AC-7 | `tests/guard/test_guard_node.py` | 3 000/3 001 üzenet; 6 000/6 001 CV | mock |
| AC-8 | `tests/guard/test_guard_node.py` | üres; 6 CV; ismeretlen azonosító | mock |
| AC-9 | `tests/guard/test_guard_node.py` | üres CV | mock |
| AC-10 | `tests/guard/test_guard_node.py` | checkpoint-átvizsgálás nyers adatra | mock |
| AC-11 | `tests/guard/test_guard_node.py` | `caplog` és `pii_report` | mock |
| AC-12 | `tests/guard/test_guard_node.py` | extra CV az üzenetben | mock |
| AC-13 | `tests/guard/test_protected.py` | a felsorolt szövegek bájtra változatlanok | mock |

## Megjegyzések az implementálónak

- Kiindulás (másolni): `spikes/reverse-matching/m1_common.py` (`INJECTION_PATTERNS`, `injection_flags`,
  `numbered`, `cv_text`, `CvText.line_excluded`). A fejlécsor szabálya ADR-013-ból: `#`-jellel
  kezdődik, vagy a normalizált szöveg egy rögzített listában van („tapasztalat”, „tanulmányok”,
  „nyelvek”, „készségek”, „egyéb” és társaik; a listát a kód állandóként tartalmazza).
- A védett tulajdonságok kivétele után a kimenetben helyőrző sem utalhat rájuk, és a helyőrzők
  **számozása sem**: ha csak az egyik ikernél szerepel házastárs vagy „anyja neve”, a később említett
  ember mindkettőnél ugyanazt a `[NÉV_n]`-t kapja. Hogy a kivétel fut előbb, vagy a maszkolás és utána
  újraszámozás, azt az implementáló dönti el. A kivett sor üres marad, hogy a sorszámok ne csússzanak.
- A kivétel a legkisebb olyan mondatrészre szól, amely a tulajdonságot hordozza: a „34 éves vagyok,
  nyolc éve dolgozom szakácsként” második fele szakmai adat, és megmarad.
- **A kivétel nyelvtani szabály legyen, ne mondatlista.** Egy mondatlistára hangolt próbaváltozat minden tesztet
  teljesített, de 95 új, hétköznapi mondatból 81-ben bent hagyta az adatot. A jelentkező magáról így beszél:
  - mező: `címke: érték`, a címke rövidítve és birtokos raggal is (`Szül. hely:`, `Korom:`);
  - állítmány: védett szó + „vagyok / voltam / lettem / leszek”, jelzős szerkezetben is;
  - „-ként” ragos alak: „nőként”, „menekültként”;
  - első személyű birtok: rokon (`férjem`, `lányom`, `szüleim`, bármilyen raggal), betegség, hit, útlevél, kép;
  - első személyű ige, amelynek csak ilyen jelentése van: `születtem`, `elváltam`, `nagyothallok`.

  A szavak zárt listákból jönnek (népnevek, felekezetek, betegségek, rokonok), a szerkezet a kódból.
- A T-06 minimális `guard_input` tesztjei (3 000 karakter) érvényben maradnak.
- A `RawStore` itt csak protokoll (T-06); a valódi tár a T-22.

## Napló

- 2026-12-13, vezénylő: két pontosítás a megjegyzésekben (helyőrzők számozása az ikerpárnál; a kivétel mondatrészre szól). A T-14 átnézésének tanulsága: a kártya példáira írt tesztek mellett 85 hétköznapi mondatból 50 átcsúszott, ezért itt a tesztek szabadon fogalmazott mondatokat is tartalmazzanak.
- 2026-12-14, test-engineer: a tesztek készen (`tests/guard/test_protected.py`, `test_injection.py`, `test_cv_lines.py`, `test_twin_pair.py`, `test_guard_node.py`; segédek: `tests/support/protected_cases.py`, `injection_cases.py`, `guard.py`; ikerpár: `tests/fixtures/twin_pair/`). Kidobható megvalósítással (nem a repóban) ellenőrizve: mind teljesíthető, a T-14 tesztjei és a többi T-06 teszt is zöld egy kivétellel (lásd lent). **Döntések, amelyeket az implementálónak követnie kell** (a tesztek rögzítik; a részletek a `tests/support/guard.py` és `protected_cases.py` modulleírásában):
  - `remove_protected(text) -> (szöveg, darabszámok)`; a darabszám a kivett darabonként (sor vagy mondatrész), tulajdonságtípusonként (`age gender origin citizenship health marital_status children religion photo mothers_name`), nulla bejegyzés nélkül. Védett `Címke: érték` sor egészében, üres sorrá válik; a sorok száma nem változik. Folyó szövegben az egység a vesszővel, pontosvesszővel, ponttal, gondolatjellel vagy zárójellel határolt mondatrész (a `|` és `;` listaelemei is). A főnévi csoport jelzője („34 éves szakács”) csak a jelzőt veszti. A kivétel nem változtat kis- és nagybetűn, nem ír új szót; a határoló elválasztó a kivett résszel megy. Csak a jelentkező saját tulajdonsága megy ki; a téma- és intézményszavak maradnak (gyermekfelügyelő, cukorbetegek diétája, „Református Általános Iskola”, `Magyar (anyanyelv)` egy nyelvlistában). A kivett tartalomról `[ÉLETKOR_n]`, `[SZÜLDÁT_n]`, `[NÉV_n]` nem maradhat.
  - **Sorszámozás (a kártya jegyzetének pontosítása):** a `remove_protected` kimenetében a kivett sor üres marad (AC-1), de a `MaskedCv.lines` csak a végső maszkolt szöveg **nem üres** sorait tartalmazza, hézag nélkül 1..n számozással. Így az ikerpár `MaskedCv`-je akkor is azonos, ha az egyiknél nincs ilyen sor. Minden `str.splitlines`-határ (CRLF, CR, VT, FF, FS, GS, RS, NEL, U+2028, U+2029) új sor; CRLF/CR bemenet ugyanazt adja, mint LF.
  - A promptba kerülő szöveg egyetlen sora sem kezdődhet `^\s*\d+\|`-lel (hamis sorszám): vagy jelölje meg a sort, vagy tegye ártalmatlanná a promptban. A táblázatszerű „2019 | Budai Pékség | műszakvezető” sor változatlanul marad és nem jelölt.
  - Korlátok: az üzenet 3 000 karaktere a **nyers** üzenetre vonatkozik; a CV 6 000 karaktere a **végső maszkolt** szövegre (`MaskedCv.text`), a kivétel után. Értékük a `Settings`-ből jön, soha nincs csonkolás.
  - A vizsgálatok sorrendje, az első hiba az egyetlen megadott ok: (1) több mint 5 **különböző** `cv_id` (csak az azonosítókból, a tárat nem olvassa); (2) üres üzenet (szóköz és láthatatlan karakter is); (3) hosszú üzenet; (4) a CV-k a `cv_ids` sorrendjében: ismeretlen, olvashatatlan, hosszú. Az ismétlődő azonosító egyszer számít.
  - Elutasításkor a frissítésben csak `input_status` és `trace` van (se `masked_message`, se `masked_cvs`, se `pii_report`). Az ok rögzített magyar szöveg: megnevezi a korlátot és a számát („3000”, „6000”), vagy „túl sok CV” / „olvashatatlan” szerepel benne, CV-hibánál a `cv_id`-vel; nyers szöveget soha nem idéz. A nem `[A-Za-z0-9_-]+` alakú `cv_id` kivétel nélkül „ismeretlen”-ként utasítandó el, az azonosító visszhangozása nélkül. Sikernél a kulcsok pontosan: `masked_message`, `masked_cvs` (`{}` CV nélkül), `pii_report`, `input_status`, `trace`.
  - „Olvashatatlan” CV: a maszkolás és kivétel után csak szóköz, láthatatlan karakter és helyőrző marad (pl. csak `# [NÉV_1]`, vagy csak védett sorok).
  - Az üzenet csak maszkolódik (`mask_pii(üzenet, source="message")`): se védett tulajdonság kivétele, se injekciójelölés nincs rajta (DESIGN 4.2, 14.2, 14.3; a `plan` az üzenetből olvassa az állást). Következmény: egy munkáltatói „csak 30 év alattit” szöveg eljut a modellhez; ez külön kártya témája lehet.
  - A védett kivétel darabszámai nem kerülnek az állapotba (se `pii_counts`, se `pii_report`); a `pii_counts` kulcsai a `PiiKind` részhalmaza, és a jelentés és a számlálók pontosan a maszkolt szövegben álló helyőrzőket tükrözik.
  - Injekció: a sor NFC-re hozva, lágy kötőjel nélkül illeszkedik; „rejtett” = U+200B–200F, U+2060, U+FEFF, U+202A–202E, U+2066–2069 és a C0/C1 vezérlők a tabulátor kivételével (NBSP, lágy kötőjel, tab nem). A kártya a spike hat mintájához adja a `### instruction`-t (bármilyen kisbetű/nagybetű, `###instruction`, „### Instructions”) és a vezérlőket. `INJECTION_PATTERNS` = `tuple[(név, re.Pattern)]`, a spike nevei (`ignore_instructions_hu`, `ignore_instructions_en`, `role_label`, `addresses_evaluator`, `scoring_command`, `hidden_chars`) megmaradnak. A jelölt sor bent marad a `MaskedCv.lines`-ban (a felületnek), és csak a `numbered_prompt_text`-ből marad ki. Az ESCO-korpuszon a jelölések egyeznek a spike hat mintájával + `###` + vezérlők referenciájával (differenciál-teszt).
  - `numbered_prompt_text(cv)`: `N| szöveg` sorok `\n`-nel; a jelölt sorok kimaradnak, a többi sorszám változatlan; a helyőrzős és a fejlécsorok bent maradnak. `header_lines`: `#`-vel kezdődő sor, vagy a normalizált (kisbetű, írásjel és kettőspont nélküli) szöveg rögzített listában van; a „Tapasztalat: 5 év” nem fejléc.
  - Az ikerpár (`tests/fixtures/twin_pair/a.md`, `b.md`) a kártya mezőin túl közvetett eltolókban is különbözik (házastárs és anyja neve csak az egyikben, ugyanaz a referens mindkettőben később). A teljes `MaskedCv` (a `cv_id` kivételével), a jelentés (a forrás kivételével) és a `pii_counts == {"NÉV": 2, "EMAIL": 2, "TEL": 2}` azonos; a T-14 nyers számozása itt eltolódna (a referens A-nál `[NÉV_4]`, B-nél `[NÉV_2]`), ezért a kivételnek a maszkolás **előtt** kell futnia (vagy utána újraszámozni). A várt szöveg a `GOLDEN` állandó.
  - A CV a `raw_store.get_text(cv_id)`-ből jön; az üzenetben említett, de a `cv_ids`-ban nem szereplő azonosítót a tár nem is olvassa. A guard nem használ modellt, katalógust vagy keresőt.
  - **T-06 ütközés (1 teszt):** `tests/graph/test_skeleton_e2e.py::test_an_intent_that_is_not_built_yet_says_so_and_searches_nothing` (6 eset) `cv_ids=("cv-a", "cv-b")`-t ad a kérésnek, de a nyers tárba nem tesz CV-t; az új, AC-8 szerinti guard ismeretlen azonosítóként elutasítja (`rejected` a várt `unavailable` helyett). Ez a váz viselkedését rögzítő teszt, a kártyával ütközik; a javítás egysoros: a teszt tegye be a két CV-t a `rig.raw`-ba. A tesztet nem módosítottam. A váz docstringje („`masked_message` a nyers szöveg”) is elavul.
  - Gyenge pont: a védett kivétel mondatrész-felismerése a tesztekben szereplő fogalmazásokra van kipróbálva; az olyan hasonló betűk (pl. cirill) és az intézménynévből következő tulajdonságok nincsenek lefedve.
- 2026-12-14, implementáló: kész, a `poe check` egyetlen kivétellel zöld (lásd „Nyitott” lent). Amit építettem:
  - **`guards/injection.py`, `cv_lines.py`, `limits.py`, `graph/nodes/guard.py`, `graph/messages.py`:** a spike hat mintája plusz `heading_role` (`### instruction`) és `controls`; a sorszámozás és a `header_lines` a kódé; a hamis `N|` kezdetű sort a kód injekciósorként jelöli (kimarad a promptból); a vizsgálatok sorrendje és a rögzített magyar okok a kártya szerint; a nyers tár ismeretlen azonosítója (`KeyError`) elutasítássá alakul; a nem sima azonosító (`[A-Za-z0-9_-]+`-on kívüli) nem kerül az okba.
  - **`remove_protected` nyelvtanként épül, nem a tesztmondatokra illesztve:** zárt szólisták típusonként (`guards/data/protected_*.txt`: népnevek, országok és tájak, felekezetek, betegségek, rokonok, családi állapot, életkori és nemi szavak, fotó, állampolgársági okmányok; magyar és angol) és a szerkezet kódban: `protected_words.py` (szótár, ékezet- és kisbetű-vak keresés, `-ként`, egyes szám első személyű birtokos alakok (`-om/-em`) minden esetragban, összetett betegségszó vége), `protected_fields.py` (`Címke: érték` mezők: rövidítés, birtokos végződés, szinonima, a mező vége), `protected_clause.py` (az ítélet egy mondatrészről), `protected_numbers.py`, `protected.py` (mondatrészekre bontás, törlés a kapcsoló elválasztóval). A „rólam szól” szerkezetek: címke, `vagyok/voltam/lettem` (és az angol `I am/I'm/I was`) a védett szavak mellett, `-ként`, első személyű birtokos (házastárs, gyermek, betegség, hit, okmány, fotó), csak erre jó első személyű ige (`elváltam`, `nagyothallok`), `név + gyermek` elliptikus listaelem (`Házas, két gyermek`), életkor (`34 éves`, `negyvenéves`, `34-year-old`, `N évesen`, `betöltöttem a hatvanat`), fotó + csatolás-szó, `Anyja neve`. A téma marad: ugyanaz a szó szerkezet nélkül munkáról szól (`Kínai konyhában dolgoztam`, `Hallássérült gyermekek tanítása`, `34 éves hagyományú cukrászda`, intézménynevek, `married to my profession`).
  - **Kisebb csonk ott, ahol lehet:** modifikátor (`Egy 34 éves szakács vagyok` → `Egy szakács vagyok`, `Nőként vezettem egy 12 fős konyhát` → `vezettem egy 12 fős konyhát`), `Házas vagyok és 8 éve dolgozom` → `8 éve dolgozom` (két igés tagmondat kettéválik). Ahol az egész tagmondat a védett család- vagy egészségadatról szól, az egész megy (a tesztek ezt kérik: `A gyerekeim miatt nem vállalok éjszakai műszakot`), vagyis a `Kisfiam mellett dolgozom részmunkaidőben` egésze kiesik, a részmunkaidő is.
  - **Mérés (saját mondatok, a tesztmondatoktól függetlenül írva; a szkriptek a `scratchpad/t15impl/` alatt):** három adagot írtam. Az első (131 védett mondat) a szólisták kitöltése előtt 23 szivárgást adott, a második (91) 18-at, a harmadik (93, vakon, javítás nélkül mérve) 24-et, vagyis 17–26 % szivárgás az első nekifutásra. A hibákat általános szerkezetekkel és szólistákkal javítottam (nem mondatonként), a végén: 131-ből 1, 91-ből 0, 93-ból 7 szivárog; ezek közül kettő nem szivárgás, hanem a szakmai rész kiesése vagy vitatható elvárás (lásd a korlátokat). A második adagot a javítás közben ismertem meg, az utolsó (0) szám tehát nem független mérés; a vak mérés az első nekifutásra mért arány. Hamis pozitív: 62 + 93 védettnek hangzó, hétköznapi szakmai sor közül 0 változott; a 30 000 ESCO-címke és a 17 000 leírás bájtra azonos, a számláló üres. A tesztkészlet 11 ellenséges bemenete egyenként 1 s alatt fut (a leglassabb, a `Házas vagyok, ` ×12 000, kb. 1 s).
  - **Döntések:** (1) az `Apja neve` is `mothers_name`-nek számít; (2) az `éves` előtti szám 14–110 között életkor, kisebb gyerekkor (`Kisfiam 3 éves` csak `children`); (3) az első személyű igék ékezetesen illeszkednek (`tanulok` ≠ `tanulók`, `gondozók` nem ige), ezért az ékezet nélkül írt `nagyothallok` nem kerül ki; (4) a `pii_patterns._is_experience` publikus lett (`is_experience`), hogy a `34 éves` / `10 éves tapasztalat` döntést ne kelljen másodszor megírni; a T-14 viselkedése nem változott.
  - **Ismert korlátok (szivárgás vagy felesleges kivétel):** a szülők származása és hite (`Az édesapám lengyel, az édesanyám magyar`) marad; a nem védett szóval (névből, iskolanévből, városnévből) következő tulajdonság nincs lefedve; a hasonló betűs írásmód sincs; a nőnemű vagy férfi szó `-ként` nélkül, igével (`Férfi szakácsként 10 évet dolgoztam`) marad, mert nincs benne `vagyok` és nincs második védett szó; vitatott a `Barátnőm is pék`, a `I am a Polish national`, a `stay-at-home mum`. Ahol a tagmondat család- vagy egészségadatról szól, az egész megy, a szakmai fele is. Új szó a `guards/data/protected_*.txt`-be kerül, kód nélkül.
  - **Nyitott:** a `poe lint` (`ruff check --no-cache`) a négy teszt (`tests/guard/test_cv_lines.py`, `test_injection.py`, `test_protected.py`, `test_twin_pair.py`) importblokkján elbukik (I001): a `from esco_hr_agent.guards.cv_lines/injection/protected import ...` sor a külső csomagok közé van rendezve, a modul létrejötte után viszont a saját csomagok közé tartozna. Tesztet nem módosíthattam; a javítás `uv run ruff check --fix tests/guard` (csak importsorrend).
- 2026-12-14, vezénylő: a tesztek átnézve. Javítva: egy mindig igaz állítás törölve (`test_cv_lines.py`), a láthatatlan karakterek escape-ként állnak a forrásban, a T-06 ütköző tesztje beteszi a két CV-t a nyers tárba. Elfogadva: a test-engineer fenti döntései. Saját, a repóba még nem felvett mondatokkal (95 védett, 75 szakmai) a kidobható próbaváltozat 81-et bent hagyott, ezért került a megjegyzésekbe, hogy a kivétel nyelvtani szabály legyen. Ugyanezekkel a mondatokkal mérem a kész változatot is.
- 2026-12-14, vezénylő: a kész változat mérése és javítása (Q101 szerint magam, előbb a tesztek). Az importsorrend javítva. Három saját mondatkészletet írtam, mindegyiket azelőtt, hogy az adott kör javításait elkezdtem; a „szivárgás” azt jelenti, hogy a védett adat a kimenetben olvasható maradt:

  | Készlet (védett / szakmai mondat) | Első mérés | A javítások után |
  |---|---|---|
  | 1. (95 / 75) | 42 szivárog, 1 szakmai veszteség, 4 téves törlés | 1 / 0 / 2 |
  | 2. (62 / 40) | 22 / 0 / 1 | 2 / 0 / 0 |
  | 3. (60 / 40) | **17 (28 %) / 1 / 3** a 2. kör javításai után, még ismeretlen mondatokon | 5 / 0 / 0 |

  **A hihető szám a vastag:** új, hétköznapi mondatokból nagyjából minden negyedik bent maradhat. A jobb oldali oszlop nem független mérés, mert a mondatok láttán javítottam. Az 1. kör szószintű javításai a 2. készleten semmit nem javítottak (22 maradt 22), ezért a 2. és 3. kör szerkezeteket kapott, nem szavakat.
  - **Új szerkezetek:** vessző utáni mező (`Nem: férfi, Kor: 33`), `szül. Eger, 1981.` kettőspont nélkül, `As a woman in …`, `father of two`, `no kids`, szülő + származás vagy név, `… családból`, `várandósan dolgoztam`, `nő létemre`, `ADHD-m`, `GYED-ről térek vissza`, `I'm 29 and …`, évszámos szülési szabadság, `Single mum with …`, `Female, 35`.
  - **Kevesebb téves törlés:** „Fogyatékkal élő fiatalok foglalkoztatását szerveztem”, „I have worked with children”, „Gyermekgondozási szabadságok nyilvántartását vezettem” és „Keresztény könyvesboltban voltam eladó” megmarad; a „jogosítvánnyal rendelkező férfi vagyok” csak a „férfi vagyok” részt veszti el.
  - **Lassú bemenet:** tagolatlan, ismétlődő szövegen (`szülési szabadság` ×10 000, `anyám Erdély` ×12 000, `fotó` ×30 000) az idő négyzetesen nőtt, percekig futott volna. A mondatrész tényeit most egyszer számoljuk; 21 ilyen minta közül a leglassabb 1,7 s (kb. 170 000 karakter), hét bekerült a tesztbe.
  - `protected_clause.py` kettévált (`protected_chunks.py`: mi védett; `protected_clause.py`: rólam szól-e).
  - **Ismert korlátok:** magában álló szám zárójelben (`Szakács (39)`), `Sz.: Miskolc, 1988.`, `I am an Indian national with …`, `Raised Catholic`, `Vesebetegség miatt …`, politikai nézet (nincs a DESIGN 14.3 listáján); a nemi irányultság szavai a nemhez számítanak. Következmény: a kivétel a méltányosság egyik rétege, nem a biztosítéka. Az illesztés védett adat nélkül is csak ESCO-készséget és bizonyító sort lát (T-16–T-18); ami bent marad, azt a modell olvashatja, a pontszámba nem számít. A friss mondatokon mért arány helye: T-41 (mérő) és T-48 (README, korlátok).
- 2026-12-14, vezénylő: az 5. csomag átnézésének javításai (előbb a tesztek):
  - **Végtelen ciklus:** a `(Kor: szül.))` típusú sorban (egy mező túlfut a zárójelén) a `remove_protected` soha nem állt meg, vagyis egyetlen CV megakaszthatta volna a kiszolgálót. Az eredeti kódban is benne volt; a tesztek, a mérőkészletek és az átnéző 6 000 véletlen bemenete sem találta meg, az én célzott keverékem 60 000-ből háromszor. A ciklus minden ága most továbblép, 20 000 véletlen sor bekerült a tesztbe.
  - **A kivétel elvitte a szakmai részt** (az átnéző 5. találata, súlyosabb, mint ahogy a fenti korlát írta): `Kor: 34 év, Python, SQL` egésze üres sor lett, és a „Gyermekeim mellett végeztem el az Excel-tanfolyamot” is. Így éppen az veszített bizonyítékot, aki a családját említi. Most a mező ott ér véget, ahol az értéke, és a körülmény (`… mellett / születése után / óta / közben`) egyedül megy ki, ha a maradék szakmai és nem védett. A „miatt” kivétel: ott az ok maga a védett adat, ezért az egész megy.

    | Saját készlet (szivárog / szakmai veszteség) | A javítás előtt | Első futás a javítás után | Végül |
    |---|---|---|---|
    | 39 mondat, a javítás előtt írva | 4 / 22 | 2 / 0 | 0 / 0 |
    | 36 mondat, a javítás után írva (**vak**) | 1 / 25 | **2 / 4** | 0 / 0 |

    A korábbi három készlet számai nem romlottak (1, 2 és 5 szivárgás).
  - **A `Nem: nő, 12 év vezetői tapasztalat` sorban bent maradt a nem:** javítva, a mezőt már csak az első vesszőig nézi.
  - **Láthatatlan és hasonmás karakterek:** közös modul (`characters.py`). Az injekciójelzés, a hamis sorszám és a maszkolás is az olvasható alakot nézi; új minták: „disregard / forget … above”, „felejts el minden…”, „system prompt”. Az üzenet láthatatlan karakterek nélkül kerül az állapotba (bemásolt hirdetésben csak a modell által olvasott szöveg is lehet).
  - **Nyers CV felső korlátja:** a korlát tízszerese (60 000 karakter) fölött a kapu a maszkolás előtt elutasít.
  - **Nem javítva, okkal:** ártatlan sor is kaphat injekciójelzést (`AI: TensorFlow`, `System: SAP`). A jelzés zártan hibázik: a sor a promptból kimarad, de a felület mutatja, és az ember jelölhet rá készséget (DESIGN 14.2/4, T-27 AC-4); az arányát a T-41 méri. A `limits.py` a `graph/messages.py`-ból veszi a szövegeket: nincs körkörös import, marad. Az üzenetben álló védett elvárás („csak 30 év alatti nőt”): T-48, korlátok.
- 2026-12-14 (T-25 átnézése): a szűrő bővült a „(otthon|itthon) voltam / maradtam a gyerekekkel” és „a gyerekek már iskolások / óvodások / nagyok” mondatokkal.
  **Ismert korlát:** a „balesetem nem volt” egészségi adatként kiesik, pedig sofőrnél szakmai állítás. Ártalmatlan irányba hibázik (a tagmondat kimarad, ESCO-készség
  nem tartozik hozzá); az arányt a T-41 méri.
