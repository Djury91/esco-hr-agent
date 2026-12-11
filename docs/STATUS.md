# Állapot

A projekt fázisai és a feladatkártyák állapota. A vezénylő (fő session) frissíti minden
ágensfutás és minden jóváhagyás után.

## Fázisok

| Fázis | Tartalom | Állapot | Kapu |
|---|---|---|---|
| F0 | Alapok: repó, eszközök, ágensek, skillek, elvek | kész (`b332824`) | jóváhagyva |
| F1 | Tervezés: `docs/DESIGN.md`, ADR-ek, mérések (spike-ok) | 1. rész kész (design-vázlat, ADR 001–012, S1, S2); 2. rész (L1, L2, E1, R1) Dockerre vár | felhasználó |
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

### Nyitott

| ID | Kérdés | Javaslat |
|---|---|---|
| Q7 | Bekerüljön-e a feldolgozott ESCO-snapshot a repóba? | Igen, ha 20 MB alatt marad, forrásmegjelöléssel és „átalakított változat” jelöléssel; különben GitHub release-melléklet ellenőrző összeggel |
| Q8 | Kapjon-e a WSL `memory=10GB`-ot (`%USERPROFILE%\.wslconfig`, ma nem létezik)? | Igen; a fájlt a vezénylő írja meg, érvénybe a következő Docker-újraindításkor lép |
| Q9 | Elfogadható-e a több órás, felügyelet nélküli valódi-modelles terhelésteszt? | Igen, a becsült idő előzetes kiírásával |
| Q10 | Illesztési módban kell-e LLM-es készségkinyerés, vagy elég a „fordított irányú” keresés (a célfoglalkozás ~43 készségét keressük a CV mondataiban)? | Mérje meg az F1 2. része (új spike: M1); ha a pontosság közel azonos, az illesztés LLM nélkül fusson |
| Q11 | Feltöltsük-e a `docs/f1-design` ágat a GitHubra olvasásra (PR és merge nélkül)? | Igen, hogy a design telefonról is olvasható legyen |

### A felhasználó teendője (nem döntés)

- Docker Desktop indítása, a lemezkép áthelyezése az E:-re (Settings → Resources → Advanced → Disk image location).
