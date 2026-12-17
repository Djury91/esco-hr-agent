# Az első teljes indítás memóriája (T-29, AC-9, AC-10)

**Mérve:** 2026-12-16T20:34:14+00:00 · **Parancs:** `uv run poe measure-memory` · **Terhelés:** lefutott

## Hardverprofil

```json
{
  "code": {
    "commit": "75f1396923a863dec9b6037404d90f06f277af98",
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
    "memory": "7GB",
    "swap": null
  }
}
```

## VM és Windows

| Pillanatkép | VM összes (GiB) | VM használt (GiB) | VM elérhető (GiB) | Cserehely (GiB) | Windows szabad (GB) | Commit |
|---|---:|---:|---:|---:|---:|---:|
| indítás után | 6.78 | 4.15 | 2.40 | 0.24 | 2.58 | 65.6% |
| terhelés alatt 1 | 6.78 | 4.29 | 2.25 | 0.26 | 2.61 | 65.4% |
| terhelés alatt 2 | 6.78 | 4.27 | 2.28 | 0.28 | 2.62 | 65.5% |
| terhelés alatt 3 | 6.78 | 4.33 | 2.21 | 0.29 | 2.66 | 65.4% |
| terhelés alatt 4 | 6.78 | 4.35 | 2.20 | 0.29 | 2.66 | 65.1% |
| terhelés után | 6.78 | 4.35 | 2.20 | 0.29 | 2.65 | 65.1% |

## Konténerenkénti memória

**indítás után**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.06 | 6.77 | nem |
| chatbot-api-1 | 0.95 | 6.77 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-ollama-1 | 3.55 | 6.77 | nem |
| chatbot-qdrant-1 | 0.16 | 6.77 | nem |
| chatbot-ingest-1 | nincs adat | nincs adat | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

**terhelés alatt 1**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.06 | 6.77 | nem |
| chatbot-api-1 | 0.94 | 6.77 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-ollama-1 | 3.64 | 6.77 | nem |
| chatbot-qdrant-1 | 0.15 | 6.77 | nem |
| chatbot-ingest-1 | nincs adat | nincs adat | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

**terhelés alatt 2**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.06 | 6.77 | nem |
| chatbot-api-1 | 0.94 | 6.77 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-ollama-1 | 3.60 | 6.77 | nem |
| chatbot-qdrant-1 | 0.17 | 6.77 | nem |
| chatbot-ingest-1 | nincs adat | nincs adat | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

**terhelés alatt 3**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.06 | 6.77 | nem |
| chatbot-api-1 | 0.93 | 6.77 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-ollama-1 | 3.62 | 6.77 | nem |
| chatbot-qdrant-1 | 0.17 | 6.77 | nem |
| chatbot-ingest-1 | nincs adat | nincs adat | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

**terhelés alatt 4**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.06 | 6.77 | nem |
| chatbot-api-1 | 0.93 | 6.77 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-ollama-1 | 3.62 | 6.77 | nem |
| chatbot-qdrant-1 | 0.17 | 6.77 | nem |
| chatbot-ingest-1 | nincs adat | nincs adat | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

**terhelés után**

| Konténer | Használat (GiB) | Korlát (GiB) | OOM |
|---|---:|---:|---|
| chatbot-ui-1 | 0.06 | 6.77 | nem |
| chatbot-api-1 | 0.93 | 6.77 | nem |
| chatbot-ollama-init-1 | nincs adat | nincs adat | nem |
| chatbot-ollama-1 | 3.62 | 6.77 | nem |
| chatbot-qdrant-1 | 0.17 | 6.77 | nem |
| chatbot-ingest-1 | nincs adat | nincs adat | nem |
| esco-qdrant | nincs adat | nincs adat | nem |
| esco-ollama-spike | nincs adat | nincs adat | nem |

## Verdikt

Nem fér el: a VM cserehelyet használ. Mindkét előre rögzített lépés megvolt, a probléma fennáll: a döntés a vezénylőé.

### Kézi megjegyzés (STATUS Q188, Q189, Q193)

**Három mérés, ugyanazzal a stackkel.**

- Mindhárom `use_mmap: true`-val futott, friss konténerekkel (`docker compose -f compose.yaml -f compose.dev.yaml
  up -d --force-recreate`); a `/ready` mindháromszor `use_mmap: true`-t mutatott.
- A mérő a gazdagépen `USE_MMAP=true`-val futott, mert a következő lépést a saját beállításából számolja, nem a
  stackből. Ez a mérő leggyengébb pontja (javaslat: a `/ready`-ből olvassa, mint a terheléses mátrix, STATUS Q146).

| Mérés (helyi idő, 2026-12-16) | VM összes (GiB) | VM használt (GiB) | VM elérhető (GiB) | Cserehely (GiB) | Windows szabad (GB) | Commit | Ollama-konténer (GiB) | Ítélet |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| 19:22, 6 GB, 9 órája futó VM (T-50) | 5,79 | 4,01–4,11 | 1,46–1,58 | 0,70–0,87 | 4,19–4,25 | 60,4–60,8% | 3,04–3,15 | Nem fér el |
| 21:30, 6 GB, friss VM (Q188; `memory-6gb-friss-vm.md`) | 5,79 | 4,05–4,21 | 1,35–1,52 | 0,42–0,57 | 3,63–3,67 | 60,9–61,0% | 3,15–3,27 | Nem fér el |
| 21:34, 7 GB, friss VM (Q189; ez a jelentés) | 6,78 | 4,15–4,35 | 2,20–2,40 | 0,24–0,29 | 2,58–2,66 | 65,1–65,6% | 3,55–3,64 | Nem fér el |

**Mit mutat.**

- **A friss VM kevesebb cserehelyet használ, de nem nullát.** 6 GB-ban 0,42–0,57 GiB-ot a 0,70–0,87 helyett. A
  hosszú futás tehát csak részben magyarázta a cserehelyet.
- **A 7 GB kb. 0,9 GiB-tal több elérhető memóriát ad**, és a cserehely kb. a felére esik. A Windows-oldal a mérő
  határain belül marad: szabad memória legalább 1,5 GB, commit 90% alatt.
- **A cserehely 7 GB-tal is már az indulás után ott van** (0,24 GiB, miközben 2,40 GiB elérhető). Valószínű ok
  az indulás pillanatnyi csúcsa: a modell betöltése és az API indexei egyszerre. Ezt a mérés nem bizonyítja, mert
  a foglalt cserehelyet nézi, nem a lapozás forgalmát.
- **Az Ollama-konténer 7 GB-tal többet mutat** (3,55–3,64 GiB a 3,15–3,27 helyett). `use_mmap` mellett a
  modellfájl lapgyorsítótára a konténerhez számít, és nagyobb keretben több marad belőle a memóriában.

**A döntés (STATUS Q193, a felhasználó jóváhagyásával).**

- A referenciagép beállítása `memory=7GB` (README, DESIGN 12.2).
- Az ítélet a szabály szerint „Nem fér el” marad; a szabályt (cserehely → nem fér el) nem lazítjuk. Ebben a
  változatban nincs több memórialépés.
- A terheléses teszt és az értékelés 6 GB-tal készült; az ő számaik a 6 GB-os VM-re érvényesek.

**Következő lépés (továbbfejlesztés).**

- A lapozás forgalmának mérése (`vmstat`, si/so) indulás és terhelés alatt, hogy az indulási csúcs és a tartós
  memóriahiány szétváljon.
- A mérő a `use_mmap`-et a `/ready`-ből olvassa.
