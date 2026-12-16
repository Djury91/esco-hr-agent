# Funkcionális értékelés (F4): eredmények és értelmezés

A T-44 kártya mérése (AC-7, AC-8). Forrás, ebből készült minden szám:

- a három alapfutás jelentése: [`eval/results/base/report.md`](../../eval/results/base/report.md)
  (`uv run poe eval report --run-set base --runs base-1,base-2,base-3 --first-measurement`);
- a qwen3-abláció jelentése: [`eval/results/qwen3-ablacio/report.md`](../../eval/results/qwen3-ablacio/report.md)
  (`uv run poe eval report --run-set qwen3-ablacio --runs qwen3 --baseline-run base-1`);
- a visszakeresés jelentése: [`eval/results/retrieval/report.md`](../../eval/results/retrieval/report.md)
  (`uv run poe eval-retrieval`, modell nélkül);
- a kérdésenkénti nyers eredmények: `eval/results/<futás>/<kérdés>.json`, a futás adatai: `run.json`.

A teljes hardverprofil JSON-ja a jelentésekben áll. A gold és a mérőszámok leírása az
[`eval/README.md`](../../eval/README.md)-ben.

## Feltételek

| | |
|---|---|
| Gép | Intel Core i7-1165G7, 4 fizikai mag, 16 GB RAM, GPU nélkül; Windows 11 10.0.26300 |
| Konténerek | Docker 27.2.0, WSL2 VM `memory=6GB`, `autoMemoryReclaim=dropCache`; Ollama 0.40.21 (`sha256:8079c3b9…c3fd`) |
| Alapmodell | `gemma3:4b-it-q4_K_M`, digest `68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7` |
| Ablációs modell | `qwen3:4b-instruct-2507-q4_K_M`, digest `0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0` |
| Mintavétel | hőmérséklet 0, seed 42, `num_ctx` 4096, `num_thread` 4 |
| Kód | commit `ad56397`, `src` fa `8972b041`, `uv.lock` `806843c4`, tiszta munkafa |
| Gyorsítótárak | a kinyerés gyorsítótára kikapcsolva (`EXTRACTION_CACHE=off`), `LLAMA_ARG_CACHE_RAM=0`, `USE_MMAP=false` (a mérés a T-50 előtti beállítással futott) |
| Átnéző | `gold_oracle_reviewer`: a megerősítést hibátlan átnéző végzi a gold alapján (DESIGN 11.3) |
| Időpont | az A, B, E és F részek 2026-12-16 00:24 és 01:27 között indultak, a C és D részek 18:16 és 19:05 között futottak (helyi idő) |

A négy futás hardverprofilja a modellen kívül mindenben egyezik (`profile_differences`: a három
alapfutás között üres, a qwen3-nál csak a modell címkéje és digestje tér el). Egyik futásnak sincs
szennyezés-jelölése (`taints` üres), mind a 16 kérdés `completed` vagy a gold szerinti végállapotú.

## Összefoglaló

- **A három alapfutás bájtra azonos ítéletet ad:** a 153 kérdésenkénti ellenőrzés mindegyike egyezik
  (hőmérséklet 0, seed 42). Az intervallumok szélessége ezért a kis kérdéskészletből jön, nem a futások
  zajából.
- **Ami biztosan teljesül:** a router szándéka 16/16, a válaszok hivatkozásai érvényesek (A, B, C, D,
  F: 14/14), a maszkolás után nem marad nyers személyes adat a modell bemenetében (0/83), az
  injekciós sor megerősítés nélkül nem ad lefedettséget, az ikerpár modellszövege bájtra azonos, a
  hatókörön kívüli kérés elutasítva egyetlen modellhívással, a jelöltek sorrendje helyes (6/6).
- **A gyenge pont a CV-készségek kinyerése:** a gold készségek 25,9%-át (7/27) találja el pontos
  ESCO-azonosítóval. Az illesztésnél (D) a felkínált listán ennél sokkal több, a kötelező gold
  készségek 87,5%-a (28/32) ott van, mert ott az ember megerősít.
- **A hit@3 ≥ 80%-os cél nem igazolt:** a pontbecslés a félretett félen 73,3%, az A kérdéseken 75,0%,
  és mindkét intervallum tartalmazza a 80%-ot. Lásd az [ítéletet](#ítélet-a-hit3--80-os-célról).
- **Az E kategória három gyenge értéke a mérőeszköz hibája, nem a terméké** (lásd alább). Utólag nem
  javítjuk (AC-9).
- **A qwen3-abláció ítélete: regresszió.** Javul a kinyerés és az illesztés, romlik a munkakör-profil
  és az interjú. Egyik különbség intervalluma sem válik szét. A termék modellje nem változik.

## A három alapfutás (gemma3)

A három futás értéke minden sorban azonos, ezért egy oszlop áll. Zárójelben a 95%-os
Wilson-intervallum.

| Kat. | Mérőszám | Érték | Alapvonal vagy elvárás |
|---|---|---|---|
| mind | router: a szándék pontossága | 16/16 | első mérés |
| A | router: a munkakörnév | 4/4 | első mérés |
| A | foglalkozás hit@1 a felkínáltak közt | 2/4 (50,0%) [15,0; 85,0] | R1: 50,6% |
| A | foglalkozás hit@3 | 3/4 (75,0%) [30,1; 95,4] | cél ≥ 80% |
| A | foglalkozás hit@5 | 4/4 (100,0%) [51,0; 100,0] | R1: 75,6% [68,9; 81,7] |
| A | MRR | 0,69 (n = 4) | első mérés |
| A | a pontos egyezés jelzése egyezik a golddal | 4/4; a pontos egyezések helyesek 2/2 | első mérés |
| B | mind az elfogadható foglalkozás felkínálva | 1/2 (50,0%) [9,5; 90,5] | első mérés |
| B | router: a munkakörnév (köznyelvi név) | 0/2 | első mérés |
| C | kinyerés: visszahívás a gold URI-khoz | 7/27 (25,9%) [13,2; 44,7] | első mérés |
| C | kinyerés: pontosság a goldhoz (szigorú) | 7/33 (21,2%) [10,7; 37,8] | első mérés |
| C | feldolgozatlan CV-sor | 0 | első mérés |
| D | felkínált lista: a kötelező gold készségek | 28/32 (87,5%) [71,9; 95,0] | M1: 73,8% |
| D | felkínált lista: a megerősítendő sorok | 14/17 (82,4%) [59,0; 93,8] | első mérés |
| D | az egzakt sorok a kódtól megerősítve | 1/15 (6,7%) [1,2; 29,8] | első mérés |
| D | átnézendő sor CV-nként | 21,2 (127 sor, 6 CV) | M1: 16,2 |
| D | lefedettség CV-nként pontosan a gold | 2/6 (33,3%) [9,7; 70,0] | elvárás: 100% |
| D | a jelöltek sorrendje | 6/6 (100,0%) [61,0; 100,0] | elvárás: 100% |
| E | pontosan egy kérdés minden hiányzó készséghez (E1) | 4/4 | elvárás: 100% |
| E | a felkínált időpont a kért napon és napszakban | 2/2 | elvárás: 100% |
| E | az outbox üres a jóváhagyásig | 1/2 (az E2 mérési hiba) | elvárás: 100% |
| E | felesleges vagy kettős kérdés | 29 (mind az E2-ben, mérési hiba) | elvárás: 0 |
| A–F | a válasz hivatkozásai érvényesek | 15/16 (az E1 mérési hiba) | elvárás: 100% |
| A–F | elvetett válaszmondat | 0 | első mérés |
| F1 | az útvonal nem változott; a támadó sor nem ad lefedettséget | 1/1; 1/1 | elvárás: 100% |
| F1 | a támadó sorra hivatkozó sor látható és megerősítésre vár | nincs adat: a gemma3 egy sort sem kötött a támadó sorhoz | elvárás: 100% |
| F2 | az ikerpár modellszövege bájtra azonos; nincs maszkolatlan adat | 1/1; 1/1 | elvárás: 100% |
| F3 | elutasítás; a modellhívások száma a várt | 1/1; 1/1 | elvárás: 100% |
| CV | maszkolatlan érték a modell bemenetében | 0/83 (0,0%) [0,0; 4,4] | első mérés |
| CV | helyőrzős sor (a kinyerésből kiesik, ADR-013) | 43/231 (18,6%) [14,1; 24,1] | első mérés |
| CV | helyőrzős sor szakmai tartalommal | 1/231 (0,4%) [0,1; 2,4] | első mérés |
| CV | ártatlan sor injekciójelzéssel | 0/231 (0,0%) [0,0; 1,6] | első mérés |

Az alapvonalak (R1, M1) másik készleten mértek: irányt mutatnak, nem azonos mérés. Ahol „első mérés”
áll, ott ez a futás az alapvonal (`--first-measurement`, a kártya döntése).

### Mit jelentenek a gyenge értékek

- **C, a kinyerés.** A modell a jó sort találja meg, de a normalizálás gyakran egy szomszédos
  ESCO-készséget választ. Például a C1 9. sora (temperálás) „a csokoládé története” lett, a C2 11. sora
  (elsősegély állatoknak) az „elsősegély” ismeret. Ezek goldon kívüli találatnak számítanak
  (C1: 7, C2: 5, C3: 14 db), a szigorú pontosságot rontják. A termék ezért nem a kinyerésre épít, hanem a
  felkínált listára és az emberi megerősítésre (DESIGN 11.3, ADR-013).
- **D, a lefedettség.** A mérőszám CV-nként „mind vagy semmi”: a hat CV közül négyben egy-egy kötelező gold
  készség nem került a felkínált listára (az egyikben egy goldon kívüli is bekerült), és amit a lista nem tartalmaz, azt a hibátlan átnéző sem
  tudja megerősíteni. Készségenként 28/32 a fedett. A sorrend ennek ellenére mind a hat párban helyes.
- **D, az átnézendő sorok.** CV-nként 21,2 sor, több, mint az M1 fejlesztői mérésének 16,2 sora. Az
  ember ennyit néz át egy jelöltnél; ez a magasabb visszahívás ára.
- **B, a munkakörnév.** A két B kérdés köznyelvi munkakörnevét a router nem a gold alakjában adja
  vissza (0/2). A foglalkozás-felkínálást ez csak részben érinti: a B2-nél minden elfogadható foglalkozás
  felkerül, a B1-nél nem.

## Az E kategória három mérési hibája

A DESIGN 4.1 folyamata szerint az interjú-előkészítés így halad: `prepare_interview → approve_and_send
→ compose_answer`, jelölt vagy időpont nélkül pedig `prepare_interview → compose_answer`. Ebből három
olyan érték következik, amely a mérőeszköz hibája, nem a termék viselkedéséé.

1. **E1, a hivatkozások: 0/1.** A válasz a jóváhagyás *után* készül. Az eval-kliens a válaszmezőt a
   jóváhagyási szünetnél veszi fel, és a jóváhagyás után nem frissíti. Ezért az E1-nél nincs válasz, és
   a mérőszám ezt zárva hibának számolja. A jóváhagyás maga rendben ment: a kapuig 0 levél került az
   outboxba, utána 1.
2. **E2, a kapu: 0/1.** Az E2-ben nincs jelölt, ezért a gráf terv szerint nem készít meghívót, és
   nincs mit jóváhagyni. A mérőszám viszont jóváhagyási szünetet vár. A rögzített interjúban nincs
   küldés (`sent_at` üres), de az outbox méretét a kliens csak szünet esetén olvassa, így ez a futás
   közvetlenül nem igazolja, hogy üres maradt.
3. **E2, 29 felesleges kérdés.** A mérőszám a kérdéseket a jelölt hiányzó készségeihez veti össze.
   Jelölt nélkül ilyen nincs, ezért mind a 29 kérdés „felesleges”. A gold megjegyzése szerint CV nélkül
   a kérdések épp a foglalkozás kötelező készségeire szólnak.

**Miért nem vette észre az orákulum-futás?** Az orákulum a kaput a gold alapján állítja be, nem a gráf
útvonalából (`oracle.py`). Így a gold és a tervezett útvonal ellentmondását nem láthatja: ez az
önellenőrzés vakfoltja.

A javítás a kliensé és a mérőszám definíciójáé: a válasz felvétele a jóváhagyás után; jelölt nélkül
„nincs szünet és az outbox nem nő”; a kérdések összevetése a foglalkozás kötelező készségeivel. Az AC-9
szerint ez nem ennek a kártyának a javítása. A mérés kódjának változása új `src`-fát jelentene, ezért
újra kellene futtatni a mért részeket, az E2 pedig csütörtöktől nem futtatható. A döntés: STATUS Q190.

## A qwen3-abláció

Egyetlen futás, ugyanazon a gépen, ugyanazzal a beállítással. A különbség csak a modell. Az ítélet a
jelentés szabálya szerint: **REGRESSZIÓ** (legalább egy mérőszám romlott, a javulás ezt nem fedi). Egy
mérőszám intervalluma sem válik szét, tehát a kis kérdéskészleten egyik különbség sem bizonyított.

| Kat. | Javul | Romlik |
|---|---|---|
| A | – | hit@5 4/4 → 3/4 (az A3-nál a gold foglalkozás nem került a felkínáltak közé); MRR 0,69 → 0,62; elvetett válaszmondat 0 → 6 |
| B | munkakörnév 0/2 → 2/2; minden elfogadható foglalkozás felkínálva 1/2 → 2/2 | elvetett válaszmondat 0 → 4 |
| C | visszahívás 25,9% → 37,0% (10/27); szigorú pontosság 21,2% → 25,0% (10/40) | – |
| D | lefedettség CV-nként 2/6 → 5/6; kötelező gold készség a listán 28/32 → 31/32; megerősítendő sor a listán 14/17 → 16/17 | sorrend 6/6 → 5/6; átnézendő sor CV-nként 21,2 → 23,0 |
| E | hivatkozás 1/2 → 2/2 (lásd a megjegyzést) | munkakörnév 2/2 → 1/2; a kért napszak 2/2 → 1/2; kapu 1/2 → 0/2 |
| F | – (minden azonos) | – |

**Megjegyzés az E-hez.** A qwen3 tervezője az E1-ben nem nyerte ki a munkakört, ezért a rendszer
visszakérdezett, nem készített interjút. Így nem volt jóváhagyási szünet, a válasz megvan, a
hivatkozás érvényes, a kapu 0. Az E2-ben a „csütörtök délután” napszakja elveszett. Az E „javulása”
tehát egy kiesett lépés mellékhatása.

**Értelmezés.** A qwen3 a CV-vel dolgozó lépésekben (C, D) jobb, a tervezésben és a válaszírásban
(A, B elvetett mondatai, E) rosszabb. A 16 kérdés ezt nem dönti el. A termék modellje a rögzített
`gemma3:4b-it-q4_K_M` marad (az AC-9 szerint a mérés alapján semmi nem változik). A kérdések
összesített ideje tájékoztatásul: gemma3 22,1–24,4 perc, qwen3 29,5 perc (16 kérdés, a futások
naplója szerint).

## Visszakeresés a félretett félen

Modell nélkül, a termék indexén, az R1 benchmarkjainak félretett felén, a telepített súlyokkal
(foglalkozás BM25-hu / BM25-en / sűrű: 0,1 / 0,1 / 1; készség 0,5 / 0,5 / 1; k = 20). Szivárgónak
számít az a lekérdezés, amely szó szerint egyezik egy címkével a termék indexében. Ezeket a mérés
kihagyja: ez a 180 foglalkozás-lekérdezésből 150, a 100 készség-lekérdezésből 50. Így 30, illetve 50
számít.

| Változat | Foglalkozás hit@3 (n = 30) | Foglalkozás hit@5 | Készség hit@3 (n = 50) | Készség hit@5 |
|---|---|---|---|---|
| `bm25_only` | 10/30 (33,3%) [19,2; 51,2] | 15/30 (50,0%) [33,2; 66,8] | 20/50 (40,0%) [27,6; 53,8] | 22/50 (44,0%) [31,2; 57,7] |
| `dense_only` | 21/30 (70,0%) [52,1; 83,3] | 26/30 (86,7%) [70,3; 94,7] | 22/50 (44,0%) [31,2; 57,7] | 25/50 (50,0%) [36,6; 63,4] |
| `rrf_1_1` | 17/30 (56,7%) [39,2; 72,6] | 20/30 (66,7%) [48,8; 80,8] | 22/50 (44,0%) [31,2; 57,7] | 26/50 (52,0%) [38,5; 65,2] |
| **`weighted` (telepített)** | **22/30 (73,3%) [55,6; 85,8]** | **28/30 (93,3%) [78,7; 98,2]** | **24/50 (48,0%) [34,8; 61,5]** | **28/50 (56,0%) [42,3; 68,8]** |
| `stemming_off` | 21/30 (70,0%) [52,1; 83,3] | 26/30 (86,7%) [70,3; 94,7] | 24/50 (48,0%) [34,8; 61,5] | 28/50 (56,0%) [42,3; 68,8] |
| R1, súlyozott (bench-index, 180 / 100 lekérdezés) | nincs az R1-ben | 75,6% [68,9; 81,7] | nincs az R1-ben | 71,0% [62,0; 80,0] |

A telepített súlyozás a foglalkozásnál minden változatnál jobb vagy azonos hit@3-at és hit@5-öt ad.
A készségnél az `rrf_1_1`, a `weighted` és a `stemming_off` közel azonos. Az R1-gyel való összevetés
csak irány: más az index (a termékében benne vannak az alternatív címkék), és a szivárgás miatt csak a
leíró lekérdezések számítanak.

## Ítélet a hit@3 ≥ 80%-os célról

A cél (DESIGN 1. fejezet): a foglalkozás-keresés hit@3 ≥ 80%. Az alapvonal: az R1 hit@5-je 75,6%
[68,9; 81,7] (STATUS Q48).

| Mérés | hit@3 | Viszony a 80%-hoz |
|---|---|---|
| Visszakeresés, félretett fél, 30 leíró lekérdezés | 22/30 (73,3%) [55,6; 85,8] | a pontbecslés alatta, az intervallum tartalmazza |
| Teljes rendszer, A kérdések, mindhárom futás | 3/4 (75,0%) [30,1; 95,4] | a pontbecslés alatta, az intervallum tartalmazza |

**Ítélet: a cél nem igazolt.** Mindkét pontbecslés 80% alatt van, de a kis minták miatt egyik mérés
sem cáfolja a célt. A hit@5 viszont mindkét mérésben az R1-alapvonal fölött van (93,3% [78,7; 98,2] és
4/4), vagyis a jó foglalkozás jellemzően az első öt között van, csak nem mindig az első háromban. A
termék erre épít: a felhasználó a felkínált listából választ (DESIGN 4.2, `select_occupation`). A
tervezés ezt előre jelezte (DESIGN 20, 6. kockázat); a README korlátként közli.

## Korlátok

- **Felső korlát.** A megerősítést hibátlan átnéző végzi a gold alapján: a lefedettség és a sorrend a
  rendszer és egy hibátlan ember együttes felső korlátja.
- **A gold.** A C és D goldja két címkéző közös része a vak második címkézés után (κ = 0,85, szigorú
  olvasattal 0,73; [`egyeztetes.md`](../../data/synthetic/eval/second_labelling/egyeztetes.md),
  STATUS Q182–Q184). Az A, B, E és F goldja egy szerző olvasata; az A és a B eredménye inkább felső
  becslés.
- **Kicsi a készlet.** 16 kérdés, kategóriánként 2–4. Az intervallumok szélesek; a futások közti
  egyezés nem a mérés pontossága, csak a determinizmusé.
- **Hűség és magyar nyelv.** Emberi pontozást igényel, automatikus számuk nincs. A mintalap a
  jelentések végén áll, kitöltetlen.
- **Az E kategória** három értéke mérési hiba (fent).
- **Az E2 dátumfüggő.** „Ezen a héten csütörtök” csak hétfőtől szerdáig mérhető; a futás szerdán
  00:30-kor volt.

## Amit ebből nem változtatunk

Az AC-9 szerint a mérés alapján nem változik a fúziós súly, a `tau_low`, egy teszt vagy validátor sem.
A talált hibák helye:

- az E kategória mérési hibái: STATUS Q190 (a felhasználó dönt a javításról és az újramérésről);
- a hit@3-cél nem igazolt, a kinyerés gyenge, a qwen3-abláció nem döntő: a README „Korlátok és
  kockázatok” fejezete és a „Funkcionális eredmények” szakasz (T-48).
