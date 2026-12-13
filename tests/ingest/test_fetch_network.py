"""The fetcher against the real public ESCO API (T-08, AC-10). Run: `uv run poe test-manual`."""

import json
from pathlib import Path

import pytest

from esco_hr_agent.ingest import cli

pytestmark = pytest.mark.network


def test_a_limited_fetch_against_the_real_api_has_no_errors(tmp_path: Path) -> None:
    code = cli.main(["fetch", "--limit", "20", "--out", str(tmp_path)])

    assert code == 0
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["release"] == "v1.2.1"
    assert manifest["totals_reported"] == {"occupation": 3039, "skill": 13939}
    assert manifest["errors_total"] == 0
    assert manifest["runs"][-1]["failed"] == []
    assert len(list((tmp_path / "occupation").glob("*.json"))) == 20
    assert len(list((tmp_path / "skill").glob("*.json"))) == 20
