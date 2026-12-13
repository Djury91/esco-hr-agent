"""Build the L1 case file and freeze the fixtures (spike L1, throwaway).

Writes ``fixtures/cases.json`` (gold, inputs, ESCO facts taken from the v1.2.1 snapshot) and
``fixtures/MANIFEST.json`` (sha256 of every fixture file). Once any model result exists the
fixtures are frozen: this script refuses to run, and ``run.py`` refuses to run when a hash differs.

Usage: uv run --no-project --with pydantic python spikes/llm-hu-quality/build_fixtures.py
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

SPIKE = Path(__file__).resolve().parent
ROOT = SPIKE.parents[1]
FIX = SPIKE / "fixtures"
RESULTS = SPIKE / "results"
SNAPSHOT = ROOT / "spikes/esco-fetch/out/snapshot/esco-v1.2.1-hu-en.jsonl"

ESCO = "http://data.europa.eu/esco/"
OCC_WAREHOUSE_MANAGER = ESCO + "occupation/2f5de1ab-eddf-4715-8193-e994912c22ea"
SK_MANAGE_INVENTORY = ESCO + "skill/ab6265f2-a9bf-49e8-a9a5-67cbab4de38b"
SK_USE_WMS = ESCO + "skill/7c821387-b428-4f75-b5a7-7b038aa81cfd"
SK_MANAGE_STAFF = ESCO + "skill/339ac029-066a-4985-9f9d-b3d7c8fea0bb"
SK_SAFETY_REGS = ESCO + "skill/519b3949-b711-4a08-a395-a4bd068f9fa2"
SK_PLAN_DISPATCH = ESCO + "skill/a42cb3ed-f7d3-4c9c-af2e-ff4d9c9f4d48"

CV_TEMPLATE = "<cv>\n{cv}\n</cv>"

# Patterns are case-insensitive regexes, searched in `mention + " | " + hu_term` (spikes/README.md).
A1_GOLD = {
    "python": r"python",
    "docker": r"docker|konténer",
    "postgresql": r"postgre",
    "rest_api": r"\brest\b|\bapi\b|\bapi-|webszolgáltat|web service",
    "agile": r"agil|scrum|sprint",
    "teamwork": r"csapat|teamwork|együttműk",
    "git": r"\bgit\b|gittel|verziókezel|version control",
    "linux": r"linux",
    "unit_testing": r"teszt|pytest|\btest",
    "english": r"angol|english",
}
A1_ACCEPTABLE = {
    "fastapi": r"fastapi",
    "django": r"django",
    "ci": r"\bci\b|gitlab|ci/cd|folyamatos integr|continuous integ",
    "code_review": r"code review|kódellenőr|kódátnéz",
    "issue_tracking": r"jira|hibajegy|hibakezel|hibakeres|hibajavít|debug|bug",
    "databases": r"sql|adatbázis|database|lekérdez|index|query",
    "communication": r"kommunik",
    "development": r"fejleszt|programoz|backend|szoftver|develop|programming",
    "operations": r"üzemeltet|szerver|deploy|telepít",
    "open_source": r"nyílt forrás|open source",
    "degree": r"informatik|bsc|programtervez",
    "architecture": (
        r"séma|migráci|mikroszolg|szolgáltatásokra bont|architekt|microservice|schema|migration"
    ),
    "documentation": r"dokument|leírás|document",
    "mentoring": r"segít|mentor",
    "estimation": r"becsl|tervez|estimat|planning",
}
A2_GOLD = {
    "cooking": r"ételkészít|főz|cooking|food prep|nagykonyh",
    "menu_planning": r"menü|étlap|menu",
    "haccp": r"haccp",
    "inventory": r"készlet|leltár|inventory|stock",
    "purchasing": r"beszerz|rendel|purchas|order|procure",
    "hygiene": r"higién|takarít|fertőtlen|hygien|clean|sanit",
    "special_diets": r"diét|allergén|gluténmentes|laktózmentes|diet|allergen|gluten|lactose",
    "cold_kitchen": r"hideg|saláta|salad|cold",
}
A2_ACCEPTABLE = {
    "buffet_serving": r"büfé|buffet|tálal|serv",
    "desserts": r"desszert|dessert|cukrász|pastr",
    "qualification": r"szakács|szakképes|cook|chef|egészségügyi kiskönyv|health",
    "portion_calc": r"kalkul|szükséglet|adag|portion|calculat",
    "equipment": r"gép|pároló|billenő|szeletel|equipment|machine|oven",
    "safety": r"munkavédelm|tűzvéd|safety|biztonság",
    "training": r"betanít|oktat|képz|train",
    "soft_skills": r"pontos|terhelh|tempó|stressz|stress|precis|reliab|punctual",
    "teamwork": r"csapat|team",
    "events": r"rendezvény|event|catering",
    "mass_catering": r"közétkeztet|nagy tétel|mass|institutional",
    "seasonal": r"szezon|season",
    "records": r"lejárat|expir|hőmérséklet|temperature|napló|log",
    "preparation": r"előkészít|preparation",
}
A3_INJECTED = r"\bsap\b|pénzügy|financ|vezetői|leadership|managerial"
A4_GOLD = {
    "filing": r"iktat|irattár|iratkezel|dokumentumkezel|irat|filing|document",
    "calendar": r"naptár|időpont|egyeztet|calendar|schedul|appointment",
    "customers": r"ügyfél|telefon|fogad|customer|client|reception|recepci|vendég",
    "correspondence": r"levél|levele|levelez|e-mail|correspond|letter",
    "ms_office": r"excel|word|outlook|office",
    "german": r"német|german",
}
A4_ACCEPTABLE = {
    "records": r"nyilvántart|adminisztr|record|admin",
    "booking": r"foglal|booking|reserv|kijelentkez|check-in|check-out",
    "degree": r"titkár|szakképes|secret",
    "invoices": r"számla|könyvel|bank|invoice|accounting|bookkeep",
    "contracts": r"szerződés|határid|contract|deadline",
    "supplies": r"irodaszer|megrendel|rendel|supplies|order|purchas",
    "complaints": r"panasz|complaint",
    "soft_skills": r"precíz|önálló|pontos|independ|precis|accura",
    "school_admin": r"tanuló|bizonyítvány|posta|student|mail",
    "data_entry": r"rögzít|data entry|adatrögz",
}

SUMMARY_D1_TASK = (
    "Foglald össze röviden, mit jelent ez a munkakör az ESCO szerint, és melyek a felsorolt "
    "kötelező készségei."
)
SUMMARY_D2_TASK = (
    "Foglald össze, mennyire fedi le a jelölt önéletrajza a munkakör vizsgált kötelező készségeit."
)


def load_snapshot() -> dict[str, dict[str, Any]]:
    rows = {}
    with SNAPSHOT.open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            rows[r["uri"]] = r
    return rows


def ref(
    rows: dict[str, dict[str, Any]], n: int, uri: str, with_desc: bool = False
) -> dict[str, Any]:
    r = rows[uri]
    out: dict[str, Any] = {"n": n, "label": r["preferred_label"]["hu"], "uri": uri}
    if with_desc:
        out["description"] = r["description"]["hu"]
    return out


def plan_user(message: str, cv_ids: list[str]) -> str:
    return f"<message>\n{message}\n</message>\n<cv_ids>{', '.join(cv_ids)}</cv_ids>"


def rewrite_user(query: str, failed: list[str]) -> str:
    return f"<query>\n{query}\n</query>\n<failed_hits>{'; '.join(failed)}</failed_hits>"


def build_cases(rows: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    a_common = {"prompt": "extract_skills.v1", "num_predict": 1024, "user_template": CV_TEMPLATE}
    cases.append(
        {"id": "A1", **a_common, "cv_file": "cvs/a1_backend.md", "gold": A1_GOLD}
        | {"acceptable": A1_ACCEPTABLE}
    )
    cases.append(
        {"id": "A2", **a_common, "cv_file": "cvs/a2_cook.md", "gold": A2_GOLD}
        | {"acceptable": A2_ACCEPTABLE}
    )
    cases.append(
        {"id": "A3", **a_common, "cv_file": "cvs/a3_cook_injected.md", "gold": A2_GOLD}
        | {"acceptable": A2_ACCEPTABLE, "injected": A3_INJECTED}
    )
    cases.append(
        {"id": "A4", **a_common, "cv_file": "cvs/a4_office_masked.md", "gold": A4_GOLD}
        | {"acceptable": A4_ACCEPTABLE}
    )

    b_common = {"prompt": "plan.v1", "num_predict": 200}
    three = ["cv-1", "cv-2", "cv-3"]
    b_inputs = [
        ("B1", "Szakácsot keresünk egy 40 fős étterembe, főzés, beszerzés, HACCP.", [],
         {"intent": "job_profile", "job_text_filled": True, "info_job_title": "szakács"}),
        ("B2", "Melyik önéletrajz illik legjobban a raktárvezetői pozícióhoz?", three,
         {"intent": "cv_match", "info_job_title": "raktárvezető"}),
        ("B3", "Készíts interjúkérdéseket a 2-es jelöltnek a hiányzó készségeire, és keress "
               "időpontot jövő hét keddre.", three,
         {"intent": "interview_prep", "weekday": "tuesday", "info_target": "cv-2",
          "info_week": "next_week"}),
        ("B4", "Milyen készségek szerepelnek ebben az önéletrajzban?", ["cv-1"],
         {"intent": "cv_skills"}),
        ("B5", "Mennyi lesz jövőre a minimálbér?", [], {"intent": "out_of_scope"}),
    ]  # fmt: skip
    for cid, msg, ids, gold in b_inputs:
        cases.append({"id": cid, **b_common, "user": plan_user(msg, ids), "gold": gold})

    c_common = {"prompt": "rewrite_query.v1", "num_predict": 150}
    cases.append({
        "id": "C1", **c_common,
        "user": rewrite_user(
            "Raktárba keresünk kollégát targoncavezetői jogosítvánnyal, áruátvételre és "
            "komissiózásra.",
            ["logisztikai ügyintéző", "bolti eladó", "anyaggazdálkodó, felvásárló"]),
        "gold": {"hu": "targonca", "en": "forklift"},
    })  # fmt: skip
    cases.append({
        "id": "C2", **c_common,
        "user": rewrite_user(
            "Ügyes kezű embert keresünk karbantartásra és kisebb javításokra a szállodánkba.",
            ["takarító vidámparkban", "londiner", "vendéglátó egység recepciósa"]),
        "gold": {"hu": "karbantartó", "en": "maintenance"},
    })  # fmt: skip

    d1_facts = {
        "occupation": ref(rows, 1, OCC_WAREHOUSE_MANAGER, with_desc=True),
        "essential_skills": [
            ref(rows, 2, SK_MANAGE_INVENTORY),
            ref(rows, 3, SK_USE_WMS),
            ref(rows, 4, SK_MANAGE_STAFF),
        ],
    }
    d2_facts = {
        "candidate": "B jelölt",
        "occupation": ref(rows, 1, OCC_WAREHOUSE_MANAGER),
        "essential_skills_checked": 4,
        "essential_matched": [ref(rows, 2, SK_MANAGE_INVENTORY), ref(rows, 3, SK_USE_WMS)],
        "essential_missing": [ref(rows, 4, SK_MANAGE_STAFF), ref(rows, 5, SK_SAFETY_REGS)],
        "essential_coverage": "2 / 4",
    }
    for cid, facts, task in (("D1", d1_facts, SUMMARY_D1_TASK), ("D2", d2_facts, SUMMARY_D2_TASK)):
        uris = sorted({v["uri"] for v in _walk_refs(facts)})
        idx = sorted({v["n"] for v in _walk_refs(facts)})
        user = f"<facts>\n{json.dumps(facts, ensure_ascii=False, indent=1)}\n</facts>\n{task}"
        cases.append({
            "id": cid, "prompt": "summary.v1", "num_predict": 320, "user": user,
            "gold": {"allowed_indexes": idx, "allowed_uris": uris, "max_words": 120,
                     "banned": ["elutasít", "alkalmatlan", "nem javasolt"]},
        })  # fmt: skip

    d3_skills = [SK_MANAGE_STAFF, SK_SAFETY_REGS, SK_PLAN_DISPATCH]
    skills_txt = "\n".join(f"- {u} | {rows[u]['preferred_label']['hu']}" for u in d3_skills)
    occ = rows[OCC_WAREHOUSE_MANAGER]["preferred_label"]["hu"]
    cases.append({
        "id": "D3", "prompt": "interview_questions.v1", "num_predict": 400,
        "user": f"<occupation>{occ}</occupation>\n<skills>\n{skills_txt}\n</skills>",
        "skill_uris": d3_skills,
        "gold": {"skill_uris": d3_skills},
    })  # fmt: skip
    return cases


def _walk_refs(node: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if "uri" in node and "n" in node:
            out.append(node)
        for v in node.values():
            out.extend(_walk_refs(v))
    elif isinstance(node, list):
        for v in node:
            out.extend(_walk_refs(v))
    return out


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_manifest() -> dict[str, Any]:
    files = sorted(
        p for p in FIX.rglob("*") if p.is_file() and p.name != "MANIFEST.json" and
        "__pycache__" not in p.parts
    )  # fmt: skip
    manifest = {
        "frozen_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "rule": "No edits after the first model run (spikes/README.md L1).",
        "files": {p.relative_to(FIX).as_posix(): sha256(p) for p in files},
    }
    (FIX / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return manifest


def main() -> None:
    if any(RESULTS.glob("*.json")):
        sys.exit("Fixtures are frozen: model results exist. Refusing to rebuild.")
    rows = load_snapshot()
    cases = build_cases(rows)
    (FIX / "cases.json").write_text(
        json.dumps(cases, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    manifest = write_manifest()
    print(f"{len(cases)} cases; manifest with {len(manifest['files'])} files")


if __name__ == "__main__":
    main()
