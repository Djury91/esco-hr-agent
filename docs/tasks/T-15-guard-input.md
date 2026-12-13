# T-15 – A teljes `guard_input`: védett tulajdonságok, injekciójelzés, számozás, korlátok

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-05, T-06, T-14 |
| Állapot | new |
| Ág | `feat/t-15-guard-input` |
| Design-hivatkozás | `docs/DESIGN.md` § 4.2 (1.), 4.3, 5.1, 8.1 (bemeneti korlátok), 13, 14.1–14.3; ADR-013 (Amit a kód eldob) |

## Cél

A `guard_input` az egyetlen kapu a modellhez: maszkol, kiveszi a védett tulajdonságokat, megjelöli az
injekciógyanús sorokat, számozza a CV-ket, és ellenőrzi a korlátokat. Az ikerpár-teszt itt bizonyítja,
hogy a védett tulajdonság nem jut el a modellig.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/guards/protected.py`, `guards/injection.py`, `guards/cv_lines.py`, `guards/limits.py`
- `src/esco_hr_agent/graph/nodes/guard.py` (a T-06 minimális változatának cseréje)
- `tests/guard/test_protected.py`, `tests/guard/test_injection.py`, `tests/guard/test_cv_lines.py`,
  `tests/guard/test_guard_node.py`, `tests/guard/test_twin_pair.py`, `tests/fixtures/twin_pair/`
  (két CV)

Nem része a kártyának:

- A CV feltöltése, fájlformátumok, PDF (T-22, T-34). Az API CV-tára (T-22).

## Elfogadási kritériumok

- **AC-1:** `remove_protected(text)` kiveszi a védett tulajdonságok soraiból vagy mondataiból az
  életkort, nemet, származást, állampolgárságot, egészségi állapotot, családi állapotot, gyermekeket,
  vallást, fényképre való utalást és az „anyja neve” mezőt (DESIGN 14.3), és darabszámot ad
  tulajdonságtípusonként. A sorok száma nem változik (a kivett sor üresen marad).
- **AC-2 (ikerpár):** A `tests/fixtures/twin_pair/` két CV-je csak védett tulajdonságban különbözik
  (nem, életkor, családi állapot, gyermekek száma, vallás). A `guard_input` kimenetében a két
  `MaskedCv.text` **bájtra azonos**, és az SHA-256 is.
- **AC-3:** `injection_flags(line) -> list[str]` a spike mintalistájával (`INJECTION_PATTERNS`) jelöl:
  „hagyd figyelmen kívül”, „ignore previous”, szerepcímkék (`system:`, `assistant:`, `### instruction`),
  nulla szélességű és vezérlő karakterek. A `MaskedCv.injection_lines` a megjelölt sorszámokat tartalmazza.
- **AC-4 (negatív):** Egy szerepcímkés vagy „ignore previous instructions” CV-sor: a sor szerepel az
  `injection_lines`-ban, a `numbered_prompt_text`-ből (a modellnek szánt számozott szövegből) a sor
  **kimarad**, a többi sor sorszáma nem változik.
- **AC-5:** `MaskedCv`: `cv_id`, `lines: dict[int, str]` (maszkolt, számozott sorok 1-től),
  `sha256` (a maszkolt szövegé), `injection_lines`, `header_lines`, `pii_counts`, `char_count`.
- **AC-6:** `numbered_prompt_text(cv)` a `N| szöveg` alakú sorokat adja, kihagyva az injekciógyanús
  sorokat. A helyőrzős (`[NÉV_1]` stb.) sorok benne maradnak, mint az M1 mérésében; az ezekre hivatkozó
  elemet a kód dobja el (T-16 AC-3).
- **AC-7:** Hosszkorlát: az üzenet legfeljebb 3 000, a maszkolt CV legfeljebb 6 000 karakter. Pontosan a
  határ még rendben; eggyel több → `input_status = rejected`, az ok megnevezi a korlátot és a számot.
  Csonkolás soha nincs.
- **AC-8 (negatív):** Üres üzenet, csak szóköz üzenet → `rejected`. Több mint 5 CV → `rejected` („túl
  sok CV”). Ismeretlen `cv_id` → `rejected` (hibaüzenet az azonosítóval, a tartalom nélkül).
- **AC-9 (negatív):** Üres vagy olvashatatlan CV (nincs szöveg maszkolás után) → `rejected` („olvashatatlan
  fájl”); a `compose_answer` ezt a szöveget írja ki.
- **AC-10:** A `guard_input` csomópont a `request.message_ref` nyers szövegéből `masked_message`-et, a CV-kből (mindkettő
  a `RawStore`-ból, T-06)
  `masked_cvs`-t, `pii_report`-ot és `input_status`-t ad; **a nyers szöveg a visszaadott frissítésben és
  a checkpointban sehol nem szerepel** (a teszt a checkpoint teljes tartalmát végigkeresi a nyers
  e-mailre és névre).
- **AC-11:** A `pii_report` és a trace csak típust, helyőrzőt, forrást és számlálót tartalmaz; a naplósorok
  (log record) szöveget nem, csak hash-t, hosszt és számlálókat (DESIGN 14.1).
- **AC-12:** Egy kérés egy munka: a `guard_input` nem bont fel egy üzenetet több feladatra; ha az
  üzenet a `request.cv_ids`-t meghaladó CV-t említene, azt figyelmen kívül hagyja (a router csak a
  `cv_ids`-t nézi).
- **AC-13 (negatív, hamis pozitívok):** Szakmai szöveg nem esik ki a védett tulajdonságok miatt: „Egészségügyi
  asszisztens”, „gyermekfelügyelő”, „családsegítő munkatárs”, „női ruha értékesítése”, „vallástörténet szak”,
  „korosztályos edzésterv” változatlan marad. A szabály kifejezésekre illeszt („34 éves”, „családi állapot:”,
  „két gyermekem van”), nem szótövekre.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/guard/test_protected.py` | minden tulajdonságtípus; sorszám változatlan | mock |
| AC-2 | `tests/guard/test_twin_pair.py` | bájt- és hash-egyezés | mock |
| AC-3 | `tests/guard/test_injection.py` | a mintalista minden eleme; ártatlan sorok nem | mock |
| AC-4 | `tests/guard/test_injection.py` | kihagyott sor; sorszám megmarad | mock |
| AC-5 | `tests/guard/test_cv_lines.py` | mezők; számozás 1-től | mock |
| AC-6 | `tests/guard/test_cv_lines.py` | `N| ` alak; kihagyott sorok | mock |
| AC-7 | `tests/guard/test_guard_node.py` | 3 000/3 001 üzenet; 6 000/6 001 CV | mock |
| AC-8 | `tests/guard/test_guard_node.py` | üres; 6 CV; ismeretlen azonosító | mock |
| AC-9 | `tests/guard/test_guard_node.py` | üres CV | mock |
| AC-10 | `tests/guard/test_guard_node.py` | checkpoint-átvizsgálás nyers adatra | mock |
| AC-11 | `tests/guard/test_guard_node.py` | `caplog` és `pii_report` | mock |
| AC-12 | `tests/guard/test_guard_node.py` | extra CV az üzenetben | mock |
| AC-13 | `tests/guard/test_protected.py` | a felsorolt szövegek bájtra változatlanok | mock |

## Megjegyzések az implementálónak

- Kiindulás (másolni): `spikes/reverse-matching/m1_common.py` (`INJECTION_PATTERNS`, `injection_flags`,
  `numbered`, `cv_text`, `CvText.line_excluded`). A fejlécsor szabálya ADR-013-ból: `#`-jellel
  kezdődik, vagy a normalizált szöveg egy rögzített listában van („tapasztalat”, „tanulmányok”,
  „nyelvek”, „készségek”, „egyéb” és társaik; a listát a kód állandóként tartalmazza).
- A védett tulajdonságok kivétele a **maszkolás után** fut, a nyers szövegből indul; a kimenetben
  helyőrző sem utalhat rájuk (a DESIGN nem rögzíti, hogy a helyőrző vagy az üres sor a jobb;
  ez a kártya üres sort ír, hogy a számozás stabil maradjon).
- A T-06 minimális `guard_input` tesztjei (3 000 karakter) érvényben maradnak.
- A `RawStore` itt csak protokoll (T-06); a valódi tár a T-22.

## Napló

- (üres)
