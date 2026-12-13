"""Method C of spike M1: method B plus a narrow yes/no LLM check (real model, resumable).

The LLM judges every (CV, skill) pair that method B scores at all (the skill is in the fused
top-3 of at least one sentence; 437 pairs on the 12 CVs). ``evaluate.py`` then fits the band
[lo, hi) on one half and uses the stored answers only for pairs inside the band, so the band is
not limited by a pre-chosen window and no answer is requested twice. Per pair: one short call
(``prompts/verify_skill.v1.md`` as the system prompt; the skill's hu/en label and hu description
and its two best B sentences as labelled data), JSON ``{"covered": bool}``, one repair attempt,
``num_predict`` 16. One call per skill (not one batched call per CV) so that an answer cannot
depend on which other skills share its batch. Measured: with ``LLAMA_ARG_CACHE_RAM=0`` the stable
system prompt is NOT reused between calls; every call prefills its full ~358 tokens. A pair counts
as covered only if the answer is valid and true (fail closed).

    uv run ... python spikes/reverse-matching/method_c.py run [--limit N]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from typing import Any

import m1_common as m
from pydantic import BaseModel, ConfigDict

MODEL = "gemma3:4b-it-q4_K_M"
PROMPT = m.SPIKE / "prompts" / "verify_skill.v1.md"
NUM_PREDICT = 16
N_SENTENCES = 2
RAW = m.RESULTS / "c_raw.json"
DESC_MAX_CHARS = 400


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid")
    covered: bool


def items() -> list[dict[str, Any]]:
    """Every B-scored pair of the main variant, in a fixed order (gold CV order, URI)."""
    b = m.read_json(m.RESULTS / "b_scores.json")
    scores = b["variants"]["main"]["scores"]
    search_recs = {r["uri"]: r for r in m.e1.by_kind(m.e1.load_corpus())["skill"]}
    out = []
    for cv_id in m.load_gold():
        t = m.cv_text(cv_id)
        text_of = {u.idx: u.text for u in t.units}
        for uri in sorted(scores[cv_id]):
            rec = search_recs[uri]
            sents = [text_of[s["unit"]] for s in scores[cv_id][uri]["sentences"][:N_SENTENCES]]
            desc = (rec["description"]["hu"] or rec["description"]["en"] or "").strip()
            out.append(
                {
                    "key": f"{cv_id}|{uri}",
                    "cv": cv_id,
                    "uri": uri,
                    "score": scores[cv_id][uri]["score"],
                    "hu": rec["preferred_label"]["hu"] or "",
                    "en": rec["preferred_label"]["en"] or "",
                    "desc": desc[:DESC_MAX_CHARS],
                    "sentences": sents,
                }
            )
    return out


def user_text(it: dict[str, Any]) -> str:
    sents = "\n".join(f"{i + 1}. {s}" for i, s in enumerate(it["sentences"]))
    return (
        f"<skill>\nhu: {it['hu']}\nen: {it['en']}\nleírás: {it['desc']}\n</skill>\n"
        f"<cv_sentences>\n{sents}\n</cv_sentences>"
    )


def run(limit: int | None) -> None:
    import ollama_lib as ol

    sys.path.insert(0, str(m.L1_DIR / "fixtures"))
    import schemas as l1_schemas  # L1's ollama_schema (inlined $refs)

    sys.path.insert(0, str(m.L1_DIR))
    from method_a import _load

    validate = _load("m1_l1_run", m.L1_DIR / "run.py").validate
    repair_t = (m.L1_DIR / "fixtures/prompts/repair_json.v1.md").read_text(encoding="utf-8").strip()
    system = PROMPT.read_text(encoding="utf-8").strip()
    fmt = l1_schemas.ollama_schema(Verdict)
    todo_all = items()
    data: dict[str, Any] = m.read_json(RAW) if RAW.exists() else {"model": MODEL, "items": {}}
    data["prompt_sha256"] = hashlib.sha256(PROMPT.read_bytes()).hexdigest()
    todo = [it for it in todo_all if it["key"] not in data["items"]]
    if limit is not None:
        todo = todo[:limit]
    print(f"method C: {len(todo)} of {len(todo_all)} pairs to judge", flush=True)
    if not todo:
        return
    data.setdefault("preflight", []).append(m.preflight("C"))
    ol.ensure_container(parallel=1)
    rec = ol.model_record(MODEL)
    data["record"] = rec
    data["options"] = ol.options(NUM_PREDICT) | {"think": ol.think_flag(rec)}
    data["hardware"] = m.hardware_no_powershell(ol)
    data["versions"] = m.versions(*m.LIBS)
    data.setdefault("started_at", ol.now())
    data["warmup"] = ol.chat(
        MODEL, [{"role": "user", "content": "Mondj egy rövid mondatot."}], 8, rec
    )
    data["prompt_cache_log"] = m.prompt_cache_log(ol)
    data.setdefault("memory", []).append(m.mem_snapshot(ol, "C start"))
    m.write_json(RAW, data)
    if not m.memory_ok(data["memory"][-1]):
        sys.exit("memory guard at start (model loaded); stopped")
    t_last = time.monotonic()
    for n, it in enumerate(todo, 1):
        msgs = [
            {"role": "system", "content": system},
            {"role": "user", "content": user_text(it)},
        ]
        first = m.robust_chat(ol, MODEL, msgs, NUM_PREDICT, rec, fmt)
        err = (
            "server_error"
            if first["done_reason"] == "server_error"
            else validate(first["content"], Verdict, first["done_reason"])
        )
        first["valid"], first["error"] = err is None, err
        attempts = [first]
        if err is not None and err != "server_error":
            msgs2 = [
                *msgs,
                {"role": "assistant", "content": first["content"]},
                {"role": "user", "content": repair_t.replace("{error}", err)},
            ]
            second = m.robust_chat(ol, MODEL, msgs2, NUM_PREDICT, rec, fmt)
            err2 = validate(second["content"], Verdict, second["done_reason"])
            second["valid"], second["error"] = err2 is None, err2
            attempts.append(second)
        last = attempts[-1]
        covered = bool(last["valid"]) and bool(json.loads(last["content"])["covered"])
        data["items"][it["key"]] = {
            "covered": covered,
            "valid": bool(last["valid"]),
            "attempts": attempts,
            "user_chars": len(msgs[1]["content"]),
        }
        if n % 10 == 0 or n == len(todo):
            m.write_json(RAW, data)
            print(
                f"  C {n}/{len(todo)}: last 10 in {time.monotonic() - t_last:.1f}s",
                flush=True,
            )
            t_last = time.monotonic()
            snap = m.mem_snapshot(ol, f"C after {n}")
            if n % 50 == 0 or not m.memory_ok(snap):
                data["memory"].append(snap)
                m.write_json(RAW, data)
            if not m.memory_ok(snap):
                sys.exit(f"memory guard tripped, stopped (resumable): {snap}")
    data["memory"].append(m.mem_snapshot(ol, "C end"))
    data["finished_at"] = ol.now()
    m.write_json(RAW, data)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["run", "show"])
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    if a.action == "run":
        run(a.limit)
    else:
        its = items()
        print(len(its), "pairs")
        print(user_text(its[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
