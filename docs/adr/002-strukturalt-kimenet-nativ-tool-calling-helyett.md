# ADR-002: Strukturált JSON-kimenet natív tool calling helyett; az eszközöket a kód hívja

- **Állapot:** Elfogadva; a megbízhatóság mérve, 2026-12-13 (L1, M1)
- **Dátum:** 2026-12-11
- **Kapcsolódik:** DESIGN 7. és 8. fejezet, ADR-007, ADR-013, `local-llm` skill

## Kontextus

A feladat legalább két eszközt kér, köztük legalább egy nem visszakeresési célút. Az eszközök
bekötésére két út van: a modell natív tool callingja (a modell maga dönti el, melyik eszközt
milyen argumentumokkal hívja), vagy strukturált kimenet, amelyből a kód hívja az eszközt.

## Lehetőségek

| Lehetőség | Előny | Hátrány |
|---|---|---|
| **A. Natív tool calling** (Ollama `tools`) | szabványos, „ágenses” | a 3–4B modellek argumentum- és eszközválasztása ingadozó; minden eszközhívás után egy újabb LLM-kör; nehezen garantálható, hogy egy mellékhatásos eszköz (küldés) ne fusson |
| **B. Strukturált kimenet** (Ollama `format` + JSON-séma + Pydantic), a csomópont hívja az eszközt | a séma korlátozza a dekódolást; a validáció és a javítás egyetlen helyen van; a mellékhatásos eszköz csak kódból, jóváhagyás után hívható | az eszközválasztás rögzítettebb (ezt az ADR-001 vállalja) |

## Döntés

A **B** lehetőség. Az eszközök típusos függvények Pydantic bemenettel és kimenettel, LangChain
eszközként is regisztrálva (hogy a szerződésük gépileg olvasható legyen), de a csomópontok
hívják őket. Minden modellből jövő döntés (szándék, kinyert készségek, kérdések,
újrafogalmazott lekérdezés) JSON-séma szerinti kimenet, legfeljebb egy javítási kísérlettel,
utána biztonságos útvonallal.

## Következmények

- Nem visszakeresési eszközök: `skill_gap` (számítás), `find_interview_slots` (számítás),
  `draft_invitation` (sablon), `send_invitation` (mellékhatás, csak jóváhagyás után).
- A mock háttér a sémák alapján szkriptelhető, a tesztek modell nélkül futnak.
- **A séma a formát garantálja, a tartalmat nem.** Az L1-ben minden érvénytelen kinyerés oka a
  félbeszakadt kimenet volt, nem a rossz séma. Ezért minden séma mellé tartozik egy mért
  `num_predict`-keret (DESIGN 8.1), és a tartalmat külön kód ellenőrzi (DESIGN 8.3, 8.4, ADR-013).
- **Rövid hivatkozás szöveg helyett.** Ahol a kimenet a bemenet egy elemére utal, a modell sorszámot
  ad, nem idézetet vagy URI-t: a CV sorát, a tény számát, a készség sorszámát. Ez kevesebb token,
  és nem lehet rosszul másolni.

## Mérés

L1 (`spikes/llm-hu-quality/README.md`): 12 strukturált eset. Az idézetes kinyeréssel (v1) a gemma3
első próbára 10/12, javítás után 11/12 érvényes választ adott; a sorszámos (v3) kinyeréssel 12/12-t,
javítás nélkül. M1: 13 CV mind a 25 válasza első próbára érvényes volt; egy hívást az Ollama ismétlési
hurok miatt megszakított, az újrapróbálás sikerült (ADR-007).
