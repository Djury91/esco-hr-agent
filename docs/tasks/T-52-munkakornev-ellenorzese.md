# T-52 – A tervező munkakörneve csak akkor pontos keresőkifejezés, ha az üzenetben szerepel

| Mező | Érték |
|---|---|
| Fázis | F5 (az első böngészős próba után, STATUS Q136) |
| Szelet | leadás előtti javítás (STATUS Q198) |
| Méret | S (a kód), M a teljes újraméréssel |
| Típus | solo (a vezénylő csinálja, teszttel előbb) |
| Függ ettől | T-05, T-06, T-44 |
| Állapot | open: a javításról a felhasználó dönt (Q198) |
| Ág | – |
| Design-hivatkozás | `docs/DESIGN.md` § 4.2 (`resolve_occupation`, `select_occupation`); STATUS Q96, Q136, Q198 |

## A hiba

Az első böngészős próba (2026-12-16 22:36–22:45, valódi modell, `docs/README-ellenorzes.md` után) találta.

**A lépések** a felületen:

1. Egy bemutató CV hozzáadása (Barta Noémi, bolti eladó).
2. A munkaköri leírás: „Bolti eladót keresünk egy kis élelmiszerboltba, aki kiszolgálja a vásárlókat, kezeli a
   pénztárgépet és feltölti a polcokat.”

**Mi történik:** a rendszer megkérdezi, „Melyik foglalkozásra gondolsz?”, és az első lehetőség a **recepciós**.

**Az API-n reprodukálva**, ugyanazzal az üzenettel, 22:46 körül:

| | CV nélkül | Egy CV-vel a munkamenetben |
|---|---|---|
| a keresés öt találata | bolti eladó, pékbolti eladó, hús- és hentesáru-eladó, használtcikkbolti eladó, pultfeltöltő | ugyanez |
| ítélet | `ambiguous` | `exact` („pontos egyezés”) |
| a kérdés lehetőségei | bolti eladó, pékbolti eladó, hús- és hentesáru-eladó, használtcikkbolti eladó, pultfeltöltő | **recepciós**, bolti eladó, pékbolti eladó, hús- és hentesáru-eladó, használtcikkbolti eladó |

**A mechanizmus:**

1. **A tervező munkakörnevet javasol.** A `plan.v1.md` prompt erre két példát ad: „pék”, „recepciós”. A tervező a
   CV szövegét nem látja, csak az azonosítóját. A nyomok szerint egy CV mellett a példát adja vissza.
2. **A név ellenőrzés nélkül megy tovább.** A `resolve_occupation` pontos keresőkifejezésként adja a keresőnek
   (`exact_terms`, `src/esco_hr_agent/graph/nodes/resolve.py`).
3. **A keresés pontos címkeegyezést talál** a „recepciós”-ra. Az ítélet `exact` lesz, és a recepciós a lista élére
   kerül, pedig a keresés egyik találata sem az.
4. **A meglévő védelem csak részben fog.** A Q96 szabálya szerint a munkakörnévnek szerepelnie kell az üzenetben.
   Ez a `select_occupation` `_is_certain` ellenőrzésében van, ezért a rendszer nem fogadja el csendben a recepcióst,
   hanem kérdez. A kérdés sorrendje és a „pontos egyezés” felirat viszont félrevezető. Ha a felhasználó az első
   lehetőséget választja, a recepciós lesz a foglalkozás, és arra készül az interjú is (a próbában így történt).

**Miért nem mérte az értékelés:** az A és B kategóriában (munkaköri leírás) nincs CV a munkamenetben. A C, D és E
kérdéseiben van CV, de az üzenet kimondja a munkakört, és a tervező helyesen adja vissza.

## Javaslat

A modell javasol, a kód dönt (PRINCIPLES 2). A `resolve_occupation` a tervező munkakörnevét csak akkor adja
pontos keresőkifejezésnek, ha az a maszkolt üzenetben szerepel. Ugyanezt a függvényt használja a Q96 is
(`job_title_in_text`, ragozott alakkal). A prompt nem változik: egy prompt-csere külön mérést kérne, és a hibát a
kódnak kell kizárnia, nem a modellnek.

Nyitott kérdés a teszteknél: a `cv_match` és az `interview_prep` a tervező munkakörnevével keres (`_query`). Ha az
üzenetben nincs munkakör (pl. a felület gyorsgombja: „Készítsd elő az interjút a kiválasztott foglalkozáshoz.”), a
munkamenet foglalkozása a forrás. A teszt dönti el, hogy ott is kell-e ugyanez a szabály.

## Elfogadási kritériumok

- **AC-1:** Ha a tervező munkakörneve nincs a maszkolt üzenetben, nem pontos keresőkifejezés. Egy hamis tervezővel
  („recepciós”) és a fenti üzenettel a kérdés első lehetősége a keresés első találata, és az ítélet nem `exact`.
- **AC-2:** Az üzenetben szereplő (akár ragozott) munkakörnév továbbra is pontos keresőkifejezés; a meglévő tesztek
  változatlanok.
- **AC-3:** A „módosítom” (`reselect`) korábbi foglalkozása továbbra is pontos keresőkifejezés.
- **AC-4:** A teljes `poe check` zöld.
- **AC-5:** Az értékelés teljes újramérése a javított kóddal (`base-1`–`base-3` és `qwen3`, kb. 158 perc, 20%
  tartalékkal 190), összevetve a T-44 eredményeivel; az `eval-f4.md` és a README frissül.
- **AC-6:** A böngészős próba ugyanazzal a lépéssorral: a kérdés első lehetősége a bolti eladó.

## Mellékes megfigyelések ugyanebből a próbából

- **F1 rendben.** A levélmezőbe közvetlenül a gombnyomás előtt beírt sor (fókuszváltás nélkül) benne van az
  elküldött levélben (`outbox.sqlite`, a 7. bejegyzés).
- **F6 rendben.** A felület egyetlen elmentett szövegében sincs fordított perjel. Ez a minta-CV-k, a
  foglalkozás-rádiógomb, a naptárak és a kiemelt készségek feliratait is lefedi.
- **Angol feliratok a magyar felületen.** Ezek a Streamlit saját szövegei: „Select all”, „Choose options”,
  „Upload”, „200MB per file • TXT, MD”, „You can only select up to 5 options. Remove an option first.”, „Skip to
  main content”.
- **„Deploy” gomb a fejlécben.** A Streamlit fejlesztői eszköztára, mert a felület konténere nem állítja be a
  `client.toolbarMode`-ot (`Dockerfile`, `CMD`).
- **Az outbox régi levelei üresek.** Ez terv szerinti: a munkamenet törlésekor a levél szövege és címzettje
  törlődik, a tárgy és az időpont marad (DESIGN 14.1, `Outbox.forget_candidates`).

## Napló

- 2026-12-16 22:50, vezénylő: a kártya a böngészős próba után. A próba szkriptje és képei a vezénylő
  munkamappájában vannak (nem része a repónak). A javításról és az újramérésről a felhasználó dönt (Q198).
