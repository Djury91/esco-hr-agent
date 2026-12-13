# ADR-009: Reranker be- vagy kikapcsolása, és melyik

- **Állapot:** Elfogadva, 2026-12-12: **nincs reranker** egyik fajtánál sem (R1; STATUS Q35, Q36)
- **Dátum:** 2026-12-11 (a döntés: 2026-12-12)
- **Kapcsolódik:** DESIGN 6. fejezet, ADR-006, ADR-008, ADR-012; mérés:
  [`spikes/reranker/`](../../spikes/reranker/README.md)

## Kontextus

A cross-encoder újrarangsorolás javíthatja a top-1 pontosságot, és jobban kalibrált pontszámot
adhat a determinisztikus minősítéshez (ADR-006). Ára CPU-n párok száma × modellméret:
foglalkozásnál kérésenként ~30 pár, készségnél említésenként ~10 pár (CV-nként 10–25 említés; az M1 szerint átlag 22).

## Lehetőségek (R1 mérés)

Hardverprofil minden számhoz: Intel i7-1165G7 (4 mag / 8 szál, AVX-512 VNNI), 16 GB RAM,
Windows 11, **Docker és Ollama nélkül**, `onnxruntime` 1.32.0, 4 szál; a jelöltlista az R1-ben
illesztett e5-small fúzió top-30 (foglalkozás) / top-10 (készség) listája, „compact” dokumentum
(magyar név, angol név, magyar leírás). Alapvonal: a fúzionált sorrend reranker nélkül.

| Lehetőség | Licenc | Fájl | Késleltetés kérésenként (p50 / p95) | Nyereség (félretett fél, hit@1, 95% CI) |
|---|---|---|---|---|
| **nincs reranker** | – | – | 0 | alapvonal: foglalkozás hit@1 50,6%, készség 49,0% |
| `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` qint8, 8-as kötegek | Apache-2.0 | 118 MB | álláshirdetés, 30 pár: 0,75 / 0,93 s; CV-kifejezés, 10 pár: 0,14 / 0,21 s | foglalkozás −1,1 [−7,8; +6,1] pont; készség +1,0 [−8,0; +10,0] |
| ugyanez fp32 | Apache-2.0 | 471 MB | 1,44 / 1,66 s; 0,26 / 0,38 s | foglalkozás +1,1 [−5,6; +7,8]; készség +1,0 [−9,0; +11,0] |
| `BAAI/bge-reranker-v2-m3` (ONNX-konverzió) int8 / fp32 | Apache-2.0 | 571 MB / 2,3 GB | 8,92 / 15,23 s és 14,86 / 17,28 s; CV: 1,48 s és 3,29 s (n = 5) | nem pontoztuk: a késleltetésen már elbukik |

Kizárva: `jina-reranker-v2-base-multilingual` (CC BY-NC 4.0, nem kereskedelmi licenc),
`gte-multilingual-reranker-base` (`trust_remote_code` kell).

## Döntési szabály (előre rögzítve, `spikes/README.md`)

Foglalkozásnál bekapcsoljuk, ha a hit@1 legalább 5 ponttal javul legfeljebb 1,5 s kérésenkénti
többletköltséggel; készségnél csak akkor, ha említésenként ≤ 0,1 s. Az óvatos olvasat (STATUS
Q14) a nyereség konfidenciaintervallumának alsó határát is ≥ 5 pontnak, a p95-öt is ≤ 1,5 s-nak
kéri.

## Döntés

**Reranker nincs, sem foglalkozásnál, sem készségnél.** Reranker-modell nem kerül a
futtatókörnyezetbe és a képbe, `Reranker` protokoll és `rerank` csomópont nincs (STATUS Q35).
A mért okok:

1. **Az olcsó modell nem javít.** Az mMiniLM qint8 elég gyors foglalkozásnál (0,75 s p50 a 1,5 s
   korlát alatt), de a hit@1 nyereség −1,1 [−7,8; +6,1] pont, fp32-vel +1,1 [−5,6; +7,8]: messze
   az 5 pontos küszöb alatt. A fejlesztői félen +2,8 / +4,4 pont (CI átfedi a nullát), az
   álláshirdetéseken a két félen ellentétes előjelű; a CV-kifejezéseken mindkét félen ront
   (félretett `q_skill_cv`: −8,0 / −12,0 pont hit@1). Készségnél a 0,14 s p50 a 0,1 s-os korlát
   felett is van.
2. **Az erős modell túl lassú.** A bge-reranker-v2-m3 egy álláshirdetésre 8,9 s (int8) és 14,9 s
   (fp32) p50: a 1,5 s-os korlát **6–10-szorosa**, mielőtt a minősége számítana. Készségnél
   1,5 s / 3,3 s, a korlát 15–33-szorosa.
3. **A jelöltlista plafont szab.** A félretett félen a helyes válasz csak a foglalkozás-lekérdezések
   **86,1%-ában** van a top-30-ban, a készség-lekérdezések **77,0%-ában** a top-10-ben: egy
   hibátlan reranker hit@1-e sem lehetne ennél nagyobb. A hiányzó rész a visszakeresés hibája,
   nem a sorrendé.

Újranyitás csak rövid címke-illesztésre tanított rerankerrel, az R1 `rerank.py` mérőkeretével és
ugyanezzel a szabállyal.

## Következmények

- A RAG-algráf három csomópontú: `formulate_query` → `hybrid_retrieve` → `grade` (ADR-006). A
  `RagState` `reranked` mezője megszűnik.
- A `grade` nem kap reranker-pontszámot. Az R1 szerint a reranker-logit választotta volna szét a
  legjobban a jó és rossz találatokat, de ez kikapcsolt modellel nem elérhető; a minősítés a sűrű
  koszinuszon dolgozik (ADR-006).
- A `HW_PROFILE` nem kapcsol rerankert; a terv nem tartalmaz reranker-szálbeállítást.
- A kérésenkénti reranker-pár szám 0, így az ADR-012 képletének reranker-tagja nulla, a
  `calibrate` nem mér pár/s értéket.
- A képben nincs 0,1–2,3 GB-os reranker-fájl, az API-folyamatban nincs 0,46–1,50 GB-os
  reranker-RSS (R1, betöltés utáni RSS), és nincs további CPU-munka az LLM mellett (az R1 Ollama
  nélkül mért; az API-ban a reranker a 4 magon osztozna az LLM-mel).
- Az F4 ablációs listájáról a „reranker be/ki” lekerül: az ablációt az R1 elvégezte.

## Mérés

R1 (`spikes/reranker/README.md` 4. fejezet, `results.json` → `rerank`, `latency`, `adr009`):
fejlesztői és félretett fél (STATUS Q19), 180 foglalkozás- és 100 készség-lekérdezés a félretett
félen, hit@1, hit@5, MRR@10 páros bootstrap 95%-os intervallummal; késleltetés 20 (bge: 5)
félretett lekérdezésen csoportonként, 5 bemelegítés után. Korlát: egyszerzős álláshirdetés- és
CV-kifejezés-készlet (STATUS Q30), kis félretett csoportok (25–30 lekérdezés), CPU-versengés
nélkül.
