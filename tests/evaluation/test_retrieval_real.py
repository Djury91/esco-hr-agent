"""T-42 AC-9 (manual): ten held-out queries on the real index with the real embedder.

Run with `uv run poe test-manual` (markers `embed` and `docker`). It needs the embedder file in
`data/models`, the index files in `data/index` and Qdrant on `127.0.0.1:6333` with the collection of
the ingest (`docker compose -f compose.yaml -f compose.dev.yaml up -d qdrant`). Anything missing
fails the test, it is never skipped. The full measurement is `uv run poe eval-retrieval`.
"""

import os
from pathlib import Path

import pytest

from esco_hr_agent.config import Settings
from esco_hr_agent.evaluation.cli import open_real_tools
from esco_hr_agent.evaluation.retrieval_eval import (
    evaluate_retrieval,
    load_heldout,
    queries_of,
)

pytestmark = [pytest.mark.embed, pytest.mark.docker]

ROOT = Path(__file__).resolve().parents[2]
TRIAL = 10


def test_ac9_ten_queries_run_on_the_real_index_and_a_synonym_query_is_a_leak() -> None:
    settings = Settings.from_env({"DATA_DIR": str(ROOT / "data"), **os.environ})
    sets = load_heldout()
    occupations = queries_of(sets, "occupation")
    synonym = next(query for query in occupations if query.set_name == "q_occ")
    job_ads = [query for query in occupations if query.set_name == "q_occ_ad"][:TRIAL]

    with open_real_tools(settings) as tools:
        result = evaluate_retrieval(
            "weighted", "occupation", job_ads, tools.retrievers, is_leak=tools.is_leak
        )
        synonym_leaks = tools.is_leak("occupation", synonym.text)

    assert len(result.counted()) == TRIAL
    assert result.leaking() == ()
    assert result.hits(5).n == TRIAL
    assert result.mrr().k > 0
    assert synonym_leaks
