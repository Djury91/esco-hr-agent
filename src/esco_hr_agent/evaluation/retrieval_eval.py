"""The retrieval layer on the held-out half of the R1 benchmarks, no LLM (T-42, DESIGN 15.2).

The queries are the held-out half of the five R1 benchmark sets (`eval/retrieval/`, 180 occupation
and 100 skill queries). The development half chose the fusion weights and `tau_low`; it is not in
the repository copy, and `load_heldout` refuses a copy whose items are not exactly the ids the split
lists as held-out. Nothing is refitted here: the variants (`variants.py`) are functions of the
deployed constants, and no weight, k or threshold is chosen or written back (STATUS Q25).

`evaluate_retrieval` asks a retriever for the first ten hits of every query and counts hit@1, hit@3,
hit@5 (a rate: count and 95% Wilson interval) and MRR@10 (a mean: sum and count, as in the report
of T-41). A query that equals a label of the index is a leak: the product index holds the Hungarian
alternative labels the synonym benchmarks were made of, so such a query would find its own text. It
is marked and not counted. A retriever that cannot answer stops the evaluation (`ToolUnavailable`
is not a miss).
"""

import asyncio
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Final, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from esco_hr_agent.config import FusionWeights, RagConstants
from esco_hr_agent.esco.catalogue import Catalogue
from esco_hr_agent.esco.models import Kind
from esco_hr_agent.evaluation.metrics import Metric
from esco_hr_agent.evaluation.questions import ROOT
from esco_hr_agent.evaluation.report import HIT3_TARGET, NO_DATA, describe
from esco_hr_agent.evaluation.variants import VARIANTS, Variant
from esco_hr_agent.evaluation.wilson import Tally, wilson
from esco_hr_agent.retrieval.base import QueryVariants, Retriever, ToolUnavailable

EVAL_DIR: Final = ROOT / "eval" / "retrieval"
RETRIEVAL_DEPTH: Final = 10
HIT_CUTS: Final = (1, 3, 5)
HIT3_GOAL: Final = 0.8
KINDS: Final[tuple[Kind, ...]] = get_args(Kind)

LeakCheck = Callable[[Kind, str], bool]
RetrieverFactory = Callable[[Variant], Retriever]


class RetrievalDataError(Exception):
    """The benchmark copy cannot be trusted; the message (Hungarian) names what is wrong."""


@dataclass(frozen=True, slots=True)
class Query:
    """One held-out query: its set, id, text and the URIs of which any one counts as a hit."""

    set_name: str
    id: str
    text: str
    gold: tuple[str, ...]
    kind: Kind


@dataclass(frozen=True, slots=True)
class QuerySet:
    """One held-out benchmark set; all its queries are of one kind."""

    name: str
    kind: Kind
    queries: tuple[Query, ...]


# --- the held-out copy ---


class _Item(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    text: str
    gold: list[str]


class _Copy(BaseModel):
    """The header of a copy; an unknown field (such as `never_in_f4_eval`) is an error."""

    model_config = ConfigDict(extra="forbid")

    description: str
    release: str
    set: str
    kind: Kind
    split: str
    source_path: str
    source_sha256: str
    n: int
    items: list[_Item]


class _Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    copy_name: str = Field(alias="copy")
    kind: Kind
    source_path: str
    source_sha256: str
    source_n: int
    n: int


class _Split(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seed: int
    rule: str
    source: str
    files: dict[str, _Entry]
    heldout: dict[str, list[str]]


def _parse[T: BaseModel](model: type[T], path: Path) -> T:
    try:
        return model.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as error:  # ValidationError is a ValueError
        reason = "hibás" if isinstance(error, ValidationError) else "nem olvasható"
        raise RetrievalDataError(f"A benchmark-másolat {reason}: {path.name}") from error


def _check_copy(name: str, entry: _Entry, ids: list[str], copy: _Copy) -> None:
    problems = [
        copy.split != "heldout",
        copy.set != name,
        copy.kind != entry.kind,
        copy.source_path != entry.source_path,
        copy.source_sha256 != entry.source_sha256,
        copy.n != len(copy.items) or entry.n != len(copy.items),
        len(set(ids)) != len(ids),
        sorted(item.id for item in copy.items) != sorted(ids),
        any(not item.text.strip() or not item.gold for item in copy.items),
    ]
    if any(problems):
        raise RetrievalDataError(
            f"A(z) {name} másolata nem pontosan a félretett fél: a fejléc, a darabszám vagy az "
            "azonosítók eltérnek a split.json-tól."
        )


def load_heldout(directory: Path = EVAL_DIR) -> tuple[QuerySet, ...]:
    """The held-out sets of `directory`, checked against its `split.json`.

    A copy is refused unless its items are exactly the held-out ids of the split (so no
    development query can be in it), its header says `heldout` and names the source it was taken
    from, and it carries no `never_in_f4_eval` flag (that flag belongs to the development files).
    """
    split = _parse(_Split, directory / "split.json")
    if set(split.files) != set(split.heldout):
        raise RetrievalDataError("A split.json fájl- és azonosító-listái nem ugyanazok a halmazok.")
    sets: list[QuerySet] = []
    for name, entry in split.files.items():
        copy = _parse(_Copy, directory / entry.copy_name)
        _check_copy(name, entry, split.heldout[name], copy)
        queries = tuple(
            Query(name, item.id, item.text, tuple(item.gold), entry.kind) for item in copy.items
        )
        sets.append(QuerySet(name, entry.kind, queries))
    return tuple(sets)


def queries_of(sets: Sequence[QuerySet], kind: Kind) -> list[Query]:
    """Every query of the sets of one kind, in set order."""
    return [query for query_set in sets if query_set.kind == kind for query in query_set.queries]


# --- counting ---


def first_rank(
    uris: Sequence[str], gold: Sequence[str], depth: int = RETRIEVAL_DEPTH
) -> int | None:
    """The 1-based rank of the first hit that is any gold URI within `depth`, or `None`."""
    wanted = set(gold)
    for rank, uri in enumerate(uris[:depth], start=1):
        if uri in wanted:
            return rank
    return None


def reciprocal_rank(rank: int | None) -> float:
    """1/rank, and 0 for a miss."""
    return 0.0 if rank is None else 1.0 / rank


@dataclass(frozen=True, slots=True)
class Outcome:
    """What one query came to: marked as a leak (not asked), or its first gold rank."""

    query: Query
    leaking: bool
    rank: int | None


@dataclass(frozen=True, slots=True)
class VariantResult:
    """The outcomes of one variant and kind, with the counts that leave the leaks out."""

    variant: Variant
    kind: Kind
    outcomes: tuple[Outcome, ...]

    def of_set(self, set_name: str | None = None) -> tuple[Outcome, ...]:
        return tuple(o for o in self.outcomes if set_name in (None, o.query.set_name))

    def counted(self, set_name: str | None = None) -> tuple[Outcome, ...]:
        return tuple(o for o in self.of_set(set_name) if not o.leaking)

    def leaking(self, set_name: str | None = None) -> tuple[Outcome, ...]:
        return tuple(o for o in self.of_set(set_name) if o.leaking)

    def set_names(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(o.query.set_name for o in self.outcomes))

    def hits(self, cut: int, set_name: str | None = None) -> Tally:
        """`k` of `n` counted queries that have a gold URI within the first `cut` hits."""
        counted = self.counted(set_name)
        return Tally(sum(o.rank is not None and o.rank <= cut for o in counted), len(counted))

    def mrr(self, set_name: str | None = None) -> Tally:
        """The sum of the reciprocal ranks and the number of counted queries (their mean is MRR)."""
        counted = self.counted(set_name)
        return Tally(sum(reciprocal_rank(o.rank) for o in counted), len(counted))


async def _outcomes(
    retriever: Retriever, kind: Kind, queries: Sequence[Query], is_leak: LeakCheck
) -> tuple[Outcome, ...]:
    outcomes: list[Outcome] = []
    for query in queries:
        if is_leak(kind, query.text):
            outcomes.append(Outcome(query, leaking=True, rank=None))
            continue
        variants = QueryVariants(raw=query.text, hu=query.text, en=query.text)
        output = await retriever.retrieve(variants, kind, None, RETRIEVAL_DEPTH)
        if output.degraded:  # the dense list was missing: a failure, never a miss (review F11)
            raise ToolUnavailable(
                "qdrant",
                f"A sűrű lista nem volt elérhető a(z) {query.set_name} halmaz egyik "
                "lekérdezésénél (degraded): a mérés megáll, a kiesés nem számít tévesztésnek.",
            )
        rank = first_rank([hit.uri for hit in output.hits], query.gold)
        outcomes.append(Outcome(query, leaking=False, rank=rank))
    return tuple(outcomes)


def evaluate_retrieval(
    variant: Variant,
    kind: Kind,
    queries: Sequence[Query],
    retriever_factory: RetrieverFactory,
    *,
    is_leak: LeakCheck,
) -> VariantResult:
    """Ask the variant's retriever for the first ten hits of every query of `kind`.

    A query for which `is_leak(kind, text)` holds is marked and not asked. The same text goes to
    the Hungarian and the English list, as in R1 (no translation). A retriever that raises (for
    example `ToolUnavailable`) stops the evaluation: a failure is never counted as a miss.
    """
    if any(query.kind != kind for query in queries):
        raise ValueError(f"Minden lekérdezésnek {kind} fajtájúnak kell lennie.")
    retriever = retriever_factory(variant)
    return VariantResult(variant, kind, asyncio.run(_outcomes(retriever, kind, queries, is_leak)))


def catalogue_leak_check(catalogue: Catalogue) -> LeakCheck:
    """A query leaks when it equals any label of its kind in the catalogue (same normalisation)."""

    def is_leak(kind: Kind, text: str) -> bool:
        return bool(catalogue.exact_matches(kind, text))

    return is_leak


def evaluate_all(
    sets: Sequence[QuerySet], retriever_factory: RetrieverFactory, *, is_leak: LeakCheck
) -> list[VariantResult]:
    """Every variant on every kind (kind first, then the order of `VARIANTS`)."""
    return [
        evaluate_retrieval(
            variant, kind, queries_of(sets, kind), retriever_factory, is_leak=is_leak
        )
        for kind in KINDS
        for variant in VARIANTS
    ]


# --- the report ---

NOT_LIKE_FOR_LIKE: Final = (
    "**Nem azonos feltételű az R1-gyel.** A termék indexe (`labels_desc` dokumentumok) a magyar "
    "alternatív címkéket is tartalmazza; az R1 bench-indexe nem (azok voltak a szinonima-"
    "lekérdezések). Az R1-sorok ezért csak irányt mutatnak, nem azonos mérés."
)
LEAK_RULE: Final = (
    "**Szivárgó lekérdezés.** Az a lekérdezés, amely szó szerint (Unicode-normalizálva, kis- és "
    "nagybetűtől függetlenül) egyezik az index valamely magyar vagy angol elsődleges vagy "
    "alternatív címkéjével, „szivárgó” jelölést kap és nem számít bele: a termék indexében a saját "
    "szövegét találná meg."
)
NO_REFIT: Final = (
    "**Nincs újrailleszés.** A fúziós súlyok, a `k` és a `tau_low` a telepített `Settings.rag` "
    "értékei; a mérés semmit nem választ és semmit nem ír vissza (STATUS Q25). Egyszerre egy "
    "változó változik: a lista-súlyok vagy a magyar szótövezés."
)
SAME_TEXT: Final = (
    "A magyar és az angol BM25-lista ugyanazt a lekérdezés-szöveget kapja, mint az R1-ben "
    "(nincs fordítás); a találati lista első 10 helye számít."
)
MRR_NOTE: Final = (
    "Az MRR@10 átlag, nem arány: összeg és darabszám áll mellette, Wilson-intervalluma nincs "
    "(mint a T-41 jelentésében)."
)
_VARIANT_LABEL: Final[dict[Variant, str]] = {
    "bm25_only": "`bm25_only`: a két BM25-lista, sűrű nélkül",
    "dense_only": "`dense_only`: csak a sűrű lista",
    "rrf_1_1": "`rrf_1_1`: 1:1:1 súlyú RRF",
    "weighted": "`weighted`: a telepített súlyok",
    "stemming_off": "`stemming_off`: a telepített súlyok, magyar szótövezés nélkül",
}
_KIND_TITLE: Final[dict[Kind, str]] = {"occupation": "Foglalkozás", "skill": "Készség"}
_R1_N: Final[dict[Kind, int]] = {"occupation": 180, "skill": 100}
# R1 held-out rows (spikes/reranker/README.md section 2): label, hit@1, hit@5, MRR@10
_R1_ROWS: Final[dict[Kind, list[tuple[str, str, str, str]]]] = {
    "occupation": [
        ("súlyozott, k=20", "50,6%", "75,6% [68,9; 81,7]", "0,616"),
        ("csak sűrű", "54,4%", "73,9%", "0,633"),
        ("1:1 RRF, k=60", "38,9%", "61,7%", "0,495"),
        ("`bm25_hu`", "26,7%", "37,8%", "0,310"),
    ],
    "skill": [
        ("súlyozott, k=20", "49,0%", "71,0% [62,0; 80,0]", "0,585"),
        ("csak sűrű", "49,0%", "69,0%", "0,572"),
        ("1:1 RRF, k=60", "42,0%", "64,0%", "0,519"),
        ("`bm25_hu`", "26,0%", "44,0%", "0,336"),
    ],
}


@dataclass(frozen=True, slots=True)
class RunFacts:
    """What the report states about the run besides the numbers."""

    day: date
    release: str
    embedder: str
    profile: Mapping[str, Any]
    deployed: RagConstants


def _cell(tally: Tally, *, rate: bool) -> str:
    """`k/n (p%) [low; high]` for a rate, `mean (Σ k, n = n)` for a mean; `nincs adat` if n = 0."""
    if tally.n == 0:
        return NO_DATA
    metric = Metric(
        key="retrieval",
        category="-",
        label="-",
        kind="rate" if rate else "mean",
        k=tally.k,
        n=tally.n,
        value=tally.k / tally.n,
        interval=wilson(tally.k, tally.n) if rate else None,
        status="measured",
        higher_is_better=True,
        expected=None,
    )
    return describe(metric)


def _points(value: Tally, reference: Tally) -> str:
    if value.n == 0 or reference.n == 0:
        return NO_DATA
    return f"{(value.k / value.n - reference.k / reference.n) * 100:+.1f}".replace(".", ",")


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return [*lines, ""]


def hit3_verdict(tally: Tally) -> str:
    """Whether the hit@3 goal of 80% is met, by the Wilson interval; deterministic, not a model."""
    interval = wilson(tally.k, tally.n)
    if interval is None:
        return "nincs adat, a cél nem ítélhető meg"
    if interval[0] >= HIT3_GOAL:
        return "a cél teljesül (az intervallum alsó határa 80% fölött van)"
    if interval[1] < HIT3_GOAL:
        return "a cél nem teljesül (az intervallum felső határa 80% alatt van)"
    return "nem dönthető el (az intervallum átfedi a 80%-ot)"


def _kind_section(kind: Kind, found: Mapping[Variant, VariantResult]) -> list[str]:
    reference = found["weighted"]
    rows = [
        [
            _VARIANT_LABEL[variant],
            *(_cell(found[variant].hits(cut), rate=True) for cut in HIT_CUTS),
            _cell(found[variant].mrr(), rate=False),
            _points(found[variant].hits(5), reference.hits(5)),
        ]
        for variant in VARIANTS
        if variant in found
    ]
    head = f"R1 (bench-index, referenciagép, {_R1_N[kind]} lekérdezés): "
    rows += [
        [head + name, hit1, "az R1-ben nincs", hit5, f"{mrr} (MRR)", "-"]
        for name, hit1, hit5, mrr in _R1_ROWS[kind]
    ]
    header = [
        "változat",
        "hit@1",
        "hit@3",
        "hit@5",
        "MRR@10",
        "hit@5 különbség a `weighted`-hez (pont)",
    ]
    lines = [f"## {_KIND_TITLE[kind]}", "", *_table(header, rows)]
    if kind == "occupation":
        verdict = hit3_verdict(reference.hits(3))
        lines += [f"{HIT3_TARGET}. A `weighted` hit@3: {verdict}.", ""]
    return lines


def _sets_section(results: Sequence[VariantResult]) -> list[str]:
    rows = [
        [
            _KIND_TITLE[result.kind],
            name,
            str(len(result.of_set(name))),
            str(len(result.leaking(name))),
            str(len(result.counted(name))),
            _cell(result.hits(1, name), rate=True),
            _cell(result.hits(5, name), rate=True),
        ]
        for result in results
        if result.variant == "weighted"
        for name in result.set_names()
    ]
    header = ["fajta", "halmaz", "összes", "szivárgó", "számított", "hit@1", "hit@5"]
    return ["## Halmazonként (`weighted`)", "", *_table(header, rows)]


def _leak_section(results: Sequence[VariantResult]) -> list[str]:
    lines = [
        f"- {name}: {len(leaks)} db: {', '.join(o.query.id for o in leaks)}"
        for result in results
        if result.variant == "weighted"
        for name in result.set_names()
        if (leaks := result.leaking(name))
    ]
    return ["## Szivárgó lekérdezések", "", *(lines or ["Nincs szivárgó lekérdezés."]), ""]


def _decimal(value: float) -> str:
    return f"{value:g}".replace(".", ",")


def _weights(name: str, weights: FusionWeights) -> str:
    triple = (weights.bm25_hu, weights.bm25_en, weights.dense)
    return f"{name} {' / '.join(_decimal(w) for w in triple)}"


def _constants_line(rag: RagConstants) -> str:
    return (
        "A telepített értékek (BM25-hu / BM25-en / sűrű): "
        f"{_weights('foglalkozás', rag.occupation_fusion)}; "
        f"{_weights('készség', rag.skill_fusion)}; k = {rag.rrf_k}; "
        f"tau_low foglalkozás {_decimal(rag.tau_low_occupation)}, "
        f"készség {_decimal(rag.tau_low_skill)}."
    )


def build_retrieval_report(results: Sequence[VariantResult], facts: RunFacts) -> str:
    """The Hungarian Markdown report: the table of every variant and kind with its baselines."""
    profile = json.dumps(facts.profile, indent=2, ensure_ascii=False, sort_keys=True)
    lines = [
        "# Visszakeresési értékelés: a félretett fél, LLM nélkül",
        "",
        f"Dátum: {facts.day.isoformat()}. ESCO kiadás: {facts.release}. "
        f"Beágyazó: {facts.embedder}. Modellhívás nincs.",
        "",
        "## Hardverprofil",
        "",
        "```json",
        profile,
        "```",
        "",
        "## Módszer és korlátok",
        "",
        "- A készlet az R1 benchmarkjainak **félretett fele** (a `split.json` szerint); a "
        "fejlesztői fél, amelyen a súlyokat és a küszöböt illesztettük, nincs a másolatban.",
        f"- {NOT_LIKE_FOR_LIKE}",
        f"- {LEAK_RULE}",
        f"- {NO_REFIT}",
        f"- {_constants_line(facts.deployed)}",
        f"- {SAME_TEXT}",
        f"- {MRR_NOTE}",
        "- A Q30 halmazokat egy szerző írta és címkézte; az intervallum széles.",
        "",
    ]
    for kind in KINDS:
        found = {r.variant: r for r in results if r.kind == kind}
        if "weighted" in found:
            lines += _kind_section(kind, found)
    lines += _sets_section(results) + _leak_section(results)
    return "\n".join(lines).rstrip() + "\n"


# --- the tools of a run ---


@dataclass(frozen=True, slots=True)
class RetrievalTools:
    """What a run needs from the outside: the retrievers, the leak check and the facts."""

    retrievers: RetrieverFactory
    is_leak: LeakCheck
    release: str
    embedder: str
    profile: Mapping[str, Any]
    deployed: RagConstants


def run_retrieval_eval(sets: Sequence[QuerySet], tools: RetrievalTools, day: date) -> str:
    """Evaluate every variant on every kind and return the report text."""
    results = evaluate_all(sets, tools.retrievers, is_leak=tools.is_leak)
    facts = RunFacts(day, tools.release, tools.embedder, tools.profile, tools.deployed)
    return build_retrieval_report(results, facts)
