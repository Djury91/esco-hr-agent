# A kézzel írt rész (T-47, a futás után; a meleg T4 és T5, valamint a K1, T6, T7, K2: 2026-12-16)

A fenti, a `poe loadtest-report` által írt részben egyetlen mért számot sem változtattam. Ez a rész kézzel készült; a `poe loadtest-report` újrafuttatása a fájlt felülírja, ezért a kézi rész másolata az `eval/results/loadtest/kezi-reszek.md` fájlban is megvan.

**Közös jelölés minden táblázathoz és számhoz ebben a fájlban:** modell digest `68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7` (gemma3:4b-it-q4_K_M; a mock sorokon nincs modell). Hardverprofil: `04faaa656734` (T3, T4, T5, a 2026-12-15-i T6 és T7 és a két ad hoc kontroll), `67ae608d9ab5` (K1, T6, T7, K2, 2026-12-16) és `02cf9691344a` (mock sorok). A `04faaa656734` és a `67ae608d9ab5` ugyanaz a gép, ugyanaz az Ollama (0.40.21, képe `sha256:8079c3b9...`) és ugyanaz a szerverkép (2026-12-16 00:22, `ad56397`); a hash a mérőkliens kódja (`src` fa `49fe96a1` a `2ba2a49` és az `f262e85` kliensnél, `8972b041` az összevont `1687a4b` kliensnél) és az adatmappa leírása (abszolút, illetve relatív `data`) miatt más. A referenciagép: 11th Gen Intel Core i7-1165G7, 4 fizikai / 8 logikai mag, AVX2 és AVX-512, 16 GB RAM, Windows 11, a Docker VM 6 GB, `num_ctx` 4096, `num_thread` 4, `OLLAMA_NUM_PARALLEL` 1. Minden kliens `dirty: false`.

**A generált rész kódja (STATUS Q172):** a fenti generált rész a `main` generátorával (`1687a4b`) készült. A kapcsolók alapvonala a K1 és a K2 mátrixfutás (STATUS Q159): azonos 10 kérés (`plan.sha256` `fac8a3b8...`), azonos hardverprofil, a sor saját stackje. A 2026-12-15-i T6 és T7 (`T6.1215`, `T7.1215`) és a két ad hoc kontroll (`T3-kontroll-a`, `-b`) nem mátrixfutás, a generált rész nem számol velük; itt összevetésként állnak.

## Futások ideje és beállításai (AC-2)

Az első mérés 2026-12-15 18:41-től 23:27-ig (helyi idő) futott, üres gépen, egyszerre egy valódi-modelles futással. A meleg T4 és T5 2026-12-16 10:10 és 10:49 között futott, egy frissen indult gépen: a Windows Update 01:59-kor újraindította a gépet (KB5143899), utána áramszünet volt, a gép 10:06-kor indult. A K1 11:49 és 11:59, a T6 12:26 és 12:35, a T7 12:36 és 12:46, a K2 12:46 és 12:56 között futott, előtte mindegyiknél újraindult az Ollama- és az API-konténer a sor beállításaival. A becslés a `poe loadtest-matrix` terve (BECSLÉS, nem mérés).

| Futás | Kérés | Párh. | Háttér | Kinyerési gyorsítótár | `LLAMA_ARG_CACHE_RAM` | `use_mmap` | Mért fal-idő (s) | Részek | Becsült idő |
|---|---:|---:|---|---|---:|---|---:|---:|---|
| T1-c1 | 200 | 1 | mock | be (alapérték) | n/a | n/a | 148,6 | 1 | percek |
| T1-c2 | 200 | 2 | mock | be | n/a | n/a | 144,0 | 1 | percek |
| T1-c4 | 200 | 4 | mock | be | n/a | n/a | 142,3 | 1 | percek |
| T1-c8 | 200 | 8 | mock | be | n/a | n/a | 177,7 | 1 | percek |
| T3 | 50 | 1 | valódi | ki | 0 | false | 4279,9 | 12 | 2 ó 29 p |
| T4 | 50 | 1 | valódi | be (meleg, a `warm-cache` után) | 0 | false | 1282,9 | 4 | 31 p 40 mp |
| T5-c2 | 20 | 2 | valódi | be (meleg) | 0 | false | 481,3 | 3 (az utolsó üres) | 25 p 20 mp (a két párhuzamosság együtt) |
| T5-c4 | 20 | 4 | valódi | be (meleg) | 0 | false | 479,4 | 2 | (lásd fent) |
| K1 | 10 | 1 | valódi | ki | 0 | false | 563,7 | 2 | 29 p 50 mp |
| T6 | 10 | 1 | valódi | ki | 1024 | false | 544,1 | 2 | 29 p 50 mp |
| T7 | 10 | 1 | valódi | ki | 0 | true | 585,3 | 2 | 29 p 50 mp |
| K2 | 10 | 1 | valódi | ki | 0 | false | 581,2 | 2 | 29 p 50 mp |
| T6.1215 | 10 | 1 | valódi | ki | 1024 | false | 524,4 | 2 | 29 p 50 mp |
| T7.1215 | 10 | 1 | valódi | ki | 0 | true | 564,5 | 2 | 29 p 50 mp |
| T3-kontroll-a | 14 (10 kellett) | 1 | valódi | ki | 0 | false | n/a (a rész 540 s-nál ért véget) | 2 | nincs a tervben |
| T3-kontroll-b | 13 (10 kellett) | 1 | valódi | ki | 0 | false | n/a | 2 | nincs a tervben |
| T4.hideg-1215 | 50 | 1 | valódi | be (hideg) | 0 | false | 4876,4 | 14 | 31 p 40 mp |
| T5-c2.hideg-1215 | 20 | 2 | valódi | be (hideg) | 0 | false | 1662,2 | 7 | 25 p 20 mp |
| T5-c4.hideg-1215 | 20 | 4 | valódi | be (hideg) | 0 | false | 1428,6 | 3 | (lásd fent) |
| T4.reszleges-0200 | 18 (50-ből) | 1 | valódi | be (meleg) | 0 | false | n/a (megszakadt) | 2 | nem számít bele |
| T6.reszleges-1207 | 5 (10-ből) | 1 | valódi | ki | 1024 | false | n/a (megszakadt) | 1 | nem számít bele |

A valódi sorok a becsültnél gyorsabbak (T3: 71 perc a becsült 149 helyett), mert a becslés a T-37 kalibrációjának lassabb sebességével számol; a mért futás tokensebessége nagyobb volt (lásd a becslés/mérés táblákat a fenti futásonkénti szakaszokban, AC-6). A fenti futásonkénti táblák a becslést és a mérést útvonalanként, különbséggel mutatják. A meleg T4-nél a becslés 34–48%-kal nagyobb a mérésnél: a mért hívásszámmal számol, de a kalibráció lassabb gépsebességével. A T5-nél a becslés kisebb a mérésnél, mert a párhuzamos kérések sorban állását nem modellezi.

A T1-c8 első futása érvénytelen volt: a harness egy hosszú parancsot a háttérbe tett, és a folytató parancsot újra indítottam, így két kliens futott ugyanazon a mappán (201 ismétlődő kérés-rekord). A mappa `T1-c8.invalid-1855` néven félre van téve (nem törölve), a sor újrafutott; a fenti T1-c8 az újrafutás.

A hideg T4 és T5 (2026-12-15, `*.hideg-1215`) a `warm-cache` előtt futott, ezért nem mért gyorsítótár-hatást (lásd AC-4); a mappák félre vannak téve, nem törölve. A meleg T4 első futása (`T4.reszleges-0200`, 01:48–01:59) 18 kérés után megszakadt, mert a Windows Update újraindította a gépet. Nem folytattam, hanem elölről futtattam (STATUS Q170): az első 18 kérés az újraindítás előtti, lassabb gépen futott (prefill 40,4, decode 8,8 token/s a reggeli 55,3 és 10,7 helyett), a folytatás egy futáson belül keverte volna a kettőt.

A T6 első futása (`T6.reszleges-1207`, 11:59–12:07) 5 kérés után megszakadt: 12:06-kor elindult a Windows modultelepítője (`TiWorker`, kb. 1 GB), és a fejlesztői környezet memóriaőre leállította a háttérben futó klienst. A kliens saját memóriaőre (1,5 GB szabad Windows-memória, 90% commit) nem jelzett; a futás alatt 4,0–4,8 GB volt szabad. A T6-ot nem folytattam, hanem friss Ollamával elölről futtattam (STATUS Q179): a T6 a kérések közötti prompt-gyorsítótárat méri, és a megszakított kérést a szerver befejezte, így a folytatás melegebb gyorsítótárat talált volna. A T6, a T7 és a K2 ezért előtérben, legfeljebb kb. 7 perces részekben futott (STATUS Q180).

A mock sorok első hasznos tartalma (Q141): `T1-c1` `cv_match/run` első tartalom p50 99 ms a teljes 1490 ms ellen, `job_profile/run` 71 ms a 216 ms ellen; mind a 165 tartalmat adó kérésnél az első tartalom ideje kisebb a teljes időnél (a négy T1 futás mindegyikén). A `job_profile` kérések (80 / futás) mind sikeresek.

## Az O1 mérése és a kinyerési gyorsítótár állapota (AC-4)

Az első mérésben a T4 és a T5 hideg kinyerési gyorsítótárral indult (Q144, Q152), és nulla találatot adott. Az ok nem termékhiba (Q160, Q168): a terheléses kliens minden kéréshez új munkamenetet nyit (`loadtest/client.py`), a munkamenet-hatókörű bejegyzések csak a memóriában élnek és a munkamenettel megszűnnek (`extraction/cache.py`), ezért a kérések között nincs találat. Találat csak a `demo` hatókörű, SQLite-ban tárolt bejegyzésekből lehet, amelyeket kizárólag a `warm-cache` ír (`extraction/warm.py`, `scope=DEMO`). A `warm-cache` 2026-12-16 01:39–01:47 között lefutott (6 CV, 0 hibás, T-37 AC-10), utána a T4 és a T5 újrafutott. A terv 50 kérésében minden `cv_match` ugyanaz a három CV (`cv-01`, `cv-02`, `cv-03`), a `cv_skills` és az `interview_prep` hat CV-n forog. A meleg T4-ben minden `cv_match` 3, minden `cv_skills` legalább 1 találatot kapott (54 összesen); a `job_profile`, az `interview_prep` és az `out_of_scope` nem kinyer, ott 0.

| Sor | LLM-hívás (50 kérés) | Prompt-token | Kimeneti token | `cache_hits` | Átlagos kérésidő (s) |
|---|---:|---:|---:|---:|---:|
| T3 (gyorsítótár nélkül, 2026-12-15) | 124 | 83 363 | 23 715 | 0 | 84,8 |
| T4 hideg (`T4.hideg-1215`, 2026-12-15) | 124 | 83 363 | 23 715 | 0 | 96,5 |
| T4 meleg (`T4`, 2026-12-16, a `warm-cache` után) | 70 | 40 688 | 5 336 | 54 | 25,4 |

**A meleg T4 a munkát érdemben csökkenti:** 44%-kal kevesebb LLM-hívás, 51%-kal kevesebb prompt-token és 77%-kal kevesebb kimeneti token ugyanarra az 50 kérésre (azonos terv: `plan.sha256` `86c677c8...`). A `cv_match` kérésenként 4 helyett 1, a `cv_skills` 2,1 helyett 1 hívás: a CV-nkénti kinyerés kiesik, csak a `plan` és a `compose_answer` marad.

**A gép sebessége nem azonos a T3-éval.** A meleg T4 prefillje 55,3, decode-ja 10,7 token/s (a T3-é 48,2 és 9,6). A fenti generált sor „T3 -> T4: 84,8 s -> 25,4 s (70,0% csökkenés)” ezért a gép gyorsulását is a gyorsítótár javára írja. Az O1-et ezért ugyanazon az első 10 kérésen a K1 és a K2 átlagához mérem: ezek ugyanazon a napon, ugyanazzal a szerverképpel, a meleg T4 után 1–2 órával futottak (a kérésidő a `run` és a `confirm` szakasz összege, mint a generált részben):

| Útvonal (indexek) | K1 és K2 átlaga (s) | T4 meleg (s) | Eltérés |
|---|---:|---:|---:|
| `job_profile` (0, 1, 3, 7, 9) | 43,4 | 43,7 | +0,8% |
| `interview_prep` (2, 8) | 13,4 | 13,8 | +2,8% |
| `out_of_scope` (6) | 12,0 | 12,8 | +6,9% |
| a gyorsítótárat nem használó 8 kérés együtt | 255,6 | 259,0 | +1,3% |
| `cv_match` (4, 5) | 152,8 | 10,4 | **-93,2%** |
| mind a 10 kérés, átlag | 56,1 | 28,0 | **-50,1%** |

A gyorsítótárat nem használó kérések a kontrollokéval 1,3%-on belül egyeznek (a 2026-12-15-i ad hoc kontrollokkal 2,1%-on belül), tehát a kontrollok jó alapvonal. **A sodródással korrigált O1:** az azonos 10 kérésen -50,1%, a `cv_match` -93%. Az 50 kérés egészére a T3 átlagát a kontroll/T3 aránnyal (0,775, az első 10 kérésből) átszámolva 65,7 s -> 25,4 s, **kb. -61% (BECSLÉS:** a kontrollok csak az első 10 kérést fedik, `cv_skills` nincs köztük). Az O1 várt értéke a képlet szerint 179 s -> 38 s (-79%); a mért csökkenés kisebb, mert a `job_profile` (a keverék 40%-a) nem használ CV-kinyerést, és a gyorsítótár után a `plan` és a `compose_answer` hívás adja a kérésidőt.

Útvonalanként az LLM-hívások: a hideg T4 nyomaiból `job_profile` 2,0, `cv_match` 4,0 (CV-nként egy kinyerés és a közös lépések), `cv_skills` 2,1, `interview_prep` 1,0, `out_of_scope` 1,0 hívás kérésenként; a meleg T4-ben a `cv_match` és a `cv_skills` 1,0 (a generált becslés/mérés tábla). A CV-nkénti kinyerést (`assess_candidate`) a `cv_match` és a `cv_skills` hívja; az `interview_prep` és az `out_of_scope` nem.

## Kontrollfutások és a gép sodródása (AC-5)

A T3 és a hideg T4 azonos munkát végzett (124 hívás, 83 363 prompt- és 23 715 kimeneti token), de a gép tokensebessége futásról futásra változott:

| Futás | Prefill (token/s) | Decode (token/s) | Megjegyzés |
|---|---:|---:|---|
| T3, mind az 50 kérés | 48,2 | 9,6 | 2026-12-15 este |
| T4 hideg, mind az 50 kérés | 41,0 | 8,6 | azonos munka, -15% prefill |
| T5-c2 / T5-c4 hideg | 47,7 / 60,4 | 9,4 / 10,2 | |
| T3 első 10 kérése | 40,6 | 8,7 | hideg indulás, az este legalacsonyabb értéke |
| kontroll-a / kontroll-b első 10 kérése | 56,6 / 56,5 | 10,5 / 10,4 | a T3 stackje, 22:30 és 23:09 |
| T4 részleges (18 kérés) | 40,4 | 8,8 | 2026-12-16 01:48–01:59, az újraindítás előtt |
| T4 meleg, mind az 50 kérés | 55,3 | 10,7 | 2026-12-16 10:10, frissen indult gép |
| T5-c2 / T5-c4 meleg | 55,0 / 56,9 | 10,8 / 10,9 | |
| K1 / K2 | 55,7 / 55,8 | 10,8 / 10,3 | 2026-12-16 11:49 és 12:46 |

A sodródás nem egyenletes romlás: a T3 első 10 kérése a leglassabb (talán a Docker Desktop újraindítása utáni hideg VM), a későbbi futások gyorsabbak, éjjel 2-kor a gép ismét lassú, reggel, újraindítás után gyors. Az azonos stackű kontrollpárok egymáshoz közel vannak: a 2026-12-15-i kettő 0,9%-on (55,6 és 56,1 s), a K1 és a K2 2,7%-on belül (55,4 és 56,9 s). **A zaj tehát kb. 3%:** ennél kisebb különbséget két sor között nem tekintek hatásnak.

A K1, a T6, a T7 és a K2 ugyanazon az első 10 kérésen (indexek 0–9, `plan.sha256` `fac8a3b8...`), a kérésenkénti idő másodpercben; a 2026-12-15-i T6 és T7, a két ad hoc kontroll átlaga és a meleg T4 csak összevetésül:

| Index | Útvonal | K1 | T6 | T7 | K2 | T6.1215 | T7.1215 | kontroll-a és -b átlaga | T4 meleg |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | job_profile | 44,9 | 46,3 | 44,4 | 44,5 | 43,1 | 44,3 | 44,1 | 44,6 |
| 1 | job_profile | 38,0 | 36,1 | 39,1 | 38,7 | 34,7 | 38,0 | 38,0 | 38,8 |
| 2 | interview_prep | 13,2 | 12,4 | 13,3 | 13,5 | 12,8 | 13,0 | 13,3 | 13,9 |
| 3 | job_profile | 39,3 | 35,6 | 40,7 | 40,3 | 34,7 | 39,3 | 39,2 | 40,2 |
| 4 | cv_match | 149,9 | 154,4 | 157,5 | 156,6 | 152,5 | 154,0 | 152,4 | 14,6 |
| 5 | cv_match | 149,9 | 133,3 | 157,5 | 155,0 | 130,3 | 152,7 | 152,4 | 6,3 |
| 6 | out_of_scope | 12,1 | 12,5 | 11,7 | 11,9 | 11,5 | 11,5 | 12,6 | 12,8 |
| 7 | job_profile | 47,8 | 47,7 | 48,1 | 48,2 | 46,4 | 46,7 | 49,5 | 48,8 |
| 8 | interview_prep | 13,5 | 12,7 | 13,4 | 13,5 | 12,2 | 13,1 | 12,2 | 13,7 |
| 9 | job_profile | 45,4 | 40,4 | 46,9 | 46,5 | 39,3 | 45,1 | 44,8 | 46,1 |
| átlag (s) | | 55,4 | 53,1 | 57,3 | 56,9 | 51,8 | 55,8 | 55,9 | 28,0 |
| prefill (token/s) | | 55,7 | 68,3 | 55,7 | 55,8 | 70,7 | 57,3 | 56,6 | 56,6 |
| decode (token/s) | | 10,8 | 10,3 | 10,2 | 10,3 | 10,5 | 10,4 | 10,5 | 10,7 |
| LLM-hívás / kimeneti token | | 21 / 3271 | 21 / 3353 | 21 / 3271 | 21 / 3271 | 21 / 3353 | 21 / 3271 | 21 / 3271 | 15 / 1237 |

A kapcsolók a két kontroll átlagához mérve, mindkét napon:

| Mutató | 2026-12-16: K1 és K2 -> sor (a generált javaslat alapja) | 2026-12-15: az ad hoc kontrollok -> sor | ADR-012 küszöb |
|---|---|---|---|
| T6 átlagos idő | 56,1 -> 53,1 s (**-5,3%**) | 55,9 -> 51,8 s (-7,3%) | legalább -15% |
| T6 prefill | 24,6 -> 20,1 s kérésenként (-18,3%); 55,8 -> 68,3 token/s | 24,2 -> 19,4 s kérésenként; 56,6 -> 70,7 token/s | n/a |
| T7 decode | 10,5 -> 10,2 token/s (**-3,4%**) | 10,5 -> 10,4 token/s (-0,4%) | legfeljebb 5% lassulás |
| T7 az Ollama-konténer | 3,60 -> 3,46 GB (**0,13** kevesebb, a generált rész szerint) | 3,61 -> 3,24 GiB (0,37 kevesebb, csúcs) | legalább 1 GiB kevesebb |
| T7 a VM használt memóriája (medián) | 5,10 és 5,07 -> 4,19 GiB (-0,9) | 5,06 és 5,04 -> 4,22 GiB (-0,8) | nincs az ADR-012-ben (DESIGN 12.2) |

**A 2026-12-15-i, a T3-hoz mért generált javaslat nem érvényes:** a T3 első 10 kérése 29%-kal lassabb volt a két kontrollnál, így az akkori „O2: átáll (-28,2%)” a gép sebességének változását is a kapcsoló javára írta (STATUS Q168). **A mai, a K1 és a K2 mátrixfutáshoz mért javaslat érvényes** (azonos terv, azonos profil, a sor saját stackje), és ugyanazt mondja, mint a tegnapi kézi összevetés:

- **`LLAMA_ARG_CACHE_RAM=1024` marad kikapcsolva.** A nyereség -5,3% (tegnap -7,3%): a zaj (kb. 3%) felett, de messze a 15%-os küszöb alatt. A közös előtag újrahasználata a prefillt kérésenként 18%-kal rövidíti, de a kérésidő nagyobb része (55–60%) decode. Mindkét napon ugyanazok a kérések gyorsulnak (1, 3, 5, 9), és ugyanannál a három kérésnél (1, 3, 5) más a kimenet: 3353 kimeneti token a 3271 helyett. **A prompt-gyorsítótár tehát determinisztikusan megváltoztatja a 0 hőmérsékletű kimenetet;** bekapcsolva az értékelés és a terhelés más válaszokat mérne, mint kikapcsolva.
- **A `use_mmap` kapcsolószabálya nem teljesül** (a konténer 0,13 GB-tal kisebb, a küszöb 1 GiB), a decode-feltétel igen (-3,4%; tegnap -0,4%, a kettő a 3%-os zajon belül van). A VM szintjén viszont mindkét napon kb. 0,9 GiB-tal kevesebb a használt memória: a Docker a mappelt fájl lapjait a konténerhez számolja, ezért a konténer-szám alig változik. A `use_mmap: true` alapértelmezést ezért nem a kapcsoló, hanem a DESIGN 12.2 VM-szintű ítélete indokolja (T-50, STATUS Q167); a mai mérés ezt megismételte.

Az ADR-012 küszöbei változatlanok. **A váltás javaslat, a döntés a vezénylőé:** a kapcsolók maradnak, a `use_mmap` a T-50 kártyán, a saját memóriamérésével változik.

## A 6 GB-os VM cserehelye soronként (AC-8)

Minden valódi sor `memory.jsonl` pillanatképeiből (a VM a Docker Desktop WSL2 virtuális gépe, 5,79 GiB):

| Sor | Pillanatkép | VM használt, max (GiB) | VM elérhető, min (GiB) | VM cserehely min / medián / max (GiB) | Ollama-konténer max (GiB) | Windows szabad min (GB) | Commit max |
|---|---:|---:|---:|---|---:|---:|---:|
| T3 | 55 | 5,10 | 0,46 | 0,55 / 0,86 / 0,93 | 3,59 | 3,86 | 67,9% |
| T4 (meleg) | 30 | 5,13 | 0,44 | 0,26 / 0,49 / 0,63 | 3,52 | 3,53 | 60,1% |
| T5-c2 (meleg) | 13 | 5,08 | 0,48 | 0,63 / 0,66 / 0,67 | 3,44 | 4,91 | 59,8% |
| T5-c4 (meleg) | 10 | 5,09 | 0,47 | 0,66 / 0,66 / 0,67 | 3,44 | 4,91 | 59,8% |
| K1 | 9 | 5,16 | 0,41 | 0,31 / 0,68 / 0,68 | 3,60 | 3,93 | 63,1% |
| **T6 (cache RAM 1024)** | 9 | 5,23 | **0,34** | 0,31 / **1,31** / **1,32** | **3,79** | 4,45 | 61,6% |
| **T7 (use_mmap)** | 9 | **4,29** | **1,28** | 0,38 / 0,64 / 0,64 | 3,46 | 4,63 | 61,7% |
| K2 | 9 | 5,15 | 0,42 | 0,40 / 0,61 / 0,62 | 3,65 | 4,53 | 61,7% |
| T4.hideg-1215 | 57 | 5,11 | 0,46 | 0,32 / 0,63 / 0,72 | 3,55 | 3,68 | 67,1% |
| T5-c2.hideg-1215 | 20 | 5,05 | 0,52 | 0,72 / 0,72 / 0,76 | 3,46 | 3,78 | 66,7% |
| T5-c4.hideg-1215 | 15 | 5,02 | 0,54 | 0,72 / 0,75 / 0,76 | 3,44 | 4,46 | 66,7% |
| kontroll-a | 13 | 5,14 | 0,43 | 0,33 / 0,55 / 0,62 | 3,57 | 3,87 | 66,8% |
| T6.1215 (cache RAM 1024) | 9 | 5,22 | 0,35 | 0,56 / 1,53 / 1,54 | 3,98 | 3,90 | 66,8% |
| T7.1215 (use_mmap) | 9 | 4,26 | 1,31 | 0,76 / 0,80 / 0,80 | 3,24 | 3,81 | 66,8% |
| kontroll-b | 13 | 5,20 | 0,36 | 0,46 / 0,69 / 0,73 | 3,65 | 3,78 | 66,9% |

- **Minden valódi soron a VM cserehelyet használ (0,3–1,5 GiB), a verdikt „Nem fér el”** (DESIGN 12.2), a T-29 mérésével egyezően (Q156). A meleg T4 frissen indult VM-en is cserehelyet használ (az első pillanatképen már 0,26 GiB), tehát ez nem az esti futások maradéka.
- **T6:** az ADR-012 cache-szabálya csak a Windows szabad memóriáját és a commitot nézi (4,45 GB, 61,6%: teljesül), de a VM cserehelye a T6-on mindkét napon kb. 1 GiB-tal nő (ma 0,31-ről 1,31 GiB-ra, a K1 és a K2 mediánja 0,68 és 0,61), az elérhető memória 0,34 GiB-ra csökken, az Ollama-konténer 3,79 GiB. A T6 tehát a kis sebességnyereség (-5,3%) mellett a VM-et a cserehelyre nyomja.
- **T7 (a 12.2 első tartaléklépése):** a VM használt memóriája mindkét napon kb. 0,9 GiB-tal kisebb (ma 4,29 az 5,15–5,16 helyett), az elérhető 1,28 GiB a 0,41–0,42 helyett. A cserehely nem csökken (0,64 GiB), mert a korábban kiírt lapok nem kerülnek vissza: a VM a sorok között nem indult újra, csak a konténerek. A decode-lassulás a zajon belül van. A 12.2 szerinti új memóriamérés (T-29, tiszta VM-mel) a T-50 része (STATUS Q167).

## A mérés korlátai (AC-7)

- Egy gép (i7-1165G7, 4 mag, 16 GB), egy mérés soronként: nincs ismétlés, csak a kontrollpárok adják a zaj becslését (0,9% és 2,7%). A gép sebessége futások között 40–60 token/s prefill között ingadozott; a sorok közötti 3% alatti különbség nem hatás, és kontroll nélkül a 15% alatti sem megbízható. A T6 és a T7 két napon, két kontrollpárral futott: az eredmény iránya és a döntés mindkét napon ugyanaz.
- **A meleg T4 és T5, valamint a K1, T6, T7, K2 másik napon, újraindított és frissített gépen futott** (Windows Update KB5143899, 2026-12-16 01:59), mint a T3. A hardverprofil ezt nem mutatja, mert az OS-t build-revízió nélkül rögzíti (`10.0.26300`; STATUS Q171). Ezért az O1-et a K1 és a K2 kontrollhoz mérem (ugyanaz a nap, ugyanaz a szerverkép): a gyorsítótárat nem használó kérések 1,3%-on belül egyeznek velük. A szerverkép 2026-12-16 00:22-kor épült az `ad56397`-ből; a mérőkliens kódjához képest a szerver oldali `src` különbség a sebességre semleges (egy számláló az elejtett mondatokhoz, Q142, és a BM25 `stem` kapcsolója, alapból bekapcsolva).
- **Az O1 a legjobb eset:** a meleg T4-ben mind a hat CV előre melegített `demo` bejegyzés. Egy új, feltöltött CV első kinyerése mindig hideg (a munkamenet-hatókörű bejegyzés csak a munkameneten belül segít), tehát egy új CV-vel a `cv_match` a hideg időt fizeti (a kontrollokon kb. 150–157 s).
- Szintetikus keverék (40% `job_profile`, 30% `cv_match`, 15% `cv_skills`, 10% `interview_prep`, 5% `out_of_scope`), hat szintetikus CV, egy modell; valódi felhasználói minta ettől eltérhet.
- Az ember ideje kimarad: a kliens azonnal válaszol, nincs olvasási és gondolkodási idő, nincs egyidejű valódi felhasználó.
- A párhuzamosság nem ad átvitelt (O5): a meleg T5-c2 és T5-c4 2,5 kérés/perc a meleg T4 2,3 kérés/percéhez képest (+7%), miközben a kérésidő átlaga 25,4 s-ról 44,5 s-ra (c2) és 80,8 s-ra (c4) nő, a `queue_ms` p50 14,5 s (c2) és 49,0 s (c4): a kérések a modellszerveren sorban állnak (`OLLAMA_NUM_PARALLEL` 1). A hideg sorokon ugyanez: 0,7 és 0,8 kérés/perc a T3 0,7-éhez képest. Az O5 „mérve, elvetve”.
- A K1, a T6, a T7 és a K2 csak 10 kérés; a kérések 5 útvonalból 4-et fednek (a 10 kérésben nincs `cv_skills`).
- A T6 első futását a fejlesztői környezet memóriaőre szakította meg, amikor a Windows modultelepítője elindult (lásd AC-2); a sor elölről futott. A mérés alatt a háttérben futó Windows-szolgáltatásokat nem tudom kizárni, csak észlelni.
- A számok a referenciagépre igazak; más gépen a `poe calibrate` prefill- és decode-sebességével kell átszámolni (becsült idő = Σ prompt/prefill + kimenet/decode).
- A memória a VM szintjén mért pillanatképekből áll (kb. 30 s közökkel); egy rövid csúcs kimaradhat.

## Optimalizációs javaslatok a mért adatból

1. **Kinyerési gyorsítótár (O1, mérve):** a melegített CV-kkel a `cv_match` 153 s-ról 10 s-ra rövidül (azonos napon, azonos szerverképpel, -93%), a keverék átlaga kb. -50–61%. A bemutatóhoz a `warm-cache` a telepítés része legyen (README). Új CV-re a haszon csak a munkameneten belül jön; a munkamenetek közötti, tartalom-hash szerinti tartós gyorsítótár a következő lépés, ha a valódi használatban ugyanaz a CV több munkamenetben visszatér.
2. **`use_mmap: true` a memóriahiány miatt (12.2, T-50):** a VM használt memóriája -0,9 GiB (két napon megismételve), a decode-lassulás a zajon belül. Ez a 6 GB-os VM cserehelyezésének első lépése; a T-50 a termék alapértelmezésévé teszi, és tiszta VM-mel újraméri.
3. **Prompt-előtag gyorsítótár (`LLAMA_ARG_CACHE_RAM=1024`): nem.** A nyereség -5,3% és -7,3% (két nap), a VM cserehelye kb. 1 GiB-tal nő, és a kimenet megváltozik. Csak nagyobb VM-mel és a kimenet-változás értékelésével volna újramérendő.
4. **A `plan` és a `compose_answer` hívás rövidítése:** a gyorsítótár után ez a két hívás adja a kérésidő 96%-át (meleg T4: `plan` 51,8%, `compose_answer` 44,1%); a decode a hideg T3-ban az idő 58,9%-a, a meleg T4-ben 40,4%-a. Rövidebb kimenet közvetlenül csökkenti a kérésidőt (10,7 token/s decode mellett 100 token kb. 9 s).
