# Állapot

A projekt fázisai és a feladatkártyák állapota. A vezénylő (fő session) frissíti minden
ágensfutás és minden jóváhagyás után.

## Fázisok

| Fázis | Tartalom | Állapot | Kapu |
|---|---|---|---|
| F0 | Alapok: repó, eszközök, ágensek, skillek, elvek | kész (`b332824`) | jóváhagyva |
| F1 | Tervezés: `docs/DESIGN.md`, ADR-ek, mérések (spike-ok) | 1. rész kész (design-vázlat, ADR 001–012, S1, S2); 2. rész: E0 (teljes ESCO-letöltés) kész, M1 fejlesztői készlet kész (v0 címkék); L2, L1, E1, R1, M1-futtatás Dockerre vár | felhasználó |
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

### Nyitott

| ID | Kérdés | Javaslat |
|---|---|---|
| Q18 | Legyen-e független második címkézés az M1 arany-címkéire (a CV-ket és a címkéket ugyanaz az ágens írta)? | Igen: a felhasználó vakon (az ágens címkéi nélkül) címkéz 44 határesetet + foglalkozásonként 1 teljes CV-t egy Google Docs-lapon (~30–40 perc); Cohen-kappa az M1 eredménye mellett; az eltérések egyeztetése külön commit, még a módszerek futása előtt |
| Q19 | A rögzített fele-fele felosztásban egy foglalkozás 3 CV-je sosincs együtt a riport-felében, így a rangsor (Kendall-tau) nem számolható. | Kétszeres keresztillesztés: küszöb az egyik felén, mérés a másikon, majd csere; minden CV mintán kívüli pontszámot kap, a rangsor ebből számolódik |
| Q20 | 6 riport-CV-vel széles lesz az intervallum; bővítsük a készletet 4–8 CV-vel? | Nem bővítjük; ha az intervallum átfedi a döntési határt, a Q14 óvatos döntése érvényes (A marad, vagy C) |
| Q21 | A B módszer sűrű indexében legyenek-e benne a készségleírások? (A CV-k gyakran a leírást fogalmazzák át, ez a B-nek kedvezhet.) | A B ugyanazokat a készség-dokumentumokat használja, mint az éles index (E1 döntése), mert azt mérjük, amit szállítunk; a csak-címkés változat érzékenységi vizsgálatként mellette; 5 pontnál nagyobb eltérésnél a README-ben figyelmeztetés |

### A felhasználó teendője (nem döntés)

- Docker Desktop indítása, a lemezkép áthelyezése az E:-re (Settings → Resources → Advanced → Disk image location).
