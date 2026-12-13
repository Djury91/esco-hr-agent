# ADR-008: A többnyelvű beágyazó (embedding) modell

- **Állapot:** Elfogadva, 2026-12-12: `intfloat/multilingual-e5-small` fp32, `labels_desc`
  dokumentumok (E1, R1; STATUS Q21, Q26, Q27, Q28, Q29, Q33, Q36)
- **Dátum:** 2026-12-11 (a döntés: 2026-12-12)
- **Kapcsolódik:** DESIGN 6., 10., 12. és 18. fejezet, ADR-003, ADR-004, ADR-006; mérés:
  [`spikes/embedding-retrieval/`](../../spikes/embedding-retrieval/README.md) (E1),
  [`spikes/reranker/`](../../spikes/reranker/README.md) (R1, 3. fejezet)

## Kontextus

A sűrű keresésnek magyar lekérdezést kell magyar és angol szövegű ESCO-dokumentumokhoz
illesztenie (S1: a magyar készség-szinonimák ritkák). A beágyazó CPU-n fut, és a teljes indexet
(16 978 dokumentum) is fel kell építenie; ez a bíráló gépén is megtörténik, ha nem adunk
előre számolt vektorokat. A torch-ot el akarjuk kerülni a képméret miatt.

## Lehetőségek (E1 mérés)

Hardverprofil minden számhoz: Intel i7-1165G7 (4 mag / 8 szál, AVX-512 VNNI), 16 GB RAM
(15,7 GiB látható), Windows 11 Pro, **Docker nélkül**, hálózati tápon, Python 3.12.4,
`onnxruntime` 1.32.0 (`CPUExecutionProvider`); minden modell a hivatalos ONNX-exportjával. A
minőség `labels_desc` dokumentumokkal, a hibrid itt még a terv eredeti 1:1:1 RRF-je (k = 60).
Alapvonal: `bm25_hu` (Q-occ hit@5 38,3%, Q-skill 50,7%).

| Modell | Dim. | Licenc | Fájl | Sűrű hit@5 Q-occ / Q-skill | Index, 8 szál | Lekérdezés p50 / p95 (4 szál) | RSS betöltés után |
|---|---:|---|---:|---|---|---|---:|
| **`multilingual-e5-small` fp32** | 384 | MIT | 470 MB | 72,7 / 74,7 | 8,1 perc (becslés); 4 szálon 15,0 (becslés), 11,8 (valós, bench) | 9,5 / 15,9 ms | 0,88 GB |
| `multilingual-e5-small` qint8 (AVX-512 VNNI) | 384 | MIT | 118 MB | 72,7 / 72,7 | 5,5 perc (becslés) | 4,8 / 10,9 ms | 0,55 GB |
| `multilingual-e5-base` fp32 | 768 | MIT | 1,1 GB | 73,3 / 78,0 | 25,1 perc (becslés), 25,5 (valós) | 24,3 / 44,5 ms | 1,49 GB |
| `BAAI/bge-m3` fp32 | 1024 | MIT | 2,3 GB | 78,3 / 82,7 | 104,7 perc (becslés), 85,3 (valós) | 58,0 / 109,2 ms | 1,57 GB |

A becslés rétegzett mintából készült a 16 978 éles dokumentumra; a valós építéstől −18% … +8%-kal
tér el (E1 3. fejezet). A „valós, bench” sor a magyar alternatív címkék nélküli
benchmark-indexen futott (az éles tokenszám kb. 94%-a).

## Döntési szabály (előre rögzítve)

Az a legkisebb modell nyer, amelynek **hibrid** hit@5 értéke a legjobb hibridhez képest
legfeljebb 3 ponttal marad el mind a Q-occ, mind a Q-skill halmazon, és amelynek teljes indexe
≤ 15 perc alatt épül fel a referenciagépen (STATUS Q26: 8 szálon mérve, mert a betöltés
egyedül fut). Ha egyik sem épül fel időben, előre számolt vektorokat adunk (STATUS Q16).
Nagyobb modell csak egyértelmű nyereségnél: a páros hit@5-nyereség 95%-os intervalluma
**teljesen +3 pont felett** van a Q-occ vagy a Q-skill halmazon (STATUS Q27); ezt a szabályt az
adatok ismeretében sem módosítjuk (STATUS Q33).

## Döntés

- **Modell:** `intfloat/multilingual-e5-small`, revízió
  `614241f622f53c4eeff9890bdc4f31cfecc418b3`, `onnx/model.onnx` (470 268 510 bájt, SHA-256
  `ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665`), tokenizer
  `onnx/tokenizer.json` (SHA-256 `0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39`).
  ONNX Runtime-mal, az API folyamatában; torch, Ollama és `trust_remote_code` nélkül.
- **Pontosság:** **fp32** az alapértelmezés. A qint8 (`model_qint8_avx512_vnni.onnx`) csak
  `HW_PROFILE`-opció, VNNI-ellenőrzés mögött: VNNI nélküli x86 CPU-n az ONNX Runtime U8S8
  kernelei telítődhetnek és pontosságot veszíthetnek
  ([ONNX Runtime quantization](https://onnxruntime.ai/docs/performance/model-optimizations/quantization.html));
  ezt nem mértük, mert a referenciagépen van VNNI (STATUS Q26).
- **Dokumentum:** `labels_desc` (STATUS Q21): magyar elsődleges és alternatív címkék, magyar
  leírás, angol elsődleges és alternatív címkék, `; `-vel fűzve, `passage: ` előtaggal; a
  lekérdezés `query: ` előtagot kap; csonkolás 512 tokennél (DESIGN 6.3).
- **Szálak (STATUS Q26):** betöltéskor 8 szál (a gép összes logikai magja; a betöltés egyedül
  fut), lekérdezéskor 4 (az API az LLM-mel osztozik a CPU-n).
- **Előre számolt vektorok nincsenek:** az e5-small időben felépül, a Q16 tartalékútja nem kell.

## Az eredmény a szabály szerint

- **Hibrid-szabály:** jogosult az e5-small fp32 és qint8 (`labels_desc`); a hibrid hit@5 eltérés a
  legjobbtól 1,0 / 1,4 (fp32) és 2,0 / 0,0 pont (qint8). A szkript kimenete a qint8 a hit@5-összeg
  döntetlenfeloldása miatt (136,4 vs 136,0: zajon belül); a telepített választás a Q26 szerint
  az fp32. Az e5-base és a bge-m3 a 15 perces korláton bukik (25,5 és 85,3 perc valós építés 8
  szálon), a `labels` dokumentum a 3 pontos résen (Q-occ 3,4).
- **Q27, nagyobb modellek:** egyik sem lépi át a sávot. A bge-m3 sűrű keresése 95%-os
  biztonsággal jobb az e5-small sűrűnél, de a hit@5-nyereség alsó határa +2,3 (Q-occ) és +1,3
  (Q-skill), mindkettő +3 alatt (E1 2.3). Az R1 illesztett súlyaival a félretett félen (STATUS
  Q29) sem: Q-occ hit@5 +2,7 [−1,3; +6,7], Q-skill +8,0 [0,0; +17,3]; hit@1 sem lépi át a +3-at.
- **`labels_desc` a `labels` helyett:** sűrű e5-small hit@5 Q-occ +8,3 [+4,0; +13,0], Q-skill
  +7,3 [+1,3; +14,0] pont; ára 1,65-szörös építési idő.
- **qint8 vs fp32:** minőségkülönbség nem mérhető (sűrű hit@5 Q-occ 0,0, Q-skill −2,0; hibrid
  Q-occ −1,0 [−2,7; +0,7]).

## Fejlesztési út: bge-m3 (STATUS Q29, Q33)

A valószerű, új R1-készleteken a bge-m3 egyértelműen jobb, de ezek nem a Q27 által megnevezett
halmazok, és kicsik: álláshirdetés-részletek (30 lekérdezés a félretett félen) hit@5 90,0% vs
70,0% (+20,0 [+3,3; +36,7]) az illesztett fúzióval; a teljes készség-csoporton +10,0 [+2,0;
+18,0]. Ha egy nagyobb, független készlet ezt a Q27 sávja felett megerősíti, a váltás ára (E1,
ugyanazon a hardverprofilon):

| | e5-small fp32 | bge-m3 fp32 |
|---|---:|---:|
| Teljes index, 8 szál | 8,1 perc (becslés) | 85,3 perc (valós, bench); 104,7 (becslés, éles) |
| Szállítás | betöltéskor épül | előre számolt vektorok release-mellékletként, ellenőrző összeggel (Q16; ≈ 70 MB, 16 978 × 1024 float32), minden ESCO-kiadásnál újra |
| Lekérdezés p50 / p95 (1-es köteg, 4 szál) | 9,5 / 15,9 ms | 58,0 / 109,2 ms |
| RSS betöltés után | 0,88 GB | 1,57 GB |
| Modellfájl | 470 MB | 2,3 GB |

A váltás a fúziós súlyok és a `tau_low` újraillesztését is kéri az R1 fejlesztői felén (a bge-m3
saját illesztése az R1-ben: foglalkozás `rrf(0,1; 0,1; 1; k = 60)`, készség `rrf(0,1; 0,75; 1;
k = 20)`).

## Következmények

- A beágyazó egy `Embedder` protokoll mögött van; a Qdrant-gyűjtemény neve tartalmazza a modell
  azonosítóját, a revízió rövid hash-ét, a pontosságot és a dokumentum-konfigurációt, így
  modell- vagy pontosságváltáskor nem keveredik két vektortér.
- Az e5-modellek `query:` / `passage:` előtagot várnak; ezt a protokoll kezeli, teszt ellenőrzi.
- A modellfájlt az `ingest` tölti le a rögzített revízióval a `./data` alá, SHA-256-ellenőrzéssel
  (STATUS Q47); a kép így kb. 0,5 GB-tal kisebb. Az API induláskor újra ellenőrzi az összeget;
  eltérésnél nem indul (`/ready` hamis).
- A minősítés küszöbei (ADR-006) és a fúziós súlyok (ADR-004) az **e5-small fp32** koszinuszára
  és rangsoraira illesztettek. A qint8 opció saját gyűjteményt és R1-ből származó saját `tau_low`-t
  kíván; amíg ez nincs meg, a qint8 nem kapcsolható be (STATUS Q40; DESIGN 12.3).
- Az E1 mintabecslése szerint a 4 szálas építés a 15 perces korláton van (15,0 perc); a 8 szálas
  betöltés kb. kétszeres tartalékot ad. Kevesebb logikai magos gépen ez a tartalék elfogy.

## Korlátok

- **Szinonima-alapú benchmarkok.** A Q-occ és a Q-skill-alt lekérdezései az ESCO saját
  szinonimái (egy rövid cím vagy kifejezés), nem álláshirdetések; ez a sűrű keresésnek kedvez.
  A Q27 eredménye a bge-m3-ra (alsó határ +2,3 / +1,3 a +3 ellen) elég közel van a sávhoz, hogy
  egy nagyobb készlet megfordíthassa.
- **Egyszerzős CV- és álláshirdetés-készletek** (STATUS Q28, Q30). Az 50 CV-kifejezést (E1) és a
  60 álláshirdetés-részletet + 50 további CV-kifejezést (R1) egy szerző írta és címkézte, második
  címkéző nélkül; több elfogadható arany-URI könnyíti a találatot. Az arany címkéket nem
  címkézzük újra (Q28). A valós próbán, az M1-ben a 142 bizonyíték-mondatból 107-nél volt a helyes
  készség a szűrt top-5-ben (75%); a többinél maga a keresés hibázott.
- **Windows, Docker nélkül.** A termékben a beágyazó WSL2 alatti Linux-konténerben fut; a
  `calibrate` (DESIGN 16.3) a konténerben újraméri a doc/s értéket.
- **Pontos keresés.** Az E1 és az R1 pontos koszinusz-keresést használt; a Qdrant HNSW-indexe
  közelítő. Ezért a termék is pontos keresést kér (ADR-004).

## Mérés

E1 (`spikes/embedding-retrieval/README.md`, `results.json` → `decision_adr008`,
`larger_vs_e5_small_fp32`): Q-occ (300) és Q-skill (150: 100 szinonima + 50 CV-kifejezés),
hit@1, hit@5, MRR@10 bootstrap 95%-os intervallummal; index-építési sebesség rétegzett mintából
(valós építéssel ellenőrizve), lekérdezési késleltetés, csúcsmemória. R1 3. fejezet
(`results.json` → `fusion.q29`): bge-m3 vs e5-small az illesztett súlyokkal a félretett félen.
