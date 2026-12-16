"""Document tests of the README (T-48): every section the assignment asks for, and no loose claim.

The README is Hungarian; the tests read it as text. They check that each question of the assignment
has its own labelled section with its key facts, that every file, `poe` task and compose file the
README names exists (AC-12), that every measured number in its table is found in the named file
under `docs/measurements/` (AC-13), and the negative rules (AC-10, AC-11).

The functional results (AC-6) are checked the same way against `docs/measurements/eval-f4.md`
(T-44). AC-14 (the clean-clone trial) is manual and not tested here.
"""

import re
import tomllib
from pathlib import Path

import pytest
import yaml

from esco_hr_agent.ui import texts

ROOT = Path(__file__).resolve().parents[2]
README = ROOT / "README.md"
MEASUREMENTS = ROOT / "docs" / "measurements"

_HEADING = re.compile(r"^(#{1,6}) (.+)$", re.MULTILINE)
_NUMBER = re.compile(r"\d+(?:,\d+)?")


def _text() -> str:
    return README.read_text(encoding="utf-8")


def _section(title_start: str) -> str:
    """The text of the `## ` section whose heading starts with `title_start`."""
    text = _text()
    for match in _HEADING.finditer(text):
        if match.group(1) == "##" and match.group(2).startswith(title_start):
            rest = text[match.end() :]
            following = re.search(r"^## ", rest, re.MULTILINE)
            return rest[: following.start()] if following else rest
    raise AssertionError(f"no `## {title_start}` section in the README")


def _heading_position(title_start: str) -> int:
    for match in _HEADING.finditer(_text()):
        if match.group(1) == "##" and match.group(2).startswith(title_start):
            return match.start()
    raise AssertionError(f"no `## {title_start}` section in the README")


def _poe_tasks() -> set[str]:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return set(data["tool"]["poe"]["tasks"])


def _mermaid_blocks() -> list[str]:
    return re.findall(r"```mermaid\n(.*?)```", _text(), re.DOTALL)


def _contains_all(section: str, needles: list[str]) -> list[str]:
    """The needles missing from the section; case and line breaks do not matter."""
    flat = " ".join(section.split()).lower()
    return [needle for needle in needles if needle.lower() not in flat]


# --- AC-1 .. AC-5: the questions of the assignment ----------------------------------------------


def test_the_install_section_comes_before_the_explanations() -> None:
    install = _heading_position("Telepítés")
    assert install < _heading_position("A probléma")


def test_the_problem_section_gives_the_relevance_with_numbers() -> None:
    section = _section("A probléma és a relevancia")
    assert _contains_all(section, ["HR-szakember", "ESCO", "3 039", "13 939", "ATS"]) == []


def test_the_user_need_section_names_the_four_use_cases() -> None:
    section = _section("A felhasználói igény")
    assert _contains_all(section, ["UC1", "UC2", "UC3", "UC4"]) == []


def test_the_agent_section_explains_the_agent_and_what_it_leaves_out() -> None:
    section = _section("Miért ágens-alapú RAG")
    needed = ["adr/001", "adr/002", "Send", "interrupt", "terv", "Kihagyott", "ReAct"]
    assert _contains_all(section, needed) == []


def test_the_architecture_section_has_both_diagrams() -> None:
    blocks = _mermaid_blocks()
    main_graph = next(block for block in blocks if "guard_input" in block)
    rag_graph = next(block for block in blocks if "formulate_query" in block)
    for node in (
        "guard_input",
        "plan",
        "resolve_occupation",
        "select_occupation",
        "assess_candidate",
        "prepare_interview",
        "approve_and_send",
        "compose_answer",
    ):
        assert node in main_graph
    for node in ("formulate_query", "hybrid_retrieve", "grade"):
        assert node in rag_graph


def test_the_architecture_section_explains_tools_privacy_and_docker() -> None:
    section = _section("Az architektúra")
    needed = [
        "search_esco",
        "skill_gap",
        "send_invitation",
        "maszkol",
        "guard_input",
        "`ollama`",
        "`qdrant`",
        "`api`",
        "`ui`",
        "`ingest`",
    ]
    assert _contains_all(section, needed) == []


def test_every_main_decision_links_its_adr() -> None:
    section = _section("Az architektúra")
    linked = set(re.findall(r"adr/(\d{3})-", section))
    assert {"001", "004", "005", "006", "008", "009", "010", "011", "012", "013"} <= linked


def test_the_model_section_states_the_choice_the_alternatives_and_the_licence() -> None:
    section = _section("Modellválasztás")
    needed = [
        "gemma3:4b-it-q4_K_M",
        "qwen3",
        "2B",
        "Gemma Terms of Use",
        "automatizált",
        "Apache-2.0",
        "MIT",
        "adr/007",
        "Q83",
    ]
    assert _contains_all(section, needed) == []


# --- AC-6: the functional results -----------------------------------------------------------------

EVAL_REPORT = "docs/measurements/eval-f4.md"


def _rows_of(section: str) -> list[tuple[str, str, str]]:
    """The rows of the three-column tables (label, value, source file) of a `## ` section."""
    rows = []
    for line in _section(section).splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) == 3 and cells[2].startswith("`docs/measurements/"):
            rows.append((cells[0], cells[1], cells[2].strip("`")))
    return rows


def test_the_functional_results_have_a_number_table_from_the_eval_report() -> None:
    rows = _rows_of("Funkcionális eredmények")

    assert len(rows) >= 8
    assert {source for _, _, source in rows} == {EVAL_REPORT}


def test_every_functional_number_is_in_the_eval_report() -> None:
    source = (ROOT / EVAL_REPORT).read_text(encoding="utf-8")
    unsourced = [
        (label, token)
        for label, value, _ in _rows_of("Funkcionális eredmények")
        for token in _NUMBER.findall(value)
        if not _found(token, source)
    ]
    assert unsourced == []


def test_every_functional_rate_carries_its_count_and_interval() -> None:
    rates = [row for row in _rows_of("Funkcionális eredmények") if "%" in row[1]]

    assert rates
    assert [label for label, value, _ in rates if "/" not in value or "[" not in value] == []


def test_the_functional_prose_has_no_percentage_outside_the_eval_report() -> None:
    source = (ROOT / EVAL_REPORT).read_text(encoding="utf-8")
    prose = "\n".join(
        line
        for line in _section("Funkcionális eredmények").splitlines()
        if not line.lstrip().startswith("|")
    )
    percentages = re.findall(r"(\d+(?:,\d+)?) ?%", prose)
    assert [token for token in percentages if not _found(token, source)] == []


def test_the_functional_results_give_the_honest_verdicts() -> None:
    """The hit@3 goal next to the 75,6% hit@5 baseline (Q48), the upper bound, the three runs."""
    section = _section("Funkcionális eredmények")
    needed = [
        "hit@3",
        "80%",
        "75,6%",
        "nem igazolt",
        "felső korlát",
        "Wilson",
        "három alapfutás",
        "qwen3",
        "regresszió",
        "Q190",
    ]
    assert _contains_all(section, needed) == []


def test_no_sentence_waits_for_the_evaluation_any_more() -> None:
    text = " ".join(_text().split())

    assert "közli majd" not in text
    assert "amíg a második címkézés el nem készül" not in text
    assert "egyetlen értékelési számot sem közöl" not in text


# --- AC-7: performance ---------------------------------------------------------------------------


def test_the_performance_section_names_the_hardware_the_optimisations_and_the_memory_verdict() -> (
    None
):
    section = _section("Teljesítmény")
    needed = [
        "i7-1165G7",
        "4 mag",
        "16 GB",
        "6 GB",
        "O1",
        "O2",
        "O5",
        "mérve, elvetve",
        "Nem fér el",
        "docs/measurements/loadtest.md",
        "Korlátok",
    ]
    assert _contains_all(section, needed) == []


def test_use_mmap_is_never_called_the_default_before_t50() -> None:
    lines = [line for line in _text().splitlines() if "use_mmap" in line]
    assert lines
    assert all("T-50" in line or "nem alapértelmezés" in line for line in lines)


def test_the_cache_ram_switch_is_stated_as_off() -> None:
    section = _section("Teljesítmény")
    assert "LLAMA_ARG_CACHE_RAM" in section
    assert "kikapcsolva" in section


# --- AC-8: install guide -------------------------------------------------------------------------


def test_the_install_section_has_prerequisites_steps_mock_mode_and_profiles() -> None:
    section = _section("Telepítés")
    needed = [
        ".wslconfig",
        "memory=7GB",  # STATUS Q193
        "autoMemoryReclaim=dropCache",
        "8 GB",
        "docker compose run --build --rm ingest",
        "docker compose up --build",
        "docker compose run --build --rm warm-cache",  # CLAUDE.md: never a stale image
        "compose.mock.yaml",
        "HW_PROFILE",
        "127.0.0.1:8501",
        "uv run poe check",
        "uv run poe test",
        "uv run poe test-llm",
        "uv run poe ingest",
        "uv run poe eval",
        "uv run poe calibrate",
        "uv run poe loadtest",
    ]
    assert _contains_all(section, needed) == []


def test_the_install_section_states_the_first_start_time() -> None:
    section = _section("Telepítés")
    assert "Első indítás" in section
    assert "9,1 perc" in section


def test_the_install_section_warns_about_calibrate_restart_and_machine_bound_file() -> None:
    section = _section("Telepítés")
    assert "calibration.json" in section
    assert "újra kell indítani" in section


# --- AC-9: limits and legal frame ----------------------------------------------------------------


def test_the_limits_section_lists_the_honest_items() -> None:
    section = _section("Korlátok és kockázatok")
    needed = [
        "lassú",
        "nem talál meg mindent",
        "megerősítés",
        "memóriá",
        "nem ismételhető",
        "hit@3",
        "szintetikus",
        "κ = 0,47",
        "127.0.0.1",
        "bejelentkezés",
        "/v1/outbox",
        "send_invitation",
        "PDF",
        "T-14",
        "T-15",
    ]
    assert _contains_all(section, needed) == []


def test_the_limits_section_says_that_protected_wishes_in_the_message_do_not_count() -> None:
    section = _section("Korlátok és kockázatok")
    assert "30 év alatti" in section
    assert "pontszám" in section


def test_the_legal_frame_says_it_is_not_legal_advice() -> None:
    section = _section("Jogi keret")
    needed = ["nem jogi tanács", "III. melléklet", "2024/1689", "GDPR", "emberi felügyelet"]
    assert _contains_all(section, needed) == []
    assert "nem valódi jelöltekre" in _text()


def test_the_future_work_section_lists_the_dropped_cards() -> None:
    section = _section("Továbbfejlesztés")
    assert _contains_all(section, ["T-35", "T-43", "T-49"]) == []


# --- AC-10: negative rules -----------------------------------------------------------------------


def test_the_readme_does_not_point_at_private_material_or_env_files() -> None:
    lowered = _text().lower()
    assert "private/" not in lowered
    assert ".env" not in lowered


def test_the_readme_has_no_personal_data_patterns() -> None:
    text = _text()
    emails = re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", text)
    assert [email for email in emails if not email.endswith("@example.com")] == []
    assert re.findall(r"\+36[\s\d/-]{8,}", text) == []
    assert re.findall(r"\b\d{3}-\d{3}-\d{3}\b", text) == []


def test_the_readme_says_the_examples_are_synthetic() -> None:
    assert "szintetikus" in _text()


# --- AC-11: ESCO attribution ---------------------------------------------------------------------


def test_the_readme_has_the_esco_attribution_of_the_ui_footer() -> None:
    assert texts.FOOTER_ESCO in _text()


# --- AC-12: links, files, poe tasks, compose files -----------------------------------------------


def test_every_relative_link_resolves() -> None:
    missing = []
    for target in re.findall(r"\]\(([^)\s]+)\)", _text()):
        if re.match(r"[a-z]+:", target) or target.startswith("#"):
            continue
        path = target.split("#", 1)[0]
        if not (ROOT / path).exists():
            missing.append(target)
    assert missing == []


def test_every_repo_file_named_in_backticks_exists() -> None:
    pattern = re.compile(r"`((?:docs|src|tests|eval|spikes)/[\w./-]+|[\w-]+\.(?:yaml|toml|md))`")
    missing = [name for name in pattern.findall(_text()) if not (ROOT / name).exists()]
    assert missing == []


def test_every_poe_command_in_the_readme_exists() -> None:
    named = set(re.findall(r"uv run poe ([a-z][a-z-]*)", _text()))
    assert named
    assert named <= _poe_tasks()


def test_every_compose_file_in_the_readme_exists() -> None:
    named = set(re.findall(r"\bcompose(?:\.[a-z]+)?\.yaml\b", _text()))
    assert {"compose.yaml", "compose.mock.yaml", "compose.dev.yaml"} <= named
    assert [name for name in named if not (ROOT / name).exists()] == []


def test_every_compose_service_the_readme_runs_exists() -> None:
    services = set(yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))["services"])
    run = set(re.findall(r"docker compose (?:-f \S+ )*run (?:--\S+ )*([a-z-]+)", _text()))
    assert {"ingest", "warm-cache"} <= run
    assert run <= services


# --- AC-13: every measured number has its source -------------------------------------------------


def _number_table() -> list[tuple[str, str, str]]:
    section = _section("Teljesítmény")
    rows = []
    for line in section.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) == 3 and cells[2].startswith("`docs/measurements/"):
            rows.append((cells[0], cells[1], cells[2].strip("`")))
    return rows


def _found(token: str, source: str) -> bool:
    return re.search(rf"(?<![\d,]){re.escape(token)}(?![\d]|,\d)", source) is not None


def test_the_number_table_exists() -> None:
    assert len(_number_table()) >= 8


def test_every_number_in_the_table_is_in_its_measurement_file() -> None:
    unsourced = []
    for label, value, source_name in _number_table():
        source_path = ROOT / source_name
        assert source_path.parent == MEASUREMENTS, source_name
        source = source_path.read_text(encoding="utf-8")
        for token in _NUMBER.findall(value):
            if not _found(token, source):
                unsourced.append((label, token, source_name))
    assert unsourced == []


def test_the_performance_prose_has_no_number_with_a_unit_outside_the_table() -> None:
    """A measured number with a unit stays in the table, next to its source file."""
    loadtest = (MEASUREMENTS / "loadtest.md").read_text(encoding="utf-8")
    prose = "\n".join(
        line for line in _section("Teljesítmény").splitlines() if not line.lstrip().startswith("|")
    )
    with_unit = re.findall(r"(\d+(?:,\d+)?) ?(?:%|s\b|token/s|GiB|kérés/perc)", prose)
    assert [token for token in with_unit if not _found(token, loadtest)] == []


@pytest.mark.parametrize("name", ["loadtest.md", "ingest.md"])
def test_the_measurement_files_the_table_cites_exist(name: str) -> None:
    assert (MEASUREMENTS / name).is_file()
