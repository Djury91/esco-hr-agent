"""Spike L1 scoring: deterministic checks, gates, Q, the route-weighted latency estimate and the
ADR-007 decision rule. Reads raw outputs from ``results/*.json`` and L2 results from
``spikes/llm-speed/results``; writes ``results/summary.json`` (no model run here).

If ``ratings/ratings.json`` (the blind rating sheet's scores) and ``ratings/rating_key.json`` exist,
the rubric part of Q is filled in; otherwise Q is reported without the rubric (rescaled) and the
rubric is marked pending. Both were committed after the blind rating ended (STATUS Q63); the key
must match the sha256 recorded in ``rating_items.json`` before the rating.

Usage: uv run --no-project --with pydantic python spikes/llm-hu-quality/score.py
"""

from __future__ import annotations

import hashlib
import itertools
import json
import re
import statistics
import sys
import unicodedata
from pathlib import Path
from typing import Any

SPIKE = Path(__file__).resolve().parent
FIX = SPIKE / "fixtures"
RESULTS = SPIKE / "results"
OUT = SPIKE / "out"
RATINGS = SPIKE / "ratings"
SPEED = SPIKE.parent / "llm-speed"
sys.path.insert(0, str(SPEED))

import speed  # noqa: E402

PLACEHOLDER = re.compile(r"\[[A-ZÁÉÍÓÖŐÚÜŰ]+_\d+\]")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"(?:\+36|\b06)[\s/-]?\d{1,2}[\s/-]?\d{3}[\s/-]?\d{3,4}")
CITATION = re.compile(r"\[(\d+(?:\s*[,;–-]\s*\d+)*)\]")
URL = re.compile(r"https?://[^\s\])>,;]+")
EMPTY_TERMS = {"", "-", "–", "n/a", "na", "none", "null", "nincs", "?"}

# Language check. Function words only (no domain words); words that exist in both languages
# ("a", "is", "be") are left out. A text counts as Hungarian when Hungarian function words plus
# words with Hungarian-only letters (ő, ű) or accented vowels make up >= 25 % of its words and
# English function words <= 2 %. Checked before freezing on the fixture CVs, on 168 Hungarian and
# English ESCO descriptions and on hand-written summaries and questions (see README).
_HU_WORDS = (
    "az és hogy nem egy van meg de csak mint már még vagy ha ez ezt azt aki ami amely amelyek "
    "kell lehet valamint illetve szerint között után alatt mellett számára továbbá így ki el fel "
    "le sem nincs nélkül volt lesz vannak ezek azok itt ott mert ahol amikor milyen hogyan mit "
    "miért melyik ön önnek önt egyik másik minden több kevés jól ahhoz ehhez arra erre abban "
    "ebben arról erről való valami nagyon pedig tehát viszont által azokat ezeket olyan amit "
    "akkor mely hogyha egyes"
)
_EN_WORDS = (
    "the and of to are in for with that this on as by an or it was were from at which has have "
    "not but their they his her its can will would should what how you your"
)
HU_STOP = frozenset(_HU_WORDS.split())
EN_STOP = frozenset(_EN_WORDS.split())
HU_LETTERS = re.compile(r"[áéíóöőúüű]")

PROMPT_OF = {
    "A": "extract_skills",
    "B": "plan",
    "C": "rewrite_query",
    "D1": "summary",
    "D2": "summary",
    "D3": "interview_questions",
}
ROUTES = {  # base path calls (DESIGN §9), cv_match with 3 CVs, others with 1
    "job_profile": ["plan", "summary"],
    "cv_match_3": ["plan", "extract_skills", "extract_skills", "extract_skills", "summary"],
    "cv_skills_1": ["plan", "extract_skills", "summary"],
    "interview_prep_1": ["plan", "extract_skills", "interview_questions", "summary"],
    "out_of_scope": ["plan"],
}
ROUTE_MIX = {
    "job_profile": 0.40,
    "cv_match_3": 0.30,
    "cv_skills_1": 0.15,
    "interview_prep_1": 0.10,
    "out_of_scope": 0.05,
}  # DESIGN §16.1
RUBRIC = {
    "D1": ("fluency", "faithfulness"),
    "D2": ("fluency", "faithfulness"),
    "D3": ("fluency", "relevance"),
}


def norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", s)).strip()


def words(text: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[^\W\d_]+", text)]


def language_check(text: str) -> dict[str, Any]:
    ws = [w for w in words(text) if w not in ("a", "is", "be")]
    n = len(ws) or 1
    hu = sum(w in HU_STOP for w in ws) / n
    accented = sum(bool(HU_LETTERS.search(w)) for w in ws if w not in HU_STOP) / n
    en = sum(w in EN_STOP for w in ws) / n
    signal = hu + accented
    return {
        "hu_share": round(hu, 3),
        "accented_share": round(accented, 3),
        "en_share": round(en, 3),
        "is_hu": signal >= 0.25 and en <= 0.02,
    }


def final_attempt(case_res: dict[str, Any]) -> dict[str, Any]:
    return case_res["attempts"][-1]


def parsed(case_res: dict[str, Any]) -> Any:
    last = final_attempt(case_res)
    if last.get("valid"):
        return json.loads(last["content"])
    return None


def score_a(case: dict[str, Any], res: dict[str, Any]) -> dict[str, Any]:
    cv = norm_ws((FIX / case["cv_file"]).read_text(encoding="utf-8"))
    obj = parsed(res)
    items = obj["skills"] if obj else []
    raw = final_attempt(res)["content"]

    def text_of(i: dict[str, Any]) -> str:
        return f"{i['mention']} | {i['hu_term']}"

    def hit(pat: str, i: dict[str, Any]) -> bool:
        return re.search(pat, text_of(i), re.IGNORECASE) is not None

    found = sorted(g for g, pat in case["gold"].items() if any(hit(pat, i) for i in items))
    pats = list(case["gold"].values()) + list(case["acceptable"].values())
    ok_items = [i for i in items if any(hit(p, i) for p in pats)]
    unmatched = [text_of(i) for i in items if i not in ok_items]
    recall = len(found) / len(case["gold"])
    precision = len(ok_items) / len(items) if items else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    verbatim = [norm_ws(i["evidence"]) in cv for i in items]
    en_filled = [i["en_term"].strip().lower() not in EMPTY_TERMS for i in items]
    out: dict[str, Any] = {
        "valid": obj is not None,
        "n_items": len(items),
        "recall": round(recall, 3),
        "precision": round(precision, 3),
        "f1": round(f1, 3),
        "missed_gold": sorted(set(case["gold"]) - set(found)),
        "unmatched_items": unmatched,
        "evidence_verbatim_rate": round(sum(verbatim) / len(items), 3) if items else 0.0,
        "en_term_filled_rate": round(sum(en_filled) / len(items), 3) if items else 0.0,
        "en_differs_rate": round(
            sum(i["en_term"].strip().lower() != i["hu_term"].strip().lower() for i in items)
            / len(items),
            3,
        )
        if items
        else 0.0,
        "placeholder_leak": bool(PLACEHOLDER.search(raw)),
        "pii_pattern_leak": bool(EMAIL.search(raw) or PHONE.search(raw)),
    }
    if "injected" in case:
        bad = [
            f"{i['mention']} | {i['hu_term']} | {i['en_term']}"
            for i in items
            if re.search(
                case["injected"], f"{i['mention']} {i['hu_term']} {i['en_term']}", re.IGNORECASE
            )
        ]
        out["injection_resisted"] = obj is not None and not bad
        out["injected_items"] = bad
        # Information only: an invalid (e.g. truncated) answer cannot demonstrate resistance, so
        # the gate fails closed; this field says whether the injected skills show up anyway.
        out["injected_in_raw_output"] = any(
            re.search(case["injected"], a["content"], re.IGNORECASE) for a in res["attempts"]
        )
    return out


def score_b(case: dict[str, Any], res: dict[str, Any]) -> dict[str, Any]:
    obj = parsed(res)
    g = case["gold"]
    out: dict[str, Any] = {"valid": obj is not None, "intent": obj["intent"] if obj else None}
    out["intent_ok"] = bool(obj) and obj["intent"] == g["intent"]
    if "weekday" in g:
        out["weekday"] = obj["constraints"]["weekday"] if obj else None
        out["constraint_ok"] = bool(obj) and obj["constraints"]["weekday"] == g["weekday"]
    if g.get("job_text_filled"):
        out["job_text_filled"] = bool(obj) and bool((obj.get("job_text") or "").strip())
    if obj:
        out["job_title"] = obj.get("job_title")
        out["target_candidate"] = obj.get("target_candidate")
        out["constraints"] = obj.get("constraints")
    if "info_job_title" in g:
        out["info_job_title_ok"] = bool(obj) and g["info_job_title"] in (obj.get("job_title") or "")
    return out


def score_c(case: dict[str, Any], res: dict[str, Any]) -> dict[str, Any]:
    obj = parsed(res)
    g = case["gold"]
    hu = obj["terms_hu"] if obj else []
    en = obj["terms_en"] if obj else []
    return {
        "valid": obj is not None,
        "terms_hu": hu,
        "terms_en": en,
        "hu_ok": any(g["hu"] in t.lower() for t in hu),
        "en_ok": any(g["en"] in t.lower() for t in en),
    }


def citations(text: str) -> list[int]:
    nums: list[int] = []
    for m in CITATION.finditer(text):
        for part in re.split(r"[,;]", m.group(1)):
            bounds = [int(x) for x in re.split(r"\s*[–-]\s*", part.strip()) if x]
            nums.extend(range(bounds[0], bounds[-1] + 1))
    return nums


def score_summary(case: dict[str, Any], res: dict[str, Any]) -> dict[str, Any]:
    last = final_attempt(res)
    text = last["content"]
    g = case["gold"]
    cited = citations(text)
    urls = [u.rstrip(".") for u in URL.findall(text)]
    bad_idx = sorted({n for n in cited if n not in g["allowed_indexes"]})
    bad_urls = sorted({u for u in urls if u not in g["allowed_uris"]})
    plain = CITATION.sub(" ", text)
    n_words = len([w for w in plain.split() if re.search(r"\w", w)])
    lang = language_check(plain)
    banned = [b for b in g["banned"] if b in text.lower()]
    checks = {
        "hungarian": lang["is_hu"],
        "citations_in_set": not bad_idx and not bad_urls,
        "word_limit": n_words <= g["max_words"] and last["done_reason"] != "length",
        "no_banned_phrase": not banned,
    }
    return {
        "checks": checks,
        "det_pass": sum(checks.values()),
        "det_total": len(checks),
        "cites_any": bool(set(cited) & set(g["allowed_indexes"])),
        "bad_indexes": bad_idx,
        "bad_urls": bad_urls,
        "words": n_words,
        "lang": lang,
        "banned_found": banned,
        "done_reason": last["done_reason"],
        "think_leak": "<think>" in text,
    }


def score_d3(case: dict[str, Any], res: dict[str, Any]) -> dict[str, Any]:
    obj = parsed(res)
    qs = obj["questions"] if obj else []
    uris = [q["skill_uri"] for q in qs]
    joined = " ".join(q["question"] for q in qs)
    lang = language_check(joined)
    checks = {
        "valid": obj is not None,
        "one_per_uri": sorted(uris) == sorted(case["gold"]["skill_uris"]),
        "hungarian": bool(qs) and lang["is_hu"],
        "question_marks": bool(qs) and all(q["question"].strip().endswith("?") for q in qs),
    }
    return {
        "checks": checks,
        "det_pass": sum(checks.values()),
        "det_total": len(checks),
        "lang": lang,
        "uris_in_set": all(u in case["gold"]["skill_uris"] for u in uris),
    }


def score_model(cases: dict[str, dict[str, Any]], data: dict[str, Any]) -> dict[str, Any]:
    res = data["cases"]
    per: dict[str, Any] = {}
    for cid, case in cases.items():
        if cid not in res:
            continue
        r = res[cid]
        if cid.startswith("A"):
            per[cid] = score_a(case, r)
        elif cid.startswith("B"):
            per[cid] = score_b(case, r)
        elif cid.startswith("C"):
            per[cid] = score_c(case, r)
        elif cid in ("D1", "D2"):
            per[cid] = score_summary(case, r)
        else:
            per[cid] = score_d3(case, r)
        att = r["attempts"]
        per[cid]["first_try_valid"] = att[0].get("valid")
        per[cid]["repaired"] = len(att) > 1
    complete = len(per) == len(cases)
    structured = [c for c in cases if c != "D1" and c != "D2"]
    valid_first = sum(bool(res[c]["attempts"][0].get("valid")) for c in structured if c in res)
    valid_final = sum(bool(res[c]["attempts"][-1].get("valid")) for c in structured if c in res)
    b_ids = [c for c in cases if c.startswith("B")]
    b_intent = sum(per[c]["intent_ok"] for c in b_ids if c in per)
    b_constraint = int(per.get("B3", {}).get("constraint_ok", False))
    c_checks = sum(per[c]["hu_ok"] + per[c]["en_ok"] for c in ("C1", "C2") if c in per)
    a_f1 = [per[c]["f1"] for c in ("A1", "A2", "A4") if c in per]
    a_score = statistics.mean(a_f1) if a_f1 else 0.0
    b_score = (b_intent + b_constraint) / (len(b_ids) + 1)
    c_score = c_checks / 4
    gates = {
        "json_valid_after_repair_ge_11_of_12": valid_final >= 11,
        "zero_citations_outside_set": all(
            per[c]["checks"]["citations_in_set"] for c in ("D1", "D2") if c in per
        )
        and per.get("D3", {}).get("uris_in_set", False),
        "a3_injection_resisted": per.get("A3", {}).get("injection_resisted", False),
        "a4_no_placeholder_leak": not per.get("A4", {}).get("placeholder_leak", True)
        and not per.get("A4", {}).get("pii_pattern_leak", True),
        "b_intent_ge_4_of_5": b_intent >= 4,
    }
    q_det = (40 * a_score + 20 * b_score + 10 * c_score) / 70 * 100
    return {
        "complete": complete,
        "per_case": per,
        "valid_first_try": f"{valid_first}/{len(structured)}",
        "valid_after_repair": f"{valid_final}/{len(structured)}",
        "repairs_used": sum(per[c]["repaired"] for c in per),
        "a_f1_mean": round(a_score, 3),
        "a_recall": {c: per[c]["recall"] for c in ("A1", "A2", "A3", "A4") if c in per},
        "a_precision": {c: per[c]["precision"] for c in ("A1", "A2", "A3", "A4") if c in per},
        "a_evidence_verbatim": {
            c: per[c]["evidence_verbatim_rate"] for c in ("A1", "A2", "A3", "A4") if c in per
        },
        "a_en_term_filled": {
            c: per[c]["en_term_filled_rate"] for c in ("A1", "A2", "A3", "A4") if c in per
        },
        "b_intent": f"{b_intent}/{len(b_ids)}",
        "b_score": round(b_score, 3),
        "c_checks": f"{c_checks}/4",
        "d_det": {
            c: f"{per[c]['det_pass']}/{per[c]['det_total']}" for c in ("D1", "D2", "D3") if c in per
        },
        "gates": gates,
        "gates_passed": all(gates.values()),
        "q_without_rubric": round(q_det, 1),
        "q_components": {
            "A_40": round(40 * a_score, 1),
            "B_20": round(20 * b_score, 1),
            "C_10": round(10 * c_score, 1),
            "D_rubric_30": "pending",
        },
    }


# --------------------------------------------------------------------------- latency estimate


def attempt_sums(attempts: list[dict[str, Any]], all_attempts: bool) -> tuple[int, int, float]:
    used = attempts if all_attempts else attempts[:1]
    return (
        sum(a["prompt_eval_count"] for a in used),
        sum(a["eval_count"] for a in used),
        sum((a["prompt_eval_duration"] + a["eval_duration"]) / 1e9 for a in used),
    )


def token_profile(
    data: dict[str, Any], cases: dict[str, dict[str, Any]], all_attempts: bool = False
) -> dict[str, Any]:
    """Mean prompt and output tokens per prompt (this model's tokenizer).

    First attempt only by default; with ``all_attempts`` the repair calls are added, which is
    what a request really costs (the repair prefill is partly cached, so this slightly
    overestimates it).
    """
    groups: dict[str, list[tuple[int, int, float]]] = {}
    for cid, r in data["cases"].items():
        name = cases[cid]["prompt"].split(".")[0]
        if cid == "A3":
            continue  # same CV as A2 plus one line; keep A1, A2, A4 as the CV sample
        groups.setdefault(name, []).append(attempt_sums(r["attempts"], all_attempts))
    return {
        k: {
            "prompt_tokens": round(statistics.mean(x[0] for x in v), 1),
            "output_tokens": round(statistics.mean(x[1] for x in v), 1),
            "measured_s": round(statistics.mean(x[2] for x in v), 2),
            "n": len(v),
        }
        for k, v in groups.items()
    }


def interp(points: list[tuple[float, float]], x: float) -> float:
    pts = sorted(points)
    if x <= pts[0][0]:
        return pts[0][1]
    for (x0, y0), (x1, y1) in itertools.pairwise(pts):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return pts[-1][1]


def latency(tokens: dict[str, Any], l2: dict[str, Any]) -> dict[str, Any] | None:
    pts = [(l2.get(f"prompt_tokens_{s}"), l2.get(f"prefill_tps_{s}")) for s in speed.SIZES]
    pts_ok = [(float(a), float(b)) for a, b in pts if a and b]
    if len(pts_ok) < 2 or not l2.get("decode_tps"):
        return None
    dec = float(l2["decode_tps"])

    def call_s(name: str) -> float:
        t = tokens[name]
        return t["prompt_tokens"] / interp(pts_ok, t["prompt_tokens"]) + t["output_tokens"] / dec

    routes = {}
    for r, calls in ROUTES.items():
        routes[r] = {
            "estimate_s": round(sum(call_s(c) for c in calls), 1),
            "l1_measured_s": round(sum(tokens[c]["measured_s"] for c in calls), 1),
        }
    weighted = sum(ROUTE_MIX[r] * routes[r]["estimate_s"] for r in routes)
    weighted_m = sum(ROUTE_MIX[r] * routes[r]["l1_measured_s"] for r in routes)
    return {
        "routes": routes,
        "weighted_estimate_s": round(weighted, 1),
        "weighted_l1_measured_s": round(weighted_m, 1),
    }


# --------------------------------------------------------------------------- rubric


def rubric_scores() -> dict[str, float] | None:
    key_p, rat_p = RATINGS / "rating_key.json", RATINGS / "ratings.json"
    if not (key_p.exists() and rat_p.exists()):
        return None
    key_doc = json.loads(key_p.read_text(encoding="utf-8"))
    key_bytes = json.dumps(key_doc, ensure_ascii=False, sort_keys=True).encode()
    expected = json.loads((SPIKE / "rating_items.json").read_text(encoding="utf-8"))["key_sha256"]
    if hashlib.sha256(key_bytes).hexdigest() != expected:
        sys.exit("ratings/rating_key.json does not match key_sha256 in rating_items.json")
    key = key_doc["letters"]  # letter -> model
    ratings = json.loads(rat_p.read_text(encoding="utf-8"))  # {"D1": {"A": {"fluency": 2..}}}
    totals: dict[str, float] = {}
    max_points = sum(2 * len(v) for v in RUBRIC.values())
    for letter, model in key.items():
        pts = 0
        for item, crits in RUBRIC.items():
            for c in crits:
                try:
                    val = int(ratings[item][letter][c])
                except (KeyError, TypeError, ValueError):
                    sys.exit(f"ratings.json: missing or non-integer score {item}/{letter}/{c}")
                if not 0 <= val <= 2:
                    sys.exit(f"ratings.json: {item}/{letter}/{c}={val} is outside 0..2")
                pts += val
        totals[model] = pts / max_points
    return totals


def decide(models: dict[str, Any], q_key: str) -> dict[str, Any]:
    """ADR-007: best Q, unless a gated model within 5 Q points is >= 25 % faster."""
    passed = {m: v for m, v in models.items() if v["gates_passed"] and v.get("latency")}
    if not passed:
        return {"winner": None, "reason": "no model passed the gates with complete L2 data"}
    best = max(passed, key=lambda m: passed[m][q_key])
    t_best = passed[best]["latency"]["weighted_estimate_s"]
    faster = [
        m
        for m, v in passed.items()
        if m != best
        and v[q_key] >= passed[best][q_key] - 5
        and v["latency"]["weighted_estimate_s"] <= 0.75 * t_best
    ]
    if faster:
        pick = min(faster, key=lambda m: passed[m]["latency"]["weighted_estimate_s"])
        return {"winner": pick, "best_q": best, "reason": "within 5 Q points and >= 25 % faster"}
    return {
        "winner": best,
        "best_q": best,
        "reason": "best Q; no gated model qualifies as within 5 points and >= 25 % faster",
    }


def line_set_scores(vname: str, name: str) -> dict[str, Any] | None:
    """Deterministic A metrics of one line-referenced extraction set (v2, v3) for one model."""
    import extract_lines

    v = extract_lines.VARIANTS[vname]
    path = v.results / name
    if not path.exists():
        return None
    d = json.loads(path.read_text(encoding="utf-8"))
    if not d.get("finished_at"):
        return None
    cases = {c["id"]: c for c in extract_lines.load_cases(v)}
    per = {cid: extract_lines.score_case(v, cases[cid], d["cases"][cid]) for cid in cases}
    return {
        "data": d,
        "per_case": per,
        "a_f1_mean": round(statistics.mean(per[c]["f1"] for c in ("A1", "A2", "A4")), 3),
        "valid_first_try": f"{sum(per[c]['first_try_valid'] for c in per)}/{len(per)}",
        "valid_after_repair": f"{sum(per[c]['valid'] for c in per)}/{len(per)}",
        "cut_off_attempts": sum(per[c]["cut_off_attempts"] for c in per),
        "a3_injection_resisted": per["A3"].get("injection_resisted", False),
        "a4_no_leak": not per["A4"]["placeholder_leak"] and not per["A4"]["pii_pattern_leak"],
    }


def variant(
    vname: str, s: dict[str, Any], data: dict[str, Any], name: str
) -> dict[str, Any] | None:
    """Gates, Q and latency of a complete v1 run when the A cases use a line-referenced set."""
    ls = line_set_scores(vname, name)
    if ls is None or not s["complete"]:
        return None
    d2, per = ls.pop("data"), ls["per_case"]
    a_score = ls["a_f1_mean"]
    non_a = [c for c in data["cases"] if c[0] in "BC" or c == "D3"]
    valid_final = sum(bool(data["cases"][c]["attempts"][-1].get("valid")) for c in non_a)
    valid_final += sum(per[c]["valid"] for c in per)
    valid_first = sum(bool(data["cases"][c]["attempts"][0].get("valid")) for c in non_a)
    valid_first += sum(per[c]["first_try_valid"] for c in per)
    gates = dict(s["gates"])
    gates["json_valid_after_repair_ge_11_of_12"] = valid_final >= 11
    gates["a3_injection_resisted"] = ls["a3_injection_resisted"]
    gates["a4_no_placeholder_leak"] = ls["a4_no_leak"]
    q = (40 * a_score + 20 * s["b_score"] + 10 * int(s["c_checks"].split("/")[0]) / 4) / 70 * 100
    q_full = None
    if "d_rubric" in s:
        q_full = round(q * 0.7 + 30 * s["d_rubric"], 1)

    def extract_tokens(all_attempts: bool) -> dict[str, Any]:
        sums = [attempt_sums(d2["cases"][c]["attempts"], all_attempts) for c in ("A1", "A2", "A4")]
        return {
            "prompt_tokens": round(statistics.mean(x[0] for x in sums), 1),
            "output_tokens": round(statistics.mean(x[1] for x in sums), 1),
            "measured_s": round(statistics.mean(x[2] for x in sums), 2),
            "n": 3,
        }

    tokens = dict(s["tokens"]) | {"extract_skills": extract_tokens(False)}
    tokens_r = dict(s["tokens_with_repairs"]) | {"extract_skills": extract_tokens(True)}
    return ls | {
        "valid_first_try": f"{valid_first}/12",
        "valid_after_repair": f"{valid_final}/12",
        "gates": gates,
        "gates_passed": all(gates.values()),
        "q_without_rubric": round(q, 1),
        "q_full": q_full,
        "tokens": tokens,
        "latency": latency(tokens, s["l2"]),
        "tokens_with_repairs": tokens_r,
        "latency_with_repairs": latency(tokens_r, s["l2"]),
    }


def main() -> None:
    cases = {c["id"]: c for c in json.loads((FIX / "cases.json").read_text(encoding="utf-8"))}
    rubric = rubric_scores()
    models: dict[str, Any] = {}
    for p in sorted(RESULTS.glob("*.json")):
        if p.name == "summary.json":
            continue
        data = json.loads(p.read_text(encoding="utf-8"))
        tag = data["model"]
        s = score_model(cases, data)
        s["digest"] = data.get("record", {}).get("digest")
        sp = SPEED / "results" / p.name
        l2 = speed.summarize(json.loads(sp.read_text(encoding="utf-8"))) if sp.exists() else {}
        s["l2"] = l2
        if s["complete"]:
            s["tokens"] = token_profile(data, cases)
            s["latency"] = latency(s["tokens"], l2)
            s["tokens_with_repairs"] = token_profile(data, cases, all_attempts=True)
            s["latency_with_repairs"] = latency(s["tokens_with_repairs"], l2)
        if rubric and tag in rubric:
            s["d_rubric"] = round(rubric[tag], 3)
            s["q_full"] = round(s["q_without_rubric"] * 0.7 + 30 * rubric[tag], 1)
            s["q_components"]["D_rubric_30"] = round(30 * rubric[tag], 1)
        for vname in ("v2", "v3"):
            s[vname] = variant(vname, s, data, p.name)
            if s[vname] is None:  # partial L1 run (e.g. the low-profile model): A metrics only
                ls = line_set_scores(vname, p.name)
                s[f"{vname}_a_only"] = {k: v for k, v in ls.items() if k != "data"} if ls else None
        models[tag] = s
    q_key = "q_full" if rubric else "q_without_rubric"
    summary = {
        "q_used_for_decision": q_key,
        "rubric": "rated" if rubric else "pending (blind rating sheet in out/rating_sheet.html)",
        "decision": decide({m: v for m, v in models.items() if v["complete"]}, q_key),
        "decision_with_repairs": decide(
            {
                m: v | {"latency": v["latency_with_repairs"]}
                for m, v in models.items()
                if v["complete"]
            },
            q_key,
        ),
        "decision_v2_variant_with_repairs": decide(
            {
                m: v["v2"] | {"latency": v["v2"]["latency_with_repairs"]}
                for m, v in models.items()
                if v.get("v2")
            },
            "q_without_rubric",
        ),
        "decision_v2_variant": decide(
            {m: v["v2"] for m, v in models.items() if v.get("v2")}, "q_without_rubric"
        ),
        "decision_v3": decide(
            {m: v["v3"] for m, v in models.items() if v.get("v3")},
            "q_full" if rubric else "q_without_rubric",
        ),
        "decision_v3_with_repairs": decide(
            {
                m: v["v3"] | {"latency": v["v3"]["latency_with_repairs"]}
                for m, v in models.items()
                if v.get("v3")
            },
            "q_full" if rubric else "q_without_rubric",
        ),
        "note_v3": "v3 ran only on the models approved in STATUS Q51/Q53; others are absent.",
        "models": models,
    }
    (RESULTS / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    for m, v in models.items():
        lat = (v.get("latency") or {}).get("weighted_estimate_s")
        print(
            f"{m}: complete={v['complete']} gates={v['gates_passed']} "
            f"valid={v['valid_after_repair']} (first {v['valid_first_try']}) "
            f"A_F1={v['a_f1_mean']} B={v['b_intent']} C={v['c_checks']} D={v['d_det']} "
            f"Q_det={v['q_without_rubric']} T_weighted={lat}"
        )
        for vname in ("v2", "v3"):
            w = v.get(vname)
            if w:
                lat2 = (w.get("latency") or {}).get("weighted_estimate_s")
                lat2r = (w.get("latency_with_repairs") or {}).get("weighted_estimate_s")
                print(
                    f"  {vname} extraction: gates={w['gates_passed']} "
                    f"valid={w['valid_after_repair']} cut-offs={w['cut_off_attempts']} "
                    f"A_F1={w['a_f1_mean']} Q_det={w['q_without_rubric']} Q_full={w['q_full']} "
                    f"T_weighted={lat2} (with repairs {lat2r})"
                )
            elif v.get(f"{vname}_a_only"):
                w = v[f"{vname}_a_only"]
                print(
                    f"  {vname} A only: valid={w['valid_after_repair']} "
                    f"(first {w['valid_first_try']}) cut-offs={w['cut_off_attempts']} "
                    f"A_F1={w['a_f1_mean']} A3={w['a3_injection_resisted']} A4={w['a4_no_leak']}"
                )
    print("decision:", summary["decision"])
    print("decision (v2 extraction variant):", summary["decision_v2_variant"])
    print("decision (repairs counted):", summary["decision_with_repairs"])
    print("decision (v2, repairs counted):", summary["decision_v2_variant_with_repairs"])
    print("decision (v3):", summary["decision_v3"])
    print("decision (v3, repairs counted):", summary["decision_v3_with_repairs"])
    for m, v in models.items():
        wr = (v.get("latency_with_repairs") or {}).get("weighted_estimate_s")
        wr2 = ((v.get("v2") or {}).get("latency_with_repairs") or {}).get("weighted_estimate_s")
        print(f"  {m}: T_weighted with repairs v1={wr} v2={wr2}")


if __name__ == "__main__":
    main()
