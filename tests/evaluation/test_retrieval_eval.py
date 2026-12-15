"""T-42 AC-3, AC-5 to AC-8 and the command: counting, no refit, the report, the leak rule.

The retrievers are scripted or the mini index with the hash embedder, so the numbers say nothing
about retrieval quality; they check the counting by hand and the shape of the report.
"""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from types import ModuleType

import pytest
from retrieval_rig import (
    PROFILE,
    ScriptedRetriever,
    mini_retrievers,
    mini_tools,
    never_leaks,
    query,
)
from support.esco import COOK, mini_catalogue

from esco_hr_agent.config import RagConstants, Settings
from esco_hr_agent.esco.models import Kind
from esco_hr_agent.evaluation import retrieval_eval, variants
from esco_hr_agent.evaluation.cli import main, retrieval_main
from esco_hr_agent.evaluation.report import HIT3_TARGET
from esco_hr_agent.evaluation.retrieval_eval import (
    RETRIEVAL_DEPTH,
    LeakCheck,
    Outcome,
    Query,
    RetrievalTools,
    RetrieverFactory,
    RunFacts,
    VariantResult,
    build_retrieval_report,
    catalogue_leak_check,
    evaluate_all,
    evaluate_retrieval,
    first_rank,
    hit3_verdict,
    load_heldout,
    reciprocal_rank,
    run_retrieval_eval,
)
from esco_hr_agent.evaluation.variants import VARIANTS, Variant
from esco_hr_agent.evaluation.wilson import Tally, wilson
from esco_hr_agent.retrieval.base import Retriever, ToolUnavailable

DAY = date(2026, 12, 15)
URIS = [f"http://data.europa.eu/esco/occupation/u{i:02d}" for i in range(1, 15)]


def scripted_factory(
    retriever: ScriptedRetriever, seen: list[Variant] | None = None
) -> RetrieverFactory:
    def factory(variant: Variant) -> Retriever:
        if seen is not None:
            seen.append(variant)
        return retriever

    return factory


def ranked(*positions: tuple[int, str]) -> list[str]:
    """A 14-URI answer in which the given URI stands at the given 1-based position."""
    answer = [f"filler-{i}" for i in range(14)]
    for position, uri in positions:
        answer[position - 1] = uri
    return answer


def six_queries(kind: Kind = "occupation") -> tuple[list[Query], ScriptedRetriever]:
    """Gold ranks 1, 2 (second gold URI), 4, 6, 10 and 11 (a miss within ten)."""
    texts = {"a": 1, "b": 2, "c": 4, "d": 6, "e": 10, "f": 11}
    queries = [
        query(
            text,
            [URIS[i], "http://other"] if text == "b" else [URIS[i]],
            number=i + 1,
            kind=kind,
        )
        for i, text in enumerate(texts)
    ]
    answers = {
        text: ranked((position, URIS[i])) for i, (text, position) in enumerate(texts.items())
    }
    return queries, ScriptedRetriever(answers)


# --- AC-3 ---------------------------------------------------------------------------------------


def test_ac3_hit_at_k_and_mrr_are_counted_by_hand() -> None:
    queries, retriever = six_queries()

    result = evaluate_retrieval(
        "weighted", "occupation", queries, scripted_factory(retriever), is_leak=never_leaks
    )

    assert result.hits(1) == Tally(1, 6)
    assert result.hits(3) == Tally(2, 6)
    assert result.hits(5) == Tally(3, 6)
    mrr = result.mrr()
    assert mrr.n == 6
    assert mrr.k == pytest.approx(1 + 1 / 2 + 1 / 4 + 1 / 6 + 1 / 10)
    assert wilson(3, 6) is not None


def test_ac3_the_retriever_is_asked_for_ten_hits_with_the_same_text_for_both_lists() -> None:
    queries, retriever = six_queries()

    evaluate_retrieval(
        "weighted", "occupation", queries, scripted_factory(retriever), is_leak=never_leaks
    )

    assert RETRIEVAL_DEPTH == 10
    assert {limit for _, _, limit in retriever.calls} == {10}
    assert {kind for _, kind, _ in retriever.calls} == {"occupation"}
    assert all(v.raw == v.hu == v.en for v in retriever.variants)
    assert len(retriever.calls) == 6


def test_ac3_the_factory_gets_the_variant() -> None:
    queries, retriever = six_queries()
    seen: list[Variant] = []

    evaluate_retrieval(
        "dense_only", "occupation", queries, scripted_factory(retriever, seen), is_leak=never_leaks
    )

    assert seen == ["dense_only"]


def test_ac3_counts_are_per_set_too() -> None:
    first = query("a", [URIS[0]], number=1, set_name="q_one")
    second = query("b", [URIS[1]], number=1, set_name="q_two")
    retriever = ScriptedRetriever({"a": [URIS[0]], "b": ["x"]})

    result = evaluate_retrieval(
        "weighted", "occupation", [first, second], scripted_factory(retriever), is_leak=never_leaks
    )

    assert result.hits(1, "q_one") == Tally(1, 1)
    assert result.hits(1, "q_two") == Tally(0, 1)
    assert result.hits(1) == Tally(1, 2)
    assert result.set_names() == ("q_one", "q_two")


def test_ac3_rank_helpers() -> None:
    assert first_rank(["a", "b", "c"], ["c", "b"]) == 2
    assert first_rank(["a", "b"], ["z"]) is None
    assert first_rank([f"x{i}" for i in range(10)] + ["g"], ["g"]) is None
    assert first_rank([f"x{i}" for i in range(9)] + ["g"], ["g"]) == 10
    assert reciprocal_rank(None) == 0.0
    assert reciprocal_rank(4) == 0.25


def test_ac3_a_query_of_another_kind_is_refused() -> None:
    retriever = ScriptedRetriever({})

    with pytest.raises(ValueError, match="skill"):
        evaluate_retrieval(
            "weighted",
            "skill",
            [query("a", ["g"], kind="occupation")],
            scripted_factory(retriever),
            is_leak=never_leaks,
        )


def test_ac3_an_unavailable_retriever_stops_the_evaluation_it_is_not_a_miss() -> None:
    class Down:
        async def retrieve(self, *args: object) -> None:
            raise ToolUnavailable("qdrant", "nem érhető el")

    with pytest.raises(ToolUnavailable):
        evaluate_retrieval(
            "weighted",
            "occupation",
            [query("a", ["g"])],
            lambda variant: Down(),  # type: ignore[arg-type,return-value]
            is_leak=never_leaks,
        )


def test_ac3_the_mini_index_finds_the_preferred_label_of_the_cook() -> None:
    result = evaluate_retrieval(
        "weighted",
        "occupation",
        [query("szakács konyha", [COOK])],
        mini_retrievers(),
        is_leak=never_leaks,
    )

    assert result.hits(5) == Tally(1, 1)
    assert result.mrr().k > 0


# --- AC-8 ---------------------------------------------------------------------------------------


def test_ac8_a_leaking_query_is_marked_not_asked_and_not_counted() -> None:
    queries, retriever = six_queries()

    def leaks(kind: Kind, text: str) -> bool:
        return text in {"a", "c"}

    result = evaluate_retrieval(
        "weighted", "occupation", queries, scripted_factory(retriever), is_leak=leaks
    )

    assert [o.query.text for o in result.leaking()] == ["a", "c"]
    assert [call[0] for call in retriever.calls] == ["b", "d", "e", "f"]
    assert result.hits(1) == Tally(0, 4)
    assert result.hits(5) == Tally(1, 4)
    assert result.mrr().n == 4
    assert result.mrr().k == pytest.approx(1 / 2 + 1 / 6 + 1 / 10)
    assert all(o.rank is None for o in result.leaking())


def test_ac8_the_catalogue_check_finds_every_label_form_of_the_index(tmp_path: Path) -> None:
    with mini_catalogue(tmp_path) as catalogue:
        is_leak = catalogue_leak_check(catalogue)

        assert is_leak("occupation", "szakács")
        assert is_leak("occupation", "Szakács")
        assert is_leak("occupation", "főszakács")
        assert is_leak("occupation", "chef")
        assert is_leak("occupation", "software developer")
        assert is_leak("skill", "étel készítése")
        assert not is_leak("occupation", "szakácsot")
        assert not is_leak("occupation", "szakács a konyhában")
        assert not is_leak("skill", "szakács")
        assert not is_leak("occupation", "")


def report_of(results: list[VariantResult]) -> str:
    facts = RunFacts(DAY, "v1.2.1", "test/hash", PROFILE, RagConstants())
    return build_retrieval_report(results, facts)


def all_variants(
    kind: Kind, queries: list[Query], retriever: ScriptedRetriever, is_leak: LeakCheck = never_leaks
) -> list[VariantResult]:
    return [
        evaluate_retrieval(variant, kind, queries, scripted_factory(retriever), is_leak=is_leak)
        for variant in VARIANTS
    ]


def test_ac8_a_set_that_only_leaks_has_no_data_and_not_zero_percent() -> None:
    retriever = ScriptedRetriever({})
    queries = [query("a", ["g"]), query("b", ["g"], number=2)]

    results = all_variants("occupation", queries, retriever, is_leak=lambda kind, text: True)
    text = report_of(results)

    assert results[0].hits(1) == Tally(0, 0)
    assert retriever.calls == []
    table = text.split("## Foglalkozás")[1].split("A `weighted`")[0]
    assert "nincs adat" in table
    assert "0/0" not in text
    assert "0,0%" not in table


# --- AC-6 and AC-7: the report --------------------------------------------------------------------


def hand_report() -> str:
    """Both kinds, the six hand-made queries, the first one a leak."""
    results: list[VariantResult] = []
    for kind in ("occupation", "skill"):
        queries, retriever = six_queries(kind)
        results += all_variants(kind, queries, retriever, is_leak=lambda k, t: t == "a")
    return report_of(results)


def percent(value: float) -> str:
    return f"{value * 100:.1f}".replace(".", ",")


def test_ac6_the_report_has_a_row_for_every_variant_in_both_kinds() -> None:
    occupation, skill = hand_report().split("## Foglalkozás")[1].split("## Készség")

    for section in (occupation, skill):
        for variant in VARIANTS:
            assert f"`{variant}`" in section


def test_ac6_every_number_has_its_count_and_interval() -> None:
    text = hand_report()
    low, high = wilson(1, 5) or (0.0, 0.0)

    assert f"1/5 (20,0%) [{percent(low)}; {percent(high)}]" in text
    assert "2/5 (40,0%) [" in text
    assert "0/5 (0,0%) [0,0; " in text
    assert "(Σ 1.01667, n = 5)" in text


def test_ac6_the_r1_baselines_stand_beside_the_table() -> None:
    occupation, skill = hand_report().split("## Foglalkozás")[1].split("## Készség")

    assert "50,6%" in occupation and "75,6% [68,9; 81,7]" in occupation
    assert "49,0%" in skill and "71,0% [62,0; 80,0]" in skill
    for section in (occupation, skill):
        assert "1:1 RRF" in section
        assert "`bm25_hu`" in section
        assert "R1 (bench-index" in section


def test_ac6_the_hit3_goal_stands_beside_the_hit5_baseline() -> None:
    occupation = hand_report().split("## Foglalkozás")[1].split("## Készség")[0]

    assert HIT3_TARGET in occupation
    assert "hit@5-alapvonala: 75,6% [68,9; 81,7]" in HIT3_TARGET
    assert "nem teljesül" in occupation.split(HIT3_TARGET)[1]


def test_ac6_the_hit3_goal_is_judged_by_the_interval_in_code() -> None:
    assert hit3_verdict(Tally(30, 30)).startswith("a cél teljesül")
    assert hit3_verdict(Tally(3, 30)).startswith("a cél nem teljesül")
    assert hit3_verdict(Tally(24, 30)).startswith("nem dönthető el")
    assert hit3_verdict(Tally(27, 30)).startswith("nem dönthető el")
    assert hit3_verdict(Tally(8, 10)).startswith("nem dönthető el")
    assert hit3_verdict(Tally(0, 0)).startswith("nincs adat")


def result_with(variant: Variant, ranks: list[int | None]) -> VariantResult:
    outcomes = tuple(
        Outcome(query(f"q{i}", ["g"], number=i), leaking=False, rank=rank)
        for i, rank in enumerate(ranks)
    )
    return VariantResult(variant, "occupation", outcomes)


def test_ac6_the_difference_column_is_in_points_against_the_weighted_row() -> None:
    weighted = result_with("weighted", [1, 1, 1, 1])
    worse = result_with("bm25_only", [1, None, None, None])
    same = result_with("dense_only", [5, 5, 5, 5])

    table = report_of([weighted, worse, same]).split("## Foglalkozás")[1].split("A `weighted`")[0]

    rows = {line.split("|")[1].strip(): line for line in table.splitlines() if "`" in line}
    assert rows["`bm25_only`: a két BM25-lista, sűrű nélkül"].split("|")[-2].strip() == "-75,0"
    assert rows["`dense_only`: csak a sűrű lista"].split("|")[-2].strip() == "+0,0"
    assert rows["`weighted`: a telepített súlyok"].split("|")[-2].strip() == "+0,0"


def test_ac6_the_hardware_profile_and_the_deployed_constants_are_in_the_report() -> None:
    text = hand_report()

    assert "## Hardverprofil" in text
    assert '"model": "test cpu"' in text
    assert "foglalkozás 0,1 / 0,1 / 1; készség 0,5 / 0,5 / 1; k = 20" in text
    assert "tau_low foglalkozás 0,856, készség 0,851" in text


def test_ac7_the_report_says_the_index_is_the_product_index_and_not_the_r1_bench_index() -> None:
    text = hand_report()

    assert "`labels_desc`" in text
    assert "a magyar alternatív címkéket is tartalmazza" in text
    assert "Nem azonos feltételű az R1-gyel" in text
    assert "az R1 bench-indexe nem" in text


def test_ac8_the_report_names_the_leaking_queries_and_the_rule() -> None:
    text = hand_report()

    assert "„szivárgó” jelölést kap és nem számít bele" in text
    section = text.split("## Szivárgó lekérdezések")[1]
    assert "- q_test: 1 db: q_test01" in section
    sets = text.split("## Halmazonként")[1].split("## Szivárgó")[0]
    assert "| Foglalkozás | q_test | 6 | 1 | 5 |" in sets
    assert "| Készség | q_test | 6 | 1 | 5 |" in sets


def test_ac8_without_a_leak_the_report_says_so() -> None:
    queries, retriever = six_queries()

    text = report_of(all_variants("occupation", queries, retriever))

    assert "Nincs szivárgó lekérdezés." in text


def test_ac6_the_report_has_no_section_for_a_kind_that_was_not_run() -> None:
    queries, retriever = six_queries()

    text = report_of(all_variants("occupation", queries, retriever))

    assert "## Foglalkozás" in text
    assert "## Készség" not in text


# --- AC-5: nothing is refitted --------------------------------------------------------------------

FORBIDDEN_WORDS = ("fit", "tune", "optim", "calibrat", "search_weights", "grid")


@pytest.mark.parametrize("module", [retrieval_eval, variants], ids=["retrieval_eval", "variants"])
def test_ac5_the_modules_have_no_fitting_function(module: ModuleType) -> None:
    public = [
        name for name, value in vars(module).items() if not name.startswith("_") and callable(value)
    ]

    assert "evaluate_retrieval" in public or "setup_of" in public
    assert [name for name in public if any(word in name.lower() for word in FORBIDDEN_WORDS)] == []


@pytest.mark.parametrize("module", [retrieval_eval, variants], ids=["retrieval_eval", "variants"])
def test_ac5_the_modules_never_write_a_file_or_a_setting(module: ModuleType) -> None:
    source = Path(module.__file__ or "").read_text(encoding="utf-8")

    for forbidden in ("write_text", "write_bytes", "open(", "environ", "setattr", "pyproject"):
        assert forbidden not in source, forbidden


def test_ac5_the_deployed_constants_are_the_same_before_and_after_a_whole_run() -> None:
    before = Settings().rag.model_dump()
    tools = mini_tools(deployed=Settings().rag)
    sets = load_heldout()

    text = run_retrieval_eval(sets, tools, DAY)

    assert Settings().rag.model_dump() == before
    assert tools.deployed.model_dump() == before
    assert "weighted" in text


def test_ac5_a_whole_run_over_the_heldout_sets_covers_every_variant_and_kind() -> None:
    sets = load_heldout()

    results = evaluate_all(sets, mini_retrievers(), is_leak=never_leaks)

    assert [(r.kind, r.variant) for r in results] == [
        (kind, variant) for kind in ("occupation", "skill") for variant in VARIANTS
    ]
    totals = {r.kind: len(r.outcomes) for r in results}
    assert totals == {"occupation": 180, "skill": 100}


def test_ac5_only_heldout_queries_can_be_reported() -> None:
    sets = load_heldout()
    split = json.loads((retrieval_eval.EVAL_DIR / "split.json").read_text(encoding="utf-8"))

    results = evaluate_all(sets, mini_retrievers(), is_leak=never_leaks)

    reported = {(o.query.set_name, o.query.id) for r in results for o in r.outcomes}
    allowed = {(name, qid) for name, ids in split["heldout"].items() for qid in ids}
    assert reported == allowed


# --- the command --------------------------------------------------------------------------------


@contextmanager
def open_mini(settings: Settings) -> Iterator[RetrievalTools]:
    yield mini_tools()


def test_the_command_writes_the_report_to_the_results_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = retrieval_main(["--results-dir", str(tmp_path)], env={}, open_tools=open_mini)

    report = tmp_path / "retrieval" / "report.md"
    assert code == 0
    assert report.is_file()
    text = report.read_text(encoding="utf-8")
    assert text.startswith("# Visszakeresési értékelés")
    assert "## Foglalkozás" in text and "## Készség" in text
    assert str(report) in capsys.readouterr().out
    assert not list(report.parent.glob("*.tmp"))


def test_the_command_is_reached_through_the_eval_entry_point(tmp_path: Path) -> None:
    code = main(
        ["retrieval", "--results-dir", str(tmp_path)], env={}, open_retrieval_tools=open_mini
    )

    assert code == 0
    assert (tmp_path / "retrieval" / "report.md").is_file()


def test_the_command_exits_2_and_writes_nothing_when_the_stack_is_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    @contextmanager
    def down(settings: Settings) -> Iterator[RetrievalTools]:
        raise ToolUnavailable("qdrant", "A Qdrant nem érhető el.")
        yield mini_tools()  # pragma: no cover

    code = retrieval_main(["--results-dir", str(tmp_path)], env={}, open_tools=down)

    assert code == 2
    assert "A Qdrant nem érhető el." in capsys.readouterr().err
    assert not (tmp_path / "retrieval").exists()


def test_the_command_exits_2_when_the_model_file_is_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = retrieval_main(
        ["--results-dir", str(tmp_path / "out")], env={"DATA_DIR": str(tmp_path / "no-data")}
    )

    assert code == 2
    assert "A visszakeresési mérés nem indult" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_the_command_stops_when_a_retriever_fails_during_the_run_and_writes_no_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(variant: Variant) -> Retriever:
        raise ToolUnavailable("index", "Az index nem fér a katalógushoz.")

    @contextmanager
    def open_broken(settings: Settings) -> Iterator[RetrievalTools]:
        yield mini_tools(retrievers=broken)

    code = retrieval_main(["--results-dir", str(tmp_path)], env={}, open_tools=open_broken)

    assert code == 2
    assert "Az index nem fér a katalógushoz." in capsys.readouterr().err
    assert not (tmp_path / "retrieval").exists()
