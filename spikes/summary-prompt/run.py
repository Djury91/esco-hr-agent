"""Spike P1: how many sentences of `summary.v1` survive the checker on the real model (T-21).

    uv run python spikes/summary-prompt/run.py p1 [--long] [--ask SECONDS]

Without `--ask` it only re-checks the stored replies with today's checker. With `--ask` it asks the
model for the missing cases (Ollama on 127.0.0.1:11434) and stops after SECONDS; run it again to
continue. The facts, the request and the checker are the product's own. Real-model runs one at a
time. `--long` takes occupations whose first description sentence is over 300 characters.

The replies about candidates are only re-checked: since STATUS Q107 the product gives the model no
fact about a candidate. They were asked at commit be88ead with invented candidates (a seeded random
part of the essential skills confirmed), no CV was used.
"""

import argparse
import json
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx

from esco_hr_agent.domain import Plan
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.graph.facts import build_facts, shown_texts, vet_summary
from esco_hr_agent.graph.nodes.compose import _request
from esco_hr_agent.graph.nodes.select import _occupation_ref

HERE = Path(__file__).parent
MODEL = "gemma3:4b-it-q4_K_M"
OPTIONS = {"temperature": 0, "seed": 42, "num_ctx": 4096, "num_thread": 4}
DEV = ["szakács", "raktári árukezelő", "webfejlesztő", "irodai ügyintéző", "raktárvezető"]
HELD_OUT = ["pincér/pincérnő", "villanyszerelő", "könyvelő", "recepciós", "szoftverfejlesztő"]
LONG = [
    "könyvelő",
    "háziorvos",
    "szállodaportás",
    "kereskedelmi ügyintéző",
    "hűtő-, klíma- és hőszivattyúberendezés-szerelő",
]


def ask(system: str, shown: dict[int, str]) -> dict[str, Any]:
    request = replace(_request(shown), system=system)
    body = {
        "model": MODEL,
        "stream": False,
        "keep_alive": -1,
        "options": {**OPTIONS, "num_predict": request.num_predict},
        "messages": request.messages(),
    }
    started = time.monotonic()
    answer = httpx.post("http://127.0.0.1:11434/api/chat", json=body, timeout=300)
    answer.raise_for_status()
    data = answer.json()
    return {
        "text": data["message"]["content"],
        "done": data["done_reason"],
        "in": data.get("prompt_eval_count"),
        "out": data.get("eval_count"),
        "s": round(time.monotonic() - started, 1),
        "facts": shown,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("prompt", choices=["p1", "p2", "p3"])
    parser.add_argument("--ask", type=float, default=0.0, metavar="SECONDS")
    parser.add_argument("--long", action="store_true")
    options = parser.parse_args()
    store = HERE / "results" / f"{options.prompt}{'-long' if options.long else ''}.json"
    replies = json.loads(store.read_text(encoding="utf-8")) if store.exists() else {}
    system = (HERE / "prompts" / f"{options.prompt}.txt").read_text(encoding="utf-8")
    catalogue = Catalogue.open(Path("data/index/catalogue.sqlite"), expected_release="v1.2.1")
    by_name = {catalogue.display_name(uri)[0]: uri for uri in catalogue.uris_of("occupation")}
    cases = [f"profile:{name}:0" for name in (LONG if options.long else DEV + HELD_OUT)]
    cases += [key for key in replies if key not in cases]
    started = time.monotonic()
    totals: dict[str, list[float]] = {}
    for key in cases:
        kind, name, _ = key.split(":")
        if key not in replies:
            if time.monotonic() - started >= options.ask:
                continue
            state: Any = {
                "plan": Plan.model_construct(intent="job_profile"),
                "selected_occupation": _occupation_ref(catalogue, by_name[name]),
            }
            shown = shown_texts(build_facts(state, catalogue))
            replies[key] = {"held_out": name not in DEV, **ask(system, shown)}
            store.write_text(
                json.dumps(replies, ensure_ascii=False, indent=1) + "\n", "utf-8", newline="\n"
            )
        reply = replies[key]
        facts = {int(number): text for number, text in reply["facts"].items()}
        vetted = vet_summary(reply["text"], reply["done"] == "length", facts)
        everything = vet_summary(reply["text"], False, {}).dropped
        kept = len(everything) - len(vetted.dropped)
        print(f"{key}: kept {kept}/{len(everything)}, {reply['s']} s {list(vetted.dropped)}")
        print(f"    {vetted.kept_text}")
        row = totals.setdefault(f"{kind}, held-out {reply['held_out']}", [0, 0, 0, 0])
        for position, value in enumerate((kept, len(everything), reply["s"], 1)):
            row[position] += value
    for group, (kept, written, seconds, count) in totals.items():
        print(f"{group}: {kept:.0f}/{written:.0f} sentences kept, {seconds / count:.1f} s a case")


if __name__ == "__main__":
    main()
