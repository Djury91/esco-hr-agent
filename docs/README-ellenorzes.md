# A README ellenőrzése tiszta klónból (T-48 AC-14)

A kérdés: elindul-e a rendszer egy idegen gépen, ha valaki a README lépéseit szó szerint követi? A próba a
mock módot nézi (modell nélkül), mert ez minden gépen futnia kell. A valódi modelles indítást a T-28 és a T-29
kézi lépései fedik, és a 2026-12-16-i memóriamérés (`docs/measurements/memory-first-start.md`).

## Feltételek

| | |
|---|---|
| Időpont | 2026-12-16 21:45–21:57 (helyi idő) |
| Gép | Intel Core i7-1165G7, 4 mag, 16 GB RAM, GPU nélkül; Windows 11 Pro |
| Docker | Docker Desktop, Docker 27.2.0, WSL2 VM `memory=7GB` (STATUS Q193) |
| Forrás | `git clone https://github.com/Djury91/esco-hr-agent.git` egy új, üres mappába; commit `75f1396`, 37 MB |
| Sorvégek | Windows-os Git (`core.autocrlf=true`) mellett is 0 CRLF-es fájl (a `.ps1`-eken kívül): a `.gitattributes` LF-et kér |

## A lépések, a README „Mock mód: modell nélkül” szakasza szerint

1. **`docker compose -f compose.mock.yaml run --build --rm ingest`.** Kilépési kód 0, 624 s. Ebből:
   - a képépítés és a beágyazó letöltése kb. 44 s;
   - a katalógus 22,3 s (3039 foglalkozás, 13 939 készség);
   - a lexikai index 1,9 s;
   - a sűrű index 553,6 s (16 978 pont).
2. **`docker compose -f compose.mock.yaml up --build`.** Egy eltéréssel futott: `-d`-vel, a háttérben, hogy utána
   le lehessen kérdezni. Kilépési kód 0. A `/ready` szerint `ready: true`, `mock: true`, a modell `demo-mock`.

## Az ellenőrzés

- **A felület:** a `http://127.0.0.1:8501` HTTP 200-at adott, a `/_stcore/health` `ok`-ot.
- **Egy `job_profile` kérés:** új munkamenet (`POST /v1/sessions`), majd egy üzenet: „Raktárost keresünk
  targoncavezetői jogosítvánnyal, aki átveszi és nyilvántartja a beérkező árut.”
  - A futás állapota `done`, egy mp alatt.
  - A csomópontok sorrendje: `guard_input`, `plan`, `resolve_occupation`, majd a RAG-algráf (`formulate_query`,
    `hybrid_retrieve`, `grade`), `resolve_occupation`, `select_occupation`, `compose_answer`.
  - A válasz: raktáros, ISCO-kód 9333, az ESCO-URI-val, a kötelező készségekkel és egy ellenőrzött hivatkozással
    (megtartva 1, eldobva 0).

**Eredmény: sikeres.** A README mock módja tiszta klónból elindul, a felület elérhető, és egy `job_profile` kérés
válaszol.

## A próba közben talált hibák

Kettő volt, mindkettő a próbaszkriptben, nem a termékben és nem a README-ben:

- **A szkript túl korán kérdezte le a felületet.** Még „Starting” állapotban volt (HTTP 000). A második körben a szkript
  megvárta az egészségjelzést: HTTP 200.
- **A szkript rossz kódolással küldte a kérés törzsét.** Ékezetes szöveg ment a Git Bash parancssorán át, és nem UTF-8-ként
  érkezett. Az API `json_invalid` hibát adott: ez helyes, zárt hibázás. UTF-8 fájlból küldve a kérés rendben
  lefutott. A README nem ír elő ilyen hívást.

**Egy megfigyelés.** Az ingest a sűrű indexnél végig kb. 6 perc hátralévő időt becsült, valójában 9,2 perc lett.
A README a mért időt adja meg (`docs/measurements/ingest.md`), ezért az olvasót nem vezeti félre. A becslés
pontosítása leadás utáni munka.

## Amit a próba nem fed

- **Előmelegített Docker.** A Docker építési gyorsítótára és az alapképek (`python:3.12-slim`, `uv`) már a gépen
  voltak. Az építés öt lépése gyorsítótárból jött, a Python-függőségek viszont újra letöltődtek. Egy friss gépen az
  első építés tovább tart.
- **A valódi modell.** Az Ollama-kép (5,1 GB) és a modell (3,35 GB) letöltése és indítása nem része a próbának.
- **Más rendszerek.** Csak Windows és Docker Desktop. Linuxon és macOS-en nem próbáltuk.
- **A felület böngészős átnézése** külön tétel (STATUS Q136).
