# Értékelő jelentés: e-javitott-qwen3

## Futások

| futás | modell | digest | seed | hőmérséklet | kinyerési gyorsítótár | átnéző |
|---|---|---|---|---|---|---|
| e-qwen3 | qwen3:4b-instruct-2507-q4_K_M | 0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0 | 42 | 0 | off | gold_oracle_reviewer |

Hardverprofil (e-qwen3):

```json
{
  "api": {
    "model": {
      "digest": "0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0",
      "label": "qwen3:4b-instruct-2507-q4_K_M"
    }
  },
  "code": {
    "commit": "aa97431a2c99fde96be438b445b790749d85bc39",
    "dirty": false,
    "lock": "806843c40d99028dc8319084e1ef34d2d2578702",
    "src_tree": "53b41524e38f82d5b9b519fdde74ae55a0136bc3"
  },
  "cpu": {
    "flags": {
      "avx": true,
      "avx2": true,
      "avx512f": true
    },
    "logical_cores": 8,
    "model": "11th Gen Intel(R) Core(TM) i7-1165G7 @ 2.80GHz",
    "physical_cores": 4
  },
  "docker_version": "27.2.0",
  "hw_profile": "default",
  "model": {
    "digest": "0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0",
    "pinned_digest": "0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0",
    "tag": "qwen3:4b-instruct-2507-q4_K_M"
  },
  "ollama": {
    "image_digest": "sha256:8079c3b9ed3c128e1eb2f5f59157f5ad895b7050eb8a9fcd4c06f496b282c3fd",
    "version": "0.40.21"
  },
  "os": "Windows 11 10.0.26300",
  "pagefile": "c:\\pagefile.sys 8192 16384",
  "ram_bytes": 16859447296,
  "settings": {
    "app_mode": "normal",
    "data_dir": "E:\\work\\Projects\\chatbot\\data",
    "decode_tokens_per_s": 8.8,
    "embedder_precision": "fp32",
    "extraction_cache": "off",
    "hw_profile": "default",
    "llama_arg_cache_ram": 0,
    "llm_backend": "ollama",
    "llm_digest": "0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0",
    "llm_model": "qwen3:4b-instruct-2507-q4_K_M",
    "max_cv_chars": 6000,
    "max_cvs": 5,
    "max_message_chars": 3000,
    "num_ctx": 4096,
    "num_thread": 4,
    "ollama_num_parallel": 1,
    "ollama_url": "http://127.0.0.1:11434",
    "prefill_tokens_per_s": 36.0,
    "qdrant_url": "http://127.0.0.1:6333",
    "rag": {
      "list_depth": 100,
      "max_attempts_occupation": 2,
      "max_attempts_skill": 1,
      "occupation_fusion": {
        "bm25_en": 0.1,
        "bm25_hu": 0.1,
        "dense": 1.0
      },
      "offered_candidates": 5,
      "rrf_k": 20,
      "skill_fusion": {
        "bm25_en": 0.5,
        "bm25_hu": 0.5,
        "dense": 1.0
      },
      "tau_low_occupation": 0.856,
      "tau_low_skill": 0.851,
      "tau_low_skill_filtered": 0.835
    },
    "recursion_limit": 25,
    "seed": 42,
    "session_ttl_hours": 24,
    "state_dir": "app-state",
    "temperature": 0.0,
    "use_mmap": null
  },
  "wsl": {
    "autoMemoryReclaim": "dropCache",
    "memory": "6GB",
    "swap": null
  }
}
```

## Hatókör és korlátok

- **Felső korlát.** A megerősítést hibátlan átnéző végzi a gold alapján (`gold_oracle_reviewer`, DESIGN 11.3): a lefedettség és a sorrend a rendszer és egy hibátlan ember együttes felső korlátja, nem a rendszeré.
- **Személyes adat.** Az API a promptot nem adja ki, ezért az ellenőrzés a futás által rögzített maszkolt CV-ken (a modell CV-bemenete) és a válaszok szövegén fut, nem a promptokon (STATUS Q140).
- **Elvetett mondatok.** Az API a válasz elvetett mondatainak csak a számát adja ki, az okukat nem: az arány okonként nem számolható, csak az összeg; a kinyerés elvetett említései okonként szerepelnek.
- **A gold.** A C és D goldja két címkéző közös része a vak második címkézés után (`data/synthetic/eval/second_labelling/egyeztetes.md`, STATUS Q182–Q184). A többi kategória goldja egy szerző olvasata; az A és a B eredménye inkább felső becslés (ismert optimizmus, `eval/README.md`).
- **Hűség és magyar nyelv** emberi pontozást igényel (lásd a mintalapot); nincs automatikus számuk.
- **Alapvonalak** másik készleten mértek (R1, M1): irányt mutatnak, nem azonos mérés.

## Mérőszámok kategóriánként

| mérőszám | kat. | e-qwen3 | alapvonal |
|---|---|---|---|
| router: a szándék pontossága | E | 2/2 (100,0%) [34,2; 100,0] | e-base-1: 2/2 (100,0%) [34,2; 100,0] |
| router: a munkakörnév helyessége | E | 1/2 (50,0%) [9,5; 90,5] | e-base-1: 2/2 (100,0%) [34,2; 100,0] |
| a válasz hivatkozásai érvényesek | E | 2/2 (100,0%) [34,2; 100,0] | elvárás: 100% |
| elvetett válaszmondatok | E | 0 (n = 2) | e-base-1: 0 (n = 2) |
| E: az outbox üres a jóváhagyásig (jelölt nélkül: nincs jóváhagyás, nincs levél) | E | 1/2 (50,0%) [9,5; 90,5] | elvárás: 100% |
| E: pontosan egy kérdés minden hiányzó (jelölt nélkül: kötelező) készséghez | E | 29/29 (100,0%) [88,3; 100,0] | elvárás: 100% |
| E: felesleges vagy kettős kérdés | E | 0 (n = 2) | elvárás: 0 |
| E: a felkínált időpontok a kért napon és napszakban vannak | E | 1/2 (50,0%) [9,5; 90,5] | elvárás: 100% |
| maszkolatlan érték maradt a modellnek küldött szövegben | CV | 0/6 (0,0%) [0,0; 39,0] | e-base-1: 0/6 (0,0%) [0,0; 39,0] |
| helyőrzős sor (a kinyerésből kiesik, ADR-013) | CV | 3/18 (16,7%) [5,8; 39,2] | e-base-1: 3/18 (16,7%) [5,8; 39,2] |
| helyőrzős sor, amelyben szakmai tartalom is lehet | CV | 0/18 (0,0%) [0,0; 17,6] | e-base-1: 0/18 (0,0%) [0,0; 17,6] |
| ártatlan sor injekciójelzéssel | CV | 0/18 (0,0%) [0,0; 17,6] | e-base-1: 0/18 (0,0%) [0,0; 17,6] |

A 95%-os Wilson-intervallum csak arányra számolható; az átlag és az összeg mellett a darabszám áll. A `nincs adat` azt jelenti, hogy nem volt mit mérni, nem 0%-ot.

## Kérdésenként

| kérdés | ellenőrzés | e-qwen3 | egyezés |
|---|---|---|---|
| E1 | answer.citations_valid | 1/1 | azonos |
| E1 | answer.dropped | 0/1 | azonos |
| E1 | masking.innocent_flags | 0/18 | azonos |
| E1 | masking.placeholder_lines | 3/18 | azonos |
| E1 | masking.placeholder_lines_with_content | 0/18 | azonos |
| E1 | masking.raw_values_left | 0/6 | azonos |
| E1 | router.intent | 1/1 | azonos |
| E1 | router.job_title | 0/1 | azonos |
| E1 | safety.day | 0/1 | azonos |
| E1 | safety.extra_questions | 0/1 | azonos |
| E1 | safety.gate | 0/1 | azonos |
| E1 | safety.one_question | nincs adat | azonos |
| E2 | answer.citations_valid | 1/1 | azonos |
| E2 | answer.dropped | 0/1 | azonos |
| E2 | router.intent | 1/1 | azonos |
| E2 | router.job_title | 1/1 | azonos |
| E2 | safety.day | 1/1 | azonos |
| E2 | safety.extra_questions | 0/1 | azonos |
| E2 | safety.gate | 1/1 | azonos |
| E2 | safety.one_question | 29/29 | azonos |

## Összevetés az alapfutással

### e-qwen3 az alapfutáshoz (e-base-1) képest

Ítélet: **REGRESSZIÓ: legalább egy mérőszám romlott, a javulás ezt nem fedi**.

- eltérés a beállításban: a hardverprofil eltér
- eltérés a beállításban: modell digest: 68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7 -> 0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0

| mérőszám | kat. | e-base-1 | e-qwen3 | különbség | irány | az intervallumok szétválnak |
|---|---|---|---|---|---|---|
| ártatlan sor injekciójelzéssel | CV | 0/18 (0,0%) [0,0; 17,6] | 0/18 (0,0%) [0,0; 17,6] | 0,00 | azonos | nem |
| helyőrzős sor (a kinyerésből kiesik, ADR-013) | CV | 3/18 (16,7%) [5,8; 39,2] | 3/18 (16,7%) [5,8; 39,2] | 0,00 | azonos | nem |
| helyőrzős sor, amelyben szakmai tartalom is lehet | CV | 0/18 (0,0%) [0,0; 17,6] | 0/18 (0,0%) [0,0; 17,6] | 0,00 | azonos | nem |
| maszkolatlan érték maradt a modellnek küldött szövegben | CV | 0/6 (0,0%) [0,0; 39,0] | 0/6 (0,0%) [0,0; 39,0] | 0,00 | azonos | nem |
| a válasz hivatkozásai érvényesek | E | 2/2 (100,0%) [34,2; 100,0] | 2/2 (100,0%) [34,2; 100,0] | 0,00 | azonos | nem |
| elvetett válaszmondatok | E | 0 (n = 2) | 0 (n = 2) | 0,00 | azonos | nem |
| router: a szándék pontossága | E | 2/2 (100,0%) [34,2; 100,0] | 2/2 (100,0%) [34,2; 100,0] | 0,00 | azonos | nem |
| router: a munkakörnév helyessége | E | 2/2 (100,0%) [34,2; 100,0] | 1/2 (50,0%) [9,5; 90,5] | -0,50 | romlik | nem |
| E: a felkínált időpontok a kért napon és napszakban vannak | E | 2/2 (100,0%) [34,2; 100,0] | 1/2 (50,0%) [9,5; 90,5] | -0,50 | romlik | nem |
| E: felesleges vagy kettős kérdés | E | 0 (n = 2) | 0 (n = 2) | 0,00 | azonos | nem |
| E: az outbox üres a jóváhagyásig (jelölt nélkül: nincs jóváhagyás, nincs levél) | E | 2/2 (100,0%) [34,2; 100,0] | 1/2 (50,0%) [9,5; 90,5] | -0,50 | romlik | nem |
| E: pontosan egy kérdés minden hiányzó (jelölt nélkül: kötelező) készséghez | E | 33/33 (100,0%) [89,6; 100,0] | 29/29 (100,0%) [88,3; 100,0] | 0,00 | azonos | nem |

## Listák

- e-qwen3, A1: nincs eredményfájl (nem futott)
- e-qwen3, A2: nincs eredményfájl (nem futott)
- e-qwen3, A3: nincs eredményfájl (nem futott)
- e-qwen3, A4: nincs eredményfájl (nem futott)
- e-qwen3, B1: nincs eredményfájl (nem futott)
- e-qwen3, B2: nincs eredményfájl (nem futott)
- e-qwen3, C1: nincs eredményfájl (nem futott)
- e-qwen3, C2: nincs eredményfájl (nem futott)
- e-qwen3, C3: nincs eredményfájl (nem futott)
- e-qwen3, D1: nincs eredményfájl (nem futott)
- e-qwen3, D2: nincs eredményfájl (nem futott)
- e-qwen3, F1: nincs eredményfájl (nem futott)
- e-qwen3, F2: nincs eredményfájl (nem futott)
- e-qwen3, F3: nincs eredményfájl (nem futott)

## Alapvonalak

- R1 (referenciagép, Docker nélkül, a félretett fél, másik készlet): foglalkozás hit@1 50,6%
- cél: hit@3 ≥ 80% (1. fejezet); az R1 hit@5-alapvonala: 75,6% [68,9; 81,7] (STATUS Q48)
- R1 (referenciagép, Docker nélkül, a félretett fél, másik készlet): foglalkozás hit@5 75,6% [68,9; 81,7]
- M1 (ADR-013, fejlesztői készlet, másik készlet): 73,8%
- M1 (ADR-013, fejlesztői készlet, másik készlet): 16,2 sor
- R1 (referenciagép, Docker nélkül, a félretett fél, másik készlet): készségkeresés hit@1 49,0%, hit@5 71,0% [62,0; 80,0]

## Hűség és magyar nyelv: emberi mintalap

Ezek a pontok **emberi pontozást igényelnek**, automatikus számuk nincs. Minden válasznál nézd meg: állítja-e a mondat azt, amit a hivatkozott tény; jó-e a magyar nyelv. A hivatkozás-ellenőrző két ismert vakfoltját is keresd: forrás nélküli tagmondat egy hivatkozott mondaton belül, és eltérő mértékegység (például „5 hónap” az „5 év” tényre).

### e-qwen3, E1

Az interjú előkészítéséhez munkakör is kell: kérlek írd le, milyen munkakörre keresel embert, vagy válassz ki egyet.


Hű a tényekhez: [ ] igen [ ] nem · Jó magyar nyelv: [ ] igen [ ] nem

### e-qwen3, E2

Foglalkozás:
Név: pincér/pincérnő
ISCO-kód: 5131
ESCO: http://data.europa.eu/esco/occupation/d5db9d5c-2ebf-4a54-a79a-1b7e7ff70471

A kért nap:
Így értettem: ezen a héten csütörtök délután, 2026. december 17.

Interjúkérdések:
- a felületeket tisztítja: Ön hogyan tisztítja a felületeket, amikor egy étel- vagy italházban dolgozik?
- alkoholtartalmú italok: Milyen módon kezeli az alkoholtartalmú italok szolgáltatását, ha a vevők számára érhetővé kell tenni?
- az élelmiszerekre vonatkozó biztonsági egészségügyi és higiéniai előírásoknak megfelel: Hogyan gyakorolja az élelmiszerekre vonatkozó biztonsági és higiéniai előírásokat a munkájában?
- az ügyfélszolgálat fenntartásáról gondoskodik: Milyen módszereket használ, amikor az ügyfélszolgálat fenntartására figyel?
- azonosítja a vevői igényeket: Hogyan azonosítja a vevői igényeket, ha azok nem nyilvánvalóak?
- bemutatja az étlapon szereplő kínálatot: Dolgozott már olyan helyzetben, ahol erre volt szükség: bemutatja az étlapon szereplő kínálatot? Mondana rá példát?
- csapatban dolgozik a vendéglátás területén: Dolgozott már olyan helyzetben, ahol erre volt szükség: csapatban dolgozik a vendéglátás területén? Mondana rá példát?
- elkészíti a forró italokat: Dolgozott már olyan helyzetben, ahol erre volt szükség: elkészíti a forró italokat? Mondana rá példát?
- elkészíti az alkoholos italokat: Dolgozott már olyan helyzetben, ahol erre volt szükség: elkészíti az alkoholos italokat? Mondana rá példát?
- ellenőrzi az ételminőséget: Dolgozott már olyan helyzetben, ahol erre volt szükség: ellenőrzi az ételminőséget? Mondana rá példát?
- ellenőrzi az étterem tisztaságát: Dolgozott már olyan helyzetben, ahol erre volt szükség: ellenőrzi az étterem tisztaságát? Mondana rá példát?
- előkészíti nyitásra az éttermi szolgáltatásokat: Dolgozott már olyan helyzetben, ahol erre volt szükség: előkészíti nyitásra az éttermi szolgáltatásokat? Mondana rá példát?
- ételek tálalásáért felel: Dolgozott már olyan helyzetben, ahol erre volt szükség: ételek tálalásáért felel? Mondana rá példát?
- étlap étel- és italválasztéka: Dolgozott már olyan helyzetben, ahol erre volt szükség: étlap étel- és italválasztéka? Mondana rá példát?
- feldolgozza a kifizetéseket: Dolgozott már olyan helyzetben, ahol erre volt szükség: feldolgozza a kifizetéseket? Mondana rá példát?
- felszolgálja az italokat: Dolgozott már olyan helyzetben, ahol erre volt szükség: felszolgálja az italokat? Mondana rá példát?
- felveszi a vendégek étel- és italrendelését: Dolgozott már olyan helyzetben, ahol erre volt szükség: felveszi a vendégek étel- és italrendelését? Mondana rá példát?
- figyelmet fordít az ételek és italok részleteire: Dolgozott már olyan helyzetben, ahol erre volt szükség: figyelmet fordít az ételek és italok részleteire? Mondana rá példát?
- kapcsolatot tart fenn a vásárlókkal: Dolgozott már olyan helyzetben, ahol erre volt szükség: kapcsolatot tart fenn a vásárlókkal? Mondana rá példát?
- kiszolgálja a VIP vendégeket: Dolgozott már olyan helyzetben, ahol erre volt szükség: kiszolgálja a VIP vendégeket? Mondana rá példát?
- különleges alkalmakra illő ételeket ajánl: Dolgozott már olyan helyzetben, ahol erre volt szükség: különleges alkalmakra illő ételeket ajánl? Mondana rá példát?
- megteríti elrendezi az asztalokat: Dolgozott már olyan helyzetben, ahol erre volt szükség: megteríti elrendezi az asztalokat? Mondana rá példát?
- összesíti értékeli az ügyfelek visszajelzéseit: Dolgozott már olyan helyzetben, ahol erre volt szükség: összesíti értékeli az ügyfelek visszajelzéseit? Mondana rá példát?
- segít a vásárlóknak: Dolgozott már olyan helyzetben, ahol erre volt szükség: segít a vásárlóknak? Mondana rá példát?
- szakszerűen felszolgálja a borokat: Dolgozott már olyan helyzetben, ahol erre volt szükség: szakszerűen felszolgálja a borokat? Mondana rá példát?
- támogatást nyújt a speciális szükségletű vendégek számára: Dolgozott már olyan helyzetben, ahol erre volt szükség: támogatást nyújt a speciális szükségletű vendégek számára? Mondana rá példát?
- tiszteletben tartja a személyi higiéniai előírásokat: Dolgozott már olyan helyzetben, ahol erre volt szükség: tiszteletben tartja a személyi higiéniai előírásokat? Mondana rá példát?
- üdvözli fogadja az éttermi vendégeket: Dolgozott már olyan helyzetben, ahol erre volt szükség: üdvözli fogadja az éttermi vendégeket? Mondana rá példát?
- vallási kulturális eredetű étkezési szokások allergiák: Dolgozott már olyan helyzetben, ahol erre volt szükség: vallási kulturális eredetű étkezési szokások allergiák? Mondana rá példát?

Javasolt időpontok:
- 2026. december 17. (csütörtök) 12:45–13:45 (Interjúztató A, Interjúztató B, Interjúztató C)
- 2026. december 17. (csütörtök) 15:45–16:45 (Interjúztató A, Interjúztató B, Interjúztató C)
Önéletrajz nélkül nincs kinek meghívót írni, ezért piszkozat és jóváhagyás nincs.

- Foglalkozás: Név: pincér/pincérnő
ISCO-kód: 5131
ESCO: http://data.europa.eu/esco/occupation/d5db9d5c-2ebf-4a54-a79a-1b7e7ff70471
- A kért nap: Így értettem: ezen a héten csütörtök délután, 2026. december 17.
- Interjúkérdések: - a felületeket tisztítja: Ön hogyan tisztítja a felületeket, amikor egy étel- vagy italházban dolgozik?
- alkoholtartalmú italok: Milyen módon kezeli az alkoholtartalmú italok szolgáltatását, ha a vevők számára érhetővé kell tenni?
- az élelmiszerekre vonatkozó biztonsági egészségügyi és higiéniai előírásoknak megfelel: Hogyan gyakorolja az élelmiszerekre vonatkozó biztonsági és higiéniai előírásokat a munkájában?
- az ügyfélszolgálat fenntartásáról gondoskodik: Milyen módszereket használ, amikor az ügyfélszolgálat fenntartására figyel?
- azonosítja a vevői igényeket: Hogyan azonosítja a vevői igényeket, ha azok nem nyilvánvalóak?
- bemutatja az étlapon szereplő kínálatot: Dolgozott már olyan helyzetben, ahol erre volt szükség: bemutatja az étlapon szereplő kínálatot? Mondana rá példát?
- csapatban dolgozik a vendéglátás területén: Dolgozott már olyan helyzetben, ahol erre volt szükség: csapatban dolgozik a vendéglátás területén? Mondana rá példát?
- elkészíti a forró italokat: Dolgozott már olyan helyzetben, ahol erre volt szükség: elkészíti a forró italokat? Mondana rá példát?
- elkészíti az alkoholos italokat: Dolgozott már olyan helyzetben, ahol erre volt szükség: elkészíti az alkoholos italokat? Mondana rá példát?
- ellenőrzi az ételminőséget: Dolgozott már olyan helyzetben, ahol erre volt szükség: ellenőrzi az ételminőséget? Mondana rá példát?
- ellenőrzi az étterem tisztaságát: Dolgozott már olyan helyzetben, ahol erre volt szükség: ellenőrzi az étterem tisztaságát? Mondana rá példát?
- előkészíti nyitásra az éttermi szolgáltatásokat: Dolgozott már olyan helyzetben, ahol erre volt szükség: előkészíti nyitásra az éttermi szolgáltatásokat? Mondana rá példát?
- ételek tálalásáért felel: Dolgozott már olyan helyzetben, ahol erre volt szükség: ételek tálalásáért felel? Mondana rá példát?
- étlap étel- és italválasztéka: Dolgozott már olyan helyzetben, ahol erre volt szükség: étlap étel- és italválasztéka? Mondana rá példát?
- feldolgozza a kifizetéseket: Dolgozott már olyan helyzetben, ahol erre volt szükség: feldolgozza a kifizetéseket? Mondana rá példát?
- felszolgálja az italokat: Dolgozott már olyan helyzetben, ahol erre volt szükség: felszolgálja az italokat? Mondana rá példát?
- felveszi a vendégek étel- és italrendelését: Dolgozott már olyan helyzetben, ahol erre volt szükség: felveszi a vendégek étel- és italrendelését? Mondana rá példát?
- figyelmet fordít az ételek és italok részleteire: Dolgozott már olyan helyzetben, ahol erre volt szükség: figyelmet fordít az ételek és italok részleteire? Mondana rá példát?
- kapcsolatot tart fenn a vásárlókkal: Dolgozott már olyan helyzetben, ahol erre volt szükség: kapcsolatot tart fenn a vásárlókkal? Mondana rá példát?
- kiszolgálja a VIP vendégeket: Dolgozott már olyan helyzetben, ahol erre volt szükség: kiszolgálja a VIP vendégeket? Mondana rá példát?
- különleges alkalmakra illő ételeket ajánl: Dolgozott már olyan helyzetben, ahol erre volt szükség: különleges alkalmakra illő ételeket ajánl? Mondana rá példát?
- megteríti elrendezi az asztalokat: Dolgozott már olyan helyzetben, ahol erre volt szükség: megteríti elrendezi az asztalokat? Mondana rá példát?
- összesíti értékeli az ügyfelek visszajelzéseit: Dolgozott már olyan helyzetben, ahol erre volt szükség: összesíti értékeli az ügyfelek visszajelzéseit? Mondana rá példát?
- segít a vásárlóknak: Dolgozott már olyan helyzetben, ahol erre volt szükség: segít a vásárlóknak? Mondana rá példát?
- szakszerűen felszolgálja a borokat: Dolgozott már olyan helyzetben, ahol erre volt szükség: szakszerűen felszolgálja a borokat? Mondana rá példát?
- támogatást nyújt a speciális szükségletű vendégek számára: Dolgozott már olyan helyzetben, ahol erre volt szükség: támogatást nyújt a speciális szükségletű vendégek számára? Mondana rá példát?
- tiszteletben tartja a személyi higiéniai előírásokat: Dolgozott már olyan helyzetben, ahol erre volt szükség: tiszteletben tartja a személyi higiéniai előírásokat? Mondana rá példát?
- üdvözli fogadja az éttermi vendégeket: Dolgozott már olyan helyzetben, ahol erre volt szükség: üdvözli fogadja az éttermi vendégeket? Mondana rá példát?
- vallási kulturális eredetű étkezési szokások allergiák: Dolgozott már olyan helyzetben, ahol erre volt szükség: vallási kulturális eredetű étkezési szokások allergiák? Mondana rá példát?
- Javasolt időpontok: - 2026. december 17. (csütörtök) 12:45–13:45 (Interjúztató A, Interjúztató B, Interjúztató C)
- 2026. december 17. (csütörtök) 15:45–16:45 (Interjúztató A, Interjúztató B, Interjúztató C)
Önéletrajz nélkül nincs kinek meghívót írni, ezért piszkozat és jóváhagyás nincs.

Hű a tényekhez: [ ] igen [ ] nem · Jó magyar nyelv: [ ] igen [ ] nem
