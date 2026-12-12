# Döntési jegyzőkönyvek (ADR)

Minden jelentős tervezési döntés egy fájl: kontextus, lehetőségek a kompromisszumaikkal,
döntés, következmények, és a mérés, amely eldöntötte. A „Javasolt – mérésre vár” állapotú
döntéseket a megnevezett spike véglegesíti (`spikes/README.md`).

| # | Döntés | Állapot | Mérés |
|---|---|---|---|
| [001](001-graf-szerkezet-terv-es-vegrehajtas.md) | Fő gráf: terv-és-végrehajtás, determinisztikus útvonalak | Elfogadva | S2 |
| [002](002-strukturalt-kimenet-nativ-tool-calling-helyett.md) | Strukturált JSON-kimenet natív tool calling helyett | Elfogadva | L1 (megbízhatóság) |
| [003](003-esco-betoltes-api-es-snapshot.md) | ESCO v1.2.1, API-letöltés, feldolgozott snapshot | Elfogadva | S1 |
| [004](004-vektortar-qdrant-es-bm25.md) | Qdrant (pontos keresés) + alkalmazáson belüli BM25 magyar szótövezéssel; fajtánként súlyozott RRF | Elfogadva (2026-12-12; Q25, Q34) | S1, E1, R1 |
| [005](005-fastapi-es-streamlit-kulon-kontenerben.md) | FastAPI és Streamlit külön konténerben, SSE | Elfogadva | – |
| [006](006-rag-algraf-korrektiv-determinisztikus-minosites.md) | RAG-algráf: Corrective RAG, minősítés a sűrű koszinuszon; automatikus elfogadás csak pontos címkeegyezésnél | Elfogadva (2026-12-12; Q31, Q32) | R1 |
| [007](007-llm-modell-valasztas.md) | Helyi LLM | Javasolt – mérésre vár | L2, L1 |
| [008](008-beagyazo-modell.md) | Beágyazó: `multilingual-e5-small` fp32, `labels_desc` | Elfogadva (2026-12-12; Q26, Q27, Q33) | E1, R1 |
| [009](009-reranker-be-ki.md) | Reranker: nincs | Elfogadva (2026-12-12; Q35) | R1 |
| [010](010-pii-maszkolas-es-emberi-jovahagyas.md) | PII-maszkolás egy kapuban, jóváhagyás `interrupt`-tal | Elfogadva | S2 |
| [011](011-futas-szal-munkamenet-checkpointer.md) | Üzenet = futás = szál; SQLite checkpointer | Elfogadva | – |
| [012](012-munka-es-sebesseg-szetvalasztasa-kalibracio.md) | Munka és sebesség szétválasztása, kalibráció | Elfogadva | L2, F4 |
