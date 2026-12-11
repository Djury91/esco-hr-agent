# ADR-002: Strukturált JSON-kimenet natív tool calling helyett; az eszközöket a kód hívja

- **Állapot:** Elfogadva (a megbízhatóságot az L1 mérés számszerűsíti)
- **Dátum:** 2026-12-11
- **Kapcsolódik:** DESIGN 7. és 8. fejezet, `local-llm` skill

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
- Ha az L1 szerint egy jelölt modell JSON-érvényessége a javítás után is 11/12 alatt van, az
  a modell kiesik (kapu az L1-ben).

## Mérés

L1 (`spikes/README.md`): 12 strukturált eset, első próbás és javítás utáni érvényesség
modellenként.
