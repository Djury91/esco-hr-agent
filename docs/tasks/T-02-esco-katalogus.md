# T-02 – ESCO-rekordok, snapshot-formátum és SQLite-katalógus

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-01 |
| Állapot | done |
| Ág | `feat/t-02-esco-katalogus` |
| Design-hivatkozás | `docs/DESIGN.md` § 6.1 (pontos címkeegyezés), 6.3, 7 (`esco_lookup`), 10.2 (2., 4., 5. lépés), 13; ADR-003, ADR-004 |

## Cél

A termék rendelkezik az ESCO-rekordok típusaival, egy determinisztikus snapshot-írójával és
-olvasójával, és egy csak olvasható SQLite-katalógussal (URI-ellenőrzés, kapcsolatok, pontos
címkeegyezés). Egy kis, repóban lévő ESCO-fixture is készül, amelyre a következő kártyák tesztjei
épülnek.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/esco/__init__.py`, `models.py`, `snapshot.py`, `catalogue.py`
- `tests/unit/test_esco_models.py`, `tests/unit/test_snapshot.py`, `tests/unit/test_catalogue.py`
- `tests/fixtures/esco_mini/snapshot.jsonl`, `tests/support/__init__.py`, `tests/support/esco.py`

Nem része a kártyának:

- Letöltés, normalizálás a nyers ESCO-ból (T-08, T-09), indexek (T-10–T-12).

## Elfogadási kritériumok

- **AC-1:** A `Occupation` és a `Skill` Pydantic-rekord (`kind` megkülönböztetővel) tartalmazza a DESIGN
  10.2 mezőit: `uri`, `status`, elsődleges és alternatív címkék `hu` és `en` nyelven, leírás `hu` és
  `en` nyelven, üres `hidden` lista (STATUS Q17); foglalkozásnál `esco_code`, `isco_code`,
  `essential_skills`, `optional_skills` (URI-listák); készségnél `skill_type`
  (`skill`/`knowledge`/`None`), `reuse_level`. Van `lang_fallback: list[str]`: azoknak a mezőknek a
  nevei, ahol a magyar hiányzott, és az angol került a helyére.
- **AC-2:** Egy rekord ugyanabból a JSON-sorból hibátlanul visszaolvasható; ismeretlen `kind` vagy
  hiányzó `uri` validációs hiba.
- **AC-3:** `write_snapshot(records, path)` determinisztikus: két írás bájtra azonos fájlt ad
  (gzip szint 9, `mtime=0`, rekordok `(kind, uri)` szerint rendezve), és egy manifestet ad vissza
  (`sha256` a fájlé, `content_sha256` a tömörítetlen tartalomé, darabszám foglalkozásra és készségre, `release`,
  bájtméret). Gépek között a `content_sha256` azonos; a tömörített bájtok a zlib változatától is függnek.
- **AC-4 (negatív):** `read_snapshot(path, expected_sha256=...)` `SnapshotError`-t dob, ha a hash
  nem egyezik vagy a fájl sérült.
- **AC-5:** `build_catalogue(records, path, release)` SQLite-fájlt épít (fogalmak, címkék,
  kapcsolatok, meta). `Catalogue.open(path, expected_release="v1.2.1")` csak olvasható módban nyit.
- **AC-6 (negatív):** Hiányzó fájl `CatalogueMissing`, eltérő kiadás `CatalogueReleaseError`; az
  üzenet megnevezi az okot (DESIGN 13: „katalógus hiányzik vagy más kiadású”).
- **AC-7:** `get_occupation(uri)`, `get_skill(uri)` visszaadja a rekordot (címkék, leírás, kötelező és
  opcionális készség-URI-k); `exists(uri, kind=None)`; `skills_of(occupation_uri)` a kötelező és az
  opcionális URI-kat külön adja.
- **AC-8 (negatív):** Ismeretlen URI `UnknownUri` (a `esco_lookup` hibája, DESIGN 7).
- **AC-9:** `normalise_label(text)`: Unicode NFC, kisbetű (`casefold`), összevont szóközök,
  levágott szélső írásjelek (`.,;:!?"'()[]-–—…` és az idézőjelek: `„”“’‘»«`). `exact_matches(kind, text, within=None)` a fajta
  minden magyar és angol, elsődleges és alternatív címkéjére keres normalizált alakban, és az
  egyező URI-k halmazát adja. `within` esetén csak a szűrt halmazból.
- **AC-10:** Egy címke, amely két fogalomé, két URI-t ad (a hívó dönt az `ambiguous`-ról); egy
  NFD-ben írt, nagybetűs, dupla szóközös lekérdezés ugyanazt az URI-t adja, mint a tiszta alak.
- **AC-11:** `display_name(uri) -> (szöveg, nyelv)`: a magyar elsődleges címke, `lang_fallback`
  esetén az angol és az `"en"` jelölés (DESIGN 10.2: soha nem csendben).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/unit/test_esco_models.py` | mezők; üres `hidden`; `lang_fallback` | mock |
| AC-2 | `tests/unit/test_esco_models.py` | oda-vissza; ismeretlen `kind`; hiányzó `uri` | mock |
| AC-3 | `tests/unit/test_snapshot.py` | kétszeri írás azonos bájt; manifest-darabszámok | mock |
| AC-4 | `tests/unit/test_snapshot.py` | rossz hash; levágott gzip | mock |
| AC-5 | `tests/unit/test_catalogue.py` | építés a fixture-ből; olvasási módban írási kísérlet hibát ad | mock |
| AC-6 | `tests/unit/test_catalogue.py` | hiányzó fájl; `v1.2.0` a `v1.2.1` helyett | mock |
| AC-7 | `tests/unit/test_catalogue.py` | lekérdezések a fixture-re | mock |
| AC-8 | `tests/unit/test_catalogue.py` | ismeretlen URI mindkét fajtára | mock |
| AC-9 | `tests/unit/test_catalogue.py` | kis/nagybetű, NFD/NFC, szóköz, írásjel; `within` | mock |
| AC-10 | `tests/unit/test_catalogue.py` | közös címke két fogalmon | mock |
| AC-11 | `tests/unit/test_catalogue.py` | magyar címke; angol tartalék | mock |

Fixture: `tests/fixtures/esco_mini/snapshot.jsonl` (olvasható, tömörítetlen), 5 foglalkozás és
legalább 24 készség, kb. 20 KB alatt. Kötelező tulajdonságai: egy foglalkozás 6–10 kötelező és 3–5
opcionális készséggel; egy készség, amelynek magyar címkéje hiányzik (`lang_fallback`); egy
címke, amely két készségé; egy foglalkozás, amelynek magyar alternatív címkéje egy másik
foglalkozás elsődleges címkéje. Az URI-k kitaláltak (`http://data.europa.eu/esco/occupation/fixture-0001`
alakúak). A `tests/support/esco.py` `mini_records()` és `mini_catalogue(tmp_path)` segédfüggvényeket ad.

## Megjegyzések az implementálónak

- Kiindulás (másolni, nem importálni): `spikes/esco-fetch/snapshot_size.py` (`record`, `labels`,
  `link_uris`, `gzip_bytes`) a rekordmezőkhöz; `spikes/reverse-matching/m1_common.py::nlabel` a
  normalizáláshoz.
- A snapshot-sor sémája ez a kártya döntése; a T-09 normalizálója ide ír. A kötelező és opcionális
  kapcsolat ugyanarra a készségre: a kötelező nyer (T-09 érvényesíti).
- A katalógus csak olvasható az API számára (`file:...?mode=ro`). `*.sqlite` git-ignorált.
- `Occupation`/`Skill` a lookup kimenete (DESIGN 7); a mezőnevek a fentiek.

## Napló

- 2026-12-13 – implementer (solo): tesztek előbb, majd kód (`esco/models.py`, `snapshot.py`, `catalogue.py`, fixture: 5 foglalkozás, 26 készség, 17,9 KB). `uv run poe check` zöld, 160 teszt. Eltérés: a `write_snapshot` kapott egy kötelező `release` kulcsszavas paramétert (a manifestnek kell); az `OccupationRecord`/`SkillRecord` helyett `Occupation`/`Skill` az egyetlen név. Leggyengébb pont: a katalógus egy kapcsolaton, egy zár alatt szolgál ki minden szálat, ezért a lekérdezések sorba állnak (ma elhanyagolható költség); a gzip-bájtok egyezése Windows és Linux között csak azonos zlib esetén garantált, ezt csak a tömörítetlen tartalom tesztje bizonyítja. Javítás: ha mérés mutatja, szálankénti csak olvasható kapcsolat; a snapshot hash-ét a T-09 a manifesttel őrzi.
- 2026-12-13 – vezénylő (átnézés): a címkeegyezés a magyar idézőjeleket is levágja; egy rekordolvasó maradt; a két kapcsolótábla `WITHOUT ROWID` (120 MB helyett 79 MB). Próba a teljes valódi kiadáson (v1.2.1, referenciagép, a repón kívül): 3 039 foglalkozás és 13 939 készség, 0 sémahiba, snapshot 7,6 MB, katalógusépítés 2 s, egy címkekeresés 44 µs. A foglalkozások 19%-ánál (570) a magyar elsődleges címke több foglalkozást ad; ebből 566-nál csak egynek ez az elsődleges címkéje (STATUS Q95).
- 2026-12-13 – átnézés (code-reviewer) és javítás (vezénylő): kétszer szereplő vagy nem létező készségre mutató kapcsolatnál az építés érthető hibával leáll; a sérült katalógus lekérdezéskor is `CatalogueCorruptError`; új `content_sha256` a manifestben, rögzített értékű teszttel. A teljes v1.2.1 az új szabályokkal is felépül.
