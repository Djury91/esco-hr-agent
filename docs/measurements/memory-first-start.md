# Az első teljes indítás memóriája (T-29, AC-9, AC-10)

**Mérve:** 2026-12-15T17:36:26+00:00 · **Parancs:** `uv run poe measure-memory` · **Terhelés:** lefutott

## Hardverprofil

```json
{
  "code": {
    "commit": "f262e85fdd1969166e5dfd52a2a7f2825bdfa146",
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

## VM és Windows

| Pillanatkép | VM összes (GiB) | VM használt (GiB) | VM elérhető (GiB) | Cserehely (GiB) | Windows szabad (GB) | Commit |
|---|---:|---:|---:|---:|---:|---:|
| indítás után | 5.79 | 4.94 | 0.63 | 0.27 | 3.76 | 65.2% |
| terhelés alatt 1 | 5.79 | 5.10 | 0.46 | 0.27 | 3.76 | 65.2% |
| terhelés alatt 2 | 5.79 | 5.07 | 0.50 | 0.29 | 3.77 | 65.2% |
| terhelés alatt 3 | 5.79 | 5.12 | 0.44 | 0.33 | 3.78 | 65.1% |
| terhelés után | 5.79 | 5.14 | 0.43 | 0.33 | 3.77 | 65.1% |

## Konténerenkénti memória

**indítás után**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.05 | 5.79 | nem |
| chatbot-api-1 | 0.90 | 5.79 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-qdrant-1 | 0.13 | 5.79 | nem |
| chatbot-ollama-1 | 3.47 | 5.79 | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

**terhelés alatt 1**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.05 | 5.79 | nem |
| chatbot-api-1 | 0.90 | 5.79 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-qdrant-1 | 0.12 | 5.79 | nem |
| chatbot-ollama-1 | 3.63 | 5.79 | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

**terhelés alatt 2**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.05 | 5.79 | nem |
| chatbot-api-1 | 0.91 | 5.79 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-qdrant-1 | 0.12 | 5.79 | nem |
| chatbot-ollama-1 | 3.61 | 5.79 | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

**terhelés alatt 3**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.05 | 5.79 | nem |
| chatbot-api-1 | 0.91 | 5.79 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-qdrant-1 | 0.11 | 5.79 | nem |
| chatbot-ollama-1 | 3.69 | 5.79 | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

**terhelés után**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.05 | 5.79 | nem |
| chatbot-api-1 | 0.91 | 5.79 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-qdrant-1 | 0.11 | 5.79 | nem |
| chatbot-ollama-1 | 3.69 | 5.79 | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

## Verdikt

Nem fér el: a VM cserehelyet használ. 1. lépés: `use_mmap: true` (STATUS Q76), majd új mérés.
