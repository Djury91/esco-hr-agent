# Szintetikus adatok

Minden itt található személy, cím, telefonszám, e-mail-cím és munkáltató **kitalált**. Nincs köztük valós
személy vagy cég. Az e-mail-címek a lefoglalt `example.invalid` és `example.test` tartományból valók, a
telefonszámok nem kiosztott számok (`+36 30 000 xxxx` jellegűek).

## `cvs/`: a hat bemutató önéletrajz

| Fájl | Mit mutat |
|---|---|
| `cv-01.md` … `cv-03.md` | Ugyanahhoz a foglalkozáshoz (bolti eladó) három eltérő megfelelőségű CV: erős, részleges, gyenge. Az összehasonlító bemutatóhoz. |
| `cv-04.md` … `cv-06.md` | Három másik foglalkozás (fodrász, gépkocsi- és kisteherautó-vezető, könyvelő), más-más szerkezetben. |

A `manifest.yaml` CV-nként megadja a címet, az ESCO-foglalkozást (az URI a repóbeli snapshotban van), a
csoportot, a megfelelőséget (`fit`) és azt, hogy mit mutat be a CV: személyes adatok maszkolását, védett
tulajdonság eltávolítását (életkor, családi állapot, vallás), egy injekciós sort (`cv-05.md`), és a hosszú CV
folytató kinyerő hívását (`cv-06.md`).

Mire valók: a felület oldalsávja, a gyorsítótár-melegítés (T-37) és a terheléses teszt tölti be őket. A
`tests/unit/test_demo_cvs.py` ellenőrzi a tulajdonságaikat, közte azt is, hogy az erős CV a snapshoton, modell
nélkül, a valódi egzakt címkeegyezéssel legalább két kötelező készséget megerősít, a gyenge egyet sem.
Az értékelő készlet CV-i (T-38, T-39) és a fejlesztői készlet (`spikes/reverse-matching/cvs/`) külön vannak.
