# Terheléses mérés (T-46)

**Készült:** 2026-12-15T22:27:24+00:00 · **Parancs:** `uv run poe loadtest-report`

A mért számok a futások fájljaiból vannak (`data/index/loadtest/<futás>/`); a becslés külön, BECSLÉS jelöléssel áll, és nem mérés. Percentilisek módszere: legközelebbi rang. A felhasználó gondolkodási és olvasási ideje nincs a mért időben: a kliens a kérdésekre azonnal válaszol, és csak a kiszolgáló dolgozik.

## Futások

| Futás | Háttér | Kérés | Párh. | Hibaarány | Átvitel (kérés/perc) | Kérésidő p50 / p95 / p99 (s) |
|---|---|---:|---:|---:|---:|---|
| T1-c1 | mock | 200 | 1 | 0,0% | 80,7 | 0,3 / 1,8 / 1,9 |
| T1-c2 | mock | 200 | 2 | 0,0% | 83,3 | 0,8 / 3,3 / 3,6 |
| T1-c4 | mock | 200 | 4 | 0,0% | 84,3 | 2,1 / 5,5 / 6,1 |
| T1-c8 | mock | 200 | 8 | 0,0% | 67,5 | 6,0 / 11,8 / 13,9 |
| T3 | valódi | 50 | 1 | 0,0% | 0,7 | 59,1 / 191,5 / 192,4 |
| T4 | valódi | 50 | 1 | 0,0% | 0,6 | 60,4 / 192,7 / 195,4 |
| T5-c2 | valódi | 20 | 2 | 0,0% | 0,7 | 138,0 / 279,3 / 353,5 |
| T5-c4 | valódi | 20 | 4 | 0,0% | 0,8 | 214,7 / 417,1 / 469,6 |
| T6 | valódi | 10 | 1 | 0,0% | 1,1 | 34,7 / 152,5 / 152,5 |
| T7 | valódi | 10 | 1 | 0,0% | 1,1 | 39,3 / 154,0 / 154,0 |

## Hardverprofil

```json
{
  "code": {
    "commit": "2ba2a49055d14c15bc17dc17641063626977b99d",
    "dirty": false,
    "lock": "806843c40d99028dc8319084e1ef34d2d2578702",
    "src_tree": "49fe96a1b3a222c03d1520516e8171a157e859d8"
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
    "digest": null,
    "pinned_digest": "68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7",
    "tag": "gemma3:4b-it-q4_K_M"
  },
  "ollama": {
    "image_digest": null,
    "version": null
  },
  "os": "Windows 11 10.0.26300",
  "pagefile": "c:\\pagefile.sys 8192 16384",
  "ram_bytes": 16859447296,
  "settings": {
    "app_mode": "normal",
    "data_dir": "E:\\work\\Projects\\chatbot\\data",
    "decode_tokens_per_s": 8.8,
    "embedder_precision": "fp32",
    "extraction_cache": "on",
    "hw_profile": "default",
    "llama_arg_cache_ram": 0,
    "llm_backend": "ollama",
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

Ez a T1-c1 futás profilja. A futások profil-hashe:
- T1-c1: `02cf9691344a`
- T1-c2: `02cf9691344a`
- T1-c4: `02cf9691344a`
- T1-c8: `02cf9691344a`
- T3: `04faaa656734`
  - eltérés a T1-c1-hoz képest: model.digest: None -> '68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7'
  - eltérés a T1-c1-hoz képest: ollama.image_digest: None -> 'sha256:8079c3b9ed3c128e1eb2f5f59157f5ad895b7050eb8a9fcd4c06f496b282c3fd'
  - eltérés a T1-c1-hoz képest: ollama.version: None -> '0.40.21'
- T4: `04faaa656734`
  - eltérés a T1-c1-hoz képest: model.digest: None -> '68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7'
  - eltérés a T1-c1-hoz képest: ollama.image_digest: None -> 'sha256:8079c3b9ed3c128e1eb2f5f59157f5ad895b7050eb8a9fcd4c06f496b282c3fd'
  - eltérés a T1-c1-hoz képest: ollama.version: None -> '0.40.21'
- T5-c2: `04faaa656734`
  - eltérés a T1-c1-hoz képest: model.digest: None -> '68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7'
  - eltérés a T1-c1-hoz képest: ollama.image_digest: None -> 'sha256:8079c3b9ed3c128e1eb2f5f59157f5ad895b7050eb8a9fcd4c06f496b282c3fd'
  - eltérés a T1-c1-hoz képest: ollama.version: None -> '0.40.21'
- T5-c4: `04faaa656734`
  - eltérés a T1-c1-hoz képest: model.digest: None -> '68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7'
  - eltérés a T1-c1-hoz képest: ollama.image_digest: None -> 'sha256:8079c3b9ed3c128e1eb2f5f59157f5ad895b7050eb8a9fcd4c06f496b282c3fd'
  - eltérés a T1-c1-hoz képest: ollama.version: None -> '0.40.21'
- T6: `04faaa656734`
  - eltérés a T1-c1-hoz képest: model.digest: None -> '68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7'
  - eltérés a T1-c1-hoz képest: ollama.image_digest: None -> 'sha256:8079c3b9ed3c128e1eb2f5f59157f5ad895b7050eb8a9fcd4c06f496b282c3fd'
  - eltérés a T1-c1-hoz képest: ollama.version: None -> '0.40.21'
- T7: `04faaa656734`
  - eltérés a T1-c1-hoz képest: model.digest: None -> '68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7'
  - eltérés a T1-c1-hoz képest: ollama.image_digest: None -> 'sha256:8079c3b9ed3c128e1eb2f5f59157f5ad895b7050eb8a9fcd4c06f496b282c3fd'
  - eltérés a T1-c1-hoz képest: ollama.version: None -> '0.40.21'
A kapcsolók (gyorsítótár, mmap) értékei a mátrix soraiban szándékosan eltérnek; minden más eltérés a futások összehasonlíthatóságát rontja.

## Futásonként

### T1-c1: Mock LLM, 200 kérés, párhuzamosság 1, 2, 4, 8

- Hardverprofil: `02cf9691344a` (a teljes profil a Hardverprofil szakaszban) · modell digest: `nincs adat`
- A stack beállítása (a /ready-ből és az Ollama-konténerből olvasva): extraction_cache=on, use_mmap=None
- A mérőkliens beállításai (nem a stacké): llm_model=gemma3:4b-it-q4_K_M, temperature=0.0, seed=42, num_ctx=4096, num_thread=4, ollama_num_parallel=1, llama_arg_cache_ram=0, use_mmap=None, extraction_cache=on, hw_profile=default
- Alap, amihez a számok mérve vannak: nincs: ez a keret LLM nélküli költsége (a becslés T_mock-ja)
- Kérések: 200, párhuzamosság: 1, mag: 1

```text
Kérések: 200, hibás: 0 (hibaarány: 0.0%)
Átviteli sebesség: 80.7 kérés/perc (148.6 mp alatt; csak a sikeres kérések, 0 sikertelen kimaradt)
A késleltetési percentilisek a sikeres kérésekből: a hibás és az időtúllépéses kérés a hibaarányban van, nem a percentilisekben.
5xx válaszok: 0; a modellszerver 5xx-ei: 0; javító hívások: 0; a kliens újrapróbálásai: 0
Percentilisek módszere: legközelebbi rang.
A felhasználó gondolkodási és olvasási ideje nincs a mért időben: a kliens a kérdésekre azonnal válaszol, és csak a kiszolgáló dolgozik.
Késleltetés útvonalanként és szakaszonként (ms; p50 / p95 / p99), az első hasznos tartalomig (ms):
  cv_match/confirm: ok 60, hiba 0, kihagyva 0; 225 / 238 / 260; első tartalom: n/a (nincs adat)
  cv_match/run: ok 60, hiba 0, kihagyva 0; 1490 / 1608 / 1713; első tartalom: 99 / 104 / 105
  cv_skills/run: ok 30, hiba 0, kihagyva 0; 532 / 1025 / 1054; első tartalom: 505 / 980 / 1013
  interview_prep/run: ok 20, hiba 0, kihagyva 0; 43 / 55 / 56; első tartalom: n/a (nincs adat)
  job_profile/run: ok 80, hiba 0, kihagyva 0; 216 / 386 / 498; első tartalom: 71 / 89 / 190
  out_of_scope/run: ok 10, hiba 0, kihagyva 0; 25 / 27 / 27; első tartalom: n/a (nincs adat)
Csomópontonkénti időarány: assess_candidate 89.9%, compose_answer 5.6%, resolve_occupation 2.7%, guard_input 1.4%, select_occupation 0.3%, plan 0.1%
Prefill aránya: n/a (mock); decode aránya: n/a (mock)
Sorban állás (queue_ms): 0 / 0 / 0
```

### T1-c2: Mock LLM, 200 kérés, párhuzamosság 1, 2, 4, 8

- Hardverprofil: `02cf9691344a` (a teljes profil a Hardverprofil szakaszban) · modell digest: `nincs adat`
- A stack beállítása (a /ready-ből és az Ollama-konténerből olvasva): extraction_cache=on, use_mmap=None
- A mérőkliens beállításai (nem a stacké): llm_model=gemma3:4b-it-q4_K_M, temperature=0.0, seed=42, num_ctx=4096, num_thread=4, ollama_num_parallel=1, llama_arg_cache_ram=0, use_mmap=None, extraction_cache=on, hw_profile=default
- Alap, amihez a számok mérve vannak: nincs: ez a keret LLM nélküli költsége (a becslés T_mock-ja)
- Kérések: 200, párhuzamosság: 2, mag: 1

```text
Kérések: 200, hibás: 0 (hibaarány: 0.0%)
Átviteli sebesség: 83.3 kérés/perc (144.0 mp alatt; csak a sikeres kérések, 0 sikertelen kimaradt)
A késleltetési percentilisek a sikeres kérésekből: a hibás és az időtúllépéses kérés a hibaarányban van, nem a percentilisekben.
5xx válaszok: 0; a modellszerver 5xx-ei: 0; javító hívások: 0; a kliens újrapróbálásai: 0
Percentilisek módszere: legközelebbi rang.
A felhasználó gondolkodási és olvasási ideje nincs a mért időben: a kliens a kérdésekre azonnal válaszol, és csak a kiszolgáló dolgozik.
Késleltetés útvonalanként és szakaszonként (ms; p50 / p95 / p99), az első hasznos tartalomig (ms):
  cv_match/confirm: ok 60, hiba 0, kihagyva 0; 470 / 574 / 624; első tartalom: n/a (nincs adat)
  cv_match/run: ok 60, hiba 0, kihagyva 0; 2239 / 3043 / 3152; első tartalom: 190 / 342 / 382
  cv_skills/run: ok 30, hiba 0, kihagyva 0; 1363 / 2595 / 2605; első tartalom: 1273 / 2265 / 2473
  interview_prep/run: ok 20, hiba 0, kihagyva 0; 231 / 460 / 517; első tartalom: n/a (nincs adat)
  job_profile/run: ok 80, hiba 0, kihagyva 0; 541 / 934 / 1074; első tartalom: 149 / 353 / 383
  out_of_scope/run: ok 10, hiba 0, kihagyva 0; 63 / 512 / 512; első tartalom: n/a (nincs adat)
Csomópontonkénti időarány: assess_candidate 90.8%, compose_answer 4.2%, resolve_occupation 3.5%, guard_input 1.1%, select_occupation 0.3%, plan 0.1%
Prefill aránya: n/a (mock); decode aránya: n/a (mock)
Sorban állás (queue_ms): 0 / 0 / 0
```

### T1-c4: Mock LLM, 200 kérés, párhuzamosság 1, 2, 4, 8

- Hardverprofil: `02cf9691344a` (a teljes profil a Hardverprofil szakaszban) · modell digest: `nincs adat`
- A stack beállítása (a /ready-ből és az Ollama-konténerből olvasva): extraction_cache=on, use_mmap=None
- A mérőkliens beállításai (nem a stacké): llm_model=gemma3:4b-it-q4_K_M, temperature=0.0, seed=42, num_ctx=4096, num_thread=4, ollama_num_parallel=1, llama_arg_cache_ram=0, use_mmap=None, extraction_cache=on, hw_profile=default
- Alap, amihez a számok mérve vannak: nincs: ez a keret LLM nélküli költsége (a becslés T_mock-ja)
- Kérések: 200, párhuzamosság: 4, mag: 1

```text
Kérések: 200, hibás: 0 (hibaarány: 0.0%)
Átviteli sebesség: 84.3 kérés/perc (142.3 mp alatt; csak a sikeres kérések, 0 sikertelen kimaradt)
A késleltetési percentilisek a sikeres kérésekből: a hibás és az időtúllépéses kérés a hibaarányban van, nem a percentilisekben.
5xx válaszok: 0; a modellszerver 5xx-ei: 0; javító hívások: 0; a kliens újrapróbálásai: 0
Percentilisek módszere: legközelebbi rang.
A felhasználó gondolkodási és olvasási ideje nincs a mért időben: a kliens a kérdésekre azonnal válaszol, és csak a kiszolgáló dolgozik.
Késleltetés útvonalanként és szakaszonként (ms; p50 / p95 / p99), az első hasznos tartalomig (ms):
  cv_match/confirm: ok 60, hiba 0, kihagyva 0; 641 / 947 / 1084; első tartalom: n/a (nincs adat)
  cv_match/run: ok 60, hiba 0, kihagyva 0; 3906 / 4959 / 5651; első tartalom: 396 / 1242 / 1323
  cv_skills/run: ok 30, hiba 0, kihagyva 0; 2613 / 5194 / 5576; első tartalom: 2188 / 3865 / 4784
  interview_prep/run: ok 20, hiba 0, kihagyva 0; 891 / 2346 / 4032; első tartalom: n/a (nincs adat)
  job_profile/run: ok 80, hiba 0, kihagyva 0; 1235 / 3945 / 4741; első tartalom: 305 / 953 / 1399
  out_of_scope/run: ok 10, hiba 0, kihagyva 0; 599 / 1392 / 1392; első tartalom: n/a (nincs adat)
Csomópontonkénti időarány: assess_candidate 91.4%, resolve_occupation 4.2%, compose_answer 3.2%, guard_input 0.8%, select_occupation 0.4%, plan 0.1%
Prefill aránya: n/a (mock); decode aránya: n/a (mock)
Sorban állás (queue_ms): 0 / 0 / 0
```

### T1-c8: Mock LLM, 200 kérés, párhuzamosság 1, 2, 4, 8

- Hardverprofil: `02cf9691344a` (a teljes profil a Hardverprofil szakaszban) · modell digest: `nincs adat`
- A stack beállítása (a /ready-ből és az Ollama-konténerből olvasva): extraction_cache=on, use_mmap=None
- A mérőkliens beállításai (nem a stacké): llm_model=gemma3:4b-it-q4_K_M, temperature=0.0, seed=42, num_ctx=4096, num_thread=4, ollama_num_parallel=1, llama_arg_cache_ram=0, use_mmap=None, extraction_cache=on, hw_profile=default
- Alap, amihez a számok mérve vannak: nincs: ez a keret LLM nélküli költsége (a becslés T_mock-ja)
- Kérések: 200, párhuzamosság: 8, mag: 1

```text
Kérések: 200, hibás: 0 (hibaarány: 0.0%)
Átviteli sebesség: 67.5 kérés/perc (177.7 mp alatt; csak a sikeres kérések, 0 sikertelen kimaradt)
A késleltetési percentilisek a sikeres kérésekből: a hibás és az időtúllépéses kérés a hibaarányban van, nem a percentilisekben.
5xx válaszok: 0; a modellszerver 5xx-ei: 0; javító hívások: 0; a kliens újrapróbálásai: 0
Percentilisek módszere: legközelebbi rang.
A felhasználó gondolkodási és olvasási ideje nincs a mért időben: a kliens a kérdésekre azonnal válaszol, és csak a kiszolgáló dolgozik.
Késleltetés útvonalanként és szakaszonként (ms; p50 / p95 / p99), az első hasznos tartalomig (ms):
  cv_match/confirm: ok 60, hiba 0, kihagyva 0; 903 / 2024 / 2277; első tartalom: n/a (nincs adat)
  cv_match/run: ok 60, hiba 0, kihagyva 0; 7070 / 11686 / 12001; első tartalom: 1059 / 3207 / 4672
  cv_skills/run: ok 30, hiba 0, kihagyva 0; 5489 / 8190 / 8907; első tartalom: 3427 / 5551 / 5960
  interview_prep/run: ok 20, hiba 0, kihagyva 0; 4307 / 8588 / 11444; első tartalom: n/a (nincs adat)
  job_profile/run: ok 80, hiba 0, kihagyva 0; 5714 / 9535 / 12739; első tartalom: 1062 / 3164 / 4497
  out_of_scope/run: ok 10, hiba 0, kihagyva 0; 3740 / 6218 / 6218; első tartalom: n/a (nincs adat)
Csomópontonkénti időarány: assess_candidate 91.5%, resolve_occupation 4.8%, compose_answer 2.6%, guard_input 0.7%, select_occupation 0.4%, plan 0.1%
Prefill aránya: n/a (mock); decode aránya: n/a (mock)
Sorban állás (queue_ms): 0 / 0 / 0
```

### T3: Valódi LLM, kinyerési gyorsítótár nélkül, 50 kérés, 1

- Hardverprofil: `04faaa656734` (a teljes profil a Hardverprofil szakaszban) · modell digest: `68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7`
- A stack beállítása (a /ready-ből és az Ollama-konténerből olvasva): extraction_cache=off, use_mmap=False, llama_arg_cache_ram=0
- A mérőkliens beállításai (nem a stacké): llm_model=gemma3:4b-it-q4_K_M, temperature=0.0, seed=42, num_ctx=4096, num_thread=4, ollama_num_parallel=1, llama_arg_cache_ram=0, use_mmap=None, extraction_cache=on, hw_profile=default
- Alap, amihez a számok mérve vannak: a kalibrációs becslés
- Kérések: 50, párhuzamosság: 1, mag: 1

```text
Kérések: 50, hibás: 0 (hibaarány: 0.0%)
Átviteli sebesség: 0.7 kérés/perc (4279.9 mp alatt; csak a sikeres kérések, 0 sikertelen kimaradt)
A késleltetési percentilisek a sikeres kérésekből: a hibás és az időtúllépéses kérés a hibaarányban van, nem a percentilisekben.
5xx válaszok: 0; a modellszerver 5xx-ei: 0; javító hívások: 0; a kliens újrapróbálásai: 0
Percentilisek módszere: legközelebbi rang.
A felhasználó gondolkodási és olvasási ideje nincs a mért időben: a kliens a kérdésekre azonnal válaszol, és csak a kiszolgáló dolgozik.
Késleltetés útvonalanként és szakaszonként (ms; p50 / p95 / p99), az első hasznos tartalomig (ms):
  cv_match/confirm: ok 15, hiba 0, kihagyva 0; 225 / 257 / 257; első tartalom: n/a (nincs adat)
  cv_match/run: ok 15, hiba 0, kihagyva 0; 183171 / 192221 / 192221; első tartalom: 16665 / 17562 / 17562
  cv_skills/run: ok 8, hiba 0, kihagyva 0; 62103 / 128500 / 128500; első tartalom: 62068 / 128420 / 128420
  interview_prep/run: ok 5, hiba 0, kihagyva 0; 14282 / 17511 / 17511; első tartalom: n/a (nincs adat)
  job_profile/run: ok 20, hiba 0, kihagyva 0; 47763 / 62520 / 62615; első tartalom: 16328 / 21034 / 21326
  out_of_scope/run: ok 2, hiba 0, kihagyva 0; 12359 / 16473 / 16473; első tartalom: n/a (nincs adat)
Csomópontonkénti időarány: assess_candidate 78.6%, plan 11.6%, compose_answer 9.7%, resolve_occupation 0.0%, guard_input 0.0%, select_occupation 0.0%
Prefill aránya: 41.1%; decode aránya: 58.9%
Sorban állás (queue_ms): 0 / 180935 / 182336
```

**Becslés és mérés útvonalanként** (a becslés BECSLÉS: a `calibration.json` és a T1 mock-futás számából, nem mérés)

| Útvonal | Hívás/kérés | Becslés (s) | Mérés, átlag (s) | Eltérés |
|---|---:|---:|---:|---:|
| cv_match | 4,0 | 198,2 | 172,0 | 15,3% |
| cv_skills | 2,1 | 88,0 | 69,8 | 26,0% |
| interview_prep | 1,0 | 18,8 | 15,1 | 24,6% |
| job_profile | 2,0 | 58,4 | 49,8 | 17,4% |
| out_of_scope | 1,0 | 17,6 | 14,4 | 21,9% |

A beágyazás ideje a T_mock-ban benne van (a mock-futás valódi keresést használ), ezért a képlet beágyazási tagja 0. Az eltérés a becslés a mérés arányában.

### T4: Valódi LLM, gyorsítótárral, 50 kérés, 1

- Hardverprofil: `04faaa656734` (a teljes profil a Hardverprofil szakaszban) · modell digest: `68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7`
- A stack beállítása (a /ready-ből és az Ollama-konténerből olvasva): extraction_cache=on, use_mmap=False, llama_arg_cache_ram=0
- A mérőkliens beállításai (nem a stacké): llm_model=gemma3:4b-it-q4_K_M, temperature=0.0, seed=42, num_ctx=4096, num_thread=4, ollama_num_parallel=1, llama_arg_cache_ram=0, use_mmap=None, extraction_cache=on, hw_profile=default
- Alap, amihez a számok mérve vannak: T3 (ugyanazok a kérések, azonos hardverprofil, a sor beállításai)
- Kérések: 50, párhuzamosság: 1, mag: 1

```text
Kérések: 50, hibás: 0 (hibaarány: 0.0%)
Átviteli sebesség: 0.6 kérés/perc (4876.4 mp alatt; csak a sikeres kérések, 0 sikertelen kimaradt)
A késleltetési percentilisek a sikeres kérésekből: a hibás és az időtúllépéses kérés a hibaarányban van, nem a percentilisekben.
5xx válaszok: 0; a modellszerver 5xx-ei: 0; javító hívások: 0; a kliens újrapróbálásai: 0
Percentilisek módszere: legközelebbi rang.
A felhasználó gondolkodási és olvasási ideje nincs a mért időben: a kliens a kérdésekre azonnal válaszol, és csak a kiszolgáló dolgozik.
Késleltetés útvonalanként és szakaszonként (ms; p50 / p95 / p99), az első hasznos tartalomig (ms):
  cv_match/confirm: ok 15, hiba 0, kihagyva 0; 253 / 271 / 271; első tartalom: n/a (nincs adat)
  cv_match/run: ok 15, hiba 0, kihagyva 0; 191356 / 195199 / 195199; első tartalom: 17284 / 17487 / 17487
  cv_skills/run: ok 8, hiba 0, kihagyva 0; 80457 / 164746 / 164746; első tartalom: 80418 / 164687 / 164687
  interview_prep/run: ok 5, hiba 0, kihagyva 0; 17553 / 17789 / 17789; első tartalom: n/a (nincs adat)
  job_profile/run: ok 20, hiba 0, kihagyva 0; 56120 / 62421 / 62686; első tartalom: 19649 / 20917 / 21427
  out_of_scope/run: ok 2, hiba 0, kihagyva 0; 16193 / 16604 / 16604; első tartalom: n/a (nincs adat)
Csomópontonkénti időarány: assess_candidate 78.5%, plan 11.9%, compose_answer 9.6%, resolve_occupation 0.0%, guard_input 0.0%, select_occupation 0.0%
Prefill aránya: 42.5%; decode aránya: 57.5%
Sorban állás (queue_ms): 0 / 182569 / 189461
```

**Becslés és mérés útvonalanként** (a becslés BECSLÉS: a `calibration.json` és a T1 mock-futás számából, nem mérés)

| Útvonal | Hívás/kérés | Becslés (s) | Mérés, átlag (s) | Eltérés |
|---|---:|---:|---:|---:|
| cv_match | 4,0 | 198,2 | 191,8 | 3,3% |
| cv_skills | 2,1 | 88,0 | 88,7 | -0,8% |
| interview_prep | 1,0 | 18,8 | 17,5 | 7,2% |
| job_profile | 2,0 | 58,4 | 56,0 | 4,4% |
| out_of_scope | 1,0 | 17,6 | 16,4 | 7,2% |

A beágyazás ideje a T_mock-ban benne van (a mock-futás valódi keresést használ), ezért a képlet beágyazási tagja 0. Az eltérés a becslés a mérés arányában.

### T5-c2: Valódi LLM, gyorsítótárral, 2 x 20 kérés, párhuzamosság 2 és 4

- Hardverprofil: `04faaa656734` (a teljes profil a Hardverprofil szakaszban) · modell digest: `68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7`
- A stack beállítása (a /ready-ből és az Ollama-konténerből olvasva): extraction_cache=on, use_mmap=False, llama_arg_cache_ram=0
- A mérőkliens beállításai (nem a stacké): llm_model=gemma3:4b-it-q4_K_M, temperature=0.0, seed=42, num_ctx=4096, num_thread=4, ollama_num_parallel=1, llama_arg_cache_ram=0, use_mmap=None, extraction_cache=on, hw_profile=default
- Alap, amihez a számok mérve vannak: T4 (más kérések: csak az átvitel és a kérésidő vethető össze)
- Kérések: 20, párhuzamosság: 2, mag: 1

```text
Kérések: 20, hibás: 0 (hibaarány: 0.0%)
Átviteli sebesség: 0.7 kérés/perc (1662.2 mp alatt; csak a sikeres kérések, 0 sikertelen kimaradt)
A késleltetési percentilisek a sikeres kérésekből: a hibás és az időtúllépéses kérés a hibaarányban van, nem a percentilisekben.
5xx válaszok: 0; a modellszerver 5xx-ei: 0; javító hívások: 0; a kliens újrapróbálásai: 0
Percentilisek módszere: legközelebbi rang.
A felhasználó gondolkodási és olvasási ideje nincs a mért időben: a kliens a kérdésekre azonnal válaszol, és csak a kiszolgáló dolgozik.
Késleltetés útvonalanként és szakaszonként (ms; p50 / p95 / p99), az első hasznos tartalomig (ms):
  cv_match/confirm: ok 6, hiba 0, kihagyva 0; 369 / 613 / 613; első tartalom: n/a (nincs adat)
  cv_match/run: ok 6, hiba 0, kihagyva 0; 239432 / 353283 / 353283; első tartalom: 33788 / 62330 / 62330
  cv_skills/run: ok 3, hiba 0, kihagyva 0; 114837 / 279266 / 279266; első tartalom: 114785 / 279206 / 279206
  interview_prep/run: ok 2, hiba 0, kihagyva 0; 151687 / 190278 / 190278; első tartalom: n/a (nincs adat)
  job_profile/run: ok 8, hiba 0, kihagyva 0; 66841 / 187974 / 187974; első tartalom: 19924 / 146373 / 146373
  out_of_scope/run: ok 1, hiba 0, kihagyva 0; 31878 / 31878 / 31878; első tartalom: n/a (nincs adat)
Csomópontonkénti időarány: assess_candidate 67.2%, plan 24.1%, compose_answer 8.6%, resolve_occupation 0.0%, guard_input 0.0%, select_occupation 0.0%
Prefill aránya: 41.3%; decode aránya: 58.7%
Sorban állás (queue_ms): 82869 / 303855 / 697765
```

**Becslés és mérés útvonalanként** (a becslés BECSLÉS: a `calibration.json` és a T1 mock-futás számából, nem mérés)

| Útvonal | Hívás/kérés | Becslés (s) | Mérés, átlag (s) | Eltérés |
|---|---:|---:|---:|---:|
| cv_match | 4,0 | 197,9 | 248,2 | -20,3% |
| cv_skills | 2,0 | 78,1 | 157,3 | -50,4% |
| interview_prep | 1,0 | 18,8 | 171,0 | -89,0% |
| job_profile | 2,0 | 55,2 | 88,3 | -37,5% |
| out_of_scope | 1,0 | 17,7 | 31,9 | -44,6% |

A beágyazás ideje a T_mock-ban benne van (a mock-futás valódi keresést használ), ezért a képlet beágyazási tagja 0. Az eltérés a becslés a mérés arányában.

### T5-c4: Valódi LLM, gyorsítótárral, 2 x 20 kérés, párhuzamosság 2 és 4

- Hardverprofil: `04faaa656734` (a teljes profil a Hardverprofil szakaszban) · modell digest: `68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7`
- A stack beállítása (a /ready-ből és az Ollama-konténerből olvasva): extraction_cache=on, use_mmap=False, llama_arg_cache_ram=0
- A mérőkliens beállításai (nem a stacké): llm_model=gemma3:4b-it-q4_K_M, temperature=0.0, seed=42, num_ctx=4096, num_thread=4, ollama_num_parallel=1, llama_arg_cache_ram=0, use_mmap=None, extraction_cache=on, hw_profile=default
- Alap, amihez a számok mérve vannak: T4 (más kérések: csak az átvitel és a kérésidő vethető össze)
- Kérések: 20, párhuzamosság: 4, mag: 1

```text
Kérések: 20, hibás: 0 (hibaarány: 0.0%)
Átviteli sebesség: 0.8 kérés/perc (1428.6 mp alatt; csak a sikeres kérések, 0 sikertelen kimaradt)
A késleltetési percentilisek a sikeres kérésekből: a hibás és az időtúllépéses kérés a hibaarányban van, nem a percentilisekben.
5xx válaszok: 0; a modellszerver 5xx-ei: 0; javító hívások: 0; a kliens újrapróbálásai: 0
Percentilisek módszere: legközelebbi rang.
A felhasználó gondolkodási és olvasási ideje nincs a mért időben: a kliens a kérdésekre azonnal válaszol, és csak a kiszolgáló dolgozik.
Késleltetés útvonalanként és szakaszonként (ms; p50 / p95 / p99), az első hasznos tartalomig (ms):
  cv_match/confirm: ok 6, hiba 0, kihagyva 0; 336 / 365 / 365; első tartalom: n/a (nincs adat)
  cv_match/run: ok 6, hiba 0, kihagyva 0; 258479 / 469407 / 469407; első tartalom: 51270 / 285022 / 285022
  cv_skills/run: ok 3, hiba 0, kihagyva 0; 378351 / 417095 / 417095; első tartalom: 378294 / 417032 / 417032
  interview_prep/run: ok 2, hiba 0, kihagyva 0; 38325 / 188113 / 188113; első tartalom: n/a (nincs adat)
  job_profile/run: ok 8, hiba 0, kihagyva 0; 103523 / 381142 / 381142; első tartalom: 26331 / 195470 / 195470
  out_of_scope/run: ok 1, hiba 0, kihagyva 0; 25281 / 25281 / 25281; első tartalom: n/a (nincs adat)
Csomópontonkénti időarány: assess_candidate 59.7%, plan 28.2%, compose_answer 12.1%, resolve_occupation 0.0%, guard_input 0.0%, select_occupation 0.0%
Prefill aránya: 37.9%; decode aránya: 62.1%
Sorban állás (queue_ms): 174078 / 681071 / 773591
```

**Becslés és mérés útvonalanként** (a becslés BECSLÉS: a `calibration.json` és a T1 mock-futás számából, nem mérés)

| Útvonal | Hívás/kérés | Becslés (s) | Mérés, átlag (s) | Eltérés |
|---|---:|---:|---:|---:|
| cv_match | 4,0 | 194,4 | 326,8 | -40,5% |
| cv_skills | 2,0 | 78,0 | 303,7 | -74,3% |
| interview_prep | 1,0 | 18,8 | 113,2 | -83,4% |
| job_profile | 2,0 | 56,9 | 167,1 | -66,0% |
| out_of_scope | 1,0 | 17,7 | 25,3 | -30,1% |

A beágyazás ideje a T_mock-ban benne van (a mock-futás valódi keresést használ), ezért a képlet beágyazási tagja 0. Az eltérés a becslés a mérés arányában.

### T6: Valódi LLM, LLAMA_ARG_CACHE_RAM=1024, 10 kérés, 1 (a T3 ugyanazon 10 kérése)

- Hardverprofil: `04faaa656734` (a teljes profil a Hardverprofil szakaszban) · modell digest: `68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7`
- A stack beállítása (a /ready-ből és az Ollama-konténerből olvasva): extraction_cache=off, use_mmap=False, llama_arg_cache_ram=1024
- A mérőkliens beállításai (nem a stacké): llm_model=gemma3:4b-it-q4_K_M, temperature=0.0, seed=42, num_ctx=4096, num_thread=4, ollama_num_parallel=1, llama_arg_cache_ram=0, use_mmap=None, extraction_cache=on, hw_profile=default
- Alap, amihez a számok mérve vannak: T3 (ugyanazok a kérések, azonos hardverprofil, a sor beállításai)
- Kérések: 10, párhuzamosság: 1, mag: 1

```text
Kérések: 10, hibás: 0 (hibaarány: 0.0%)
Átviteli sebesség: 1.1 kérés/perc (524.4 mp alatt; csak a sikeres kérések, 0 sikertelen kimaradt)
A késleltetési percentilisek a sikeres kérésekből: a hibás és az időtúllépéses kérés a hibaarányban van, nem a percentilisekben.
5xx válaszok: 0; a modellszerver 5xx-ei: 0; javító hívások: 0; a kliens újrapróbálásai: 0
Percentilisek módszere: legközelebbi rang.
A felhasználó gondolkodási és olvasási ideje nincs a mért időben: a kliens a kérdésekre azonnal válaszol, és csak a kiszolgáló dolgozik.
Késleltetés útvonalanként és szakaszonként (ms; p50 / p95 / p99), az első hasznos tartalomig (ms):
  cv_match/confirm: ok 2, hiba 0, kihagyva 0; 219 / 243 / 243; első tartalom: n/a (nincs adat)
  cv_match/run: ok 2, hiba 0, kihagyva 0; 130102 / 152261 / 152261; első tartalom: 5037 / 12413 / 12413
  interview_prep/run: ok 2, hiba 0, kihagyva 0; 12225 / 12837 / 12837; első tartalom: n/a (nincs adat)
  job_profile/run: ok 5, hiba 0, kihagyva 0; 39261 / 46419 / 46419; első tartalom: 13948 / 14934 / 14934
  out_of_scope/run: ok 1, hiba 0, kihagyva 0; 11451 / 11451 / 11451; első tartalom: n/a (nincs adat)
Csomópontonkénti időarány: assess_candidate 67.6%, compose_answer 16.6%, plan 15.7%, resolve_occupation 0.1%, guard_input 0.0%, select_occupation 0.0%
Prefill aránya: 37.9%; decode aránya: 62.1%
Sorban állás (queue_ms): 0 / 143030 / 143030
```

**Becslés és mérés útvonalanként** (a becslés BECSLÉS: a `calibration.json` és a T1 mock-futás számából, nem mérés)

| Útvonal | Hívás/kérés | Becslés (s) | Mérés, átlag (s) | Eltérés |
|---|---:|---:|---:|---:|
| cv_match | 4,0 | 200,2 | 141,4 | 41,5% |
| interview_prep | 1,0 | 18,7 | 12,5 | 49,6% |
| job_profile | 2,0 | 60,0 | 39,6 | 51,5% |
| out_of_scope | 1,0 | 17,7 | 11,5 | 54,4% |

A beágyazás ideje a T_mock-ban benne van (a mock-futás valódi keresést használ), ezért a képlet beágyazási tagja 0. Az eltérés a becslés a mérés arányában.

### T7: Valódi LLM, use_mmap: true, 10 kérés, 1 (ugyanazon a 10 kérésen)

- Hardverprofil: `04faaa656734` (a teljes profil a Hardverprofil szakaszban) · modell digest: `68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7`
- A stack beállítása (a /ready-ből és az Ollama-konténerből olvasva): extraction_cache=off, use_mmap=True, llama_arg_cache_ram=0
- A mérőkliens beállításai (nem a stacké): llm_model=gemma3:4b-it-q4_K_M, temperature=0.0, seed=42, num_ctx=4096, num_thread=4, ollama_num_parallel=1, llama_arg_cache_ram=0, use_mmap=None, extraction_cache=on, hw_profile=default
- Alap, amihez a számok mérve vannak: T3 (ugyanazok a kérések, azonos hardverprofil, a sor beállításai)
- Kérések: 10, párhuzamosság: 1, mag: 1

```text
Kérések: 10, hibás: 0 (hibaarány: 0.0%)
Átviteli sebesség: 1.1 kérés/perc (564.5 mp alatt; csak a sikeres kérések, 0 sikertelen kimaradt)
A késleltetési percentilisek a sikeres kérésekből: a hibás és az időtúllépéses kérés a hibaarányban van, nem a percentilisekben.
5xx válaszok: 0; a modellszerver 5xx-ei: 0; javító hívások: 0; a kliens újrapróbálásai: 0
Percentilisek módszere: legközelebbi rang.
A felhasználó gondolkodási és olvasási ideje nincs a mért időben: a kliens a kérdésekre azonnal válaszol, és csak a kiszolgáló dolgozik.
Késleltetés útvonalanként és szakaszonként (ms; p50 / p95 / p99), az első hasznos tartalomig (ms):
  cv_match/confirm: ok 2, hiba 0, kihagyva 0; 238 / 246 / 246; első tartalom: n/a (nincs adat)
  cv_match/run: ok 2, hiba 0, kihagyva 0; 152504 / 153776 / 153776; első tartalom: 12833 / 13158 / 13158
  interview_prep/run: ok 2, hiba 0, kihagyva 0; 13041 / 13066 / 13066; első tartalom: n/a (nincs adat)
  job_profile/run: ok 5, hiba 0, kihagyva 0; 44262 / 46654 / 46654; első tartalom: 14555 / 15236 / 15236
  out_of_scope/run: ok 1, hiba 0, kihagyva 0; 11505 / 11505 / 11505; első tartalom: n/a (nincs adat)
Csomópontonkénti időarány: assess_candidate 67.5%, compose_answer 16.5%, plan 15.8%, resolve_occupation 0.1%, guard_input 0.0%, select_occupation 0.0%
Prefill aránya: 43.3%; decode aránya: 56.7%
Sorban állás (queue_ms): 0 / 146518 / 146518
```

**Becslés és mérés útvonalanként** (a becslés BECSLÉS: a `calibration.json` és a T1 mock-futás számából, nem mérés)

| Útvonal | Hívás/kérés | Becslés (s) | Mérés, átlag (s) | Eltérés |
|---|---:|---:|---:|---:|
| cv_match | 4,0 | 198,3 | 153,4 | 29,3% |
| interview_prep | 1,0 | 18,7 | 13,1 | 43,6% |
| job_profile | 2,0 | 58,9 | 42,7 | 38,2% |
| out_of_scope | 1,0 | 17,7 | 11,5 | 53,6% |

A beágyazás ideje a T_mock-ban benne van (a mock-futás valódi keresést használ), ezért a képlet beágyazási tagja 0. Az eltérés a becslés a mérés arányában.

## Szűk keresztmetszet

Szűk keresztmetszet: a modell decode (a tokenek előállítása).
- bizonyíték (T3): a modell számolása a kérések idejének 99,2%-a
- prefill aránya 41,1%, decode aránya 58,9%
- a legnagyobb csomópont: assess_candidate (78,6%)
- sorban állás (queue_ms p50 / p95 / p99): 0 / 180935 / 182336
- átvitel párhuzamosságnál (T5-c2): 0,7 kérés/perc a T4 0,6 kérés/percéhez képest (117,4%)
- átvitel párhuzamosságnál (T5-c4): 0,8 kérés/perc a T4 0,6 kérés/percéhez képest (136,5%)

## Optimalizációk: várt és mért hatás

| Optimalizáció | Várt hatás | Mért hatás |
|---|---|---|
| O1 kinyerési gyorsítótár | 179 s -> 38 s a keverék átlagára (képlet) | T3 -> T4: 84,8 s -> 96,5 s (-13,9% csökkenés) |
| O2 prompt-előtag gyorsítótár | a közös előtag prefillje 47%-kal rövidebb (L2) | T3 első 10 -> T6: kérésidő 72,1 s -> 51,8 s (28,2% csökkenés); prefill kérésenként 33,8 s -> 19,4 s (42,6% csökkenés) |
| O5 párhuzamos dekódolás | +16% átvitel, de minden kérés lassabb | mérve, elvetve (L2): +16% átvitel, de minden kérés lassabb; ebben a mátrixban nem fut újra. |

A T3, a T6 és a T7 hidegen indul (az Ollama-konténer előtte újraindul, T-47): mindhárom első kérése a modell betöltését is fizeti, így a 10 kérés azonos feltételű.

## Memória

| Futás | Pillanatkép | Konténer, csúcs (GiB) | Windows szabad, min (GB) | Commit, max |
|---|---:|---|---:|---:|
| T3 | 55 | chatbot-api-1 1,09, chatbot-ollama-1 3,59, chatbot-qdrant-1 0,12 | 3,86 | 67,9% |
| T4 | 57 | chatbot-api-1 1,12, chatbot-ollama-1 3,55, chatbot-qdrant-1 0,11 | 3,68 | 67,1% |
| T5-c2 | 20 | chatbot-api-1 1,11, chatbot-ollama-1 3,46, chatbot-qdrant-1 0,10 | 3,78 | 66,7% |
| T5-c4 | 15 | chatbot-api-1 1,11, chatbot-ollama-1 3,44, chatbot-qdrant-1 0,10 | 4,46 | 66,7% |
| T6 | 9 | chatbot-api-1 1,08, chatbot-ollama-1 3,98, chatbot-qdrant-1 0,09 | 3,90 | 66,8% |
| T7 | 9 | chatbot-api-1 0,97, chatbot-ollama-1 3,24, chatbot-qdrant-1 0,08 | 3,81 | 66,8% |

**A 6 GB-os VM memóriája a terhelés alatt (T4 és T5, DESIGN 12.2):** Nem fér el: a VM cserehelyet használ. 1. lépés: `use_mmap: true` (STATUS Q76), majd új mérés.

## A két kapcsoló

A két kapcsoló (ADR-012, STATUS Q88; a szabály előre rögzített, mérés után nem változik):
- O2 prompt-gyorsítótár: LLAMA_ARG_CACHE_RAM=1024: átáll; teljesült: a kérések átlagos ideje legalább 15%-kal csökken (72,1 s -> 51,8 s, csökkenés 28,2%); teljesült: a Windows szabad memóriája 1,5 GB felett marad (3,90 GB); teljesült: a commit 90% alatt marad (66,8%)
- use_mmap: use_mmap: true: marad; teljesült: a decode legfeljebb 5%-kal lassul (8,7 -> 10,4 token/s, lassulás -20,6%); nem teljesült: a konténer memóriája legalább 1 GB-tal kisebb (3,59 -> 3,24 GB, különbség 0,35 GB)
Ez javaslat: a kód a konfigurációt nem módosítja. A váltást a vezénylő hagyja jóvá, és külön kártya vagy ADR-módosítás végzi.

---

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
