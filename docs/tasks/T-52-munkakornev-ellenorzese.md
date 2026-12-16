# T-52 – A tervező munkakörneve csak akkor pontos keresőkifejezés, ha az üzenetben szerepel

| Mező | Érték |
|---|---|
| Fázis | F5 (az első böngészős próba után, STATUS Q136) |
| Szelet | leadás előtti javítás (STATUS Q198) |
| Méret | S (a kód), M a teljes újraméréssel |
| Típus | solo (a vezénylő csinálja, teszttel előbb) |
| Függ ettől | T-05, T-06, T-44 |
| Állapot | in_progress |
| Ág | `fix/t-52-munkakornev` |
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

## A megoldás

A modell javasol, a kód dönt (PRINCIPLES 2). A tervező munkakörneve két úton mehet a keresőbe:

- **Ha a szavai a felhasználó üzenetében vannak** (ragozva is, `job_title_in_text`, Q96), pontos
  keresőkifejezés, ahogy eddig (`exact_terms`).
- **Ha nincsenek benne,** csak javaslat (`proposed_terms`, új bemenete a `search_esco`-nak). Akkor nevez meg
  foglalkozást, ha a keresés is megtalálta azt a foglalkozást. A „recepciós” a bolti eladó leírására nem volt a
  keresés találatai között, ezért kiesik.

**Miért nem az egyszerűbb szabály** (a Q198 első változata: üzenetben nem szereplő név sosem pontos kifejezés)?
A tesztek mutatták meg: 15 meglévő teszt bukott tőle (14 API-teszt és egy CV-illesztési teszt). Mind egy
munkakörnév nélküli leírást küld („Valakit keresek a konyhára, aki ételeket készít”), amelyre a tervező jogosan
mondja, hogy „szakács”. Az egyszerű szabály ezt a jogos átfogalmazást is eldobná. A szűkebb szabály megtartja, ha a
keresés egyetért vele. Így a régi T-06 AC-18 teszt változatlan maradt.

A prompt nem változik: egy prompt-csere külön mérést kérne, és a hibát a kódnak kell kizárnia, nem a modellnek.

**Nyitott, nem része a kártyának:** a `cv_match` és az `interview_prep` a tervező munkakörnevével keres (`_query`).
Az értékelés C, D, E és F kérdéseiben a név mindig benne van az üzenetben; hibát itt nem láttunk.

## Elfogadási kritériumok

- **AC-1:** Ha a tervező munkakörneve nincs az üzenetben, és a keresés nem találta meg a foglalkozását, nem
  nevez meg semmit. Az ítélet nem `exact`, a foglalkozás nincs a lehetőségek között, és a kérdés ugyanaz, mint
  munkakörnév nélkül (`test_a_misread_title_that_the_search_did_not_find_is_no_exact_term`; a javítás előtt bukott).
- **AC-2:** Az üzenetben szereplő (akár ragozott) munkakörnév pontos keresőkifejezés marad, akkor is, ha a keresés
  nem találta meg (`test_a_title_in_the_message_is_an_exact_term_even_if_the_search_did_not_find_it`).
- **AC-3:** Ha a keresés is megtalálta, a félreolvasott név a lista élére kerül, és a rendszer kérdez (a T-06
  AC-18 tesztje változatlan). A „módosítom” (`reselect`) korábbi foglalkozása pontos keresőkifejezés marad.
- **AC-4:** A `search_esco` szerződése az új, kulcsszavas `proposed_terms` paraméterrel bővül (alapérték: üres;
  DESIGN 7); a szerződéses teszt ezt is ellenőrzi.
- **AC-5:** A teljes `poe check` zöld.
- **AC-6:** Az értékelés teljes újramérése a javított kóddal (`base-1`–`base-3` és `qwen3`, kb. 158 perc, 20%
  tartalékkal 190), összevetve a T-44 eredményeivel; az `eval-f4.md` és a README frissül.
- **AC-7:** A böngészős próba ugyanazzal a lépéssorral: a kérdésben nincs recepciós, az első lehetőség a bolti eladó.
- **AC-8 (Q199):** A felület választóinak helyőrzője magyar, a naptárak és a kiemelt készségek választójában nincs
  „Select all”, és a termék felületén nincs fejlesztői eszköztár (`--client.toolbarMode viewer`).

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
- 2026-12-16 23:00–23:55, vezénylő (a felhasználó döntése: Q198, Q199, „menjen most és utána mérd egész éjszaka”):
  - **Teszt előbb:** két új gráfteszt (AC-1, AC-2). Az AC-1 az eredeti kóddal bukik, az AC-2 és a régi AC-18
    zöld.
  - **Első változat:** az egyszerű szabály (`job_title_in_text`). 15 meglévő teszt bukott tőle; mind jogos
    átfogalmazásra épül (lásd fent). Ezért a szűkebb szabály lett a megoldás (`proposed_terms`); a régi tesztek
    változatlanok. Egy CV-illesztési teszt (AC-14) profil-ágának a hamis kereső eddig semmit sem adott, ott a
    kérdést csak a félreolvasott név hozta létre. Ez az ág most saját találatokat kap; a teszt elvárásai nem
    változtak.
  - **Q199:** magyar helyőrzők („Válassz egyet”, „Válassz egyet vagy többet”); `select_all=False` a két
    többválasztósnál; `--client.toolbarMode viewer` a `Dockerfile`-ban. A Streamlit 1.68 paramétereit a
    telepített változaton ellenőriztem. Teszt: `test_q199_…` és a Dockerfile CMD-tesztje; ezek a kód előtt
    készültek, de bukó állapotban nem futtattam őket (a hiányzó helyőrzőn és kapcsolón nyilvánvalóan buknának).
