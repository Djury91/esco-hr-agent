# ADR-007: A helyi LLM kiválasztása

- **Állapot:** Javasolt – mérésre vár (L2 sebesség, L1 magyar minőség; `spikes/README.md`)
- **Dátum:** 2026-12-11
- **Kapcsolódik:** DESIGN 8., 9., 12.3 fejezet, ADR-002, ADR-012

## Kontextus

Fizetős API nem használható. A referenciagép 4 magos, 16 GB RAM, GPU nélkül; a Docker Desktop
WSL2-gépe alapból 8 GB-ot kap. A modellnek magyarul kell jól írnia és megbízhatóan JSON-t adnia.
CPU-n a dekódolás memória-sávszélesség-korlátos (minden token az összes súlyt beolvassa), a
prefill számításkorlátos; mindkettő a modell méretével nő. A C: meghajtón kb. 26 GB szabad.

## Lehetőségek (ollama.com, 2026-12-11)

| Jelölt | Méret | Rövid digest | Erősség | Kockázat |
|---|---:|---|---|---|
| `qwen3.5:4b-q4_K_M` | 3,3 GB | `d8b0f5e9760c` | legújabb Qwen-generáció; erős JSON-követés | gondolkodó mód (ki kell kapcsolni); nem használt vision-rész a méretben |
| `gemma3:4b-it-q4_K_M` | 3,4 GB | `68ceab7e468a` | 140+ nyelvre hirdetett, többnyelvű múlt; nincs gondolkodó mód | JSON-fegyelem mérendő |
| `qwen3:4b-instruct-2507-q4_K_M` | 2,5 GB | `0edcdef34593` | a legkisebb, csak szöveg, nem gondolkodó: a leggyorsabb dekódolás várható | magyar minőség mérendő |

Tartalék: `gemma4:e2b-it-q4_K_M` (4,6 GB), `ministral-3:3b` (3,0 GB). Kizárva: `gemma4:e4b`
(6,6 GB, nem fér el a 8 GB-os WSL-gépben a többi szolgáltatással), `llama3.2:3b` (a magyar nem
hivatalosan támogatott nyelve), 7–9B modellek (kb. feleakkora dekódolási sebesség; a `high`
profilnak maradnak).

## Döntési szabály

1. L2: prefill és decode token/s, betöltési idő, memória, párhuzamos dekódolás, modellenként.
2. L1: 14 valós feladat (CV-kinyerés, injekció, maszkolt PII, útválasztás, lekérdezés-
   újrafogalmazás, magyar összefoglaló, interjúkérdések). Kapuk: ≥ 11/12 érvényes JSON a javítás
   után, nulla hivatkozás a megadott halmazon kívül, az injekció hatástalan, nincs helyőrző-
   szivárgás, útválasztás ≥ 4/5. Minőségpont (Q, 0–100) a kapun átjutott modellekre.
3. Választás: a legjobb Q, kivéve, ha egy másik, kapun átjutott modell legfeljebb 5 ponttal
   rosszabb és legalább 25%-kal gyorsabb az útvonal-súlyozott becsült késleltetésben.

## Döntés

Mérésre vár. Rögzítendő: címke, teljes digest, kvantálás, Q, kapuk, sebességek, a becsült
útvonal-késleltetés, és a `low` profil kisebb testvérmodellje (csak L2-vel mérve).

## Következmények

- A `HW_PROFILE=default` a nyertest használja, az `ollama-init` ellenőrzi a digestjét.
- Minden értékelés és terheléses futás rögzíti a címkét és a digestet.
- Ha egyik jelölt sem jut át a kapukon, a tartalékokat mérjük; ha azok sem, a kapukat **nem**
  lazítjuk, hanem a feladatot (promptot, sémát) egyszerűsítjük, és ezt külön ADR rögzíti.

## Mérés

L2 és L1 a `spikes/README.md` szerint, a referenciagépen, Ollama 0.40.21-gyel Dockerben.
