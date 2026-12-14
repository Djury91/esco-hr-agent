# T-20 – Hivatkozás-ellenőrző (citation checker)

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-01 |
| Állapot | new |
| Ág | `feat/cs-05-vedelem` |
| Design-hivatkozás | `docs/DESIGN.md` § 8.3, 14.3 (tiltott kifejezések), 13; PRINCIPLES 4 |

## Cél

A modell összefoglalójából csak az a mondat marad, amelynek van ellenőrizhető forrása. Egy tiszta
függvény bontja mondatokra a szöveget, és az öt feltétel szerint tart meg vagy dob el, okkal.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/guards/citations.py` (DESIGN 17: a hivatkozás-ellenőrzés a `guards/` csomagban van)
- `tests/guard/test_citations.py`, `tests/guard/test_sentence_split.py`

Nem része a kártyának:

- Az összefoglaló prompt és a tények összeállítása (T-21).

## Elfogadási kritériumok

- **AC-1:** `split_sentences(text) -> list[str]`. Mondathatár: `.`, `!`, `?` vagy `…`, ha szóköz és
  nagybetű, számjegy vagy `[` követi; és a sortörés.
- **AC-2:** Nem határ: a tizedesjegy (`2,5`; `3.5`) és a rögzített rövidítések: „pl.”, „kb.”, „stb.”,
  „ún.”, „ill.”, „max.”, „min.”.
- **AC-3:** A mondatvégi írásjel **után** álló `[n]` az előző mondathoz tartozik („…tapasztalat. [3]”).
- **AC-4:** `check_summary(text, facts) -> CheckResult(kept, dropped, kept_text)`; a `facts` az
  `{n: szöveg}` szótár (a promptba adott tények). A mondat marad, ha **mind az öt** igaz: van benne legalább
  egy `[n]`; minden `[n]` létezik a `facts`-ben; a benne lévő minden szám (a hivatkozások kivételével)
  előfordul valamelyik hivatkozott tény szövegében; írásjellel végződik; nincs benne tiltott kifejezés.
- **AC-5 (negatív):** Minden elvetett mondat `Drop(sentence, reason)`-t kap, az ok pontosan egyike:
  `no_citation`, `unknown_citation`, `unsupported_number`, `truncated`, `forbidden_phrase`. Ha több ok is
  igaz, az első a fenti listasorrend szerinti, `Drop.reason`; az összes ok `Drop.all_reasons`-ban.
- **AC-6 (negatív, L1-eset):** „A jelölt a kötelező készségek 2/4 részét tartalmazza [4].” ahol a [4] egy
  készség neve: a `2/4` számai nincsenek a [4] tényben → `unsupported_number`.
- **AC-7 (negatív):** Tiltott kifejezések (kis- és nagybetűtől függetlenül, ragozva is): „elutasít”,
  „alkalmatlan”, „nem javasolt”; pl. „Javasolt az elutasítás [2].” → `forbidden_phrase`.
- **AC-8 (negatív):** Félbeszakadt utolsó mondat (nincs záró írásjel; „A jelölt tapasztalata [1] és a”) →
  `truncated`.
- **AC-9:** A felhasználónak szóló üzenet: ha maradt mondat és N > 0 elvetés: „Az összefoglalóból N mondatot
  kihagytam, mert nem volt mögötte ellenőrizhető forrás.”; ha egy sem maradt: „Az összefoglalót nem
  tudtam forrással alátámasztani, ezért csak a táblázatot mutatom.” (`notice(kept, dropped)`).
- **AC-10:** Az elvetett mondat szövege csak a `Drop`-ban (a fejlesztői nyomkövetésbe) van; a `notice` és a
  `kept_text` nem tartalmazza.
- **AC-11:** Üres szöveg: `kept == []`, `dropped == []`, és a „nem tudtam alátámasztani” üzenet.
- **AC-12 (garancia):** Egy tulajdonság-alapú teszt (`hypothesis` nélkül, véletlen mondatkeverékkel,
  rögzített seeddel): a `kept_text` minden mondata az öt feltételnek megfelel.
- **AC-13 (betűvel írt szám):** A számnév ugyanolyan szám, mint a számjegy, a mondatban és a tényben is:
  kettő/két … tíz, a tízesek, a száz, és az összetételeik, raggal vagy utótaggal is („négyből”, „nyolcéves”,
  „tizenkét fős”). „8 év tapasztalat [1]” megmarad, ha a tény „nyolc éve dolgozom”; „mind a négy készséget
  ellenőrizték [2]” → `unsupported_number`, ha a [2] egy készség neve. Az „egy” nem számít számnak (névelő).
- **AC-14 (hivatkozásalakok):** `[2][3]`, `[2], [3]` és `[2, 3]` ugyanaz a két hivatkozás; mindegyiknek léteznie kell.
  Minden más alak (`[2-4]`, `[x]`, `[]`, `(2)`) nem hivatkozás.
- **AC-15 (a bizonytalan határ határ):** Ha a bontás kihagy egy határt, egy forrás nélküli állítás a szomszéd
  hivatkozása mögé bújik. Ezért határ: a hivatkozással záruló mondat írásjele után (`[1].`) akkor is, ha kisbetű vagy
  szóköz nélkül nagybetű jön; a nagybetű előtti nyitó jel (`„`, `(`, `–`, `*`) nem rejti el a határt; a „stb.”
  után nagybetű jön.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/guard/test_sentence_split.py` | `.`, `!`, `?`, `…`; sortörés; kisbetű után nincs határ | mock |
| AC-2 | `tests/guard/test_sentence_split.py` | tizedesjegy; hét rövidítés | mock |
| AC-3 | `tests/guard/test_sentence_split.py` | `. [3]` | mock |
| AC-4 | `tests/guard/test_citations.py` | egy-egy eset mind az öt feltételre, plusz minden igaz | mock |
| AC-5 | `tests/guard/test_citations.py` | mind az öt ok; több ok együtt | mock |
| AC-6 | `tests/guard/test_citations.py` | L1-eset | mock |
| AC-7 | `tests/guard/test_citations.py` | három kifejezés, ragozva | mock |
| AC-8 | `tests/guard/test_citations.py` | levágott mondat | mock |
| AC-9 | `tests/guard/test_citations.py` | két üzenet | mock |
| AC-10 | `tests/guard/test_citations.py` | szöveg nincs az üzenetben | mock |
| AC-11 | `tests/guard/test_citations.py` | üres | mock |
| AC-12 | `tests/guard/test_citations.py` | véletlen keverék | mock |
| AC-13 | `tests/guard/test_citations.py` | számnév a mondatban, a tényben, mindkettőben; „egy” | mock |
| AC-14 | `tests/guard/test_citations.py` | három érvényes alak; négy nem hivatkozás | mock |
| AC-15 | `tests/guard/test_sentence_split.py`, `test_citations.py` | elrejtett határok; a forrás nélküli fél kiesik | mock |

## Megjegyzések az implementálónak

- A számot a reguláris `\d+(?:[.,]\d+)?` jelöli; a `[n]` hivatkozás számai kimaradnak; a tény szövegében
  ugyanígy kell számot keresni (a `2,5` és a `2.5` ugyanaz: normalizáld a tizedesjelet).
- „Ragozva is” a tiltott kifejezés tövére egyezést jelent (`elutasít`, `alkalmatlan`, `nem javasolt`);
  a szótár állandó a kódban. Pontosítás: a DESIGN a „ragozva” kérdést nem mondja ki; a töves egyezés a
  szigorúbb, ezt választja a kártya. Ugyanide tartozik az elváló igekötő („utasítsa el”, „el kell
  utasítani”) és a „nem javaslom / nem javasolható / nem alkalmas / nem ajánlott”.
- A valódi gemma3-kimenetek mintája: `spikes/llm-hu-quality/rating_items.json` (hat összefoglaló). Ezekben van
  `[2], [3], [4]`, `[2][3][4]`, mondat közbeni hivatkozás („A B jelölt raktárvezetőként [1] dolgozik”) és betűvel
  írt szám. A teszt ezekből is vegyen mintát.
- **Ismert korlát** (nem a kártya dolga): egy mondaton belül a hivatkozás nélküli tagmondat („…[1], és kiváló
  vezető.”) megmarad, mert a DESIGN mondatonként legalább egy hivatkozást kér. Az F4 hűség-ellenőrzése méri.
- Az `Answer.dropped_count` és az okok a T-21-ben kerülnek az állapotba.

## Napló

- 2026-12-14, vezénylő: a kártya pontosítva a tesztek előtt (AC-13–AC-15), a hat valódi gemma3-összefoglaló alapján. Ok: a csak számjegyet figyelő szabály átengedné a „mind a négy készséget ellenőrizték [2]” mondatot, a kihagyott mondathatár pedig egy forrás nélküli állítást.
