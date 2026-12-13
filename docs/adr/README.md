# Döntési jegyzőkönyvek (ADR)

Minden jelentős tervezési döntés egy fájl: kontextus, lehetőségek a kompromisszumaikkal,
döntés, következmények, és a mérés, amely eldöntötte. Minden tervezési döntés elfogadott; a
mérések a `spikes/` alatt vannak, a döntések Q-azonosítói a [`docs/STATUS.md`](../STATUS.md)-ben.

| # | Döntés | Állapot | Mérés |
|---|---|---|---|
| [001](001-graf-szerkezet-terv-es-vegrehajtas.md) | Fő gráf: terv-és-végrehajtás, determinisztikus útvonalak | Elfogadva | S2 |
| [002](002-strukturalt-kimenet-nativ-tool-calling-helyett.md) | Strukturált JSON-kimenet natív tool calling helyett | Elfogadva | L1, M1 |
| [003](003-esco-betoltes-api-es-snapshot.md) | ESCO v1.2.1, API-letöltés, feldolgozott snapshot a repóban (8,1 MB) | Elfogadva | S1, E0 |
| [004](004-vektortar-qdrant-es-bm25.md) | Qdrant (pontos keresés) + alkalmazáson belüli BM25 magyar szótövezéssel; fajtánként súlyozott RRF | Elfogadva (2026-12-12; Q25, Q34) | S1, E1, R1 |
| [005](005-fastapi-es-streamlit-kulon-kontenerben.md) | FastAPI és Streamlit külön konténerben, SSE | Elfogadva | – |
| [006](006-rag-algraf-korrektiv-determinisztikus-minosites.md) | RAG-algráf: Corrective RAG, minősítés a sűrű koszinuszon; automatikus elfogadás csak pontos címkeegyezésnél (foglalkozásnál csak az elsődleges címkével); külön küszöb a `cv_match`-hez | Elfogadva (2026-12-13; Q31, Q32, Q78, Q95) | R1, M1 |
| [007](007-llm-modell-valasztas.md) | Helyi LLM: `gemma3:4b-it-q4_K_M`; alternatíva: qwen3-instruct 4B | Elfogadva (2026-12-13; Q61, Q83) | L2, L1, M1 |
| [008](008-beagyazo-modell.md) | Beágyazó: `multilingual-e5-small` fp32, `labels_desc` | Elfogadva (2026-12-12; Q26, Q27, Q33) | E1, R1 |
| [009](009-reranker-be-ki.md) | Reranker: nincs | Elfogadva (2026-12-12; Q35) | R1 |
| [010](010-pii-maszkolas-es-emberi-jovahagyas.md) | PII-maszkolás egy kapuban, jóváhagyás `interrupt`-tal, injekciós sor kizárása kódból | Elfogadva | S2, M1 |
| [011](011-futas-szal-munkamenet-checkpointer.md) | Üzenet = futás = szál; SQLite checkpointer | Elfogadva | – |
| [012](012-munka-es-sebesseg-szetvalasztasa-kalibracio.md) | Munka és sebesség szétválasztása, kalibráció, referenciaprofil (6 GB-os VM) | Elfogadva (2026-12-13; Q56, Q73–Q77) | L2, M1, F4 |
| [013](013-cv-keszsegkinyeres-es-illesztes.md) | CV-készségkinyerés sorhivatkozással, folytató hívással; az LLM-es kinyerés marad a `cv_match`-ben, emberi megerősítéssel | Elfogadva (2026-12-13; Q51, Q58, Q78–Q82) | L1, M1 |
