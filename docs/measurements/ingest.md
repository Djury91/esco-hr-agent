# Az `ingest` mérése (T-13, AC-9)

**Dátum:** 2026-12-13 · **Parancs:** `uv run poe ingest` (üres index, üres Qdrant-gyűjtemény, a modellfájl már letöltve)

**Hardverprofil:** Intel i7-1165G7 (4 mag, 8 szál), 16 GB RAM, GPU nélkül, SSD, Windows 11. Az `ingest` a gazdagépen,
a Qdrant v1.20.3 konténerben futott (WSL2, 6 GB); más nehéz folyamat (LLM) nem futott.
**Verziók:** ESCO v1.2.1 (3039 foglalkozás, 13 939 készség), `multilingual-e5-small` fp32 (`614241f6`), `onnxruntime` 1.32.0,
`qdrant-client` 1.20.1; 8 szál, 32-es kötegek.

| Mérés | Teljes idő | Csúcsmemória (munkakészlet) |
|---|---:|---:|
| 1. teljes építés (`ingest`) | 549 s (9,1 perc) | 2,17 GiB |
| 2. teljes építés (`test_pipeline_real.py`) | 562 s (9,4 perc) | nem mértem |
| Második futás, változás nélkül | 5,6 s | 1,03 GiB |

**Viszonyítás:** a korlát 15 perc (DESIGN 10.2); az E1 becslése 8,1 perc és 1,7 GB volt, tehát a valós idő 13–16%-kal, a
memória kb. 0,6 GB-tal több a becsültnél. Az idő szinte egésze a beágyazás: a katalógus és a négy BM25-fájl néhány másodperc.

**Amit a mérés nem mutat:** a konténeren belüli sebességet (ezt a `calibrate` méri) és más gépek idejét. A kiírt hátralévő idő
durva becslés: a szövegek hosszával számol, és az első percben 6 és 11 perc között jelzett a valós 9 helyett.

**Keresés a kész indexen** (kilenc kézi kérdés, gazdagép, az LLM nélkül): kérdésenként 12–14 ms. Az értelmes kérdéseknél a várt
fogalom az első háromban volt; az értelmetlen „kvantumgravitációs sárkányidomár” legjobb koszinusza 0,834, a 0,856-os küszöb
alatt. Ez próba, nem értékelés: a visszakeresés minőségét a T-42 méri.
