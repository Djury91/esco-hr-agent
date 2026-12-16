# Az első teljes indítás memóriája (T-29, AC-9, AC-10)

**Mérve:** 2026-12-16T20:30:24+00:00 · **Parancs:** `uv run poe measure-memory` · **Terhelés:** lefutott

## Hardverprofil

```json
{
  "code": {
    "commit": "e3afbe934a538983ec307f0117a942475df74366",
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
    "data_dir": "data",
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
    "use_mmap": true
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
| indítás után | 5.79 | 4.05 | 1.52 | 0.42 | 3.67 | 60.9% |
| terhelés alatt 1 | 5.79 | 4.21 | 1.35 | 0.42 | 3.63 | 61.0% |
| terhelés alatt 2 | 5.79 | 4.12 | 1.45 | 0.50 | 3.66 | 61.0% |
| terhelés alatt 3 | 5.79 | 4.14 | 1.43 | 0.57 | 3.66 | 60.9% |
| terhelés után | 5.79 | 4.13 | 1.43 | 0.57 | 3.66 | 60.9% |

## Konténerenkénti memória

**indítás után**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.06 | 5.79 | nem |
| chatbot-api-1 | 0.91 | 5.79 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-ollama-1 | 3.15 | 5.79 | nem |
| chatbot-qdrant-1 | 0.11 | 5.79 | nem |
| chatbot-ingest-1 | nincs adat | nincs adat | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

**terhelés alatt 1**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.06 | 5.79 | nem |
| chatbot-api-1 | 0.88 | 5.79 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-ollama-1 | 3.27 | 5.79 | nem |
| chatbot-qdrant-1 | 0.11 | 5.79 | nem |
| chatbot-ingest-1 | nincs adat | nincs adat | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

**terhelés alatt 2**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.06 | 5.79 | nem |
| chatbot-api-1 | 0.91 | 5.79 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-ollama-1 | 3.17 | 5.79 | nem |
| chatbot-qdrant-1 | 0.11 | 5.79 | nem |
| chatbot-ingest-1 | nincs adat | nincs adat | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

**terhelés alatt 3**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.06 | 5.79 | nem |
| chatbot-api-1 | 0.89 | 5.79 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-ollama-1 | 3.19 | 5.79 | nem |
| chatbot-qdrant-1 | 0.11 | 5.79 | nem |
| chatbot-ingest-1 | nincs adat | nincs adat | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

**terhelés után**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.06 | 5.79 | nem |
| chatbot-api-1 | 0.89 | 5.79 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-ollama-1 | 3.19 | 5.79 | nem |
| chatbot-qdrant-1 | 0.11 | 5.79 | nem |
| chatbot-ingest-1 | nincs adat | nincs adat | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

## Verdikt

Nem fér el: a VM cserehelyet használ. 2. lépés: `memory=7GB` a `.wslconfig`-ban (DESIGN 12.2), majd új mérés.

### Kézi megjegyzés (STATUS Q188)

- **Friss VM:** `wsl --shutdown`, majd a Docker Desktop újraindítása 2026-12-16 21:29-kor. A stack friss
  konténerekkel indult (`docker compose -f compose.yaml -f compose.dev.yaml up -d --force-recreate`), a
  `/ready` szerint `use_mmap: true`. A mérő a gazdagépen `USE_MMAP=true`-val futott.
- **A kód:** a `e3afbe9` a `docs/status-f4-lezaras` ág STATUS-commitja (#34), az `src` fa azonos a mainével
  (`53b41524`).
- **Számok a README-hez:** VM használt 4,05–4,21 GiB, elérhető 1,35–1,52 GiB, cserehely 0,42–0,57 GiB; az
  Ollama-konténer 3,15–3,27 GiB.
- **Az ítélet és a következő lépés:** a 7 GB-os mérés a `docs/measurements/memory-first-start.md`-ben, a döntés
  a STATUS Q189-ben és Q193-ban.
