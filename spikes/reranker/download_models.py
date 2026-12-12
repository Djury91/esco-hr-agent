"""Download the R1 reranker ONNX files at pinned revisions and verify their SHA-256 (spike).

Files go to ``data/models/<org>__<name>/<revision[:12]>/`` (git-ignored, on E:); the Hugging
Face cache goes to ``data/models/hf-home`` (E1's ``common.py`` sets ``HF_HOME``). Writes
``data/models/r1-models.json`` with the revision, size and SHA-256 of every file.

    uv run --no-project --python 3.12 --with huggingface_hub==2.7.0 --with numpy==2.5.5 \
        python spikes/reranker/download_models.py [reranker-key ...]
"""

from __future__ import annotations

import sys

from common_r1 import MODELS_DIR, RERANKERS, e1, read_json, reranker_dir, write_json


def main() -> int:
    from huggingface_hub import hf_hub_download

    keys = sys.argv[1:] or list(RERANKERS)
    manifest_path = MODELS_DIR / "r1-models.json"
    manifest = read_json(manifest_path) if manifest_path.exists() else {}
    bad = 0
    for key in keys:
        spec = RERANKERS[key]
        target = reranker_dir(spec)
        entry = {
            "repo": spec.repo,
            "revision": spec.revision,
            "licence": spec.licence,
            "files": {},
        }
        for name, want in spec.files.items():
            path = target / name
            if not path.exists():
                print(f"[{key}] downloading {name} ...", flush=True)
                hf_hub_download(spec.repo, name, revision=spec.revision, local_dir=target)
            got = e1.sha256_file(path)
            ok = got == want
            bad += not ok
            entry["files"][name] = {"bytes": path.stat().st_size, "sha256": got, "ok": ok}
            print(f"[{key}] {name}: {path.stat().st_size:,} B sha256 {got[:16]} ok={ok}")
        manifest[key] = entry
    write_json(manifest_path, manifest)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
