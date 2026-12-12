# Állapot

A projekt fázisai és a feladatkártyák állapota. A vezénylő (fő session) frissíti minden
ágensfutás és minden jóváhagyás után.

## Fázisok

| Fázis | Tartalom | Állapot | Kapu |
|---|---|---|---|
| F0 | Alapok: repó, eszközök, ágensek, skillek, elvek | kész (`b332824`) | jóváhagyva |
| F1 | Tervezés: `docs/DESIGN.md`, ADR-ek, mérések (spike-ok) | 1. rész kész (design-vázlat, ADR 001–012, S1, S2); 2. rész: E0 (teljes ESCO-letöltés) kész, M1 fejlesztői készlet kész (v0 címkék); E1 kész (e5-small fp32, `labels_desc`); R1 kész (súlyozott RRF, reranker ki, küszöbök); L2, L1 és az M1 A/C módszere Dockerre, az M1 a második címkézésre vár; L2, L1 és az M1 A/C módszere Dockerre vár | felhasználó |
| F2 | Feladatkártyák: `docs/tasks/` | – | felhasználó |
| F3 | Implementálás kártyánként (teszt → kód → review) | – | zöld `poe check` |
| F4 | Funkcionális eval és terhelésteszt | – | – |
| F5 | README és átadás | – | felhasználó |

## Kártyák

| ID | Cím | Méret | Függ | Állapot | Ág | Utolsó átadás |
|---|---|---|---|---|---|---|
| – | Az F2-ben jönnek létre | | | | | |

## Döntések

A Q-azonosítók a chatben és itt ugyanazok; folyamatosan nőnek, sosem használjuk újra őket.

### Elfogadott

| ID | Döntés | Mikor |
|---|---|---|
| Q1 | Terület: ESCO-alapú HR-asszisztens (munkaköri leírás → ESCO, CV-illesztés, interjú-előkészítés); korábbi munkáltató neve sehol | előkészítés |
| Q2 | Csak CPU, helyi nyílt modell Ollamán át, alapból mock LLM; minden szám hardverprofillal | előkészítés |
| Q3 | Definiált ágensek egyenként, a fő session vezényli őket; fázisonként felhasználói kapu | előkészítés |
| Q4 | Nyelvek: kód és ágensdoksik angolul; ESCO-szövegek, `docs/`, README, UI magyarul | előkészítés |
| Q5 | Nyilvános GitHub-repó: `esco-hr-agent` | F0 |
| Q6 | Az F0 lezárva | F0 |
| Q7 | Az ESCO-snapshot a repóba kerül, ha 20 MB alatt marad (forrásmegjelöléssel, „átalakított változat” jelöléssel); különben GitHub release-melléklet ellenőrző összeggel. **Mérve: 8,1 MB (gzip) → a repóba kerül**, az F3 betöltő kártyája commitolja a végleges sémában | F1 |
| Q8 | A WSL `memory=10GB` (`%USERPROFILE%\.wslconfig` megírva; a következő Docker-újraindításkor lép életbe) | F1 |
| Q9 | A több órás, felügyelet nélküli valódi-modelles terhelésteszt elfogadható, a becsült idő előzetes kiírásával | F1 |
| Q10 | M1 spike az F1 2. részében: fordított irányú illesztés LLM nélkül vs. LLM-es kinyerés (terv: `spikes/README.md`) | F1 |
| Q11 | A `docs/f1-design` ág feltöltve a GitHubra olvasásra, PR és merge nélkül | F1 |
| Q12 | Az ESCO v1.2.1 teljes letöltése Docker nélkül, most (`data/raw/`, E:, nem verziózott); a méret dönti el a Q7-et | F1 |
| Q13 | Az M1 12 szintetikus CV-je és arany-címkéi most készülnek, a címkék a mérés előtt külön commitban | F1 |
| Q14 | Az M1 eredményei bootstrap 95%-os konfidenciaintervallummal; ha a B–A különbség intervalluma átfedi a döntési határt, az óvatos döntés (A marad, vagy C) érvényes | F1 |
| Q15 | A felkészítő 03-as (LangGraph) fejezete most készül, csak `private/`-be | F1 |
| Q16 | Ha az ADR-008 előre kiszámolt vektorokat kíván, azok GitHub release-mellékletként kerülnek ki ellenőrző összeggel; a repóban csak a szöveges snapshot (`.jsonl.gz`) van | F1 |
| Q17 | Rejtett címkék (`hiddenLabel`) nincsenek az API-ban; nem pótoljuk, a mező üres, az ADR-003 kimondja | F1 |
| Q18 | Független, vak második címkézés a felhasználótól: 141 döntés (44 határeset + 4 „partial” CV összes kötelező készsége), Google Docs-lap a `DGY_CV/AgenticRAG-HR` mappában; tételek: `spikes/reverse-matching/second_labelling/items.json`; Cohen-kappa az M1 mellett; eltérések egyeztetése külön commit a módszerek futása előtt | F1 |
| Q19 | Kétszeres keresztillesztés (küszöb az egyik felén, mérés a másikon, csere); a rangsor mintán kívüli pontszámokból | F1 |
| Q20 | A készletet nem bővítjük; széles intervallumnál a Q14 óvatos döntése érvényes | F1 |
| Q21 | A B módszer az éles index készség-dokumentumait használja (E1 döntése); a csak-címkés változat érzékenységi vizsgálat; >5 pont eltérésnél README-figyelmeztetés | F1 |
| Q22 | A második címkézés a teljes, 141 döntéses lapon történik (nem szűkítjük) | F1 |
| Q23 | Az E1 most, Docker nélkül fut (ONNX/`onnxruntime`, a `bge-m3` is ONNX-szal); modellfájlok az E:-n, git-ignorálva; az 50 CV-stílusú kifejezés külön készlet | F1 |
| Q24 | Az R1 az E1 után, szintén Docker nélkül | F1 |
| Q25 | Az RRF-súlyokat az R1 illeszti fejlesztői részhalmazon (a csak sűrű keresés is jelölt), a fix 1:1 helyett; az F4 kérdésein soha | F1 |
| Q26 | 15 perces indexelési korlát 8 szálas betöltéssel; lekérdezéskor 4 szál; alapértelmezés fp32, qint8 csak VNNI-képes CPU-n `HW_PROFILE`-opció | F1 |
| Q27 | Nagyobb modell csak egyértelmű, 3 pont feletti nyereségnél (Q14 óvatos szabálya); különben marad az e5-small | F1 |
| Q28 | A q_skill_cv arany címkéit nem címkézzük újra; az ADR-008 korlátként rögzíti, a valós próba az M1 | F1 |
| Q29 | Marad az e5-small; az R1 a beillesztett súlyokkal a félretett felén újra összeveti a bge-m3-at és az e5-smallt (hit@1 is); újranyitás csak egyértelmű, Q27 szerinti nyereségnél | F1 |
| Q30 | Az R1 fejlesztői készlete álláshirdetés-szerű foglalkozáskérdésekkel és további CV-kifejezésekkel bővül (szintetikus, M1-től és F4-től elkülönítve) | F1 |

### Nyitott

| ID | Javaslat | Forrás |
|---|---|---|
| Q31 | A foglalkozást mindig a felhasználó erősíti meg a top 3–5 jelöltből (egy kattintás, LLM nélkül); automatikus elfogadás csak pontos címkeegyezésnél | R1: egyik pontozó sem ad ellenőrizhető 90%-os sávot |
| Q32 | Készségeknél most nincs pontszám alapú automatikus elfogadás: csak pontos címkeegyezés és emberi megerősítés; az M1 CV-mondatokon újraillesztheti, de csak stabil, mindkét félen tartó sávval | R1: a sáv 81,8% [64,3–95,7], a cserélt félen nincs megvalósítható sáv, CV-kifejezéseken 4% fedés |
| Q33 | Marad az e5-small; a bge-m3 a README-ben fejlesztési útként szerepel; a szabályt utólag nem módosítjuk | R1 Q29: a Q27 nem teljesül Q-occ-on és Q-skill-en |
| Q34 | Foglalkozáshoz a beillesztett súlyozott fúzió (a hit@5 számít, mert a top-k-ból választ a felhasználó) | R1: beillesztett −3,9 pont hit@1, +1,7 hit@5 a tiszta szemantikushoz képest |
| Q35 | A bge-reranker minőségi futását kihagyjuk; a reranker mindkét fajtánál ki, a futtatókörnyezetbe nem kerül | R1: a késleltetési korlátot 6–10-szeresen túllépi; az mMiniLM nem javít |

### A felhasználó teendője (nem döntés)

- M1 második címkézés kitöltése (Q18): Google Docs „M1 – független második címkézés (vak)”, `DGY_CV/AgenticRAG-HR`.
- Docker Desktop indítása, a lemezkép áthelyezése az E:-re (Settings → Resources → Advanced → Disk image location).
