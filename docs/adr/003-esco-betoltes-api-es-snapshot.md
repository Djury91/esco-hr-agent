# ADR-003: ESCO-betöltés: rögzített v1.2.1 kiadás, API-letöltés, feldolgozott snapshot

- **Állapot:** Elfogadva (a snapshot helye eldöntve: STATUS Q7, Q16, Q17)
- **Dátum:** 2026-12-11
- **Kapcsolódik:** DESIGN 10. fejezet, S1 (`spikes/esco-coverage/`) és E0 mérés
  (`spikes/esco-fetch/`)

## Kontextus

Az ESCO-t több úton lehet megszerezni, és mindegyiknek van csapdája. A cél: reprodukálható,
rögzített kiadás, emberi beavatkozás nélkül, és a bíráló gépén is gyors első indítás.

## Lehetőségek (S1 mérés, 2026-12-11)

| Lehetőség | Költség | Reprodukálható ember nélkül? | Csapda |
|---|---|---|---|
| **A.** `/search` felsorolás (35 kérés) + fogalmanként `/resource/…` (16 978 kérés) | ~41 perc 6 párhuzamos kéréssel (p50 0,80 s / kérés), 0 hiba | igen | a `/search` `offset`-je oldalszám; elemsorszámmal csendben üres oldalak jönnek; az API `_links.next`/`self` hivatkozásaiból kimarad a `selectedVersion`, követésük csendben a régebbi kiadásra vált (E0) |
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
- **Rejtett címkék nincsenek.** Az API `hiddenLabel` mezőt nem ad (E0: 0/300 a mintában); ezek
  csak a C úton érhetők el. Nem pótoljuk őket: a snapshot mezője üres, és a teljes letöltés
  `--check` futása ezt megerősíti (STATUS Q17).

## Következmények

- A betöltés idempotens szakaszokra bomlik (DESIGN 10.2), forrás-adapterrel; a CSV-adapter
  később hozzáadható.
- Az ESCO felhasználási feltételei szerint a snapshot átalakított változat; ezt a README és a
  felület lábléce jelzi, a javasolt forrásmegjelöléssel.
- A snapshot helye (STATUS Q7): a tömörített `hu`+`en` JSONL a teljes kiadáson mérve 7,6 MB (T-09; az E0 bővebb sémájával 8,1 MB),
  a repóba kerül manifesttel és ellenőrző összeggel; a tömörítetlen JSONL (28 MB) soha. Előre
  kiszámolt vektorokat nem szállítunk, mert az index 15 percen belül felépül (ADR-008), így a Q16
  tartalékútja nem kell.

## Mérés

S1: kiadásellenőrzés, darabszámok, magyar lefedettség (mintán, Wilson-intervallummal),
kérésidők és a teljes letöltés becsült ideje; a forrásokat a spike README-je idézi. E0: a teljes
letöltés 17 013 kéréssel, hiba nélkül, 28 perc alatt lefutott; mind a 12 ellenőrzés hibátlan,
rejtett címke 0%.
