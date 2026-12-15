"""The measures of a load run (DESIGN 16.2; T-45 AC-6 to AC-8, AC-10).

`StageRecord` is one measured stage of one request (`run`, and for `cv_match` also `confirm`);
`summarise` turns the records into a `Summary` and `render` writes it in Hungarian. The T-46 report
uses the same two functions and the same percentile method, which is named in `PERCENTILE_METHOD`.

A number whose source is missing is `None` in the data and `n/a (...)` in the text and the JSON,
never zero: a mock backend has no Ollama counters, and a route that streams no `rag` or `candidate`
event has no time to the first useful content.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal

PERCENTILE_METHOD: Final = "legközelebbi rang"
THINK_TIME_NOTE: Final = (
    "A felhasználó gondolkodási és olvasási ideje nincs a mért időben: a kliens a kérdésekre "
    "azonnal válaszol, és csak a kiszolgáló dolgozik."
)
NA_MOCK: Final = "n/a (mock)"
NA_NO_DATA: Final = "n/a (nincs adat)"

Stage = Literal["run", "confirm"]
Status = Literal["ok", "error", "skipped"]


@dataclass(frozen=True)
class Percentiles:
    p50: float
    p95: float
    p99: float


def percentile(values: Sequence[float], percent: int) -> float:
    """The `percent`th percentile by the nearest rank method: the value at rank ceil(p*n/100).

    The rank is worked out in integers (a float product can tip over a whole number).
    """
    if not values:
        raise ValueError("a percentile of no values")
    if not 0 < percent <= 100:
        raise ValueError("the percent must be in (0, 100]")
    rank = -(-percent * len(values) // 100)
    return sorted(values)[rank - 1]


def percentiles(values: Sequence[float]) -> Percentiles | None:
    """p50, p95 and p99 of `values` (nearest rank); `None` for no values."""
    if not values:
        return None
    return Percentiles(percentile(values, 50), percentile(values, 95), percentile(values, 99))


@dataclass(frozen=True)
class TraceSummary:
    """What `GET /v1/runs/{thread_id}` says about one request; cached calls are left out."""

    node_ms: Mapping[str, int]
    llm_calls: int
    cache_hits: int
    prompt_tokens: int
    output_tokens: int
    queue_ms: int
    server_errors: int
    repairs: int
    prefill_ns: int
    decode_ns: int
    client_retries: int


@dataclass(frozen=True)
class StageRecord:
    """One measured stage. `elapsed_ms` is the time the server worked, think time excluded."""

    index: int
    route: str
    stage: Stage
    status: Status
    started_at: float
    elapsed_ms: float
    first_content_ms: float | None
    http_status: int | None
    error: str | None
    segments: int
    auto_steps: tuple[str, ...] = ()
    trace: TraceSummary | None = None

    def to_json(self) -> dict[str, Any]:
        """The line of the JSONL file: the raw values the percentiles are made of."""
        return {
            "index": self.index,
            "route": self.route,
            "stage": self.stage,
            "status": self.status,
            "started_at": self.started_at,
            "elapsed_ms": self.elapsed_ms,
            "first_content_ms": self.first_content_ms,
            "http_status": self.http_status,
            "error": self.error,
            "segments": self.segments,
            "auto_steps": list(self.auto_steps),
            "trace": None
            if self.trace is None
            else {
                "node_ms": dict(self.trace.node_ms),
                "llm_calls": self.trace.llm_calls,
                "cache_hits": self.trace.cache_hits,
                "prompt_tokens": self.trace.prompt_tokens,
                "output_tokens": self.trace.output_tokens,
                "queue_ms": self.trace.queue_ms,
                "server_errors": self.trace.server_errors,
                "repairs": self.trace.repairs,
                "prefill_ns": self.trace.prefill_ns,
                "decode_ns": self.trace.decode_ns,
                "client_retries": self.trace.client_retries,
            },
        }


@dataclass(frozen=True)
class RouteStats:
    """The finished stages of one route and stage. Failed ones are counted, not timed."""

    route: str
    stage: Stage
    ok: int
    errors: int
    skipped: int
    latency_ms: Percentiles | None
    first_content_ms: Percentiles | None


@dataclass(frozen=True)
class Summary:
    mock: bool
    requests: int
    failed_requests: int
    error_rate: float | None
    http_5xx: int
    server_errors: int
    repairs: int
    client_retries: int
    wall_s: float
    throughput_per_min: float | None
    routes: tuple[RouteStats, ...]
    node_share: Mapping[str, float] = field(default_factory=dict)
    prefill_share: float | None = None
    decode_share: float | None = None
    queue_ms: Percentiles | None = None

    def to_json(self) -> dict[str, Any]:
        """The summary for `summary.json`; a missing source is the text `n/a (...)`."""
        counters = NA_MOCK if self.mock else NA_NO_DATA
        return {
            "percentile_method": PERCENTILE_METHOD,
            "think_time": THINK_TIME_NOTE,
            "requests": self.requests,
            "failed_requests": self.failed_requests,
            "error_rate": _or_na(self.error_rate, NA_NO_DATA),
            "http_5xx": self.http_5xx,
            "server_errors": self.server_errors,
            "repairs": self.repairs,
            "client_retries": self.client_retries,
            "wall_s": self.wall_s,
            "throughput_per_min": _or_na(self.throughput_per_min, NA_NO_DATA),
            "routes": [_route_json(stats) for stats in self.routes],
            "node_share": dict(self.node_share),
            "prefill_share": _or_na(self.prefill_share, counters),
            "decode_share": _or_na(self.decode_share, counters),
            "queue_ms": _percentiles_json(self.queue_ms, NA_NO_DATA),
        }


def _or_na(value: float | None, reason: str) -> float | str:
    return reason if value is None else value


def _percentiles_json(value: Percentiles | None, reason: str) -> dict[str, float] | str:
    if value is None:
        return reason
    return {"p50": value.p50, "p95": value.p95, "p99": value.p99}


def _route_json(stats: RouteStats) -> dict[str, Any]:
    return {
        "route": stats.route,
        "stage": stats.stage,
        "ok": stats.ok,
        "errors": stats.errors,
        "skipped": stats.skipped,
        "latency_ms": _percentiles_json(stats.latency_ms, NA_NO_DATA),
        "first_content_ms": _percentiles_json(stats.first_content_ms, NA_NO_DATA),
    }


def summarise(records: Sequence[StageRecord], *, wall_s: float, mock: bool) -> Summary:
    """Every measure of the run from the records of its stages."""
    indexes = {record.index for record in records}
    failed = {record.index for record in records if record.status == "error"}
    traces = [record.trace for record in records if record.trace is not None]
    prefill, decode = sum(t.prefill_ns for t in traces), sum(t.decode_ns for t in traces)
    return Summary(
        mock=mock,
        requests=len(indexes),
        failed_requests=len(failed),
        error_rate=len(failed) / len(indexes) if indexes else None,
        http_5xx=sum(
            1
            for record in records
            if record.status == "error"
            and record.http_status is not None
            and 500 <= record.http_status < 600
        ),
        server_errors=sum(t.server_errors for t in traces),
        repairs=sum(t.repairs for t in traces),
        client_retries=sum(t.client_retries for t in traces),
        wall_s=wall_s,
        throughput_per_min=(
            len(indexes - failed) * 60 / wall_s if indexes and wall_s > 0 else None
        ),
        routes=_route_stats(records),
        node_share=_node_share(traces),
        prefill_share=prefill / (prefill + decode) if prefill + decode > 0 else None,
        decode_share=decode / (prefill + decode) if prefill + decode > 0 else None,
        queue_ms=percentiles([float(t.queue_ms) for t in traces]),
    )


def _route_stats(records: Sequence[StageRecord]) -> tuple[RouteStats, ...]:
    keys = sorted({(record.route, record.stage) for record in records})
    return tuple(_stats_of(route, stage, records) for route, stage in keys)


def _stats_of(route: str, stage: Stage, records: Sequence[StageRecord]) -> RouteStats:
    mine = [r for r in records if r.route == route and r.stage == stage]
    counts = Counter(record.status for record in mine)
    done = [record for record in mine if record.status == "ok"]
    first = [r.first_content_ms for r in done if r.first_content_ms is not None]
    return RouteStats(
        route=route,
        stage=stage,
        ok=counts["ok"],
        errors=counts["error"],
        skipped=counts["skipped"],
        latency_ms=percentiles([record.elapsed_ms for record in done]),
        first_content_ms=percentiles(first),
    )


def _node_share(traces: Sequence[TraceSummary]) -> dict[str, float]:
    """The share of every node in the node time of the whole run, the largest first."""
    totals: Counter[str] = Counter()
    for trace in traces:
        totals.update(trace.node_ms)
    whole = sum(totals.values())
    if whole <= 0:
        return {}
    return {node: ms / whole for node, ms in totals.most_common()}


# --- the text ----------------------------------------------------------------------------------


def render(summary: Summary) -> str:
    """The summary as Hungarian text; it names the percentile method and the think time rule."""
    counters = NA_MOCK if summary.mock else NA_NO_DATA
    lines = [
        f"Kérések: {summary.requests}, hibás: {summary.failed_requests} "
        f"(hibaarány: {_percent(summary.error_rate, NA_NO_DATA)})",
        f"Átviteli sebesség: {_number(summary.throughput_per_min, NA_NO_DATA)} kérés/perc "
        f"({summary.wall_s:.1f} mp alatt; csak a sikeres kérések, {summary.failed_requests} "
        "sikertelen kimaradt)",
        "A késleltetési percentilisek a sikeres kérésekből: a hibás és az időtúllépéses kérés "
        "a hibaarányban van, nem a percentilisekben.",
        f"5xx válaszok: {summary.http_5xx}; a modellszerver 5xx-ei: {summary.server_errors}; "
        f"javító hívások: {summary.repairs}; a kliens újrapróbálásai: {summary.client_retries}",
        f"Percentilisek módszere: {PERCENTILE_METHOD}.",
        THINK_TIME_NOTE,
        "Késleltetés útvonalanként és szakaszonként (ms; p50 / p95 / p99), az első hasznos "
        "tartalomig (ms):",
        *(_route_line(stats) for stats in summary.routes),
        f"Csomópontonkénti időarány: {_shares(summary.node_share)}",
        f"Prefill aránya: {_percent(summary.prefill_share, counters)}; "
        f"decode aránya: {_percent(summary.decode_share, counters)}",
        f"Sorban állás (queue_ms): {_triple(summary.queue_ms, NA_NO_DATA)}",
    ]
    return "\n".join(lines)


def _route_line(stats: RouteStats) -> str:
    return (
        f"  {stats.route}/{stats.stage}: ok {stats.ok}, hiba {stats.errors}, "
        f"kihagyva {stats.skipped}; {_triple(stats.latency_ms, NA_NO_DATA)}; "
        f"első tartalom: {_triple(stats.first_content_ms, NA_NO_DATA)}"
    )


def _triple(value: Percentiles | None, reason: str) -> str:
    if value is None:
        return reason
    return f"{value.p50:.0f} / {value.p95:.0f} / {value.p99:.0f}"


def _number(value: float | None, reason: str) -> str:
    return reason if value is None else f"{value:.1f}"


def _percent(value: float | None, reason: str) -> str:
    return reason if value is None else f"{value * 100:.1f}%"


def _shares(shares: Mapping[str, float]) -> str:
    if not shares:
        return NA_NO_DATA
    return ", ".join(f"{node} {share * 100:.1f}%" for node, share in shares.items())
