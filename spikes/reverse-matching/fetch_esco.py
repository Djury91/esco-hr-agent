"""Targeted ESCO v1.2.1 fetch for the M1 dev set (spike, throwaway).

Fetches only what the M1 dev set needs: a few occupations and the skills they link, through the
public REST API with the pinned release, at most 2 requests in flight, reusing the ``Api``
helper of ``spikes/esco-fetch/fetch.py`` (same generic User-Agent, retries and back-off).
It never touches ``data/raw/``; output goes to ``spikes/reverse-matching/out/esco/`` (git-ignored).

Modes:
    search  TEXT...   list occupations matching each text with essential / optional counts
    fetch   URI...    fetch the occupations and every linked skill, then write
                      ``out/esco/targets.json`` (hu + en labels, alt labels, descriptions)

Run from the repo root:
    uv run --no-project --with httpx python spikes/reverse-matching/fetch_esco.py search szakács
    uv run --no-project --with httpx python spikes/reverse-matching/fetch_esco.py fetch <uri> ...
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import httpx

HERE = Path(__file__).resolve().parent
OUT = HERE / "out" / "esco"
CONCURRENCY = 2


def _load_fetch_module() -> Any:
    path = HERE.parent / "esco-fetch" / "fetch.py"
    spec = importlib.util.spec_from_file_location("esco_fetch", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["esco_fetch"] = module
    spec.loader.exec_module(module)
    return module


F = _load_fetch_module()


def lang_text(value: Any, lang: str) -> str:
    """Text of a language-keyed field; descriptions are ``{"literal": ...}`` objects."""
    item = (value or {}).get(lang)
    if isinstance(item, dict):
        return str(item.get("literal", "")).strip()
    if isinstance(item, str):
        return item.strip()
    return ""


def lang_list(value: Any, lang: str) -> list[str]:
    items = (value or {}).get(lang) or []
    return [s.strip() for s in items if isinstance(s, str) and s.strip()]


async def get_resource(api: Any, kind: str, uri: str) -> dict[str, Any]:
    path = F.local_path(OUT, kind, uri)
    doc = F.load_json(path)
    if F.resource_ok(doc, kind, uri):
        return dict(doc)
    body = await api.get(f"/resource/{kind}", {"uri": uri, "language": "hu"})
    doc = json.loads(body)
    if not F.resource_ok(doc, kind, uri):
        raise LookupError(f"response does not describe {uri}")
    F.write_atomic(path, body)
    return dict(doc)


def skill_links(doc: dict[str, Any]) -> tuple[list[str], list[str]]:
    ess = [x["uri"] for x in F.links(doc, "hasEssentialSkill")]
    opt = [x["uri"] for x in F.links(doc, "hasOptionalSkill")]
    # Snapshot rule: essential wins over optional.
    opt = [u for u in opt if u not in set(ess)]
    return ess, opt


async def search(api: Any, texts: list[str]) -> None:
    for text in texts:
        params = {
            "type": "occupation",
            "text": text,
            "language": "hu",
            "full": "false",
            "limit": 8,
        }
        doc = json.loads(await api.get("/search", params))
        results = doc.get("_embedded", {}).get("results", [])
        print(f"== {text!r}: {doc.get('total')} hits")
        docs = await asyncio.gather(*(get_resource(api, "occupation", r["uri"]) for r in results))
        for occ in docs:
            ess, opt = skill_links(occ)
            print(
                f"  ess {len(ess):3d}  opt {len(opt):3d}  {lang_text(occ['preferredLabel'], 'hu')}"
                f" | {lang_text(occ['preferredLabel'], 'en')}  {occ['uri']}"
            )


def skill_record(doc: dict[str, Any]) -> dict[str, Any]:
    skill_type = (F.links(doc, "hasSkillType") or [{"uri": ""}])[0]["uri"].rsplit("/", 1)[-1]
    return {
        "uri": doc["uri"],
        "type": skill_type,
        "hu": lang_text(doc.get("preferredLabel"), "hu"),
        "en": lang_text(doc.get("preferredLabel"), "en"),
        "alt_hu": lang_list(doc.get("alternativeLabel"), "hu"),
        "alt_en": lang_list(doc.get("alternativeLabel"), "en"),
        "description_hu": lang_text(doc.get("description"), "hu"),
        "description_en": lang_text(doc.get("description"), "en"),
    }


async def fetch(api: Any, uris: list[str]) -> None:
    targets = []
    for uri in uris:
        occ = await get_resource(api, "occupation", uri)
        ess, opt = skill_links(occ)
        skill_docs = await asyncio.gather(*(get_resource(api, "skill", s) for s in [*ess, *opt]))
        by_uri = {d["uri"]: skill_record(d) for d in skill_docs}
        targets.append(
            {
                "uri": uri,
                "code": occ.get("code"),
                "hu": lang_text(occ["preferredLabel"], "hu"),
                "en": lang_text(occ["preferredLabel"], "en"),
                "alt_hu": lang_list(occ.get("alternativeLabel"), "hu"),
                "description_hu": lang_text(occ.get("description"), "hu"),
                "essential": [by_uri[s] for s in ess],
                "optional": [by_uri[s] for s in opt],
            }
        )
        print(f"{targets[-1]['hu']}: essential {len(ess)}, optional {len(opt)}")
    payload = {"release": F.RELEASE, "source": F.BASE, "occupations": targets}
    F.write_atomic(
        OUT / "targets.json",
        json.dumps(payload, ensure_ascii=False, indent=1).encode("utf-8"),
    )
    print(f"requests {api.stats.requests}, errors {api.stats.errors} -> {OUT / 'targets.json'}")


async def main_async(mode: str, args: list[str]) -> None:
    limits = httpx.Limits(max_connections=CONCURRENCY, max_keepalive_connections=CONCURRENCY)
    async with httpx.AsyncClient(
        timeout=F.TIMEOUT, limits=limits, headers={"User-Agent": F.USER_AGENT}
    ) as http:
        api = F.Api(http, CONCURRENCY)
        if mode == "search":
            await search(api, args)
        else:
            await fetch(api, args)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("mode", choices=["search", "fetch"])
    ap.add_argument("args", nargs="+")
    ns = ap.parse_args()
    asyncio.run(main_async(ns.mode, ns.args))
    return 0


if __name__ == "__main__":
    sys.exit(main())
