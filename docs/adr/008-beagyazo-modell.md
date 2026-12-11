# ADR-008: A többnyelvű beágyazó (embedding) modell

- **Állapot:** Javasolt – mérésre vár (E1; `spikes/README.md`)
- **Dátum:** 2026-12-11
- **Kapcsolódik:** DESIGN 6. és 10. fejezet, ADR-004

## Kontextus

A sűrű keresésnek magyar lekérdezést kell magyar és angol szövegű ESCO-dokumentumokhoz
illesztenie (S1: a magyar készség-szinonimák ritkák). A beágyazó CPU-n fut, és a teljes indexet
(16 978 dokumentum) is fel kell építenie; ez a bíráló gépén is megtörténik, ha nem adunk
előre számolt vektorokat. A torch-ot el akarjuk kerülni a képméret miatt.

## Lehetőségek (asztali kutatás; a költség nagyságrendi becslés)

| Modell | Paraméter | Dim. | Licenc | Kiszolgálás | Várható költség (referenciagép) |
|---|---:|---:|---|---|---|
| `intfloat/multilingual-e5-small` | 118 M | 384 | MIT | ONNX (fp32 470 MB, qint8 AVX-512-VNNI 118 MB), az API folyamatában | index ~5–15 perc, lekérdezés ~5–15 ms |
| `intfloat/multilingual-e5-base` | 278 M | 768 | MIT | ONNX (fp32 1,1 GB, qint8 279 MB) | index ~20–60 perc, lekérdezés ~20–50 ms |
| `BAAI/bge-m3` | 568 M | 1024 | MIT | Ollama `bge-m3` (F16, 1,2 GB) vagy ONNX | index ~1–3 óra, lekérdezés ~0,1–0,3 s |

## Javaslat és döntési szabály

Kiindulási javaslat: **`multilingual-e5-small`**, ONNX-szal, mert nagyságrenddel olcsóbb, és a
hibrid keresésben a BM25 fedezi a pontos szakkifejezéseket. Az E1 dönt: az a legkisebb modell
nyer, amelynek **hibrid** hit@5 értéke a legjobb hibridhez képest legfeljebb 3 ponttal marad el
mind a foglalkozás-, mind a készséghalmazon, és amelynek teljes indexe ≤ 15 perc alatt épül fel
a referenciagépen. Ha egyik sem épül fel időben, az előre számolt vektorokat a snapshottal együtt
adjuk.

## Következmények

- A beágyazó egy `Embedder` protokoll mögött van; a Qdrant-gyűjtemény neve tartalmazza a modell
  azonosítóját, így modellváltáskor nem keveredik két vektortér.
- Az e5-modellek `query:` / `passage:` előtagot várnak; ezt a protokoll kezeli, teszt ellenőrzi.
- A qint8 AVX-512-VNNI változat csak VNNI-s CPU-n gyors; a hordozható alapértelmezés az fp32, a
  qint8 profilfüggő optimalizáció, ha az E1 szerint nem ront a minőségen.

## Mérés

E1: Q-occ (300) és Q-skill (150) halmaz, hit@1, hit@5, MRR@10, index-építési sebesség,
lekérdezési késleltetés, memória; konfigurációk: BM25-változatok, sűrű modellenként, hibrid RRF.
