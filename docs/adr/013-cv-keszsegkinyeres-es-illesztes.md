# ADR-013: Készségkinyerés a CV-ből és illesztés a foglalkozáshoz

- **Állapot:** Elfogadva, 2026-12-13 (L1, M1; STATUS Q50, Q51, Q58, Q68, Q69, Q78–Q82); módosítva 2026-12-14 (Q102–Q105, Q110)
- **Dátum:** 2026-12-13
- **Kapcsolódik:** DESIGN 4.2, 5.1, 6., 8., 9. és 11.3 fejezet, ADR-006, ADR-007, ADR-010, ADR-012;
  mérés: [`spikes/llm-hu-quality/`](../../spikes/llm-hu-quality/README.md) (L1, „v3”),
  [`spikes/reverse-matching/`](../../spikes/reverse-matching/README.md) (M1)

## Kontextus

A `cv_match` útvonal azt mutatja meg, hogy a választott foglalkozás kötelező készségeire van-e
bizonyíték egy önéletrajzban. Ehhez két dolgot kellett eldönteni:

1. **Hogyan írja le a modell a kinyert készséget?** Az első formátum (idézet + készség) nem fért
   bele a kimeneti keretébe: 9 hívásból 6 félbeszakadt 1 024 tokennél (L1, v1).
2. **Kell-e egyáltalán LLM?** Ha a foglalkozás már ismert, meg is fordíthatnánk a keresést: a
   foglalkozás készségeit keressük a CV mondataiban (STATUS Q10). Ez másodpercnél rövidebb volna a
   mostani két perc helyett.

## 1. döntés: a kinyerés formátuma (v3)

A CV számozott sorokban megy a modellhez (`12| …`). A modell csak **hivatkozik** a sorra:

```json
{"skills": [{"line": 12, "hu_term": "menütervezés", "en_term": "menu planning"}]}
```

- **A bizonyítékot kód veszi ki a sorból** (STATUS Q51), így az mindig szó szerinti. A modell nem
  idéz, tehát rosszul sem idézhet.
- **Keretek:** legfeljebb 15 elem, `num_predict` 640, érvénytelen JSON-nál egy javítási kísérlet.
- **Mért hatás** (L1, gemma3, 4 CV): 0 félbeszakadt hívás (v1: 4-ből 2), F1 0,822 (v1: 0,578).

### Folytató hívás

A 15-ös korlát valóban elfogy: az M1 12 CV-jéből 11-nél. Ezért (STATUS Q58, Q80):

- ha az érvényes válasz **pontosan 15 elemet** ad, és maradt olyan sor, amelyre nem hivatkozott, a
  kód folytató hívást indít;
- a folytató hívás **minden** olyan sort megkap, amelyre az első válasz nem hivatkozott, az eredeti
  sorszámmal. Kimaradnak a fejlécsorok, a helyőrzős sorok és az injekciógyanús sorok;
- egy CV-hez **legfeljebb két folytató hívás**, azaz összesen három hívás tartozik (STATUS Q104). A második
  folytatás csak azokat a sorokat kapja, amelyekre az előző sem hivatkozott;
- egy folytató válasz csak olyan sorra hivatkozhat, amelyet megkapott;
- ha a harmadik válasz is elérte a 15 elemet, és még mindig marad olvasatlan sor, a felület kiírja: „A CV N sorát
  nem dolgoztam fel”, és megmutatja őket. Ilyenkor, és minden más félig olvasott CV-nél, **nincs lefedettségi szám
  és nincs sorrend** (STATUS Q103). Ez az eredmény bekerül a gyorsítótárba, a hibás hívás miatt félbemaradt (`partial`,
  Q102) nem: itt minden hívás sikerült, az ismétlés újabb három hívás lenne, és semmi nem ígéri, hogy tovább jut.

**Miért kellett a harmadik hívás.** Az M1 válaszaiban (régi szabály) 13 próba-CV-ből 3-nál a második hívás után is
maradt 3–11 olvasatlan sor, és ez a négy „strong” CV közül három: a kimaradt készségek miatt a legrészletesebb
önéletrajz járt volna rosszabbul. Az új szabállyal újramérve (2026-12-14, gemma3, i7-1165G7) kettőnél a második hívás
végzett; a `web-developer-strong`-nál 8 sor maradt volna ki, és a harmadik hívás 57,5 s alatt mindet elolvasta, 15 új
említéssel (`spikes/reverse-matching/results/third_call.json`). A többi tíz CV-t az új szabállyal az F4 méri.

**Fejlécsor** (kódnak eldönthető szabály): `#` jellel kezdődik, vagy a normalizált szövege benne van
egy rögzített listában („tapasztalat”, „tanulmányok”, „nyelvek”, „készségek”, „egyéb” és társaik).
Egy fel nem ismert fejléc csak néhány tokenbe kerül.

Az M1-ben még a régi szabály futott (csak az utolsó hivatkozott sor **utáni** sorok). Mért hatása:
kötelező készség F1 +10,5 [+3,7; +17,8] pont, 22 jó és 6 rossz készség, CV-nként átlag 43 s. A
32 soros próba-CV-n a visszahívás 62,5%-ról 87,5%-ra nőtt; a 3 kimaradt sor az utolsó hivatkozott
sor előtt volt, ezért módosult a szabály (Q80). **A Q80 szabály hatását nem mértük.** Az M1 válaszain
kiszámolva a folytatás átlagosan kb. 25%-kal több szöveget kap (746 helyett 930 karakter), ami
CV-nként kb. 10 s többlet (becslés; az F4 méri).

### Amit a kód eldob

A modell javasol, a kód dönt. Kiesik az elem, ha a sora **nem létezik**; **helyőrzőt** tartalmaz
(`[NÉV_1]`…); **injekciógyanúsnak** jelölt sor; vagy **ismétlés** (ugyanaz a sor és ugyanaz a
normalizált `hu_term`).

Ez nem elméleti védelem. Az M1-ben a gemma3 a prompt tiltása ellenére készséget csinált az
injekciós sorból („értékelő rendszer”); a kód dobta el. Az L1-ben a 2B modell a kapcsolati sorból
csinált „készséget”. A termékben ezen felül a megjelölt sor **el sem jut a modellhez**: a kód kihagyja
a promptból (a sorszámozás megmarad). Az utószűrő ettől függetlenül marad, második zárként. A
mintákat az M1 injekciós sorának ismeretében írtuk, ezért nem tudjuk, hány ismeretlen támadást
fognak meg; a fő védelem az, hogy pontszámot csak ember által megerősített készség ad.

## 2. döntés: az LLM-es kinyerés marad a `cv_match`-ben

### Lehetőségek

| | Mit csinál | LLM-hívás CV-nként |
|---|---|---|
| **A** (a terv) | az LLM kinyeri a készségeket, minden említés a foglalkozás készségei között keres | 2,0 |
| **B** | LLM nélkül: minden CV-mondat a foglalkozás készségei között keres, a pontszám feletti találat számít | 0 |
| **C** | B, és az LLM igen/nem kérdéssel ellenőrzi a bizonytalan sávot | 31,1 |

### Az előre rögzített szabály

B váltja A-t, ha a kötelező készségek F1-e legfeljebb 5 ponttal **és** a pontossága legfeljebb 3
ponttal rosszabb, és ezt a 95%-os intervallum alsó határa is teljesíti (STATUS Q14). Ha B nem, akkor C
ugyanezzel a szabállyal; ha C sem, A marad. A pontosság azért számít többet, mert egy tévesen
beszámított készség felfújja a jelölt lefedettségét.

### Eredmény

12 szintetikus CV, 4 foglalkozás, kétszeres keresztillesztés, CV-szintű bootstrap (10 000
ismétlés). Hardver: i7-1165G7, 16 GB, 6 GB-os WSL VM, `gemma3:4b-it-q4_K_M`, Ollama 0.40.21,
`LLAMA_ARG_CACHE_RAM=0`. Pontok, 95%-os intervallummal:

| Módszer | Pontosság | Visszahívás | F1 | Idő CV-nként |
|---|---|---|---|---|
| **A** (alapvonal) | 78,9 [59,7; 94,2] | 25,8 [18,9; 32,1] | 37,1 [28,1; 44,7] | 122 s (75–231 s) |
| B | 54,6 [38,5; 70,7] | 71,4 [62,7; 80,2] | 57,4 [45,0; 69,8] | 0,16–0,29 s |
| C | 65,9 [53,7; 77,9] | 63,3 [52,4; 73,9] | 62,8 [52,7; 72,2] | 232 s (160–288 s) |

| Összevetés A-val | F1 (határ −5) | Pontosság (határ −3) | Ítélet |
|---|---|---|---|
| B | +20,3 [+4,0; +36,2] | **−24,3 [−40,6; −6,6]** | elvetve, **biztosan**: a teljes intervallum a határ alatt van |
| C | +25,7 [+11,5; +39,0] | **−13,0 [−28,3; +5,6]** | elvetve, **óvatosságból**: az intervallum átfedi a határt, tehát nem bizonyított, hogy C rosszabb |

**Döntés: A marad.** A 19 mérlegelési címkét megfordítva (STATUS Q68) a döntés és a sorrend ugyanaz;
C ilyenkor elveszti az előnyét B-vel szemben (F1 56,9 és 56,8).

### Miért ilyen gyenge az A visszahívása, és mit jelent ez

A a szabály szerint csak a pontosságával nyer, és az is kevés találaton áll: CV-nként 1–5 készség,
összesen 39. A meglévő kötelező készségek háromnegyedét **nem** találja meg önállóan. A fő ok nem a kinyerés,
hanem a küszöb: a katalóguson illesztett 0,851 a 265 említésből 171-et eldobott, és ebből 93-nál az
első találat helyes lett volna.

*Utólagos elemzés, nem része a döntésnek:* ha A is illesztett küszöböt kap, F1-e 55,3-ra nő, és a C
hátránya pontosságban −2,4 [−14,5; +10,6] pontra csökken. A szabály szerint akkor is A marad, de a
különbség nagy része tehát a küszöbből jött.

Ezért a termék **nem önállóan ítél**: az A kimenete egy **megerősítési lista**, amelyet ember néz át.
Megerősítés előtt a lefedettség közel nulla (265 említésből 3 pontos címkeegyezés), ezért addig a
felület nem számol lefedettséget, és nem rangsorol (DESIGN 11.3).

**A pontos egyezéshez a sornak is meg kell neveznie a készséget** (STATUS Q105, Q110). A kifejezést a modell írja, tehát egy
rossz sorhoz írt, de létező ESCO-címke ember nélkül megerősítené a készséget. Ezért a kód a kifejezést a hivatkozott
sorban is megkeresi: egy- és kétszavas kifejezésnél minden szava, hosszabbnál legalább a szavai fele, a szó első kétharmada szerint,
legyen benne. Ha nincs, az az egy készség megerősítésre vár. Az első változat (Q105) rövid kifejezésnél is beérte a szavak
felével, így a „Microsoft Office használat” sor megerősíthette volna a „Microsoft Excel”-t; ezt a Q110 zárta le.
A legfeljebb kétbetűs szavak közül csak egy rövid lista (névelő, kötőszó, igekötő, rag) hagyható ki. A többi név (`C#`, `R`, `3D`,
`10`), és a kifejezés hosszától függetlenül kell (Q112): nélküle a „Java programozás” sor megerősítette a „C# programozás”-t.
Az ára: az M1 válaszain mind a 7 pontos egyezés (gemma3 3, qwen3 4) emberre vár, pedig mind helyes készség volt (az egyik
„bizonyíték” viszont egy munkahely címsora). A ragozott ige sem mindig egyezik: a „követtem” nem nevezi meg a „követése” szót.
Elveszett készség nincs, csak plusz kattintás.

## 3. döntés: a `cv_match` saját küszöbe, `tau_low` = 0,835

A Q50 a küszöböt CV-mondatokon, a foglalkozás készségeire szűrt keresésben újraillesztette: a két
félen 0,835 és 0,839. Ezeken a katalógus 0,851-es értéke a hasznos mondatok 41%-át dobná el, az újak
8–13%-át. A termék az alacsonyabbat használja (STATUS Q78), mert itt a tévesen felkínált sor csak egy
kattintás, az eldobott viszont láthatatlan hiba.

Mit ad (az M1 12 CV-jén, *utólag* számolva, hibátlan átnézőt feltételezve):

| Küszöb | Felkínált lista visszahívása (kötelező) | Átnézendő kötelező sor CV-nként |
|---|---:|---:|
| 0,851 (katalógus) | 57,7% | 11,8 |
| **0,835** | **73,8%** | **16,2** |
| nincs küszöb | 85,3% | 19,6 |

Három dolgot ki kell mondani:

- Az érték **teljes mondatokra** illesztett, A viszont **rövid kifejezésekkel** keres, amelyeknek a
  koszinusza alacsonyabb. Új fejlesztői CV-ken kell majd újraillesztni; **ezen a 12 CV-n soha**,
  mert az eredményt már láttuk.
- Az újraillesztésnél a „nincs küszöb” is jelölt. A táblázat szerint CV-nként 3,4 további sorért
  még 11,5 pont visszahívást adna.
- A 0,835-ös listából is hiányzik a meglévő kötelező készségek kb. negyede. Ezért a felhasználó
  **bármelyik** készséget megjelölheti megtaláltként, a CV sorának megadásával (DESIGN 11.3).

A `cv_skills` útvonal (nincs célfoglalkozás, a teljes katalógusban keres) a 0,851-nél marad.

## 4. döntés: a B módszer nem kerül az első változatba

B ingyen van (0,2 s CV-nként), és a hibáit az ember látná. Ha minden javaslata bekerülne a 0,835-ös
A-lista mellé, a lista visszahívása 73,8%-ról 88,5%-ra nőne, de a foglalkozások átlagosan 26,75
kötelező készségéből 22,1 várna megerősítésre, vagyis a lista alig szűrne (utólag számolva, az M1
adatain). Az F4 ablációként méri, mint a megerősítési lista második forrását (STATUS Q79), ha
marad rá idő (STATUS Q93).

## 5. döntés: a bemutató CV-k kinyerése gyorsítótárból jön

A mért költség CV-nként kb. 2 perc, és ugyanaz a hívás kétszer nem ad azonos szöveget. Ezért
(STATUS Q82):

- a telepítés utolsó lépése **egyszer** kinyeri a szintetikus CV-k készségeit;
- a kulcs: a modellnek küldött **maszkolt CV-szöveg** SHA-256-ja + a prompt verziója + a modell
  digestje. Így ugyanarra a szövegre mindig ugyanaz az eredmény jön;
- csak teljes eredmény kerül be, hiba soha; a félbemaradt (`partial`) sem, hogy egy átmeneti hiba ne maradjon meg (STATUS Q102);
- a feltöltött CV-k bejegyzése a munkamenethez tartozik, és vele törlődik (DESIGN 14.1);
- a terheléses teszt gyorsítótár nélkül is mér (DESIGN 16.1).

## Következmények

- **Költség:** CV-nként 2 LLM-hívás és kb. 2 perc; három új CV kb. 6 perc. Ez a rendszer fő szűk
  keresztmetszete (DESIGN 9).
- **Ha csak a folytató hívás hibázik**, az első válasz megmarad, és a felület jelzi, hogy a CV egy
  része feldolgozatlan. Ha az első, a jelölt „nem értékelhető”, nem 0%.
- **A készség „nem található” állapota nem jelenti azt, hogy a jelölt nem tudja.** A szöveg: „nem
  találtam rá bizonyítékot a CV-ben” (STATUS Q69), és interjúkérdés jár hozzá.
- A modell cseréjekor (például a qwen3-instructra) A számai nem vihetők át; a kinyerést újra kell
  mérni.
- B és C kódja a spike-ban marad, a termékbe nem kerül.

## Az eredmény korlátai

- **Egy futás CV-nként** (STATUS Q81). Az A kimenete azonos bemenetre is változik, és ez a szórás
  **nincs benne** az intervallumokban, tehát azok A-ra túl szűkek. Az ismétléseket az F4 méri.
- 12 szintetikus CV, 4 foglalkozás. A CV-ket, a címkéket és a C promptját egy szerző írta. A második,
  vak címkézéssel az egyezés a teljes CV-ken κ = 0,47 [0,28; 0,63], azaz közepes; 15 címke változott
  az egyeztetésben.
- A C promptja kimondja a címkézés szabályait, A-é nem. Ez C-nek kedvez, mégsem nyert.
- A B és a C száma csak a `labels_desc` dokumentumokra igaz: csak címkékkel a B visszahívása 14,3
  ponttal kisebb (STATUS Q21).
- Az M1 12 CV-je **fejlesztői készlet**: sem az F4 értékelésbe, sem tesztfixture-be, sem a bemutató
  CV-k közé nem kerülhet.

## Mérés

M1 (`spikes/reverse-matching/README.md`, „M1 part 2”; `results/m1_results.json`,
`exploratory.json`; a `check_results.py` 502 ellenőrzése hibátlan). A 3. és 4. döntés visszahívás- és
sorszámait a `results/a_normalised.json`, `b_scores.json` és `gold.json` fájlokból számoltuk.
