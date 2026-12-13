# ADR-011: Egy üzenet egy futás (szál); munkamenet az API-ban; SQLite checkpointer

- **Állapot:** Elfogadva
- **Dátum:** 2026-12-11
- **Kapcsolódik:** DESIGN 4.4 és 11. fejezet, ADR-005, ADR-010, ADR-013

## Kontextus

Az `interrupt` checkpointert igényel. A felhasználó egy munkameneten belül több üzenetet küld
(például előbb foglalkozást keres, aztán ugyanahhoz CV-t illeszt). A hozzáfűző reducerek
(nyomkövetés, jelöltek) egy hosszú életű szálon fordulóról fordulóra halmozódnának.

## Lehetőségek

| Lehetőség | Előny | Hátrány |
|---|---|---|
| Egy munkamenet = egy szál | a LangGraph „memóriája” mindent visz | a fordulónkénti mezőket vissza kell állítani (speciális reducer-jelzők); a checkpointokban nő a személyes adatok élettartama |
| **Egy üzenet = egy futás = egy szál**, a munkamenet-memória (CV-k, választott foglalkozás, megerősített készségek) az API-ban | egyszerű reducerek; a folytatás ugyanazon a szálon; rövid adatélettartam | a fordulók közötti memóriát nekünk kell átadni a bemenetben |

Checkpointer: memóriabeli (újraindításkor elvész egy függő jóváhagyás) / **SQLite**
(`langgraph-checkpoint-sqlite` 3.2.0, kötetben) / Postgres (több API-példányhoz).

## Döntés

Egy üzenet egy futás, saját `thread_id`-val; a munkamenet adatai a futás bemenetébe kerülnek
(`session_occupation_uri`, `cv_ids`, `confirmations`). Aszinkron SQLite checkpointer az `app-state` köteten;
munkamenet törlésekor a szálai is törlődnek.

## Következmények

- Egy API-példány fut; ez a prototípus korlátja, amelyet a README megnevez. Több példányhoz
  Postgres checkpointer és közös munkamenet-tár kell; a kód a checkpointert befecskendezi, így ez
  konfigurációs csere.
- Hogy kell-e új foglalkozás-keresés, azt kód dönti el: új munkakörnév (`plan.job_title`) esetén
  igen, különben a munkamenet korábbi választása él (DESIGN 4.3).
- A készség-megerősítés nem gráffutás: az API elmenti a döntéseket a munkamenetbe, és LLM nélkül
  újraszámol. A következő futás bemenetként kapja meg őket, így az interjú-előkészítés már a
  megerősített állapotból dolgozik (DESIGN 11.3).

## Mérés

Nem mérésfüggő döntés.
