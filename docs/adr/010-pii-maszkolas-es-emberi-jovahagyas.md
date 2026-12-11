# ADR-010: Determinisztikus PII-maszkolás egyetlen kapuban, emberi jóváhagyás `interrupt`-tal

- **Állapot:** Elfogadva
- **Dátum:** 2026-12-11
- **Kapcsolódik:** DESIGN 4.3, 13., 14. fejezet, S2 mérés

## Kontextus

Az önéletrajz személyes adatokat és védett tulajdonságokat tartalmaz; a toborzási MI-rendszer
az EU MI-rendelet szerint magas kockázatú, a GDPR 22. cikke pedig emberi döntést vár. A
meghívó küldése mellékhatás. Az elvek: a személyes adat maszkolva kerül a modellhez, a védett
tulajdonság nem kerül az illesztésbe, a rendszer nem utasít el önállóan, és a jóváhagyás
garanciáját kód adja, nem prompt.

## Lehetőségek

| Kérdés | Lehetőségek | Választás |
|---|---|---|
| Hol maszkolunk? | minden csomópont maga / **egyetlen kapucsomópont** / az API feltöltéskor | **`guard_input` csomópont**: egyetlen, tesztelhető kapu; a gráf állapotába csak maszkolt szöveg kerül |
| Mivel maszkolunk? | LLM-alapú NER / spaCy-modell / **szabályok + névlista** | **szabályok + nyilvános magyar utónévlista**: determinisztikus, gyors, a modell nem látja a nyers adatot; a pontosságát célzott tesztek mérik |
| Hol él a nyers adat? | állapotban / **az API CV-tárában** | CV-tár, munkamenethez kötve; a checkpointokba nem kerül |
| Jóváhagyás | UI-oldali megerősítés / **LangGraph `interrupt` + validált folytatás** | `interrupt`: a futás a checkpointban szünetel; küldés csak `approve` döntéssel és egyező piszkozat-hash-sel |

## Döntés

A táblázat „Választás” oszlopa. A `send_invitation` eszköz maga is ellenőrzi a jóváhagyást
(`ApprovalRequired`), tehát a garancia nem csak a gráf szerkezetén múlik. A valódi címzett csak a
küldés pillanatában oldódik fel.

## Következmények

- Az S2 szerint folytatáskor a csomópont az elejéről fut újra: az `interrupt()` előtti rész
  mellékhatásmentes, a küldés utána jön, a hash alapján idempotensen.
- A szabályalapú maszkolás kihagyhat ritka formátumokat; ezért a tesztek hamis negatívokra is
  céloznak, és az értékelés F kategóriája a nyomkövetésben rögzített promptokon ellenőrzi, hogy
  nem jutott ki személyes adat.
- A felület megmutatja, mit maszkolt a rendszer (típus és helyőrző, érték nélkül).

## Mérés

S2 (interrupt/folytatás viselkedése). A maszkolás pontosságát és a PII-szivárgást az F3 tesztjei
és az F4 értékelés méri.
