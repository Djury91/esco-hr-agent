"""Spike P1: how many sentences of `summary.v1` survive the checker on the real model (T-21).

    uv run python spikes/summary-prompt/run.py p1 [--ask SECONDS]

Without `--ask` it only re-checks the stored replies with today's checker. With `--ask` it asks the
model for the missing cases (Ollama on 127.0.0.1:11434) and stops after SECONDS; run it again to
continue. The facts, the request and the checker are the product's own; the candidates are invented
(a seeded random half of the skills is confirmed), no CV is used. Real-model runs one at a time.
"""

import argparse
import json
import random
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx

from esco_hr_agent.domain import CandidateAssessment, OccupationRef, Plan, SkillRow
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.graph.facts import build_facts, shown_texts, vet_summary
from esco_hr_agent.graph.nodes.compose import _request
from esco_hr_agent.graph.nodes.select import _occupation_ref
from esco_hr_agent.tools.skill_gap import gap_of_rows

HERE = Path(__file__).parent
MODEL = "gemma3:4b-it-q4_K_M"
OPTIONS = {"temperature": 0, "seed": 42, "num_ctx": 4096, "num_thread": 4}
DEV = ["szakács", "raktári árukezelő", "webfejlesztő", "irodai ügyintéző", "raktárvezető"]
HELD_OUT = ["pincér/pincérnő", "villanyszerelő", "könyvelő", "recepciós", "szoftverfejlesztő"]
MATCHES = {
    "szakács": (0.5,),
    "raktári árukezelő": (0.6, 0.3),
    "webfejlesztő": (0.4, 0.4, 0.7),
    "irodai ügyintéző": (0.8, 0.5, 0.2, 0.6, 0.5),
    "pincér/pincérnő": (0.3,),
    "villanyszerelő": (0.5, 0.5),
    "könyvelő": (0.2, 0.9, 0.6, 0.4),
}


def candidate(
    catalogue: Catalogue, occupation: OccupationRef, position: int, share: float
) -> CandidateAssessment:
    skills = list(occupation.essential_skills)
    chosen = set(random.Random(position + 7).sample(skills, round(len(skills) * share)))
    rows = tuple(
        SkillRow(
            uri=uri,
            label=catalogue.display_name(uri)[0],
            lang="hu",
            required=True,
            state="confirmed" if uri in chosen else "not_found",
        )
        for uri in skills
    )
    gap = gap_of_rows(occupation.uri, rows, catalogue, complete=True)
    alias = f"{'ABCDE'[position]} jelölt"
    return CandidateAssessment(cv_id=alias, alias=alias, status="ok", rows=rows, gap=gap)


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
    options = parser.parse_args()
    store = HERE / "results" / f"{options.prompt}.json"
    replies = json.loads(store.read_text(encoding="utf-8")) if store.exists() else {}
    system = (HERE / "prompts" / f"{options.prompt}.txt").read_text(encoding="utf-8")
    catalogue = Catalogue.open(Path("data/index/catalogue.sqlite"), expected_release="v1.2.1")
    by_name = {catalogue.display_name(uri)[0]: uri for uri in catalogue.uris_of("occupation")}
    cases = [("profile", name, ()) for name in DEV + HELD_OUT]
    cases += [("match", name, shares) for name, shares in MATCHES.items()]
    started = time.monotonic()
    totals: dict[str, list[float]] = {}
    for kind, name, shares in cases:
        key = f"{kind}:{name}:{len(shares)}"
        if key not in replies:
            if time.monotonic() - started >= options.ask:
                continue
            occupation = _occupation_ref(catalogue, by_name[name])
            state: Any = {
                "plan": Plan.model_construct(
                    intent="job_profile" if kind == "profile" else "cv_match"
                ),
                "selected_occupation": occupation,
                "candidates": [
                    candidate(catalogue, occupation, position, share)
                    for position, share in enumerate(shares)
                ],
            }
            shown = shown_texts(build_facts(state, catalogue))
            replies[key] = {"held_out": name in HELD_OUT, **ask(system, shown)}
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
