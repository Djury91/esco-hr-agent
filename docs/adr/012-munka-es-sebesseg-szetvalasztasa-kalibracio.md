# ADR-012: Gépfüggetlen munka-mérőszámok, kalibráció és hardverprofil

- **Állapot:** Elfogadva (a kalibrációs számokat az L2, E1, R1 adja)
- **Dátum:** 2026-12-11
- **Kapcsolódik:** DESIGN 12.3 és 16. fejezet, `load-testing` skill

## Kontextus

A késleltetés CPU-n a géptől erősen függ. Egy bíráló más géppel más számokat kap; a feladat
mégis reprodukálható teljesítményelemzést és szűk keresztmetszet-azonosítást vár.

## Lehetőségek

| Lehetőség | Hátrány |
|---|---|
| Csak a referenciagép számait közöljük | más gépen nem értelmezhető, nem ellenőrizhető |
| Csak mock-futás | nem mutatja a valódi szűk keresztmetszetet |
| **Munka és sebesség szétválasztása + kalibráció + rögzített hardverprofil** | több mérési kód |

## Döntés

- **Munka** (gépfüggetlen): LLM-hívások, prompt- és kimeneti tokenek, beágyazások,
  reranker-párok kérésenként és útvonalanként, a nyomkövetésből.
- **Sebesség** (gépfüggő): a `calibrate` parancs méri (prefill és decode token/s, beágyazás
  doc/s, reranker pár/s) az L2 protokolljával.
- **Előrejelzés:** `T ≈ Σ (prompt/prefill + output/decode + betöltés) + beágyazás/sebesség +
  párok/sebesség + T_mock`; a jelentés a becslést és a mérést egymás mellett közli.
- **Hardverprofil** minden futással: CPU, magok, RAM, AVX-jelzők, WSL-memóriakorlát, Docker- és
  Ollama-verzió, modellcímke és digest, kvantálás, `num_ctx`, `num_thread`, párhuzamosság,
  commit SHA.
- `HW_PROFILE=low|default|high` alapértékeket ad (DESIGN 12.3); a GPU-s compose-kiegészítést
  jelölten nem teszteltük.

## Következmények

- Egy másik gépen a `calibrate` után a várható késleltetés kiszámolható, és a mért értékkel
  összevethető; a nagy eltérés maga is diagnózis (például sorban állás, memóriacsere).
- A mock háttér opcionálisan a kalibrált sebességekkel szimulál késleltetést; ezt a jelentés
  mindig szimulációként jelöli, nem mérésként.

## Mérés

L2 adja az első kalibrációs értékeket; az F4 terheléses teszt ellenőrzi a képlet pontosságát
útvonalanként.
