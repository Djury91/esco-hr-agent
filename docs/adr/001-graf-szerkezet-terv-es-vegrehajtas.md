# ADR-001: A fő gráf szerkezete: terv-és-végrehajtás, determinisztikus útvonalakkal

- **Állapot:** Elfogadva
- **Dátum:** 2026-12-11
- **Kapcsolódik:** DESIGN 4. és 9. fejezet, ADR-006, ADR-013, S2 mérés
  (`spikes/langgraph-semantics/`)

## Kontextus

A feladat olyan LangGraph-munkafolyamatot kér, amelyben autonóm döntés (feltételes útvonal),
részfeladatokra bontás önálló végrehajtással és köztes eredményeket tároló állapot van, legalább
5 csomóponttal. A modell egy 3,9 milliárd paraméteres, kvantált, CPU-n futó LLM: egy hívás
13–87 másodperc a referenciagépen (DESIGN 8.1), és a kis modellek többlépéses eszközválasztása
köztudottan ingadozó.

## Lehetőségek

| Lehetőség | Előny | Hátrány |
|---|---|---|
| **A. ReAct-ágens** (a modell lépésenként választ eszközt) | rugalmas, „ágensesebb” látszat | minden lépés egy LLM-hívás (CPU-n percek); a kis modell eszközválasztása ingadozó; nehéz tesztelni és bizonyítani, hogy a küldés nem fut jóváhagyás nélkül |
| **B. Rögzített lánc** (mindig ugyanaz a sorrend) | egyszerű, gyors | nincs valódi döntés; nem fedi le a négy használati esetet |
| **C. Terv-és-végrehajtás:** egy LLM-hívás osztályoz és paramétert nyer ki, a kód ellenőrzi és tervvé fordítja; a végrehajtás determinisztikus routerekkel, `Send`-del párhuzamosított jelöltágakkal, `interrupt`-os emberi pontokkal | kevés LLM-hívás; minden útvonal tesztelhető; a modell javasol, a kód dönt | kevésbé rugalmas az előre nem látott kérésekre (ezeket `out_of_scope` kezeli) |

## Döntés

A **C** lehetőség. A fő gráf 8 csomópontja: `guard_input`, `plan`, `resolve_occupation`,
`select_occupation`, `assess_candidate` (`Send`, jelöltenként), `prepare_interview`,
`approve_and_send`, `compose_answer`. A RAG külön algráf (ADR-006). Az útválasztók
állapotmezőket olvasó tiszta függvények; a modell által adott címkét az engedélyezett halmazzal
vetik össze, és érvénytelen címkénél biztonságos útvonalra lépnek.

## Következmények

- Az ágens autonómiája a `plan` döntésében és a gráf feltételes útjaiban jelenik meg (a RAG
  ítélete, a jelöltek száma, az időpontkeresés eredménye, az emberi választás), nem a modell
  szabad eszközválasztásában. A README-ben ezt kifejezetten indokoljuk.
- A `Send`-del indított ágak összefésülését egy determinisztikus reducer végzi; a következő
  csomópont egyszer fut (S2-ben ellenőrizve, LangGraph 1.3.2).
- Folytatáskor a megszakított csomópont az elejéről fut újra (S2), ezért az `interrupt()` előtti
  kód mellékhatásmentes, a küldés utána jön, idempotensen.
- A feladatkiírás egy helyen „3–5 csomópontot” említ, máshol „legalább 5-öt”; a 8 csomópont a
  szigorúbb feltételt teljesíti, és mindegyiknek külön, megnevezett szerepe van.

## Mérés

S2: a `Send`/reducer, a csatlakozás utáni egyszeri futás, az `interrupt`/folytatás és az
algráf-streamelés viselkedése LangGraph 1.3.2-n ellenőrizve. Az útvonalankénti LLM-hívásszámot a
terheléses teszt méri (DESIGN 9. és 16. fejezet).
