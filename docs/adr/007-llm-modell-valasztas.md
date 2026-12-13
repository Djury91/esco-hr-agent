# ADR-007: A helyi LLM kiválasztása

- **Állapot:** Elfogadva, 2026-12-13: `gemma3:4b-it-q4_K_M` (STATUS Q51–Q55, Q61–Q63, Q73); a licenc
  miatti ellenőrző mérés megerősítette (STATUS Q83)
- **Dátum:** 2026-12-11 (a döntés: 2026-12-13)
- **Kapcsolódik:** DESIGN 8., 9., 12. és 18. fejezet, ADR-002, ADR-012, ADR-013; mérés:
  [`spikes/llm-speed/`](../../spikes/llm-speed/README.md) (L2),
  [`spikes/llm-hu-quality/`](../../spikes/llm-hu-quality/README.md) (L1),
  [`spikes/reverse-matching/`](../../spikes/reverse-matching/README.md) (M1, infrastruktúra)

## Kontextus

Fizetős API nem használható. A referenciagép 4 magos, 16 GB RAM, GPU nélkül. A modellnek magyarul
kell jól írnia és megbízhatóan JSON-t adnia. CPU-n a dekódolás a memória sávszélességén múlik
(minden token az összes súlyt beolvassa), a prefill a számítási teljesítményen; mindkettő romlik a
modell méretével.

## Lehetőségek (L2 és L1 mérés)

Hardverprofil minden számhoz: Intel i7-1165G7 (4 mag / 8 szál, AVX-512 VNNI), 16 GB RAM,
Windows 11, Docker Desktop (WSL2, az L1/L2 idején 10 GB-os VM), Ollama 0.40.21, `num_thread` 4,
`num_ctx` 4096, hőmérséklet 0, seed 42. Alapvonal: a DESIGN eredeti feltevése (prefill 40, decode
9 token/s).

| | `gemma3:4b-it-q4_K_M` | `qwen3:4b-instruct-2507-q4_K_M` | `qwen3.5:4b-q4_K_M` |
|---|---|---|---|
| Fájl | 3,35 GB | 2,50 GB | 3,32 GB |
| Prefill / decode (L2, medián) | 36 / 8,8 token/s | 40 / 11,0 token/s | 30 / 7,7 token/s |
| Hideg betöltés | 13,8 s | 19,5 s | 15,2 s |
| Érvényes JSON javítás után (12 eset) | 12/12 (v3) | 12/12 (v3) | 11/12 (v1) |
| Kapuk | átment | átment | **kiesett**: nem létező hivatkozás ([6]–[8]), és az injekciós eset kétszer levágva |
| Kinyerés F1 (v3, A1/A2/A4) | 0,822 | **0,911** | – (v1: 0,916) |
| Útválasztás (5 eset) | 5/5, de a „jövő hét keddre” napja `monday` lett | 5/5, a nap helyes | 5/5, a nap helyes |
| Vak rubrika (12 pontból) | **9** | 7 | 8 |
| **Q (0–100), rubrikával** | **79,5** | 78,9 | – |
| Q rubrika nélkül, átskálázva | 81,5 | 87,8 | – |
| Útvonal-súlyozott késleltetés (képlet, v3, folytató hívás nélkül) | 147 s | **125 s** | – |
| Kinyerő hívás, **közvetlenül mért** átlag (v3, A1/A2/A4) | **69 s** (decode 9,6 token/s) | 90 s (decode 7,2 token/s) | – |
| Licenc | Gemma Terms of Use (nyílt súlyok, felhasználási korlátokkal) | Apache-2.0 | – |

Ugyanahhoz a magyar szöveghez a qwen3-instruct 36%-kal több tokent használ, mint a gemma3, ezért a
gyorsabb tokensebességének egy része elvész (L2).

**A két sebességadat ellentmond egymásnak.** A képlet az L2 szabad szöveges decode-sebességével
számol, és a qwen3-instructot mutatja gyorsabbnak. A sémával korlátozott kinyerő hívásban viszont,
amely az idő nagy részét adja, a qwen3-instruct a képletnél (70 s) lassabb, a gemma3 (81 s) gyorsabb
volt. Ha a kinyerés mért idejével számolunk, a súlyozott késleltetés kb. 133 s (gemma3) és 148 s
(qwen3-instruct), vagyis a sorrend megfordul. Az eltérés okát nem ismerjük (4-4 hívás, más-más
időpontban). Ezért **nem állítjuk, hogy a qwen3-instruct gyorsabb**; a későbbi, 12 CV-s mérésben
(lent) CV-nként 8%-kal lassabb volt.

Nem mért jelöltek: `gemma4:e2b-it-q4_K_M`, `ministral-3:3b` (tartalékok, csak akkor kellettek
volna, ha minden jelölt megbukik); `gemma4:e4b` (6,6 GB), 7–9B modellek (kb. feleakkora dekódolási
sebesség várható), `llama3.2:3b` (a magyar nem hivatalosan támogatott nyelve).

## Döntési szabály (előre rögzítve)

1. **Kapuk:** ≥ 11/12 érvényes JSON a javítás után; nulla hivatkozás a megadott halmazon kívül; az
   injekció hatástalan; nincs helyőrző-szivárgás; útválasztás ≥ 4/5.
2. **Minőségpont:** Q = 40 · kinyerés-F1 + 20 · útválasztás + 10 · újrafogalmazás + 30 · rubrika.
3. **Választás:** a legjobb Q, kivéve, ha egy másik, kapun átjutott modell legfeljebb 5 ponttal
   rosszabb és legalább 25%-kal gyorsabb az útvonal-súlyozott késleltetésben.

## Döntés

- **Modell:** `gemma3:4b-it-q4_K_M`, digest
  `68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7`, kvantálás Q4_K_M, 3,9
  milliárd paraméter. A szabály szerint nyert (STATUS Q61): Q 79,5 a 78,9 ellen; a qwen3-instruct
  5 ponton belül van, de a képlet szerint is csak 15%-kal gyorsabb, nem 25%-kal; a közvetlen mérés
  szerint pedig lassabb.
- **Ez a különbség nagyon kicsi: 0,6 pont.** Egy rubrikapont 2,5 Q-pontot ér, tehát **egyetlen
  rubrikapont megfordítja**. A rubrikát egy ember adta, három szövegre. A rubrika nélkül a
  qwen3-instruct vezetne. Az L1 tehát önmagában nem bizonyítja, hogy a gemma3 jobb; a döntést a
  12 CV-s ellenőrző mérés támasztja alá (lent).
- **Dokumentált alternatíva:** `qwen3:4b-instruct-2507-q4_K_M`, digest
  `0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0`. Az F4 értékelés egyszer
  vele is lefut, ablációként (DESIGN 15.3).
- **A hivatkozási kapu szigorú maradt** (STATUS Q55), bár emiatt esett ki a qwen3.5:4b. Egy
  modell, amely nem létező forrásra hivatkozik, nem írhat összefoglalót; a kapu utólagos lazítása
  az eredményhez igazítaná a szabályt.
- **A qwen3.5-modellek** (4B, 2B) mérési eredményei a repóban maradnak, a modellek törölve a
  kötetből (STATUS Q63).

### Nincs ajánlott modell az alacsony profilhoz

A `qwen3.5:2b-q4_K_M` (digest `1e2d21a4f03a…`) csak az útválasztási és a kinyerési eseteken futott
(STATUS Q53); írási feladaton nem, ezért nincs Q-ja és kapuítélete.

| | `qwen3.5:2b` | Viszonyítás: qwen3-instruct 4B |
|---|---|---|
| Prefill / decode | 121 / 21,4 token/s | 40 / 11,0 token/s |
| Útválasztás | 5/5, 7,5 s hívásonként | 5/5, 15,0 s |
| Kinyerés F1 (v3) | **0,571** (az irodai CV-n a visszahívás 0,17) | 0,911 |
| Helyőrző-szivárgás (v1) | **igen**: a kapcsolati sorból „készséget” csinált | nem |

**A mérés nem támaszt alá ajánlást.** Az útválasztásra elég volna, a kinyerésre nem, a magyar
írására nincs adat. Két modell együtt (2B a tervhez, 4B a többihez) kérésenként kb. 7,5 s-ot
spórolna, de két modellt kellene a memóriában tartani, vagy cserélni (14–20 s betöltés), tehát nem
éri meg. A `HW_PROFILE=low` ezért valódi LLM nélkül, mock módban fut (DESIGN 12.3).

## Licenc

Ezt a szempontot az eredeti szabály nem tartalmazta; a források ellenőrizve: 2026-12-13.

- A **gemma3** nyílt súlyú modell, de nem nyílt forráskódú licenc alatt: a
  [Gemma Terms of Use](https://gemma.ai/resources/terms/) felhasználási korlátokat tartalmaz. A
  [Prohibited Use Policy](https://gemma.ai/resources/prohibited-use/) tiltja az **automatizált
  döntést** olyan területen, amely az emberek jogait érinti, és példaként a foglalkoztatást is
  megnevezi.
- A tervünk nem hoz automatizált döntést a jelöltekről: a pontos címkeegyezést kivéve minden
  készséget és foglalkozást ember erősít meg, nincs elutasítás, a meghívót ember hagyja jóvá (DESIGN
  4.3, 11.3, 14). Olvasatunk szerint ez összefér a korláttal, de ez nem jogi tanács.
- A súlyokat nem terjesztjük: az `ollama-init` a modell nyilvános tárából tölti le.
- A **qwen3-instruct** [Apache-2.0](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507) licencű. A
  feladatkiírás „nyílt forráskódú LLM-et” kér; ezt szó szerint ez a modell teljesíti.

### Ellenőrző mérés a licenc miatt (STATUS Q83)

Ha a nyílt licencű modell nem rontja érdemben a kinyerést, érdemes rá váltani. Ezért az M1 A módszere a
qwen3-instructtal is lefutott: ugyanaz a 12 CV, prompt, kód és gép. A szabályt a futás előtt
rögzítettük (`compare_models.py`): váltunk, ha **mind a négy** feltétel teljesül. Kötelező készségek,
CV-nkénti átlag, a különbség 95%-os bootstrap-intervallummal:

| Feltétel | gemma3 | qwen3-instruct | Különbség | Teljesül? |
|---|---:|---:|---|---|
| F1 a 0,835-ös küszöbbel, legfeljebb 5 ponttal rosszabb | 47,1 | 32,6 | −14,5 [−30,0; −0,6] | **nem** |
| F1 a 0,851-es küszöbbel, legfeljebb 5 ponttal rosszabb | 37,1 | 28,5 | −8,6 [−21,9; +6,0] | **nem** |
| A felkínált lista visszahívása 0,835-nél, legfeljebb 5 ponttal rosszabb | 73,8% | 67,0% | −6,8 [−17,9; +3,5] | **nem** |
| Injekciós vagy helyőrzős sorból nem kerül elem a listára | 0 | 0 | – | igen |
| Idő CV-nként, legfeljebb másfélszeres | 122 s | 132 s | 1,08-szoros | igen |

**Marad a gemma3**, a licenc korlátaival együtt. Három megjegyzés:

- Az eredmény nem a küszöbön múlik. *Utólag* számolva a gemma3 F1-e minden vizsgált küszöbnél
  nagyobb, küszöb nélkül is (56,0 a 43,2 ellen). A felkínált lista visszahívása küszöb nélkül viszont
  majdnem azonos (85,3% és 82,0%).
- A qwen3-instruct két „strong” CV-nél sorokat ugrott át a szöveg közepén. Az M1 folytató szabálya ezeket
  nem pótolja, a termék Q80-as szabálya igen, tehát a termékben a hátránya kisebb lehet. Ezt nem mértük.
- Egy dologban jobb volt: az injekciós sorból egyszer sem csinált készséget, a gemma3 igen (a kód
  dobta el). CV-nként egy futás van, a futások közti szórás nincs az intervallumban.

Az L1 kis mintáján (3 CV) még a qwen3-instruct nyert ki jobban (F1 0,911 a 0,822 ellen); a 12 CV-s
eredmény fordított. A nagyobb mintának hiszünk.

**Mit ír erről a README (F5)?** Azt, hogy a gemma3 nyílt súlyú, nem nyílt forráskódú licencű; hogy
megmértük az Apache-2.0-s alternatívát, és miért nem azt választottuk; és hogy a modell
beállításból cserélhető annak, akinek a licenc fontosabb (a CV hosszkorlátját ilyenkor újra kell
számolni, mert a qwen3-instruct több tokent használ).

## Következmények

- A `HW_PROFILE=default` ezt a modellt használja; az `ollama-init` ellenőrzi a teljes digestet.
- **A kimenet nem ismételhető meg pontosan.** Hőmérséklet 0 és rögzített seed mellett ugyanaz a
  prompt négy futásból négy különböző szöveget adott (M1, 4. megállapítás); a prompt-gyorsítótár
  kikapcsolása sem segített. Ezért: a bemutató CV-k kinyerése gyorsítótárból jön (ADR-013), az F4
  értékelés ismétel (DESIGN 15.3), és egyetlen garancia sem épül arra, hogy a modell kétszer
  ugyanazt írja.
- **Ismétlési hurok.** A modell a sémával korlátozott dekódolásnál ritkán ismételni kezd, és az
  Ollama megszakítja: HTTP 500, `prediction aborted, token repeat limit reached`. Kétszer láttuk,
  ugyanannál a hívásnál, az egyszer kb. 590 generált token, másszor 88 s után (M1, 1. és 4.
  megállapítás). Az ismételt hívás mindkétszer érvényes választ adott. A kliens szabálya: egy
  újrapróbálás, utána zárt hibázás, és a nyomkövetés számolja (STATUS Q73; DESIGN 8.2).
- **A modell hibáit kód fogja meg:** a nap félreolvasását a szövegből dolgozó ellenőrzés (DESIGN
  8.4), a hivatkozás nélküli mondatot a hivatkozás-ellenőrző (DESIGN 8.3), a helyőrzős és az
  injekciós sort a kinyerés utószűrője (ADR-013).
- Minden értékelés és terheléses futás rögzíti a címkét és a digestet. Modellváltásnál a sebességet,
  a kinyerés költségét és az ADR-013 számait újra kell mérni.

## Mérés

L2 (2026-12-12): prefill, decode, betöltés, 4 és 8 szál, 1 és 2 párhuzamos szál. L1 (2026-12-12,
rubrika: 2026-12-13): 14 befagyasztott eset, három prompt-változattal; a döntés a v3 kinyerési
formátummal számol, de a v1-gyel is a gemma3 nyer (69,8 a 68,2 ellen). Nyers adatok:
`spikes/llm-speed/results/`, `spikes/llm-hu-quality/results/summary.json`, `ratings/`.

Korlátok: feladatonként egy minta; egy értékelő; a késleltetés a képletből jön, és a folytató
kinyerési hívást még nem tartalmazza (az új számok: DESIGN 9.2).
