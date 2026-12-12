"""Blind rating sheet for the L1 rubric (D1, D2, D3), spike L1 (throwaway).

Models are replaced by letters (shuffled with a fixed seed) and the outputs of every item are
shown in a shuffled order. Writes:

- ``rating_items.json`` (committed): items and outputs by letter, no model names, and the
  sha256 of the key so the key cannot be swapped later;
- ``out/rating_key.json`` (git-ignored): seed and letter -> model;
- ``out/rating_sheet.html`` (git-ignored): the sheet; its "Export" button produces the JSON to
  save as ``out/ratings.json``, which ``score.py`` reads.

The rater must not open ``results/*.json`` before rating (they name the models).

Usage: uv run --no-project python spikes/llm-hu-quality/make_rating_sheet.py
"""

from __future__ import annotations

import hashlib
import html
import json
import random
import re
from pathlib import Path
from typing import Any

SPIKE = Path(__file__).resolve().parent
FIX = SPIKE / "fixtures"
RESULTS = SPIKE / "results"
OUT = SPIKE / "out"
SEED = 20261212
LETTERS = "KLMNOPRS"  # not A-D (case ids) and not "B" (the candidate alias in D2)
ITEMS = ("D1", "D2", "D3")
CRITERIA = {
    "D1": ("fluency", "faithfulness"),
    "D2": ("fluency", "faithfulness"),
    "D3": ("fluency", "relevance"),
}
GUIDE = {
    "fluency": "Nyelvhelyesség: 0 = nem magyar vagy sok hiba, nehezen érthető; 1 = érthető, de "
    "több nyelvtani vagy stílushiba; 2 = természetes, helyes magyar szöveg.",
    "faithfulness": "Hűség a tényekhez: 0 = a tényekben nem szereplő állítás vagy rossz "
    "hivatkozás; 1 = kisebb pontatlanság vagy hiányos hivatkozás; 2 = csak a megadott tények, "
    "helyes [n] hivatkozással.",
    "relevance": "Relevancia: 0 = a kérdés nem a készségre kérdez; 1 = általános, sablonos "
    "kérdés; 2 = konkrét, a készséghez tartozó gyakorlati vagy múltbeli helyzetre kérdez.",
}


def output_text(case: dict[str, Any], res: dict[str, Any]) -> str:
    content = res["attempts"][-1]["content"]
    if case["id"] != "D3":
        return str(content)
    labels = dict(re.findall(r"- (\S+) \| (.+)", case["user"]))
    try:
        qs = json.loads(content)["questions"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return f"(érvénytelen kimenet) {content}"
    return "\n".join(f"{labels.get(q['skill_uri'], q['skill_uri'])}: {q['question']}" for q in qs)


def main() -> None:
    cases = {c["id"]: c for c in json.loads((FIX / "cases.json").read_text(encoding="utf-8"))}
    runs = {}
    for p in sorted(RESULTS.glob("*.json")):
        if p.name == "summary.json":
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        if d.get("finished_at"):
            runs[d["model"]] = d
    rng = random.Random(SEED)
    models = sorted(runs)
    rng.shuffle(models)
    key = {LETTERS[i]: m for i, m in enumerate(models)}
    key_doc = {"seed": SEED, "letters": key}
    key_bytes = json.dumps(key_doc, ensure_ascii=False, sort_keys=True).encode()
    items = []
    for cid in ITEMS:
        letters = list(key)
        rng.shuffle(letters)
        items.append({
            "item": cid,
            "input": cases[cid]["user"],
            "criteria": list(CRITERIA[cid]),
            "outputs": [
                {"letter": lt, "text": output_text(cases[cid], runs[key[lt]]["cases"][cid])}
                for lt in letters
            ],
        })  # fmt: skip
    doc = {
        "note": "Blind L1 rubric items. Model names are in out/rating_key.json (not committed).",
        "key_sha256": hashlib.sha256(key_bytes).hexdigest(),
        "guide": GUIDE,
        "items": items,
    }
    (SPIKE / "rating_items.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    OUT.mkdir(exist_ok=True)
    (OUT / "rating_key.json").write_text(
        json.dumps(key_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    (OUT / "rating_sheet.html").write_text(render(doc), encoding="utf-8", newline="\n")
    print(f"{len(models)} models, {len(items)} items -> out/rating_sheet.html")


def render(doc: dict[str, Any]) -> str:
    e = html.escape
    parts = [
        "<!doctype html><html lang='hu'><meta charset='utf-8'>",
        "<title>L1 – vak értékelőlap</title>",
        "<style>body{font-family:sans-serif;max-width:60em;margin:2em auto;line-height:1.4}"
        "pre{white-space:pre-wrap;background:#f4f4f4;padding:.6em}"
        ".out{border:1px solid #bbb;padding:.6em;margin:.8em 0}"
        "label{margin-right:1em}</style>",
        "<h1>L1 – vak értékelőlap (D1, D2, D3)</h1>",
        "<p>A modellek nevét betű helyettesíti, a sorrend elemenként keverve. Ne nyisd meg a "
        "<code>results/*.json</code> fájlokat értékelés előtt. Minden szempont 0–2 pont.</p><ul>",
    ]
    parts += [f"<li>{e(v)}</li>" for v in doc["guide"].values()]
    parts.append("</ul>")
    for it in doc["items"]:
        parts.append(f"<h2>{e(it['item'])}</h2><details><summary>Bemenet</summary>")
        parts.append(f"<pre>{e(it['input'])}</pre></details>")
        for o in it["outputs"]:
            parts.append(
                f"<div class='out'><b>Modell {e(o['letter'])}</b><pre>{e(o['text'])}</pre>"
            )
            for c in it["criteria"]:
                name = f"{it['item']}|{o['letter']}|{c}"
                radios = "".join(
                    f"<label><input type='radio' name='{e(name)}' value='{v}'>{v}</label>"
                    for v in (0, 1, 2)
                )
                parts.append(f"<div>{e(c)}: {radios}</div>")
            parts.append("</div>")
    parts.append(
        "<button onclick='exp()'>Export</button><p>Mentsd a szöveget "
        "<code>spikes/llm-hu-quality/out/ratings.json</code> néven.</p>"
        "<textarea id='o' rows='12' cols='90'></textarea><script>"
        "function exp(){const r={};let missing=0;"
        "const names=new Set([...document.querySelectorAll('input[type=radio]')].map(x=>x.name));"
        "for(const n of names){const [i,l,c]=n.split('|');"
        'const v=document.querySelector(`input[name="${n}"]:checked`);'
        "if(!v){missing++;continue}"
        "r[i]=r[i]||{};r[i][l]=r[i][l]||{};r[i][l][c]=Number(v.value)}"
        "document.getElementById('o').value=JSON.stringify(r,null,1);"
        "if(missing)alert(missing+' szempont nincs kitöltve')}</script></html>"
    )
    return "\n".join(parts)


if __name__ == "__main__":
    main()
