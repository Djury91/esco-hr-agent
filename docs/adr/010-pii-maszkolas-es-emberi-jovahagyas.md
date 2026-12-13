# ADR-010: Determinisztikus PII-maszkolás egyetlen kapuban, emberi jóváhagyás `interrupt`-tal

- **Állapot:** Elfogadva
- **Dátum:** 2026-12-11 (az injekciós sorok kezelése: 2026-12-13, M1)
- **Kapcsolódik:** DESIGN 4.3, 13., 14. fejezet, ADR-013, S2 és M1 mérés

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
- **Az injekciós sort kód zárja ki, nem a prompt.** Az M1-ben a gemma3 a prompt kifejezett tiltása
  ellenére készséget csinált az injekciós sorból („értékelő rendszer”); a kód dobta el. Megjelölés
  nélkül ugyanez a sor az LLM nélküli B módszerben 0,860-as koszinusszal egy nem meglévő készséget
  javasolt volna, vagyis a küszöb sem fogta volna meg. Ezért a `guard_input` által megjelölt sor nem
  kerül a promptba, és ha mégis hivatkozna rá egy elem, a kinyerés utószűrője eldobja (ADR-013).
- Ugyanígy kiesik minden elem, amelynek a sora helyőrzőt tartalmaz: az L1-ben a 2B modell a
  kapcsolati sorból „készséget” csinált.
- A mintaillesztés nem teljes védelem: a mintákat az M1 sorának ismeretében írtuk. A végső garancia
  az, hogy lefedettséget csak ember által megerősített készség ad, és a küldéshez jóváhagyás kell.

## Mérés

S2 (interrupt/folytatás viselkedése). M1: a minták a 12 CV-n egyetlen sort jelöltek meg, az injekciós
sort, téves jelzés nélkül. A maszkolás pontosságát és a PII-szivárgást az F3 tesztjei és az F4
értékelés méri.
