# T-50 – `use_mmap: true` a termék alapértelmezése, és új memóriamérés (DESIGN 12.2, 1. lépés)

| Mező | Érték |
|---|---|
| Fázis | F3 (a T-47 mérése után) |
| Szelet | 3. szelet utáni pótlás (STATUS Q167) |
| Méret | S |
| Típus | solo (a vezénylő csinálja, teszttel előbb) |
| Függ ettől | T-28, T-29, T-47; a T-44 C és D része (azok még `USE_MMAP=false`-szal futnak) |
| Állapot | new |
| Ág | `feat/t-50-use-mmap` |
| Design-hivatkozás | `docs/DESIGN.md` § 12.2 (előre rögzített lépések), ADR-012; STATUS Q76, Q156, Q167, Q168 |

## Cél

A T-29 és a T-47 mérése szerint a termék a 6 GB-os VM-ben csak cserehellyel fér el („Nem fér el”, minden valódi
soron 0,3–1,5 GiB cserehely). A DESIGN 12.2 erre előre rögzítette az első lépést: `use_mmap: true`, hogy a modell
súlyai csak a visszavehető lapgyorsítótárban legyenek, ne kétszer. A T7 szerint a VM használt memóriája így
0,9 GiB-tal kisebb, a decode nem lassul (-0,4% a két kontrollhoz mérve). A felhasználó a lépést jóváhagyta
(Q167). Az ADR-012 kapcsolószabálya (az Ollama-konténer legalább 1 GiB-tal kisebb) nem változik: a lépést a 12.2
VM-szintű ítélete indokolja.

## Hatókör

Módosítható fájlok:

- `compose.yaml` (az `api` szolgáltatás környezete)
- `tests/docker/test_compose_static.py`
- `docs/DESIGN.md` § 12.2 (egy mondat: az 1. lépés megtéve, hivatkozással a mérésre)
- `docs/measurements/memory-first-start.md` (az új mérés, a `poe measure-memory` írja) és a kézi megjegyzése

Nem része a kártyának:

- A `Settings.use_mmap` alapértéke (`None`, azaz az Ollama alapértéke) a hoszton nem változik: a kalibráció és a
  `poe test-llm` a mért állapotban marad. A termék a Docker Compose-ban fut, a lépés ott hat.
- A 12.2 második lépése (`memory=7GB` a `.wslconfig`-ban): a felhasználó gépének beállítása, külön döntés.
- A `compose.loadtest.yaml`: a terheléses sorok továbbra is kötelezően megnevezik a `USE_MMAP` értékét.

## Elfogadási kritériumok

- **AC-1:** A `compose.yaml` `api` szolgáltatása `USE_MMAP`-et ad, alapértéke `true`
  (`${USE_MMAP:-true}`), így a `docker compose up` minden Ollama-hívása `use_mmap: true`-val megy, és a `/ready`
  `stack.use_mmap` mezője `true`.
- **AC-2 (negatív):** A `compose.loadtest.yaml` `USE_MMAP` értéke továbbra is alapérték nélküli (`:?`): egy
  terheléses sor nem futhat a megnevezett beállítás nélkül.
- **AC-3 (negatív):** A `compose.mock.yaml` (modell nélkül) nem kap `USE_MMAP`-et: ott nincs Ollama-hívás.
- **AC-4 (kézi, valódi modell):** `uv run poe measure-memory` az új alapértékkel, üres gépen, a futászárral. Az
  eredmény a `docs/measurements/memory-first-start.md`-ben, a hardverprofillal, a digesttel és az ítélettel. A
  fájl kézi megjegyzése megnevezi az alapvonalat: a 2026-12-15-i mérést `use_mmap` nélkül (VM használt
  4,94–5,15 GiB, elérhető 0,4–0,6 GiB, cserehely 0,27–0,44 GiB; STATUS Q156).
- **AC-5:** Ha az ítélet továbbra is „Nem fér el”, a 2. lépés nem történik meg magától: a STATUS nyitott
  tételként, a felhasználó döntéseként veszi fel.

## Tesztterv

| AC | Tesztfájl | Mit ellenőriz | Háttér |
|---|---|---|---|
| AC-1 | `tests/docker/test_compose_static.py` | az `api` környezetében `USE_MMAP` = `${USE_MMAP:-true}` | statikus |
| AC-2 | `tests/docker/test_compose_static.py` | a meglévő teszt (`test_review_the_load_test_override_...`) változatlanul zöld | statikus |
| AC-3 | `tests/docker/test_compose_static.py` | a mock fájl `api` környezetében nincs `USE_MMAP` | statikus |
| AC-4 | – | a mérés futtatása | valódi modell, kézi |
| AC-5 | – | a STATUS bejegyzése | kézi |

## Napló

- 2026-12-16, vezénylő: a kártya megírva (Q167).
