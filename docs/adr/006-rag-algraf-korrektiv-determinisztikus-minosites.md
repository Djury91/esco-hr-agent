# ADR-006: RAG-algráf: Corrective RAG szerkezet, determinisztikus minősítéssel

- **Állapot:** Elfogadva a szerkezetre; a küszöbértékek **Javasolt – mérésre vár** (R1)
- **Dátum:** 2026-12-11
- **Kapcsolódik:** DESIGN 6. fejezet, ADR-004, ADR-009

## Kontextus

A feladat dedikált, moduláris RAG-algráfot kér. Két helyen keresünk: munkaköri szövegből
foglalkozást (kérésenként egyszer), és CV-említésből készséget (CV-nként 10–25-ször). A
klasszikus Corrective RAG LLM-mel minősíti a találatokat, és rossz eredménynél újrafogalmaz.
CPU-n egy LLM-hívás 10–30 másodperc.

## Lehetőségek

| Lehetőség | Előny | Hátrány |
|---|---|---|
| Egyszerű retrieve → generate | gyors | nincs önjavítás; a gyenge találat hallucinációhoz vezet |
| CRAG LLM-graderrel minden kísérletnél | a „tankönyvi” változat | +1 hívás kísérletenként; készségmódban CV-nként percek; kis modell ítélete ingadozó |
| **CRAG küszöbös graderrel**: `formulate_query` → `hybrid_retrieve` → `rerank` → `grade` → (újra | vége), LLM csak az újrafogalmazásban | a „modell javasol, kód dönt” elvet követi; olcsó; kalibrálható | a küszöböket mérni kell |

## Döntés

- Négy csomópont, a fenti sorrendben; a `grade` determinisztikus: `confident` (első pontszám
  ≥ `tau_high` és az első kettő különbsége ≥ `margin`), `ambiguous` (első ≥ `tau_low`),
  `insufficient` (egyébként).
- Újrapróbálás csak `insufficient` ítéletnél, `max_attempts` korláttal: foglalkozásnál 2
  (legfeljebb +1 LLM-hívás az újrafogalmazásra), készségnél 1 (nincs LLM).
- Illesztési módban a készségkeresés a célfoglalkozás készségeire szűr (`filter_uris`).
- Csak a `confident` normalizálás számít be a lefedettségbe.
- Az LLM-grader ablációként marad (konfigurációs kapcsoló), az értékelés összeveti.

## Következmények

- A boldog úton a RAG nulla LLM-hívás; ez a legnagyobb egyedi megtakarítás CPU-n.
- A `grade` küszöbei adatból jönnek: az R1 egy fejlesztői halmazon illeszti őket (soha nem az
  értékelő készleten), és értéküket a konfiguráció a reranker-beállítással együtt rögzíti.
- Az algráf külön lefordított gráf, saját tesztekkel; a fő gráf a `search_esco` függvényen át
  hívja.

## Mérés

R1 (`spikes/README.md`): `tau_high`, `tau_low`, `margin` illesztése; az LLM-grader ablációja az
F4 értékelésben.
