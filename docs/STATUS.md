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

## Nyitott kérdések

| # | Kérdés | Javaslat | Döntés |
|---|---|---|---|
| 1 | Bekerüljön-e a feldolgozott ESCO-snapshot a repóba? | Igen, ha 20 MB alatt marad, forrásmegjelöléssel és „átalakított változat” jelöléssel; különben GitHub release-melléklet ellenőrző összeggel | – |
| 2 | Átkerüljön-e a Docker lemezképe az E: meghajtóra, és kapjon-e a WSL `memory=10GB`-ot? | Igen (a C:-n ~26 GB szabad) | – |
| 3 | Elfogadható-e a több órás, felügyelet nélküli valódi-modelles terhelésteszt? | Igen, a becsült idő előzetes kiírásával | – |
| 4 | Illesztési módban kell-e LLM-es készségkinyerés, vagy elég a „fordított irányú” keresés (a célfoglalkozás ~43 készségét keressük a CV mondataiban)? | Mérje meg az F1 2. része (új spike: M1), és ha a pontosság közel azonos, az illesztés LLM nélkül fusson | – |
