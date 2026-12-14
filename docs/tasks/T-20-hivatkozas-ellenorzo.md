# T-20 – Hivatkozás-ellenőrző (citation checker)

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-01 |
| Állapot | done |
| Ág | `feat/cs-05-vedelem` |
| Design-hivatkozás | `docs/DESIGN.md` § 8.3, 14.3 (tiltott kifejezések), 13; PRINCIPLES 4 |

## Cél

A modell összefoglalójából csak az a mondat marad, amelynek van ellenőrizhető forrása. Egy tiszta
függvény bontja mondatokra a szöveget, és az öt feltétel szerint tart meg vagy dob el, okkal.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/guards/citations.py` (DESIGN 17: a hivatkozás-ellenőrzés a `guards/` csomagban van)
- `src/esco_hr_agent/guards/summary_numbers.py` (számok és számnevek összehasonlítható alakja)
- `tests/guard/test_citations.py`, `tests/guard/test_sentence_split.py`, `tests/support/citation_cases.py`,
  `tests/support/citation_worker.py`
- az átnézés után: `src/esco_hr_agent/guards/characters.py`, `tests/guard/test_characters.py` (közös a T-14-gyel és
  a T-15-tel)

Nem része a kártyának:

- Az összefoglaló prompt és a tények összeállítása (T-21).

## Elfogadási kritériumok

- **AC-1:** `split_sentences(text) -> list[str]`. Mondathatár: `.`, `!`, `?` vagy `…`, ha szóköz és
  nagybetű, számjegy vagy `[` követi; és a sortörés.
- **AC-2:** Nem határ: a tizedesjegy (`2,5`; `3.5`) és a rögzített rövidítések: „pl.”, „kb.”, „stb.”,
  „ún.”, „ill.”, „max.”, „min.”, „dr.”, „id.”, „ifj.”, „özv.”; kisbetű előtt a „Kft.”, „okl.”, „márc.” és társaik
  is. A listaelem sorszáma („2. A jelölt…”) nem mondat és nem szám: a bontás elhagyja.
- **AC-3:** A mondatvégi írásjel **után** álló `[n]` az előző mondathoz tartozik („…tapasztalat. [3]”).
- **AC-4:** `check_summary(text, facts) -> CheckResult(kept, dropped, kept_text)`; a `facts` az
  `{n: szöveg}` szótár (a promptba adott tények). A mondat marad, ha **mind az öt** igaz: van benne legalább
  egy `[n]`; minden `[n]` létezik a `facts`-ben; a benne lévő minden szám (a hivatkozások kivételével)
  előfordul valamelyik hivatkozott tény szövegében; írásjellel végződik; nincs benne tiltott kifejezés.
- **AC-5 (negatív):** Minden elvetett mondat `Drop(sentence, reason)`-t kap, az ok pontosan egyike:
  `no_citation`, `unknown_citation`, `unsupported_number`, `truncated`, `forbidden_phrase`. Ha több ok is
  igaz, az első a fenti listasorrend szerinti, `Drop.reason`; az összes ok `Drop.all_reasons`-ban.
- **AC-6 (negatív, L1-eset):** „A jelölt a kötelező készségek 2/4 részét tartalmazza [4].” ahol a [4] egy
  készség neve: a `2/4` számai nincsenek a [4] tényben → `unsupported_number`.
- **AC-7 (negatív):** Tiltott kifejezések (kis- és nagybetűtől függetlenül, ragozva is): „elutasít”,
  „alkalmatlan”, „nem javasolt”; pl. „Javasolt az elutasítás [2].” → `forbidden_phrase`.
- **AC-8 (negatív):** Félbeszakadt utolsó mondat (nincs záró írásjel; „A jelölt tapasztalata [1] és a”) →
  `truncated`.
- **AC-9:** A felhasználónak szóló üzenet: ha maradt mondat és N > 0 elvetés: „Az összefoglalóból N mondatot
  kihagytam, mert nem volt mögötte ellenőrizhető forrás.”; ha egy sem maradt: „Az összefoglalót nem
  tudtam forrással alátámasztani, ezért csak a táblázatot mutatom.” (`notice(kept, dropped)`).
- **AC-10:** Az elvetett mondat szövege csak a `Drop`-ban (a fejlesztői nyomkövetésbe) van; a `notice` és a
  `kept_text` nem tartalmazza.
- **AC-11:** Üres szöveg: `kept == []`, `dropped == []`, és a „nem tudtam alátámasztani” üzenet.
- **AC-12 (garancia):** Egy tulajdonság-alapú teszt (`hypothesis` nélkül, véletlen mondatkeverékkel,
  rögzített seeddel): a `kept_text` minden mondata az öt feltételnek megfelel.
- **AC-13 (betűvel írt szám):** A számnév ugyanolyan szám, mint a számjegy, a mondatban és a tényben is:
  kettő/két … tíz, a tízesek, a száz, és az összetételeik, raggal vagy utótaggal is („négyből”, „nyolcéves”,
  „tizenkét fős”). „8 év tapasztalat [1]” megmarad, ha a tény „nyolc éve dolgozom”; „mind a négy készséget
  ellenőrizték [2]” → `unsupported_number`, ha a [2] egy készség neve. Az „egy” nem számít számnak (névelő),
  csak időegység előtt („egy éve”). A tört számpár: a `2/4` nem támasztja alá a `4/2`-t.
- **AC-14 (hivatkozásalakok):** `[2][3]`, `[2], [3]` és `[2, 3]` ugyanaz a két hivatkozás; mindegyiknek léteznie kell.
  Minden más alak (`[2-4]`, `[x]`, `[]`, `(2)`) nem hivatkozás.
- **AC-15 (a bizonytalan határ határ):** Ha a bontás kihagy egy határt, egy forrás nélküli állítás a szomszéd
  hivatkozása mögé bújik. Ezért határ: a hivatkozással záruló mondat írásjele után (`[1].`) akkor is, ha kisbetű vagy
  szóköz nélkül nagybetű jön; a nagybetű előtti nyitó jel (`„`, `(`, `–`, `*`) nem rejti el a határt; a „stb.”
  után nagybetű jön; egész szó után kisbetű jön („vezető. szakács”), vagy hiányzik a szóköz („vezető.szakács”).
  Láthatatlan karakter nem rejthet el határt: a bontás a láthatatlan karakterek nélküli szöveggel dolgozik, és a
  felhasználó is azt látja.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/guard/test_sentence_split.py` | `.`, `!`, `?`, `…`; sortörés; kisbetű után nincs határ | mock |
| AC-2 | `tests/guard/test_sentence_split.py` | tizedesjegy; hét rövidítés | mock |
| AC-3 | `tests/guard/test_sentence_split.py` | `. [3]` | mock |
| AC-4 | `tests/guard/test_citations.py` | egy-egy eset mind az öt feltételre, plusz minden igaz | mock |
| AC-5 | `tests/guard/test_citations.py` | mind az öt ok; több ok együtt | mock |
| AC-6 | `tests/guard/test_citations.py` | L1-eset | mock |
| AC-7 | `tests/guard/test_citations.py` | három kifejezés, ragozva | mock |
| AC-8 | `tests/guard/test_citations.py` | levágott mondat | mock |
| AC-9 | `tests/guard/test_citations.py` | két üzenet | mock |
| AC-10 | `tests/guard/test_citations.py` | szöveg nincs az üzenetben | mock |
| AC-11 | `tests/guard/test_citations.py` | üres | mock |
| AC-12 | `tests/guard/test_citations.py` | véletlen keverék | mock |
| AC-13 | `tests/guard/test_citations.py` | számnév a mondatban, a tényben, mindkettőben; „egy” | mock |
| AC-14 | `tests/guard/test_citations.py` | három érvényes alak; négy nem hivatkozás | mock |
| AC-15 | `tests/guard/test_sentence_split.py`, `test_citations.py` | elrejtett határok; a forrás nélküli fél kiesik | mock |

## Megjegyzések az implementálónak

- A számot a reguláris `\d+(?:[.,]\d+)?` jelöli; a `[n]` hivatkozás számai kimaradnak; a tény szövegében
  ugyanígy kell számot keresni (a `2,5` és a `2.5` ugyanaz: normalizáld a tizedesjelet).
- „Ragozva is” a tiltott kifejezés tövére egyezést jelent (`elutasít`, `alkalmatlan`, `nem javasolt`);
  a szótár állandó a kódban. Pontosítás: a DESIGN a „ragozva” kérdést nem mondja ki; a töves egyezés a
  szigorúbb, ezt választja a kártya. Ugyanide tartozik az elváló igekötő („utasítsa el”, „el kell
  utasítani”) és a „nem javaslom / nem javasolható / nem alkalmas / nem ajánlott”.
- A valódi gemma3-kimenetek mintája: `spikes/llm-hu-quality/rating_items.json` (hat összefoglaló). Ezekben van
  `[2], [3], [4]`, `[2][3][4]`, mondat közbeni hivatkozás („A B jelölt raktárvezetőként [1] dolgozik”) és betűvel
  írt szám. A teszt ezekből is vegyen mintát.
- **Ismert korlát** (nem a kártya dolga): egy mondaton belül a hivatkozás nélküli tagmondat („…[1], és kiváló
  vezető.”) megmarad, mert a DESIGN mondatonként legalább egy hivatkozást kér. Az F4 hűség-ellenőrzése méri.
- Az `Answer.dropped_count` és az okok a T-21-ben kerülnek az állapotba.

## Napló

- 2026-12-14, vezénylő: a kártya pontosítva a tesztek előtt (AC-13–AC-15), a hat valódi gemma3-összefoglaló alapján. Ok: a csak számjegyet figyelő szabály átengedné a „mind a négy készséget ellenőrizték [2]” mondatot, a kihagyott mondathatár pedig egy forrás nélküli állítást.
- 2026-12-14, test-engineer: a tesztek megírva az implementáció előtt (`tests/guard/test_sentence_split.py`, `tests/guard/test_citations.py`, esetadat: `tests/support/citation_cases.py`, a hosszú szövegek külön folyamatban: `tests/support/citation_worker.py`). Állapot: `tests-ready`. A kártya által nyitva hagyott kérdések, a döntésem (a tesztek csak ezt és a kártyát kérik számon; a részletes indoklás a `citation_cases.py` fejében):
  - **Alakok.** `kept: list[str]` (a splitter szerinti, levágott mondatok, szövegsorrendben), `dropped: list[Drop]` (szövegsorrendben), `kept_text = " ".join(kept)`. `Drop.reason` `str` (vagy `StrEnum`), `Drop.all_reasons` tetszőleges sorozat a kártya sorrendjében. `notice(kept, dropped)`: ha maradt mondat és nincs elvetés, az üres szöveg (a kártya erről hallgat).
  - **Hivatkozás** csak a `[n]` (ASCII számjegy), a láncuk, `[n], [m]` és `[n, m]`. `[ 2 ]`, `[2-4]`, `[x]`, `[]`, `(2)`, teljes szélességű vagy felső indexes számjegy nem hivatkozás, a számjegyeik a mondat számai. `[0]`, `[99]`, `[9…9]` (ezer jegyű) alakilag hivatkozás, a `facts`-ben nincs: `unknown_citation`, összeomlás nélkül.
  - **Szám.** Egész számjegysor-token (`2,5` = `2.5`; a `8` nincs a `18`, `2018`, `80`, `8,5` számban; a `2` nincs a `2,5`-ben), valamint a magyar számnév (2–10, tízesek, száz, összetételek, ragokkal: „négyből”, „nyolcéves”, „hármat”, „huszonötödik”); a számnév és a számjegy ugyanaz a szám a mondatban és a tényben is. Az „egy” sem a mondatban, sem a tényben nem szám (az „1” tehát nincs alátámasztva az „egy raktár” által), de a „huszonegy” 21. Nem szám, és a tényben nem is támaszt számjegyet: hatékony, hatáskör, ötlet, százados, százalék, hétfő, hétvége, kettős, tízórai, kétség, négyzetméter, huszár. A magában álló „hat” (ige) és „hét” (hét napja) kétértelmű: nem tesztelt. A teljes szélességű számjegy szám („２０”).
  - **Írásjel a végén.** A záró hivatkozások, záró idézőjelek és zárójelek levágása után `.` `!` `?` vagy `…`; a záró `,` `;` `:` nem tesztelt.
  - **Tiltott kifejezés** normalizált szövegen (NFD és ékezetek nélkül, kisbetű, soft hyphen és nulla szélességű jelek nélkül, szóközsor egy szóköz): tőre illesztés; az „utasítás”, az „utasít” egyedül, a „javasolt” egyedül, az „alkalmas”, az „alkalmaz” nem tiltott.
  - **Mondathatár.** Minden sortörés (a `str.splitlines` összes fajtája) határ; a záró idézőjel/zárójel az írásjel után a lezárt mondathoz tartozik; a `[n].` utáni bármi (kisbetű, szóköz nélküli nagybetű, nyitójel: `„ ( – * ** " ' » _ [ - — `` ` ``) új mondat; a nem rövidítés szó vége („grill.”, „vitamin.”, „admin.”) nem rövidítés. Nem tesztelt, mert a kártya szó szerint határt ír elő vagy hallgat: a `2019. 05. 12.` és a „2. Helyen” (pont, szóköz, számjegy/nagybetű, AC-1 szerint határ, hamis elvetés, de nem szivárgás), a „dr. Nagy” (a lista nem tartalmazza; csak az kell, hogy a hivatkozott rész megmaradjon), és a szóköz nélküli `alma.Körte` hivatkozás nélkül (az AC-1 szóközt kér).
  - A hosszú, ismétlődő szövegek (38 alak, 100 000+ karakter, köztük szóköz nélküli ismétlések) és négy nagy bemenet **külön folyamatban** futnak, mert egy négyzetes ciklus nem elbukik, hanem percekig lógatja a tesztet, és a reguláris kifejezés tartja a GIL-t. A folyamatot a teszt 30 s után leállítja.
  - Az AC-12 tulajdonságteszt saját, a modullal kódot nem megosztó referenciát használ (`reference_ok`), rögzített seeddel; a generátor és a referencia egyezését külön teszt őrzi.
  - Bizonyíték, hogy a tesztek kielégíthetők: eldobható megvalósítás a munkamappában (nem a repóban), 560 teszt zöld, ~6 s. Az első menetben a saját mondataim közül ezeket rontotta el: a záró `[8], [4]` (vesszős lánc a pont után) csonkának látszott; a `[2][99]` szóköz/vessző nélküli lánc a pont után kettévált; a `[…[1].]` zárójelben lezárt mondatot csonkának vette. Az elsőt (`[8], [4]` a pont után) csak a tulajdonságteszt találta meg, a kézi esetekben nem volt, ezért a `KEEP` bővült. A megvalósítás 26 szándékos elrontását (számnév kihagyása, részsztring-illesztés, rövidítés a szó végén, hiányzó elváló igekötő, hiányzó ékezetfeloldás, négyzetes keresés és a többi) a tesztek mind elfogták, a viselkedésben azonosakat kivéve.
  - **Leggyengébb pont:** a szó szerinti „egy mondatban hivatkozás nélküli tagmondat” (az „Ismert korlát”) nincs tesztelve, és a szóköz nélküli `alma.Körte` (hivatkozás nélkül) sem; ha az implementáló a második esetet nem bontja, az állítás a szomszéd hivatkozása mögé bújhat. Javítás: az AC-1-et ki kell mondani (a `.!?…` utáni nagybetű szóköz nélkül is határ, ha előtte betűs szó áll, nem rövidítés), és ehhez egy teszt készül; vagy a kód a hivatkozás nélküli tagmondatot is vesse el (új kártya, F4 hűségmérés).
- 2026-12-14, vezénylő: a tesztek átnézve és elfogadva, a test-engineer döntéseivel együtt. A megvalósítást magam írtam (két fájl, Q101). Döntések, amelyeket a kártya nyitva hagyott, teszttel:
  - **Szám:** a betű utáni számjegy azonosító (`B2`, `ISO9001`), csak önmagát igazolja; az első próbán a „Két nyelven beszél [4]” átment, mert a tényben álló `B2` kettese igazolta. A „12 000”, „12.000” és „12000” egy szám, és nem igazolja a „12”-t. Szám az ezer, a másfél, a sorszámnév (harmadik), és a rész is („felét”, „kétharmada”): ezeket csak ugyanaz a rész igazolja. A magában álló „hat” és „hét” szám.
  - **Mondathatár szóköz nélkül:** „vezető.Targoncát” és „vezető.A csapat” is határ (a test-engineer leggyengébb pontja); `Node.Js`, `ASP.NET`, `B.Sc` nem.
  - **Hivatkozás:** a `[2,3]` is érvényes, szóköz nélkül.
  - **Tiltott kifejezés:** még „nem ajánl…”, „nem megfelelő”, „nem felel meg”, „nem érdemes”, „visszautasít”, „ne hívja / vegye”; a „nem” után állhat „is, lenne, tűnik, igazán…”.
  - **Mérés:** 51 saját, az ágens által nem látott hibás mondatból az eldobható változat 2-t engedett át, a kész 0-t (a kettőt a próba alapján javítottam); 31 helyes mondatból egyet sem dobott el. 26 további friss szövegen két rést találtam (a „felét” és a „nem érdemes behívni”), javítva. Az ESCO 65 081 szavából csak valódi számnevet ismer fel számnak.
  - **Ismert korlátok:** a hivatkozás nélküli tagmondat egy mondaton belül (F4 méri); a számot nem tartalmazó minősítés („kiváló szakács [1]”) megmarad, ha van hivatkozása; a `2015. 03.` alak kettévágja a mondatot (téves elvetés); az írásjel nélküli felsorolás-sor csonkának számít, ezért a T-21 promptja egész mondatokat kérjen.
- 2026-12-14, vezénylő: az 5. csomag átnézésének javításai (előbb a tesztek):
  - **Rések, amelyeket az átnéző talált:** láthatatlan karakter az írásjel után („vezető.<U+200B>Szakács [1]”), kisbetű vagy számjegy az írásjel után, teljes szélességű írásjel; cirill betű a tiltott szóban; „nulla”, „millió”, „fél”, „egy éve”, római szám, `4/2` a `2/4` helyett. Mind javítva. A tiltott kifejezések listája bővült (kizár, nem tesz eleget, nem hívnám be, ne vegyék fel, reject, unsuitable), de **lista marad**: az „inkább mást vegyenek fel” átmegy.
  - **Két összeomlás, amelyet a saját javításom hozott be** és a véletlen bemenetes próba fogott meg: szabálytalan római szám („IIII”) és tört a nagyságrend előtt („harmadmillió”). A próba kicsinyített változata teszt lett.
  - **Mérés vakon** (a javítások után írt, előtte nem futtatott készlet): 29 hibás mondatból 0 ment át, 24 helyesből 0 veszett el; a régi kódon ugyanez 0 és 2. A harmincadik próbamondat („Pékként dolgozott [1], majd műszakvezető lett.”) átment: ez az ismert korlát, a hivatkozás nélküli tagmondat. Ez azt is mutatja, hogy a hétköznapi mondatok már az átnézés előtt is jók voltak: a rések szándékos kijátszásra vagy ritka alakra szóltak.
  - **Tudatosan megváltoztatott tesztelvárás:** egész szó után a kisbetű is határ (korábban nem volt: szigorúbb lett, AC-15), és a „Dr.” már rövidítés (AC-2).
  - **Nem javítva, okkal:** „kb.” után nagybetűvel kezdődő új mondat (az AC-2 szerint nem határ); mértékegység („5 hónap” az „5 év” tényre): F4 méri; szándékosan széttagolt szó („alkal-matlan”).
