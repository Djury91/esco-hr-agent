# T-07 – Ollama-háttér és a kliens szabályai

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-01, T-03 |
| Állapot | implemented |
| Ág | `feat/cs-08-modell-es-api` |
| Design-hivatkozás | `docs/DESIGN.md` § 8 (Beállítások), 8.1 (időkorlát), 8.2, 13; ADR-007, ADR-012; `local-llm` skill |

## Cél

A termék valódi modellt is hívhat Ollamán át, a DESIGN 8.2 szabályaival: sor, hívásonként számolt
időkorlát, egy újrapróbálás 5xx-re, zárt hibázás mindenre más, bemelegítés és digest-ellenőrzés.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/llm/ollama.py`, `llm/factory.py` (az `ollama` ág bekötése)
- `tests/llm/test_ollama_backend.py`, `tests/llm/test_timeout.py`, `tests/llm/test_ollama_real.py`
  (`llm` jelölő)

Nem része a kártyának:

- A kalibrációs mérés (T-37). Az Ollama-konténer (T-28).

## Elfogadási kritériumok

- **AC-1:** `OllamaBackend(settings, transport=None)` a `POST /api/chat` végpontot hívja,
  `stream=false`, `format` = a JSON-séma (T-03 `ollama_schema`), `keep_alive=-1`, és ezeket az
  opciókat küldi: `temperature=0`, `seed=42`, `num_ctx=4096`, `num_thread=4`, `num_predict` a kérésből.
  `use_mmap` csak akkor megy, ha a beállításban meg van adva.
- **AC-2:** `call_timeout_s(prompt_tokens, num_predict, prefill_tps=36, decode_tps=8.8)` =
  `2 × (prompt / prefill + num_predict / decode)`, 10 másodpercre felfelé kerekítve, legalább 30 s
  (ADR-012). A DESIGN 8.1 táblázatának hat sora: (501, 120) → 60; (263, 80) → 40; (1 232, 640) →
  220; (619, 640) → 180; (342, 400) → 110; (772, 240) → 100.
- **AC-3 (negatív):** Ha a `prompt_tokens_becslés + num_predict > num_ctx`, a hívás el sem indul,
  `LlmContextOverflow` jön (a becslő cserélhető; alap: `ceil(karakter / 2,87)`).
- **AC-4:** Az időkorlát a kiküldéskor indul, nem a sorba állásnál. Három párhuzamos hívás
  `ollama_num_parallel=1` mellett sorban fut; a várakozás a `queue_ms` mezőbe kerül.
- **AC-5:** HTTP 5xx-re **egy** azonnali újrapróbálás ugyanazzal a kéréssel. A második 5xx után
  `LlmUnavailable`, javítási kísérlet nélkül. Minden 5xx bekerül a hívásrekord `server_errors`
  listájába (kód, hibaüzenet, elvesztett idő).
- **AC-6 (negatív):** Időtúllépés, kapcsolati hiba, 4xx: `LlmUnavailable`, újrapróbálás nélkül.
- **AC-7:** A hívásrekord az Ollama számlálóiból: `prompt_eval_count`, `eval_count`,
  `prompt_eval_duration`, `eval_duration`, `load_duration` (a terheléses teszt prefill/decode arányához).
- **AC-8:** `warm_up()` egy rövid hívás; `is_ready()` csak ezután igaz. Induláskor a `/api/tags`
  digestje összevetve a beállítottal; eltérés esetén `is_ready()` hamis, és az ok megnevezi a címkét
  és a két digestet.
- **AC-9 (valódi modell):** Egy valódi `plan.v1` hívás a futó Ollamán érvényes választ ad.
  Kézi parancs: `uv run poe test-llm` (egyszerre csak egy valódi-modelles futás).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/llm/test_ollama_backend.py` | `httpx.MockTransport`: a kérés törzse; `use_mmap` nincs/van | mock |
| AC-2 | `tests/llm/test_timeout.py` | a hat DESIGN-sor; 30 s alsó korlát; kerekítés | mock |
| AC-3 | `tests/llm/test_ollama_backend.py` | túl hosszú prompt; a mock transport nem kap kérést | mock |
| AC-4 | `tests/llm/test_ollama_backend.py` | 3 egyidejű hívás; `queue_ms`; időkorlát-kezdet | mock |
| AC-5 | `tests/llm/test_ollama_backend.py` | 500 majd 200; 500 majd 500; `server_errors` | mock |
| AC-6 | `tests/llm/test_ollama_backend.py` | `httpx.ReadTimeout`; `ConnectError`; 404; 400 | mock |
| AC-7 | `tests/llm/test_ollama_backend.py` | számlálók a rekordban | mock |
| AC-8 | `tests/llm/test_ollama_backend.py` | bemelegítés előtt/után; digest egyezik/eltér | mock |
| AC-9 | `tests/llm/test_ollama_real.py` | egy valódi hívás | valódi (`llm`) |

## Megjegyzések az implementálónak

- Kiindulás (másolni): `spikes/llm-speed/ollama_lib.py` (`options`, `chat`, `counters`, `think_flag`) és
  `spikes/reverse-matching/m1_common.py::robust_chat` (5xx-újrapróbálás, a hibák rögzítése).
- A `think` mezőt a gemma3-nál nem küldjük. Az Ollama-API alakját a futó 0.40.21-en vagy a
  dokumentációban ellenőrizd.
- Pontosítás: a DESIGN 8.1 szerint „a kód a tényleges prompthosszból számolja”, de a tokenszám a hívás előtt
  nem ismert, és a terméknek nincs gemma3-tokenizálója. Ez a kártya egy cserélhető becslőt ad. Pontosabb módszer csak akkor kell,
  ha a becslés a mérésekben tévesnek bizonyul (P4). Az ADR-012 „legalább 30 s” szabálya a DESIGN 8.1-ben nem
  szerepel; itt az ADR szerint érvényesül.
- A kalibrált sebességek (prefill, decode) a `Settings`-ből jönnek; a T-37 felülírhatja őket egy
  kalibrációs fájllal.
- A T-03 szerződése: a háttér ad `model` és `digest` tulajdonságot; az üzeneteket a `LlmRequest.messages()`, a
  becslés alapját a `LlmRequest.characters()` és az `estimate_tokens` adja; hibánál
  `LlmUnavailable(reason, server_errors=, elapsed_ms=, queue_ms=)`. A `reason` és a `ServerError.message` nem
  tartalmazhat promptot vagy modellválaszt (a naplóba is bekerül). Az AC-7 számlálóihoz a `RawChat` és a
  `LlmCallRecord` új mezőket kap.
- A `LlmContextOverflow` már létezik (`llm/base.py`, T-03); a háttér dobja, a hívás elküldése előtt. Ha a javító
  hívás lépi túl a keretet, a kliens `LlmInvalidOutput`-ot ad belőle; ezt a T-03 tesztje bizonyítja.

- **Adatvédelem:** a kliens nem használhat környezeti proxyt (`trust_env=False`) és nem követhet átirányítást: különben a prompt a gépen kívülre kerülhet. Erre teszt kell.
- A hibatörzs szövege nem másolható a `ServerError.message`-be vagy a `reason`-be, mert bármit tartalmazhat: rögzített szöveg vagy ismert Ollama-hibák listája.
- Az időkorlát az egész hívásra szól (nem olvasásonként), az 5xx utáni második kísérlet újat kap. 200-as, de nem JSON, hiányos vagy `done=false` válasz: `LlmUnavailable`.
- Megszakított hívásnál (a felhasználó bezárja a kérést, a gráf leáll) a sorban lévő hely felszabadul, és a következő hívás elindul. A sor eseményhuroktól függetlenül működik
  (a T-17 gyorsítótár zárának mintájára).
- Az AC-9 valódi hívását a vezénylő futtatja; az implementáló konténert nem indít.

## Napló

- 2026-12-14, vezénylő: a kártya a mai kódhoz és a DESIGN 8.1 új számaihoz igazítva (AC-2 utolsó sora, adatvédelem, megszakítás).
- 2026-12-14, implementáló (solo): kész; előbb a tesztek (hiányzó modul miatt buktak), aztán a kód. `llm/ollama.py` (`OllamaBackend`, `call_timeout_s`, saját sor), `factory.py` bekötve. A `RawChat` és az `LlmCallRecord` három új számlálót kapott (`prompt_eval_duration`, `eval_duration`, `load_duration`, ns, alap 0); az `eval_count` és a `prompt_eval_count` a meglévő `output_tokens` és `prompt_tokens`. Teszt: `test_timeout.py` (AC-2), `test_ollama_backend.py` (AC-1, 3–8, adatvédelem, sor, megszakítás), `test_ollama_real.py` (AC-9, `llm` jelölő, még nem futott).
  Döntések: a sor saját szál-zárral készült (nem asyncio-zárral), hogy több eseményhurok között is egy helyet adjon, és a megszakított várakozó átadja a helyét; hívásonként új `httpx.AsyncClient` (a megosztott kapcsolat egy hurokhoz kötött); a kérés törzse ASCII-JSON (egy magányos szurrogát ne dobjon `UnicodeEncodeError`-t); a hibás 5xx törzse sosem kerül a rekordba, a `ServerError.message` rögzített szöveg; a `warm_up()` nem dob, az okot az `is_ready()` mellett a `not_ready_reason()` adja; eltérő digestnél a bemelegítő hívás el sem indul. Módosított meglévő tesztek (a kártya tette igazzá): `test_client.py` (az „ollama nincs megvalósítva” teszt törölve), `test_mock_backend.py` és `test_checkpoint.py` (a mezőlisták), `tests/support/graph_state.py` (az új mezők kitöltése).
  Leggyengébb pont: az `/api/tags` és az `/api/chat` válasz alakja a spike-kódból és a dokumentációból van, élőben nem ellenőrizve; az AC-9 futtatása dönti el.
- 2026-12-14, vezénylő: átnéztem, és valódi gemma3-mal is kipróbáltam (Ollama 0.40.21). Az AC-9 teszt zöld; az `/api/chat` és az `/api/tags` alakja és a digest (előtag nélkül) az, amire a kód épül; egy
  8 s után megszakított hívás után a szerver azonnal szabad (a következő hívás 1,2 s). Előbb teszttel javítva: a HTTP-kliens hívásonként 0,4–0,5 s-ig olvasta a tanúsítványokat, közben az eseményhurok állt, és ez
  sorban állásnak látszott (most egyszer olvassa, a `queue_ms` üres sornál 0); a bemelegítő hívás saját, 120 s-os korlátot kapott a modell betöltése miatt; a kapcsolódás korlátja 10 s; az AC-9 teszt nem `docker` jelölésű,
  hogy a `poe test-manual` ne indítson modellt. 27 szándékosan elrontott változatból 24-et elsőre elkaptak a tesztek, a maradék 3-ra új teszt készült.
- 2026-12-14, vezénylő: a 8. csomag átnézése szerint a digestet csak a bemelegítés ellenőrzi. Ha az Ollamán futás közben cserélnek modellt, a rekord a beállított digestet mutatja. A compose minden indításkor ellenőriz (T-28), az
  értékelés pedig a részek előtt és után az `/api/tags`-ból olvassa (T-40). A `test_the_retry_gets_a_new_time_limit` határai a Windows időzítőjéhez igazítva (egyszer 188 ms-ot mért 190 helyett); amit bizonyít, az maradt: a két próba
  együtt hosszabb egy korlátnál.
