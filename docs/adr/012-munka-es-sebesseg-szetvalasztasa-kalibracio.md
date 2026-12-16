# ADR-012: Gépfüggetlen munka-mérőszámok, kalibráció és hardverprofil

- **Állapot:** Elfogadva, 2026-12-13: az első kalibrációs értékek és a referenciaprofil mérve (L2,
  M1; STATUS Q56, Q72–Q77)
- **Dátum:** 2026-12-11 (a mért értékek: 2026-12-13)
- **Kapcsolódik:** DESIGN 8.2, 9., 12. és 16. fejezet, ADR-007, ADR-013, `load-testing` skill; mérés:
  [`spikes/llm-speed/`](../../spikes/llm-speed/README.md) (L2),
  [`spikes/reverse-matching/`](../../spikes/reverse-matching/README.md) (M1, „Infrastructure
  findings”)

## Kontextus

A késleltetés CPU-n a géptől erősen függ. Egy bíráló más géppel más számokat kap; a feladat
mégis reprodukálható teljesítményelemzést és szűk keresztmetszet-azonosítást vár. Az M1 ezen felül
megmutatta, hogy egy 16 GB-os Windows-gépen a **memória beállítása** dönti el, hogy egy
felügyelet nélküli modellfutás egyáltalán végigmegy-e.

## Lehetőségek

| Lehetőség | Hátrány |
|---|---|
| Csak a referenciagép számait közöljük | más gépen nem értelmezhető, nem ellenőrizhető |
| Csak mock-futás | nem mutatja a valódi szűk keresztmetszetet |
| **Munka és sebesség szétválasztása + kalibráció + rögzített hardverprofil** | több mérési kód |

## Döntés

### Mérési modell

- **Munka** (gépfüggetlen): LLM-hívások, prompt- és kimeneti tokenek, beágyazások kérésenként és
  útvonalanként, a nyomkövetésből.
- **Sebesség** (gépfüggő): a `calibrate` parancs méri (prefill és decode token/s, beágyazás doc/s)
  az L2 protokolljával.
- **Előrejelzés:** `T ≈ Σ (prompt/prefill + output/decode + betöltés) + beágyazás/sebesség +
  T_mock`; a jelentés a becslést és a mérést egymás mellett közli. (Az eredeti képletben volt egy
  reranker-tag is; reranker nincs, ADR-009.)
- **Hardverprofil** minden futással: CPU, magok, RAM, AVX-jelzők, WSL-memóriakorlát, lapozófájl,
  Docker- és Ollama-verzió, modellcímke és digest, kvantálás, `num_ctx`, `num_thread`,
  párhuzamosság, `LLAMA_ARG_CACHE_RAM`, `use_mmap`, commit SHA.

### Első kalibrációs értékek

Referenciagép (i7-1165G7, 4 mag / 8 szál, 16 GB), `gemma3:4b-it-q4_K_M`, Ollama 0.40.21 Dockerben,
`num_thread` 4, `num_ctx` 4096:

| Mennyiség | Érték | Forrás |
|---|---:|---|
| Prefill | 36 token/s | L2, medián (256–2 100 tokenes promptok) |
| Decode | 8,8 token/s | L2, medián |
| Hideg / meleg betöltés | 13,8 s / 8,8 s | L2 |
| Lekérdezés-beágyazás, p50 / p95 | 9,5 / 15,9 ms | E1, 4 szál, Docker nélkül |
| Alternatíva: qwen3-instruct, prefill / decode | 40 / 11,0 token/s | L2 |

A képlet pontossága: az M1 első kinyerési hívásaira (átlag 1 232 prompt- és 463 kimeneti token)
86,8 s-ot ad, a mért átlag 79,6 s, vagyis 9%-kal felülbecsül. Az M1-ben a prefill 46–55 token/s
volt, gyorsabb az L2 értékénél; a képletben az óvatosabb L2-t használjuk.

### Ollama-beállítások a `default` profilban

| Beállítás | Érték | Miért |
|---|---|---|
| `num_thread` | 4 | 8 szál a prefillt 4%-kal gyorsítja, a decode-ot 10%-kal lassítja (L2, gemma3) |
| `OLLAMA_NUM_PARALLEL` | 1 | két szál együtt csak 16%-kal ad több decode-ot, és közben minden kérés lassabb (L2) |
| `OLLAMA_MAX_LOADED_MODELS` | 1 | két modell nem fér el |
| `OLLAMA_KEEP_ALIVE` | −1 | a hideg betöltés 14 s |
| `LLAMA_ARG_CACHE_RAM` | 0 | alapból 8 192 MiB-ig nő; 16 prompt után 5 168 MiB volt, és a futás leállt (M1; STATUS Q72, Q73) |
| Bemelegítés | egy rövid hívás induláskor | a `/ready` csak utána igaz |

**A kikapcsolt prompt-gyorsítótár ára:** az állandó promptrészt minden hívás újra feldolgozza. Az L2
(még bekapcsolt gyorsítótárral) 47%-kal rövidebb prefillt mért közös, 800 tokenes előtagnál
(29,9 s → 15,9 s); ez a nyereség most elvész.

### Hívásonkénti időkorlát

`időkorlát = 2 × (prompt_tokenek / prefill + num_predict / decode)`, 10 s-ra felkerekítve, legalább
30 s. A kettes szorzó a mérésekből jön: az L1 leglassabb gemma3-hívása a prefillben 1,5-szer, a
decode-ban 1,8-szor volt lassabb a kalibrált értéknél. A korlát a kliens saját sorában való
várakozást nem számolja bele (DESIGN 8.2). Az értékek hívásfajtánként a DESIGN 8.1 táblázatában
vannak: 40 s (újrafogalmazás) és 220 s (CV-kinyerés) között.

### Referenciaprofil: a gép beállítása

| Beállítás | Érték | Miért (M1, STATUS Q74–Q77) |
|---|---|---|
| `.wslconfig` → `memory` | 6 GB | 10 GB-os kerettel a VM 7,5 GB-ra nőtt, és a Windowsnak 0,4–0,5 GB szabad memória maradt; 8 GB-tal 1,4–2,4 GB |
| `.wslconfig` → `autoMemoryReclaim` | `dropCache` | CPU-n az Ollama kikapcsolja az mmap-et: a modell egyszer a folyamat memóriájában, egyszer a lapgyorsítótárban van |
| Windows lapozófájl | kezdő 8 192 MB, legnagyobb 16 384 MB | **a lefoglalt memória (commit) a szűk korlát, nem a szabad RAM**: 18,67 GB-os korlátnál a modell betöltése 96,8%-ra vitte; 23,70 GB-osnál a 437 hívásos futás 61–67% között maradt |
| Más nehéz program | ne fusson | a fenti számok csak így érvényesek |

Ezzel a beállítással az M1 437 egymás utáni hívása 2,5–5,4 GB szabad RAM mellett hiba nélkül
lefutott, a konténer 3,8–4,1 GiB-on maradt. **Ebben a VM-ben csak az Ollama futott.** A teljes
termék (Ollama + Qdrant + API + UI) memóriaigényét még nem mértük; a becslés és a tartalékterv a
DESIGN 12.2-ben van.

### Két nyitott kapcsoló, előre rögzített szabállyal

Az F4 terheléses teszt mindkettőt ugyanazon a 10 kérésen méri (DESIGN 16.1):

- **`LLAMA_ARG_CACHE_RAM=1024`** (STATUS Q73). Átállunk rá, ha a kérések átlagos ideje legalább
  15%-kal csökken, és a Windows szabad memóriája 1,5 GB felett, a commit 90% alatt marad.
- **`use_mmap: true`** (STATUS Q76). Átállunk rá, ha a decode legfeljebb 5%-kal lassul, és a
  konténer memóriája legalább 1 GB-tal kisebb.

Pontosítás (2026-12-15, STATUS Q159): a küszöbök nem változnak, csak az alapvonal. A T6-ot és a
T7-et nem a T3-hoz, hanem a két szomszédos kontrollhoz (K1 a T6 előtt, K2 a T7 után, a T3
beállításaival és ugyanazon a 10 kérésen) mérjük, mert a gép sebessége futásról futásra változik:
a T-47 éjszakáján a T3 első 10 kérése 29%-kal lassabb volt a két, egymással 1%-on belül egyező
kontrollnál. Az idő a két kontroll átlaga, a decode a kettőé együtt; a memória-megtakarításnak
mindkét kontrollhoz képest teljesülnie kell (a kisebb kontroll-csúcshoz mérve). Kontroll nélkül
nincs döntés.

### Profilok

`HW_PROFILE=low|default|high` alapértékeket ad (DESIGN 12.3). Mért csak a `default`. A `low`
profilhoz nincs ajánlott modell (ADR-007), a GPU-s compose-kiegészítést nem teszteltük.

## Következmények

- Egy másik gépen a `calibrate` után a várható késleltetés kiszámolható, és a mért értékkel
  összevethető; a nagy eltérés maga is diagnózis (például sorban állás, memóriacsere).
- Az időkorlátok a kalibrált sebességből jönnek, ezért lassabb gépen maguktól nőnek.
- A mock háttér opcionálisan a kalibrált sebességekkel szimulál késleltetést; ezt a jelentés
  mindig szimulációként jelöli, nem mérésként.
- A README telepítési része leírja a `.wslconfig` és a lapozófájl beállítását, és azt, hogy enélkül
  egy 16 GB-os Windows-gépen a modellfutás leállhat. Linuxon és macOS-en ez a rész nem kell.
- Nagyobb VM csak mérés alapján: ha a termék nem fér el 6 GB-ban, előbb a `use_mmap`, utána a 7 GB
  jön (DESIGN 12.2).
  *Kiegészítés (2026-12-16, STATUS Q188, Q189, Q193):* mindkét lépés megtörtént. A referenciagép
  beállítása azóta `memory=7GB`; az ítélet a szigorú szabály szerint „Nem fér el” maradt
  (`docs/measurements/memory-first-start.md`).

## Mérés

L2 (2026-12-12): sebességek, szálak, párhuzamosság, betöltés, 10 GB-os VM-mel. M1 (2026-12-13): a
memória viselkedése 10, 8 és 6 GB-os VM-mel, kinyerés és 437 rövid hívás. A két mérés között a VM
mérete és a prompt-gyorsítótár változott, a modell, a kép és a hívások beállításai nem. Az F4
terheléses teszt ellenőrzi a képlet pontosságát útvonalanként.
