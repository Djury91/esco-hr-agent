# ESCO-snapshot (v1.2.1, magyar és angol)

Ez a mappa az ESCO (European Skills, Competences, Qualifications and Occupations) osztályozás
egy **átalakított részhalmazát** tartalmazza: a v1.2.1 kiadás foglalkozásait (3 039) és
készségeit (13 939), csak a magyar és az angol nyelvű mezőkkel, a kapcsolatokkal együtt.

## Forrásmegjelölés

Ez a szolgáltatás az Európai Bizottság ESCO osztályozását használja. Az adatok a v1.2.1 kiadás magyar és angol nyelvű, átalakított részhalmazai.

Az átalakítás: a többi 26 nyelv elhagyva, a rekordok egységes JSON-szerkezetbe rendezve, a magyar
szöveg hiányánál az angol szöveg került a helyére (`lang_fallback` jelöléssel), egy készség, amely
egy foglalkozáshoz kötelezőként és opcionálisként is szerepel, csak kötelezőként marad.

- **Forrás:** az ESCO nyilvános REST API-ja, <https://ec.europa.eu/esco/api>, `selectedVersion=v1.2.1`.
- **Licencalap:** szabad újrafelhasználás a 2011/833/EU bizottsági határozat alapján,
  forrásmegjelöléssel; az átalakított változatot jelölni kell. Erre a mappára ez vonatkozik, nem a repó kódjának
  licence.

## Fájlok

| Fájl | Tartalom |
|---|---|
| `esco-v1.2.1-hu-en.jsonl.gz` | egy sor egy fogalom (JSON), `(fajta, URI)` szerint rendezve |
| `esco-v1.2.1-hu-en.manifest.json` | kiadás, darabszámok, méret és két ellenőrző összeg |

A `sha256` ennek a tömörített fájlnak az összege. A `content_sha256` a kitömörített tartalomé:
más gépen újraépítve ezt kell összevetni, mert a tömörített bájtok a zlib változatától függnek.

## Újraépítés

```
uv run poe ingest fetch
uv run poe ingest snapshot --raw data/raw/esco/v1.2.1
```

A letöltés kb. 28 percig tart, és a nyers adat (`data/raw/`) nem kerül a repóba. Az építés előbb
ellenőrzi a nyers mappát, hibánál nem ír semmit, és a korábbi snapshot változatlan marad.
