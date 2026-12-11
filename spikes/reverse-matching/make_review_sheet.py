"""Build the blind second-labelling sheet for M1 (STATUS Q18).

Selects (1) the 44 genuine borderline decisions (gold labels with a note that is not just a
distractor marker) and (2) every essential skill of one "partial" CV per occupation, minus the
items already in (1). The sheet shows the CV text and the ESCO skill (Hungarian label and
description) but never the first labeller's decision, evidence or note.

Writes:
- ``second_labelling/items.json``: item id -> (cv, skill URI), committed, no labels.
- ``out/review_sheet.html``: the sheet, uploaded as a Google Doc by the orchestrator.

Run from the repo root:
    uv run --no-project python spikes/reverse-matching/make_review_sheet.py
"""

from __future__ import annotations

import html
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE.parents[1] / "data" / "raw" / "esco" / "v1.2.1" / "skill"
DISTRACTOR_PREFIXES = ("Tagadás", "Hobbi", "Kívánság", "Folyamatban")
FULL_CVS = (
    "web-developer-partial",
    "cook-partial",
    "warehouse-worker-partial",
    "office-clerk-partial",
)


def hu_description(uri: str) -> str:
    doc = json.loads((RAW / f"{uri.rsplit('/', 1)[1]}.json").read_text(encoding="utf-8"))
    return " ".join(doc["description"]["hu"]["literal"].split())


def cv_html(text: str) -> str:
    out: list[str] = []
    in_list = False
    for line in text.splitlines():
        line = line.rstrip()
        if line.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{html.escape(line[2:])}</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        if not line:
            continue
        if line.startswith("#"):
            out.append(f"<p><b>{html.escape(line.lstrip('#').strip())}</b></p>")
        else:
            out.append(f"<p>{html.escape(line)}</p>")
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


def main() -> None:
    gold = json.loads((HERE / "gold.json").read_text(encoding="utf-8"))
    cvs = {c["id"]: c for c in gold["cvs"]}

    selected: dict[str, list[dict[str, str]]] = {}
    seen: set[tuple[str, str]] = set()
    borderline = 0
    for c in gold["cvs"]:
        for lab in c["labels"]:
            note = lab["note"]
            if note and not note.startswith(DISTRACTOR_PREFIXES):
                selected.setdefault(c["id"], []).append(
                    {"uri": lab["uri"], "hu": lab["hu"], "set": "borderline"}
                )
                seen.add((c["id"], lab["uri"]))
                borderline += 1
    for cv_id in FULL_CVS:
        for lab in cvs[cv_id]["labels"]:
            if lab["importance"] == "essential" and (cv_id, lab["uri"]) not in seen:
                selected.setdefault(cv_id, []).append(
                    {"uri": lab["uri"], "hu": lab["hu"], "set": "full_cv"}
                )

    items: list[dict[str, str]] = []
    parts: list[str] = []
    n = 0
    for cv_no, cv_id in enumerate(sorted(selected), start=1):
        c = cvs[cv_id]
        occ = next(o for o in gold["occupations"] if o["slug"] == c["occupation"])
        rows = []
        for it in selected[cv_id]:
            n += 1
            item_id = f"R{n:03d}"
            items.append(
                {"id": item_id, "cv_no": cv_no, "cv": cv_id, "uri": it["uri"], "set": it["set"]}
            )
            rows.append(
                f"<tr><td>{item_id}</td><td><b>{html.escape(it['hu'])}</b></td>"
                f"<td>{html.escape(hu_description(it['uri']))}</td><td></td></tr>"
            )
        cv_text = (HERE / c["file"]).read_text(encoding="utf-8")
        parts.append(
            f"<h2>{cv_no}. önéletrajz (célfoglalkozás: {html.escape(occ['hu'])})</h2>\n"
            f"<h3>Az önéletrajz</h3>\n{cv_html(cv_text)}\n"
            f"<h3>Döntések ({len(rows)} készség)</h3>\n"
            "<table border='1'><tr><th>ID</th><th>ESCO-készség</th><th>ESCO-leírás</th>"
            "<th>Válasz (I / N)</th></tr>\n" + "\n".join(rows) + "\n</table>"
        )

    intro = (HERE / "review_intro.html").read_text(encoding="utf-8")
    intro = intro.replace("{n}", str(n)).replace("{borderline}", str(borderline))
    doc = (
        f"<html><head><meta charset='utf-8'></head><body>\n{intro}\n"
        + "\n".join(parts)
        + "\n</body></html>"
    )

    out_dir = HERE / "out"
    out_dir.mkdir(exist_ok=True)
    (out_dir / "review_sheet.html").write_text(doc, encoding="utf-8")
    sl = HERE / "second_labelling"
    sl.mkdir(exist_ok=True)
    (sl / "items.json").write_text(
        json.dumps(
            {"about": "Blind second-labelling items (STATUS Q18). No labels here.", "items": items},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(
        f"items {n} (borderline {borderline}, full-CV {n - borderline}), "
        f"CVs {len(selected)}, html {len(doc)} chars"
    )


if __name__ == "__main__":
    main()
