# T-09 – Normalizálás, ellenőrzés, snapshot-építés és a valódi snapshot commitja

| Mező | Érték |
|---|---|
| Fázis | F3 |
| Szelet | 1. szelet (végigfutó alapváltozat) |
| Méret | M |
| Típus | solo |
| Függ ettől | T-02, T-08 |
| Állapot | done |
| Ág | `feat/cs-03-esco-adat` |
| Design-hivatkozás | `docs/DESIGN.md` § 10.2 (2., 3., 4. lépés, `Source` protokoll), 13 (katalógus); ADR-003; STATUS Q7, Q17 |

## Cél

A nyers ESCO-letöltésből `hu`+`en` rekordok, ellenőrzés és egy determinisztikus snapshot lesz. A valódi
snapshot (kb. 8 MB) a repóba kerül, így az alkalmazás és a bíráló ebből indul, nem a 28 perces letöltésből.

## Hatókör

Módosítható fájlok:

- `src/esco_hr_agent/esco/normalise.py`, `verify.py`, `snapshot_build.py`, `source.py`
  (`Source` protokoll, `SnapshotSource`, `RawDirSource`; DESIGN 17: az `esco/` a forrás-adapterek és
  a normalizálás helye), `src/esco_hr_agent/ingest/cli.py` (`snapshot` alparancs)
- `src/esco_hr_agent/esco/fetch.py` → `raw_check.py`: a T-08 offline ellenőrzője (az „Offline check” rész) külön modulba kerül,
  változatlan viselkedéssel; a `tests/ingest/test_fetch_check.py`-ban ehhez csak az importok változnak
- `CLAUDE.md` („Commands” tábla: `ingest snapshot`)
- `data/snapshot/esco-v1.2.1-hu-en.jsonl.gz`, `data/snapshot/esco-v1.2.1-hu-en.manifest.json`, `data/snapshot/README.md`
- `.pre-commit-config.yaml` (a `check-added-large-files` 500 KB-os korlátja alól csak a `data/snapshot/` kivétel;
  a korlát máshol marad)
- `tests/ingest/test_normalise.py`, `tests/ingest/test_verify.py`, `tests/ingest/test_snapshot_build.py`,
  `tests/ingest/test_real_snapshot.py`, `tests/fixtures/esco_raw_mini/` (3 foglalkozás, 5 készség nyers JSON)

Nem része a kártyának:

- Katalógus- és indexépítés (T-13).

## Elfogadási kritériumok

- **AC-1:** `normalise_concept(kind, raw_doc)` a nyers dokumentumból T-02 rekordot készít, és csak a `hu`
  és `en` mezőket tartja meg. `hiddenLabel` mindig üres (STATUS Q17).
- **AC-2:** Ha egy mező magyarul hiányzik, az angol kerül a helyére, és a `lang_fallback` listába a mező
  neve (soha nem csendben; DESIGN 10.2).
- **AC-3:** Ha egy készség ugyanahhoz a foglalkozáshoz kötelezőként és opcionálisként is szerepel, a
  kötelező nyer, és csak egyszer szerepel.
- **AC-4:** A foglalkozás ISCO-kódja és ESCO-kódja átkerül; a kapcsolt készség-URI-k a rekordba.
- **AC-5:** `verify(records, expected_counts)`: darabszámok (alap 3 039 foglalkozás és 13 939 készség;
  a teszt kisebb elvárást ad), hivatkozási integritás (minden kapcsolt készség-URI létezik), nyelvi
  lefedettségi táblázat (magyar elsődleges címke, magyar leírás, magyar alternatív címke aránya).
- **AC-6 (negatív):** Darabszám-eltérés, hiányzó kapcsolt készség vagy hiányzó magyar elsődleges címke
  `IngestError`-t dob; a betöltés nem folytatódik (DESIGN 10.2: „hibával áll le”).
- **AC-7:** `build_snapshot(source, out_dir)` a T-02 `write_snapshot`-ot hívja; a manifest a kiadást, a
  darabszámokat és a SHA-256-ot tartalmazza. Két futás bájtra azonos fájlt ad.
- **AC-8:** A `Source` protokoll (`records() -> Iterator`, `release`) két megvalósítása: `RawDirSource`
  (nyers mappa) és `SnapshotSource` (snapshot-fájl, hash-ellenőrzéssel). Új forrás hozzáadása nem kér
  változtatást a szakaszokban.
- **AC-9 (a valódi snapshot):** A repóban lévő `data/snapshot/esco-v1.2.1-hu-en.jsonl.gz` mérete 20 MB
  alatt van (STATUS Q7), a SHA-256-ja egyezik a manifesttel, és pontosan 3 039 foglalkozást és
  13 939 készséget tartalmaz. Ez a teszt a repó fájlján fut, minden `poe check`-ben.
- **AC-10 (kézi):** A snapshotot a helyi nyers adatból az implementáló építi:
  `uv run poe ingest snapshot --raw data/raw/esco/v1.2.1`, majd commitolja. A spike-beli hash
  (`346f8d6f…`) csak akkor egyezik, ha a séma is azonos; az új hash a naplóba kerül.
- **AC-11:** A `data/snapshot/README.md` (magyarul) tartalmazza az ESCO forrásmegjelölést és az „átalakított változat”
  jelölést a DESIGN 12 láblécszövegével, a kiadást, a tartalmat (`hu`+`en` részhalmaz) és az újraépítés parancsát: a repó
  nyilvános, ezért a jelölés az adattal együtt kerül ki, nem csak a fő README-vel (T-48).

## Tesztterv

| AC | Teszt fájl | Esetek | Mock / valódi modell |
|---|---|---|---|
| AC-1 | `tests/ingest/test_normalise.py` | 28 nyelvű nyers dok → csak `hu`,`en`; `hiddenLabel` | mock |
| AC-2 | `tests/ingest/test_normalise.py` | magyar leírás hiányzik; magyar elsődleges címke hiányzik | mock |
| AC-3 | `tests/ingest/test_normalise.py` | kettős kapcsolat | mock |
| AC-4 | `tests/ingest/test_normalise.py` | ISCO, ESCO-kód, URI-k | mock |
| AC-5 | `tests/ingest/test_verify.py` | mini-kiadás hibátlan; lefedettségi táblázat | mock |
| AC-6 | `tests/ingest/test_verify.py` | rossz darabszám; csonka kapcsolat; hiányzó címke | mock |
| AC-7 | `tests/ingest/test_snapshot_build.py` | két futás azonos hash; manifest | mock |
| AC-8 | `tests/ingest/test_snapshot_build.py` | mindkét `Source`; sérült snapshot hash | mock |
| AC-9 | `tests/ingest/test_real_snapshot.py` | méret, hash, darabszámok | mock (repóbeli fájl) |
| AC-10 | – | kézi build és commit | – |
| AC-11 | `tests/ingest/test_real_snapshot.py` | a forrásmegjelölés kulcsszavai | mock (repóbeli fájl) |

## Megjegyzések az implementálónak

- Kiindulás (másolni): `spikes/esco-fetch/snapshot_size.py` (`record`, `labels`, `link_uris`,
  `gzip_bytes`) a nyers JSON mezőneveihez; `spikes/esco-fetch/fetch.py::check` a hivatkozási
  integritáshoz; `spikes/esco-coverage/README.md` a nyelvi lefedettség számaihoz (összevetésre).
- A nyers dokumentumban a nyelvek szótárak (28 nyelv); a `hu` és `en` kulcsot használd, az `en-us`
  ritka változatot nem (esco-data skill, 4. csapda).
- A snapshot (7,6 MB gzip) a repóba megy, a tömörítetlen JSONL (28 MB) soha. A `.gitignore` nem érinti a
  `data/snapshot/` mappát.
- Ez a kártya véglegesíti a snapshot sémáját (T-02 modellek); a fixture és a valódi fájl ugyanazt a
  sémát használja.
- A T-02 katalógusa hibával leáll, ha egy foglalkozásnál egy készség kétszer szerepel, ezért az ismétlődést itt
  kell összevonni. A nem létező készségre mutató kapcsolat az AC-6 szerint hiba (a v1.2.1-ben 0 ilyen van).
- Másik gépen újraépítve a `content_sha256`-ot kell összevetni, nem a tömörített fájl hash-ét (T-02).

## Napló

- 2026-12-13 – implementer (solo): tesztek előbb, majd kód; a valódi snapshot felépítve (3 039 foglalkozás, 13 939 készség, 7,6 MB), `content_sha256` = `6321517335b15f0215a32ae326a955e87e7da4210e24febacdd7dfed49a96cde`. A spike-beli `346f8d6f…` nem egyezik, mert a spike más sémát írt (`broader`, `isco_group`, nem rendezett kulcsok). Eltérés: az `alt_labels` angol tartalékja csak akkor lép életbe, ha a magyar elsődleges címke is hiányzik (a készségek 86%-ának nincs magyar szinonimája, ez nem hiba). Leggyengébb pont: a snapshot és a manifest két külön fájl, a cseréjük nem egyetlen atomi művelet, csak visszagörgetéssel védett.
- 2026-12-13, vezénylő: a kódot átnéztem, a snapshotot magam is újraépítettem, bájtra azonos. Az alternatív nevek szűkebb angol tartalékát elfogadtam (P33). Javítás: a maradék építőmappa neve egyedi előtagot kapott, hogy egy elgépelt `--out` alatt idegen mappát ne töröljön.
- 2026-12-13, vezénylő: az átnéző a snapshotot saját kóddal összevetette a nyers letöltéssel: minden fogalom, szöveg és kapcsolat egyezik. 223 magyar készségnévben nem törhető kötőjel áll; a `normalise_label` ezt a sima kötőjellel egyenlőnek veszi (a snapshot szövege változatlan). Friss klónban is zöld a `poe check`.
