"""T-47 AC-1 to AC-8: the measured load-test report is there and has the sections the card asks for.

A static document test: it guards the structure of `docs/measurements/loadtest.md`, never the
correctness of the numbers (those come from the run and the T-46 code).
"""

import re
from pathlib import Path

import pytest

DIGEST = "68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7"
RUNS = ("T1-c1", "T1-c2", "T1-c4", "T1-c8", "T3", "T4", "T5-c2", "T5-c4", "K1", "T6", "T7", "K2")
# 04faaa656734: the client code of T3 to T5 (src tree 49fe96a1); 67ae608d9ab5: the merged client
# code of K1, T6, T7 and K2 (src tree 8972b041, data_dir given relative). Same machine, same model.
MEASURED_PROFILES = ("04faaa656734", "67ae608d9ab5")


@pytest.fixture(scope="module")
def report(repo_root: Path) -> str:
    return (repo_root / "docs/measurements/loadtest.md").read_text(encoding="utf-8")


def _section(text: str, heading: str) -> str:
    """The body of the `## heading` section, up to the next heading of level 1 or 2."""
    match = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^#{{1,2}} |\Z)", text, re.M | re.S)
    assert match, f"missing section: {heading}"
    return match.group(1)


def test_ac1_sections_and_hardware_profile(report: str) -> None:
    for heading in (
        "Futások",
        "Hardverprofil",
        "Szűk keresztmetszet",
        "Optimalizációk: várt és mért hatás",
        "Memória",
        "A két kapcsoló",
        "Futások ideje és beállításai (AC-2)",
        "Az O1 mérése és a kinyerési gyorsítótár állapota (AC-4)",
        "Kontrollfutások és a gép sodródása (AC-5)",
        "A 6 GB-os VM cserehelye soronként (AC-8)",
        "A mérés korlátai (AC-7)",
    ):
        _section(report, heading)
    profile = _section(report, "Hardverprofil")
    for key in ("i7-1165G7", "physical_cores", "ram_bytes", "num_ctx", "commit", DIGEST[:12]):
        assert key in profile
    assert re.search(r"p50 / p95 / p99", report)
    assert "queue_ms" in report and "Prefill aránya" in report
    assert "Csomópontonkénti időarány" in report
    assert "mérve, elvetve" in report  # O5


def test_ac2_every_run_is_there_with_its_settings(report: str) -> None:
    table = _section(report, "Futások")
    for run in RUNS:
        assert re.search(rf"^\| {re.escape(run)} \|", table, re.M), run
    settings = _section(report, "Futások ideje és beállításai (AC-2)")
    for run in RUNS:
        assert re.search(rf"^\| {re.escape(run)} \|", settings, re.M), run
    for needle in ("`LLAMA_ARG_CACHE_RAM`", "`use_mmap`", "Kinyerési gyorsítótár", "Becsült idő"):
        assert needle in settings
    assert "| 1024 |" in settings and "| true |" in settings


def test_ac3_no_number_without_profile_and_digest(report: str) -> None:
    """Every table sits under a section that names the hardware profile and the model digest, or
    the document names them once for all tables (the common marker)."""
    common = report.split("# A kézzel írt rész", 1)[1].split("## ", 1)[0]
    assert "04faaa656734" in common and DIGEST in common
    for heading in (
        "Az O1 mérése és a kinyerési gyorsítótár állapota (AC-4)",
        "Kontrollfutások és a gép sodródása (AC-5)",
        "A 6 GB-os VM cserehelye soronként (AC-8)",
    ):
        body = _section(report, heading)
        if "|" in body:
            assert "04faaa656734" in body or "Közös jelölés" in common
    # Each run section names its own profile hash, the one the Hardverprofil list gives for it: the
    # rows K1, T6, T7 and K2 ran again with the merged client code (STATUS Q172), so their hash is
    # not the one of the first rows. A real-model run is on one of the two measured profiles.
    hashes = dict(
        re.findall(r"^- (\S+): `([0-9a-f]{12})`", _section(report, "Hardverprofil"), re.M)
    )
    for run in ("T3", "T4", "T5-c2", "T5-c4", "K1", "T6", "T7", "K2"):
        match = re.search(rf"^### {run}:.*?(?=^### |^## )", report, re.M | re.S)
        assert match, run
        assert hashes.get(run) in MEASURED_PROFILES, run
        assert hashes[run] in match.group(0) and DIGEST in match.group(0), run


def test_ac4_o1_row_with_the_formula_value(report: str) -> None:
    optimisations = _section(report, "Optimalizációk: várt és mért hatás")
    assert re.search(r"^\| O1 .*179 s -> 38 s", optimisations, re.M)
    o1 = _section(report, "Az O1 mérése és a kinyerési gyorsítótár állapota (AC-4)")
    assert "cache_hits" in o1 and "warm-cache" in o1
    assert re.search(r"^\| T3 .*\| 0 \|", o1, re.M) and re.search(r"^\| T4 .*\| 0 \|", o1, re.M)


def test_ac5_switch_decisions_are_quoted_with_reasons(report: str) -> None:
    switches = _section(report, "A két kapcsoló")
    assert "LLAMA_ARG_CACHE_RAM=1024" in switches and "use_mmap" in switches
    assert "teljesült" in switches
    assert "Ez javaslat" in switches and "vezénylő" in switches
    controls = _section(report, "Kontrollfutások és a gép sodródása (AC-5)")
    assert "nem érvényes" in controls and "T6" in controls and "T7" in controls
    assert "a döntés a vezénylőé" in controls
    # the ten requests of the three rows are the same ones
    assert len(re.findall(r"^\| [0-9] \| \w+ \|", controls, re.M)) == 10


def test_ac6_estimate_beside_measurement_per_route(report: str) -> None:
    assert report.count("**Becslés és mérés útvonalanként**") >= 5
    assert re.search(
        r"^\| Útvonal \| Hívás/kérés \| Becslés \(s\) \| Mérés, átlag \(s\) \| Eltérés",
        report,
        re.M,
    )
    assert "BECSLÉS" in report


def test_ac7_limits(report: str) -> None:
    limits = _section(report, "A mérés korlátai (AC-7)")
    for needle in ("Egy gép", "Szintetikus", "Az ember ideje kimarad", "(O5)", "referenciagép"):
        assert needle in limits, needle


def test_ac8_memory_with_vm_swap_and_the_fallback_step(report: str) -> None:
    memory = _section(report, "Memória")
    assert "Nem fér el" in memory and "use_mmap: true" in memory
    swap = _section(report, "A 6 GB-os VM cserehelye soronként (AC-8)")
    assert "cserehely" in swap
    for row in ("T3", "T4", "T5-c2", "T5-c4", "T6", "T7"):
        assert re.search(rf"^\| \**{row}\b", swap, re.M), row
    assert "12.2" in swap and "T6" in swap and "T7" in swap
