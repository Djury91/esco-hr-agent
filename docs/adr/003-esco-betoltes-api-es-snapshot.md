# ADR-003: ESCO-betöltés: rögzített v1.2.1 kiadás, API-letöltés, feldolgozott snapshot

- **Állapot:** Elfogadva (a snapshot verziókezelése nyitott kérdés)
- **Dátum:** 2026-12-11
- **Kapcsolódik:** DESIGN 10. fejezet, S1 mérés (`spikes/esco-coverage/`)

## Kontextus

Az ESCO-t több úton lehet megszerezni, és mindegyiknek van csapdája. A cél: reprodukálható,
rögzített kiadás, emberi beavatkozás nélkül, és a bíráló gépén is gyors első indítás.

## Lehetőségek (S1 mérés, 2026-12-11)

| Lehetőség | Költség | Reprodukálható ember nélkül? | Csapda |
|---|---|---|---|
| **A.** `/search` felsorolás (35 kérés) + fogalmanként `/resource/…` (16 978 kérés) | ~41 perc 6 párhuzamos kéréssel (p50 0,80 s / kérés), 0 hiba | igen | a `/search` `offset`-je oldalszám; elemsorszámmal csendben üres oldalak jönnek |
| **B.** Tömeges lekérés sémánként (`isInScheme`, `limit=100`) | ~177 kérés, de 100 foglalkozás 30,5 s és 4,2 MB; `limit=500` 120 s alatt nem végzett | igen | itt az `offset` elemsorszám; a `total` 3 658, mert a séma 619 ISCO-csoportot is tartalmaz |
| **C.** Hivatalos letöltés (CSV nyelvenként, RDF/JSON-LD) | gyors feldolgozás | **nem**: a letöltési link e-mailben érkezik egy űrlap után | – |
| **D.** ESCO Local API (ZIP) | külön nehéz szolgáltatás | igen | aránytalan a prototípushoz |

## Döntés

- A kiadás **v1.2.1**, minden kérésben `selectedVersion=v1.2.1`. (Verzió nélkül az API régebbi
  korpuszt ad: 2 942 / 13 485 a 3 039 / 13 939 helyett.)
- A letöltés az **A** úton történik, egyetlen egyszer: egyszerű, minden lépése ellenőrizhető
  (egyedi URI-k száma = jelentett összeg), és nem kell hozzá ember.
- A letöltésből **feldolgozott `hu`+`en` snapshot** készül (tömörített JSONL + manifest
  SHA-256-tal). Az alkalmazás és a bíráló a snapshotból indul; a teljes letöltés egy kapcsolóval
  bármikor megismételhető.
- A **C** utat dokumentáljuk kézi alternatívaként, de nem implementáljuk.

## Következmények

- A betöltés idempotens szakaszokra bomlik (DESIGN 10.2), forrás-adapterrel; a CSV-adapter
  később hozzáadható.
- Az ESCO felhasználási feltételei szerint a snapshot átalakított változat; ezt a README és a
  felület lábléce jelzi, a javasolt forrásmegjelöléssel.
- Nyitott: a snapshot a repóba kerüljön-e (becslés szerint 5–10 MB tömörítve), vagy
  release-mellékletként. Javaslat a DESIGN 20. fejezetében.

## Mérés

S1: kiadásellenőrzés, darabszámok, magyar lefedettség (mintán, Wilson-intervallummal),
kérésidők és a teljes letöltés becsült ideje; a forrásokat a spike README-je idézi.
