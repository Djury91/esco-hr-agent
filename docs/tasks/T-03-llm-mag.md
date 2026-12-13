# T-03 – LLM-protokoll, mock háttér, prompt-betöltő, strukturált kimenet

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-01 |
| Állapot | done |
| Ág | `feat/t-03-llm-mag` |
| Design-hivatkozás | `docs/DESIGN.md` § 8 (bevezető, Promptok, 8.2 utolsó előtti sorai), 13; ADR-002, ADR-007; `local-llm` skill |

## Cél

A kód egy aszinkron `LLMClient` interfészen át hívja a modellt. A kliens érvényesíti a strukturált
kimenetet, legfeljebb egy javítást ad, és zárt hibázik. A `mock` háttér tesztenként szkriptelhető,
így minden további kártya modell nélkül tesztelhető.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/llm/__init__.py`, `base.py`, `mock.py`, `prompts.py`, `schema.py`, `factory.py`
- `src/esco_hr_agent/prompts/repair_json.v1.md`
- `tests/llm/test_client.py`, `tests/llm/test_mock_backend.py`, `tests/llm/test_prompts.py`,
  `tests/llm/test_schema.py`, `tests/support/llm.py`

Nem része a kártyának:

- Az `ollama` háttér (T-07). Egyéb promptfájlok (a saját kártyájukkal jönnek).

## Elfogadási kritériumok

- **AC-1:** `LlmRequest` (`prompt_name`, `system`, `user`, `num_predict`) és `LLMBackend` protokoll:
  `async chat(request, json_schema | None) -> RawChat`. A `RawChat` tartalmazza: `content`,
  `done_reason`, `prompt_tokens`, `output_tokens`, `queue_ms`, `duration_ms`, `server_errors`.
- **AC-2:** `LLMClient(backend).generate_structured(request, schema)` érvényes JSON-ra a Pydantic
  modellt adja `StructuredResult(value, calls)` alakban; `generate_text(request)` a szöveget
  `TextResult(text, truncated, calls)` alakban adja.
- **AC-3:** Érvénytelen JSON vagy séma esetén **egy** javító hívás megy (`repair_json.v1`: az
  előző válasz és a hiba szövege visszaküldve). Ha a javított válasz is érvénytelen,
  `LlmInvalidOutput` jön. Javítás után nincs második javítás (DESIGN 13: „Hurok”).
- **AC-4:** `done_reason == "length"` (levágott kimenet) érvénytelennek számít, és a javítási úton megy.
- **AC-5 (negatív):** Ha a háttér `LlmUnavailable`-t dob (nem elérhető, időtúllépés), a kliens
  továbbdobja; nincs javítás, nincs újrapróbálás, és **nincs átállás a mock háttérre**.
- **AC-6:** Minden hívás `LlmCallRecord`-ot ad (`prompt_name`, `prompt_tokens`, `output_tokens`,
  `queue_ms`, `duration_ms`, `repaired`, `server_errors`, `cache_hit=False`, `model`, `digest`). Ha a
  `call_log` contextvar be van állítva, a kliens ide is hozzáfűzi a rekordot (a T-05 nyomkövetése
  ezt olvassa).
- **AC-7:** `MockBackend` szkriptelhető: `MockBackend.from_responses({"plan.v1": [json1, json2]})`
  promptnévenként sorban adja a válaszokat; a lista helyett egy `callable(LlmRequest) -> str` is megadható
  (párhuzamos `Send`-ágaknál a sorrend nem rögzített, ezért ott a válasz a kérés tartalmából jön); `MockBackend.unavailable()` minden hívásra
  `LlmUnavailable`-t dob; minden hívás elérhető a `.calls` listában. A tokenszám determinisztikus:
  `ceil(karakterek száma / 2,87)`.
- **AC-8 (negatív):** Szkriptben nem szereplő promptnévre a mock hangosan hibázik
  (`UnscriptedCall`), nem ad kitalált választ.
- **AC-9:** `load_prompt("plan", 1)` a `src/esco_hr_agent/prompts/plan.v1.md` tartalmát adja,
  verzióval és SHA-256-tal; hiányzó fájl `PromptNotFound`. A `repair_json.v1.md` tartalma a
  `spikes/llm-hu-quality/fixtures/prompts/repair_json.v1.md` szövege (`{error}` helyőrzővel).
- **AC-10:** `ollama_schema(model)` a Pydantic JSON-sémát úgy adja, hogy minden `$ref` be van
  építve (nincs `$defs`).
- **AC-11:** `create_llm(settings)`: `llm_backend="mock"` esetén `MockBackend`-et (üres szkripttel)
  ad (a `demo` és a `loadtest` módhoz a T-25 ad szkript nélkül is válaszoló háttért), `ollama` esetén a T-07 háttérre hivatkozik; ha a T-07 még nincs meg, `NotImplementedError`.

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/llm/test_mock_backend.py` | a típusok mezői | mock |
| AC-2 | `tests/llm/test_client.py` | érvényes JSON; szabad szöveg | mock |
| AC-3 | `tests/llm/test_client.py` | rossz JSON → javítás sikerül; kétszer rossz → `LlmInvalidOutput`; a mock pontosan 2 hívást lát | mock |
| AC-4 | `tests/llm/test_client.py` | `done_reason="length"` | mock |
| AC-5 | `tests/llm/test_client.py` | `unavailable()`; nincs javító hívás; nincs mock-átállás | mock |
| AC-6 | `tests/llm/test_client.py` | rekord mezői; javított hívás `repaired=True`; `call_log` | mock |
| AC-7 | `tests/llm/test_mock_backend.py` | sorrend; függvény mint válasz, párhuzamos hívásokkal; `.calls`; token-képlet | mock |
| AC-8 | `tests/llm/test_mock_backend.py` | szkriptlen prompt | mock |
| AC-9 | `tests/llm/test_prompts.py` | betöltés; hash; hiányzó fájl; `repair_json.v1` | mock |
| AC-10 | `tests/llm/test_schema.py` | beágyazott modell `$ref` nélkül | mock |
| AC-11 | `tests/llm/test_client.py` | `mock` és `ollama` beállítás | mock |

Fixture: `tests/support/llm.py` ad egy `scripted_client(responses)` segédet.

## Megjegyzések az implementálónak

- Kiindulás (másolni): `spikes/llm-hu-quality/fixtures/schemas.py::ollama_schema`;
  `spikes/llm-hu-quality/run.py` (érvényesítés és javítás, a `validate` függvény);
  `spikes/reverse-matching/method_a.py::call` a javító hívás alakjához.
- A javító hívás üzenetei: az eredeti üzenetek + `assistant` (hibás válasz) + `user` (a
  `repair_json.v1` szövege, `{error}` kicserélve). A `num_predict` ugyanaz.
- A prompt-fájl csomagadat; `importlib.resources`-szel olvasd, hogy a Docker-képben is működjön.
- Az időkorlát és az 5xx-újrapróbálás a T-07 dolga, nem ezé.

## Napló

- 2026-12-13, implementáló (solo): a tesztek előbb, aztán a kód; `poe check` zöld (226 teszt). A hívás-rekord kapott egy `outcome` mezőt (`ok`/`invalid`/`unavailable`), az `LlmRequest` egy `history` mezőt a javító hívás üzeneteihez, a háttér `model`/`digest` tulajdonságokat. A wheel tartalmazza a `prompts/repair_json.v1.md`-t. Leggyengébb pont: a `repair_text` a Pydantic hibaüzenetét adja vissza a modellnek, és egyedi validátor hibaüzenete tartalmazhat bemeneti értéket; javítás: a validátorok üzenete ne idézze a bemenetet (T-16/T-18 sémáinál ellenőrizni).
- 2026-12-13 – átnézés (code-reviewer) és javítás (vezénylő): szigorú JSON- és típusellenőrzés (`strict_json.py`); a modell által kitalált kulcsnév nem kerül a hibaüzenetbe; `LlmContextOverflow`; `TextResult.truncated`; a megkülönböztetett unió sémájában sem marad hivatkozás. Próba: a mérésekből megmaradt 571 érvényes valódi modellválaszt az új ellenőrzés is mind elfogadja.
