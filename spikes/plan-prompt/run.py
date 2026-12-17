"""Spike P2: does the plan prompt read the job title of a question (T-55, STATUS Q202)?

Asks the real model for every probe of `probes.yaml` with one prompt variant of `prompts/` and the
product's own request: the masked message and the CV labels as `plan.v1` gets them
(`graph/nodes/plan.py`), the product's client with the JSON schema of `PlanProposal`, temperature
0 and seed 42 from `Settings`. Stores each answer under `results/<variant>/<probe>.json` and scores
the stored answers: the intent, the job title, and whether the title is a word of the prompt's
examples that the message does not hold.

    uv run python spikes/plan-prompt/run.py p1 --split dev        # score the stored answers
    uv run python spikes/plan-prompt/run.py p1 --split dev --ask  # ask for the missing ones

`--ask` needs Ollama on `127.0.0.1:11434` (`compose.dev.yaml`), `LLM_BACKEND=ollama` and `DATA_DIR`;
it takes the one real-model run lock.
"""

import argparse
import asyncio
import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import httpx
import yaml

from esco_hr_agent.config import Settings
from esco_hr_agent.graph.job_title import job_title_in_text
from esco_hr_agent.graph.nodes.plan import PLAN_NUM_PREDICT, PlanProposal
from esco_hr_agent.guards.characters import without_hidden
from esco_hr_agent.guards.pii import mask_pii
from esco_hr_agent.llm.base import LlmRequest
from esco_hr_agent.llm.client import LLMClient
from esco_hr_agent.llm.ollama import OllamaBackend
from esco_hr_agent.llm.prompts import parse_prompt, tagged
from esco_hr_agent.loadtest.runguard import RunLock

HERE = Path(__file__).parent
#: words of the prompts' examples; such a title that the message does not hold is a copy
EXAMPLE_WORDS = frozenset({"pék", "recepciós"})


def load_probes(split: str) -> list[dict[str, Any]]:
    probes = yaml.safe_load((HERE / "probes.yaml").read_text(encoding="utf-8"))
    return [p for p in probes if split == "all" or p["split"] == split]


def request_of(system: str, message: str, cvs: int, version: str) -> LlmRequest:
    """The request of `graph/nodes/plan.py::_llm_request` for a message and a number of CVs."""
    masked = without_hidden(mask_pii(message, source="message").text)
    labels = ", ".join(f"cv-{number}" for number in range(1, cvs + 1))
    user = f"{tagged('message', masked)}\n{tagged('cv_ids', labels)}"
    return LlmRequest(
        prompt_name=f"plan.{version}", system=system, user=user, num_predict=PLAN_NUM_PREDICT
    )


def model_digest(settings: Settings) -> str:
    tags = httpx.get(f"{settings.ollama_url}/api/tags", timeout=30).json()
    for model in tags.get("models", []):
        if model.get("name") == settings.llm_model:
            return str(model.get("digest"))
    raise SystemExit(f"{settings.llm_model} is not on {settings.ollama_url}")


async def ask(variant: str, probes: list[dict[str, Any]]) -> None:
    settings = Settings()
    if settings.llm_backend != "ollama":
        raise SystemExit("LLM_BACKEND=ollama is needed for --ask")
    digest = model_digest(settings)
    if digest != settings.llm_digest:
        raise SystemExit(f"model digest {digest} is not the pinned {settings.llm_digest}")
    prompt = parse_prompt("plan", 2, (HERE / "prompts" / f"{variant}.md").read_bytes())
    out = HERE / "results" / variant
    out.mkdir(parents=True, exist_ok=True)
    client = LLMClient(OllamaBackend(settings))
    with RunLock.for_settings(settings, f"plan-prompt-{variant}"):
        for probe in probes:
            target = out / f"{probe['id']}.json"
            if target.exists():
                continue
            request = request_of(prompt.text, probe["message"], probe["cvs"], variant)
            started = time.monotonic()
            result = await client.generate_structured(request, PlanProposal)
            elapsed = round(time.monotonic() - started, 1)
            record = {
                "probe": probe["id"],
                "prompt_sha256": prompt.sha256,
                "model": settings.llm_model,
                "digest": digest,
                "answer": result.value.model_dump(),
                "calls": len(result.calls),
                "elapsed_s": elapsed,
            }
            target.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"{probe['id']}: {record['answer']} ({elapsed} s)", flush=True)


def score(variant: str, probes: list[dict[str, Any]]) -> int:
    rows, missing = [], []
    totals: Counter[str] = Counter()
    by_group: dict[str, Counter[str]] = {}
    for probe in probes:
        path = HERE / "results" / variant / f"{probe['id']}.json"
        if not path.exists():
            missing.append(probe["id"])
            continue
        record = json.loads(path.read_text(encoding="utf-8"))
        answer = record["answer"]
        title = (answer["job_title"] or "").strip().lower() or None
        intent_ok = answer["intent"] in probe["intents"]
        expected = probe["titles"]
        if expected == "any":
            title_ok = None
        elif expected is None:
            title_ok = title is None
        else:
            title_ok = title in expected
        copied = (
            title in EXAMPLE_WORDS
            and title not in (expected if isinstance(expected, list) else [])
            and not job_title_in_text(title, probe["message"])
        )
        group = by_group.setdefault(probe["group"], Counter())
        for counter in (totals, group):
            counter["n"] += 1
            counter["intent"] += intent_ok
            counter["scored"] += title_ok is not None
            counter["title"] += bool(title_ok)
            counter["copied"] += copied
            counter["null_for_title"] += title is None and isinstance(expected, list)
        rows.append(
            f"{probe['id']}  intent {'ok' if intent_ok else 'NO':2} {answer['intent']:15} "
            f"title {'-' if title_ok is None else ('ok' if title_ok else 'NO'):2} {title!r}"
            f"{'  COPY' if copied else ''}  ({record['elapsed_s']} s)"
        )
    print("\n".join(rows))
    for name, counter in [*sorted(by_group.items()), ("ALL", totals)]:
        print(
            f"{name:10} intent {counter['intent']}/{counter['n']}  title "
            f"{counter['title']}/{counter['scored']}  null instead of a title "
            f"{counter['null_for_title']}  example copied {counter['copied']}"
        )
    if missing:
        print("not asked yet:", ", ".join(missing))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("variant", help="a file of prompts/ without .md, e.g. p1")
    parser.add_argument("--split", choices=["dev", "heldout", "all"], default="dev")
    parser.add_argument("--ask", action="store_true", help="ask the model for missing answers")
    args = parser.parse_args()
    probes = load_probes(args.split)
    if args.ask:
        asyncio.run(ask(args.variant, probes))
    return score(args.variant, probes)


if __name__ == "__main__":
    sys.exit(main())
