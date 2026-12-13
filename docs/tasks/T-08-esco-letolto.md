# T-08 – ESCO-letöltő (`fetch`) és ellenőrzése

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-01 |
| Állapot | done |
| Ág | `feat/cs-03-esco-adat` |
| Design-hivatkozás | `docs/DESIGN.md` § 10.1, 10.2 (1. lépés); ADR-003; `esco-data` skill |

## Cél

A termék le tudja tölteni a rögzített ESCO v1.2.1 kiadást a nyilvános API-ból: folytathatóan,
ellenőrizhetően, kapcsolt hivatkozások követése nélkül. A kimenet a spike-kal azonos elrendezésű nyers
mappa, így a helyi `data/raw/esco/v1.2.1/` is elfogadott.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/esco/fetch.py` (a DESIGN 17 szerint az `esco/` a forrás-adapterek helye),
  `src/esco_hr_agent/ingest/__init__.py`, `ingest/cli.py` (`fetch` és `check` alparancs)
- `pyproject.toml`, `uv.lock` (`poe` feladat: `ingest = "python -m esco_hr_agent.ingest.cli"`)
- `CLAUDE.md` („Commands” tábla: `ingest`)
- `tests/ingest/test_fetch.py`, `tests/ingest/test_fetch_check.py`, `tests/ingest/test_fetch_network.py`
  (`network` jelölő), `tests/support/esco_api.py` (hamis API)

Nem része a kártyának:

- Normalizálás, snapshot (T-09). A teljes letöltés lefuttatása (a nyers adat már megvan; csak
  `--check` kézzel).

## Elfogadási kritériumok

- **AC-1:** `fetch_release(out_dir, release="v1.2.1", concurrency=6, limit=None)` minden kérésben
  megadja a `selectedVersion=v1.2.1` paramétert (a `/search` oldalakon és a `/resource` hívásokon is).
- **AC-2 (negatív):** Az API saját `_links.next`/`self` hivatkozásait soha nem követi: egy hamis API,
  amelynek `next` hivatkozása nem tartalmazza a verziót, nem téríti el a letöltést.
- **AC-3:** A `/search` `offset` paramétere **oldalindex** (500 elem/oldal); a letöltő maga építi az
  oldalkéréseket. A hamis API elemsorszámra üres oldalt ad: ezzel a hiba kimarad.
- **AC-4 (negatív):** Ha az összegyűjtött egyedi URI-k száma nem egyezik az API által jelentett
  összeggel, `FetchError` (nem csendes hiányos lista).
- **AC-5 (negatív):** HTTP 500 „Invalid ESCO version” leállítja a futást (`FetchError`), nem
  újrapróbálja. Egyéb hálózati hiba korlátozottan újrapróbálva; a sikertelen fogalmak a manifestben.
- **AC-6:** Folytatható: a már letöltött, érvényes fájlokat kihagyja, a hiányzókat pótolja; a kényszerített
  megszakítás után nincs fél fájl (atomi írás: ideiglenes fájl + átnevezés), és az induláskor a maradék
  ideiglenes fájlok törlődnek.
- **AC-7:** A manifest (`manifest.json`): kiadás, dátum, kérésszám, fájlonkénti SHA-256, a futások
  listája hibákkal. A nyers elrendezés: `search/<kind>/page-NNNN.json` és `<kind>/<uuid>.json`.
- **AC-8:** `check(out_dir)` offline, csak akkor tér vissza `True`-val, ha: az egyedi URI-k száma egyezik
  a jelentett összeggel; minden nyers fájl parse-olható és a nevében szereplő fogalmat írja le;
  minden fogalmon van magyar és angol elsődleges címke; minden kapcsolt készség-URI létezik a kiadásban
  és van nyers fájlja; a manifest hash-ek egyeznek.
- **AC-9 (negatív):** `check` hibát jelez (nem nulla kilépési kód) egy módosított fájlra
  (hash-eltérés), egy hiányzó kapcsolt készségre, egy magyar címke nélküli fogalomra.
- **AC-10 (hálózat, kézi):** `uv run poe ingest fetch --limit 20` valódi API ellen lefut, 0 hibával.
  Kézi parancs: `uv run poe test-manual` (`network` jelölő).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/ingest/test_fetch.py` | minden kérés paraméterei a hamis API naplójából | mock |
| AC-2 | `tests/ingest/test_fetch.py` | verzió nélküli `next` link | mock |
| AC-3 | `tests/ingest/test_fetch.py` | oldalindex; elemsorszámra üres oldal | mock |
| AC-4 | `tests/ingest/test_fetch.py` | az API 4 URI-t jelent, 3-at ad | mock |
| AC-5 | `tests/ingest/test_fetch.py` | 500 „Invalid ESCO version”; átmeneti 502 | mock |
| AC-6 | `tests/ingest/test_fetch.py` | félbehagyott futás + folytatás; maradék tmp fájl | mock |
| AC-7 | `tests/ingest/test_fetch.py` | manifest tartalma; fájlelrendezés | mock |
| AC-8 | `tests/ingest/test_fetch_check.py` | hibátlan mini-letöltés | mock |
| AC-9 | `tests/ingest/test_fetch_check.py` | hash; hiányzó készség; hiányzó `hu` címke | mock |
| AC-10 | `tests/ingest/test_fetch_network.py` | `--limit 20` | hálózat (`network`) |

Fixture: `tests/support/esco_api.py` — hamis ESCO API (`httpx.MockTransport`): 3 foglalkozás, 4 készség,
oldalméret 2, 28 nyelvű mezők, `hasEssentialSkill`/`hasOptionalSkill` hivatkozások.

## Megjegyzések az implementálónak

- Kiindulás (másolni, nem importálni): `spikes/esco-fetch/fetch.py` (`Api`, `enumerate_kind`,
  `get_page`, `worker`, `write_manifest`, `check`, `remove_stale_temp_files`) és a README 4. fejezete
  (a csapdák). A spike-ban a `Progress` és `report_run` kimenete is hasznos.
- A `check` a meglévő helyi letöltést (`data/raw/esco/v1.2.1/`, a spike manifestjével) is elfogadja; ezt kézzel futtatva
  igazold, a mappába írás nélkül.
- 6 párhuzamos kérés alapból. Az egy-futásos kérésszám (17 013) és az idő (28 perc) a DESIGN 10.2 szerinti
  mért érték, nem teszt.
- Windows: a `uv run` leállítása nem állítja le a gyerekfolyamatot (E0 3. csapda); ezt a README-ben ne
  ígérd, csak jegyezd meg az üzenetekben.
- Az API-hívások az `httpx.AsyncClient`-en át mennek, hogy a tesztek `MockTransport`-ot adhassanak.

## Napló

- 2026-12-13 – implementer (solo): a letöltő (`esco/fetch.py`), a `fetch`/`check` parancs és 68 teszt kész, a tesztek előbb íródtak, és kód nélkül importhibával elbuktak; a valódi `data/raw/esco/v1.2.1` mappán a `check` 10 s alatt 0-val lefutott, írás nélkül. A `--limit 20` futás 75 kéréssel, 0 hibával, az ismétlés 0 kéréssel folytatta, a hálózati teszt zöld. Saját törési próbán két hibát találtam és javítottam (hatalmas `total` kérésáradatot indított, a fájl helyén álló mappa kezeletlen hibát adott). Leggyengébb pont: kemény leállításnál a manifest egy futással lemarad, az újrafuttatás pótolja.
- 2026-12-13, vezénylő: a kódot átnéztem, három hibát javítottam teszttel: az induláskori takarítás a megadott mappa alatt bárhol törölte volna a `.tmp` fájlokat (elgépelt `--out` esetén idegeneket is), a nem JSON keresési oldal és az elgépelt `--release`/`--limit` kezeletlen hibát adott. A `poe check` zöld (1254 teszt), a valódi nyers mappán mind a 10 ellenőrzés rendben. Az ellenőrző külön modulba bontása a T-09 része.
- 2026-12-13, vezénylő: a csomag átnézése után a letöltő leáll, ha 20 fogalom egymás után sikertelen (kiesett API-nál eddig órákig próbálkozott volna), a manifest már az első kérés előtt rögzíti a kiadást, és ismeretlen kiadású nyers fájlokat nem fogad el. Elhagyott javaslat: a készségek fordított hivatkozásainak összevetése az ellenőrzőben; a v1.2.1-en az átnéző egyszer lefuttatta, 126 051 kapcsolatból 0 eltérés.
- 2026-12-13, vezénylő: az átnézésből nyitva hagyott, kis kockázatú hiányok: nincs teszt a párhuzamossági korlátra a lapozás közben, a manifest kulcssorrendjére és a build-maradékok törlésének symlink-védelmére (az utóbbit az átnéző kézzel, junctionnel igazolta); egy idegen, nem objektumot tartalmazó `manifest.json`-t a `fetch` felülír, ha a mappában nincs nyers fájl.
