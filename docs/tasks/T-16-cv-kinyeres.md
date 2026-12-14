# T-16 – CV-készségkinyerés sorhivatkozással és folytató hívással

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | normál |
| Függ ettől | T-03, T-15 |
| Állapot | new |
| Ág | `feat/cs-06-cv-kinyeres` |
| Design-hivatkozás | `docs/DESIGN.md` § 8.1 (`extract_skills.v3`), 9.1, 13 (Hurok, `partial`), 14.2; ADR-013 (1. döntés) |

## Cél

Egy maszkolt, számozott CV-ből a modell sorhivatkozásos készséglistát ad, a kód pedig minden hibás elemet
eldob. Ha a 15-ös korlát elfogy, egy folytató hívás dolgozza fel a hivatkozatlan sorokat.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/extraction/__init__.py`, `extraction/extract.py`, `extraction/schemas.py`
  (DESIGN 17: a CV-kinyerés az `extraction/` csomag)
- `src/esco_hr_agent/prompts/extract_skills.v3.md`
- `src/esco_hr_agent/guards/limits.py`: csak annyi, hogy a helyőrző mintája (`_PLACEHOLDER`) nyilvános legyen
- `tests/cv/__init__.py`, `tests/cv/test_extraction.py`, `tests/cv/test_extraction_drops.py`,
  `tests/cv/test_extraction_continuation.py`, `tests/support/extraction.py`, `tests/fixtures/cv_small.json`

Nem része a kártyának:

- Gyorsítótár (T-17), ESCO-normalizálás és lefedettség (T-18), a csomópont (T-19).

## Elfogadási kritériumok

- **AC-1:** A séma: `{"skills": [{"line": int, "hu_term": str, "en_term": str}]}`, legfeljebb 15 elem
  (`SkillRef`, `ExtractionLines`); az Ollama-séma `maxItems=15`-tel. A hívás `num_predict=640`. Más kulcs tilos, a
  `line` legalább 1, a két kifejezés nem lehet üres és nem állhat csak szóközből (érvénytelen kimenet, AC-11).
- **AC-1b (belépési pont):** `async extract(cv: MaskedCv, llm: LLMClient) -> ExtractionResult` az `extraction/extract.py`-ban.
  Mindkét hívás és a javításuk prompt-neve `extract_skills.v3`.
- **AC-2:** A prompt a számozott sorokat `<cv>…</cv>` közé teszi, adatként (a T-04 `tagged` függvényével); az utasítás kimondja a magyar
  kimenetet (`hu_term`) és az angol megfelelőt (`en_term`). A prompt fájl a
  `spikes/llm-hu-quality/fixtures_v3/prompts/extract_skills.v3.md` tartalma (verzió: `v3`). A felhasználói üzenet pontosan
  `tagged("cv", "\n" + numbered_prompt_text(cv) + "\n")` (az M1 ezt az alakot mérte). **Az injekciógyanús sor nincs benne**,
  a többi sor a saját sorszámát tartja meg (DESIGN 14.2/4). A fejléc- és a helyőrzős sor az első hívásban benne van.
- **AC-3:** A kód kidobja az elemet, ha: a `line` nem létezik; a sor helyőrzőt tartalmaz (`[NÉV_1]`…); a
  sor injekciógyanús; vagy az (azonos sor, azonos normalizált `hu_term`) pár ismétlés. Az eldobások
  okonként számolva a `drops`-ban (`invalid_line`, `placeholder`, `injection`, `duplicate`). Az okok ebben a sorrendben
  dőlnek el, elemenként egy; mind a négy kulcs mindig megvan (0 is). Helyőrzőnek számít az is, ha maga a `hu_term` vagy az
  `en_term` tartalmaz helyőrzőt. Az ismétlés a két hívás között is ismétlés. A `hu_term` normalizálása: az
  `esco.catalogue.normalise_label`.
- **AC-4 (negatív):** Egy injekciós CV-sorra hivatkozó modellválasz (a mock ilyet ad): az elem kiesik,
  `drops["injection"] == 1`, és a sor nem szerepel a `mentions`-ben.
- **AC-5:** Minden megtartott elem `ExtractedMention`-né lesz (`extraction/schemas.py`): `line`, `text`: a **sor szövege a
  CV-ből** (nem a modelltől; szó szerinti), `hu_term`, `en_term`; a modell sorrendjében, előbb az első hívásé. Ítélet és
  jelöltlista nincs rajta: a `domain.Mention`-t a T-18 építi belőle.
- **AC-6:** Ha az érvényes (az eldobás előtti, érvényesített) válasz pontosan 15 elemet ad, és van olyan sor,
  amelyre nem hivatkozott, **egy** folytató hívás indul, amely minden hivatkozatlan sort megkap, az eredeti
  sorszámmal, kihagyva a fejléc-, helyőrzős és injekciós sorokat (ADR-013). A folytató hívás
  `num_predict=640`. Hivatkozott az a sor, amelynek a száma a validált első válaszban szerepel, akkor is, ha az elemet a
  kód eldobta. A folytató hívás üzenete ugyanaz az alak (`tagged`), csak ezekkel a sorokkal.
- **AC-7:** Kevesebb mint 15 elemnél, vagy ha nincs hivatkozatlan sor, folytató hívás nincs. Soha nem
  indul második folytató hívás; ha a második válasz is 15 elemű és marad olvasatlan sor, azok
  szerepelnek az `unread_lines`-ban (a `status` ekkor is `ok`). Ha a második válasz 15-nél kevesebb elemű, az
  `unread_lines` üres: a modell látta az összes sort.
- **AC-8 (negatív):** Ha a folytató hívás `LlmUnavailable`, `LlmInvalidOutput` vagy `LlmContextOverflow`: az első válasz
  megmarad, `status == "partial"`, a folytató hívásnak szánt összes sor az `unread_lines`-ban. Ha az **első** hívás
  hibázik (ugyanez a három hiba): `status == "llm_error"` (nem 0% lefedettség), a `mentions` és az `unread_lines` üres.
  Más kivételt (például a mock `UnscriptedCall`-ját) a kód nem nyel el.
- **AC-9 (negatív):** Üres vagy csak fejléc/helyőrző sorokból álló CV: `status == "unreadable"`, 0 LLM-hívás.
  Ugyanez, ha a fejlécen és a helyőrzősön kívül csak injekciógyanús sor van. Egy érvényes, üres válasz viszont `ok`, 0 említéssel.
- **AC-10:** Az eredmény `ExtractionResult(status, mentions, unread_lines, drops, calls)`, fagyasztott Pydantic-modell, amely
  a `model_dump_json` és a `model_validate_json` után önmagával egyenlő (T-17). A `calls` **minden** hívás rekordja, a
  javításoké és a hibásaké is, sorrendben: javítás nélkül `ok` mellett 1 vagy 2, legfeljebb 4.
- **AC-11:** A hívások a T-03 kliensen át mennek; érvénytelen JSON egyszeri javítással (a javítás nem
  számít folytató hívásnak).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1, AC-1b | `tests/cv/test_extraction.py` | séma; 16 elemű válasz és üres kifejezés érvénytelen | mock |
| AC-2 | `tests/cv/test_extraction.py` | a prompt szövege: címke, sorszámok; az injekciós sor hiányzik, `</cv>` a sorban nem zár | mock |
| AC-3 | `tests/cv/test_extraction_drops.py` | négy eldobási ok; számlálók | mock |
| AC-4 | `tests/cv/test_extraction_drops.py` | injekciós sorra hivatkozás | mock |
| AC-5 | `tests/cv/test_extraction.py` | a sor szövege a CV-ből, nem a modelltől | mock |
| AC-6 | `tests/cv/test_extraction_continuation.py` | 15 elem → folytatás; a folytató prompt sorai | mock |
| AC-7 | `tests/cv/test_extraction_continuation.py` | 14 elem; nincs hivatkozatlan sor; második válasz is 15 | mock |
| AC-8 | `tests/cv/test_extraction_continuation.py` | folytatás hibája; első hívás hibája | mock |
| AC-9 | `tests/cv/test_extraction.py` | üres CV | mock |
| AC-10 | `tests/cv/test_extraction.py` | `calls` hossza, hibás és javító hívással is; JSON oda-vissza | mock |
| AC-11 | `tests/cv/test_extraction.py` | javítás egy hívásnál | mock |

Fixture: `tests/fixtures/cv_small.json` — egy 12 soros szintetikus `MaskedCv` (kitalált tartalom, nem az M1
CV-k); a mock-szkriptek a tesztben vannak.

## Megjegyzések az implementálónak

- Kiindulás (másolni): `spikes/reverse-matching/method_a.py` (`call`, `run`, `kept_items`, `normalise`,
  a folytatás indítási feltétele); séma: `spikes/llm-hu-quality/fixtures_v3/schemas_v3.py` (`SkillRef`,
  `ExtractionLines`, `numbered`).
- Az M1 12 CV-je fejlesztői készlet: tesztfixture-be nem kerülhet (ADR-013). Írj új, rövid szintetikus CV-t.
- Pontosítás: a DESIGN 8.1 szerint a prompt tokenszáma `374 + karakter / 2,87`; a T-07 becslője ezt
  használja a hívás előtti `num_ctx`-ellenőrzéshez.
- A folytató hívás időkorlátja 180 s, az elsőé 220 s (T-07 képlete adja; nem itt kell kódolni).

## Napló

- 2026-12-14, vezénylő: a kártya pontosítva a kész kód alapján, a tesztek előtt. A legfontosabb: az injekciógyanús sor az
  első promptba sem kerül (ezt a DESIGN 14.2 és az ADR-013 mondja, a kártya nem mondta); a `LlmContextOverflow` is zárt
  hibázás; a `calls` a javításokat is tartalmazza (az eredeti „1 vagy 2” ellentmondott a T-03 kliensnek); a
  `domain.Mention` ítéletet is kér, ezért a kinyerés saját, ítélet nélküli típust ad.
