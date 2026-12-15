# Állapot

A projekt fázisai és a feladatkártyák állapota. A vezénylő (fő session) frissíti minden
ágensfutás és minden jóváhagyás után.

## Fázisok

| Fázis | Tartalom | Állapot | Kapu |
|---|---|---|---|
| F0 | Alapok: repó, eszközök, ágensek, skillek, elvek | kész (`b332824`) | jóváhagyva |
| F1 | Tervezés: `docs/DESIGN.md`, ADR 001–013, mérések (`spikes/`: S1, S2, E0, E1, R1, L1, L2, M1) | kész (2026-12-13); LLM: gemma3:4b (Q61, Q83) | jóváhagyva (Q90) |
| F2 | Feladatkártyák: `docs/tasks/` (48 kártya), a DESIGN 19.2 három szelete szerint | kész (2026-12-13) | jóváhagyva (Q91) |
| F3 | Implementálás 19 csomagban (teszt → kód → átnézés; `docs/tasks/README.md`) | folyamatban: az 1–8. csomag kész; a 9. csomag (T-23, T-24) következik | zöld `poe check` |
| F4 | Funkcionális eval és terhelésteszt | – | – |
| F5 | README és átadás | – | felhasználó |

## Kártyák

| ID | Cím | Méret | Függ | Állapot | Ág | Utolsó átadás |
|---|---|---|---|---|---|---|
| T-01 | Projektváz, beállítások, tesztjelölők (1. szelet, solo) | M | – | done | `feat/cs-01-alapok` | 2026-12-13, code-reviewer |
| T-02 | ESCO-rekordok, snapshot-formátum és SQLite-katalógus (1. szelet, solo) | M | T-01 | done | `feat/cs-01-alapok` | 2026-12-13, code-reviewer |
| T-03 | LLM-protokoll, mock háttér, prompt-betöltő, strukturált kimenet (1. szelet, solo) | M | T-01 | done | `feat/cs-01-alapok` | 2026-12-13, code-reviewer |
| T-04 | RAG-algráf: `formulate_query`, `hybrid_retrieve`, `grade`, `search_esco` (1. szelet) | M | T-01, T-02, T-03 | done | `feat/cs-02-jaro-vaz` | 2026-12-13, code-reviewer |
| T-05 | Fő állapot, nyomkövetés, útválasztók (1. szelet) | M | T-01, T-03, T-04 | done | `feat/cs-02-jaro-vaz` | 2026-12-13, code-reviewer |
| T-06 | Váz-csomópontok, gráfépítés és a végigfutó teszt (járó váz, 1. szelet, solo) | M | T-02, T-03, T-04, T-05 | done | `feat/cs-02-jaro-vaz` | 2026-12-13, code-reviewer |
| T-07 | Ollama-háttér és a kliens szabályai (1. szelet, solo) | M | T-01, T-03 | done | `feat/cs-08-modell-es-api` | 2026-12-14, csomag-átnézés után |
| T-08 | ESCO-letöltő (`fetch`) és ellenőrzése (1. szelet, solo) | M | T-01 | done | `feat/cs-03-esco-adat` | 2026-12-13, code-reviewer |
| T-09 | Normalizálás, ellenőrzés, snapshot-építés, a valódi snapshot commitja (1. szelet, solo) | M | T-02, T-08 | done | `feat/cs-03-esco-adat` | 2026-12-13, code-reviewer |
| T-10 | Dokumentumszövegek, BM25-indexek, súlyozott RRF-fúzió (1. szelet, solo) | M | T-02 | done | `feat/cs-04-kereso` | 2026-12-13, csomag-átnézés után |
| T-11 | Beágyazó (e5-small ONNX) és a modellfájl letöltése, ellenőrzése (1. szelet, solo) | M | T-01 | done | `feat/cs-04-kereso` | 2026-12-13, csomag-átnézés után |
| T-12 | Qdrant-tár és a hibrid kereső (1. szelet, solo) | M | T-04, T-10, T-11 | done | `feat/cs-04-kereso` | 2026-12-13, csomag-átnézés után |
| T-13 | Betöltő pipeline (`poe ingest`): katalógus, indexek, jelentés (1. szelet, solo) | M | T-09, T-10, T-11, T-12 | done | `feat/cs-04-kereso` | 2026-12-13, csomag-átnézés után |
| T-14 | Személyes adatok maszkolása (1. szelet) | M | T-01 | done | `feat/cs-05-vedelem` | 2026-12-14, csomag-átnézés után |
| T-15 | A teljes `guard_input`: védett tulajdonságok, injekciójelzés, számozás, korlátok (1. szelet) | M | T-05, T-06, T-14 | done | `feat/cs-05-vedelem` | 2026-12-14, csomag-átnézés után |
| T-16 | CV-készségkinyerés sorhivatkozással és folytató hívással (1. szelet) | M | T-03, T-15 | done | `feat/cs-06-cv-kinyeres` | 2026-12-14, csomag-átnézés után |
| T-17 | Kinyerési gyorsítótár (1. szelet, solo) | S | T-16 | done | `feat/cs-06-cv-kinyeres` | 2026-12-14, csomag-átnézés után |
| T-18 | ESCO-normalizálás, háromállapotú sorok, `skill_gap`, `compare_candidates` (1. szelet) | M | T-02, T-04, T-16 | done | `feat/cs-06-cv-kinyeres` | 2026-12-14, csomag-átnézés után |
| T-19 | `assess_candidate` (`Send`) és a `cv_match` útvonal (1. szelet) | M | T-06, T-15, T-17, T-18 | done | `feat/cs-07-ertekeles-es-valasz` | 2026-12-14, csomag-átnézés után |
| T-20 | Hivatkozás-ellenőrző (citation checker) (1. szelet) | M | T-01 | done | `feat/cs-05-vedelem` | 2026-12-14, csomag-átnézés után |
| T-21 | A teljes `compose_answer`: sablonok, összefoglaló, URI-ellenőrzés, összehasonlítás (1. szelet) | M | T-06, T-18, T-19, T-20 | done | `feat/cs-07-ertekeles-es-valasz` | 2026-12-14, csomag-átnézés után |
| T-22 | API alap: alkalmazás-gyár, munkamenet- és CV-tár, `/health`, `/ready` (1. szelet, solo) | M | T-07, T-11, T-12, T-15, T-17 | done | `feat/cs-08-modell-es-api` | 2026-12-14, csomag-átnézés után |
| T-23 | API: üzenet, SSE, folytatás, futás-lekérdezés (1. szelet, solo) | M | T-19, T-21, T-22 | done | `feat/cs-09-futtatas-es-megerosites` | 2026-12-14, csomag-átnézés után |
| T-24 | Készség-megerősítés végpont, `esco_lookup`, `/v1/esco` (1. szelet) | M | T-18, T-22, T-23 | done | `feat/cs-09-futtatas-es-megerosites` | 2026-12-14, csomag-átnézés után |
| T-25 | Bemutató önéletrajzok és a bemutató mock háttér (1. szelet, solo) | M | T-03, T-04, T-06, T-15, T-16, T-21 | done (2026-12-15) | `feat/cs-10-felulet` | – |
| T-26 | Streamlit felület I: kliens, csevegés, oldalsáv, panelek, foglalkozás-választás (1. szelet, solo) | M | T-23, T-25 | done (2026-12-15) | `feat/cs-10-felulet` | – |
| T-27 | Streamlit felület II: készség-megerősítési táblázat (1. szelet, solo) | M | T-24, T-26 | done (2026-12-15) | `feat/cs-10-felulet` | – |
| T-28 | Dockerfile, `compose.yaml`, `compose.mock.yaml` (1. szelet, solo) | M | T-13, T-22, T-26 | done (2026-12-15); az AC-13 és az AC-14 kézi próbája a próbaablakra vár | `feat/cs-11-docker` | 2026-12-15, csomag-átnézés után |
| T-29 | Memóriamérés (12.2), futásőr és hardverprofil-rögzítés (1. szelet, solo) | M | T-28 | done (2026-12-15); az AC-10 mérése a próbaablakra vár | `feat/cs-11-docker` | 2026-12-15, csomag-átnézés után |
| T-30 | `find_interview_slots` és a szintetikus naptárak (2. szelet, solo) | M | T-01 | done | `feat/cs-12-idopont-meghivo-kerdesek` | 2026-12-14, csomag-átnézés után |
| T-31 | `draft_invitation`, `send_invitation` és a mock outbox (2. szelet) | M | T-22, T-30 | done | `feat/cs-12-idopont-meghivo-kerdesek` | 2026-12-14, csomag-átnézés után |
| T-32 | Interjú-megkötések (8.4) és interjúkérdések (2. szelet) | M | T-03, T-18, T-30 | done | `feat/cs-12-idopont-meghivo-kerdesek` | 2026-12-14, csomag-átnézés után |
| T-33 | `prepare_interview`, `approve_and_send`, az `interview_prep` útvonal (2. szelet) | M | T-19, T-21, T-23, T-30, T-31, T-32 | done (2026-12-15) | `feat/cs-13-interju` | 2026-12-15, csomag-átnézés után |
| T-34 | `cv_skills` útvonal és PDF-feltöltés (2. szelet, solo) | M | T-19, T-21, T-22 | done (2026-12-15) | `feat/cs-13-interju` | 2026-12-15, csomag-átnézés után |
| T-35 | Korlátozott mód Qdrant nélkül (`degraded`) (ha marad idő, solo) | S | T-12, T-22 | new | `feat/t-35-korlatozott-mod` | – |
| T-36 | Felület III: jóváhagyás, interjú-lap, `cv_skills` lista (2. szelet, solo) | M | T-27, T-33, T-34 | done (2026-12-15); két böngészős próba (a szerkesztés a kattintás előtt, a választók feliratai) a próbaablakra vár (Q136) | `feat/cs-14-felulet-interju` | 2026-12-15, csomag-átnézés után |
| T-37 | `calibrate` és `warm-cache` (3. szelet, solo) | M | T-07, T-17, T-25, T-28, T-29 | done (2026-12-15); az AC-9 és az AC-10 kézi futása a próbaablakra vár | `feat/cs-15-kalibracio-es-ertekeles` | 2026-12-15, csomag-átnézés után |
| T-38 | Értékelő készlet I: séma, A, B, E, F kérdések és CV-ik, szivárgás-teszt (F4, 3. szelet, solo) | M | T-09, T-15, T-25, T-30 | done (2026-12-15) | `feat/cs-15-kalibracio-es-ertekeles` | 2026-12-15, csomag-átnézés után |
| T-39 | Értékelő készlet II: C és D kérdések, CV-k, gold készségek (F4, 3. szelet, solo) | M | T-38 | done (2026-12-15) | `feat/cs-15-kalibracio-es-ertekeles` | 2026-12-15, csomag-átnézés után |
| T-40 | Értékelő futtató: kliens, orákulum, folytatható futás (F4, 3. szelet, solo) | M | T-24, T-29, T-36, T-39 | new | `feat/t-40-ertekelo-futtato` | – |
| T-41 | Értékelő mérőszámok, Wilson-intervallum, jelentés (F4, 3. szelet, solo) | M | T-40 | new | `feat/t-41-ertekelo-merok` | – |
| T-42 | Visszakeresési értékelés a félretett félen és az LLM nélküli ablációk (F4, 3. szelet, solo) | M | T-12, T-13, T-41 | new | `feat/t-42-visszakereses-ablaciok` | – |
| T-43 | A B módszer mint a megerősítési lista második forrása, ablációs kód (ha marad idő, solo) | S | T-18, T-41 | new | `feat/t-43-b-modszer-ablacio` | – |
| T-44 | Az értékelés lefuttatása: orákulum, három alapfutás, qwen3-abláció (F4, 3. szelet, solo) | S | T-37, T-41, T-42 | new | `feat/t-44-ertekeles-futtatasa` | – |
| T-45 | Terheléses kliens: kéréskeverék, ember nélküli lépések, mérőszámok (F4, 3. szelet, solo) | M | T-24, T-29, T-33, T-36 | new | `feat/t-45-terheles-kliens` | – |
| T-46 | Terheléses mátrix, kalibrációs becslés, jelentés és a két kapcsoló szabálya (F4, 3. szelet, solo) | M | T-37, T-45 | new | `feat/t-46-terheles-matrix` | – |
| T-47 | A terheléses teszt lefuttatása és a jelentés (F4, 3. szelet, solo) | S | T-44, T-46 | new | `feat/t-47-terheles-futtatasa` | – |
| T-48 | README (F5, 3. szelet, solo) | M | T-28, T-36, T-44, T-47 | new | `docs/t-48-readme` | – |

## Döntések

A Q-azonosítók a chatben és itt ugyanazok; folyamatosan nőnek, sosem használjuk újra őket.

### Elfogadott

| ID | Döntés | Mikor |
|---|---|---|
| Q1 | Terület: ESCO-alapú HR-asszisztens (munkaköri leírás → ESCO, CV-illesztés, interjú-előkészítés); korábbi munkáltató neve sehol | előkészítés |
| Q2 | Csak CPU, helyi nyílt modell Ollamán át, alapból mock LLM; minden szám hardverprofillal | előkészítés |
| Q3 | Definiált ágensek egyenként, a fő session vezényli őket; fázisonként felhasználói kapu | előkészítés |
| Q4 | Nyelvek: kód és ágensdoksik angolul; ESCO-szövegek, `docs/`, README, UI magyarul | előkészítés |
| Q5 | Nyilvános GitHub-repó: `esco-hr-agent` | F0 |
| Q6 | Az F0 lezárva | F0 |
| Q7 | Az ESCO-snapshot a repóba kerül, ha 20 MB alatt marad (forrásmegjelöléssel, „átalakított változat” jelöléssel); különben GitHub release-melléklet ellenőrző összeggel. **Mérve: 8,1 MB (gzip) → a repóba kerül**, az F3 betöltő kártyája commitolja a végleges sémában | F1 |
| Q8 | A WSL `memory=10GB` (`%USERPROFILE%\.wslconfig` megírva; a következő Docker-újraindításkor lép életbe) | F1 |
| Q9 | A több órás, felügyelet nélküli valódi-modelles terhelésteszt elfogadható, a becsült idő előzetes kiírásával | F1 |
| Q10 | M1 spike az F1 2. részében: fordított irányú illesztés LLM nélkül vs. LLM-es kinyerés (terv: `spikes/README.md`) | F1 |
| Q11 | A `docs/f1-design` ág feltöltve a GitHubra olvasásra, PR és merge nélkül | F1 |
| Q12 | Az ESCO v1.2.1 teljes letöltése Docker nélkül, most (`data/raw/`, E:, nem verziózott); a méret dönti el a Q7-et | F1 |
| Q13 | Az M1 12 szintetikus CV-je és arany-címkéi most készülnek, a címkék a mérés előtt külön commitban | F1 |
| Q14 | Az M1 eredményei bootstrap 95%-os konfidenciaintervallummal; ha a B–A különbség intervalluma átfedi a döntési határt, az óvatos döntés (A marad, vagy C) érvényes | F1 |
| Q15 | A felkészítő 03-as (LangGraph) fejezete most készül, csak `private/`-be | F1 |
| Q16 | Ha az ADR-008 előre kiszámolt vektorokat kíván, azok GitHub release-mellékletként kerülnek ki ellenőrző összeggel; a repóban csak a szöveges snapshot (`.jsonl.gz`) van | F1 |
| Q17 | Rejtett címkék (`hiddenLabel`) nincsenek az API-ban; nem pótoljuk, a mező üres, az ADR-003 kimondja | F1 |
| Q18 | Független, vak második címkézés a felhasználótól: 141 döntés (44 határeset + 4 „partial” CV összes kötelező készsége), Google Docs-lap a `DGY_CV/AgenticRAG-HR` mappában; tételek: `spikes/reverse-matching/second_labelling/items.json`; Cohen-kappa az M1 mellett; eltérések egyeztetése külön commit a módszerek futása előtt | F1 |
| Q19 | Kétszeres keresztillesztés (küszöb az egyik felén, mérés a másikon, csere); a rangsor mintán kívüli pontszámokból | F1 |
| Q20 | A készletet nem bővítjük; széles intervallumnál a Q14 óvatos döntése érvényes | F1 |
| Q21 | A B módszer az éles index készség-dokumentumait használja (E1 döntése); a csak-címkés változat érzékenységi vizsgálat; >5 pont eltérésnél README-figyelmeztetés | F1 |
| Q22 | A második címkézés a teljes, 141 döntéses lapon történik (nem szűkítjük) | F1 |
| Q23 | Az E1 most, Docker nélkül fut (ONNX/`onnxruntime`, a `bge-m3` is ONNX-szal); modellfájlok az E:-n, git-ignorálva; az 50 CV-stílusú kifejezés külön készlet | F1 |
| Q24 | Az R1 az E1 után, szintén Docker nélkül | F1 |
| Q25 | Az RRF-súlyokat az R1 illeszti fejlesztői részhalmazon (a csak sűrű keresés is jelölt), a fix 1:1 helyett; az F4 kérdésein soha | F1 |
| Q26 | 15 perces indexelési korlát 8 szálas betöltéssel; lekérdezéskor 4 szál; alapértelmezés fp32, qint8 csak VNNI-képes CPU-n `HW_PROFILE`-opció | F1 |
| Q27 | Nagyobb modell csak egyértelmű, 3 pont feletti nyereségnél (Q14 óvatos szabálya); különben marad az e5-small | F1 |
| Q28 | A q_skill_cv arany címkéit nem címkézzük újra; az ADR-008 korlátként rögzíti, a valós próba az M1 | F1 |
| Q29 | Marad az e5-small; az R1 a beillesztett súlyokkal a félretett felén újra összeveti a bge-m3-at és az e5-smallt (hit@1 is); újranyitás csak egyértelmű, Q27 szerinti nyereségnél | F1 |
| Q30 | Az R1 fejlesztői készlete álláshirdetés-szerű foglalkozáskérdésekkel és további CV-kifejezésekkel bővül (szintetikus, M1-től és F4-től elkülönítve) | F1 |
| Q31 | A foglalkozást mindig a felhasználó erősíti meg a top 3–5 jelöltből (LLM nélkül); automatikus elfogadás csak pontos címkeegyezésnél | F1 |
| Q32 | Készségeknél nincs pontszám alapú automatikus elfogadás: pontos címkeegyezés vagy emberi megerősítés; az M1 csak mindkét félen tartó sávot vezethet be | F1 |
| Q33 | Marad az e5-small; a bge-m3 fejlesztési útként a README-ben; a Q27 szabályt utólag nem módosítjuk | F1 |
| Q34 | Foglalkozáshoz a beillesztett súlyozott fúzió (nem a tiszta szemantikus keresés) | F1 |
| Q35 | A bge-reranker minőségi futása kimarad; reranker egyik fajtánál sincs, a futtatókörnyezetbe nem kerül | F1 |
| Q36 | Az architect beírja az E1/R1 eredményeit az ADR-004, 006, 008, 009-be és a DESIGN 6. fejezetébe | F1 |
| Q37 | A Qdrant pontos (`exact=True`) keresést használ, mert a küszöböket pontos koszinuszon illesztettük, a HNSW-visszahívást nem mértük | F1 |
| Q38 | A `confident` ítélet neve `exact` lesz, hogy a név a garanciát mutassa | F1 |
| Q39 | Ha a fúzionált első találat nincs a sűrű top-100-ban, a koszinuszát a tárolt vektorából számoljuk | F1 |
| Q40 | A qint8 a prototípusban kikapcsolva; ha VNNI nélküli CPU-n kérik, az API nem indul el vele (nincs csendes visszaállás); saját `tau_low` nélkül nem kapcsolható be | F1 |
| Q41 | A Qdrant-gyűjtemény neve tartalmazza a modellt, a revíziót, a pontosságot és a dokumentum-konfigurációt | F1 |
| Q42 | A terheléses teszt kliense a pontosító kérdésre az első opciót választja; az eval-futtató az arany választással folytat | F1 |
| Q43 | Foglalkozás-megerősítés: alapból 5 jelölt, ISCO-kóddal és a leírás első mondatával; a pontos egyezés „módosítom”-mal felülírható | F1 |
| Q44 | Készségeknél nincs `interrupt`: háromállapotú lista (megvan / megerősítésre vár / nem találtuk), kötegelt megerősítés a UI-ban, determinisztikus újraszámolás `essential_pending` mezővel; függőben lévő készség soha nem számít hiányzónak | F1 |
| Q45 | A `plan` ugyanabban az LLM-hívásban rövid `job_title`-t is kinyer, hogy a pontos címkeegyezés álláshirdetésen is működjön; az egyezést kód dönti el | F1 |
| Q46 | Qdrant nélkül (degradált mód): BM25-jelöltek `ambiguous`-ként, `degraded` jelzővel, emberi megerősítésre; a pontos egyezés működik | F1 |
| Q47 | A beágyazó modellfájlt az `ingest` tölti le a `./data` alá SHA-256-ellenőrzéssel (mint az `ollama-init`); az image kb. 0,5 GB-tal kisebb | F1 |
| Q48 | A §1 célja (foglalkozás hit@3 ≥ 80%) változatlan marad, nem lazítjuk; az F4 mellé írja az R1 alapvonalát (hit@5 75,6%) | F1 |
| Q49 | Eval-kategóriák: A = az arany a felkínált opciók között vagy helyes pontos egyezés; B = több elfogadható URI, mind felkínálva | F1 |
| Q50 | Az M1 CV-mondatokon, szűrt módban, mindkét félen újraillesztve jelenti a `tau_low`-t, mielőtt a `cv_match` és `skill_gap` F2-kártyái elkészülnek | F1 |
| Q51 | A sorhivatkozásos készségkinyerés (v2: `{line, hu_term, en_term}`, a bizonyítékot kód veszi ki a sorból) lesz a termék terve; új ADR; előtte egy rögzített v3 újrafuttatás (maxItems 15, num_predict 640) a qwen3-instruct és a gemma3 modellen, kb. 20 perc | F1 |
| Q52 | A vak értékelőlap (3 feladat × 3 modell = 9 szöveg) Google Docs-ként kerül az `AgenticRAG-HR` mappába; kitöltés után kiolvasom és pontozom | F1 |
| Q53 | Alacsony profil: `qwen3.5:2b-q4_K_M` mérése (L2 + A, B esetek), kb. 1,9 GB letöltés | F1 |
| Q54 | Mindhárom modell megmarad a rubrika értékeléséig, utána csak a nyertes marad | F1 |
| Q55 | A hivatkozási kapu szigorú marad (a qwen3.5 kiesése ellenére); az ADR-007 rögzíti | F1 |
| Q56 | A rubrika és a v3 után az architect beírja az L1/L2 eredményeit: ADR-007 (végleges), ADR-012, DESIGN §8 tokenkeretek, §9 késleltetések, §12 profilok (NUM_PARALLEL=1, num_thread 4, hívásonkénti időkorlát num_predict-ből, bemelegítés), és a kódgaranciákat (`plan.constraints` csak `interview_prep`-nél; a felismert nap visszaigazolása) | F1 |
| Q57 | Projekten kívüli tétel: a felhasználó Drive-tárhelyének rendezése (köztes renderfájlok törlése) | – |
| Q58 | A 15-ös készségkorlát miatt: ha a válasz pontosan 15 elemet ad és maradt még feldolgozatlan sor, egy folytató hívás csak a maradék sorokra; az M1 méri egy 30 soros CV-n | F1 |
| Q59 | A repóban a Windows-felhasználónév helyett `$HOME` áll az útvonalakban (CLAUDE.md, verify skill, négy spike README) | F1 |
| Q60 | Squash-merge után a fázis- és kártyaágakat töröljük a GitHubról (az F1-nél a `docs/f1-design` ágat) | F1 |
| Q61 | LLM: `gemma3:4b-it-q4_K_M` az előre rögzített szabály szerint (rubrikával Q 79,5 vs. qwen3-instruct 78,9; v3 A-F1 0,822 vs. 0,911; súlyozott késleltetés 147 vs. 125 s). Az ADR-007 rögzíti, hogy a különbség 0,6 pont, és egyetlen rubrikapont megfordítja; a qwen3-instruct a dokumentált alternatíva, az F4 eval egyszer vele is lefut (ablációként) | F1 |
| Q62 | Hivatkozás: a prompt minden állítás után azonnal kéri a saját [n]-t (nem a mondat végén csoportosítva); a kód ellenőrzi, hogy minden tényállító mondatban van-e legalább egy [n], és mindegyik [n] létezik-e a tények között; ha nem, a mondatot elveti | F1 |
| Q63 | A qwen3.5:4b és a qwen3.5:2b törlése a modellkötetből; a gemma3 és a qwen3-instruct marad. A vak értékelés véget ért, így a `rating_key.json` és a `ratings.json` a repóba kerül (`spikes/llm-hu-quality/ratings/`), a `score.py` onnan olvas | F1 |
| Q64 | M1-egyeztetés: 10 tételnél a második címkézés a helyes (R001 I, R008 I, R022 N, R026 I, R033 I, R066 I, R071 I, R093 I, R098 I, R135 I) | F1 |
| Q65 | M1-egyeztetés: 5 mérlegelési tétel a második címkézés felé (R040 I, R053 I, R055 I, R087 I, R099 I) | F1 |
| Q66 | M1-egyeztetés: 24 tételnél az első címke marad, mert egy írott szabály vagy a CV szövege dönt (R002, R005, R019, R020, R028, R034, R037, R043, R061, R063, R089, R097, R101, R106, R112, R121, R124, R127, R131, R133, R134, R136, R140, R141) | F1 |
| Q67 | M1-egyeztetés: 14 mérlegelési tétel az első címke felé (R021 N, R025 N, R027 N, R048 N, R065 I, R070 N, R073 N, R076 N, R090 N, R100 N, R102 N, R109 N, R117 N, R126 N) | F1 |
| Q68 | M1-érzékenység: a 19 mérlegelési tételt (Q65, Q67) a másik címkéző válaszára fordítva is lefut a pontozás; ha a módszerek sorrendje megfordul, „nem eldöntött”, és az óvatos szabály (Q14) dönt | F1 |
| Q69 | Termékszöveg: a CV-ben nem talált készség „nem találtam rá bizonyítékot a CV-ben”, nem „hiányzik”; mind interjúkérdést kap (DESIGN §2, UC3/UC4 szövege) | F1 |
| Q70 | A feladatkiírás indoklási kérdései (relevancia, felhasználói igény, miért agentic RAG) a DESIGN §1-ben már megvannak; a README (F5) rövid változatot kap belőlük. Új DESIGN-alfejezet: „Viszony a meglévő ATS-ekhez” – mit ad többet (magyar ESCO-készségszótár, CV-mondattal hivatkozott készséghiány, helyben futás, interjúkérdések a hiányokra, emberi jóváhagyás) és mit nem tud (hirdetés, jelölt-pipeline, tömeges jelentkezés, integrációk, többfelhasználós jogosultság, skála); kiegészítő modulként pozicionálva, a mesterséges intelligenciáról szóló uniós rendelet (AI Act) toborzási kockázati besorolásával; konkrét ATS-terméknevet nem írunk | F1 |
| Q71 | Sorrend: előbb az M1 mérés (B, A, C; a módszer A már a gemma3-mal), utána egyetlen architect-kör írja meg az ADR-007-et, az ADR-012-t, a kinyerési ADR-t az M1-eredménnyel, a DESIGN-frissítéseket (Q56, Q62, Q69) és a Q70 alfejezetet | F1 |
| Q72 | Az M1 folytatása kikapcsolt prompt-gyorsítótárral (`LLAMA_ARG_CACHE_RAM=0` a konténer környezetében; az `ollama_lib` ezt is ellenőrzi, és nélküle újraindítja a konténert). Az A módszer mind a 12 CV-n újrafut ugyanazzal a beállítással (kb. 20 perc), egy A-hívás kétszer is lefut (ismételhetőség temperature 0 mellett), utána a C (437 rövid hívás, kb. 45 perc) és az `evaluate.py` | F1 |
| Q73 | Termék: az Ollama-szolgáltatás alapból `LLAMA_ARG_CACHE_RAM=0` beállítással fut (korlátos memória, ismételhetőség); a terheléses teszt egyszer 1024 MiB-os korláttal is mér, és ha az érdemben gyorsabb, az ADR-012 erre vált. Ugyanide: 5xx válasznál egy újrapróbálás, a második hibánál zárt hibázás, és ez látszik a nyomkövetésben (LLM-kliens kártya) | F1 |
| Q74 | A Docker WSL-virtuális gépe: `%UserProfile%\.wslconfig` → `[wsl2] memory=8GB` és `[experimental] autoMemoryReclaim=dropCache`, majd `wsl --shutdown` és a Docker Desktop újraindítása. Ok: a CPU-s Ollama kikapcsolja az mmap-et, így a modellfájl a lapgyorsítótárban is ott marad (a VM 7,5 GB-ra nőtt, a szabad memória 0,46 GB lett); a VM-en belüli `drop_caches` nem adja vissza a memóriát a Windowsnak (csak a tömörített memória nőtt 0,7-ről 3,7 GB-ra). Utána az M1 folytatódik; a futtatók induláskor is ellenőrzik az 1,5 GB-os határt. A 8 GB-os VM-korlát a DESIGN §12 / ADR-012 referenciaprofiljába kerül | F1 |
| Q75 | `.wslconfig`: `memory=6GB` (most 8GB). Mérés 8 GB-tal, betöltött modellel (2026-12-13): a VM a teljes 8 GB-ot lefoglalja (vmmemWSL private 8,0 GB; a VM-en belül 4,4 GB használt + 3,5 GB lapgyorsítótár), a Windows szabad memóriája 1,4–2,4 GB, a commit 20,4 / 21,1 GB. Az M1-hez a VM-ben csak az Ollama fut (konténer 3,8 GiB); 6 GB-tal a gyorsítótár korlátos, a Windows-oldalon kb. 3,5 GB marad. Ehhez még egy `wsl --shutdown` és Docker Desktop-újraindítás kell. A termék VM-kerete (Ollama + Qdrant + API) az F4-ben mérve dől el (DESIGN §12, ADR-012) | F1 |
| Q76 | Az F4 terheléses teszt egyszer `use_mmap: true` Ollama-opcióval is mér: CPU-n az Ollama alapból kikapcsolja az mmap-et, ezért a modell kétszer foglal memóriát (saját másolat + fájlgyorsítótár). Ha a sebesség nem romlik érdemben, az ADR-012 erre vált | F4 |
| Q77 | Windows lapozófájl: egyéni méret a C:-n, kezdő 8192 MB, legnagyobb 16384 MB (most rendszer által kezelt, 3 GB; C: 137 GB szabad). Ok: a 6 GB-os VM a modell betöltése után a teljes keretét lefoglalja, a VM-en kívül kb. 12–14 GB már le van foglalva, így a lefoglalt memória a korlát 95–97%-án áll, és a C módszer memóriafigyelője (90%) az első hívás előtt megállt. 8 GB-tal a korlát kb. 24 GB, a modellfutás kb. 85% körül marad. A beállítás a felhasználó gépén, rendszergazdaként; újraindítást kérhet. A referenciaprofil (16 GB gép: 6 GB VM, ≥ 8 GB lapozófájl, futás közben más nehéz program nélkül) a DESIGN §12-be és az ADR-012-be kerül a dokumentációs körben | F1 |
| Q78 | A `cv_match` saját `tau_low`-t kap: 0,835 (a Q50 szabálya szerint újraillesztett két érték, 0,835 és 0,839 közül az alacsonyabb) a katalógus 0,851 helyett. Hatás az M1 12 CV-jén: az `insufficient` miatt elvesző valódi kötelező készségek aránya csökken (a felkínált listák visszahívása 57,7% → 73,8%), a megerősítendő kötelező sorok száma CV-nként 11,8 → 16,2. Az A rövid keresőkifejezéseire később új fejlesztői adaton illesztjük újra, ezen a 12 CV-n nem | F1 |
| Q79 | A B módszer (mondatonkénti keresés LLM nélkül, 0,2 s/CV) nem kerül az első változatba; az F4-ben ablációként mérjük mint a megerősítési lista második forrását. Utólagos M1-adat: 0,835-nél a visszahívás 73,8% → 88,5%, de a kötelező sorok többsége (CV-nként 26,75-ből 22,1) megerősítésre várna | F4 |
| Q80 | A Q58 folytató hívása minden olyan sort megkap, amelyre az első válasz nem hivatkozott (a fejlécsorok nélkül), nem csak az utolsó hivatkozott sor utániakat. Ok: a 32 soros CV-n a kihagyott 3 sor az utolsó hivatkozott sor előtt volt. Egy CV-hez továbbra is legfeljebb egy folytató hívás tartozik | F1 |
| Q81 | Az A módszert nem futtatjuk újra háromszor (kb. 80 perc). Az ADR kimondja, hogy az A számai CV-nként egyetlen futásból valók, és a futások közti szórás nincs az intervallumokban; az ismétléseket az F4 eval méri | F1 |
| Q82 | A szintetikus CV-k készségkinyerése a telepítéskor egyszer lefut, és gyorsítótárba kerül (DESIGN O1: CV-hash + promptverzió + modelldigest). Ok: mért költség CV-nként kb. 2 perc, három CV-nél kb. 6 perc a tervezett 4,5 helyett, és a temperature 0 kimenet sem ismételhető; így a bemutató gyors, és ugyanarra a CV-re mindig ugyanaz az eredmény. A terheléses teszt gyorsítótár nélkül is mér | F1 |
| Q83 | Alapértelmezett LLM a licenc figyelembevételével. A feladatkiírás „nyílt forráskódú LLM-et” kér; a gemma3 nyílt súlyú, de a Gemma Terms of Use korlátozza (az automatizált döntést a foglalkoztatásban tiltja), a qwen3-instruct Apache-2.0. Az M1 A-ága lefut a `qwen3:4b-instruct-2507-q4_K_M` modellel is (12 CV, kb. 35 perc), és előre rögzített szabály dönt: a qwen3-instruct lesz az alapértelmezett, ha a kötelező készségek F1-e és a felkínált lista visszahívása 0,835-nél is legfeljebb 5 ponttal rosszabb a gemma3-énál, az injekciós sorból és a helyőrzőkből nem kerül tétel a listára, és egy CV ideje legfeljebb másfélszerese. Különben marad a gemma3 (Q61), a licenc kompromisszumával a README-ben. A másik modell mindkét esetben F4-abláció | F1 |
| Q84 | A megvalósítás három szeletben (DESIGN 19.2): 1. végigfutó alapváltozat (UC1, UC3, 6 csomópont, 2 eszköz, UI, Docker); 2. interjú-előkészítés, CV-készséglista, PDF; 3. értékelés, terheléses teszt, README. Nem kap kártyát: LLM-es minősítő ablációja, `compose.gpu.yaml`, `compose.host-ollama.yaml`, a `high` profil saját beállításai, szimulált késleltetésű mock-terhelés | F2 |
| Q85 | Kódgaranciák (DESIGN 20.3): a keresés a felhasználó saját maszkolt üzenetéből dolgozik, nem a modell másolatából; az injekciógyanús CV-sor el sem jut a modellhez; a kért napot kód olvassa ki az üzenetből; az összefoglaló minden mondatához hivatkozás kell, és a számait kód veti össze a hivatkozott ténnyel | F1 |
| Q86 | Illesztés és interjú menete (DESIGN 20.3): összefoglaló csak a készségek megerősítése után, kérésre, az interjú-előkészítésnél nincs; a jelöltek összehasonlítása csak a kötelező lefedettség szerint, holtversennyel; a modell legfeljebb öt készségre ír kérdést, a többire sablon; a felhasználó bármelyik készséget megjelölheti meglévőként a CV sorával | F1 |
| Q87 | Bemeneti korlátok: üzenet legfeljebb 3 000, CV legfeljebb 6 000 karakter, hosszabbnál őszinte elutasítás; egy kérés egy munkakör. Modellváltásnál (Q83) a CV-korlátot újraszámoljuk | F1 |
| Q88 | Előre rögzített átállási szabály a Q73/Q76 méréseihez (ADR-012): prompt-gyorsítótár 1 024 MiB-bal, ha legalább 15%-kal gyorsabb és a memóriahatárok teljesülnek; `use_mmap`, ha a decode legfeljebb 5%-kal lassul és legalább 1 GB memória felszabadul | F4 |
| Q89 | A Q83 mérésének újraindítása. Az első indítást a Claude Code alacsony memória miatt kb. 20 másodperc után leállította, a modell betöltésekor (háttérfolyamat volt); eredmény nem született, a konténer leállítva. Újraindítás előtérben, 2–3 CV-s szakaszokban (egyenként legfeljebb 10 perc, CV-nként mentve), a futtató saját memóriafigyelőjével (leáll 1,5 GB szabad memória alatt vagy 90%-os lefoglaltságnál). Lefutott 2026-12-13-án, öt szakaszban, memóriahiba nélkül | F1 |
| Q90 | F1-kapu: a `docs/DESIGN.md` és az ADR 001–013 jóváhagyása. Utána PR a `docs/f1-design` ágból a `main`-be, squash-merge, az ág törlése (Q60), és indul az F2: a task-planner megírja a kártyákat a DESIGN 19.2 szeletei szerint | F1 |
| Q91 | F2-kapu: a 48 feladatkártya elfogadása (`docs/tasks/`). Utána PR, squash-merge, az ág törlése, és indul az F3 az 1. csomaggal | F2 |
| Q92 | Munkamenet: 19 munkacsomag, csomagonként egy ág, PR és átnézés; külön test-engineer csak a 13 garancia-kártyánál, a többi `solo` (`docs/tasks/README.md`). A CLAUDE.md „card by card” sora ehhez igazodik | F3 |
| Q93 | A T-35 (keresés Qdrant nélkül) és a T-43 (B-abláció) a sor végére kerül, a DESIGN 19.2 „ha marad idő” listájára. A B hatását az M1 már 12 CV-n megmérte, az F4 csak 6-on tudná; Qdrant nélkül a rendszer T-35 nélkül is őszinte hibát ad | F2 |
| Q94 | A terv 21 apró pontosítása (`docs/tasks/README.md`, P1–P21) bekerül a DESIGN megnevezett fejezeteibe | F2 |
| Q95 | Foglalkozásnál a pontos egyezés (`exact`) csak az **elsődleges** címkére érvényes: ha a beírt szó pontosan egy foglalkozás elsődleges címkéje, a rendszer elfogadja; ha csak mellékcímke, visszakérdez, és az egyező foglalkozások állnak a lista elején. Ok: ma a „könyvelő” fölöslegesen visszakérdez (570 ilyen címke, ebből 566-ot a szabály megold), az „asszisztens” viszont kérdés nélkül „reklámügyintéző-asszisztens” lesz. Érinti: DESIGN 6.1, ADR-006, T-04. | F3, a T-04 előtt |
| Q96 | A modell által kiemelt munkakörnév (`job_title`) csak akkor adhat automatikus egyezést, ha a szavai a felhasználó szövegében is szerepelnek, ragozva is („szakácsot” → „szakács”). Ha nem, a keresés ugyanúgy lefut, de a felhasználó választ. Kód ellenőrzi (magyar szótövező), modellhívás nélkül. Érinti: DESIGN 4.2, 4.3, 6.1, T-06 AC-18. | F3, a T-06 előtt |
| Q97 | Az ESCO 13 foglalkozást páros néven tart nyilván („pincér/pincérnő”). A pár mindkét tagja elsődleges névnek számít, így a „Pincért keresek” kérésre a rendszer nem kérdez vissza. Ha egy tag más foglalkozásnak is neve, akár mellékneve („portás”, „titkár”, „hostess”), marad a visszakérdezés. A Q95 kiegészítése. Érinti: DESIGN 6.1, ADR-006, a katalógus címketáblája. | F3, a T-13 előtt |
| Q98 | Az ágensleírások javítása a 2026-12-13-i audit szerint (12 fájl): a skillek valóban betöltődnek (`Skill` eszköz, `skills:` mező), csomagszintű átnézés találati korlát nélkül, a Q89 szabálya az evaluatornál, elavult állítások (reranker, `examples/`, modellcímke, PATH) törölve. | F3 |
| Q99 | A code-reviewer a repón kívüli másolatban hibákat építhet be, hogy kiderüljön, elkapják-e a tesztek. A repót továbbra sem módosíthatja. | F3, a 4. csomag átnézésétől |
| Q100 | A mock LLM a terheléses tesztben is futhat; a `local-llm` skill szövege a DESIGN-t és a `config.py`-t követi. | F4 |
| Q101 | Munkamegosztás: ágens kapja az M kártyát, a garancia-tesztek írását, a csomag átnézését és a hosszú mérést; az S kártyát, az átnézés javításait és az egyfájlos munkát a fő munkamenet végzi, ugyanazokkal a szabályokkal. | F3, az 5. csomagtól |
| Q102 | A `partial` kinyerés (a folytató hívás hibázott) nem kerül a gyorsítótárba, hogy egy átmeneti hiba ne maradjon meg. Ára: hiba után a következő futás újra kb. 2 perc. | T-17, T-37, ADR-013 |
| Q103 | Félig olvasott CV-nél (`partial`, olvasatlan sor maradt, vagy egyetlen készség sem jött ki) nincs lefedettségi szám és sorrend; a sorok látszanak, és a felület kiírja, mi maradt ki. | T-18, T-19, T-21, T-27, DESIGN 5.1 |
| Q104 | Ha a folytató hívás után is marad olvasatlan sor, indul még egy: CV-nként legfeljebb három hívás. | T-16, ADR-013, DESIGN 9.1 |
| Q105 | A pontos egyezés csak akkor számít megerősítettnek, ha a kifejezés szavainak legalább fele, szótő szerint, a hivatkozott CV-sorban is megvan; különben megerősítésre vár. | T-18, ADR-006, ADR-013 |
| Q106 | A `prompts/summary.v1.md` fájlt a vezénylő hozza létre (az implementáló írását az eszköz elutasította); a példamondat `[31]`-re hivatkozik, mert tény legfeljebb 12 van, így egy átmásolt példa mindig kiesik. | T-21 |
| Q107 | A `cv_match`-ben a modell nem ír összefoglalót: a megtartott mondatok között hamis is volt (P1: 27-ből 6), mert az ellenőrző nem látja, melyik jelölté a szám. Az „Összehasonlítás” szakasz sablonból mondja meg ugyanazt. A `summary_requested` mező és a tervezett gomb törölve. A Q86 első felét módosítja. | T-21, T-23, T-27, T-45, DESIGN 8.3, 9.1 |
| Q108 | A `summary.v1` prompt: egy mondat egy tény, több mondatos példával. Foglalkozásnál 47 mondatból 47 marad meg, az elsővel 29-ből 14. | T-21, DESIGN 8.3 |
| Q109 | A `cv_skills`-nél sem ír a modell összefoglalót: az is személyről szólna, ugyanazzal a hibalehetőséggel. A válasz a CV-nkénti táblázat, kódból. | T-34, DESIGN 4.2, 8.3, 9.1 |
| Q110 | A Q105 szigorítása: egy- és kétszavas kifejezésnél minden szó legyen benne a CV-sorban, hosszabbnál legalább a fele. Egy téves automatikus megerősítés rosszabb, mint egy plusz kattintás. | T-18, ADR-006, ADR-013, DESIGN 6.2 |
| Q111 | A 8. csomag lezárása a megszakítás után a megszokott rendben: teljes `poe check`, a T-22 commitja, közös átnézés, javítások, push, PR, zöld CI után összevonás. | F3, 8. csomag |
| Q112 | A Q110 pontosítása (beépítve): a kétbetűs nevek (`C#`, `R`, `3D`, `10`) hosszabb kifejezésnél is kellenek a CV-sorban; csak a névelő, kötőszó, igekötő és rag hagyható ki. | T-18, ADR-013, DESIGN 6.2 |
| Q113 | A felület gyorsgombjai a már kiválasztott foglalkozásra szólnak: a CV-illesztés és az interjú gombja addig tiltott, amíg nincs ilyen, és a gomb megnevezi, melyikre indul. A beírt szöveg mindig gomb nélküli kérés, ezt a modell értelmezi. Ok: gombnál a terv modell nélkül készül, és az üzenetben megnevezett új foglalkozást nem veszi észre. | T-26 |
| Q114 | Két szál: egyszerre legfeljebb két ágens, külön munkapéldányban (git worktree), és a vezénylő ellenőrzése közben is fut a következő független kártya. Sorban marad: valódi modell, mérés (T-29, T-37, T-44, T-47), összevonás. Becslés 22 kártyára, kártyánként 35 perc ellenőrzéssel: 27 óra helyett kb. 15; a harmadik ágens nem gyorsít. | CLAUDE.md, `docs/tasks/README.md` |
| Q115 | Próba a 10. (T-25–T-27) és a 12. csomagon (T-30–T-32); visszaállás az egy szálra, ha az összevonásnál ütközést kell kézzel feloldani, vagy a párhuzamos futás miatt tesztek buknak. | `docs/tasks/README.md` |
| Q116 | A gép terhelése a korlát, a használati keret nem: a nehéz lépések (teljes `poe check`, Docker- és indexépítés, mutációs futás, modellfutás, mérés) külön, egyesével futnak. | CLAUDE.md, `docs/tasks/README.md` |
| Q117 | A két szál folytatódik. Egy szálra akkor állunk vissza, ha kódban vagy tesztben kell kézzel ütközést feloldani, vagy a párhuzamos futás miatt tesztek buknak; a kártyák és a STATUS szövegének ütközése nem ok (a Q115 pontosítása). | `docs/tasks/README.md` |
| Q118 | Egy interjú egy jelöltről szól. Több önéletrajznál az, akit az üzenet megnevez („a B jelölttel”); ha nincs megnevezve, a rendszer visszakérdez, és addig semmit nem dolgoz fel (a DESIGN 4.3 pontosítása). | T-33, T-36, DESIGN 4.3 |
| Q119 | Jóváhagyáskor a levél szerkeszthető, de az „Időpont: …” sora nem; másik időpont új kéréssel kérhető. Így nem mehet meghívó olyan időpontra, amelyet a kód nem ellenőrzött. | T-33, T-36 |
| Q120 | 2026-12-15-től ideiglenesen, a felhasználó visszavonásáig a vezénylő saját javaslatai automatikusan elfogadottak; mindegyik „automatikusan elfogadva (Q120)” jelölést kap. Törlésre, jogosultságra és a tiltott műveletekre nem vonatkozik. | minden kártya |
| Q121 | Automatikusan elfogadva (Q120): a hosszú, valódi modelles próbák külön ablakban futnak, amikor egyik ágens sem dolgozik: a valódi modelles tesztek, a kézi tesztek (beágyazó, Qdrant, hálózat), és az első teljes próba a kész felületen. Hiba esetén kártya születik belőle. | T-27 és T-33 (A) után |
| Q122 | Automatikusan elfogadva (Q120): a T-34 (készséglista és PDF-feltöltés) a 13. csomagba kerül, a T-33 API-lépése elé, hogy a 2. szál ne várjon a 10. csomagra. A 14. csomagban a T-36 marad. | T-33, T-34, T-36 |
| Q123 | Automatikusan elfogadva (Q120): a bemutató önéletrajzok címe nem minősíti a jelöltet („(erős)”, „(részleges)”, „(gyenge)” kikerült), mert döntés előtt látszik. A jegyzet marad: a bemutatót vezetőnek szól. | T-25 |
| Q124 | Automatikusan elfogadva (Q120): futás közbeni újabb kattintásra a felület nem küld második kérést; a kattintás elvész, és a felület kimondja, hogy az első futás megszakadt. | T-26, T-27 |
| Q125 | A Q117 szerint egy szálra álltunk vissza (2026-12-15): a 13. csomag új alapra tételekor egy tesztben (`tests/api/test_ready.py`) két egysoros várt értéket kellett kézzel összefésülni. A már futó T-28 befejeződik; utána egyszerre egy ágens dolgozik, amíg a felhasználó vissza nem adja a két szálat. | Q114, Q117 |
| Q126 | Vissza két szálra (a felhasználó jóváhagyta, 2026-12-15): az ütközés két egysoros, gépies összefésülés volt, a 11. (Docker) és a 13. csomag (API) nem nyúl közös fájlhoz. A Q117 szabálya marad. | Q117, Q125 |
| Q127 | A felhasználó jóváhagyta (2026-12-15): a modellt ellenőrző `ollama-init.sh` a valódi Ollama-konténerben is lefut, a próbaablakban (Q121), amikor semmi más nem fut; előbb megnézem, rajta van-e már a modell a meglévő köteten, és csak hiányzó modellnél tölt le (3,35 GB). | T-28 |
| Q128 | Automatikusan elfogadva (Q120): a DESIGN 12.2 szabályában a VM „szabad memóriája” a `free` `available` oszlopa (a lapgyorsítótár nélkül), nem a `free` oszlop, mert a VM a gyorsítótárral szándékosan kitölti a keretét. A jelentés mindkét oszlopot rögzíti; a GB itt GiB. A mérés előtt rögzítve, nem egy eredmény kedvéért. | T-29 |
| Q129 | Automatikusan elfogadva (Q120), a felhasználó megerősítette (2026-12-15): a Claude Code automatikus tömörítése az alapértelmezett beállításon marad, nem állítunk küszöböt; az állapot úgyis fájlokban él (STATUS, kártyák). Ha a felhasználó mégis állítani akar, a `/autocompact` paranccsal maga teszi meg; a vezénylő nem nyúl a beállításfájlokhoz. | munkamód |
| Q130 | A felhasználó döntése (2026-12-15): a Bash-parancsok kérdés nélkül futnak, a `git push`, a `gh pr merge` és a `gh repo create` is (a három „ask” szabály kikerült a `.claude/settings.json`-ból; a helyi `.claude/settings.local.json` engedi a `Bash`-t). A tiltások maradnak (`rm -rf`, a `.env` olvasása). Minden Bash-parancs egy helyi naplóba kerül (hook, a repón kívül), és a vezénylő minden válasza végén összefoglalja, mi futott. | munkamód |
| Q131 | Automatikusan elfogadva (Q120): a 13. csomag átnézésének F1-ét most javítjuk, teszttel előbb: a munkamenet törlése (és a lejárat) megvárja a már futó levélküldést, így a cím és a levél nem marad az outboxban. | T-33 |
| Q132 | Automatikusan elfogadva (Q120): a kiemelt készség elemhossza legfeljebb 200 karakter (F8). | T-33 |
| Q133 | Automatikusan elfogadva (Q120): az F2 a T-36-ba kerül (a levél mellett látszik az ellenőrzött időpont); az F3, F5, F6 a README korlátai közé (T-48); az F4-hez nem kell változtatás (meglévő teszt őrzi), az F7 apróság, naplóban. | T-33, T-34, T-36, T-48 |
| Q134 | Automatikusan elfogadva (Q120): a T-37 követő tételei. (1) A `warm-cache` zárjának útvonala a `STATE_DIR`-be vagy a `Settings`-be kerül, mielőtt a `psutil` az `api` csoportba kerülne (a konténerben a `./data` csak olvasható, ma zár nélkül fut). (2) Ha a `calibrate` kézi futása (AC-9) időtúllépéssel megáll, a mérőhívások fix, nagyvonalú korlátot kapnak (ma az alapsebességből jön: kb. 70 s és 30 s). (3) A README-be: a `calibrate` után az API-t újra kell indítani, és a memória-őr Linuxon megállítja a `calibrate`-et. | T-37, T-48 |
| Q135 | Automatikusan elfogadva (Q120): a T-38 eltérései elfogadva. Az értékelő készlet 5 CV-vel indul (E: 1, F: 4), mert az AC-4 szerint az E2-nek nincs CV-je; a gold mezők bővültek (`also_mentioned`, `attack_sentence`, az E és F kérdések foglalkozása). A T-40 kezelje: az E2 („ezen a héten csütörtök délután”) csak hétfőtől szerdáig futtatható, csütörtöktől kihagyva és jelölve; a köznyelvi `job_title` (A3, A4, B) összevetése engedékeny. A B1 és B2 goldját egy második ember nézi át az orákulum-futás (T-44) előtt (lásd a felhasználó teendőjét). | T-38, T-40, T-44 |
| Q136 | Automatikusan elfogadva (Q120): a 14. csomag átnézésének javításai, teszttel előbb. A jóváhagyási payload `draft.slot`-ot is visz (`start`, `end`, `participants`), a lap ezt mutatja ellenőrzött időpontként, alatta a levél védett „Időpont:” sorát; egyik nélkül sem küldhető. A levélmező hossza a szerver korlátja (5000), de sosem rövidebb a piszkozatnál; a naptárválasztó legfeljebb 5; a `hash_mismatch` szövege új levelet kér oldal-újratöltés helyett; ha a jóváhagyás utáni folyam megszakad, a lap újra lekéri a kimenő leveleket; a `cv_skills` lista akkor is megjelenik, ha a futás terve nem olvasható (a jelöltek `suggested`/`unmatched` mezőjéből). Böngészőben kell megnézni, a próbaablakban (Q121): a levélmező szerkesztése rögzül-e a gombnyomás előtt (F1), és a választók feliratai nem mutatnak-e fordított perjelet (F6). | T-33, T-36 |
| Q137 | Automatikusan elfogadva (Q120): a T-39 eltérései elfogadva. A D gold egyelemű `occupation_uris` listát és holtverseny-csoportos `order`-t használ (`[[a, b], [c]]`); az értékelő készlet 14 CV-vel áll (a T-38 eltéréséből); a C kérdéseknél a „CV a kérdés foglalkozásához tartozik” teszt kimarad, mert a C goldnak nincs foglalkozása; az AC-8 „legalább 10 készségsor” a mock kinyerés említésszámával mérve. A T-40 olvassa a `data/synthetic/eval/gold_skills.yaml` `match` jelzőit (megerősítési lista visszahívása), számolja a D sorrendet holtverseny-csoportokkal, és döntse el, hogyan számít a C pontosságban a goldon kívüli találat. A C és D gold (62 bizonyító sor) vak második címkézése a felhasználó teendője a T-44 előtt. | T-39, T-40, T-44 |
| Q138 | Automatikusan elfogadva (Q120): a 15. csomag átnézésének javításai, teszttel előbb. **F1:** az A2 üzenete panzió helyett irodai recepciót kér (az ESCO „recepciós” az üzleti recepció; panzióhoz a „vendéglátó egység recepciósa” illett volna); a gold és az A kategória marad. **F2:** az üres vagy csonka kérdés-, CV- és gold-fájl hiba, egy kérdésben egy CV kétszer hiba. **F3, F4:** a szivárgás-teszt NFC-normalizál, hétszavas szakaszt is keres, a teljes `src/`-t nézi, és a `never_in_f4_eval` jelű fejlesztési benchmarkok szövegét is; a foglalkozás-átfedés (hat kérdés) ismert optimizmusként az `eval/README.md`-ben és a T-48 korlátai között. **F5:** a kalibrációs sebesség 0,1–1000 token/s-on kívül érvénytelen (figyelmeztetés, alapértékek); a hardverprofil összevetése nem került be, mert konténerben a CPU-szám mást mutathat (a README-ben: a `calibration.json` gépenként készül). **F6:** olvashatatlan memória esetén a `calibrate` azt mondja, hogy az őr csak Windowson olvas; Ctrl+C-re üzenet, nem traceback. **F7:** a `warm-cache` csak a hiányzó `psutil` miatt fut zár nélkül, a gyorsítótár megnyitásának hibája 2-es kód és magyar üzenet; a compose `depends_on: ingest` marad (egyszeri beállítás, az ingest 6 s, ha nincs változás). **F8:** a C gold alsó korlát, a goldon kívüli találatot a második címkézés dönti el (T-40 pontosítás). | T-37, T-38, T-39, T-40, T-48 |
| Q139 | Automatikusan elfogadva (Q120): a 16. csomag (T-40) és a 17. csomag (T-45) párhuzamosan fut, külön worktree-ben. Kódfájljuk nem közös; a közös `pyproject.toml` (poe feladat) és `CLAUDE.md` („Commands” sor) ütközése kézi feloldás nélkül összefésülhető, mert a T-45 a `calibrate`, a T-40 a `warm-cache` sor után illeszt be. Új függőség (`uv.lock`) egyikben sem kerülhet be; ha kellene, az ágens megáll és jelzi. | T-40, T-45 |

### Nyitott

Nincs nyitott tétel.

### A felhasználó teendője (nem döntés)

- A T-38 két kétértelmű kérdésének (B1, B2) és az átírt A2-nek a helyes válaszait (gold) nézd át az orákulum-futás (T-44) előtt: az `eval/questions.hu.yaml` B1 és B2 bejegyzése, a `note` mezőben az indoklással. Kérdés: elfogadható-e mindegyik foglalkozás, főleg a B2-nél a gyógyszerész (STATUS Q135). Nem sürgős: a T-44 előtt kell.
- A T-39 C és D kérdéseinek goldját (62 bizonyító sor) egy második ember címkézze vakon, a T-44 előtt: a `data/synthetic/eval/gold_skills.yaml` megadja a CV-t, a sort és a készséget; a vitatott sort vagy készséget kivesszük a goldból (STATUS Q137). Ehhez a goldot ne nézd meg előre: a CV-ket (`data/synthetic/eval/cvs/eval-c*.md`, `eval-d*.md`) olvasd, és soronként írd fel, milyen ESCO-készséget bizonyít.

### Következő lépések (átadás új sessionnek)

1. **F1 lezárva** (Q90). A terv: `docs/DESIGN.md`, a döntések: `docs/adr/`, a mérések és nyers adataik: `spikes/` (összefoglaló: `spikes/README.md`).
2. **F2 lezárva** (Q91–Q94): 48 kártya, 19 munkacsomag, a terv 21 pontosítása átvezetve a DESIGN-ba.
3. **F3 folyamatban:** csomagonként egy ág és egy PR (`docs/tasks/README.md`). A 13 garancia-kártyánál test-engineer → implementer; a `solo` kártyáknál az implementer írja a tesztet is, a kód előtt. A csomag végén egy code-reviewer, utána a vezénylő futtatja a `poe check`-et, és összevon. A járó váz (2. csomag), a valódi ESCO-adat (3. csomag) a hibrid kereső a betöltővel (4. csomag) és a három őr (maszkolás, bemeneti kapu, hivatkozás-ellenőrző; 5. csomag), a CV-illesztés a válasszal (6–7. csomag), a modell-háttér és az API alapja (8. csomag), az üzenet, a futás és a készség-megerősítés végpontjai (9. csomag) kész. Innen két szálon megy tovább (Q114–Q116): 1. szál a felület és a Docker (T-25–T-28), 2. szál az interjú (12. csomag, `feat/cs-12-idopont-meghivo-kerdesek`). Minden csomag után a vezénylő összeveti a kész függvényszignatúrákat a következő kártyákkal, mert azok prózában írják le őket.
4. **F4:** értékelés (16 kérdés, három futás, qwen3-instruct abláció) és terheléses teszt, kb. 8,5 óra, két éjszaka (DESIGN 15.4, 16.1).
5. **Gép:** 6 GB-os WSL VM, 8–16 GB-os lapozófájl (Q75, Q77). Hosszú modellfutást ne a Claude Code háttérfolyamataként indíts: alacsony memóriánál leállítja (Q89); rövid, folytatható szakaszokban, előtérben fut. Az Ollama-kötetben a gemma3 és a qwen3-instruct van.
