# Az első teljes indítás memóriája (T-29, AC-9, AC-10)

**Mérve:** 2026-12-16T18:22:29+00:00 · **Parancs:** `uv run poe measure-memory` · **Terhelés:** lefutott

## Hardverprofil

```json
{
  "code": {
    "commit": "614df2bbf07ae7ac11943e249de96bce4d70b7d9",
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
| indítás után | 5.79 | 4.01 | 1.55 | 0.70 | 4.19 | 60.8% |
| terhelés alatt 1 | 5.79 | 3.99 | 1.58 | 0.74 | 4.22 | 60.6% |
| terhelés alatt 2 | 5.79 | 4.05 | 1.52 | 0.78 | 4.20 | 60.6% |
| terhelés alatt 3 | 5.79 | 4.05 | 1.52 | 0.83 | 4.25 | 60.4% |
| terhelés alatt 4 | 5.79 | 4.10 | 1.47 | 0.86 | 4.22 | 60.5% |
| terhelés alatt 5 | 5.79 | 4.11 | 1.46 | 0.87 | 4.20 | 60.6% |
| terhelés után | 5.79 | 4.11 | 1.46 | 0.87 | 4.21 | 60.6% |

## Konténerenkénti memória

**indítás után**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.06 | 5.79 | nem |
| chatbot-api-1 | 0.82 | 5.79 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-qdrant-1 | 0.11 | 5.79 | nem |
| chatbot-ollama-1 | 3.06 | 5.79 | nem |
| chatbot-ingest-1 | nincs adat | nincs adat | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

**terhelés alatt 1**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.06 | 5.79 | nem |
| chatbot-api-1 | 0.80 | 5.79 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-qdrant-1 | 0.11 | 5.79 | nem |
| chatbot-ollama-1 | 3.09 | 5.79 | nem |
| chatbot-ingest-1 | nincs adat | nincs adat | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

**terhelés alatt 2**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.06 | 5.79 | nem |
| chatbot-api-1 | 0.82 | 5.79 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-qdrant-1 | 0.11 | 5.79 | nem |
| chatbot-ollama-1 | 3.07 | 5.79 | nem |
| chatbot-ingest-1 | nincs adat | nincs adat | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

**terhelés alatt 3**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.06 | 5.79 | nem |
| chatbot-api-1 | 0.78 | 5.79 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-qdrant-1 | 0.11 | 5.79 | nem |
| chatbot-ollama-1 | 3.04 | 5.79 | nem |
| chatbot-ingest-1 | nincs adat | nincs adat | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

**terhelés alatt 4**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.06 | 5.79 | nem |
| chatbot-api-1 | 0.77 | 5.79 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-qdrant-1 | 0.11 | 5.79 | nem |
| chatbot-ollama-1 | 3.14 | 5.79 | nem |
| chatbot-ingest-1 | nincs adat | nincs adat | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

**terhelés alatt 5**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.06 | 5.79 | nem |
| chatbot-api-1 | 0.77 | 5.79 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-qdrant-1 | 0.11 | 5.79 | nem |
| chatbot-ollama-1 | 3.15 | 5.79 | nem |
| chatbot-ingest-1 | nincs adat | nincs adat | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

**terhelés után**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.06 | 5.79 | nem |
| chatbot-api-1 | 0.77 | 5.79 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-qdrant-1 | 0.11 | 5.79 | nem |
| chatbot-ollama-1 | 3.15 | 5.79 | nem |
| chatbot-ingest-1 | nincs adat | nincs adat | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

## Verdikt

Nem fér el: a VM cserehelyet használ. 2. lépés: `memory=7GB` a `.wslconfig`-ban (DESIGN 12.2), majd új mérés.

### Kézi megjegyzés (T-50, STATUS Q167)

- **Mi változott:** a termék Compose-fájlja az API és a gyorsítótár-melegítés minden Ollama-hívásánál
  `use_mmap: true`-t kér (DESIGN 12.2, 1. lépés). A stack friss konténerekkel indult
  (`docker compose -f compose.yaml -f compose.dev.yaml up -d --force-recreate`), a `/ready` szerint
  `use_mmap: true`. A mérő a gazdagépen `USE_MMAP=true`-val futott, mert az ítélet következő lépését a saját
  beállításából számolja, nem a stackből (ez a mérés leggyengébb pontja; javaslat: a `/ready`-ből olvassa,
  mint a terheléses mátrix, STATUS Q146).
- **Alapvonal:** a 2026-12-15-i mérés `use_mmap` nélkül (STATUS Q156): VM használt 4,94–5,14 GiB, elérhető
  0,43–0,63 GiB, cserehely 0,27–0,33 GiB, Windows commit 65,1–65,2%. A VM akkori futásideje nincs rögzítve.
- **Hatás:** VM használt 4,01–4,11 GiB (kb. 0,9–1,0 GiB-tal kevesebb), elérhető 1,46–1,58 GiB (kb. 1 GiB-tal
  több), az Ollama-konténer 3,04–3,15 GiB, a Windows commit 60,4–60,8%. Ez egyezik a T-47 T7 sorával (használt
  4,19 GiB, elérhető 1,38 GiB; `docs/measurements/loadtest.md`).
- **Miért marad „Nem fér el”:** a cserehely már a terhelés előtt 0,70 GiB, a terhelés alatt 0,87 GiB-ig nő. A
  VM 2026-12-16 10:06 óta futott (kb. 9 óra), és előtte a terheléses sorok és az értékelő futások a
  cserehelyre írtak; a Linux a hideg lapokat akkor is kiírja, ha van elérhető memória. Ez tehát nem egy friss
  VM első indítása. A szabályt (cserehely → nem fér el) nem lazítjuk: friss VM-mel (`wsl --shutdown`, a
  Docker Desktop újraindítása) újra kell mérni, és a 2. lépésről (`memory=7GB`) a felhasználó dönt
  (STATUS Q188, Q189).
