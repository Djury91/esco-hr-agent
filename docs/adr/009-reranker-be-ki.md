# ADR-009: Reranker be- vagy kikapcsolása, és melyik

- **Állapot:** Javasolt – mérésre vár (R1; `spikes/README.md`)
- **Dátum:** 2026-12-11
- **Kapcsolódik:** DESIGN 6. fejezet, ADR-006, ADR-008

## Kontextus

A cross-encoder újrarangsorolás javíthatja a top-1 pontosságot, és jobban kalibrált pontszámot ad
a determinisztikus minősítéshez (ADR-006). Ára CPU-n párok száma × modellméret: foglalkozásnál
kérésenként ~30 pár, készségnél CV-nként ~150 pár.

## Lehetőségek

| Modell | Paraméter | Licenc | Kiszolgálás | Várható költség |
|---|---:|---|---|---|
| nincs reranker | – | – | RRF-sorrend, normalizált pontszám | 0 |
| `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` | 118 M | Apache-2.0 | ONNX (fp32 471 MB, O4 235 MB) | ~25–40 pár/s → 30 pár ≈ 1 s |
| `BAAI/bge-reranker-v2-m3` | 568 M | Apache-2.0 | nincs hivatalos ONNX: torch vagy saját export | ~1,5–3 pár/s → 30 pár ≈ 10–20 s |

Kizárva: `jina-reranker-v2-base-multilingual` (CC BY-NC 4.0, nem kereskedelmi licenc),
`gte-multilingual-reranker-base` (`trust_remote_code` kell; csak tartalék).

## Javaslat és döntési szabály

Kiindulási javaslat: **mMiniLM, csak foglalkozás-keresésnél**; készségmódban kikapcsolva, amíg a
mérés mást nem mutat. Az R1 dönt: foglalkozásnál bekapcsoljuk, ha a hit@1 legalább 5 ponttal
javul legfeljebb 1,5 s kérésenkénti többletköltséggel; készségnél csak akkor, ha említésenként
≤ 0,1 s. Különben ki, és a `grade` a fúzionált pontszámon dolgozik, ugyanúgy illesztett
küszöbökkel.

## Következmények

- A reranker egy `Reranker` protokoll mögött van, a `HW_PROFILE` és környezeti változó
  kapcsolja; a `low` profilban mindig ki.
- A minősítési küszöbök a reranker-beállítástól függenek: mindkét állapotra külön illesztjük és
  rögzítjük őket.
- A reranker be/ki ablációként az értékelésben is szerepel.

## Mérés

R1: az E1 legjobb hibrid listájának top-30 (foglalkozás) és top-10 (készség) újrarangsorolása;
hit@1 és MRR nyereség, késleltetés párokra és kérésre, küszöbillesztés fejlesztői halmazon.
