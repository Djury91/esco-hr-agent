# T-56 – A felület javításai a kézi kipróbálás után

| Mező | Érték |
|---|---|
| Fázis | F5 (a felhasználó kézi tesztje, STATUS Q195, Q203) |
| Szelet | leadás előtti javítás |
| Méret | M |
| Típus | solo (a vezénylő csinálja, teszttel előbb) |
| Függ ettől | T-26, T-27 |
| Állapot | done |
| Ág | `fix/t-56-felulet` |
| Design-hivatkozás | `docs/DESIGN.md` § 11.2; T-26 AC-2, AC-5, AC-6, AC-8; STATUS Q203 |

## A gond

A felhasználó 2026-12-17-én a `docs/kiprobalas.md` első két forgatókönyvét próbálta végig a valódi modellel.
Hét észrevételt tett; kettő valódi hiba, a többi félrevezető megjelenítés. A modellhez, a gráfhoz és az
API-hoz egyik sem nyúl, mind a felületé.

| # | Észrevétel | Ok |
|---|---|---|
| 1 | A RAG-panel kísérletsorában a nyers, a magyar és az angol szöveg azonos | Foglalkozás keresésekor a magyar szöveg megy mindkét listára (`rag.nodes.first_variants`); a panel mégis háromszor írja ki. |
| 2 | A „Módosítom” után nincs jelzés, hogy a kérdés lent van | A gomb a csevegés tetején, a „Dolgozom a válaszon…” és a választólista az alján van. |
| 3 | A módosítás után ugyanaz az „1. kísérlet”, az újrapróbálás 0 | Helyes működés (ugyanaz a keresés fut újra); a panel nem mondja meg, mikor van újrapróbálás. |
| 4 | A módosítás után nem jelenik meg a „Dolgozom a válaszon…” | Megjelenik, de lent és 1–2 másodpercig (nincs modellhívás). A 2. javítás megoldja. |
| 5 | Az „Egyik sem” után minden 0, az előző futás számai eltűnnek | A panel a legutóbbi futást mutatja; a munkamenet összesítője hiányzik. |
| 6 | A „Források” gombjai mind ugyanoda mutatnak | Az [1]–[3] a foglalkozás oldalának tényei, ezért egy oldalra mutatnak; a felület mégis soronként ad gombot. |
| 7 | A válasz ESCO-címe kimásolva nem nyílik meg | **Hiba:** a `plain()` minden kettőspont után egy láthatatlan szóközt tesz (hogy semmi ne legyen link); a másolás ezt is viszi. |

## A megoldás

- **A kísérletsor:** a szöveg egyszer, ha a magyar és az angol azonos; „angolul: …”, ha eltér; „(átfogalmazva)”, ha a
  modell átírta a keresést. A panel egy mondatban kimondja, mikor van újrapróbálás.
- **A „Kiválasztott foglalkozás” és a „Módosítom”** a csevegés aljára kerül, a „Dolgozom…” jelzés és a
  választólista fölé: a kattintás, a jelzés és a kérdés egy helyen van.
- **A lépések panelje** kimondja, hogy a legutóbbi kérés lépéseit mutatja, és alatta a munkamenet összesítője áll
  (LLM-hívások, tokenek). Az összesítő a felső szintű lépéseket adja össze, mint az értékelés kliense: az algráf
  hívásai a szülő eseményében is benne vannak. Az „Új munkamenet” nullázza.
- **A források** ESCO-oldalanként egy csoportban, egy gombbal, amely megnevezi az oldal fajtáját és a forrásszámokat.
- **A válasz ESCO-címei** linkek a magyar ESCO-oldalra, láthatatlan karakter nélkül. Csak a pontos ESCO-cím
  (`http://data.europa.eu/esco/occupation|skill/<azonosító>`) lesz link, minden más cím és jel továbbra is szöveg.

## Elfogadási kritériumok

- **AC-1:** A kísérletsor azonos szövegnél egyszer írja ki a keresést, eltérő angolnál „angolul:”, átfogalmazásnál
  „(átfogalmazva)” jelöléssel (`test_t56_…attempt…`).
- **AC-2:** A RAG-panel kimondja, mikor van újrapróbálás (`test_t56_the_rag_panel_says_when_a_search_is_retried`).
- **AC-3:** A „Kiválasztott foglalkozás” sora és a „Módosítom” a csevegés utolsó üzenete után és a választólista
  előtt áll (`test_t56_the_chosen_occupation_stands_under_the_conversation_above_the_question`).
- **AC-4:** A munkamenet összesítője a futások felső szintű lépéseinek összege, az algráf lépései nélkül; az új
  munkamenet nullázza (`test_t56_…usage…`).
- **AC-5:** Az azonos ESCO-oldalra mutató források egy gombot kapnak, amely megnevezi a fajtát és a számokat; a nem
  portálra mutató link továbbra sem gomb (`test_t56_…sources…`, `test_ac2_the_notes_of_the_run_and_the_citations_are_shown`).
- **AC-6:** A válasz ESCO-címei a magyar ESCO-oldalra mutató linkek, láthatatlan karakter nélkül; az idegen szöveg
  minden más része változatlanul inert (`test_t56_…link…`, a `test_foreign_text.py` változatlanul zöld).
- **AC-7:** A `docs/kiprobalas.md` várt eredményei és a DESIGN 11.2 a javításokat írják le.
- **AC-8:** A teljes `poe check` zöld; a felhasználó a felület újraépítése után böngészőben látja a javításokat.

## Napló

- 2026-12-17 11:50, vezénylő (a felhasználó döntése: Q203, „ok, mehet a T-56, közben tesztelek tovább”): a kártya
  és a tesztek. Amíg a felhasználó a valódi modellel tesztel, csak a felület tesztjei futnak; a teljes ellenőrzés
  utána.
- 2026-12-17 12:05, vezénylő:
  - **Teszt előbb:** a `tests/ui/test_trial_fixes.py` 17 tesztje a javítás előtt már a gyűjtésnél bukott (hiányzó
    `attempt_line`, `SessionUsage`, `plain_with_esco_links`). A meglévő RAG-panel teszt várt kísérletsora az új
    formára változott (`2. kísérlet: szakács | angolul: cook`): ez a szándékolt változás, nem lazítás.
  - **A javítás után** a 17 új teszt és a felület mind az 530 tesztje zöld (83 s); a `test_foreign_text.py`
    változatlanul zöld; mypy a felületen tiszta; `tests/docs` 38 passed.
  - **AC-7:** a `docs/kiprobalas.md` (a felosztás, a panelek, a források, az 1. és a 2. forgatókönyv) és a DESIGN
    11.2 frissítve.
  - **Nyitva:** AC-8 (a teljes `poe check` a felhasználó kézi tesztje után; a felület újraépítése és a böngészős
    próba).
- 2026-12-17 22:20, vezénylő: **lezárva.** A teljes `poe check` a T-58 ágán, amely a T-56 és a T-57 commitjait is
  tartalmazza, zöld: ruff, formázás, mypy (390 fájl), 10 882 passed, 35 deselected (8 perc 33 mp). A böngészős próba:
  a felhasználó a T-58 ágából újraépített felületen, mock módban próbálta végig (2026-12-17 21:30–22:15; előtte a
  valódi modellel, a javítások előtti `main` kódjával az 1–11. forgatókönyvet), és jóváhagyta (Q195: „kész, tetszenek
  a javítások, sokkal emberibb, sokkal használhatóbb”). Az AC-8 teljesül.
