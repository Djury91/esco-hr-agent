# ADR-005: FastAPI-háttér és Streamlit-felület külön konténerben, SSE-vel

- **Állapot:** Elfogadva
- **Dátum:** 2026-12-11
- **Kapcsolódik:** DESIGN 3., 11. és 12. fejezet

## Kontextus

A feladat Streamlit-felületet kér, amely az ágens lépéseit és a RAG eredményét mutatja;
Dockerfile kötelező, a több komponenst összefogó compose előny. A terheléses tesztnek és az
értékelésnek is futtatnia kell a gráfot, felület nélkül.

## Lehetőségek

| Lehetőség | Előny | Hátrány |
|---|---|---|
| **A. Minden a Streamlitben** | egy konténer, kevesebb kód | a Streamlit minden interakciónál újrafuttatja a szkriptet; a gráf, a modellek és a checkpointer életciklusa törékeny; a terheléses teszt nem a valódi utat méri |
| **B. FastAPI (gráf) + Streamlit (felület)**, SSE-streameléssel | a gráf egy hosszú életű folyamatban él; ugyanazt az API-t hívja a felület, az értékelés és a terheléses teszt; a felület képe könnyű | még egy konténer; SSE-kezelés a felületen |

## Döntés

A **B** lehetőség. Az `api` konténer: FastAPI, LangGraph, BM25, beágyazó, checkpointer. Az `ui`
konténer: csak Streamlit és HTTP-kliens. A futás eseményei (csomópont kezdete/vége, RAG-találatok,
jelöltek, megszakítás, végső válasz) SSE-n érkeznek. Az LLM az `ollama`, a vektortár a `qdrant`
konténerben fut. Egy többlépcsős `Dockerfile` két céllal (`api`, `ui`).

## Következmények

- A terheléses teszt HTTP-n hívja az API-t, így a mért késleltetés tartalmazza a szerializálást
  és a streamelést, ahogy a felhasználónál.
- A megszakítás/folytatás HTTP-végponton át megy (`/v1/runs/{thread_id}/resume`), ezért
  checkpointer kell (ADR-011).
- A felület kép kicsi, ML-függőség nélkül; a gépigényt az `api` és az `ollama` hordozza.

## Mérés

Nem mérésfüggő döntés. A terheléses teszt mock-futása (DESIGN 16.1) megmutatja az API és a
streamelés saját költségét; ha ez jelentős, a jelentés megnevezi.
