# T-55 – A tervező promptja kiolvassa a munkakört a CV-illesztés kérdéseiből (`plan.v2`)

| Mező | Érték |
|---|---|
| Fázis | F5 (a harmadik böngészős próba megfigyelése, STATUS Q202) |
| Szelet | leadás előtti javítás |
| Méret | M (a mérésekkel) |
| Típus | solo (a vezénylő csinálja, teszttel előbb) |
| Függ ettől | T-06, T-52, T-53, T-44 |
| Állapot | elnapolva (STATUS Q206): a leadás után folytatható |
| Ág | `fix/t-55-plan-v2` |
| Design-hivatkozás | `docs/DESIGN.md` § 8.1 (a promptok táblája); STATUS Q96, Q198, Q200, Q202 |

## A gond

A harmadik böngészős próba (T-53 napló, 2026-12-17 07:56–08:03) és az API-n megismételt kérések szerint a gemma3
tervezője (`plan.v1`) a CV-illesztés kérdéseiből nem mindig olvassa ki a munkakört:

- **Egy kérdésre**, amely kimondja a munkakört („Mennyire illik a jelölt a bolti eladó munkakörre?”), `job_title:
  null`-t ad, CV-vel és CV nélkül is. A rendszer ilyenkor munkakört kér.
- **Egy név nélküli leírásra** a prompt példáját adja: „recepciós”. A T-52 és a T-53 óta a kód ezt nem fogadja el.

**A gyanított ok:** a `plan.v1` válaszmintája `"job_title": null`, a két példa pedig „pék” és „recepciós”.

**Miért nem mérte az értékelés:** az eval `cv_match` és `interview_prep` kérdései mind leíró mondattal kezdődnek
(„Masszőrt keresünk…”). Ezeken a gemma3 jó nevet ad.

## A megoldás

Új prompt, `plan.v2`; a `plan.v1` fájl marad, mint a korábbi mérések promptja.

1. **Előbb egy próbakészlet** a tervezőre (`spikes/plan-prompt/probes.yaml`, 24 üzenet): 12 a hangoláshoz, 12
   félretéve. Öt csoport: kérdésben megnevezett munkakör, név nélküli leírás, kijelentésben megnevezett munkakör
   (mint az eval), munkakör nélküli kérés, és a `plan.v1` példáinak szavai (a „recepciós” és a „pék” valódi
   kérésben továbbra is jó név).
2. **A változatok** (`spikes/plan-prompt/prompts/`):
   - `p1` a `plan.v1` bájtra azonos másolata, az alapvonal;
   - `p2` példák nélkül, egyértelmű szabállyal: a munkakörnevet akkor is ki kell tölteni, ha egy kérdésben áll;
   - `p3` ugyanez, a válaszmintában nem `null`-lal.

   A hangolás csak a hangolási felén történik. A választott változat a félretett felén is mér.
3. **A választott változat lesz a `plan.v2`.** A termék, az orákulum és a bemutató mock is erre vált.
4. **Az értékelés teljes újramérése** a T-52 utáni futásokhoz képest (`t52-base-1`–`3`, `t52-qwen3`), mert a terv
   minden kérésben fut.

## Elfogadási kritériumok

- **AC-1:** A termék tervező csomópontja a `plan.v2`-t kéri (`prompt_name`). A rendszerprompt bájtra a mért
  változat, a teszt a spike fájljával veti össze, mint eddig a `plan.v1`-et.
- **AC-2:** Az orákulum és a bemutató mock a `plan.v2` nevére válaszol; a mock tesztjei ezt rögzítik.
- **AC-3:** A próbakészleten a választott változat a félretett felén legalább annyi munkakörnevet olvas ki jól, mint
  a `p1`, és egy szándékot sem ront el. Kitalált név (a prompt példája, ha az üzenetben nincs) 0.
- **AC-4:** Az értékelés újramérésében egyik mérőszám sem romlik a T-52 utáni futásokhoz képest. Az E2 csütörtöktől
  nem mérhető, ezt a jelentés és az `eval-f4.md` kimondja.
- **AC-5:** A teljes `poe check` zöld.
- **AC-6:** Ha a `plan.v2` nem teljesíti az AC-3-at vagy az AC-4-et, nem kerül a `main`-be. A megfigyelés akkor a
  README korlátai között marad (Q202).

## Napló

- 2026-12-17 08:30, vezénylő: a felhasználó döntése („csinálj egy új branchet, írd át és mérjük, ha jó, merge”).
  - **A próbakészlet** a változatok előtt készült. A `plan.v1` válaszaiból csak a böngészős próbák hármát
    ismertem (d01, d09, d21).
  - **A modellt a felhasználó kézi tesztje alatt nem futtatom:** ugyanaz az Ollama szolgálná ki mindkettőt.
- 2026-12-17 21:32, vezénylő: **elnapolva** a felhasználó döntésével („plan.v2 napoljuk el”, STATUS Q206).
  - **Ami kész, és a `fix/t-55-plan-v2` ágon marad** (`176d88f`, nincs PR): a próbakészlet
    (`spikes/plan-prompt/probes.yaml`, 24 üzenet, fele félretéve), a három változat (`p1`–`p3`) és a `plan.v2`
    bekötése teszttel előbb, ideiglenesen a `p2` tartalmával. Modellel nem mértem semmit.
  - **Ami hiányzik:** a próbák futtatása a valódi modellel, a változat kiválasztása, az értékelés teljes újramérése
    (kb. 85 perc) és a teljes ellenőrzés.
  - **Az AC-6 szerint** a megfigyelés a README korlátai és a „Továbbfejlesztés” között marad; a `main` a `plan.v1`-et
    használja.
