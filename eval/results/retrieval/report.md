# Visszakeresési értékelés: a félretett fél, LLM nélkül

Dátum: 2026-12-16. ESCO kiadás: v1.2.1. Beágyazó: intfloat/multilingual-e5-small@614241f6 fp32. Modellhívás nincs.

## Hardverprofil

```json
{
  "code": {
    "commit": "ad5639713e653b1ef9b423372cc4d909718ff2c8",
    "dirty": false,
    "lock": "806843c40d99028dc8319084e1ef34d2d2578702",
    "src_tree": "8972b041b5d9fd64bd75d3e8e4e299f639198f41"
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
    "digest": "68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7",
    "pinned_digest": "68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7",
    "tag": "gemma3:4b-it-q4_K_M"
  },
  "ollama": {
    "image_digest": "sha256:8079c3b9ed3c128e1eb2f5f59157f5ad895b7050eb8a9fcd4c06f496b282c3fd",
    "version": "0.40.21"
  },
  "os": "Windows 11 10.0.26300",
  "pagefile": "c:\\pagefile.sys 8192 16384",
  "ram_bytes": 16859447296,
  "settings": {
    "app_mode": "demo",
    "data_dir": "E:\\work\\Projects\\chatbot\\data",
    "decode_tokens_per_s": 8.8,
    "embedder_precision": "fp32",
    "extraction_cache": "on",
    "hw_profile": "default",
    "llama_arg_cache_ram": 0,
    "llm_backend": "mock",
    "llm_digest": "68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7",
    "llm_model": "gemma3:4b-it-q4_K_M",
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

## Módszer és korlátok

- A készlet az R1 benchmarkjainak **félretett fele** (a `split.json` szerint); a fejlesztői fél, amelyen a súlyokat és a küszöböt illesztettük, nincs a másolatban.
- **Nem azonos feltételű az R1-gyel.** A termék indexe (`labels_desc` dokumentumok) a magyar alternatív címkéket is tartalmazza; az R1 bench-indexe nem (azok voltak a szinonima-lekérdezések). Az R1-sorok ezért csak irányt mutatnak, nem azonos mérés.
- **Szivárgó lekérdezés.** Az a lekérdezés, amely szó szerint (Unicode-normalizálva, kis- és nagybetűtől függetlenül) egyezik az index valamely magyar vagy angol elsődleges vagy alternatív címkéjével, „szivárgó” jelölést kap és nem számít bele: a termék indexében a saját szövegét találná meg.
- **Nincs újrailleszés.** A fúziós súlyok, a `k` és a `tau_low` a telepített `Settings.rag` értékei; a mérés semmit nem választ és semmit nem ír vissza (STATUS Q25). Egyszerre egy változó változik: a lista-súlyok vagy a magyar szótövezés.
- A telepített értékek (BM25-hu / BM25-en / sűrű): foglalkozás 0,1 / 0,1 / 1; készség 0,5 / 0,5 / 1; k = 20; tau_low foglalkozás 0,856, készség 0,851.
- A magyar és az angol BM25-lista ugyanazt a lekérdezés-szöveget kapja, mint az R1-ben (nincs fordítás); a találati lista első 10 helye számít.
- Az MRR@10 átlag, nem arány: összeg és darabszám áll mellette, Wilson-intervalluma nincs (mint a T-41 jelentésében).
- A Q30 halmazokat egy szerző írta és címkézte; az intervallum széles.

## Foglalkozás

| változat | hit@1 | hit@3 | hit@5 | MRR@10 | hit@5 különbség a `weighted`-hez (pont) |
|---|---|---|---|---|---|
| `bm25_only`: a két BM25-lista, sűrű nélkül | 7/30 (23,3%) [11,8; 40,9] | 10/30 (33,3%) [19,2; 51,2] | 15/30 (50,0%) [33,2; 66,8] | 0,33 (Σ 9.76944, n = 30) | -43,3 |
| `dense_only`: csak a sűrű lista | 15/30 (50,0%) [33,2; 66,8] | 21/30 (70,0%) [52,1; 83,3] | 26/30 (86,7%) [70,3; 94,7] | 0,63 (Σ 18.9833, n = 30) | -6,7 |
| `rrf_1_1`: 1:1:1 súlyú RRF | 12/30 (40,0%) [24,6; 57,7] | 17/30 (56,7%) [39,2; 72,6] | 20/30 (66,7%) [48,8; 80,8] | 0,51 (Σ 15.2083, n = 30) | -26,7 |
| `weighted`: a telepített súlyok | 14/30 (46,7%) [30,2; 63,9] | 22/30 (73,3%) [55,6; 85,8] | 28/30 (93,3%) [78,7; 98,2] | 0,62 (Σ 18.6833, n = 30) | +0,0 |
| `stemming_off`: a telepített súlyok, magyar szótövezés nélkül | 16/30 (53,3%) [36,1; 69,8] | 21/30 (70,0%) [52,1; 83,3] | 26/30 (86,7%) [70,3; 94,7] | 0,64 (Σ 19.2429, n = 30) | -6,7 |
| R1 (bench-index, referenciagép, 180 lekérdezés): súlyozott, k=20 | 50,6% | az R1-ben nincs | 75,6% [68,9; 81,7] | 0,616 (MRR) | - |
| R1 (bench-index, referenciagép, 180 lekérdezés): csak sűrű | 54,4% | az R1-ben nincs | 73,9% | 0,633 (MRR) | - |
| R1 (bench-index, referenciagép, 180 lekérdezés): 1:1 RRF, k=60 | 38,9% | az R1-ben nincs | 61,7% | 0,495 (MRR) | - |
| R1 (bench-index, referenciagép, 180 lekérdezés): `bm25_hu` | 26,7% | az R1-ben nincs | 37,8% | 0,310 (MRR) | - |

cél: hit@3 ≥ 80% (1. fejezet); az R1 hit@5-alapvonala: 75,6% [68,9; 81,7] (STATUS Q48). A `weighted` hit@3: nem dönthető el (az intervallum átfedi a 80%-ot).

## Készség

| változat | hit@1 | hit@3 | hit@5 | MRR@10 | hit@5 különbség a `weighted`-hez (pont) |
|---|---|---|---|---|---|
| `bm25_only`: a két BM25-lista, sűrű nélkül | 12/50 (24,0%) [14,3; 37,4] | 20/50 (40,0%) [27,6; 53,8] | 22/50 (44,0%) [31,2; 57,7] | 0,33 (Σ 16.4762, n = 50) | -12,0 |
| `dense_only`: csak a sűrű lista | 13/50 (26,0%) [15,9; 39,6] | 22/50 (44,0%) [31,2; 57,7] | 25/50 (50,0%) [36,6; 63,4] | 0,38 (Σ 18.875, n = 50) | -6,0 |
| `rrf_1_1`: 1:1:1 súlyú RRF | 17/50 (34,0%) [22,4; 47,8] | 22/50 (44,0%) [31,2; 57,7] | 26/50 (52,0%) [38,5; 65,2] | 0,41 (Σ 20.2679, n = 50) | -4,0 |
| `weighted`: a telepített súlyok | 17/50 (34,0%) [22,4; 47,8] | 24/50 (48,0%) [34,8; 61,5] | 28/50 (56,0%) [42,3; 68,8] | 0,43 (Σ 21.5036, n = 50) | +0,0 |
| `stemming_off`: a telepített súlyok, magyar szótövezés nélkül | 15/50 (30,0%) [19,1; 43,8] | 24/50 (48,0%) [34,8; 61,5] | 28/50 (56,0%) [42,3; 68,8] | 0,42 (Σ 20.8845, n = 50) | +0,0 |
| R1 (bench-index, referenciagép, 100 lekérdezés): súlyozott, k=20 | 49,0% | az R1-ben nincs | 71,0% [62,0; 80,0] | 0,585 (MRR) | - |
| R1 (bench-index, referenciagép, 100 lekérdezés): csak sűrű | 49,0% | az R1-ben nincs | 69,0% | 0,572 (MRR) | - |
| R1 (bench-index, referenciagép, 100 lekérdezés): 1:1 RRF, k=60 | 42,0% | az R1-ben nincs | 64,0% | 0,519 (MRR) | - |
| R1 (bench-index, referenciagép, 100 lekérdezés): `bm25_hu` | 26,0% | az R1-ben nincs | 44,0% | 0,336 (MRR) | - |

## Halmazonként (`weighted`)

| fajta | halmaz | összes | szivárgó | számított | hit@1 | hit@5 |
|---|---|---|---|---|---|---|
| Foglalkozás | q_occ | 150 | 150 | 0 | nincs adat | nincs adat |
| Foglalkozás | q_occ_ad | 30 | 0 | 30 | 14/30 (46,7%) [30,2; 63,9] | 28/30 (93,3%) [78,7; 98,2] |
| Készség | q_skill_alt | 50 | 50 | 0 | nincs adat | nincs adat |
| Készség | q_skill_cv | 25 | 0 | 25 | 7/25 (28,0%) [14,3; 47,6] | 15/25 (60,0%) [40,7; 76,6] |
| Készség | q_skill_cv2 | 25 | 0 | 25 | 10/25 (40,0%) [23,4; 59,3] | 13/25 (52,0%) [33,5; 70,0] |

## Szivárgó lekérdezések

- q_occ: 150 db: occ001, occ003, occ005, occ006, occ008, occ010, occ011, occ012, occ017, occ019, occ020, occ021, occ023, occ024, occ025, occ026, occ027, occ028, occ030, occ032, occ035, occ037, occ038, occ046, occ048, occ050, occ051, occ053, occ058, occ059, occ060, occ061, occ062, occ065, occ068, occ074, occ077, occ081, occ082, occ087, occ091, occ094, occ095, occ097, occ098, occ099, occ103, occ106, occ108, occ109, occ110, occ111, occ112, occ115, occ116, occ117, occ118, occ119, occ122, occ127, occ130, occ133, occ134, occ138, occ140, occ141, occ145, occ146, occ147, occ149, occ151, occ154, occ155, occ157, occ158, occ159, occ160, occ162, occ163, occ170, occ171, occ172, occ173, occ174, occ175, occ177, occ178, occ180, occ182, occ187, occ188, occ189, occ190, occ196, occ197, occ198, occ201, occ202, occ203, occ206, occ209, occ210, occ214, occ215, occ216, occ217, occ218, occ224, occ227, occ229, occ230, occ231, occ232, occ233, occ235, occ236, occ237, occ238, occ239, occ240, occ241, occ243, occ245, occ250, occ253, occ254, occ255, occ257, occ261, occ262, occ263, occ264, occ266, occ267, occ269, occ271, occ272, occ278, occ279, occ281, occ283, occ284, occ288, occ289, occ290, occ291, occ292, occ294, occ296, occ300
- q_skill_alt: 50 db: ski006, ski008, ski009, ski010, ski012, ski014, ski016, ski018, ski020, ski024, ski025, ski027, ski029, ski030, ski032, ski033, ski034, ski035, ski036, ski037, ski043, ski044, ski046, ski052, ski053, ski058, ski059, ski060, ski062, ski063, ski066, ski068, ski069, ski070, ski071, ski073, ski075, ski078, ski082, ski083, ski087, ski088, ski091, ski092, ski093, ski094, ski095, ski096, ski097, ski099
