# A kézzel írt rész (T-47, a futás után)

A fenti, a `poe loadtest-report` által írt részben egyetlen mért számot sem változtattam. Ez a rész kézzel készült; a `poe loadtest-report` újrafuttatása a fájlt felülírja, ezért a kézi rész másolata az `eval/results/loadtest/kezi-reszek.md` fájlban is megvan.

**Közös jelölés minden táblázathoz és számhoz ebben a fájlban:** hardverprofil `04faaa656734` (valódi modellű sorok, a profil a fenti Hardverprofil szakaszban) és `02cf9691344a` (mock sorok); modell digest `68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7` (gemma3:4b-it-q4_K_M; a mock sorokon nincs modell). A referenciagép: 11th Gen Intel Core i7-1165G7, 4 fizikai / 8 logikai mag, AVX2 és AVX-512, 16 GB RAM, Windows 11, a Docker VM 6 GB, Ollama 0.40.21, `num_ctx` 4096, `num_thread` 4, `OLLAMA_NUM_PARALLEL` 1. Kód: `2ba2a49` (`dirty: false`).

## Futások ideje és beállításai (AC-2)

A mérés kezdete 2026-12-15 18:41, vége 23:27 (helyi idő), üres gépen, egyszerre egy valódi-modelles futással. A becslés a `poe loadtest-matrix` terve (BECSLÉS, nem mérés).

| Futás | Kérés | Párh. | Háttér | Kinyerési gyorsítótár | `LLAMA_ARG_CACHE_RAM` | `use_mmap` | Mért fal-idő (s) | Részek | Becsült idő |
|---|---:|---:|---|---|---:|---|---:|---:|---|
| T1-c1 | 200 | 1 | mock | be (alapérték) | n/a | n/a | 148,6 | 1 | percek |
| T1-c2 | 200 | 2 | mock | be | n/a | n/a | 144,0 | 1 | percek |
| T1-c4 | 200 | 4 | mock | be | n/a | n/a | 142,3 | 1 | percek |
| T1-c8 | 200 | 8 | mock | be | n/a | n/a | 177,7 | 1 | percek |
| T3 | 50 | 1 | valódi | ki | 0 | false | 4279,9 | 12 | 2 ó 29 p |
| T4 | 50 | 1 | valódi | be (hideg) | 0 | false | 4876,4 | 14 | 31 p 40 mp |
| T5-c2 | 20 | 2 | valódi | be (hideg) | 0 | false | 1662,2 | 7 | 25 p 20 mp (a két párhuzamosság együtt) |
| T5-c4 | 20 | 4 | valódi | be (hideg) | 0 | false | 1428,6 | 3 | (lásd fent) |
| T6 | 10 | 1 | valódi | ki | 1024 | false | 524,4 | 2 | 29 p 50 mp |
| T7 | 10 | 1 | valódi | ki | 0 | true | 564,5 | 2 | 29 p 50 mp |
| T3-kontroll-a | 14 (10 kellett) | 1 | valódi | ki | 0 | false | n/a (a rész 540 s-nál ért véget) | 2 | nincs a tervben |
| T3-kontroll-b | 13 (10 kellett) | 1 | valódi | ki | 0 | false | n/a | 2 | nincs a tervben |

A valódi sorok a becsültnél gyorsabbak (T3: 71 perc a becsült 149 helyett), mert a becslés a T-37 kalibrációjának lassabb sebességével számol; a mért futás tokensebessége nagyobb volt (lásd a becslés/mérés táblákat a fenti futásonkénti szakaszokban, AC-6). A fenti futásonkénti táblák a becslést és a mérést útvonalanként, különbséggel mutatják.

A T1-c8 első futása érvénytelen volt: a harness egy hosszú parancsot a háttérbe tett, és a folytató parancsot újra indítottam, így két kliens futott ugyanazon a mappán (201 ismétlődő kérés-rekord). A mappa `T1-c8.invalid-1855` néven félre van téve (nem törölve), a sor újrafutott; a fenti T1-c8 az újrafutás.

A mock sorok első hasznos tartalma (Q141): `T1-c1` `cv_match/run` első tartalom p50 99 ms a teljes 1490 ms ellen, `job_profile/run` 71 ms a 216 ms ellen; mind a 165 tartalmat adó kérésnél az első tartalom ideje kisebb a teljes időnél (a négy T1 futás mindegyikén). A `job_profile` kérések (80 / futás) mind sikeresek.

## Az O1 mérése és a kinyerési gyorsítótár állapota (AC-4)

Döntés a T4 előtt (Q144, Q152): a `warm-cache` a T-47 után fut, ezért a T4 és a T5 hideg kinyerési gyorsítótárral indult.

| Sor | LLM-hívás (50 kérés) | Prompt-token | Kimeneti token | `cache_hits` | Átlagos kérésidő (s) |
|---|---:|---:|---:|---:|---:|
| T3 (gyorsítótár nélkül) | 124 | 83 363 | 23 715 | 0 | 84,8 |
| T4 (gyorsítótárral) | 124 | 83 363 | 23 715 | 0 | 96,5 |

**A T4 nem mért gyorsítótár-hatást: nulla találat, a munka (hívás és token) azonos a T3-éval.** A T4 és a T3 közti 13,9%-os különbség nem a gyorsítótár hatása (az volna a „gyorsítótár lassít” téves következtetés), hanem a gép sebességének változása (lásd a következő szakaszt). Az O1 várt értéke (179 s -> 38 s) így **nincs mérve**; a mért 84,8 s -> 96,5 s nem hatás.

Ok (a kódból, nem javítva): a terheléses kliens minden kéréshez új munkamenetet nyit (`loadtest/client.py`), a munkamenet-hatókörű bejegyzések csak a memóriában élnek és a munkamenettel megszűnnek (`extraction/cache.py`, `put` a munkamenet-hatókörben), ezért a kérések között nincs találat. Találat csak a `demo` hatókörű, SQLite-ban tárolt bejegyzésekből lehetséges (`get` a munkamenet után a `demo`-t is olvassa), amelyeket kizárólag a `warm-cache` ír (`extraction/warm.py`, `scope=DEMO`); azt a döntés szerint nem futtattam. A CV-k közben ismétlődnek: a terv 50 kérésében minden `cv_match` ugyanaz a három CV (`cv-01`, `cv-02`, `cv-03`), a `cv_skills` és az `interview_prep` hat CV-n forog. Tehát ez **nem terméshiba**, hanem a T4 sor tervezési hiánya: hideg `demo` gyorsítótárral a T4 nem mérhet hasznot. Javítás: a `warm-cache` (T-37 AC-10) után a T4-et és a T5-öt újra kell futtatni; a kliensnek vagy a munkamenet-hatókörön kívüli bejegyzést kell használnia, vagy kérésenként több üzenetet küldeni ugyanabban a munkamenetben.

Útvonalanként az LLM-hívások a T4 nyomaiból: `job_profile` 2,0, `cv_match` 4,0 (CV-nként egy kinyerés és a közös lépések), `cv_skills` 2,1, `interview_prep` 1,0, `out_of_scope` 1,0 hívás kérésenként. A CV-nkénti kinyerést (`assess_candidate`) a `cv_match` és a `cv_skills` hívja; az `interview_prep` és az `out_of_scope` nem.

## Kontrollfutások és a gép sodródása (AC-5)

A T3 és a T4 azonos munkát végzett (124 hívás, 83 363 prompt- és 23 715 kimeneti token), de a gép tokensebessége futásról futásra változott:

| Futás (hardverprofil `04faaa656734`) | Prefill (token/s) | Decode (token/s) | Megjegyzés |
|---|---:|---:|---|
| T3, mind az 50 kérés | 48,2 | 9,6 | |
| T4, mind az 50 kérés | 41,0 | 8,6 | azonos munka, -15% prefill |
| T5-c2 / T5-c4 | 47,7 / 60,4 | 9,4 / 10,2 | |
| T3 első 10 kérése | 40,6 | 8,7 | hideg indulás, az éjszaka legalacsonyabb értéke |
| kontroll-a első 10 kérése | 56,6 | 10,5 | a T3 stackje, 22:30 |
| kontroll-b első 10 kérése | 56,5 | 10,4 | a T3 stackje, 23:09 |

A sodródás tehát nem egyenletes romlás: a T3 első 10 kérése a leglassabb (talán a Docker Desktop újraindítása utáni hideg VM), a későbbi futások gyorsabbak. A két kontroll azonos stacken 1%-on belül egyezik (55,6 és 56,0 s a 10 kérés átlaga), ez a bizonyíték arra, hogy a kontroll-átlag (55,8 s) stabil alap. A kontrollok `plan.sha256` értéke egyezik a T3-éval (`86c677c8...0017a0`), vagyis ugyanaz a 10 kérés.

A T6 és a T7 ugyanazon az első 10 kérésen (indexek 0–9), a kérésenkénti idő másodpercben:

| Index | Útvonal | T3 | kontroll-a | T6 | T7 | kontroll-b |
|---:|---|---:|---:|---:|---:|---:|
| 0 | job_profile | 59,3 | 43,7 | 43,1 | 44,3 | 44,6 |
| 1 | job_profile | 51,5 | 37,6 | 34,7 | 38,0 | 38,4 |
| 2 | interview_prep | 17,5 | 13,1 | 12,8 | 13,0 | 13,4 |
| 3 | job_profile | 52,1 | 39,0 | 34,7 | 39,3 | 39,5 |
| 4 | cv_match | 192,2 | 151,0 | 152,3 | 153,8 | 153,2 |
| 5 | cv_match | 190,3 | 152,4 | 130,1 | 152,5 | 151,8 |
| 6 | out_of_scope | 16,5 | 12,5 | 11,5 | 11,5 | 12,6 |
| 7 | job_profile | 62,5 | 49,6 | 46,4 | 46,7 | 49,4 |
| 8 | interview_prep | 17,4 | 12,4 | 12,2 | 13,1 | 12,0 |
| 9 | job_profile | 61,2 | 44,4 | 39,3 | 45,1 | 45,2 |
| átlag (s) | | 72,0 | 55,6 | 51,7 | 55,7 | 56,0 |
| prefill (token/s) | | 40,6 | 56,6 | 70,7 | 57,3 | 56,5 |
| decode (token/s) | | 8,7 | 10,5 | 10,5 | 10,4 | 10,4 |
| LLM-hívás / kimeneti token | | 21 / 3271 | 21 / 3271 | 21 / 3353 | 21 / 3271 | 21 / 3271 |

A T6 és a T7 a két kontroll átlagához (55,8 s) viszonyítva, a kérésenkénti tokensebességek az indexek összesített idejéből:

| Mutató | T3-hoz (a generált javaslat alapja) | a kontroll-átlaghoz (sodródás-korrigált) | ADR-012 küszöb |
|---|---|---|---|
| T6 átlagos idő | 72,1 -> 51,8 s (-28,2%) | 55,8 -> 51,7 s (**-7,3%**) | legalább -15% |
| T6 prefill | 33,8 -> 19,4 s kérésenként | 56,6 -> 70,7 token/s (+25%) | n/a |
| T7 decode | 8,7 -> 10,4 token/s (lassulás -20,6%) | 10,5 -> 10,4 token/s (**-0,4%**) | legfeljebb 5% lassulás |
| T7 az Ollama-konténer csúcsa | 3,59 -> 3,24 GiB (0,35) | 3,61 (a két kontroll átlaga) -> 3,24 GiB (**0,37**) | legalább 1 GiB kevesebb |

**A generált `loadtest-switches` javaslat a T3-hoz van mérve, és a sodródás miatt nem érvényes.** A T3 első 10 kérése 29%-kal lassabb volt, mint a két kontroll, ezért a generált „O2: átáll (-28,2%)” a gép sebességének változását is a kapcsoló javára írja. A sodródás-korrigált összevetés szerint a T6 nyeresége -7,3% (kevesebb a 15%-nál), tehát az ADR-012 szabálya szerint a `LLAMA_ARG_CACHE_RAM=1024` **marad** kikapcsolva; a `use_mmap` decode-feltétele teljesül (-0,4%), a memóriafeltétele (legalább 1 GiB) nem (0,37 GiB), tehát **marad**. Az ADR-012 küszöbei változatlanok, csak az alap változott. A T6 nyeresége kérésenként rendezett: a `job_profile` kérések 6–12%-kal gyorsabbak, a `cv_match` kérések egyike 14%-kal, a másik 0%-kal; a közös előtag újrahasználata ott működik, ahol a hívások előtagja megegyezik (az 5. kérés prefillje 128 token/s a kontrollok 58 token/s-ával szemben). A T6 egy kérésénél a kimeneti token 82-vel több (3353 a 3271 helyett): az előtag-gyorsítótár a hőmérsékletű-0 kimenetet is változtathatja, ez nincs külön vizsgálva. **A váltás javaslat, a döntés a vezénylőé.**

## A 6 GB-os VM cserehelye soronként (AC-8)

Minden valódi sor `memory.jsonl` pillanatképeiből (a VM a Docker Desktop WSL2 virtuális gépe, 5,79 GiB; hardverprofil `04faaa656734`):

| Sor | Pillanatkép | VM használt, max (GiB) | VM elérhető, min (GiB) | VM cserehely min / medián / max (GiB) | Ollama-konténer max (GiB) | Windows szabad min (GB) | Commit max |
|---|---:|---:|---:|---|---:|---:|---:|
| T3 | 55 | 5,10 | 0,46 | 0,55 / 0,86 / 0,93 | 3,59 | 3,86 | 67,9% |
| T4 | 57 | 5,11 | 0,46 | 0,32 / 0,63 / 0,72 | 3,55 | 3,68 | 67,1% |
| T5-c2 | 20 | 5,05 | 0,52 | 0,72 / 0,72 / 0,76 | 3,46 | 3,78 | 66,7% |
| T5-c4 | 15 | 5,02 | 0,54 | 0,72 / 0,75 / 0,76 | 3,44 | 4,46 | 66,7% |
| kontroll-a | 13 | 5,14 | 0,43 | 0,33 / 0,55 / 0,62 | 3,57 | 3,87 | 66,8% |
| **T6 (cache RAM 1024)** | 9 | 5,22 | **0,35** | 0,56 / **1,53** / **1,54** | **3,98** | 3,90 | 66,8% |
| **T7 (use_mmap)** | 9 | **4,26** | **1,31** | 0,76 / 0,80 / 0,80 | **3,24** | 3,81 | 66,8% |
| kontroll-b | 13 | 5,20 | 0,36 | 0,46 / 0,69 / 0,73 | 3,65 | 3,78 | 66,9% |

- **Minden valódi soron a VM cserehelyet használ (0,3–1,5 GiB), a verdikt „Nem fér el”** (DESIGN 12.2), a T-29 mérésével egyezően (Q156).
- **T6:** az ADR-012 cache-szabálya csak a Windows szabad memóriáját és a commitot nézi (3,90 GB, 66,8%: teljesül), de a VM cserehelye a T6-on a kontrollok mediánjának (0,55 és 0,69 GiB) több mint kétszeresére nő (1,53 GiB), az elérhető memória 0,35 GiB-ra csökken, az Ollama-konténer 3,98 GiB. A T6 tehát a sebességnyereség (-7,3%) mellett tovább nyomja a VM-et a cserehelyre; ez a szabály szerint nem akadály, de a döntés mellé tartozik.
- **T7 (a 12.2 első tartaléklépése):** a VM használt memóriája 0,9 GiB-tal kisebb (4,26 a 5,14–5,20 helyett), az elérhető 1,31 GiB; a cserehely 0,8 GiB maradt, mert a már kiírt oldalak nem kerülnek vissza (a VM nem indult újra a sorok között). A decode nem lassult. Az Ollama-konténer csúcsa 0,37 GiB-tal kisebb: ez az ADR-012 1 GiB-os küszöbe alatt marad, ezért a szabály szerint nem kapcsol át, de a VM szintjén a nyomás érdemben enyhül. A 12.2 szerinti új memóriamérést (T-29) a döntés után kell megismételni; a tartaléklépés (`use_mmap: true`) megnevezve, kártyába/ADR-be a vezénylő vezeti.

## A mérés korlátai (AC-7)

- Egy gép (i7-1165G7, 4 mag, 16 GB), egy mérés soronként: nincs ismétlés, csak a két kontroll adja a zaj becslését (1%). A gép sebessége futások között 40–60 token/s prefill között ingadozott; a sorok közötti 15% alatti különbség nem megbízható.
- Szintetikus keverék (40% `job_profile`, 30% `cv_match`, 15% `cv_skills`, 10% `interview_prep`, 5% `out_of_scope`), hat szintetikus CV, egy modell; valódi felhasználói minta ettől eltérhet.
- Az ember ideje kimarad: a kliens azonnal válaszol, nincs olvasási és gondolkodási idő, nincs egyidejű valódi felhasználó.
- A párhuzamosság nem ad átvitelt (O5): a T5-c2 0,7 és a T5-c4 0,8 kérés/perc a T3 0,7 kérés/percéhez képest, miközben a `queue_ms` p50 83 s (c2) és 174 s (c4): a kérések a modellszerveren sorban állnak. Az O5 „mérve, elvetve”.
- A T4 nem mért gyorsítótár-hatást (lásd fent); a T5 is hideg gyorsítótárral futott, így a gyorsítótárral mért sorban állás nem a gyorsítótár hatását mutatja.
- A T6 és a T7 csak 10 kérés; a kérések 5 útvonalból 4-et fednek (a 10 kérésben nincs `cv_skills`).
- A számok a referenciagépre igazak; más gépen a `poe calibrate` prefill- és decode-sebességével kell átszámolni (becsült idő = Σ prompt/prefill + kimenet/decode).
- A memória a VM szintjén mért pillanatképekből áll (kb. 30 s közökkel); egy rövid csúcs kimaradhat.

## Optimalizációs javaslatok a mért adatból

1. **Gyorsítótár a kérések között (O1 valódi mérése):** a `warm-cache` után a T4 újrafuttatása. Várt hatás: a `cv_match` 4 hívásából 3 CV-kinyerés (assess_candidate a kérésidő 78,6%-a) kiesik, a `cv_match` kb. 190 s-ról a tervezett ~40 s-ra csökken (a képlet 179 -> 38 s értéke a keverék átlagára).
2. **`use_mmap: true` a memóriahiány miatt (12.2):** a VM használt memóriája -0,9 GiB, a decode változatlan; ha a 6 GB-os VM cserehelyezése gond, ez az első lépés, a küszöböt (1 GiB az Ollama-konténeren) a vezénylő mérlegelje a VM-szintű mérés fényében.
3. **Prompt-előtag gyorsítótár (`LLAMA_ARG_CACHE_RAM=1024`) csak a VM-bővítéssel együtt:** a sodródás-korrigált nyereség -7,3% (a `job_profile` -6–12%), de a VM cserehelye 1,5 GiB-ra nő; 8 GB-os VM-mel vagy mmap-pal együtt újramérendő.
4. **A `plan` és a `compose_answer` hívás rövidítése:** a decode az idő 58,9%-a (T3), a kimeneti tokenek száma a fő költség; rövidebb kimenet közvetlenül csökkenti a kérésidőt (9 token/s decode mellett 100 token ~11 s).
